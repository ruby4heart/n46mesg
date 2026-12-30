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

from answering.glossary import KINDS, Glossary, built_in, from_words
from answering.people import also_known_as, member_of, people, plain_word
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
        return {"own": from_words(words), "hidden": []}
    own, hidden = dictionary.get("own"), dictionary.get("hidden")
    return {
        "own": [item for item in own if isinstance(item, dict)] if isinstance(own, list) else [],
        "hidden": [str(ja) for ja in hidden] if isinstance(hidden, list) else [],
    }


def merged(right: Saved, other: Saved) -> Saved:
    """Two dictionaries of the same user; the right one counts where both say something."""
    own = {item.get("ja"): item for item in [*right["own"], *other["own"]][::-1]}
    said = {item.get("ja") for item in right["own"]}
    hidden = dict.fromkeys([*right["hidden"], *(ja for ja in other["hidden"] if ja not in said)])
    return {"own": [own[ja] for ja in list(own)[::-1] if ja not in hidden], "hidden": list(hidden)}


@lru_cache(maxsize=2)
def _glossary(saved: str) -> Glossary:
    parts = json.loads(saved)
    return Glossary(parts["own"], parts["hidden"])


class WordBook:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.before = path.with_name("wording.json")  # of older versions; it stays the way it is
        self.lock = threading.Lock()

    def saved(self) -> Saved:
        dictionary = _saved(self.path)
        return understood(dictionary, None if isinstance(dictionary, dict) else _saved(self.before))

    def glossary(self) -> Glossary:
        return _glossary(json.dumps(self.saved(), ensure_ascii=False))

    def words(self) -> dict[str, str]:
        return self.glossary().words

    def listing(self) -> dict[str, Any]:
        """Everything for the page, what the user has added first."""
        glossary, known = self.glossary(), built_in()
        return {
            "kinds": KINDS, "hidden": len(glossary.hidden), "words": glossary.words,
            "entries": [
                {
                    "ja": entry.ja, "zh": entry.zh, "kind": entry.kind, "who": list(entry.who), "note": entry.note,
                    "own": entry.own, "changed": entry.own and entry.ja in known,
                }
                for entry in glossary.entries.values()
            ],
        }

    def change(self, body: dict[str, Any]) -> dict[str, Any]:
        """Add or change one entry, take one out, or have one as it was."""
        ja, zh, old = (" ".join(str(body.get(name) or "").split()) for name in ("ja", "zh", "old"))
        with self.lock:
            saved = self.saved()
            own = {item["ja"]: item for item in Glossary(saved["own"]).own}
            hidden = dict.fromkeys(saved["hidden"])
            if body.get("restore_all") is True:
                hidden = {}
            elif not ja:
                raise DownloadError("请先填写日文")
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
                if len(own) > MOST:
                    raise DownloadError(f"最多自己加 {MOST} 条，请先删掉几条用不到的")
            atomic_write_json(self.path, {"own": list(own.values()), "hidden": list(hidden)})
        return self.listing()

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
        entry: dict[str, Any] = {"ja": ja, "zh": zh, "kind": kind}
        if kind == "nickname":
            entry["who"] = members or (list(known.who) if known else [])
        return entry

    def rule(self, text: str, *, into_japanese: bool = False) -> str:
        """What the translator is told, only as far as it has to do with this text."""
        glossary = self.glossary()
        words = glossary.in_japanese if into_japanese else glossary.words
        return word_rule({word: meaning for word, meaning in words.items() if word in text})

    def known_as(self) -> dict[str, list[str]]:
        """All that leads to each member, for looking somebody up in the page."""
        found = {name: also_known_as(name) for name in people()}
        for nickname, members in self.glossary().nicknames.items():
            for member in members:
                found.setdefault("".join(member.split()), []).append(plain_word(nickname))
        return found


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
NAMES = KnownNames()
RULES = Wording(BOOK.glossary, NAMES.all)
