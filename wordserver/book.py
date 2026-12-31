"""What is in the lists, what the owner has changed about it, and how it goes back.

The lists that come with the program are not touched: only the changes are kept, so
that a newer program brings its own new words along.  Every change is at once what
everybody gets, but only after it was read here in the same way as a program reads it.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from answering import lists
from answering.basics import DownloadError
from answering.people import KANA


NAMES = {"term": "用语", "show": "节目", "song": "歌曲"}
MOST_HISTORY = 300
GONE = object()  # not among the changes any more
Touched = dict[tuple[str, str], Any]
MEMBER = ("cn", "kana", "latin", "service", "generation", "graduated", "initials", "pinyin")


def _line(value: Any) -> str:
    return " ".join(str(value or "").split())


class Book:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()
        glossary, people = lists.files()
        self.files = {"glossary": glossary, "people": people}
        self.base = lists.built_in()
        self.words = {ja: {"zh": zh, "kind": kind, "note": note} for kind in lists.WORDS for ja, zh, note in glossary[kind]}
        self.state = self._load()
        mark = hashlib.sha256(json.dumps(self.files, sort_keys=True).encode("utf-8")).hexdigest()[:16]
        if self.state["files"] != mark:
            first = not self.state["files"]
            self._go_on(self.state | {"files": mark}, "第一版" if first else "程序更新，带来了新的内置词库", [])
        else:
            self._publish(self.state)

    def _load(self) -> dict[str, Any]:
        try:
            state = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            state = {}
        return {"version": 0, "updated": "", "files": "", "changes": {}, "history": []} | state

    # -- what everybody gets -----------------------------------------------------

    def _publish(self, state: dict[str, Any]) -> None:
        """Raises NotALists before anything is different."""
        answer = {"format": lists.FORMAT, "version": state["version"], "updated": state["updated"], **self.files, "changes": state["changes"]}
        now = lists.read(answer)
        self.plain = json.dumps(answer, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.packed = gzip.compress(self.plain, mtime=0)
        self.etag = f'"{hashlib.sha256(self.plain).hexdigest()[:20]}"'
        self.state, self.now = state, now

    def _go_on(self, state: dict[str, Any], what: str, touched: list[list[Any]]) -> None:
        now = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        version = state["version"] + 1
        history = [{"version": version, "at": now, "what": what, "touched": touched}, *state["history"]][:MOST_HISTORY]
        self._publish(state | {"version": version, "updated": now, "history": history})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        with part.open("w", encoding="utf-8") as file:
            json.dump(self.state, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(part, self.path)

    # -- changing it -------------------------------------------------------------

    def change(self, body: dict[str, Any]) -> dict[str, Any]:
        ways: dict[str, Callable[[dict[str, Any]], tuple[Touched, str]]] = {
            "word": self._word, "member": self._member, "call": self._call, "proper": self._proper,
            "back": self._back, "undo": self._undo, "import": self._import,
        }
        if not (way := ways.get(str(body.get("do")))):
            raise DownloadError("请求无效")
        with self.lock:
            touched, what = way(body)
            changes = {section: dict(self.state["changes"].get(section, {})) for section in ("words", "people", "proper")}
            before = []
            for (section, key), value in touched.items():
                part = changes[section]
                was = part.get(key, GONE)
                if value is was or (value is not GONE and was is not GONE and value == was):
                    continue
                before.append([section, key, was is not GONE, None if was is GONE else was])
                if value is GONE:
                    del part[key]
                else:
                    part[key] = value
            if before:
                state = self.state
                try:
                    # Kept in the form in which it was looked through, without anything else in it.
                    self._go_on(state | {"changes": lists.checked(changes)}, what, before)
                except lists.NotALists as exc:
                    raise DownloadError(str(exc)) from exc
            return self.listing()

    def _now_word(self, ja: str) -> dict[str, str] | None:
        return next(({"zh": row[1], "kind": kind, "note": row[2]} for kind in lists.WORDS for row in self.now.glossary[kind] if row[0] == ja), None)

    def _word(self, body: dict[str, Any]) -> tuple[Touched, str]:
        ja, zh, note, old = (_line(body.get(name)) for name in ("ja", "zh", "note", "old"))
        if not ja:
            raise DownloadError("请先写上日文")
        there = self._now_word(ja)
        if body.get("remove") is True:
            if not there:
                raise DownloadError(f"没有“{ja}”这个词")
            return {("words", ja): None if ja in self.words else GONE}, f"拿掉 {ja}"
        kind = str(body.get("kind") or "term")
        if kind not in NAMES:
            raise DownloadError("没有这个分类")
        if kind == "term" and not zh:
            raise DownloadError("请写上译成什么")
        if there and ja != old:
            raise DownloadError(f"已经有“{ja}”了" + (f"，译成“{there['zh']}”" if there["zh"] else ""))
        word = {"zh": zh, "kind": kind, "note": note}
        touched: Touched = {("words", ja): GONE if self.words.get(ja) == word else word}
        before = self._now_word(old) if old else None
        if old and old != ja and before:
            touched["words", old] = None if old in self.words else GONE
        meaning = zh or "照抄日文"
        if not before:
            return touched, f"加上 {ja} → {meaning}"
        if old != ja:
            return touched, f"{old} 改写成 {ja} → {meaning}"
        return touched, f"{ja}：{before['zh'] or '照抄日文'} → {meaning}" if before["zh"] != zh else f"{ja} 的{'分类' if before['kind'] != kind else '说明'}"

    def _person(self, body: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        name = lists.flat(str(body.get("member") or ""))
        if name not in self.now.people:
            raise DownloadError("没有找到这位成员")
        return name, dict(self.state["changes"].get("people", {}).get(name, {}))

    def _member(self, body: dict[str, Any]) -> tuple[Touched, str]:
        """What is known of a member, or somebody new."""
        given = {field: body[field] for field in MEMBER if field in body}
        for field in given.keys() & {"cn", "kana", "latin"}:
            given[field] = _line(given[field]).lower() if field == "latin" else _line(given[field])
        for field in given.keys() & {"initials", "pinyin"}:
            given[field] = [_line(word).lower() for word in str(given[field]).replace("，", ",").replace("、", ",").split(",") if word.strip()]
        if body.get("new") is True:
            name = _line(body.get("member"))
            if (key := lists.flat(name)) in self.now.people:
                raise DownloadError(f"已经有{name}了")
            if len(name.split()) != 2:
                raise DownloadError("请写全名，姓和名之间空一格")
            if missing := next((what for field, what in (("cn", "中文名"), ("kana", "读音"), ("service", "团体"), ("generation", "期数")) if not given.get(field)), ""):
                raise DownloadError(f"请写上{missing}")
            return {("people", key): {"name": name, **given}}, f"加上成员 {name}"
        name, change = self._person(body)
        if body.get("remove") is True:
            if name in self.base.people:
                raise DownloadError("内置的成员不能拿掉；毕业的请改成“已毕业”")
            return {("people", name): GONE}, f"拿掉成员 {self.now.people[name]['name']}"
        now, base = self.now.people[name], self.base.people.get(name, {})
        what = []
        for field, value in given.items():
            if value == now.get(field, False if field == "graduated" else None):
                continue
            what.append({"cn": f"中文名 {now['cn']} → {value}", "graduated": "已毕业" if value else "还没有毕业"}.get(field, "资料"))
            change[field] = value
            if base and value == base.get(field, False if field == "graduated" else None):
                del change[field]
        return {("people", name): change or GONE}, f"{now['name']}：{'，'.join(dict.fromkeys(what))}"

    def _call(self, body: dict[str, Any], wanted: str = "") -> tuple[Touched, str]:
        """One more way to call a member, or one less."""
        name, change = self._person(body)
        if not (word := _line(body.get("word"))):
            raise DownloadError("请先写上叫法")
        base, there = self.base.people.get(name, {}), body.get("there") is not False
        now = self.now.people[name]
        field = "called" if word in now.get("called", {}) else "nicknames" if word in now["nicknames"] or KANA.search(word) else "called"
        part = dict(change.get(field, {}))
        if field == "nicknames":
            part[word] = there
            usual = word in base.get("nicknames", ())
            if there is usual:
                del part[word]
        else:
            letters = [_line(typed).lower() for typed in str(body.get("letters") or "").split(",") if typed.strip()] if there else False
            part[word] = letters
            if letters == base.get("called", {}).get(word, False):
                del part[word]
        change.pop(field, None)
        if part:
            change[field] = part
        return {("people", name): change or GONE}, f"{now['name']}：{'加上' if there else '拿掉'}叫法 {word}"

    def _proper(self, body: dict[str, Any]) -> tuple[Touched, str]:
        wrong, right, old = (_line(body.get(name)) for name in ("wrong", "right", "old"))
        base = self.base.proper
        if body.get("remove") is True:
            return {("proper", wrong): None if wrong in base else GONE}, f"不再改正 {wrong}"
        if not wrong or not right:
            raise DownloadError("两边都要写上")
        if wrong in self.now.proper and wrong != old:
            raise DownloadError(f"已经有“{wrong}”了，改成“{self.now.proper[wrong]}”")
        touched: Touched = {("proper", wrong): GONE if base.get(wrong) == right else right}
        if old and old != wrong:
            touched["proper", old] = None if old in base else GONE
        return touched, f"译文里的 {wrong} 改成 {right}"

    def _back(self, body: dict[str, Any]) -> tuple[Touched, str]:
        section, key = str(body.get("section")), str(body.get("key") or "")
        if key not in self.state["changes"].get(section, {}):
            raise DownloadError("这一条没有改过")
        return {(section, key): GONE}, f"{key} 恢复成内置的"

    def _undo(self, body: dict[str, Any]) -> tuple[Touched, str]:
        record = next((item for item in self.state["history"] if item["version"] == body.get("version")), None)
        if not record or not record["touched"]:
            raise DownloadError("这一次改动撤销不了")
        return {(section, key): value if was else GONE for section, key, was, value in record["touched"]}, f"撤销：{record['what'].removeprefix('撤销：')}"

    def _import(self, body: dict[str, Any]) -> tuple[Touched, str]:
        """The user's own dictionary of the program, state/dictionary.json."""
        file = body.get("file")
        if not isinstance(file, dict) or not isinstance(file.get("own"), list) or not isinstance(file.get("hidden", []), list):
            raise DownloadError("这不是软件的词典文件（dictionary.json）")
        touched: Touched = {}
        count = 0

        def call(member: str, word: str, there: bool) -> None:
            nonlocal count
            if lists.flat(member) not in self.now.people:
                return
            found, _ = self._call({"member": member, "word": word, "there": there})
            (key, change), = found.items()
            if key in touched and touched[key] is not GONE:  # several for the same member
                fresh = change if change is not GONE else {}
                change = touched[key] | {field: touched[key].get(field, {}) | fresh[field] for field in ("nicknames", "called") if field in fresh}
            touched[key] = change
            count += 1

        for item in file["own"]:
            if not isinstance(item, dict) or not (ja := _line(item.get("ja"))):
                continue
            kind, zh = str(item.get("kind") or "term"), _line(item.get("zh"))
            if kind in NAMES and (zh or kind != "term"):
                now = self._now_word(ja)
                word = {"zh": zh, "kind": kind, "note": now["note"] if now else ""}
                touched["words", ja] = GONE if self.words.get(ja) == word else word
                count += 1
            elif kind in {"nickname", "called"} and isinstance(item.get("who"), list):
                for member in item["who"]:
                    call(str(member), ja, True)
        for ja in map(_line, file.get("hidden", [])):
            if ja in self.words:
                touched["words", ja] = None
                count += 1
            for name, row in self.now.people.items():
                if ja in row["nicknames"] or ja in row.get("called", {}):
                    call(name, ja, False)
        for name, cn in (file.get("names") or {}).items():
            if (key := lists.flat(str(name))) in self.now.people and _line(cn):
                before = touched.get(("people", key), self.state["changes"].get("people", {}).get(key, {}))
                touched["people", key] = (before if before is not GONE else {}) | {"cn": _line(cn)}
                count += 1
        if not count:
            raise DownloadError("这个词典里没有自己改过的内容")
        return touched, f"从软件的词典导入 {count} 条"

    # -- for the page ------------------------------------------------------------

    def listing(self, *, owner: bool = True) -> dict[str, Any]:
        with self.lock:
            now, changes = self.now, self.state["changes"]
            words, people = changes.get("words", {}), changes.get("people", {})

            def mark(key: str, changed: dict[str, Any], base: Any) -> dict[str, str]:
                return {"state": "changed" if key in base else "new"} if owner and key in changed else {}

            found: dict[str, Any] = {
                "version": now.version, "updated": self.state["updated"], "kinds": NAMES,
                "words": [{"ja": ja, "zh": zh, "note": note, "kind": kind} | mark(ja, words, self.words)
                          for kind in lists.WORDS for ja, zh, note in now.glossary[kind]],
                "members": [
                    {"key": key, "name": row["name"], "cn": row["cn"], "kana": row["kana"], "latin": row["latin"], "service": row["service"],
                     "generation": row["generation"], "graduated": bool(row.get("graduated")), "initials": row["initials"],
                     "nicknames": row["nicknames"], "called": list(row.get("called", {}))} | mark(key, people, self.base.people)
                    for key, row in now.people.items()
                ],
                "proper": [{"wrong": wrong, "right": right} | mark(wrong, changes.get("proper", {}), self.base.proper) for wrong, right in now.proper.items()],
            }
            if owner:
                found["gone"] = [{"section": "words", "key": ja, "zh": self.words[ja]["zh"], "kind": self.words[ja]["kind"]}
                                 for ja, word in words.items() if word is None and ja in self.words]
                found["gone"] += [{"section": "proper", "key": wrong, "zh": self.base.proper[wrong], "kind": "proper"}
                                  for wrong, right in changes.get("proper", {}).items() if right is None and wrong in self.base.proper]
                found["history"] = [{"version": item["version"], "at": item["at"], "what": item["what"], "undo": bool(item["touched"])}
                                    for item in self.state["history"]]
            return found
