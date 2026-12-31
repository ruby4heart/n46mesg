"""The compressed copy that answers while the computer of the user is off.

The program packs it and the plugin in AstrBot reads it.  What resembles each
other lies together (all times, all texts, all translations), and a member's
year is one block: that way a message with its translation takes about 75 bytes
instead of 460.  A block is named after what is in it, so whatever has not
changed is never sent twice, and one that was damaged on the way is noticed.
"""

from __future__ import annotations

import bz2
import hashlib
import heapq
import json
import random
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from .basics import (
    JAPAN,
    SERVICES,
    UTC,
    DownloadError,
    format_timestamp,
    highlights,
    japan_day,
    parse_timestamp,
    plain_name,
    same_days,
)
from .sites import SOURCES


FORMAT = 1
BLOCK_NAME = re.compile(r"[0-9a-f]{32}")
LETTERS = {"text": "t", "photo": "p", "video": "v", "audio": "a"}
KINDS = {letter: kind for kind, letter in LETTERS.items()}
ONLY_THERE = "这个文件只在电脑上"
Rows = Iterable[dict[str, Any]]


# -- blocks -----------------------------------------------------------------


def block_name(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:32]


def as_bytes(values: Any) -> bytes:
    return json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()


def packed(raw: bytes) -> bytes:
    return bz2.compress(raw)


def unpacked(data: bytes, name: str) -> Any:
    """What is in a block, if it is all there."""
    try:
        raw = bz2.decompress(data)
    except (OSError, ValueError, EOFError) as exc:
        raise ValueError("这一份没有传完整") from exc
    if block_name(raw) != name:
        raise ValueError("这一份没有传完整")
    return json.loads(raw)


def period(day: str, this_year: str) -> str:
    """The block a day belongs to: a year that is over, or a month of this one."""
    return day[:7] if day[:4] >= this_year else day[:4]


def _steps(numbers: Iterable[int]) -> list[int]:
    """Only how much is added each time, which is short and often the same."""
    steps, before = [], 0
    for number in numbers:
        steps.append(number - before)
        before = number
    return steps


def _sums(steps: Iterable[int]) -> Iterator[int]:
    total = 0
    for step in steps:
        total += step
        yield total


def _seconds(moment: str) -> int:
    return int(parse_timestamp(moment).timestamp())


def _moment(seconds: int) -> str:
    return format_timestamp(datetime.fromtimestamp(seconds, UTC))


def pack_messages(messages: Rows) -> dict[str, Any]:
    """The messages of one member, the earliest first."""
    rows = list(messages)
    return {
        "ids": _steps(row["id"] for row in rows),
        "times": _steps(_seconds(row["published_at"]) for row in rows),
        "kinds": "".join(LETTERS[row["type"]] for row in rows),
        "texts": [row["text"] for row in rows],
        "translations": [row["translation_zh"] for row in rows],
        "loved": [index for index, row in enumerate(rows) if row["favorite"]],
        "said": {str(index): row["said"] for index, row in enumerate(rows) if row["said"]},
    }


def unpack_messages(block: dict[str, Any]) -> list[dict[str, Any]]:
    loved, said = set(block["loved"]), block["said"]
    columns = zip(
        _sums(block["ids"]), _sums(block["times"]), block["kinds"], block["texts"], block["translations"], strict=True
    )
    return [
        {
            "id": number, "at": at, "type": KINDS[letter], "text": text, "translation_zh": translation,
            "favorite": index in loved, "said": said.get(str(index), ""),
        }
        for index, (number, at, letter, text, translation) in enumerate(columns)
    ]


ARTICLE_COLUMNS = ("id", "member_name", "title", "title_zh", "category_name", "body", "translation", "pictures")


