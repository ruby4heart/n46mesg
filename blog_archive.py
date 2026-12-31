"""Every blog a member has on the official site, from the first to the latest.

A feed only has the newest ones, and the site closes the blog some weeks after a
member has graduated.  So the site itself is read here: first the words of all of
them, and then the pictures, as the user wants them.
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
            result |= {"added": job["added"], "failed": job["failed"], "pictures": job["pictures"],
                       "checked": format_timestamp(datetime.now(timezone.utc))}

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
