"""Names that stay the way they are when a text is translated.

A translation service likes to put 『シンクロニシティ』 or 乃木坂工事中 into Chinese, or
writes 遠藤 as 远藤.  So the names that are in a text are pointed out to it, and its
answer is looked through for them.  Which names there are is in the dictionary, see
glossary.py; the names of members, and whatever is in the official schedule and the
news, the program adds by itself.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Iterable

from . import lists
from .basics import same_letters
from .glossary import Glossary
from .people import member_of


SHORT_NICKNAME = 3  # shorter ones may be a part of any word: なぎ is also in つなぎ
AFTER_A_NAME = r"(?=さん|ちゃん|くん|先輩|さま|様|キャプテン)"
FONDLY = "ちゃん"
OPEN, CLOSE = "「『“\"", "」』”\""
KANJI = re.compile("[㐀-鿿]")
QUOTED = re.compile(r"[「『]([^「」『』\n]{2,40})[」』]")


@dataclass
class Found:
    """What a text has in it that the translator has to know about."""

    names: list[str] = field(default_factory=list)  # as they are written there
    nicknames: dict[str, tuple[str, ...]] = field(default_factory=dict)  # and who is called that
    usual: dict[str, str] = field(default_factory=dict)  # what fans say, and how it is usually put
    own: dict[str, str] = field(default_factory=dict)  # what the user wants to have


def plain(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


def _pattern(name: str) -> str:
    return r"\s*".join({"!": "[!！]", "?": "[?？]", "&": "[&＆]"}.get(letter) or re.escape(letter) for letter in plain(name))


def _one_of(names: Iterable[str]) -> str:
    """The longest name counts.  Those with the same first letter are together, which is much faster."""
    together: dict[str, list[str]] = {}
    for name in sorted(names, key=lambda name: (-len(name), name)):
        if plain(name):
            together.setdefault(plain(name)[0], []).append(name)
    return "|".join(f"(?={_pattern(first)})(?:{'|'.join(map(_pattern, same))})" for first, same in together.items()) or "(?!)"


@lru_cache(maxsize=4)
def _finder(quoted: tuple[str, ...], anywhere: tuple[str, ...], short: tuple[str, ...]) -> re.Pattern[str]:
    """Songs may be ordinary words, such as 歩道橋, so they only count between quotation marks."""
    return re.compile(
        f"(?<=[{OPEN}])(?:{_one_of(quoted)})(?=[{CLOSE}])|(?:{_one_of(anywhere)})|(?:{_one_of(short)}){AFTER_A_NAME}"
    )


@lru_cache(maxsize=4)
def _sorted_out(more: tuple[str, ...], entries: tuple[tuple[str, str], ...]) -> re.Pattern[str]:
    """「X」 in the list of names is only found between quotation marks."""
    quoted, anywhere, short = {}, {}, {}
    for ja, kind in entries:
        where = quoted if kind == "song" else short if kind == "nickname" and len(ja) < SHORT_NICKNAME else anywhere
        where[ja] = None
    for name in more:
        if name.startswith("「"):
            quoted[name.strip("「」")] = None
        elif len("".join(name.split())) > 1:
            anywhere[name] = None
            if len(name.split()) == 2 and KANJI.match(name):  # 賀喜 遥香 is also 賀喜さん and 遥香ちゃん
                short |= dict.fromkeys(name.split())
    return _finder(tuple(quoted), tuple(anywhere), tuple(short))


def usual_glossary() -> Glossary:
    return _usual(lists.now())


@lru_cache(maxsize=1)
def _usual(_now: lists.Lists) -> Glossary:
    return Glossary()


def look(text: str, more: Iterable[str] = (), glossary: Glossary | None = None) -> Found:
    """Everything of the dictionary and of the names that is in a text."""
    glossary = glossary or usual_glossary()
    found, flat = Found(), plain(text)
    own = {ja: zh for ja, zh in glossary.words.items() if glossary.entries[ja].kind != "song" and plain(ja) in flat}
    finder = _sorted_out(tuple(more), tuple((entry.ja, entry.kind) for entry in glossary.entries.values() if entry.kind != "called"))
    for match in finder.finditer(text):
        written = match[0].strip()
        entry = glossary.written(plain(written))
        if entry and entry.own and entry.zh:
            own[entry.ja] = entry.zh
        elif entry and entry.zh:
            found.usual[entry.ja] = entry.zh
        elif entry and entry.kind == "nickname":
            found.nicknames[written] = entry.who
        elif text.startswith(FONDLY, match.end()) and (who := [name for name in member_of(written) if written in name.split()]):
            found.nicknames[written + FONDLY] = tuple(who)
        elif written not in found.names:
            found.names.append(written)
    # A word of the user counts more than any longer name it is a part of.
    found.names = [name for name in found.names if not any(plain(ja) in plain(name) for ja in own)]
    found.nicknames = {name: who for name, who in found.nicknames.items() if not any(plain(ja) in plain(name) for ja in own)}
    found.usual = {ja: zh for ja, zh in found.usual.items() if not any(plain(mine) in plain(ja) for mine in own)}
    found.own = {ja: own[ja] for ja in glossary.words if ja in own}
    return found


def names_in(text: str, more: Iterable[str] = (), glossary: Glossary | None = None) -> list[str]:
    """The names in a text as they are written there, without those the user has a word of their own for."""
    return look(text, more, glossary).names


def mended(names: Iterable[str], translation: str) -> str:
    """Names that only came back in simplified characters are put right again."""
    for name in names:
        if len(name) < 2:
            continue  # 桜 may as well be the tree
        simple, wanted = same_letters(translation), same_letters("".join(name.split()))
        place = simple.find(wanted)
        while place >= 0:
            translation = translation[:place] + "".join(name.split()) + translation[place + len(wanted):]
            place = simple.find(wanted, place + len(wanted))
    return translation


def lost(names: Iterable[str], translation: str) -> list[str]:
    """Names of the original that are not in the translation any more."""
    written = plain(translation).casefold()
    return [name for name in names if plain(name).casefold() not in written]


def titles_in(text: str) -> list[str]:
    """What is between quotation marks in a headline, the way it goes into the list of names."""
    return [f"「{title.strip()}」" for title in QUOTED.findall(text) if title.strip()]