def pack_articles(articles: Rows) -> dict[str, Any]:
    """The articles of one site, the earliest first.

    News have a day but no time.  Of one day the last to be found comes last,
    which the numbers tell for several sites together.
    """
    rows = list(articles)
    columns = {name: [row[name] for row in rows] for name in ARTICLE_COLUMNS}
    return columns | {
        "times": _steps(_seconds(row["published_at"]) for row in rows), "numbers": _steps(row["number"] for row in rows),
        "also": [row["also"] for row in rows if row.get("also")],
    }


def unpack_articles(block: dict[str, Any]) -> list[dict[str, Any]]:
    columns = zip(_sums(block["times"]), _sums(block["numbers"]), *(block[name] for name in ARTICLE_COLUMNS), strict=True)
    return [dict(zip(("at", "number", *ARTICLE_COLUMNS), row)) for row in columns]


def pack_media(rows: Rows) -> dict[str, Any]:
    """The photos and voice messages of one member, and which of them the program can send."""
    rows = list(rows)
    return {
        "ids": _steps(row["id"] for row in rows),
        "times": _steps(_seconds(row["published_at"]) for row in rows),
        "kinds": "".join(LETTERS[row["type"]] for row in rows),
        "here": "".join("1" if row["here"] else "0" for row in rows),
    }


def unpack_media(block: dict[str, Any]) -> list[tuple[int, int, str, bool]]:
    """When it was sent, its number, its kind and whether the program has it."""
    return [
        (at, number, KINDS[letter], here == "1")
        for number, at, letter, here in zip(
            _sums(block["ids"]), _sums(block["times"]), block["kinds"], block["here"], strict=True
        )
    ]


# -- reading ----------------------------------------------------------------


def _bounds(first: str, last: str) -> tuple[float, float]:
    """The seconds between which these days lie in Japan."""
    if not first:
        return float("-inf"), float("inf")
    start, end = (datetime.fromisoformat(day).replace(tzinfo=JAPAN) for day in (first, last))
    return start.timestamp(), (end + timedelta(days=1)).timestamp()


def some(found: list[Any], limit: int, order: str = "") -> list[Any]:
    """The last ones of what is in order, or the first ones, or any."""
    if order == "any":
        return [found[place] for place in sorted(random.sample(range(len(found)), min(limit, len(found))))]
    return found[:limit] if order == "oldest" else found[-limit:]


