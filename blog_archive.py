"""Every blog a member has on the official site, from the first to the latest.

A feed only has the newest ones, and the site closes the blog some weeks after a
member has graduated.  So the site itself is read here: first the words of all of
them, and then the pictures, as the user wants them.

OlderBlogs does a small part of it, for a list that somebody scrolls: the page that
comes next.  It also knows for which time nothing is missing in between.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.message import Message
from http.client import HTTPException
from pathlib import Path
from typing import TYPE_CHECKING, Any

from answering.feeds import BlogRssError
from answering.official import LISTS, PAUSE_SECONDS, READERS
from answering.packing import Stopped
from history import japan_day
from answering.basics import plain_name
from nogizaka_downloader import atomic_write_json, format_timestamp, load_json
from answering.sites import SERVICES, member_number

if TYPE_CHECKING:
    from articles import ArticleManager

AT_ONCE = {"nogizaka": 50, "hinatazaka": 20}
PATIENCE = (4, 15)
PICTURES_AT_ONCE = 3
MOST_PAGES = 400
PICTURES = {"", "small", "original"}
FIRST = "0"  # before any blog
PAGES_AT_ONCE = 4  # that one scroll may read
MOST_BEHIND = 12  # pages for what was written while the program was not running
KNOWN_AGAIN = 5  # blogs that are read twice, as the site takes one away now and then
SILENT_SECONDS = 60  # after the site has not answered


def _now() -> str:
    return format_timestamp(datetime.now(timezone.utc))


def _minute(moment: str) -> str:
    """A feed knows the second and the site does not."""
    return moment[:16]


class BlogArchive:
    """Collects for one member after the other; who waits is remembered."""

    def __init__(
        self, manager: ArticleManager, path: Path, fetcher: Callable[..., tuple[bytes, Message]],
        number: Callable[[str, str], str] = member_number,
    ) -> None:
        self.manager = manager
        self.path = path
        self.fetcher = fetcher
        self.number = number
        self.lock = threading.RLock()
        self.stopping = threading.Event()
        self.cancelled = threading.Event()
        self.thread: threading.Thread | None = None
        self.job: dict[str, Any] | None = None

    # -- what is remembered ------------------------------------------------

    def _known(self) -> dict[str, Any]:
        try:
            known = load_json(self.path)
        except (OSError, ValueError):
            known = {}
        known = known if isinstance(known, dict) else {}
        return {"members": known.get("members") or {}, "waiting": known.get("waiting") or []}

    def _remember(self, change: Callable[[dict[str, Any]], None]) -> None:
        with self.lock:
            known = self._known()
            change(known)
            atomic_write_json(self.path, known)

    @staticmethod
    def _key(service: str, name: str) -> str:
        return f"{service}:{plain_name(name)}"

    # -- from outside ------------------------------------------------------

    def order(self, service: str, names: list[str], pictures: str) -> dict[str, Any]:
        if service not in SERVICES or pictures not in PICTURES:
            raise BlogRssError("没有这样的博客")
        known = [name for name in names if self.number(service, name)]
        if not known:
            raise BlogRssError(f"还不知道{'、'.join(names[:3]) or '成员'}在官网的编号，读不到博客")
        orders = [{"service": service, "name": name, "pictures": pictures} for name in known]
        keys = {self._key(service, name) for name in known}
        self._remember(lambda state: state.update(waiting=[
            *(item for item in state["waiting"] if self._key(item["service"], item["name"]) not in keys), *orders,
        ]))
        self.go_on()
        return self.status()

    def go_on(self) -> None:
        with self.lock:
            if self.stopping.is_set() or not self._known()["waiting"] or (self.thread and self.thread.is_alive()):
                return
            self.cancelled.clear()
            self.thread = threading.Thread(target=self._work, name="sakamichimsg-blog-archive", daemon=True)
            self.thread.start()

    def cancel(self) -> dict[str, Any]:
        """What is here stays here."""
        self._remember(lambda state: state.update(waiting=[]))
        self.cancelled.set()
        return self.status()

    def stop(self) -> None:
        self.stopping.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=10)

    def status(self) -> dict[str, Any]:
        with self.lock:
            known = self._known()
            return {
                "job": dict(self.job) if self.job else None,
                "waiting": len(known["waiting"]) - (1 if self.job and known["waiting"] else 0),
                "members": known["members"],
            }

    def of(self, service: str, name: str) -> dict[str, Any] | None:
        """How it went the last time."""
        return self._known()["members"].get(self._key(service, name))

    # -- the work ----------------------------------------------------------

    def _work(self) -> None:
        while not self.stopping.is_set():
            with self.lock:
                waiting = self._known()["waiting"]
                if not waiting:
                    self.job, self.thread = None, None
                    return
                order = waiting[0]
                self.job = job = {**order, "stage": "text", "done": 0, "total": 0, "added": 0, "failed": 0}
            result: dict[str, Any] = {"trouble": ""}
            try:
                self._collect(job, result)
            except Stopped:
                if self.stopping.is_set():
                    return  # and go on after the next start
                continue  # whoever stopped it has already emptied the list
            except Exception as exc:  # the next member may work all the same
                result["trouble"] = str(exc)
                print(f"收{job['name']}的博客时出错：{exc}")
            key = self._key(order["service"], order["name"])
            result |= {"added": job["added"], "failed": job["failed"], "pictures": job["pictures"], "checked": _now()}

            def finished(state: dict[str, Any]) -> None:
                state["waiting"] = [item for item in state["waiting"] if self._key(item["service"], item["name"]) != key]
                state["members"][key] = (state["members"].get(key) or {}) | result

            self._remember(finished)

    def _pause(self, seconds: float) -> None:
        until = time.monotonic() + seconds
        while True:
            if self.stopping.is_set() or self.cancelled.is_set():
                raise Stopped
            if (left := until - time.monotonic()) <= 0:
                return
            self.stopping.wait(min(left, 0.3))

    def _page(self, address: str, pause: Callable[[float], None]) -> str:
        for wait in (*PATIENCE, None):
            try:
                return self.fetcher(address)[0].decode("utf-8", "replace")
            except (OSError, HTTPException, ValueError) as exc:
                if wait is None:
                    raise BlogRssError("官网现在读不到，请过一会儿再试") from exc
            pause(wait)
        raise AssertionError("unreachable")

    def pages(
        self, service: str, number: str, job: dict[str, Any], pause: Callable[[float], None] | None = None
    ) -> Iterator[list[dict[str, Any]]]:
        """From the latest to the first.  Another kind of work brings its own way to rest and to stop."""
        pause = pause or self._pause
        seen: set[str] = set()
        size = AT_ONCE[service]
        for page in range(MOST_PAGES):
            address = LISTS[service].format(number=number, size=size, start=page * size, page=page)
            entries, total = READERS[service](self._page(address, pause), address)
            job["total"] = total or job["total"]
            fresh = [entry for entry in entries if entry["key"] not in seen]
            seen.update(entry["key"] for entry in fresh)
            if fresh:
                yield fresh
            if not fresh or len(entries) < size or (total and len(seen) >= total):
                return
            pause(PAUSE_SECONDS)

    def _collect(self, job: dict[str, Any], result: dict[str, Any]) -> None:
        service, name = job["service"], job["name"]
        source = f"{service}:blog"
        found: list[dict[str, Any]] = []
        for entries in self.pages(service, self.number(service, name), job):
            for entry in entries:
                # The site may write the name in another way than the messages do.
                entry["member"] = entry["member"] or name
            job["added"] += self.manager.store.discover(reversed(entries), source, only_new=True)
            found += entries
            job["done"] = len(found)
        if not found:
            raise BlogRssError(f"官网上已经没有{name}的博客了")
        self.manager.store.cover(source, name, FIRST, _now())
        days = [japan_day(entry["publishedAt"]) for entry in found if entry["publishedAt"]]
        result.update(total=len(found), oldest=min(days, default=""), pictures_missing=0)
        if job["pictures"]:
            result["pictures_missing"] = self._pictures(job, [entry["key"] for entry in found])

    def _pictures(self, job: dict[str, Any], keys: list[str]) -> int:
        original = job["pictures"] == "original"
        ids = [entry_id for entry_id in self.manager.store.ids_of(keys)
               if self.manager.lacks_pictures(entry_id, original=original)]
        job.update(stage="pictures", done=0, total=len(ids))

        def keep(entry_id: str) -> None:
            self._pause(0)
            try:
                self.manager.keep(entry_id, original=original)
            except (BlogRssError, OSError):
                with self.lock:
                    job["failed"] += 1
            with self.lock:
                job["done"] += 1

        with ThreadPoolExecutor(PICTURES_AT_ONCE) as pool:
            for _ in pool.map(keep, ids):
                pass
        self.manager.release()  # what was just loaded is on the disk now
        return job["failed"]


class OlderBlogs:
    """Reads on where the blogs that are here end, for one member or for everybody of a group."""

    def __init__(
        self, manager: ArticleManager, fetcher: Callable[..., tuple[bytes, Message]],
        number: Callable[[str, str], str] = member_number,
    ) -> None:
        self.manager = manager
        self.fetcher = fetcher
        self.number = number
        self.lock = threading.Lock()  # one page after the other
        self.asked_at = 0.0
        self.silent: dict[str, tuple[float, str]] = {}
        self.places: dict[tuple[str, str], tuple[str, int]] = {}  # how far was read, and where that is in the list

    def reached(self, service: str, name: str = "") -> str:
        """Since when no blog is missing here; "" if nothing is known about that."""
        store, source = self.manager.store, f"{service}:blog"
        spans = store.covered(source)
        if name:
            spans += store.covered(source, name)
            kept = self.manager.archive.of(service, name) or {}
            if kept.get("total") and kept.get("checked"):
                spans.append((FIRST, kept["checked"]))
        first = ""
        for start, end in sorted(spans, key=lambda span: span[1], reverse=True):
            if first and _minute(end) < _minute(first):
                break
            first = min(first or start, start)
        return first

    def read(self, service: str, name: str, enough: Callable[[str], bool], pages: int = PAGES_AT_ONCE) -> int:
        """Go back until it is enough; gives back how many blogs are new here."""
        key = f"{service}:{plain_name(name)}"
        with self.lock:
            until, trouble = self.silent.get(key, (0.0, ""))
            if time.monotonic() < until:
                raise BlogRssError(trouble)
            try:
                return self._read(service, name, enough, pages)
            except BlogRssError as exc:
                self.silent[key] = (time.monotonic() + SILENT_SECONDS, str(exc))
                raise

    def _read(self, service: str, name: str, enough: Callable[[str], bool], pages: int) -> int:
        store, source, size = self.manager.store, f"{service}:blog", AT_ONCE[service]
        if name and not self.number(service, name):
            raise BlogRssError(f"还不知道{name}在官网的编号，读不到更早的博客")
        reached, added = self.reached(service, name), 0
        now = _now()
        until, place = self.places.get((service, plain_name(name)), ("", 0))
        if not until or until != reached:
            place = store.count(source, name, _minute(reached)) if reached else 0
        start = max(0, place - KNOWN_AGAIN)
        start -= start % size if service == "hinatazaka" else 0  # which only has whole pages
        joined = not start
        while pages > 0 and reached != FIRST:
            pages -= 1
            entries, total = self._page(service, name, start)
            if not entries and not start:
                raise BlogRssError(f"官网上已经没有{name or '这个团体'}的博客了")
            days = [entry["publishedAt"] for entry in entries if entry["publishedAt"]]
            if not joined and (not days or _minute(max(days)) < _minute(reached)):
                start = max(0, start - size)  # there is something in between
                joined = not start
                continue
            joined = True
            for entry in entries:
                entry["member"] = entry["member"] or name
            added += store.discover(reversed(entries), source, only_new=True)
            start += len(entries)
            last = not entries or len(entries) < size or bool(total and start >= total)
            first = FIRST if last else min([*days, reached or now])
            if first != reached:
                store.cover(source, name, first, reached or now)
                if (reached := self.reached(service, name)) == first:
                    self.places[service, plain_name(name)] = (first, start)
                if enough(reached):
                    break
        return added

    def _page(self, service: str, name: str, start: int) -> tuple[list[dict[str, Any]], int]:
        time.sleep(max(0.0, self.asked_at + PAUSE_SECONDS - time.monotonic()))
        size = AT_ONCE[service]
        address = LISTS[service].format(
            number=self.number(service, name) if name else "", size=size, start=start, page=start // size,
        )
        try:
            return READERS[service](self.fetcher(address)[0].decode("utf-8", "replace"), address)
        except (OSError, HTTPException, ValueError) as exc:
            raise BlogRssError("官网现在读不到，请过一会儿再试") from exc
        finally:
            self.asked_at = time.monotonic()

    def newest(self, service: str, name: str = "") -> int:
        """What has been written since the last look; gives back how many blogs that are."""
        store, source = self.manager.store, f"{service}:blog"
        if name and not self.number(service, name):
            raise BlogRssError(f"还不知道{name}在官网的编号，读不到新的博客")
        spans = store.covered(source) + (store.covered(source, name) if name else [])
        known, now = max((end for _, end in spans), default=""), _now()
        latest = store.latest(source)
        before = store.count(source, name, latest)
        with self.lock:
            entries, _total = self._page(service, name, 0)
        for entry in entries:
            entry["member"] = entry["member"] or name
        store.discover(reversed(entries), source, only_new=True)
        if days := [entry["publishedAt"] for entry in entries if entry["publishedAt"]]:
            store.cover(source, name, min(days), now)
            if known and _minute(known) < _minute(min(days)):
                self.read(service, name, lambda reached: _minute(reached) <= _minute(known), MOST_BEHIND)
        return store.count(source, name, latest) - before  # and not the older ones of that page

    def fill(self, source: str, oldest: str, checked: str) -> None:
        """After a feed was read: what was written between it and the time before is read as well."""
        service, store = source.partition(":")[0], self.manager.store
        known = max((end for _, end in store.covered(source)), default="")
        store.cover(source, "", oldest, checked)
        if known and _minute(known) < _minute(oldest):
            try:
                self.read(service, "", lambda reached: _minute(reached) <= _minute(known), MOST_BEHIND)
            except BlogRssError as exc:
                print(f"没开机时的博客还没有补上：{exc}")
