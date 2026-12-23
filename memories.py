"""What makes an archive worth coming back to.

Messages the user marked as favourites, what was sent on this day in earlier
years, and what a member's messages add up to.  Days and hours are Japan's.
"""

from __future__ import annotations

import re
import threading
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from history import JAPAN, japan_clock, japan_day, japan_hour
from nogizaka_downloader import atomic_write_json, load_json, message_sort_key


# Asked for when nothing is known from a year ago: label and months back.
SHORTER_AGO = (("半年前的今天", 6), ("3 个月前的今天", 3), ("1 个月前的今天", 1))
EMOJI_SHOWN = 8
_PICTURE = (
    "[\U0001f000-\U0001faff\u2190-\u21ff\u231a-\u23ff\u25a0-\u27bf\u2934\u2935\u2b05-\u2b55"
    "\u3030\u303d\u3297\u3299]"
)
_MODIFIED = "[\ufe0f\U0001f3fb-\U0001f3ff]*"
EMOJI = re.compile(
    "[\U0001f1e6-\U0001f1ff]{2}"
    f"|{_PICTURE}{_MODIFIED}(?:\u200d{_PICTURE}{_MODIFIED})*"
)
# Signs that are punctuation rather than a mood.
NOT_A_MOOD = set("→←↑↓⇒⇔↔■□▪▫▲△▶▷▼▽◆◇◎●○◯※✕✖➡⬅⬆⬇〰")


def today() -> str:
    return f"{datetime.now(tz=JAPAN):%Y-%m-%d}"


def favorite_key(service_id: str, group_id: int, message_id: int) -> str:
    return f"{service_id}:{group_id}:{message_id}"


class Favorites:
    """The marked messages, by when they were marked."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()
        self._items: dict[str, str] | None = None

    def _load(self) -> dict[str, str]:
        with self.lock:
            if self._items is None:
                try:
                    data = load_json(self.path)
                except FileNotFoundError:
                    data = {}
                except ValueError:
                    # Better to start again than to never save another one, but
                    # what somebody collected is not thrown away.
                    self.path.replace(self.path.with_suffix(".damaged"))
                    data = {}
                self._items = {
                    str(key): str(moment)
                    for key, moment in (data.items() if isinstance(data, dict) else ())
                }
            return self._items

    def __contains__(self, key: str) -> bool:
        return key in self._load()

    def set(self, key: str, marked: bool) -> None:
        with self.lock:
            items = dict(self._load())
            if marked:
                moment = datetime.now(tz=timezone.utc)
                items.setdefault(key, f"{moment:%Y-%m-%dT%H:%M:%S.%f}Z")
            else:
                items.pop(key, None)
            atomic_write_json(self.path, items)
            self._items = items

    def forget(self) -> None:
        """Read the file again, which something else has changed."""
        self._items = None

    def newest_first(self) -> list[tuple[str, int, int]]:
        items = sorted(self._load().items(), key=lambda item: item[1], reverse=True)
        found = []
        for key, _ in items:
            service_id, group_id, message_id = key.split(":")
            found.append((service_id, int(group_id), int(message_id)))
        return found


# -- on this day ---------------------------------------------------------------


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


# -- footprint -----------------------------------------------------------------


def moods(text: str) -> list[str]:
    """Every emoji in a text, the same one always written the same way."""
    found = (match.replace("\ufe0f", "") for match in EMOJI.findall(text))
    # The oldest ones are drawn in black unless colour is asked for.
    return [
        mood + "\ufe0f" if len(mood) == 1 and mood < "\U0001f000" else mood
        for mood in found
        if mood not in NOT_A_MOOD
    ]


def longest_streak(days: Iterable[str]) -> dict[str, Any]:
    """Most days in a row with at least one message."""
    best = {"days": 0, "first": "", "last": ""}
    first = last = None
    for day in sorted(days):
        current = date.fromisoformat(day)
        if last is None or current - last != timedelta(days=1):
            first = current
        last = current
        length = (current - first).days + 1
        if length > best["days"]:
            best = {"days": length, "first": str(first), "last": day}
    return best


def spread(messages: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Some of the messages, evenly from the first to the last; favourites go first."""
    parts = min(limit, len(messages))
    borders = [round(index * len(messages) / parts) for index in range(parts + 1)] if parts else []
    return [
        max(messages[start:end], key=lambda message: (message["favorite"], bool(message["cached"])))
        for start, end in zip(borders, borders[1:])
    ]


def latest_at_night(messages: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The message that kept somebody up the longest; a new day begins at five."""

    def lateness(message: dict[str, Any]) -> tuple[int, str]:
        clock = japan_clock(message_sort_key(message)[0])
        return (int(clock[:2]) - 5) % 24, clock[3:]

    return max(messages, key=lateness, default=None)


def footprint(messages: list[tuple[dict[str, Any], str, int]], year: str = "") -> dict[str, Any]:
    """Adds up messages, each given with its kind and the group it belongs to."""
    years: Counter[str] = Counter()
    days: Counter[str] = Counter()
    hours: Counter[int] = Counter()
    kinds: Counter[str] = Counter()
    groups: Counter[int] = Counter()
    emoji: Counter[str] = Counter()
    letters = 0
    for message, kind, group_id in messages:
        moment = message_sort_key(message)[0]
        day = japan_day(moment)
        if not day:
            continue
        years[day[:4]] += 1
        if year and day[:4] != year:
            continue
        days[day] += 1
        hours[japan_hour(moment)] += 1
        kinds[kind] += 1
        groups[group_id] += 1
        text = str(message.get("text") or "")
        letters += len("".join(text.split()))
        emoji.update(moods(text))
    busiest = max(days, key=lambda day: (days[day], day), default="")
    return {
        "years": sorted(years, reverse=True),
        "total": sum(days.values()),
        "kinds": {kind: kinds[kind] for kind in ("text", "photo", "video", "audio")},
        "letters": letters,
        "days": dict(sorted(days.items())),
        "first": min(days, default=""),
        "last": max(days, default=""),
        "streak": longest_streak(days),
        "busiest": {"day": busiest, "count": days[busiest]} if busiest else None,
        "hours": [hours[hour] for hour in range(24)],
        "emoji": [{"text": text, "count": count} for text, count in emoji.most_common(EMOJI_SHOWN)],
        "groups": [{"group_id": group, "count": count} for group, count in groups.most_common()],
    }
