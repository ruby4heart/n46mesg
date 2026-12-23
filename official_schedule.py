"""What both groups do day by day, as the official sites announce it.

Television, radio, streams, magazines, concerts.  Nogizaka answers with JSON and
names the members of every entry.  Hinatazaka has a page for each month, and the
members only on the page of the entry itself; most entries come back every week,
so there are few of those pages, and each is read once.

A programme at "25:30" is on the air at 1:30 of the next day, and that is how it
is kept.  All times are Japan's.
"""

from __future__ import annotations

import html
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urljoin

from history import JAPAN
from nogizaka_downloader import atomic_write_json, format_timestamp, load_json, parse_timestamp
from portraits import LISTS, Fetcher, fetch


KINDS = {
    "tv": "电视", "radio": "电台", "web": "网络", "book": "杂志", "live": "演出", "event": "活动",
    "stage": "舞台", "release": "发售", "ticket": "票务", "other": "其他",
}
SITES = {
    "nogizaka": "https://www.nogizaka46.com/s/n46/api/list/schedule?dy={0}",
    "hinatazaka": "https://www.hinatazaka46.com/s/official/media/list?ima=0000&dy={0}",
}
DETAIL = "https://www.hinatazaka46.com/s/official/media/detail/{0}"
# How the sites call them.  Birthdays are known to the program itself.
KIND_OF = {
    "tv": "tv", "radio": "radio", "web": "web", "mobile": "web", "book": "book", "live": "live",
    "event": "event", "musical": "stage", "stage": "stage", "release": "release", "ticket": "ticket",
    "テレビ": "tv", "ラジオ": "radio", "配信": "web", "WEB連載": "web", "WEB": "web", "雑誌": "book", "新聞": "book",
    "書籍": "book", "ライブ": "live", "イベント": "event", "ミート＆グリート": "event", "握手会": "event",
    "舞台": "stage", "リリース": "release", "チケット": "ticket",
}
BIRTHDAYS = {"birthday", "誕生日"}
MONTHS_AHEAD = 2
LOOK_AGAIN = timedelta(hours=6)
TRY_AGAIN = timedelta(minutes=15)
DETAILS_AT_ONCE = 60
CONNECTIONS = 4
ABOUT_LENGTH = 600
CLOCK = re.compile(r"(\d{1,2}):(\d{2})")
ANNOUNCED = re.compile(r"^([^「」『』]{0,40})[「『](.+)[」』]([^「」『』]*)$")
# The links themselves are shown, not the lines that point to them.
POINTS_AT_LINK = re.compile(r"(?:こちら|コチラ)[!！。]?$|^(?:番組|公式|特設)[^。]{0,12}(?:サイト|ページ|HP|X|Twitter)$|^https?://")
BREAK = re.compile(r"<(?:br|/p|/div|/li)\b[^>]*>", re.I)


