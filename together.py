"""How long the user and a member have been together, and which day to look forward to.

The first day counts as day one, the way fans count.
"""

from __future__ import annotations

from datetime import date, timedelta
from itertools import chain, count
from typing import Any, Iterator


EARLY = (100, 200, 300, 500)
STEP = 500  # from the thousandth day on


def _year_later(since: date, years: int) -> date:
    try:
        return since.replace(year=since.year + years)
    except ValueError:  # 29 February
        return date(since.year + years, 2, 28)


def _by_days(since: date) -> Iterator[tuple[date, str]]:
    for number in chain(EARLY, count(1000, STEP)):
        yield since + timedelta(days=number - 1), f"第 {number:,} 天"


def _by_years(since: date) -> Iterator[tuple[date, str]]:
    for years in count(1):
        yield _year_later(since, years), f"{years} 周年"


def _around(moments: Iterator[tuple[date, str]], today: date) -> tuple[date | None, tuple[date, str]]:
    """The last day before today, and the first one from today on."""
    before = None
    for day, words in moments:
        if day >= today:
            return before, (day, words)
        before = day
    raise AssertionError("there is always another one")


def together(since: str, today: date) -> dict[str, Any] | None:
    """Which day it is, and the next one worth a word; None if it has not begun."""
    first = date.fromisoformat(since)
    if first > today:
        return None
    # Two calendars at once: round numbers of days, and years.
    days_before, by_days = _around(_by_days(first), today)
    years_before, by_years = _around(_by_years(first), today)
    # A year is worth more than a number when both fall on the same day.
    day, words = min((by_years, by_days), key=lambda moment: moment[0])
    begun = max(filter(None, (days_before, years_before, first)))
    whole = (day - begun).days
    return {
        "since": since,
        "days": (today - first).days + 1,
        "next": {
            "day": day.isoformat(),
            "words": words,
            "in_days": (day - today).days,
            "share": round((today - begun).days / whole, 3) if whole else 1.0,
        },
    }