class Kept:
    """One state of the copy.  A newer one is another object, and the files of this one stay for a while."""

    def __init__(self, folder: Path, name: str, see: Callable[[str], tuple[bytes, str]]) -> None:
        self.folder = folder
        self.name = name
        self.see = see  # fetches a picture of a blog from the official site
        self.lock = threading.Lock()
        self.opened: dict[str, list[dict[str, Any]]] = {}
        self.contents = self.read(name)
        if self.contents.get("format") != FORMAT:
            raise ValueError("程序和插件的版本对不上，请重新保存、安装一次插件文件")

    def path(self, name: str) -> Path:
        return self.folder / f"{name}.bz2"

    def read(self, name: str) -> Any:
        return unpacked(self.path(name).read_bytes(), name)

    def blocks(self) -> set[str]:
        """Everything that belongs to this state."""
        found = {self.name, self.contents["dates"]}
        for member in self.contents["members"]:
            found |= {*member["blocks"].values(), member["media"]}
        for blocks in self.contents["articles"].values():
            found.update(blocks.values())
        return found - {""}

    def _rows(self, name: str, read: Callable[[dict[str, Any]], list[dict[str, Any]]]) -> list[dict[str, Any]]:
        """Kept only until the answer is complete, see release()."""
        with self.lock:
            if name not in self.opened:
                self.opened[name] = read(self.read(name))
            return self.opened[name]

    def _newest_first(
        self, blocks: dict[str, str], first: str, last: str, read: Callable[[dict[str, Any]], list[dict[str, Any]]]
    ) -> Iterator[dict[str, Any]]:
        start, end = _bounds(first, last)
        for name in sorted(blocks, reverse=True):
            if first and not first[:len(name)] <= name <= last[:len(name)]:
                continue
            yield from (row for row in reversed(self._rows(blocks[name], read)) if start <= row["at"] < end)

    # -- in place of the message library ------------------------------------

    def release(self) -> None:
        with self.lock:
            self.opened = {}

    def overview(self, _: Any) -> dict[str, Any]:
        return {
            "members": [
                {"service_id": member["service"], "group_id": member["group"], "name": member["name"], "latest": True}
                for member in self.contents["members"]
            ]
        }

    @staticmethod
    def _message(member: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
        moment = _moment(row["at"])
        return row | {
            "service_id": member["service"], "group_id": member["group"], "name": member["name"],
            "published_at": moment, "day": japan_day(moment),
        }

    def chosen(
        self, members: Rows, first: str = "", last: str = "", *,
        kinds: Iterable[str] = (), text: str = "", limit: int = 1, order: str = "",
    ) -> tuple[list[dict[str, Any]], int]:
        """Like the one of the library; without days or words the number is only that of what was found."""
        wanted, needle = set(kinds), text.casefold()
        asked = {(member["service_id"], member["group_id"]) for member in members}
        found: list[tuple[int, int, dict[str, Any], dict[str, Any]]] = []
        for member in self.contents["members"]:
            if (member["service"], member["group"]) not in asked:
                continue
            count = 0
            for row in self._newest_first(member["blocks"], first, last, unpack_messages):
                if wanted and row["type"] not in wanted:
                    continue
                if needle and not any(needle in row[name].casefold() for name in ("text", "translation_zh", "said")):
                    continue
                found.append((row["at"], row["id"], member, row))
                count += 1
                if count == limit and not first and not needle and not order:
                    break
        found.sort(key=lambda item: item[:2])
        return [self._message(member, row) for _, _, member, row in some(found, limit, order)], len(found)

    def on_this_day(self, service: str, day: str, limit: int) -> dict[str, Any]:
        members = [member for member in self.overview({})["members"] if member["service_id"] == service]
        days = {
            f"{datetime.fromtimestamp(row['at'], JAPAN):%Y-%m-%d}"
            for member in self.contents["members"] if member["service"] == service
            for row in self._newest_first(member["blocks"], "", "", unpack_messages)
        }
        found = [
            message for _, other in same_days(day, days)
            for message in self.chosen(members, other, other, limit=10_000)[0]
        ]
        return {"messages": highlights(found, limit)}

    # -- in place of the organizer --------------------------------------------

    @staticmethod
    def day_is_complete(service: str, day: str, group: int) -> bool:
        return True  # nobody could be asked for more

    # -- dates ------------------------------------------------------------------

    def items(self, service: str, first: str, last: str) -> list[dict[str, Any]]:
        return self._dates("schedule", service, first, last)

    def upcoming(self, service: str, first: str, last: str) -> list[dict[str, Any]]:
        now = f"{datetime.now(JAPAN):%Y-%m-%d %H:%M}"
        found = self._dates("coming", service, first, last)
        return [item for item in found if not item["time"] or f"{item['day']} {item['time']}" >= now]

    def _dates(self, which: str, service: str, first: str, last: str) -> list[dict[str, Any]]:
        if not self.contents["dates"]:
            return []
        found = self.read(self.contents["dates"])[which].get(service, [])
        return [item for item in found if first <= item["day"] <= last]


class KeptArticles:
    """In place of the program's articles."""

    def __init__(self, kept: Kept, newer: Callable[[str], Rows] = lambda source: (), others: Any = None) -> None:
        self.kept = kept
        self.newer = newer  # what the plugin has read itself since, the newest first
        self.others = others  # looks up and translates what is not here; see others.py of the plugin

    def _all(self, source: str, first: str = "", last: str = "") -> Iterator[dict[str, Any]]:
        blocks = self.kept.contents["articles"].get(source, {})
        start, end = _bounds(first, last)
        found: list[Iterable[dict[str, Any]]] = [self.kept._newest_first(blocks, first, last, unpack_articles)]
        for rows in (self.newer(source), self.others.rows(source) if self.others else ()):
            found.append([row for row in rows if start <= row["at"] < end])
        seen: set[str] = set()
        for row in heapq.merge(*found, key=lambda row: (row["at"], row["number"]), reverse=True):
            if row["id"] not in seen:
                seen.add(row["id"])
                yield row | self.others.of(row) if self.others else row

    def ids(self, source: str, first: str, last: str) -> set[str]:
        """Under which names the articles of some days are known, whatever read them first."""
        blocks = self.kept.contents["articles"].get(source, {})
        found = {row["id"] for row in self.kept._newest_first(blocks, first, last, unpack_articles)}
        for name in blocks:
            if first[:len(name)] <= name <= last[:len(name)]:
                found.update(self.kept.read(blocks[name]).get("also", ()))
        return found

    @staticmethod
    def _card(source: str, row: dict[str, Any]) -> dict[str, Any]:
        service, _, kind = source.partition(":")
        moment = _moment(row["at"])
        return {
            "entry_id": row["id"], "service": service, "kind": kind, "member_name": row["member_name"],
            "title": row["title"], "title_zh": row["title_zh"], "category_name": row["category_name"],
            "published_at": moment, "day": japan_day(moment), "pictures": len(row["pictures"]),
        }

    def release(self) -> None:
        self.kept.release()

    def names(self) -> list[str]:
        return list(dict.fromkeys(row["member_name"] for service in SERVICES for row in self._all(f"{service}:blog")))

    def look_up(self, *asked: Any, **values: Any) -> str:
        return self.others.look_up(*asked, **values) if self.others else ""

    def translates(self, entry_id: str) -> bool:
        return bool(self.others and self.others.translates(*self._find(entry_id)))

    def translate(self, entry_id: str) -> None:
        self.others.translate(*self._find(entry_id))

    def chosen(
        self, kind: str, *, authors: Iterable[str] | None = None, first: str = "", last: str = "", query: str = "",
        order: str = "", limit: int = 1,
    ) -> list[dict[str, Any]]:
        """The newest first; the first ones ever, or any, if the order says so."""
        wanted, query, found = None if authors is None else set(map(plain_name, authors)), plain_name(query), []
        for service in SERVICES:
            source, count = f"{service}:{kind}", 0
            for row in self._all(source, first, last):
                if wanted is not None and plain_name(row["member_name"]) not in wanted:
                    continue
                if query and not self._speaks_of(row, query, kind):
                    continue
                found.append((row["at"], row["number"], source, row))
                count += 1
                if count == limit and not order:
                    break
        found.sort(key=lambda item: item[:2])
        return [self._card(source, row) for _, _, source, row in some(found, limit, order)[::-1 if order != "oldest" else 1]]

    @staticmethod
    def _speaks_of(row: dict[str, Any], query: str, kind: str) -> bool:
        body = re.sub(r"\[IMAGE_\d+\]", "", row["body"])
        words = (row["member_name"] if kind == "blog" else "", row["title"], row["title_zh"], body, row["translation"])
        return any(query in plain_name(text) for text in words)

    def _find(self, entry_id: str) -> tuple[str, dict[str, Any]]:
        for source in SOURCES:
            for row in self._all(source):
                if row["id"] == entry_id:
                    return source, row
        raise DownloadError("找不到这篇文章")

    def detail(self, entry_id: str) -> dict[str, Any]:
        source, row = self._find(entry_id)
        return self._card(source, row) | {"body": row["body"], "translation": row["translation"]}

    def picture(self, entry_id: str, index: int, *, original: bool = False, reading: bool = False) -> tuple[bytes, str]:
        address = self._find(entry_id)[1]["pictures"][index]
        if not address:
            raise DownloadError(ONLY_THERE)
        return self.kept.see(address)