def plain_text(markup: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", "", BREAK.sub("\n", re.sub(r"\s*\n\s*", " ", markup))))
    lines = (" ".join(line.split()) for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def links_in(markup: str, base: str) -> list[str]:
    found = (urljoin(base, html.unescape(link)) for link in re.findall(r'<a\b[^>]*?href="([^"]+)"', markup))
    return list(dict.fromkeys(link for link in found if link.startswith(("https://", "http://"))))[:4]


def real_time(day: str, text: str) -> tuple[str, str]:
    """Day and time in Japan; "24:15" belongs to the night after `day`."""
    found = CLOCK.search(text)
    if not found or int(found[1]) > 29 or int(found[2]) > 59:
        return day, ""
    late, hour = divmod(int(found[1]), 24)
    return f"{date.fromisoformat(day) + timedelta(days=late)}", f"{hour:02}:{found[2]}"


def split_title(title: str, members: Iterable[str]) -> tuple[str, str]:
    """Station and programme, without the members that are shown beside it anyway.

    'TOKYO MX「小峠英二のなんて美だ！」池田瑛紗' is the programme on TOKYO MX.
    """
    title = " ".join(title.split())
    found = ANNOUNCED.match(title)
    if not found or "」" in found[2] and "「" not in found[2]:
        return "", title
    rest = re.sub(r"\s", "", found[3])
    for name in sorted({re.sub(r"\s", "", name) for name in members}, key=len, reverse=True):
        rest = rest.replace(name, "")
    if rest.strip("、・,&＆ほか他出演"):
        return "", title
    return found[1].strip(" ："), found[2].strip()


def read_nogizaka(page: str, names: dict[str, str]) -> list[dict[str, Any]]:
    found = []
    for row in json.loads(page[page.find("{"):page.rfind("}") + 1])["data"]:
        if row["cate"] in BIRTHDAYS:
            continue
        codes = [str(code) for entry in row.get("arti_code") or [] for code in (entry if isinstance(entry, list) else [entry])]
        found.append({
            "id": str(row["code"]), "kind": KIND_OF.get(row["cate"], "other"), "day": row["date"].replace("/", "-"),
            "from": row.get("start_time") or "", "until": row.get("end_time") or "", "title": html.unescape(row["title"]),
            "codes": codes, "members": [names[code] for code in codes if code in names],
            "about": plain_text(row.get("text") or ""), "links": links_in(row.get("text") or "", row["link"]),
            "page": row["link"].partition("?")[0],
        })
    return found


def read_hinatazaka(page: str, month: str) -> list[dict[str, Any]]:
    found = []
    for group in page.split('class="p-schedule__list-group"')[1:]:
        number = re.search(r'c-schedule__date--list">\s*<span>(\d+)</span>', group)
        for item in group.split('<li class="p-schedule__item"')[1:]:
            code = re.search(r'/media/detail/(\w+)', item)
            kind, time, title = (
                plain_text(part[1]) if (part := re.search(rf'class="{name}[^>]*>(.*?)</', item, re.S)) else ""
                for name in ("c-schedule__category", "c-schedule__time--list", "c-schedule__text")
            )
            if not number or not code or not title or kind in BIRTHDAYS:
                continue
            start, _, until = time.partition("～")
            found.append({
                "id": code[1], "kind": KIND_OF.get(kind, "other"), "day": f"{month[:4]}-{month[4:]}-{int(number[1]):02}",
                "from": start, "until": until, "title": title, "members": [], "about": "", "links": [],
                "page": DETAIL.format(code[1]),
            })
    return found


def read_detail(page: str, address: str) -> dict[str, Any]:
    """Members and text from the page of one entry of Hinatazaka."""
    tags = re.search(r'c-article__tag">(.*?)</div>', page, re.S)
    text = re.search(r'p-article__text">(.*?)</div>\s*<div class="p-pager', page, re.S)
    return {
        "members": [plain_text(name) for name in re.findall(r"<a\b[^>]*>(.*?)</a>", tags[1], re.S)] if tags else [],
        "about": plain_text(text[1])[:ABOUT_LENGTH] if text else "",
        "links": links_in(text[1], address) if text else [],
    }


def finished(service: str, row: dict[str, Any]) -> dict[str, Any]:
    day, time = real_time(row["day"], row["from"])
    where, title = split_title(row["title"], row["members"])
    # What only says the title again says nothing.
    whole = "".join(row["title"].split())
    lines = [
        line for line in row["about"].splitlines()
        if line and "".join(line.split()) not in whole and not POINTS_AT_LINK.search(line)
    ]
    return {
        "id": f"{service}:{row['id']}", "kind": row["kind"], "day": day, "time": time,
        "until": real_time(row["day"], row["until"])[1] if time else "", "where": where, "title": title,
        "members": row["members"], "about": "\n".join(lines)[:ABOUT_LENGTH], "links": row["links"], "page": row["page"],
    }


class OfficialSchedule:
    """The schedule of both groups, kept in one file and read again a few times a day."""

    def __init__(self, path: Path, fetcher: Fetcher = fetch, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.path = path
        self.fetch = fetcher
        self.now = now
        self.lock = threading.RLock()
        self.running: dict[str, threading.Thread] = {}
        self._data: dict[str, Any] | None = None

    def _load(self) -> dict[str, Any]:
        with self.lock:
            if self._data is None:
                try:
                    self._data = load_json(self.path)
                except (OSError, ValueError):
                    self._data = {}
                if not isinstance(self._data, dict):
                    self._data = {}
            return self._data

    def release(self) -> None:
        """Nothing of it has to stay in memory while no window is open."""
        with self.lock:
            self._data = None

    # -- reading the sites -------------------------------------------------

    def _text(self, address: str) -> str:
        return self.fetch(address)[0].decode("utf-8", "replace")

    def _is_due(self, service: str) -> bool:
        known = self._load().get(service) or {}
        waited = [(known.get("checked"), LOOK_AGAIN), (known.get("tried"), TRY_AGAIN)]
        return all(not moment or self.now() - parse_timestamp(moment) >= pause for moment, pause in waited)

    def _detail(self, code: str) -> dict[str, Any] | None:
        address = DETAIL.format(code)
        try:
            return read_detail(self._text(address), address)
        except (OSError, ValueError):
            return None  # the next time then

    def _names(self, names: dict[str, str], rows: list[dict[str, Any]]) -> dict[str, str]:
        """Nogizaka writes numbers for its members."""
        names = dict(names)
        if any(code not in names for row in rows for code in row["codes"]):
            page = self._text(LISTS["nogizaka"])
            for member in json.loads(page[page.find("{"):page.rfind("}") + 1])["data"]:
                names[str(member.get("code"))] = str(member.get("name") or "")
        return names

    def refresh(self, service: str) -> None:
        """Read this month and the next ones; whatever fails keeps what was known."""
        known = self._load().get(service) or {}
        with self.lock:
            self._load()[service] = known | {"tried": format_timestamp(self.now())}
        today = self.now().astimezone(JAPAN).date()
        months = [divmod(today.year * 12 + today.month - 1 + ahead, 12) for ahead in range(MONTHS_AHEAD + 1)]
        names, details = known.get("names") or {}, known.get("details") or {}
        month_names = [f"{year}{month + 1:02}" for year, month in months]
        with ThreadPoolExecutor(CONNECTIONS) as pool:
            pages = list(pool.map(lambda name: self._text(SITES[service].format(name)), month_names))
            if service == "nogizaka":
                names = self._names(names, [row for page in pages for row in read_nogizaka(page, names)])
                rows = [row for page in pages for row in read_nogizaka(page, names)]
            else:
                rows = [row for page, name in zip(pages, month_names) for row in read_hinatazaka(page, name)]
                codes = list(dict.fromkeys(row["id"] for row in rows))
                wanted = [code for code in codes if code not in details][:DETAILS_AT_ONCE]
                details = {code: details[code] for code in codes if code in details}
                details |= {code: found for code, found in zip(wanted, pool.map(self._detail, wanted)) if found}
                rows = [row | details.get(row["id"], {}) for row in rows]
        # The beginning of the month before is of no use to anybody any more.
        first = f"{today.replace(day=1) - timedelta(days=1):%Y-%m-01}"
        this_month = f"{today:%Y-%m-01}"
        past = [item for item in known.get("items") or [] if first <= item["day"] < this_month]
        seen: dict[tuple[str, str, str], dict[str, Any]] = {}
        for item in [*past, *(finished(service, row) for row in rows)]:
            seen[item["id"], item["day"], item["time"]] = item
        items = sorted(seen.values(), key=lambda item: (item["day"], bool(item["time"]), item["time"], item["title"]))
        moment = format_timestamp(self.now())
        with self.lock:
            data = self._load()
            data[service] = {"checked": moment, "tried": moment, "items": items} | (
                {"names": names} if service == "nogizaka" else {"details": details}
            )
            atomic_write_json(self.path, data)

    def refresh_quietly(self, service: str) -> None:
        try:
            self.refresh(service)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"官方日程没有读到：{exc}")

    def refresh_soon(self, service: str) -> bool:
        """Read it in the background when it is time to; whether that is going on."""
        with self.lock:
            thread = self.running.get(service)
            if thread and thread.is_alive():
                return True
            if not self._is_due(service):
                return False
            thread = threading.Thread(target=self.refresh_quietly, args=(service,), name=f"schedule-{service}", daemon=True)
            self.running[service] = thread
            thread.start()
            return True

    def keep_all(self) -> None:
        """Goes the same way as the page, which then knows that this is going on."""
        for service in SITES:
            if self.refresh_soon(service):
                self.running[service].join()

    # -- what is known -----------------------------------------------------

    def checked(self, service: str) -> str:
        return str((self._load().get(service) or {}).get("checked") or "")

    def items(self, service: str, first_day: str = "", last_day: str = "9999") -> list[dict[str, Any]]:
        found = (self._load().get(service) or {}).get("items") or []
        return [item for item in found if first_day <= item["day"] <= last_day]

    def find(self, item_id: str, day: str = "") -> dict[str, Any] | None:
        service = item_id.partition(":")[0]
        same = [item for item in self.items(service) if item["id"] == item_id] if service in SITES else []
        return next((item for item in same if item["day"] == day), same[0] if same else None)


def is_told(date_in_news: dict[str, Any], category: str, official: list[dict[str, Any]]) -> bool:
    """Whether the official schedule already has what a news article mentions.

    Deadlines are only in the news.
    """
    if date_in_news["deadline"] or category not in {"media", "live"}:
        return False
    kinds = {"live", "event", "stage"} if category == "live" else {"tv", "radio", "web", "book"}
    return any(
        item["kind"] in kinds and (not date_in_news["time"] or item["time"] in {"", date_in_news["time"]})
        for item in official if item["day"] == date_in_news["day"]
    )


def calendar_file(name: str, items: list[dict[str, Any]], now: datetime) -> str:
    """The items for the calendar of a phone or of another program (RFC 5545)."""

    def words(text: str) -> str:
        return re.sub(r"([\\;,])", r"\\\1", text).replace("\n", "\\n")

    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//sakamichimsg//ZH", f"X-WR-CALNAME:{words(name)}"]
    for item in items:
        day = date.fromisoformat(item["day"])
        lines += ["BEGIN:VEVENT", f"UID:{item['id']}-{item['day']}-{item['time']}@sakamichimsg", f"DTSTAMP:{now.astimezone(UTC):%Y%m%dT%H%M%SZ}"]
        if item["time"]:
            start = datetime.fromisoformat(f"{item['day']}T{item['time']}:00+09:00")
            end = datetime.fromisoformat(f"{item['day']}T{item['until']}:00+09:00") if item["until"] else start + timedelta(hours=1)
            end += timedelta(days=end <= start)
            lines += [f"DTSTART:{start.astimezone(UTC):%Y%m%dT%H%M%SZ}", f"DTEND:{end.astimezone(UTC):%Y%m%dT%H%M%SZ}"]
        else:
            lines += [f"DTSTART;VALUE=DATE:{day:%Y%m%d}", f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}"]
        people = "、".join(item["members"][:6])
        lines.append(f"SUMMARY:{words(' · '.join(part for part in (item['title'], people) if part))}")
        if item["where"]:
            lines.append(f"LOCATION:{words(item['where'])}")
        lines.append(f"DESCRIPTION:{words(chr(10).join(part for part in (item['about'], item['page']) if part))}")
        lines += ["END:VEVENT"]
    # A line may have 75 bytes; what is longer goes on after a space.
    folded = []
    for line in [*lines, "END:VCALENDAR"]:
        rest = line
        while len(rest.encode("utf-8")) > 74:
            size = 74
            while len(rest[:size].encode("utf-8")) > 74:
                size -= 1
            folded.append(rest[:size])
            rest = " " + rest[size:]
        folded.append(rest)
    return "\r\n".join(folded) + "\r\n"
