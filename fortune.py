"""When one can apply for a meet-and-greet at forTUNE music, the ticket shop of both groups.

The pages of the shop are public and say for every round from when until when it
is open, when the result comes and until when to pay.  Which events there are is
in its list, and for those that are missing there in the official news.  They
are read a few times a day, without signing in; applying is up to the user.

All times are Japan's, without a zone, such as "2026-12-25T14:00".
"""

from __future__ import annotations

import html
import re
import threading
import time
import unicodedata
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.error import HTTPError

from history import JAPAN
from meets import short_event
from answering.basics import plain_name
from nogizaka_downloader import atomic_write_json, format_timestamp, load_json, parse_timestamp
from portraits import Fetcher, fetch


SITE = "https://fortunemusic.jp/"
LIST = f"{SITE}event_list/"
ARTISTS = {"乃木坂46": "nogizaka", "日向坂46": "hinatazaka"}
LOOK_AGAIN = timedelta(hours=6)
TRY_AGAIN = timedelta(minutes=30)
READ_AGAIN = timedelta(hours=12)  # the page of an event that the list says nothing new about
FORGET = timedelta(days=300)
PAUSE = 1.0
NOT_PAGES = {"event_list", "information", "information_detail", "artist", "page", "default", "event"}
IN_NEWS = re.compile(r"fortunemusic\.jp/([A-Za-z0-9_\-]{4,60})/?(?![\w\-/])")

LAST_CALL = timedelta(hours=3)
BREAK = re.compile(r"<(?:br|/p|/div|/li|/tr|/h\d|/dt|/dd|/button)\b[^>]*>", re.I)
DAY = r"(?:(\d{4})年)?(\d{1,2})月(\d{1,2})日(?:\([^)]*\))?"
CLOCK = r"(\d{1,2}):(\d{2})"
PERIOD = re.compile(rf"{DAY}{CLOCK}[~〜～]{DAY}{CLOCK}")
ROUND = re.compile(r"第\d+次")


def lines_of(markup: str) -> list[str]:
    """The text, written the same way everywhere: "(1)2026年12月6日(日)10:00"."""
    markup = re.sub(r"(?s)<(script|style)\b.*?</\1>|<!--.*?-->", "", markup)
    text = html.unescape(re.sub(r"<[^>]+>", "", BREAK.sub("\n", re.sub(r"\s*\n\s*", " ", markup))))
    lines = (" ".join(unicodedata.normalize("NFKC", line).split()) for line in text.splitlines())
    return [line for line in lines if line]


def _moment(year: Any, month: Any, day: Any, hour: Any, minute: Any) -> str:
    """ "24:00" is the beginning of the next day."""
    late, hour = divmod(int(hour), 24)
    return (datetime(int(year), int(month), int(day), hour, int(minute)) + timedelta(days=late)).isoformat(timespec="minutes")


def _periods(lines: list[str]) -> list[dict[str, str]]:
    """The rounds, each with its name before the time or on the line above."""
    found, above = [], ""
    for line in lines:
        packed = line.replace(" ", "")
        if time_of := PERIOD.search(packed):
            year, month, day, hour, minute, until, *end = time_of.groups()
            name = ROUND.search(packed[:time_of.start()]) or ROUND.search(above)
            try:
                if not year:
                    continue
                start = _moment(year, month, day, hour, minute)
                close = _moment(until or year, *end)
                if close < start and not until:  # over New Year
                    close = _moment(int(year) + 1, *end)
            except ValueError:
                continue
            if start < close:
                found.append({"name": name[0] if name else "", "start": start, "end": close})
        above = packed
    return found


