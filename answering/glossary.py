"""The dictionary: nicknames, songs, programmes, and what fans say.

What is built in is in glossary.json, the nicknames come from people.json.  An entry
without a translation stays the way it is in Japanese.  What only Chinese fans call a
member is for looking somebody up and has nothing to do with translations.  The user
can change every entry, take it out, and add others, and write the Chinese name of a
member differently; only that is saved, so the built-in ones can get better with the
next version.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, replace
from functools import cached_property, lru_cache
from typing import Any, Iterable, Mapping

from . import lists
from .people import halves, people


KINDS = {"nickname": "日文爱称", "called": "中文叫法", "song": "歌曲", "show": "节目和活动", "term": "用语"}
NAMES = ("nickname", "called")  # these belong to members
# What many fans write as well, for letters.  A translation never says it like this.
ALSO_WRITTEN = {
    "咪咕力": "ミーグリ", "线下咪咕力": "リアルミーグリ", "爱豆": "アイドル", "饭撒": "ファンサ", "C位": "センター", "打call": "コール",
    "个握": "個握", "全握": "全握", "千秋乐": "千秋楽", "生诞祭": "生誕祭", "完售": "完売", "生写": "生写真", "选拔": "選抜",
    "表题曲": "表題曲", "座长": "座長", "神应对": "神対応", "单推": "単推し", "神推": "神推し", "箱推": "箱推し", "同担": "同担",
    "入坑": "沼落ち", "远征": "遠征", "中心位": "センター", "售罄": "完売", "主打歌": "表題曲", "应援口号": "コール",
}


@dataclass(frozen=True)
class Entry:
    ja: str
    zh: str = ""  # empty if it is not translated
    kind: str = "term"
    who: tuple[str, ...] = ()  # the members with this nickname
    note: str = ""
    own: bool = False  # of the user, whether new or changed


def built_in() -> dict[str, Entry]:
    """What everybody has, from the program or a newer list of a server; the user has not changed it."""
    return _entries(lists.now())


@lru_cache(maxsize=2)
def _entries(now: lists.Lists) -> dict[str, Entry]:
    entries: dict[str, Entry] = {}
    for kind, field in (("called", "called"), ("nickname", "nicknames")):
        for row in now.people.values():
            for nickname in row.get(field, ()):
                before = entries.get(nickname)
                others = before.who if before and before.kind == kind else ()
                # 小小樱 is often typed as xxy.
                letters = [typed for typed in row["called"][nickname] if len(typed) <= len(nickname)] if kind == "called" else ()
                entries[nickname] = Entry(nickname, kind=kind, who=(*others, row["name"]), note="".join(letters))
    for kind in ("term", "show", "song"):
        entries |= {ja: Entry(ja, zh, kind, note=note) for ja, zh, note in now.glossary[kind]}
    return entries


def _plain(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


class Glossary:
    """What is built in, with what the user has made of it."""

    def __init__(
        self, own: Iterable[dict[str, Any]] = (), hidden: Iterable[str] = (), names: Mapping[str, str] | None = None
    ) -> None:
        known_words = built_in()
        # How the user writes the name of a member in Chinese, by the name without spaces.
        self.names = {name: zh for name, zh in (names or {}).items() if name in people() and isinstance(zh, str) and zh.strip()}
        mine: dict[str, Entry] = {}
        for item in own:
            ja, kind = str(item.get("ja") or "").strip(), str(item.get("kind") or "term")
            if not ja:
                continue
            who = item.get("who") if isinstance(item.get("who"), (list, tuple)) else ()
            entry = Entry(ja, str(item.get("zh") or "").strip(), kind if kind in KINDS else "term", tuple(map(str, who)), own=True)
            known = known_words.get(ja)
            mine[ja] = replace(entry, note=known.note, who=entry.who or known.who) if known else entry
        away = {str(ja) for ja in hidden}
        self.hidden = tuple(ja for ja in known_words if ja in away and ja not in mine)
        self.taken_out = {ja: known_words[ja] for ja in self.hidden}
        self.entries = mine | {ja: entry for ja, entry in known_words.items() if ja not in mine and ja not in away}

    @property
    def own(self) -> list[dict[str, Any]]:
        """As it is saved, the newest first."""
        return [
            {"ja": entry.ja, "zh": entry.zh, "kind": entry.kind} | ({"who": list(entry.who)} if entry.who else {})
            for entry in self.entries.values() if entry.own
        ]

    @cached_property
    def words(self) -> dict[str, str]:
        """What the user wants to have translated in a certain way."""
        return {entry.ja: entry.zh for entry in self.entries.values() if entry.own and entry.zh and entry.kind != "called"}

    @cached_property
    def nicknames(self) -> dict[str, tuple[str, ...]]:
        """What the user has made of the nicknames, for looking a member up; nobody is behind those taken out."""
        found: dict[str, tuple[str, ...]] = {ja: () for ja, entry in self.taken_out.items() if entry.kind in NAMES}
        for entry in self.entries.values():
            if entry.own and entry.kind in NAMES and entry.who:
                for word in filter(None, (entry.ja, entry.zh)):
                    found[word] = tuple(dict.fromkeys((*found.get(word, ()), *entry.who)))
        for name, zh in self.names.items():
            for word in {zh, halves(name, zh)[1][0]}:
                found[word] = tuple(dict.fromkeys((*found.get(word, ()), people()[name]["name"])))
        return found

    @cached_property
    def called(self) -> dict[str, list[str]]:
        """What Chinese fans call each member, the words of the user first."""
        found: dict[str, list[str]] = {}
        for entry in self.entries.values():
            for name in entry.who if entry.kind == "called" else ():
                found.setdefault("".join(name.split()), []).append(entry.ja)
        return found

    def fitting(self, name: str) -> list[str]:
        """Those that read well in a translation: 小小樱 for 川崎樱, but not 嫂子 unless the user has added it."""
        chinese = set(self.names.get(name) or people().get(name, {}).get("cn", ""))
        return [word for word in self.called.get(name, ()) if self.entries[word].own or chinese & set(word)]

    @cached_property
    def _written(self) -> dict[str, Entry]:
        return {_plain(ja): entry for ja, entry in self.entries.items()}

    def written(self, name: str) -> Entry | None:
        """The entry for a name, however wide its letters are."""
        return self._written.get(_plain(name))

    @cached_property
    def in_japanese(self) -> dict[str, str]:
        """The other way round, for letters: 见面会 is ミーグリ, the shortest way to say it."""
        words = {
            entry.zh: entry.ja for entry in sorted(self.entries.values(), key=lambda entry: -len(entry.ja))
            if entry.zh and not entry.own and len(entry.zh) > 1 and "（" not in entry.zh
        }
        return ALSO_WRITTEN | words | {zh: ja for ja, zh in self.words.items()}


def from_words(words: Any) -> list[dict[str, Any]]:
    """The plain list {Japanese: Chinese} that versions before 2.0 had."""
    if not isinstance(words, dict):
        return []
    known = built_in()
    return [
        {"ja": str(ja).strip(), "zh": str(zh).strip(), "kind": known[ja].kind if ja in known else "term"}
        for ja, zh in words.items() if str(ja).strip() and str(zh).strip()
    ]
