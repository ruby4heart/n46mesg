"""Who is meant when somebody only types a nickname, a reading or a few letters.

さくちゃん, 遠藤, えんどう, 远藤樱, yuanteng, endo and yts all lead to 遠藤 さくら.  The
names of the members come from the lists on the official sites, the nicknames from
what the members and the fans use (December 2026); the user can add more of them.
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping

from .basics import plain_name


GENERATIONS = {letter: number for number, letter in enumerate("一二三四五六", 1)}
GENERATION = re.compile(r"([1-9]|[一二三四五六])\s*期生?")
GROUP = re.compile(r"(乃木坂|日向坂)(?:46|四十六)?")
CALLED = re.compile(r"(?:さん|ちゃん|さま|様|くん|酱|桑)$")  # つついさん is つつい
LONG = str.maketrans("", "", "ー〜～~・.·'’\"-_")
EXACT, SHORT, PART = range(3)  # how well a name fits; only the best ones count


@lru_cache(maxsize=1)
def people() -> dict[str, dict[str, Any]]:
    """Every member there has been, by the name without spaces."""
    rows = json.loads((Path(__file__).resolve().parent / "people.json").read_text(encoding="utf-8"))
    return {"".join(row["name"].split()): row for row in rows}


def plain_word(text: str) -> str:
    """What is compared: no matter if かっきー, カッキー or かっき, 齋藤 or 斋藤, Endo or endou."""
    text = plain_name(unicodedata.normalize("NFKC", text)).translate(LONG)
    text = "".join(chr(ord(letter) - 0x60) if "ァ" <= letter <= "ヶ" else letter for letter in text)
    return re.sub(r"ou|oo|uu", lambda found: found[0][0], text) if text.isascii() else text


def _of(name: str) -> dict[str, Any]:
    return people().get("".join(name.split()), {})


@lru_cache(maxsize=1024)
def _known_as(name: str) -> tuple[frozenset[str], frozenset[str]]:
    """The ways to write a name or a half of it, and its first letters."""
    row = _of(name)
    names = [name, row.get("name", ""), row.get("kana", ""), row.get("latin", ""), *row.get("zh", ()), *row.get("pinyin", ())]
    full = {plain_word(word) for text in names for word in (text, *text.split())} | set(map(plain_word, row.get("nicknames", ())))
    return frozenset(filter(None, full)), frozenset(row.get("initials", ()))


def also_known_as(name: str) -> list[str]:
    """All that leads to a member, for the page, which does the comparing by itself."""
    full, first = _known_as(name)
    return [*sorted(full), *sorted(first - full)]


def _fits(name: str, wanted: str, own: frozenset[str]) -> int | None:
    full, first = _known_as(name)
    if wanted in own or wanted in full:
        return EXACT
    if wanted in first:
        return SHORT
    if wanted in plain_word(name) or len(wanted) >= (3 if wanted.isascii() else 2) and any(word.startswith(wanted) for word in full | own):
        return PART
    return None


def meant(typed: str, names: Iterable[str], own: Mapping[str, Iterable[str]] | None = None) -> list[str]:
    """Those of the names that fit best; several if it may be more than one, all if nothing was typed.

    Besides a name it may be a group, a generation, or several names with spaces.
    `own` are the nicknames of the user, each with the members who are called that.
    """
    names = list(dict.fromkeys(names))
    if found := GROUP.search(typed):
        service = {"乃木坂": "nogizaka", "日向坂": "hinatazaka"}[found[1]]
        names = [name for name in names if _of(name).get("service") == service]
        typed = typed.replace(found[0], " ")
    if found := GENERATION.search(typed):
        number = GENERATIONS.get(found[1]) or int(found[1])
        names = [name for name in names if _of(name).get("generation") == number]
        typed = typed.replace(found[0], " ")
    if not plain_word(typed):
        return names
    called: dict[str, set[str]] = {}
    for nickname, members in (own or {}).items():
        for member in members:
            called.setdefault(plain_name(member), set()).add(plain_word(nickname))

    def best(typed: str) -> list[str]:
        for word in dict.fromkeys((plain_word(typed), plain_word(CALLED.sub("", typed.strip())))):
            found = {name: _fits(name, word, frozenset(called.get(plain_name(name), ()))) for name in names} if word else {}
            closest = min((fit for fit in found.values() if fit is not None), default=None)
            if closest is not None:
                return [name for name in names if found[name] == closest]
        return []

    if (found := best(typed)) or len(typed.split()) < 2:
        return found
    several = [best(word) for word in typed.split()]
    return [name for name in names if any(name in found for found in several)] if all(several) else []


def member_of(typed: str, own: Mapping[str, Iterable[str]] | None = None) -> list[str]:
    """The members a name leads to, whether there is anything of them here or not."""
    return meant(typed, (row["name"] for row in people().values()), own) if plain_word(typed) else []


def called(typed: str, names: Iterable[str], own: Mapping[str, Iterable[str]] | None = None) -> list[str]:
    """Those who are called exactly this, for a search that looks at what was written as well."""
    word = plain_word(typed)
    members = {plain_name(member) for nickname, who in (own or {}).items() if plain_word(nickname) == word for member in who}
    return [name for name in names if word and (plain_name(name) in members or _fits(name, word, frozenset()) == EXACT)]


def concerns(chosen: Iterable[str], member: str, text: str = "") -> bool:
    """Whether something is of one of the chosen members, or says a name of theirs; everything is if there is no choice."""
    names = [plain_name(name) for name in chosen]
    return not names or plain_name(member) in names or any(name in plain_name(text) for name in names if text)


def current(names: Iterable[str]) -> list[str]:
    """Without those who have graduated, whose blogs are not on the official site any more."""
    return [name for name in names if (row := _of(name)) and not row.get("graduated")]


def service_of_member(name: str) -> str:
    return _of(name).get("service", "")
