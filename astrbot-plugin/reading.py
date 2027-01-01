"""Reads blogs and news from the RSS server of the user, also while the program is away.

The program tells which feeds there are and where new articles are to go.  What
it has itself comes with the copy; only what is newer is kept here.  Each
article that was sent to a chat is written down before it is sent, and what was
sent from here the program hears first of all when it is back.  So nothing comes
twice, whichever of the two was first.

New articles are translated here with the key or the model that is set in AstrBot,
or, if the user wants that, with the service that is set in the program.  The
program gets the translations as well, so that nothing is paid for twice.
"""

import asyncio
import datetime
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterable

from astrbot.api import logger

from .answering.basics import SERVICES, UTC, DownloadError, format_timestamp, japan_day, morning_of, parse_timestamp
from .answering.feeds import BlogRssError, entry_text, fetch_feed, picture_address, text_version
from .answering.online import OnlineWords
from .answering.people import concerns
from .answering.sites import CATEGORY_NAMES, SOURCES, kind_of, news_category, service_of
from .answering.translating import ArticleTranslator, BlogTranslationSettings, Wording, glossary_of

CHECK_SECONDS = 60 * 60  # while the program is there and reads the feeds itself
AGAIN_SECONDS = 10 * 60  # when a feed could not be read, or a chat got nothing
FRESH_SECONDS = 60
DAY = 24 * 60 * 60
FORGET_SECONDS = 4 * DAY
MOST_ROWS = 200  # of one source
ATTEMPTS = 3
TRANSLATE_AGAIN_SECONDS = 2 * 60  # after a translation that failed; after the last one it goes on without
AT_ONCE = 5  # translations handed to the program with one question
LATER = 1 << 40  # behind everything the program has numbered


