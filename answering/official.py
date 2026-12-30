"""Looks blogs up on the official sites, also those of years ago.

A feed only has the newest ones.  The sites offer every blog of the members who are
there now; those of a member who has graduated are taken away after some weeks.
"""

from __future__ import annotations

import html
import json
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from http.client import HTTPException
from typing import Any, Callable, Iterable
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from .basics import JAPAN, SERVICES, parse_timestamp
from .feeds import BlogRssError, entry_from_html, network_trouble, read_limited
from .people import current
from .sites import member_number


LISTS = {
    "nogizaka": "https://www.nogizaka46.com/s/n46/api/list/blog?rw={size}&st={start}&ct={number}",
    "hinatazaka": "https://www.hinatazaka46.com/s/official/diary/member/list?ima=0000&cd=member&ct={number}&page={page}",
}
PAUSE_SECONDS = 0.5  # so that the site is never asked without a rest
PAGE_BYTES = 16 << 20
EVERYTHING = 1000  # of one member in one answer of the site
AT_ONCE = 60
MOST = 240  # blogs of a time for which nobody was named
REMEMBER_SECONDS = 15 * 60
Entry = dict[str, Any]


def _japanese_time(text: str) -> str:
    numbers = [int(number) for number in re.findall(r"\d+", text)][:6]
    try:
        return f"{datetime(*numbers):%Y-%m-%dT%H:%M:%S}+09:00" if len(numbers) >= 5 else ""
    except ValueError:
        return ""


def read_nogizaka(page: str, address: str) -> tuple[list[Entry], int]:
    """The blogs of one page, and how many there are altogether."""
    try:
        data = json.loads(page[page.index("{"):page.rindex("}") + 1])
        rows = [row for row in data["data"] if isinstance(row, dict)]
    except (ValueError, KeyError, TypeError) as exc:
        raise BlogRssError("官网的博客列表读不懂") from exc
    return [
        entry_from_html(
            str(row.get("text") or ""), title=html.unescape(str(row.get("title") or "")),
            link=str(row.get("link") or ""), published=_japanese_time(str(row.get("date") or "")),
            author=str(row.get("name") or ""), source=address,
        )
        for row in rows if row.get("link")
    ], int(data.get("count") or 0)


def _part(article: str, name: str) -> str:
    """What is inside of the element, with all the elements in there."""
    begin = re.search(rf'<(\w+)[^>]*class="[^"]*\b{re.escape(name)}(?![\w-])[^>]*>', article)
    if not begin:
        return ""
    depth = 1
    for tag in re.finditer(rf"<(/?){begin[1]}\b[^>]*>", article[begin.end():]):
        depth += -1 if tag[1] else 1
        if not depth:
            return article[begin.end():begin.end() + tag.start()]
    return article[begin.end():]


def read_hinatazaka(page: str, address: str) -> tuple[list[Entry], int]:
    """The same of the other site, which does not say how many there are."""
    entries = []
    for article in re.split(r'<div class="p-blog-article">', page)[1:]:
        link = re.search(r'href="([^"]*/diary/detail/\d+[^"]*)"', article[article.find("p-button__blog_detail"):])
        if not link:
            continue

        def words(name: str) -> str:
            return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", _part(article, name)))).strip()

        entries.append(entry_from_html(
            _part(article, "c-blog-article__text"), title=words("c-blog-article__title"),
            link=urljoin(address, html.unescape(link[1])), published=_japanese_time(words("c-blog-article__date")),
            author=words("c-blog-article__name"), source=address,
        ))
    return entries, 0


READERS = {"nogizaka": read_nogizaka, "hinatazaka": read_hinatazaka}


def last_page(page: str) -> int:
    """The number of the last page, from the links below the blogs of 日向坂46."""
    return max(map(int, re.findall(r"[?&](?:amp;)?page=(\d+)", page)), default=0)


