"""What the program and the plugin in AstrBot both have to know.

The robot in QQ also answers while this computer is off.  Then the plugin does
it, from the copy it keeps, and with the same modules: this folder is part of
the plugin file.  So nothing in here may need the rest of the program or a
package that does not come with Python.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import re
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse


UTC = timezone.utc
# Everything the members publish is dated in Japan.
JAPAN = timezone(timedelta(hours=9))
COMMAND = "/46"  # what a command to the robot begins with: quick to type on any keyboard
BEIJING = timezone(timedelta(hours=8))
NIGHT_HOURS = 6  # official robots may not start a conversation before 6:00
SERVICES = {"nogizaka": "乃木坂46", "hinatazaka": "日向坂46"}
TEXT_LIMIT = 1500
# Asked for when nothing is known from a year ago: label and months back.
SHORTER_AGO = (("半年前的今天", 6), ("3 个月前的今天", 3), ("1 个月前的今天", 1))


class DownloadError(RuntimeError):
    pass


# -- files ------------------------------------------------------------------


def file_name(wanted: str, suffix: str) -> str:
    """A name that Windows accepts, without anything that leads elsewhere."""
    stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", wanted).strip(" .")[:80].rstrip(" .")
    return (stem or "message") + suffix


def picture_suffix(content_type: str, url: str) -> str:
    suffix = mimetypes.guess_extension(content_type) or Path(urlparse(url).path).suffix.lower()
    suffix = ".jpg" if suffix in {".jpe", ".jpeg"} else suffix
    return suffix if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix or "") else ".img"


# -- time -------------------------------------------------------------------


def parse_timestamp(value: str) -> datetime:
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"无效时间 {value!r}，示例：2026-01-01T00:00:00Z"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def format_timestamp(value: datetime) -> str:
    value = value.astimezone(UTC)
    if value.microsecond:
        return value.isoformat(timespec="microseconds").replace("+00:00", "Z")
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def night_end(now: float) -> float:
    """When the coming morning lets robots speak again, or 0 during the day."""
    local = datetime.fromtimestamp(now, BEIJING)
    if local.hour >= NIGHT_HOURS:
        return 0
    # A little later, so that a clock that is slightly off does no harm.
    return local.replace(hour=NIGHT_HOURS, minute=1, second=0, microsecond=0).timestamp()


MORNINGS = ("", "7", "8", "9", "10")  # when the dates of the day may go to QQ


def morning_of(hour: str, now: float) -> str:
    """What the dates of today are called in the queue, from that hour in Beijing until noon."""
    local = datetime.fromtimestamp(now, BEIJING)
    return f"morning:{local:%Y-%m-%d}" if hour and int(hour) <= local.hour < 12 else ""


def message_sort_key(message: dict[str, Any]) -> tuple[str, int]:
    return str(message.get("published_at") or message.get("updated_at") or ""), int(
        message.get("id", 0)
    )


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


# -- words ------------------------------------------------------------------


@lru_cache(maxsize=1)
def _simplified() -> dict[int, str]:
    """Japanese characters such as 齋藤 or 遠藤, for which a Chinese keyboard offers 斋藤 and 远藤."""
    here = Path(__file__).resolve().parent
    # In the plugin it lies beside this module; the page reads the same file.
    path = next(path for path in (here / "kanji.json", here.parent / "ui" / "kanji.json") if path.is_file())
    return str.maketrans(json.loads(path.read_text(encoding="utf-8")))


def plain_name(name: str) -> str:
    """The same for every way to write a name: no spaces, simplified, lower case."""
    return "".join(name.split()).casefold().translate(_simplified())


def same_letters(text: str) -> str:
    """Simplified, with every letter still in its place."""
    return text.translate(_simplified())


def fill_nickname(text: str, *, translated: bool) -> str:
    """The site puts the subscriber's nickname at this mark."""
    return text.replace("%%%", "你" if translated else "あなた")


def split_text(text: str, limit: int = TEXT_LIMIT) -> list[str]:
    """Cut a long text at line ends where possible."""
    parts = []
    text = text.strip()
    while len(text) > limit:
        cut = text.rfind("\n", limit // 2, limit)
        cut = cut if cut > 0 else limit
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip("\n")
    return [*parts, text] if text else parts


def message_parts(text: str, media: Path | None, kind: str) -> list[dict[str, str]]:
    """What to send for one message, one entry per message in QQ.

    A picture carries the text along; QQ shows video and voice on their own.
    """
    parts = [{"kind": "text", "text": item, "path": ""} for item in split_text(text)]
    if media is None:
        return parts
    if kind == "photo" and len(parts) <= 1:
        caption = parts[0]["text"] if parts else ""
        return [{"kind": "photo", "text": caption, "path": str(media)}]
    return [*parts, {"kind": kind, "text": "", "path": str(media)}]


def is_private(umo: str) -> bool:
    return ":FriendMessage:" in umo


# -- looking back -----------------------------------------------------------


def same_days(day: str, known: Iterable[str]) -> list[tuple[str, str]]:
    """Earlier days to look back at from this one, each with what to call it."""
    now = date.fromisoformat(day)
    endings = {day[4:]}
    if day[4:] == "-02-28" and (now + timedelta(days=1)).month == 3:
        endings.add("-02-29")  # it has no day of its own this year
    days = sorted((other for other in known if other < day), reverse=True)
    years = [
        (f"{now.year - int(other[:4])} 年前的今天", other)
        for other in days
        if other[4:] in endings and int(other[:4]) < now.year
    ]
    if years:
        return years
    found = []
    for label, months in SHORTER_AGO:
        year, month = divmod(now.year * 12 + now.month - 1 - months, 12)
        other = f"{year}-{month + 1:02}-{now.day:02}"
        if other in days:
            found.append((label, other))
    return found


def highlights(messages: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """The few that say most: favourites and photos, from different members and days."""
    chosen: list[dict[str, Any]] = []
    rest = list(messages)

    def worth(message: dict[str, Any]) -> tuple[int, int, int, int, int]:
        same_member = sum(item["group_id"] == message["group_id"] for item in chosen)
        same_day = sum(item["day"] == message["day"] for item in chosen)
        return (
            message["favorite"],
            -same_day,
            -same_member,
            {"photo": 2, "video": 1}.get(message["type"], 0),
            min(len(message["text"]), 60),
        )

    while rest and len(chosen) < limit:
        best = max(rest, key=worth)
        rest.remove(best)
        chosen.append(best)
    return chosen