def read_list(page: str) -> list[dict[str, Any]]:
    """The events of both groups that the shop has on its list."""
    found = []
    for box in page.split('class="artistBox"')[1:]:
        artist = re.search(r'class="itemHdg">(.*?)</em>', box, re.S)
        link = re.search(r'<a href="(?:https://fortunemusic\.jp)?/([\w\-]+)/?"', box)
        service = ARTISTS.get("".join(lines_of(artist[1])).replace(" ", "")) if artist else None
        if service and link and link[1] not in NOT_PAGES:
            found.append({"id": link[1], "service": service, "rounds": _periods(lines_of(box))})
    return found


def _about(lines: list[str], heading: str) -> list[str]:
    """What stands below 【heading】, up to the next one."""
    for index, line in enumerate(lines):
        if found := re.search(rf"【{heading}[^】]*】(.*)", line):
            rest = lines[index + 1:]
            end = next((number for number, other in enumerate(rest) if other.startswith(("【", "注意事項"))), len(rest))
            return [part for part in (found[1].strip(), *rest[:end]) if part]
    return []


def _rounds(page: str) -> list[dict[str, str]]:
    """Each round of the page of an event, with everything the shop says about it."""
    found = []
    for box in re.split(r'class="tgl0\d js_tgl"', page)[1:]:
        lines = lines_of(box.partition("listNoti")[0])
        period = _periods(lines)
        if not period:
            continue
        entry = period[0]
        marks = dict(re.findall(r'data-day([1-4])="(\d{4}/\d{1,2}/\d{1,2} \d{1,2}:\d{2})"', box))
        told = {number: datetime.strptime(text, "%Y/%m/%d %H:%M") for number, text in marks.items()}
        result = told.get("3")
        # The mark is a little early; the words say the time that was meant.
        for before, line in zip(lines, lines[1:]):
            said = re.match(rf"{DAY}{CLOCK}", line.replace(" ", "")) if before == "抽選結果" else None
            if said:
                year = said[1] or str((result or datetime.fromisoformat(entry["end"])).year)
                result = datetime.fromisoformat(_moment(year, *said.groups()[1:]))
        for name, when in (("result", result), ("pay_by", told.get("4"))):
            if when and when.isoformat(timespec="minutes") >= entry["end"]:
                entry[name] = when.isoformat(timespec="minutes")
        found.append(entry)
    return found


def read_event(page: str) -> dict[str, Any]:
    """What the page of one event says.  Raises ValueError if it is something else."""
    heading = re.search(r'<h1\b[^>]*class="hdg03"[^>]*>(.*?)</h1>', page, re.S)
    lines = lines_of(page)
    rounds = _rounds(page) or _periods(lines)
    if not heading or not rounds:
        raise ValueError("这不是报名页面")
    whole = " ".join(lines_of(heading[1]))
    title = re.sub(rf"^(?:【[^】]*】\s*)*(?:(?:{'|'.join(ARTISTS)})\s*)?", "", whole)
    days = []
    for line in _about(lines, "日程"):
        if found := re.search(DAY, line.replace(" ", "")):
            if found[1]:
                days.append(date(*map(int, found.groups())).isoformat())
    parts = {
        found[1]: f"{int(found[2]):02}:{found[3]}" for line in lines
        if (found := re.match(rf"[<〈]?第(\d+)部[>〉]?.*?イベント開始{CLOCK}", line.replace(" ", "")))
    }
    members = []
    for line in _about(lines, "参加メンバー"):
        if line.startswith(("※", "■", "・")):
            continue
        for name in re.split(r"[、,・/]", re.sub(r"\([^)]*\)", "", line)):
            if (name := name.strip()) and len(name) <= 12 and not re.search(r"[。:※]", name):
                members.append(name)
    return {
        "title": short_event(title), "sale": "first" if "先着" in whole else "drawn" if "抽選応募" in whole or "抽選結果" in lines else "",
        "rounds": rounds, "days": sorted(set(days)), "parts": parts, "members": list(dict.fromkeys(members)),
    }


def pages_in(text: str) -> list[str]:
    """The events a piece of news links to."""
    return [name for name in dict.fromkeys(IN_NEWS.findall(text)) if name not in NOT_PAGES]