class Reader:
    def __init__(self, path: Path, known, looked, own=dict):
        self.path = path
        self.own = own  # the service that is set in AstrBot, if any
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
        self.plan_mark = ""  # of the plan, so that the program sends it only when it is another one
        self.working: asyncio.Task | None = None  # translates one article after the other
        self.failures: dict[str, tuple[int, float]] = {}
        self.untranslated = ""  # why the last one could not be translated
        self.words = OnlineWords(path.with_name("online-words.json"))

    # -- what is kept ------------------------------------------------------------

    def load(self) -> None:
        self.words.load()
        if self.words.address:
            self.words.start()
        try:
            state = json.loads(self.path.read_text("utf-8"))
            self.plan, self.found, self.sent, self.read = (state[name] for name in ("plan", "found", "sent", "read"))
            self.plan_mark = state.get("plan_mark", "")
            proper = Wording().proper  # what earlier versions have translated
            for row in (row for rows in self.found.values() for row in rows.values()):
                row |= {name: proper(row[name]) for name in ("title_zh", "translation")}
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save(self) -> None:
        now = time.time()
        self.sent = {name: value for name, value in self.sent.items() if now - value[0] < FORGET_SECONDS}
        state = {name: getattr(self, name) for name in ("plan", "plan_mark", "found", "sent", "read")}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        part.unlink(missing_ok=True)
        # There is the key of the translation service, and maybe one in the address of the RSS server.
        with os.fdopen(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
            json.dump(state, file, ensure_ascii=False)
        part.replace(self.path)

    async def forget(self) -> None:
        """The user wants nothing to be kept here."""
        await self.stop()
        self.words.path.unlink(missing_ok=True)
        self.words.load()
        self.plan, self.found, self.sent, self.read, self.answers = {}, {}, {}, {}, {}
        self.plan_mark = self.problem = self.untranslated = ""
        self.path.unlink(missing_ok=True)

    async def stop(self) -> None:
        self.words.stop()
        tasks = [task for task in (self.task, self.working) if task]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.task = self.working = None

    def heard(self, plan: dict, mark: str = "") -> None:
        """Which feeds there are, and where new articles go; an older program says nothing."""
        if (plan, mark) == (self.plan, self.plan_mark):
            return
        self.plan_mark = mark
        if isinstance(server := plan.get("lists"), dict) and server != self.plan.get("lists"):
            self._ask_for_words(server)
        if plan.get("feeds") != self.plan.get("feeds"):
            self.tried, self.problem, self.answers = float("-inf"), "", {}
        if plan.get("translation") != self.plan.get("translation"):
            self.failures, self.untranslated = {}, ""
        self.plan = plan
        sources = self.sources()
        self.found = {source: rows for source, rows in self.found.items() if source in sources}
        self.read = {source: moment for source, moment in self.read.items() if source in sources}
        self._save()

    def _ask_for_words(self, server: dict) -> None:
        """The program says which server has the newest words."""
        try:
            self.words.choose(on=server.get("on") is True, address=server.get("address"))
        except (DownloadError, OSError) as exc:
            logger.warning(f"用不了联网词库：{exc}")
            return
        if self.words.address:
            self.words.start()
            self.words.again.set()

    def report(self) -> dict:
        return {
            "reads": bool(self.plan.get("feeds")), "problem": self.problem,
            "plan": self.plan_mark, "translates": bool(self.service()), "untranslated": self.untranslated,
            "own": bool(self.own()),
        }

    def sources(self) -> set[str]:
        return {source for source, _ in self.plan.get("feeds") or []}

    def service(self) -> dict:
        """Who translates here, with the names and the dictionary; nothing if nobody does."""
        if own := self.own():
            return {name: self.plan[name] for name in ("names", "glossary") if name in self.plan} | own
        return self.plan.get("translation") or {}

    def _translated_sources(self) -> set[str]:
        if not self.service():
            return set()
        chosen = set(self.plan.get("translate") or [])
        return chosen | {source for source in SOURCES if kind_of(source) == "blog"} if self.own() else chosen

    def until(self, kind: str) -> float:
        """Up to when the articles are complete, 0 if some were never read here."""
        return min((self.read.get(source, 0.0) for source in self.sources() if kind_of(source) == kind), default=0.0)

    # -- reading -----------------------------------------------------------------

    def look(self, *, alone: bool) -> None:
        """Read the feeds in the background when it is time to."""
        every = self.plan.get("every", CHECK_SECONDS) if alone else CHECK_SECONDS
        self._start(min(every, AGAIN_SECONDS) if self.problem else every)

    async def fresh(self, patience: float, translating: float = 0) -> None:
        """Somebody asks for articles right now."""
        self._start(FRESH_SECONDS)
        if self.task:
            await asyncio.wait([self.task], timeout=patience)
        self.translate()
        if self.working:
            await asyncio.wait([self.working], timeout=translating)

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
                    found[source] = self.merged(source, found.get(source) or {}, result["entries"])
            try:
                await self._keep(found, read)
            except Exception as exc:
                self.answers = {}  # or a feed that has not changed would not be looked at again
                problems.append(f"存下的内容读不出来，{str(exc) or type(exc).__name__}")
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
    def merged(source: str, rows: dict[str, dict], entries: list[dict]) -> dict[str, dict]:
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
            rows[entry["id"]] = {"at": moment, "number": number, "title_zh": "", "translation": ""} | (before or {}) | {
                "id": entry["id"], "member_name": name, "title": entry["title"],
                "category_name": category, "body": entry_text(entry),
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

    def _new(self, source: str) -> list[dict]:
        """What is still news."""
        # Official news only have a date, so it may be the end of that day.
        oldest = time.time() - DAY * (2 if kind_of(source) == "news" else 1)
        return [row for row in self.newer(source) if row["at"] >= oldest]

    # -- translating ---------------------------------------------------------------

    def translate(self) -> None:
        """Go on with what is not translated yet, in the background."""
        if (self.working is None or self.working.done()) and self._untranslated():
            self.working = asyncio.create_task(self._translate_all())

    def _untranslated(self) -> tuple[str, dict] | None:
        rows = [
            (source, row) for source in self._translated_sources() for row in self._new(source) if self._waits(source, row)
        ]
        rows = [(source, row) for source, row in rows if self.failures.get(row["id"], (0, 0.0))[1] <= time.monotonic()]
        # In the order they are to be passed on.
        return min(rows, key=lambda item: (item[1]["at"], item[1]["number"]), default=None)

    def _waits(self, source: str, row: dict) -> bool:
        """Whether there will be a translation; without one an article goes out as it is in the end."""
        return (
            source in self._translated_sources() and "of" not in row
            and self.failures.get(row["id"], (0, 0.0))[0] < ATTEMPTS
        )

    async def _translate_all(self) -> None:
        while found := self._untranslated():
            source, row = found
            try:
                answer = await asyncio.to_thread(translated, row, self.service())
            except Exception as exc:
                count = self.failures.get(row["id"], (0, 0.0))[0] + 1
                self.failures[row["id"]] = count, time.monotonic() + TRANSLATE_AGAIN_SECONDS
                if str(exc) != self.untranslated:
                    logger.warning(f"没能翻译新文章：{str(exc) or type(exc).__name__}")
                self.untranslated = str(exc) or type(exc).__name__
                self.looked()
                continue
            async with self.one:
                rows = self.found.get(source) or {}
                if row["id"] in rows:
                    self.found = self.found | {source: rows | {row["id"]: rows[row["id"]] | answer}}
                    self._save()
            if self.untranslated:
                self.untranslated = ""
                self.looked()

    def translations(self) -> list[dict]:
        """What was translated here and the program does not know yet, a few at a time."""
        rows = [row for rows in self.found.values() for row in rows.values() if "of" in row and not row.get("known")]
        return [
            {"article": row["id"], "of": row["of"], "titleZh": row["title_zh"], "bodyZh": row["translation"]}
            for row in rows[:AT_ONCE]
        ]

    # -- passing on --------------------------------------------------------------

    def next(self, ready) -> tuple[str, str, str] | None:
        """A chat, its scene and a new article it has not got yet, the earliest first."""
        waiting = [
            (row, f"{row['title']}\n{row['body']}" if kind_of(source) == "news" else "")
            for source in self.plan.get("forward") or [] for row in self._new(source) if not self._waits(source, row)
        ]
        for row, text in sorted(waiting, key=lambda one: (one[0]["at"], one[0]["number"])):
            for umo, scene in self._chats(row["id"], ready):
                if concerns(self.only(umo), row["member_name"], text):
                    return umo, scene, row["id"]
        return None

    def _chats(self, article: str, ready):
        """Those that can be spoken to and have not got it yet."""
        for umo, scene in (self.plan.get("chats") or {}).items():
            name = f"{umo} {article}"
            if name not in self.sent and self.tries.get(name, (0, 0.0))[1] <= time.monotonic() and ready(umo):
                yield umo, scene

    def only(self, umo: str) -> list[str]:
        """The members a chat has chosen, if it has."""
        return (self.plan.get("only") or {}).get(umo) or []

    def next_morning(self, ready) -> tuple[str, str, str] | None:
        """A chat that is to know what the day brings, and what this is called."""
        name = morning_of(self.plan.get("morning") or "", time.time())
        return next(((umo, scene, name) for umo, scene in self._chats(name, ready)), None) if name else None

    def mark(self, umo: str, article: str, *, told: bool) -> None:
        """It was sent, or is about to be."""
        row = next((rows[article] for rows in self.found.values() if article in rows), {})
        if article.startswith("morning:"):
            row = {"title": "今天的日程", "member_name": "日程"}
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

    def told(self, items: list[dict], translations: Iterable[dict] = ()) -> None:
        """The program has got these."""
        for item in items:
            if value := self.sent.get(f"{item['umo']} {item['article']}"):
                value[1] = True
        for item in translations:
            for rows in self.found.values():
                if item["article"] in rows:
                    rows[item["article"]]["known"] = True
        if items or translations:
            self._save()


def translator(service: dict) -> ArticleTranslator:
    glossary = glossary_of(service)
    wording = Wording(lambda: glossary, lambda: service.get("names", ()))
    settings = BlogTranslationSettings(
        True, service["provider"], service["api_key"], service["model"], service.get("base_url", "")
    )
    # A model that is set up in AstrBot is asked by way of AstrBot.
    return ArticleTranslator(settings, wording, service.get("ask"))


def translated(row: dict, service: dict) -> dict:
    """One article in Chinese; takes a while, so it is for a thread."""
    answer = translator(service).translate_article({
        "id": row["id"], "member": row["member_name"], "title": row["title"], "contentTextMarked": row["body"],
        "published": format_timestamp(datetime.datetime.fromtimestamp(row["at"], UTC)),
    })
    return {"title_zh": answer.get("titleZh", ""), "translation": answer["bodyZh"], "of": text_version(row["body"])}


def newest_first(rows: dict[str, dict]) -> list[dict]:
    return sorted(rows.values(), key=lambda row: (row["at"], row["number"]), reverse=True)


def day(row: dict) -> str:
    return japan_day(format_timestamp(datetime.datetime.fromtimestamp(row["at"], UTC)))
