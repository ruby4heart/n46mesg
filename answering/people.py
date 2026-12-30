"""Who is meant when somebody only types a nickname, a reading or a few letters.

さくちゃん, 遠藤, えんどう, 远藤樱, 小樱, yuanteng, endo and yty all lead to 遠藤 さくら.  The
names of the members come from the lists on the official sites, the nicknames from
what the members and the fans use (December 2026).  "cn" is the name on the official
sites in 简体中文 (December 2026), in the usual characters: 川崎 for 川﨑, 冈本姬奈 for 冈本姫奈.
Five who left before have none there with kana in their name; theirs is the one of the
Chinese Wikipedia.  Other ways to write it are in "zh".  What only Chinese fans call a
member is in "called", each with how it is typed in letters: 小小樱 is also xxy.  The user
can add nicknames, take them away, and write the Chinese name differently.
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from os.path import commonprefix
from pathlib import Path
from typing import Any, Iterable, Mapping, NamedTuple

from .basics import plain_name, same_letters


GENERATIONS = {letter: number for number, letter in enumerate("一二三四五六", 1)}
GENERATION = re.compile(r"([1-9]|[一二三四五六])\s*期生?")
GROUP = re.compile(r"(乃木坂|日向坂)(?:46|四十六)?")
CALLED = re.compile(r"(?:さん|ちゃん|さま|様|くん|酱|桑|宝宝|宝|chan)$", re.IGNORECASE)  # つついさん is つつい
FAMILIAR = re.compile(r"^[小阿](?=.)|^(.)(?=\1$)")  # 小樱, 阿和, 彩彩
# What a Chinese keyboard offers for these, besides kanji.json, by which files are named.
WRITTEN = {"増": "增", "戸": "户", "冨": "富", "於": "于", "眞": "真", "宮": "宫", "羅": "罗", "塚": "冢", "之": "の"}
LONG = str.maketrans("", "", "ー〜～~・.·'’\"-_")
EXACT, SHORT, PART = range(3)  # how well a name fits; only the best ones count
KANA = re.compile(r"[ぁ-ゖァ-ヺー]")
SOUNDS = {
    kana: latin for row in (
        "あいうえお a i u e o", "かきくけこ ka ki ku ke ko", "さしすせそ sa shi su se so", "たちつてと ta chi tsu te to",
        "なにぬねの na ni nu ne no", "はひふへほ ha hi fu he ho", "まみむめも ma mi mu me mo", "やゆよ ya yu yo",
        "らりるれろ ra ri ru re ro", "わをん wa o n", "がぎぐげご ga gi gu ge go", "ざじずぜぞ za ji zu ze zo",
        "だぢづでど da ji zu de do", "ばびぶべぼ ba bi bu be bo", "ぱぴぷぺぽ pa pi pu pe po",
    ) for kana, latin in zip(row.split()[0], row.split()[1:])
}
SMALL = dict(zip("ゃゅょぁぃぅぇぉ", "auoaiueo"))


@lru_cache(maxsize=1)
def people() -> dict[str, dict[str, Any]]:
    """Every member there has been, by the name without spaces."""
    rows = json.loads((Path(__file__).resolve().parent / "people.json").read_text(encoding="utf-8"))
    return {"".join(row["name"].split()): row for row in rows}


def plain_word(text: str) -> str:
    """What is compared: no matter if かっきー, カッキー or かっき, 齋藤 or 斋藤, 佐々木 or 佐佐木, Endo or endou."""
    text = plain_name(unicodedata.normalize("NFKC", text)).translate(LONG).translate(str.maketrans(WRITTEN))
    text = re.sub(r"(.)々", r"\1\1", text)
    text = "".join(chr(ord(letter) - 0x60) if "ァ" <= letter <= "ヶ" else letter for letter in text)
    return re.sub(r"ou|oo|uu", lambda found: found[0][0], text) if text.isascii() else text


def _of(name: str) -> dict[str, Any]:
    return people().get("".join(name.split()), {})


def _in_letters(word: str) -> str:
    """かっきー is kakki, as far as it is written in kana."""
    letters = ""
    for kana in word:
        if kana in SMALL and letters:
            stem = letters[:-1]
            letters = stem + ("y" if kana in "ゃゅょ" and not stem.endswith(("sh", "ch", "j")) else "") + SMALL[kana]
        elif kana in SOUNDS:
            sound = SOUNDS[kana]
            letters = letters[:-1] + sound[0] + sound if letters.endswith("っ") else letters + sound
        elif kana == "っ":
            letters += kana
        else:
            return ""
    return letters.replace("っ", "")


def _ways(nickname: str, typed: Iterable[str] = ()) -> frozenset[str]:
    """How a nickname may be written, in kana or in letters."""
    word = plain_word(nickname)
    return frozenset(filter(None, (word, *map(plain_word, (_in_letters(word), *typed)))))


class Known(NamedTuple):
    names: frozenset[str]  # the ways to write a name or a half of it
    first: frozenset[str]  # its first letters
    nicknames: dict[str, frozenset[str]]  # by the word for comparing, how each may be written


@lru_cache(maxsize=1024)
def _known_as(name: str) -> Known:
    row = _of(name)
    names = [name, row.get("name", ""), row.get("cn", ""), row.get("kana", ""), row.get("latin", ""), *row.get("zh", ()), *row.get("pinyin", ())]
    full = {plain_word(word) for text in names for word in (text, *text.split())}
    nicknames: dict[str, Iterable[str]] = dict.fromkeys(row.get("nicknames", ()), ()) | row.get("called", {})
    return Known(
        frozenset(filter(None, full)), frozenset(row.get("initials", ())),
        {plain_word(nickname): _ways(nickname, typed) for nickname, typed in nicknames.items()},
    )


class Nicknames:
    """What the user has made of the nicknames: {nickname: the members who are called that}.

    A nickname that is in there does not lead to anybody else any more, and with nobody
    behind it, it leads nowhere.
    """

    def __init__(self, own: Mapping[str, Iterable[str]] | None = None) -> None:
        self.changed = {plain_word(nickname) for nickname in own or {}}
        self.members: dict[str, set[str]] = {}
        for nickname, members in (own or {}).items():
            for member in members:
                self.members.setdefault(plain_name(member), set()).update(_ways(nickname))

    def of(self, name: str) -> set[str]:
        """All words a member can be found by, without the first letters of the name."""
        known = _known_as(name)
        usual = (ways for nickname, ways in known.nicknames.items() if nickname not in self.changed)
        return set(known.names).union(*usual, self.members.get(plain_name(name), ()))


def also_known_as(name: str, own: Mapping[str, Iterable[str]] | None = None) -> list[str]:
    """All that leads to a member, for the page, which does the comparing by itself."""
    words = Nicknames(own).of(name)
    return [*sorted(words), *sorted(_known_as(name).first - words)]


def _fits(name: str, wanted: str, nicknames: Nicknames) -> int | None:
    words = nicknames.of(name)
    if wanted in words:
        return EXACT
    if wanted in _known_as(name).first:
        return SHORT
    if wanted in plain_word(name) or len(wanted) >= (3 if wanted.isascii() else 2) and any(word.startswith(wanted) for word in words):
        return PART
    return None


def meant(typed: str, names: Iterable[str], own: Mapping[str, Iterable[str]] | None = None) -> list[str]:
    """Those of the names that fit best; several if it may be more than one, all if nothing was typed.

    Besides a name it may be a group, a generation, or several names with spaces.
    `own` is what the user has made of the nicknames, see Nicknames.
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
    nicknames = Nicknames(own)

    def best(typed: str) -> list[str]:
        def closest(word: str, *enough: int) -> list[str]:
            found = {name: _fits(name, word, nicknames) for name in names} if word else {}
            fit = min((fit for fit in found.values() if fit in enough), default=None)
            return [name for name in names if found[name] == fit] if fit is not None else []

        bare = CALLED.sub("", typed.strip())
        return (
            closest(plain_word(typed), EXACT, SHORT, PART) or closest(plain_word(bare), EXACT, SHORT, PART)
            or closest(plain_word(FAMILIAR.sub("", bare)), EXACT)
        )

    if (found := best(typed)) or len(typed.split()) < 2:
        return found
    several = [best(word) for word in typed.split()]
    return [name for name in names if any(name in found for found in several)] if all(several) else []


