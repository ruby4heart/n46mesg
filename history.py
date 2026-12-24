"""Small copy of everything a member has ever sent.

The archive keeps one file for every message together with its original media.
That suits the messages of today, but not ten thousand old ones: each file
takes up at least 4 KB on the disk, whatever its size.  Here all messages of a
month share one compressed file that only holds what the reader shows.

    group-1/history/2024-05.jsonl.gz    one message per line
    group-1/history/state.json          how far the site has been read
    group-1/small/123.jpg               reduced copy of a photo
"""

from __future__ import annotations

import gzip
import json
import os
import threading
import zlib
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

from nogizaka_downloader import (
    MEDIA_KEYS,
    DownloadError,
    atomic_write_json,
    load_json,
    message_sort_key,
    parse_timestamp,
    safe_extension,
)


# Everything the members publish is dated in Japan.
JAPAN = timezone(timedelta(hours=9))
FIELDS = (
    "id",
    "member_id",
    "type",
    "text",
    "translation_zh",
    "published_at",
    "updated_at",
    "is_silent",
)
SUFFIX = ".jsonl.gz"
# What earlier versions noted as read can have gaps: they went past messages that
# were changed at the same moment.  Their notes do not count any more.
READING = 2
# Files are replaced while the window may be reading them, which Windows forbids.
FILES = threading.RLock()


@lru_cache(maxsize=8192)
def _next_day(day: str) -> str:
    return str(date.fromisoformat(day) + timedelta(days=1))


def japan_day(moment: str) -> str:
    """The date of a timestamp of the site, such as "2024-05-01"."""
    try:
        if moment[10] == "T" and moment[-1] == "Z":  # as good as always, and much faster
            return moment[:10] if int(moment[11:13]) < 15 else _next_day(moment[:10])
        return f"{parse_timestamp(moment).astimezone(JAPAN):%Y-%m-%d}"
    except Exception:  # an argparse error for anything that is no timestamp
        return ""


def japan_clock(moment: str) -> str:
    """Hour and minute in Japan, as "23:05"."""
    return f"{parse_timestamp(moment).astimezone(JAPAN):%H:%M}"


def japan_hour(moment: str) -> int:
    if moment[10:11] == "T" and moment[-1:] == "Z":
        return (int(moment[11:13]) + 9) % 24
    return parse_timestamp(moment).astimezone(JAPAN).hour


def day_start(day: str) -> datetime:
    return datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=JAPAN)


def day_end(day: str) -> datetime:
    return day_start(day) + timedelta(days=1)


def slim(message: dict[str, Any]) -> dict[str, Any]:
    """What is worth keeping.  Addresses of media expire, so only their type is."""
    kept = {name: message[name] for name in FIELDS if message.get(name)}
    for key in MEDIA_KEYS:
        value = message.get(key)
        if isinstance(value, str) and value:
            kept[key] = safe_extension(value) if "/" in value else value
    return kept


class DamagedMonth(Exception):
    pass


class History:
    """The compressed months of one member."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.directory = root / "history"
        self.state_path = self.directory / "state.json"

    def stamps(self) -> dict[str, int]:
        """Modification time of every month."""
        try:
            return {
                entry.name.removesuffix(SUFFIX): entry.stat().st_mtime_ns
                for entry in os.scandir(self.directory)
                if entry.name.endswith(SUFFIX)
            }
        except OSError:
            return {}

    def _path(self, month: str) -> Path:
        return self.directory / f"{month}{SUFFIX}"

    def _load(self, month: str) -> list[dict[str, Any]]:
        with FILES:
            data = self._path(month).read_bytes()
        try:
            # Not splitlines(), which also splits at characters inside a message.
            return [json.loads(line) for line in gzip.decompress(data).split(b"\n")]
        except (gzip.BadGzipFile, EOFError, ValueError, zlib.error) as exc:
            raise DamagedMonth(month) from exc

    def read(self, month: str) -> list[dict[str, Any]]:
        try:
            return self._load(month)
        except (OSError, DamagedMonth):
            return []

    def _load_to_change(self, month: str) -> list[dict[str, Any]]:
        """Never takes a file that cannot be read right now for an empty one."""
        try:
            return self._load(month)
        except FileNotFoundError:
            return []
        except DamagedMonth as exc:
            path = self._path(month)
            path.replace(path.with_name(f"{month}.damaged"))
            self.save_state(cursor="", days=[])
            raise DownloadError(f"{month} 的缓存文件已损坏，会从官网重新整理") from exc

    def add(self, messages: Iterable[dict[str, Any]]) -> int:
        """Add or replace messages; returns how many were not there yet."""
        months: dict[str, list[dict[str, Any]]] = {}
        for message in messages:
            month = japan_day(message_sort_key(message)[0])[:7]
            if month and isinstance(message.get("id"), int):
                months.setdefault(month, []).append(slim(message))
        added = 0
        for month, items in months.items():
            with FILES:
                known = {item["id"]: item for item in self._load_to_change(month)}
                before = dict(known)
                for item in items:
                    saved = known.get(item["id"], {})
                    if saved.get("translation_zh") and saved.get("text") == item.get("text"):
                        # The site knows nothing about translations.
                        item.setdefault("translation_zh", saved["translation_zh"])
                    known[item["id"]] = item
                added += len(known) - len(before)
                if known != before:
                    self._write(month, list(known.values()))
        return added

    def _write(self, month: str, messages: list[dict[str, Any]]) -> None:
        messages.sort(key=message_sort_key)
        text = "\n".join(
            json.dumps(item, ensure_ascii=False, separators=(",", ":")) for item in messages
        )
        path = self._path(month)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_bytes(gzip.compress(text.encode("utf-8"), 9, mtime=0))
        temporary.replace(path)

    # -- what has been read from the site ----------------------------------

    def state(self) -> dict[str, Any]:
        try:
            state = load_json(self.state_path)
        except (OSError, ValueError):
            return {}
        return state if isinstance(state, dict) and state.get("reading") == READING else {}

    def save_state(self, **values: Any) -> None:
        with FILES:
            atomic_write_json(self.state_path, self.state() | values | {"reading": READING})

    def covers(self, day: str) -> bool:
        """Whether every message of this day is known to be here."""
        state = self.state()
        cursor = state.get("cursor")
        if cursor and parse_timestamp(cursor) >= day_end(day):
            return True
        return day in state.get("days", [])

    def add_days(self, days: list[str]) -> None:
        """Remember days that were looked up on their own."""
        with FILES:
            known = set(self.state().get("days", []))
            if not known.issuperset(days):
                self.save_state(days=sorted(known.union(days)))
