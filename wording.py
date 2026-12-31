"""The dictionary of the user: how nicknames, songs, programmes and what fans say are translated.

And which names the program knows, so that they are not translated at all.
"""

from __future__ import annotations

import json
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable

from answering import lists
from answering.glossary import KINDS, NAMES as OF_MEMBERS, Glossary, built_in, from_words
from answering.online import OnlineWords
from answering.people import KANA, also_known_as, in_japanese, member_of, people
from answering.translating import Wording, word_rule
from app_paths import DATA_ROOT
from nogizaka_downloader import DownloadError, atomic_write_json

MOST = 1000  # of the user; they also go to a plugin that translates
LONGEST = 60
MOST_NAMES = 600  # the same
NAMES_SECONDS = 10 * 60
Saved = dict[str, Any]


def _saved(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def understood(dictionary: Any, words: Any) -> Saved:
    """What was saved: the file of today, or the plain list that versions before 2.0 had."""
    if not isinstance(dictionary, dict):
        return {"own": from_words(words), "hidden": [], "names": {}}
    own, hidden, names = (dictionary.get(part) for part in ("own", "hidden", "names"))
    return {
        "own": [item for item in own if isinstance(item, dict)] if isinstance(own, list) else [],
        "hidden": [str(ja) for ja in hidden] if isinstance(hidden, list) else [],
        "names": {str(name): str(zh) for name, zh in names.items()} if isinstance(names, dict) else {},
    }


def merged(right: Saved, other: Saved) -> Saved:
    """Two dictionaries of the same user; the right one counts where both say something."""
    own = {item.get("ja"): item for item in [*right["own"], *other["own"]][::-1]}
    said = {item.get("ja") for item in right["own"]}
    hidden = dict.fromkeys([*right["hidden"], *(ja for ja in other["hidden"] if ja not in said)])
    return {
        "own": [own[ja] for ja in list(own)[::-1] if ja not in hidden], "hidden": list(hidden), "names": other["names"] | right["names"],
    }


@lru_cache(maxsize=1)
def _members(now: lists.Lists) -> list[dict[str, Any]]:
    """Everybody a nickname can belong to, with the usual Chinese name, its first letters, and nagi or sakura."""
    return [
        {
            "name": row["name"], "usual": row["cn"], "short": next(iter(row["initials"]), ""), "latin": (row["latin"].split() or [""])[-1],
            "service": row["service"],
            "generation": row["generation"], "left": bool(row.get("graduated")),
        }
        for row in now.people.values()
    ]


@lru_cache(maxsize=2)
def _glossary(saved: str, _now: lists.Lists) -> Glossary:
    parts = json.loads(saved)
    return Glossary(parts["own"], parts["hidden"], parts["names"])


class WordBook:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.before = path.with_name("wording.json")  # of older versions; it stays the way it is
        self.lock = threading.Lock()

    def saved(self) -> Saved:
        dictionary = _saved(self.path)
        return understood(dictionary, None if isinstance(dictionary, dict) else _saved(self.before))

    def glossary(self) -> Glossary:
        return _glossary(json.dumps(self.saved(), ensure_ascii=False), lists.now())

    def words(self) -> dict[str, str]:
        return self.glossary().words

    def listing(self) -> dict[str, Any]:
        """Everything for the page, what the user has added first."""
        glossary, known = self.glossary(), built_in()
        return {
            "kinds": KINDS, "hidden": len(glossary.hidden), "words": glossary.words, "proper": lists.now().proper, "online": ONLINE.status(),
            "members": [member | {"zh": glossary.names.get("".join(member["name"].split()), member["usual"])} for member in _members(lists.now())],
            "entries": [
                {
                    "ja": entry.ja, "zh": entry.zh, "kind": entry.kind, "who": list(entry.who), "note": entry.note,
                    "own": entry.own, "changed": entry.own and entry.ja in known,
                }
                for entry in glossary.entries.values()
            ],
        }

    def change(self, body: dict[str, Any]) -> dict[str, Any]:
        """Add or change one entry, take one out, or have one as it was; or say what a member is called, or the name in Chinese."""
        ja, zh, old = (" ".join(str(body.get(name) or "").split()) for name in ("ja", "zh", "old"))
        with self.lock:
            saved = self.saved()
            own = {item["ja"]: item for item in Glossary(saved["own"]).own}
            hidden = dict.fromkeys(saved["hidden"])
            names = saved["names"]
            if body.get("restore_all") is True:
                hidden = {}
            elif body.get("member") and "chinese" in body:
                self._rename(names, body)
            elif body.get("member"):
                self._call(own, hidden, ja, body)
                own = {word: own[word] for word in sorted(own, key=lambda word: word != ja)}
            elif not ja:
                raise DownloadError("请先写上这个词")
            elif body.get("remove") is True or body.get("restore") is True:
                own.pop(ja, None)
                hidden.pop(ja, None)
                if body.get("remove") is True and ja in built_in():
                    hidden[ja] = None
            else:
                own = {ja: self._entry(ja, zh, body)} | {word: item for word, item in own.items() if word not in {ja, old}}
                hidden.pop(ja, None)
                if old and old != ja and old in built_in():
                    hidden[old] = None  # it is written differently now
            if len(own) > max(MOST, len(saved["own"])):
                raise DownloadError(f"最多自己加 {MOST} 条，请先删掉几条用不到的")
            atomic_write_json(self.path, {"own": list(own.values()), "hidden": list(hidden)} | ({"names": names} if names else {}))
        return self.listing()

    @staticmethod
    def _member(body: dict[str, Any]) -> str:
        if member := next(iter(member_of(str(body["member"]))), ""):
            return member
        raise DownloadError("没有找到这位成员")

    @classmethod
    def _rename(cls, names: dict[str, str], body: dict[str, Any]) -> None:
        """How the name is written in Chinese; nothing, or the usual one, takes the change back."""
        name = "".join(cls._member(body).split())
        written = " ".join(str(body["chinese"] or "").split())
        if len(written) > LONGEST:
            raise DownloadError(f"一条最多 {LONGEST} 个字")
        names.pop(name, None)
        if written and written != people()[name]["cn"]:
            names[name] = written

    @classmethod
    def _call(cls, own: dict[str, dict[str, Any]], hidden: dict[str, None], word: str, body: dict[str, Any]) -> None:
        """One more way to call a member, or one less; whoever else is called that stays."""
        if not word:
            raise DownloadError("请先写上叫法")
        if len(word) > LONGEST:
            raise DownloadError(f"一条最多 {LONGEST} 个字")
        member = cls._member(body)
        known = built_in().get(word)
        now = own.get(word) or (
            {"ja": word, "zh": known.zh, "kind": known.kind, "who": list(known.who)} if known and word not in hidden else {}
        )
        if now and now["kind"] not in OF_MEMBERS:
            raise DownloadError(f"“{word}”已经是词典里的{KINDS[now['kind']]}，换一个写法吧")
        who = [name for name in now.get("who", ()) if name != member] + ([] if body.get("remove") is True else [member])
        own.pop(word, None)
        hidden.pop(word, None)
        if known and set(who) == set(known.who) and not now.get("zh"):
            return  # as it is built in
        if who:
            kind = now.get("kind") or (known.kind if known else "nickname" if KANA.search(word) else "called")
            own[word] = {"ja": word, "zh": now.get("zh", ""), "kind": kind, "who": who}
        elif known:
            hidden[word] = None

    @staticmethod
    def _entry(ja: str, zh: str, body: dict[str, Any]) -> dict[str, Any]:
        known = built_in().get(ja)
        kind = str(body.get("kind") or (known.kind if known else "term"))
        if max(len(ja), len(zh)) > LONGEST:
            raise DownloadError(f"一条最多 {LONGEST} 个字，太长的句子不用放进来")
        if kind not in KINDS:
            raise DownloadError("没有这个分类")
        if not zh and not body.get("kind"):
            raise DownloadError("请填写要译成什么")
        who = body.get("who") if isinstance(body.get("who"), str) else ""
        members = [name for typed in who.replace("、", ",").replace("，", ",").split(",") if typed.strip() for name in member_of(typed)]
        if who.strip() and not members:
            raise DownloadError(f"没有找到叫“{who.strip()}”的成员")
        if len(members) > 6:
            raise DownloadError(f"“{who.strip()}”对应的成员太多了，请写全名")
        entry: dict[str, Any] = {"ja": ja, "zh": "" if kind == "called" else zh, "kind": kind}
        if kind in OF_MEMBERS:
            entry["who"] = members or (list(known.who) if known else [])
        if kind == "called" and not entry["who"]:
            raise DownloadError("请写上这是谁的叫法")
        return entry

    def rule(self, text: str, *, into_japanese: bool = False, to: str = "") -> str:
        """What the translator is told, only as far as it has to do with this text; `to` is whom a letter is for."""
        glossary = self.glossary()
        words = glossary.in_japanese if into_japanese else glossary.words
        words = {word: meaning for word, meaning in words.items() if word in text}
        if into_japanese:
            words = in_japanese(text, to, glossary.called.get("".join(to.split()), ()), glossary.names) | words
        return word_rule(words)

    def known_as(self) -> dict[str, list[str]]:
        """All that leads to each member, for looking somebody up in the page."""
        own = self.glossary().nicknames
        return {name: also_known_as(name, own) for name in people()}


class KnownNames:
    """Members, and programmes and titles from what the official sites have announced."""

    def __init__(self) -> None:
        self.sources: list[Callable[[], Iterable[str]]] = []  # the most important first
        self.lock = threading.Lock()
        self.found: tuple[str, ...] = ()
        self.until = 0.0

    def all(self) -> tuple[str, ...]:
        with self.lock:
            if time.monotonic() >= self.until:
                names: dict[str, None] = {}
                for source in self.sources:
                    try:
                        names |= dict.fromkeys(source())
                    except (OSError, ValueError, KeyError, DownloadError) as exc:
                        print(f"有些名字没有读到：{exc}")
                self.found, self.until = tuple(list(names)[:MOST_NAMES]), time.monotonic() + NAMES_SECONDS
            return self.found


BOOK = WordBook(DATA_ROOT / "state" / "dictionary.json")
ONLINE = OnlineWords(DATA_ROOT / "state" / "online-words.json")  # what BOOK is based on, if there is a server for it
NAMES = KnownNames()
RULES = Wording(BOOK.glossary, NAMES.all)


def good_translation(saved: Saved) -> Saved:
    """The translation of an article as it is shown.

    Earlier versions did not always put it well; what the user has written stays as it is.
    """
    if saved.get("edited"):
        return saved
    return {name: RULES.proper(text) if isinstance(text, str) else text for name, text in saved.items()}