def member_of(typed: str, own: Mapping[str, Iterable[str]] | None = None) -> list[str]:
    """The members a name leads to, whether there is anything of them here or not."""
    return meant(typed, (row["name"] for row in people().values()), own) if plain_word(typed) else []


def called(typed: str, names: Iterable[str], own: Mapping[str, Iterable[str]] | None = None) -> list[str]:
    """Those who are called exactly this, for a search that looks at what was written as well."""
    word, nicknames = plain_word(typed), Nicknames(own)
    return [name for name in names if word and word in nicknames.of(name)]


def halves(name: str, chinese: str = "") -> tuple[tuple[str, str], tuple[str, str]]:
    """Family name and given name, each in Chinese and in kana; `chinese` is how the user writes the name."""
    row = _of(name)
    family, _, given = (chinese or row.get("zh", [""])[0]).partition(" ")
    if not given:
        cut, whole = len(row["name"].split()[0]), chinese or row["cn"]
        family, given = whole[:cut], whole[cut:] or whole
    kana = row["kana"].split()
    return (family, kana[0]), (given if len(given) < 4 else given[:2], kana[-1])


def in_chinese(name: str, nickname: str, chinese: str = "") -> list[str]:
    """What a nickname is in Chinese: なぎちゃん of 井上 和 is 和酱 or 小和, よだちゃん of 与田 祐希 is 与田酱."""
    family, given = halves(name, chinese)
    bare = CALLED.sub("", nickname)
    if bare in (written := _of(name)["name"].split()):
        return [f"{family[0]}酱"] if written.index(bare) == 0 else [f"{given[0]}酱", f"小{given[0]}"]
    if bare and not KANA.search(bare) and not bare.isascii():
        return [same_letters(bare) if bare == nickname else f"{same_letters(bare)}酱"]
    alike = [len(commonprefix((plain_word(bare), kana))) for _, kana in (family, given)]
    return [f"{family[0]}酱"] if alike[0] > alike[1] else [f"{given[0]}酱", f"小{given[0]}"]


