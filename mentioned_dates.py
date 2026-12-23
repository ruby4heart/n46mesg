"""Finds the dates an announcement talks about, such as a deadline.

The sites write "12月25日(木) 23:59まで" without a year.  The day of the week tells
which year is meant, and that something is a date at all.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta
from typing import Any


WEEKDAYS = "月火水木金土日"
MAX_DATES = 40
TEXT_LENGTH = 90
WEEKDAY = r"(?:\s*\(\s*(?P<weekday>[月火水木金土日])(?:曜日?)?(?:\s*[・･/,]?\s*(?:祝日?|休日?|振休))?\s*\))"
DATE = re.compile(
    rf"(?<![\d./-])(?:(?P<year>20\d\d)\s*[年./-]\s*)?(?P<month>1[0-2]|0?[1-9])\s*(?P<mark>[月./-])\s*"
    rf"(?P<date>3[01]|[12]\d|0?[1-9])(?!\d)\s*日?{WEEKDAY}?"
)
# "12月20日(土)〜25日(木)", "3月7日(土)・8日(日)": only the first one has a month.
NEXT_DAY = re.compile(
    rf"\s*(?:\d{{1,2}}:\d\d|\d{{1,2}}時(?:\d\d分)?)?\s*(?P<sign>[~〜–—・,、-])\s*"
    rf"(?P<date>3[01]|[12]\d|0?[1-9])\s*日{WEEKDAY}?"
)
TIME = re.compile(
    r"\s*(?:の|は)?\s*(?P<half>午前|午後|AM|PM|深夜|よる|夜|朝|昼)?\s*"
    r"(?P<hour>[0-2]?\d)(?::(?P<minute>[0-5]\d)|時(?:(?P<spoken>[0-5]?\d)分|(?P<halfpast>半))?)",
    re.IGNORECASE,
)
# "開場16:30 / 開演18:00": what matters is when it begins.
BEGINNING = re.compile(r"(?:開演|開始|スタート|放送|オンエア|配信)\s*[:]?\s*(?=[0-2]?\d(?::|時))")
UNTIL = re.compile(r"[^\n。、]{0,12}?(?:まで|締切|〆切|締め切り|必着|消印)")
RANGE_BEFORE = re.compile(r"[~〜–—]\s*$|[\d)]\s*-\s*$")
CLOSING = re.compile(r"締切|〆切|締め切り")
# The end of a period matters if there is something to do until then.
PERIOD = re.compile(r"受付|応募|申込|申し込み|期間|先行|投票|販売|予約|募集|キャンペーン")
GOES_ON = re.compile(r"\s*[~〜–—-]\s*\d")
LONG_AGO = re.compile(r"昨年|去年|前回|一昨年")


def _day(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:  # 30 February
        return None


def _which_year(year: str | None, month: int, day: int, weekday: str | None, published: date) -> date | None:
    if year:
        return _day(int(year), month, day)
    candidates = [
        found for found in (_day(published.year + step, month, day) for step in (-1, 0, 1, 2))
        if found and (not weekday or WEEKDAYS[found.weekday()] == weekday)
    ]
    # Announcements are about what is to come, or about something quite recent.
    fitting = [found for found in candidates if found >= published - timedelta(days=60)]
    if not fitting and weekday:
        # The sites do get the day of the week wrong now and then.
        soon = _which_year(None, month, day, None, published)
        return soon if soon and published <= soon <= published + timedelta(days=60) else None
    return min(fitting, default=None)


def _time(text: str) -> tuple[str, int]:
    """Such as ("23:59", 0); the radio counts on after midnight, "25:00" is 1:00 of the next day."""
    found = TIME.match(text)
    if not found:
        return "", 0
    hour = int(found["hour"])
    minute = 30 if found["halfpast"] else int(found["minute"] or found["spoken"] or 0)
    half = (found["half"] or "").upper()
    if half in {"午後", "PM", "昼"} and hour < 11 or half in {"よる", "夜"} and hour < 13:
        hour += 12
    elif half == "深夜" and hour < 6:
        hour += 24
    if hour > 29:
        return "", 0
    return f"{hour % 24:02d}:{minute:02d}", hour // 24


def _about(lines: list[str], index: int) -> str:
    """The line with the date, together with its heading if it says nothing else."""
    line = lines[index]
    rest = re.sub(r"[\d\W_]|まで|から|より|日|時|分|予定|以降|頃", "", DATE.sub("", line))
    if len(rest) < 2:
        for heading in reversed(lines[max(0, index - 3):index]):
            if heading.strip() and not DATE.search(heading):
                heading = heading.strip(" :■●◆▼◇○・")
                heading = re.sub(r"^[【<](.*)[】>]$", r"\1", heading)
                line = f"{heading} {line.strip()}"
                break
    line = " ".join(line.split())
    return line if len(line) <= TEXT_LENGTH else line[: TEXT_LENGTH - 1] + "…"


def find_dates(text: str, published: str) -> list[dict[str, Any]]:
    """Every date from the day of publication on, the earliest first."""
    try:
        base = date.fromisoformat(published)
    except ValueError:
        return []
    found: dict[tuple[str, str], dict[str, Any]] = {}

    def add(day: date | None, time: str, late: int, deadline: bool, about: str) -> None:
        if day is None or day < base:
            return
        day += timedelta(days=late)
        key = (day.isoformat(), time)
        if key in found:
            found[key]["deadline"] |= deadline
        elif len(found) < MAX_DATES:
            found[key] = {"day": key[0], "time": time, "deadline": deadline, "text": about}

    lines = unicodedata.normalize("NFKC", text).replace("正午", "12:00").splitlines()
    for index, line in enumerate(lines):
        for match in DATE.finditer(line):
            weekday = match["weekday"]
            # "1/2" and "3-4" may be anything.
            if match["mark"] != "月" and not weekday and not match["year"]:
                continue
            day = _which_year(match["year"], int(match["month"]), int(match["date"]), weekday, base)
            if day is None or not match["year"] and LONG_AGO.search(line[: match.start()]):
                continue
            after = line[match.end():]
            time, late = _time(after)
            about = _about(lines, index)
            is_end = bool(RANGE_BEFORE.search(line[: match.start()]))
            while following := NEXT_DAY.match(after):
                add(day, time, late, False, about)
                number = int(following["date"])
                if number < day.day:  # over the end of the month
                    day = _day(day.year + day.month // 12, day.month % 12 + 1, number)
                else:
                    day = _day(day.year, day.month, number)
                if day is None:
                    break
                is_end = following["sign"] not in "・,、"
                after = after[following.end():]
                time, late = _time(after)
            following = DATE.search(after)
            rest = after[: following.start()] if following else after
            # "12月21日(月)〜24日(木) 24:15〜24:25" is on the air each day and ends with nothing to do.
            of_a_day = TIME.match(after)
            if is_end and (PERIOD.search(about) or of_a_day) and not (of_a_day and GOES_ON.match(after[of_a_day.end():])):
                deadline = True
            else:
                deadline = bool(UNTIL.match(rest) or CLOSING.search(line))
            if not time:
                beginning = BEGINNING.search(rest)
                time, late = _time(rest[beginning.end():]) if beginning else ("", 0)
            add(day, time, late, deadline, about)
    # The title and the introduction often repeat what the text says with the time of day.
    timed = {(item["day"], item["deadline"]) for item in found.values() if item["time"]}
    kept = [item for item in found.values() if item["time"] or (item["day"], item["deadline"]) not in timed]
    return sorted(kept, key=lambda item: (item["day"], item["time"]))
