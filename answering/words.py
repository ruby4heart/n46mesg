"""What somebody asks the robot for in QQ.

A time, a name and a number may be written in any order and in many ways, for
example "博客 山下 12-24", "昨天的照片" or "最新 5 条".  All days are days in Japan.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable

from .basics import COMMAND, DownloadError


KINDS = {"photo": "照片", "video": "视频", "audio": "语音"}
# The first one that is found counts, so "最新博客" is about blogs.
SUBJECTS = (
    ("blog", r"博客|部落格|ブログ|blog"),
    ("news", r"新闻|新聞|ニュース|news"),
    ("schedule", r"日程|行程|スケジュール"),
    ("photo", r"照片|图片|相片|写真"),
    ("video", r"视频|影片|動画"),
    ("audio", r"语音|ボイス"),
    ("messages", r"最新|最近|消息|メッセージ|message|msg"),
)
COMMANDS = {
    "帮助": "help", "help": "help", "指令": "help", "菜单": "help",
    "状态": "status", "成员": "members", "那年今天": "years",
    "更多": "more", "下一页": "more", "继续": "more",
    "译文": "translation", "翻译": "translation", "原图": "each", "拼图": "sheet",
}
SEARCH = {"搜索", "搜", "查找", "search"}
# Not the newest, but another one.  "第一篇" of a list that was just sent is number 1 there.
OLDEST = re.compile(r"最早|最初|最老|最旧|第一次|首篇|(?:的|\s)第一[篇条條张張]")
ANY = re.compile(r"随机|隨機|随便|任意|抽一?[篇条條张張个個]|ランダム|random", re.IGNORECASE)
# All photos of some blogs in a ZIP file.
PACK = re.compile(r"打包(?:下载)?|压缩包|\bzip\b", re.IGNORECASE)
EVERYTHING = re.compile(r"(?:全部|所有)的?(?:成员|博客|照片|人)?|大家|全员")
DRAWN = re.compile(r"消息|语音|视频|メッセージ|message|msg", re.IGNORECASE)
# How the photos of a blog are sent this time.
PHOTOS = (("sheet", re.compile(r"拼图|拼图片|合并图|拼起来")), ("each", re.compile(r"原图|全图|单张|一张张|逐张")))

_YEAR = r"(?:(?P<year>20\d\d)[-/.年]\s*|(?P<ago>今年|去年|前年)的?\s*)"
_WORDS = {"今天": 0, "今日": 0, "当天": 0, "当日": 0, "昨天": -1, "昨日": -1, "前天": -2, "大前天": -3, "明天": 1, "后天": 2}
_WEEK = "一二三四五六日"
_DIGITS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_UNIT = r"[条條篇张張个個则則段]"
Span = tuple[date, date]


@dataclass(frozen=True)
class Wish:
    what: str = ""  # one of SUBJECTS or COMMANDS, "pick", "pack", "drawn", or nothing that was understood
    name: str = ""
    first: str = ""  # days such as "2026-12-24", or both empty for the newest
    last: str = ""
    count: int = 0
    number: int = 0  # of the list that was sent last
    needle: str = ""
    order: str = ""  # "oldest" or "any", or empty for the newest; of a pack also "all" or "stop"
    photos: str = ""  # "each" or "sheet", or empty for whatever is set

    @property
    def kinds(self) -> tuple[str, ...]:
        return (self.what,) if self.what in KINDS else ()


def _month(year: int, month: int) -> Span:
    first = date(year, month, 1)
    return first, (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)


def _year(found: re.Match[str], today: date) -> int:
    if found["year"]:
        return int(found["year"])
    return today.year - {"今年": 0, "去年": 1, "前年": 2}[found["ago"]] if found["ago"] else 0


def _nearest(make: Callable[[int], Span], today: date, ahead: bool) -> Span:
    """Without a year it is the last time; for a schedule the closest one."""
    spans = []
    for year in range(today.year - 8, today.year + 2):  # leap years are up to eight apart
        try:
            spans.append(make(year))
        except ValueError:
            continue  # the 29th of February
    if ahead:
        return min(spans, key=lambda span: abs((span[0] - today).days))
    return max(span for span in spans if span[0] <= today)


def _one_day(found: re.Match[str], today: date, ahead: bool) -> Span:
    month, day, year = int(found["month"]), int(found["day"]), _year(found, today)

    def make(year: int) -> Span:
        return (date(year, month, day),) * 2

    date(2024, month, day)  # is there such a day at all?
    return make(year) if year else _nearest(make, today, ahead)


def _number_of_month(found: re.Match[str], today: date, ahead: bool) -> Span:
    """Only "24号": the last one, or for a schedule the next one."""
    day, step = today, timedelta(days=1 if ahead else -1)
    for _ in range(62):
        if day.day == int(found["day"]):
            return day, day
        day += step
    raise ValueError


def _years_ago(found: re.Match[str], today: date, ahead: bool) -> Span:
    return (today.replace(year=_year(found, today)),) * 2


def _one_month(found: re.Match[str], today: date, ahead: bool) -> Span:
    month, year = int(found["month"]), _year(found, today)
    return _month(year, month) if year else _nearest(lambda year: _month(year, month), today, ahead)


def _weekday(found: re.Match[str], today: date, ahead: bool) -> Span:
    monday = today - timedelta(days=today.weekday())
    day = monday + timedelta(days=_WEEK.index(found["weekday"].replace("天", "日")))
    if found["which"] == "上":
        day -= timedelta(days=7)
    elif found["which"] == "下":
        day += timedelta(days=7)
    elif not found["which"]:
        if ahead and day < today:
            day += timedelta(days=7)
        elif not ahead and day > today:
            day -= timedelta(days=7)
    return day, day


def _week(found: re.Match[str], today: date, ahead: bool) -> Span:
    monday = today - timedelta(days=today.weekday()) + timedelta(days={"上": -7, "下": 7}.get(found["which"], 0))
    return monday, monday + timedelta(days=6)


def _this_month(found: re.Match[str], today: date, ahead: bool) -> Span:
    month = today.month - 1 + {"上": -1, "下": 1}.get(found["which"], 0)
    return _month(today.year + month // 12, month % 12 + 1)


def _some_days(found: re.Match[str], today: date, ahead: bool) -> Span:
    if not (days := int(found["days"] or 7)):
        raise ValueError
    apart = timedelta(days=days - 1)
    return (today, today + apart) if ahead else (today - apart, today)


def _some_months(found: re.Match[str], today: date, ahead: bool) -> Span:
    count = found["months"] or ""
    days = {"半年": 183, "一年": 365}.get(found["long"] or "") or 30 * (_DIGITS.get(count) or int(count or 0))
    if not days:
        raise ValueError
    apart = timedelta(days=days - 1)
    return (today, today + apart) if ahead else (today - apart, today)


# Longer ways to write a day come first: "2026-12-24" also has a "12-24" in it.
# "山下周三" is about 山下 and not about next week.
TIMES: tuple[tuple[re.Pattern[str], Callable[[re.Match[str], date, bool], Span]], ...] = tuple(
    (re.compile(pattern), read) for pattern, read in (
        (r"(?<!\d)(?P<year>20\d\d)(?P<month>[01]\d)(?P<day>[0-3]\d)(?!\d)(?P<ago>)", _one_day),
        (rf"(?<!\d){_YEAR}?(?P<month>\d{{1,2}})(?:[-/.]|月\s*)(?P<day>\d{{1,2}})(?!\d)[日号]?", _one_day),
        (r"(?P<year>)(?P<ago>去年|前年)的?今天", _years_ago),
        (r"(?:最近|过去|近)?\s*(?:(?<!\d)(?P<months>\d{1,2}|[一两二三四五六七八九十])\s*个月|(?P<long>半年|一年))(?:内|以内)?", _some_months),
        (r"(?:最近|过去|近)?\s*(?:(?<!\d)(?P<days>\d{1,3})\s*天|一周|一星期)(?:内|以内)?", _some_days),
        (r"大前天|前天|昨天|昨日|今天|今日|当天|当日|明天|后天",
         lambda found, today, ahead: (today + timedelta(days=_WORDS[found[0]]),) * 2),
        (rf"(?P<which>[上这本]|(?<!山)下)?个?(?:周|星期|礼拜|週)(?P<weekday>[{_WEEK}天])", _weekday),
        (r"(?P<which>[上这本]|(?<!山)下)个?(?:周|星期|礼拜|週)", _week),
        (r"(?P<which>[上这本]|(?<!山)下)个?月", _this_month),
        (r"(?<!\d)(?P<day>\d{1,2})[日号]", _number_of_month),
        (rf"(?<!\d){_YEAR}?(?P<month>\d{{1,2}})月份?(?!\d)", _one_month),
        (r"(?<!\d)(?P<year>20\d\d)[-/.年](?P<month>\d{1,2})(?!\d)(?P<ago>)", _one_month),
        (r"(?:(?<!\d)(?P<year>20\d\d)年?(?!\d)|(?P<ago>今年|去年|前年))",
         lambda found, today, ahead: (date(_year(found, today), 1, 1), date(_year(found, today), 12, 31))),
    )
)
_UNTIL = re.compile(r"\s*(?:到|至|~|～|—+)\s*")


def _span(text: str, today: date, ahead: bool) -> tuple[Span | None, str]:
    """The days in a text, and the text without them."""
    found: list[tuple[int, int, Span]] = []
    left = text
    for pattern, read in TIMES:
        while match := pattern.search(left):
            try:
                span = read(match, today, ahead)
            except ValueError:
                raise DownloadError(f"没有“{match[0].strip()}”这个日期") from None
            found.append((*match.span(), span))
            left = left[: match.start()] + "\0" * len(match[0]) + left[match.end():]
    found.sort()
    span = found[0][2] if found else None
    if len(found) > 1 and _UNTIL.fullmatch(left[found[0][1]: found[1][0]]):
        ends = found[0][2] + found[1][2]
        span = min(ends), max(ends)
        left = left[: found[0][1]] + "\0" * (found[1][0] - found[0][1]) + left[found[1][0]:]
    return span, left.replace("\0", " ")


def understand(text: str, today: date) -> Wish:
    """Read a command without its first word "/46"."""
    text = " ".join(text.replace("\u3000", " ").split())
    first, _, rest = text.partition(" ")
    if not rest and first.lower() in COMMANDS:
        return Wish(COMMANDS[first.lower()])
    needle = ""
    if first.startswith(("搜索", "查找")) and len(first) > 2:  # "搜索圣诞"
        first, rest = first[:2], f"{first[2:]} {rest}".strip()
    if first.lower() in SEARCH:
        needle, _, text = rest.partition(" ")
        if not needle:
            raise DownloadError(f"要搜索什么？例如：{COMMAND} 搜索 圣诞")
        if text and re.fullmatch("|".join(words for _, words in SUBJECTS), needle, re.IGNORECASE):  # "搜索 博客 圣诞"
            sought, _, text = text.partition(" ")
            needle, text = sought, f"{needle} {text}"

    if packs := bool(PACK.search(text)):
        text = PACK.sub(" ", text)
        if DRAWN.search(text):
            return Wish("drawn")
        if text.strip() in {"停止", "停", "取消"}:
            return Wish("pack", order="stop")
    photos = ""
    for how, words in PHOTOS:
        if words.search(text):
            photos, text = how, words.sub(" ", text)
    if number := re.search(rf"第\s*(\d{{1,3}})\s*{_UNIT}", text):
        return Wish("pack" if packs else "pick", number=int(number[1]), photos=photos)
    order = ""
    for name, words in (("oldest", OLDEST), ("any", ANY)):
        if words.search(text):
            order, text = name, words.sub(" ", text)
    newest = "最新" in text
    if packs and EVERYTHING.search(text):
        order, text = order or "all", EVERYTHING.sub(" ", text)
    subjects = [name for name, words in SUBJECTS if re.search(words, text, re.IGNORECASE)]
    what = subjects[0] if subjects else ""
    span, text = _span(text, today, ahead=what == "schedule")
    for _, words in SUBJECTS:
        text = re.sub(words, " ", text, flags=re.IGNORECASE)

    count = 0
    if number := re.search(rf"(?<!\d)(\d{{1,3}})(?!\d|期)\s*{_UNIT}?|([一二两三四五六七八九十])\s*{_UNIT}", text):
        count = int(number[1]) if number[1] else _DIGITS[number[2]]
        text = text[: number.start()] + " " + text[number.end():]
    text = re.sub(r"[的，,。.!！?？、:：“”\"]|全部|所有|给我|我要|看看", " ", text)
    if packs:
        what, count = "pack", count or (1 if newest and not span else 0)
    if not what and photos:
        what = "blog"
    if not what and (span or count or needle or order):
        what = "messages"
    days = tuple(f"{day:%Y-%m-%d}" for day in span) if span else ("", "")
    return Wish(what, " ".join(text.split()), *days, count=count, needle=needle, order=order, photos=photos)


def members_wanted(text: str) -> str | None:
    """The names behind "只看", with which a chat says what it wants to get; nothing if that is not what it says."""
    text = " ".join(re.sub(r"[，,、]", " ", text).split())
    return text[2:].strip() if text.startswith(("只看", "只收", "只发", "只推")) else None


def in_words(first: str, last: str, today: date) -> str:
    """The days the way one would say them."""

    def one(day: str) -> str:
        year, month, number = (int(part) for part in day.split("-"))
        return f"{'' if year == today.year else f'{year}年'}{month}月{number}日"

    if not first:
        return ""
    if first == last:
        said = {0: "今天", -1: "昨天", 1: "明天"}.get((date.fromisoformat(first) - today).days)
        return f"{said}（{one(first)}）" if said else one(first)
    start = date.fromisoformat(first)
    if (first, last) == tuple(f"{day:%Y-%m-%d}" for day in _month(start.year, start.month)):
        return one(first).partition("月")[0] + "月"
    if first.endswith("-01-01") and last == f"{start.year}-12-31":
        return f"{start.year}年"
    return f"{one(first)}到{one(last)}"