def in_japanese(text: str, to: str = "", called: Iterable[str] = (), chinese: Mapping[str, str] | None = None) -> dict[str, str]:
    """The other way round, for a letter: the Chinese nicknames in it, and what they are in Japanese.

    `called` is what the member is called whom the letter is for.  Nobody else is looked for
    by such words, because 少年 or 苹果 may mean what they say.  `chinese` are the names
    the user writes differently.
    """
    found: dict[str, dict[str, str]] = {}
    for name, row in people().items():
        nickname = next(iter(row.get("nicknames", ())), "")
        nickname = f"{nickname}ちゃん" if f"{nickname}ちゃん" in row.get("nicknames", ()) else nickname
        family, given = halves(name, (chinese or {}).get(name, ""))
        words = (f"{given[0]}酱", f"小{given[0]}", f"{given[0]}宝", f"{family[0]}酱", *(called if name == "".join(to.split()) else ()))
        for word in words if nickname else ():
            if word in text:
                found.setdefault(word, {})[name] = nickname
    to = "".join(to.split())
    return {
        word: who[to] if to in who else "或".join(f"{nickname}（{name}）" for name, nickname in who.items()) for word, who in found.items()
    }


def concerns(chosen: Iterable[str], member: str, text: str = "") -> bool:
    """Whether something is of one of the chosen members, or says a name of theirs; everything is if there is no choice."""
    names = [plain_name(name) for name in chosen]
    return not names or plain_name(member) in names or any(name in plain_name(text) for name in names if text)


def current(names: Iterable[str]) -> list[str]:
    """Without those who have graduated, whose blogs are not on the official site any more."""
    return [name for name in names if (row := _of(name)) and not row.get("graduated")]


def service_of_member(name: str) -> str:
    return _of(name).get("service", "")