def read_page(address: str) -> str:
    request = Request(address, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urlopen(request, timeout=15) as response:
            return read_limited(response, PAGE_BYTES, "官网的博客").decode("utf-8", "replace")
    except (OSError, HTTPException) as exc:
        raise BlogRssError(network_trouble(exc)) from exc


class OutOfTime(Exception):
    pass


def _at(entry: Entry) -> float:
    return parse_timestamp(entry["publishedAt"]).timestamp() if entry["publishedAt"] else 0.0


def _start(day: str) -> float:
    return datetime.fromisoformat(day).replace(tzinfo=JAPAN).timestamp()


def _end(day: str) -> float:
    return (datetime.fromisoformat(day).replace(tzinfo=JAPAN) + timedelta(days=1)).timestamp()


def _months(first: str, last: str) -> list[str]:
    """From the latest to the earliest, as the site wants to have them."""
    year, month = int(first[:4]), int(first[5:7])
    found = []
    while (year, month) <= (int(last[:4]), int(last[5:7])):
        found.append(f"{year}{month:02}")
        year, month = (year, month + 1) if month < 12 else (year + 1, 1)
    return found[::-1]


class OldBlogs:
    """What the sites have of some members or some days.  `keep` takes in what was found."""

    def __init__(
        self, keep: Callable[[str, list[Entry]], None], read: Callable[[str], str] = read_page,
        number: Callable[[str, str], str] = member_number, pause: float = PAUSE_SECONDS,
    ) -> None:
        self.keep = keep
        self.read = read
        self.number = number
        self.pause = pause
        self.lock = threading.Lock()  # nobody asks the sites twice at the same time
        self.done: dict[tuple[str, ...], float] = {}  # what was looked up, and when
        self.gone: set[str] = set()  # members without blogs there
        self.asked_at: dict[str, float] = {}
        self.until = 0.0
        self.places: dict[int, float] = {}  # when some blogs of 乃木坂46 were written, counted from the first one
        self.total = 0

    # -- asking ------------------------------------------------------------------

    def _page(self, service: str, **values: Any) -> tuple[list[Entry], int, str]:
        wait = self.asked_at.get(service, float("-inf")) + self.pause - time.monotonic()
        if time.monotonic() + max(wait, 0) >= self.until:
            raise OutOfTime
        time.sleep(max(wait, 0))
        address = LISTS[service].format(**{"number": "", "size": 1, "start": 0, "page": 0} | values) + values.get("more", "")
        try:
            page = self.read(address)
        finally:
            self.asked_at[service] = time.monotonic()
        entries, total = READERS[service](page, address)
        self.keep(service, entries)
        return entries, total, page

    def _once(self, *key: str) -> bool:
        """Whether this was not looked up a moment ago."""
        now = time.monotonic()
        self.done = {key: at for key, at in self.done.items() if now - at < REMEMBER_SECONDS}
        return key not in self.done

    # -- one member ----------------------------------------------------------------

    def _of_member(self, service: str, name: str, first: str, last: str, order: str, count: int) -> None:
        number = self.number(service, name)
        if not number or not self._once(name):
            return
        if service == "nogizaka":
            entries, *_ = self._page(service, number=number, size=EVERYTHING)
            self._note(name, entries)
            if entries or not current([name]):
                self.done[(name,)] = time.monotonic()
        elif first:
            for month in _months(first, last):
                if self._once(name, month):
                    self._pages(service, more=f"&dy={month}", number=number)
                    self.done[name, month] = time.monotonic()
        elif order:
            entries, _, page = self._page(service, number=number)
            self._note(name, entries)
            if last_one := last_page(page):
                self._page(service, number=number, page=last_one if order == "oldest" else random.randint(1, last_one))
        else:
            self._pages(service, name=name, number=number, most=count)
            if not count:
                self.done[(name,)] = time.monotonic()

    def _note(self, name: str, entries: list[Entry]) -> None:
        (self.gone.discard if entries else self.gone.add)(name)

    def _pages(self, service: str, *, name: str = "", most: int = 0, more: str = "", **values: Any) -> int:
        page, last, found = 0, 0, 0
        while page <= last:
            entries, _, text = self._page(service, page=page, more=more, **values)
            if name and not page:
                self._note(name, entries)
            found += len(entries)
            if not entries or most and found >= most:
                break
            page, last = page + 1, max(last, last_page(text))
        return found

    # -- some days of everybody --------------------------------------------------------

    def _of_days(self, service: str, first: str, last: str) -> None:
        if not self._once(service, first, last):
            return
        if service == "hinatazaka":
            found = 0
            for days in [first.replace("-", "")] if first == last else _months(first, last):
                if found < MOST:
                    found += self._pages(service, more=f"&dy={days}", most=MOST - found)
        else:
            start = self._where(_end(last))
            for page in range(MOST // AT_ONCE):
                entries = self._look(start + page * AT_ONCE, AT_ONCE)
                if len(entries) < AT_ONCE or _at(entries[-1]) < _start(first):
                    break
        self.done[service, first, last] = time.monotonic()

    def _look(self, place: int, size: int = 1) -> list[Entry]:
        entries, total, _ = self._page("nogizaka", size=size, start=place)
        if total < self.total:  # somebody has graduated, and all places have changed
            self.places = {}
        self.total = total
        self.places |= {
            total - place - index: _at(entries[index]) for index in {0, len(entries) - 1} if entries
        }
        return entries

    def _where(self, moment: float) -> int:
        """How many blogs are newer: the list of 乃木坂46 only knows places, no days."""
        self._look(0)
        if 1 not in self.places:
            self._look(self.total - 1)
        for step in range(24):
            known = {self.total - place: at for place, at in self.places.items()}
            low = max((place for place, at in known.items() if at >= moment), default=0)
            high = min((place for place, at in known.items() if at < moment and place > low), default=low)
            if high - low <= AT_ONCE // 4:
                break
            # Blogs are spread quite evenly, so a guess is mostly nearer than the middle.
            share = (known[low] - moment) / (known[low] - known[high]) if step % 3 < 2 else 0.5
            self._look(min(max(low + round((high - low) * share), low + 1), high - 1))
        return low

    # -- from outside -------------------------------------------------------------------

    def look_up(
        self, members: Iterable[tuple[str, str]], first: str = "", last: str = "", *,
        order: str = "", count: int = 0, seconds: float = 22,
    ) -> str:
        """Look for the blogs of some members, or of everybody on some days; says what went wrong.

        `count` is how many are enough, 0 means all of them; the order may be "oldest" or "any".
        """
        members, began = list(members), time.monotonic()
        if not self.lock.acquire(timeout=seconds):
            return "官网正在查，过一会儿再发一次会更全"
        problems = []

        def ask(service: str) -> None:
            try:
                for name in (name for of, name in members if of == service):
                    self._of_member(service, name, first, last, order, count)
                if not members and first:
                    self._of_days(service, first, last)
            except OutOfTime:
                problems.append("官网还没查完，过一会儿再发一次会更全")
            except (BlogRssError, OSError, HTTPException, ValueError) as exc:
                print(f"没能到官网查博客：{exc}")
                problems.append("官网现在读不到，只有已经存下的")

        try:
            self.until = began + seconds
            with ThreadPoolExecutor(len(SERVICES), "sakamichi-old-blogs") as workers:
                for _ in workers.map(ask, SERVICES):
                    pass
        finally:
            self.lock.release()
        if problems:
            return problems[0]
        empty = [name for _, name in members if name in self.gone]
        if there := current(empty):  # no blogs of somebody who has not left: it is the site
            return f"官网这次没有给出{'、'.join(there)}的博客，过一会儿再发一次"
        return f"{'、'.join(empty)}的博客已经从官网撤下，只有已经存下的" if empty else ""
