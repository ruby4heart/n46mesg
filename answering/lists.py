"""The dictionary and the members, as they are now.

They come with the program, in glossary.json and people.json.  A server can have newer
ones, see wordserver/.  It gives its own two files and, apart from them, what its owner
has changed.  So whoever has the newer files, the program or the server, they are used,
and the changes come on top; what the user has changed here comes on top of that.

What arrives is looked through word by word, as it may have come over a line that is
not encrypted.  It ends up in questions to a translation service and on the page.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Any, Mapping


FORMAT = 1  # of what a server says; a program that does not know it leaves it alone
WORDS = ("term", "show", "song")
SERVICES = ("nogizaka", "hinatazaka")
LONGEST = 60
LONGEST_NOTE = 120
MOST_WORDS = 6000
MOST_PEOPLE = 600
MOST_OF_ONE = 60  # nicknames of a member, or ways to write one
LATIN = re.compile(r"[a-z' ]*")
Changes = dict[str, dict[str, Any]]


class NotALists(ValueError):
    """What a server has sent is not what it should be; says why."""


@dataclass(frozen=True, eq=False)  # each one is another one, for what is remembered of it
class Lists:
    glossary: dict[str, Any]  # as in glossary.json
    people: dict[str, dict[str, Any]]  # the rows of people.json by the name without spaces
    version: int = 0  # of the server, 0 if it is what came with the program

    @cached_property
    def proper(self) -> dict[str, str]:
        """What is never written in a translation, and what is written instead."""
        return dict(self.glossary.get("proper") or {})

    @property
    def edition(self) -> int:
        return self.glossary["edition"]


def flat(name: str) -> str:
    return "".join(name.split())


@lru_cache(maxsize=1)
def files() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    here = Path(__file__).resolve().parent
    glossary, people = (json.loads((here / f"{name}.json").read_text(encoding="utf-8")) for name in ("glossary", "people"))
    return glossary, people


@lru_cache(maxsize=1)
def built_in() -> Lists:
    glossary, people = files()
    return Lists(glossary, {flat(row["name"]): row for row in people})


_now: Lists | None = None


def now() -> Lists:
    return _now or built_in()


def use(answer: Mapping[str, Any] | None) -> Lists:
    """Go on with what a server has said, or with what came with the program; raises NotALists."""
    global _now
    _now = read(answer) if answer is not None else None
    return now()


def read(answer: Any) -> Lists:
    if not isinstance(answer, dict) or not isinstance(answer.get("format"), int):
        raise NotALists("这个地址上不是词库服务器")
    if answer["format"] > FORMAT:
        raise NotALists("词库服务器比这个软件新，请先更新软件")
    version = answer.get("version")
    if not isinstance(version, int) or not 1 <= version < 10**9:
        raise NotALists("词库没有版本号")
    text(answer.get("updated", ""), "词库的日期", needed=False)
    glossary, people = _glossary(answer.get("glossary")), _people(answer.get("people"))
    mine = built_in()
    if glossary["edition"] < mine.edition:
        glossary, people = mine.glossary, mine.people
    elif len(people) * 2 < len(mine.people) or sum(len(glossary[kind]) for kind in WORDS) * 2 < sum(len(mine.glossary[kind]) for kind in WORDS):
        raise NotALists("词库的内容不完整")
    found = changed(Lists(glossary, people, version), checked(answer.get("changes")))
    _settled(found.proper)
    return found


def _settled(proper: Mapping[str, str]) -> None:
    """What was put right is looked through again whenever it is shown, and has to stay the way it is."""
    wrong = {word.casefold(): word for word in proper}
    for word, right in proper.items():
        if again := next((wrong[part] for part in wrong if part in right.casefold()), ""):
            raise NotALists(f"“{word}”改成的“{right}”里又有要改的“{again}”")


# -- what the owner of a server has changed -------------------------------------
#
# {"words": {"ファンサ": {"zh": "饭撒", "kind": "term", "note": ""}, "完売": None},     None takes it out
#  "people": {"川﨑桜": {"cn": "川崎樱", "nicknames": {"さくたん": True}, "called": {"小小樱": ["xxy"], "樱": False}}},
#  "proper": {"爱豆": "偶像", "饭撒": None}}


def changed(before: Lists, changes: Changes) -> Lists:
    words, left = changes.get("words", {}), {}
    glossary: dict[str, Any] = {"edition": before.edition}
    for kind in WORDS:
        rows = []
        for ja, zh, note in before.glossary[kind]:
            if ja not in words:
                rows.append([ja, zh, note])
            elif words[ja] and words[ja]["kind"] == kind:
                rows.append([ja, words[ja]["zh"], words[ja]["note"]])
                left[ja] = True
        glossary[kind] = rows
    for ja, word in words.items():
        if word and ja not in left:
            glossary[word["kind"]].append([ja, word["zh"], word["note"]])
    proper = before.proper | changes.get("proper", {})
    glossary["proper"] = {wrong: right for wrong, right in proper.items() if right}
    people = dict(before.people)
    for name, change in changes.get("people", {}).items():
        if row := _member(people.get(name), change):
            people[name] = row
    return Lists(glossary, people, before.version)


def _member(row: dict[str, Any] | None, change: dict[str, Any]) -> dict[str, Any] | None:
    """A member with what was changed; nothing if nobody knows who that is."""
    if row is None and not {"name", "cn", "service", "kana", "generation"} <= change.keys():
        return None
    row = dict(row or {"latin": "", "pinyin": [], "initials": [], "nicknames": []})
    row |= {name: value for name, value in change.items() if name not in ("nicknames", "called")}
    if "cn" in change and "zh" not in change:  # the other ways to write it are still found
        row["zh"] = [change["cn"], *(word for word in row.get("zh", ()) if word != change["cn"])]
    nicknames = change.get("nicknames", {})
    row["nicknames"] = [*(word for word in row["nicknames"] if nicknames.get(word, True)),
                        *(word for word, there in nicknames.items() if there and word not in row["nicknames"])]
    called = dict(row.get("called", {})) | change.get("called", {})
    row["called"] = {word: letters for word, letters in called.items() if letters is not False}
    return row


# -- looking it through ---------------------------------------------------------


def text(value: Any, what: str, longest: int = LONGEST, *, needed: bool = True) -> str:
    """One line without anything invisible in it, except what joins an emoji."""
    if not isinstance(value, str):
        raise NotALists(f"{what}不是文字")
    value = value.strip()
    if needed and not value:
        raise NotALists(f"{what}是空的")
    if len(value) > longest:
        raise NotALists(f"{what}太长了，最多 {longest} 个字")
    if any(unicodedata.category(letter) in {"Cc", "Cs", "Co", "Zl", "Zp"} or letter in "\u202a\u202b\u202d\u202e\u2066\u2067\u2068" for letter in value):
        raise NotALists(f"{what}里有看不见的字符")
    return value


def _letters(value: Any, what: str) -> str:
    if not LATIN.fullmatch(value := text(value, what, needed=False)):
        raise NotALists(f"{what}只能用小写字母")
    return value


def _dict(value: Any, what: str, most: int) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > most:
        raise NotALists(f"{what}的格式不对")
    return value


def _list(value: Any, what: str, most: int) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > most:
        raise NotALists(f"{what}的格式不对")
    return value


def _proper(value: Any) -> dict[str, str | None]:
    """At least two letters: one alone would be found inside of everything."""
    found: dict[str, str | None] = {}
    for wrong, right in _dict(value, "改正的说法", MOST_WORDS).items():
        if len(wrong := text(wrong, "要改正的说法")) < 2:
            raise NotALists(f"“{wrong}”只有一个字，会改到不该改的地方")
        found[wrong] = None if right is None else text(right, f"“{wrong}”的说法")
    return found


def _glossary(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or not isinstance(value.get("edition"), int):
        raise NotALists("词库里没有词典")
    words: dict[str, Any] = {"edition": value["edition"], "proper": _proper(value.get("proper"))}
    for kind in WORDS:
        rows = _list(value.get(kind), "词典", MOST_WORDS)
        if not all(isinstance(row, list) and len(row) == 3 for row in rows):
            raise NotALists("词典的格式不对")
        words[kind] = [[text(ja, "词条"), text(zh, f"“{ja}”的译文", needed=False), text(note, f"“{ja}”的说明", LONGEST_NOTE, needed=False)]
                       for ja, zh, note in rows]
    return words


def _details(row: dict[str, Any], name: str) -> dict[str, Any]:
    """What is said of a member, in the files or in a change; what is not known here is left out."""
    found: dict[str, Any] = {}
    if "name" in row:
        found["name"] = text(row["name"], "成员的名字")
        if flat(found["name"]) != name or len(found["name"].split()) > 2:
            raise NotALists(f"“{name}”的名字不对")
    for field, what in (("cn", "中文名"), ("kana", "读音")):
        if field in row:
            found[field] = text(row[field], f"{name}的{what}")
    if "latin" in row:
        found["latin"] = _letters(row["latin"], f"{name}的罗马字")
    for field, what in (("pinyin", "拼音"), ("initials", "拼音首字母")):
        if field in row:
            found[field] = [_letters(word, f"{name}的{what}") for word in _list(row[field], what, MOST_OF_ONE)]
    if "zh" in row:
        found["zh"] = [text(word, f"{name}的中文名") for word in _list(row["zh"], "中文名", MOST_OF_ONE)]
    if "service" in row:
        if row["service"] not in SERVICES:
            raise NotALists(f"不知道{name}是哪个团体的")
        found["service"] = row["service"]
    if "generation" in row:
        if not isinstance(row["generation"], int) or not 0 <= row["generation"] <= 99:
            raise NotALists(f"{name}的期数不对")
        found["generation"] = row["generation"]
    if "graduated" in row:
        found["graduated"] = row["graduated"] is True
    return found


def _called(value: Any, name: str) -> dict[str, list[str]]:
    return {text(word, f"{name}的叫法"): [_letters(typed, f"{name}的叫法的字母") for typed in _list(letters, "叫法的字母", 6)]
            for word, letters in _dict(value, f"{name}的叫法", MOST_OF_ONE).items()}


def _people(value: Any) -> dict[str, dict[str, Any]]:
    people = {}
    for row in _list(value, "成员", MOST_PEOPLE):
        name = flat(text(row.get("name") if isinstance(row, dict) else None, "成员的名字"))
        details = _details(row, name)
        if not {"name", "cn", "service", "kana", "generation"} <= details.keys():
            raise NotALists(f"{name}的资料不完整")
        nicknames = [text(word, f"{name}的爱称") for word in _list(row.get("nicknames"), "爱称", MOST_OF_ONE)]
        people[name] = {"latin": "", "pinyin": [], "initials": []} | details | {"nicknames": nicknames, "called": _called(row.get("called"), name)}
    return people


def checked(value: Any) -> Changes:
    """The changes, each looked through."""
    value = _dict(value, "改动", 10)
    words: dict[str, Any] = {}
    for ja, word in _dict(value.get("words"), "改动", MOST_WORDS).items():
        ja = text(ja, "词条")
        if word is not None and not isinstance(word, dict):
            raise NotALists("改动的格式不对")
        if word is not None and word.get("kind") not in WORDS:
            continue  # of a kind that came later
        words[ja] = word and {
            "zh": text(word.get("zh", ""), f"“{ja}”的译文", needed=word["kind"] == "term"), "kind": word["kind"],
            "note": text(word.get("note", ""), f"“{ja}”的说明", LONGEST_NOTE, needed=False),
        }
    people: dict[str, Any] = {}
    for name, change in _dict(value.get("people"), "改动", MOST_PEOPLE).items():
        change = _dict(change, "改动", 40)
        details = _details(change, name := text(name, "成员的名字"))
        if nicknames := _dict(change.get("nicknames"), "爱称", MOST_OF_ONE):
            details["nicknames"] = {text(word, f"{name}的爱称"): there is True for word, there in nicknames.items()}
        if called := _dict(change.get("called"), "叫法", MOST_OF_ONE):
            gone = {text(word, "叫法"): False for word, letters in called.items() if letters is False}
            details["called"] = _called({word: letters for word, letters in called.items() if letters is not False}, name) | gone
        people[name] = details
    return {"words": words, "people": people, "proper": _proper(value.get("proper"))}
