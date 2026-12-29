"""Reads blogs and news from the RSS server of the user, also while the program is away.

The program tells which feeds there are and where new articles are to go.  What
it has itself comes with the copy; only what is newer is kept here.  Each
article that was sent to a chat is written down before it is sent, and what was
sent from here the program hears first of all when it is back.  So nothing comes
twice, whichever of the two was first.
"""

import asyncio
import datetime
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from astrbot.api import logger

from .answering.basics import SERVICES, UTC, format_timestamp, japan_day, parse_timestamp
from .answering.feeds import BlogRssError, entry_text, fetch_feed, picture_address
from .answering.sites import CATEGORY_NAMES, SOURCES, kind_of, news_category, service_of

CHECK_SECONDS = 60 * 60  # while the program is there and reads the feeds itself
AGAIN_SECONDS = 10 * 60  # when a feed could not be read, or a chat got nothing
FRESH_SECONDS = 60
DAY = 24 * 60 * 60
FORGET_SECONDS = 4 * DAY
MOST_ROWS = 200  # of one source
ATTEMPTS = 3
LATER = 1 << 40  # behind everything the program has numbered


class Reader:
    def __init__(self, path: Path, known, looked):
        self.path = path
        self.looked = looked  # called when the feeds were read
        self.known = known  # under which names the copy has the articles of some days
        self.plan: dict = {}
        self.found: dict[str, dict[str, dict]] = {}  # what the copy does not have, by source and name
        self.sent: dict[str, list] = {}  # "chat article" -> [when, whether the program knows, title, who]
        self.read: dict[str, float] = {}  # when each source was read last
        self.problem = ""
        self.answers: dict[str, dict] = {}  # what the server called its last answers
        self.task: asyncio.Task | None = None
        self.tried = float("-inf")
        self.tries: dict[str, tuple[int, float]] = {}
        self.one = asyncio.Lock()  # for whoever changes what was found

    # -- what is kept ------------------------------------------------------------

    def load(self) -> None:
        try:
            state = json.loads(self.path.read_text("utf-8"))
            self.plan, self.found, self.sent, self.read = (state[name] for name in ("plan", "found", "sent", "read"))
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save(self) -> None:
        now = time.time()
        self.sent = {name: value for name, value in self.sent.items() if now - value[0] < FORGET_SECONDS}
        state = {name: getattr(self, name) for name in ("plan", "found", "sent", "read")}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        part.unlink(missing_ok=True)
        # The address of the user's server may have a key in it.
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
            json.dump(state, file, ensure_ascii=False)
        part.replace(self.path)

    async def forget(self) -> None:
        """The user wants nothing to be kept here."""
        await self.stop()
        self.plan, self.found, self.sent, self.read, self.problem, self.answers = {}, {}, {}, {}, "", {}
        self.path.unlink(missing_ok=True)

    async def stop(self) -> None:
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None

    def heard(self, plan: dict) -> None:
        """Which feeds there are, and where new articles go; an older program says nothing."""
        if plan == self.plan:
            return
        if plan.get("feeds") != self.plan.get("feeds"):
            self.tried, self.problem, self.answers = float("-inf"), "", {}
        self.plan = plan
        sources = self.sources()
        self.found = {source: rows for source, rows in self.found.items() if source in sources}
        self.read = {source: moment for source, moment in self.read.items() if source in sources}
        self._save()

    def report(self) -> dict:
        return {"reads": bool(self.plan.get("feeds")), "problem": self.problem}

    def sources(self) -> set[str]:
        return {source for source, _ in self.plan.get("feeds") or []}

    def until(self, kind: str) -> float:
        """Up to when the articles are complete, 0 if some were never read here."""
        return min((self.read.get(source, 0.0) for source in self.sources() if kind_of(source) == kind), default=0.0)

    # -- reading -----------------------------------------------------------------

    def look(self, *, alone: bool) -> None:
        """Read the feeds in the background when it is time to."""
        every = self.plan.get("every", CHECK_SECONDS) if alone else CHECK_SECONDS
        self._start(min(every, AGAIN_SECONDS) if self.problem else every)

    async def fresh(self, patience: float) -> None:
        """Somebody asks for articles right now."""
        self._start(FRESH_SECONDS)
        if self.task:
            await asyncio.wait([self.task], timeout=patience)

    def _start(self, every: float) -> None:
        busy = self.task is not None and not self.task.done()
        if not busy and self.plan.get("feeds") and time.monotonic() - self.tried >= every:
            self.tried = time.monotonic()
            self.task = asyncio.create_task(self._look())

    async def _look(self) -> None:
        feeds = list(self.plan["feeds"])
        workers = ThreadPoolExecutor(len(SOURCES), "sakamichi-rss")  # the others in AstrBot need not wait for these
        loop = asyncio.get_running_loop()
        try:
            results = await asyncio.gather(
                *(loop.run_in_executor(workers, self._read, url) for _, url in feeds), return_exceptions=True
            )
        finally:
            workers.shutdown(wait=False, cancel_futures=True)
        problems = []
        async with self.one:
            found, read = dict(self.found), {}
            for (source, _), result in zip(feeds, results):
                if isinstance(result, BaseException):
                    problems.append(str(result) or type(result).__name__)
                    continue
                read[source] = time.time()
                if result:
                    found[source] = self._merged(source, found.get(source) or {}, result["entries"])
            try:
                await self._keep(found, read)
            except Exception as exc:
                self.answers = {}  # or a feed that has not changed would not be looked at again
                problems.append(f"存下的内容读不出来，{exc or type(exc).__name__}")
        problem = "；".join(dict.fromkeys(problems))
        if problem and problem != self.problem:
            logger.warning(f"没能读到博客和新闻，过一会儿再试：{problem}")
        self.problem = problem
        self.looked()

    def _read(self, url: str) -> dict | None:
        try:
            return fetch_feed(url, own_server=True, seen=self.answers.setdefault(url, {}))
        except BlogRssError:
            raise
        except Exception as exc:
            raise BlogRssError(f"RSS 内容无法读取：{type(exc).__name__}") from exc

    @staticmethod
    def _merged(source: str, rows: dict[str, dict], entries: list[dict]) -> dict[str, dict]:
        rows = dict(rows)
        number = max((row["number"] for row in rows.values()), default=LATER)
        for entry in reversed(entries):  # so that a later one has a higher number
            before = rows.get(entry["id"])
            number += before is None
            moment = parse_timestamp(entry["publishedAt"]).timestamp() if entry["publishedAt"] else time.time()
            if kind_of(source) == "blog":
                name, category = entry["member"], ""
            else:
                name = SERVICES[service_of(source)]
                category = CATEGORY_NAMES[news_category(entry["title"], entry["category"])]
            rows[entry["id"]] = {
                "at": before["at"] if before else moment, "number": before["number"] if before else number,
                "id": entry["id"], "member_name": name, "title": entry["title"], "title_zh": "",
                "category_name": category, "body": entry_text(entry), "translation": "",
                "pictures": [picture_address(picture) for picture in entry["images"]],
            }
        return rows

    async def tidy(self) -> None:
        """A newer copy has come, and with it what need not be kept here any more."""
        async with self.one:
            await self._keep(self.found, {})

    async def _keep(self, found: dict[str, dict[str, dict]], read: dict[str, float]) -> None:
        """Only what the copy does not have; until that is known nobody may take an article for a new one."""
        new = {}
        for source, rows in found.items():
            newest = newest_first(rows)[:MOST_ROWS]
            known = await asyncio.to_thread(self.known, source, *map(day, (newest[-1], newest[0]))) if newest else set()
            new[source] = {row["id"]: row for row in newest if row["id"] not in known}
        sources = self.sources()  # which may have changed in the meantime
        self.found = {source: rows for source, rows in new.items() if source in sources}
        self.read = {source: at for source, at in (self.read | read).items() if source in sources}
        self._save()

    def newer(self, source: str) -> list[dict]:
        """The articles the copy does not have, the newest first."""
        return newest_first(self.found.get(source) or {})

    # -- passing on --------------------------------------------------------------

    def next(self, ready) -> tuple[str, str, str] | None:
        """A chat, its scene and a new article it has not got yet, the earliest first."""
        now = time.time()
        waiting = []
        for source in self.plan.get("forward") or []:
            # News only have a date, so it may be the end of that day.
            oldest = now - DAY * (2 if kind_of(source) == "news" else 1)
            waiting += [row for row in self.newer(source) if row["at"] >= oldest]
        for row in sorted(waiting, key=lambda row: (row["at"], row["number"])):
            for umo, scene in (self.plan.get("chats") or {}).items():
                name = f"{umo} {row['id']}"
                if name not in self.sent and self.tries.get(name, (0, 0.0))[1] <= time.monotonic() and ready(umo):
                    return umo, scene, row["id"]
        return None

    def mark(self, umo: str, article: str, *, told: bool) -> None:
        """It was sent, or is about to be."""
        row = next((rows[article] for rows in self.found.values() if article in rows), {})
        self.sent[f"{umo} {article}"] = [time.time(), told, row.get("title", ""), row.get("member_name", "")]
        self._save()

    def failed(self, umo: str, article: str) -> None:
        """It certainly did not arrive; after a few attempts it is left to the program."""
        name = f"{umo} {article}"
        self.sent.pop(name, None)
        count = self.tries.get(name, (0, 0.0))[0] + 1
        self.tries[name] = count, time.monotonic() + AGAIN_SECONDS if count < ATTEMPTS else float("inf")
        self._save()

    def untold(self) -> list[dict]:
        """What was sent from here since the program was there."""
        return [
            {"umo": name.rpartition(" ")[0], "article": name.rpartition(" ")[2], "at": at, "title": title, "member": member}
            for name, (at, told, title, member) in self.sent.items() if not told
        ]

    def told(self, items: list[dict]) -> None:
        if items:
            for item in items:
                if value := self.sent.get(f"{item['umo']} {item['article']}"):
                    value[1] = True
            self._save()


def newest_first(rows: dict[str, dict]) -> list[dict]:
    return sorted(rows.values(), key=lambda row: (row["at"], row["number"]), reverse=True)


def day(row: dict) -> str:
    return japan_day(format_timestamp(datetime.datetime.fromtimestamp(row["at"], UTC)))