def state_of(entry: dict[str, str], now: str) -> str:
    return "before" if now < entry["start"] else "open" if now < entry["end"] else "over"


def _left(until: str, now: datetime) -> str:
    minutes = max(1, int((datetime.fromisoformat(until) - now).total_seconds()) // 60)
    return f"{minutes // 60} 小时" if minutes >= 60 else f"{minutes} 分钟"


def _when(moment: str) -> str:
    return f"{int(moment[5:7])}月{int(moment[8:10])}日 {moment[11:]}"


def worth_telling(event: dict[str, Any], now: datetime, done: Iterable[str] = ()) -> list[tuple[str, str, str]]:
    """What to say about an event right now: a mark of its own, a title and the words.

    "done" are the rounds the user has applied in.
    """
    told = []
    for entry in event["rounds"]:
        if state_of(entry, now.isoformat(timespec="minutes")) != "open":
            continue
        mark, name = f"{event['id']}:{entry['name']}:{entry['end']}", entry["name"]
        if datetime.fromisoformat(entry["end"]) - now <= LAST_CALL:
            if name not in done:
                told.append((f"{mark}:close", "见面会报名快截止了", f"{event['title']} {name}报名还有 {_left(entry['end'], now)}截止（日本时间 {entry['end'][11:]}）"))
        else:
            how = {"drawn": "。是抽选，不用抢在前面", "first": "，先到先得"}.get(event["sale"], "")
            told.append((f"{mark}:open", "见面会开始报名", f"{event['title']} {name}开始报名，日本时间 {_when(entry['end'])} 截止{how}"))
    return told


def as_schedule(event: dict[str, Any], now: str) -> list[dict[str, Any]]:
    """The coming dates the way the official schedule writes its entries."""
    found = []
    for entry in event["rounds"]:
        for name, what in (("start", "报名开始"), ("end", "报名截止")):
            if entry[name] > now:
                found.append({
                    "id": f"{event['service']}:fortune/{event['id']}/{entry['name']}/{name}", "kind": "ticket",
                    "day": entry[name][:10], "time": entry[name][11:], "until": "", "where": " ".join(filter(None, (entry["name"], what))),
                    "title": event["title"], "members": [], "about": "" if name == "end" or "result" not in entry else f"结果公布：日本时间 {_when(entry['result'])} 以后",
                    "links": [], "page": event["page"],
                    "signup": {"event": event["id"], "round": entry["name"], "end": name == "end"},
                })
    return found


class FortuneMusic:
    """The events that are still to come, kept in one file."""

    def __init__(
        self, path: Path, news: Callable[[], dict[str, str]] = dict, fetcher: Fetcher = fetch,
        now: Callable[[], datetime] = lambda: datetime.now(UTC), pause: float = PAUSE,
    ) -> None:
        self.path = path
        self.news = news  # the events the official news link to, each with its group
        self.fetch = fetcher
        self.now = now
        self.pause = pause
        self.lock = threading.RLock()
        self.running: threading.Thread | None = None

    def _load(self) -> dict[str, Any]:
        try:
            saved = load_json(self.path)
        except (OSError, ValueError):
            return {}
        return saved if isinstance(saved, dict) else {}

    def _keep(self, **values: Any) -> None:
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(self.path, self._load() | values)

    def _text(self, address: str) -> str:
        return self.fetch(address)[0].decode("utf-8", "replace")

    def _is_due(self) -> bool:
        known = self._load()
        waited = [(known.get("checked"), LOOK_AGAIN), (known.get("tried"), TRY_AGAIN)]
        return all(not moment or self.now() - parse_timestamp(moment) >= pause for moment, pause in waited)

    @property
    def japan(self) -> datetime:
        return self.now().astimezone(JAPAN).replace(tzinfo=None, second=0, microsecond=0)

    def _is_over(self, event: dict[str, Any]) -> bool:
        """Neither a round nor a day is left."""
        last = max([*event["days"], *(entry.get("pay_by") or entry["end"] for entry in event["rounds"])], default="")
        return last[:10] < self.japan.date().isoformat()

    def refresh(self) -> None:
        moment = format_timestamp(self.now())
        self._keep(tried=moment)
        saved = self._load()
        known: dict[str, Any] = saved.get("events") or {}
        # Nothing has to be asked again about what is over or was never there.
        gone = {name: since for name, since in (saved.get("gone") or {}).items() if self.now() - parse_timestamp(since) < FORGET}
        listed = {entry["id"]: entry for entry in read_list(self._text(LIST))}
        wanted = {name: service for name, service in self.news().items() if name not in gone}
        wanted |= {name: event["service"] for name, event in known.items()}
        wanted |= {name: entry["service"] for name, entry in listed.items()}
        events: dict[str, Any] = {}
        for name, service in wanted.items():
            before = known.get(name)
            if before and not self._has_news(before, listed.get(name)):
                event = before
            else:
                time.sleep(self.pause)
                try:
                    found = read_event(self._text(f"{SITE}{name}/"))
                except HTTPError as exc:
                    if exc.code == 404 and not before:
                        gone[name] = moment
                    found = None
                except (OSError, ValueError):
                    found = None
                if found is None and not before:
                    continue
                event = before if found is None else {
                    "id": name, "service": service, "page": f"{SITE}{name}/", "read": moment,
                    **found, "rounds": self._all_rounds(before, found["rounds"]),
                }
            if self._is_over(event):
                gone[name] = moment
            else:
                events[name] = event
        self._keep(events=events, gone=gone, checked=moment)

    def _has_news(self, event: dict[str, Any], listed: dict[str, Any] | None) -> bool:
        if self.now() - parse_timestamp(event["read"]) >= READ_AGAIN:
            return True
        rounds = {(entry["name"], entry["start"], entry["end"]) for entry in event["rounds"]}
        return any((entry["name"], entry["start"], entry["end"]) not in rounds for entry in (listed or {}).get("rounds", []))

    def _all_rounds(self, before: dict[str, Any] | None, rounds: list[dict[str, str]]) -> list[dict[str, str]]:
        """The shop takes old rounds away, but their results may still be waited for."""
        now, names = self.japan.isoformat(timespec="minutes"), {entry["name"] for entry in rounds}
        old = [entry for entry in (before or {}).get("rounds", []) if entry["end"] <= now and entry["name"] not in names]
        return sorted([*old, *rounds], key=lambda entry: entry["start"])

    def refresh_quietly(self) -> None:
        try:
            self.refresh()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"forTUNE music 的报名时间没有读到：{exc}")

    def refresh_soon(self) -> bool:
        """Read it in the background when it is time to; whether that is going on."""
        with self.lock:
            if self.running and self.running.is_alive():
                return True
            if not self._is_due():
                return False
            self.running = threading.Thread(target=self.refresh_quietly, name="fortune-music", daemon=True)
            self.running.start()
            return True

    def events(self, service: str) -> list[dict[str, Any]]:
        """What can be applied for first comes first."""
        now = self.japan.isoformat(timespec="minutes")
        found = [event for event in (self._load().get("events") or {}).values() if event.get("service") == service and not self._is_over(event)]
        return sorted(found, key=lambda event: min((entry["end"] for entry in event["rounds"] if entry["end"] > now), default="9999"))

    def find(self, item_id: str) -> dict[str, Any] | None:
        """An entry of as_schedule()."""
        now = self.japan.isoformat(timespec="minutes")
        return next((item for event in self.events(item_id.partition(":")[0]) for item in as_schedule(event, now) if item["id"] == item_id), None)


def takes_part(event: dict[str, Any], names: Iterable[str]) -> list[str]:
    """Which of these members one can meet there."""
    there = {plain_name(name) for name in event["members"]}
    return [name for name in names if plain_name(name) in there]
