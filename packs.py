"""One ZIP file full of pictures: the messages of a period, which the page draws day by
day, or the photos of the blogs, which are fetched here.

There is one at a time.  It grows on the disk instead of in memory, and a finished one
waits there until it has been saved.
"""

from __future__ import annotations

import secrets
import threading
import time
import zipfile
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from answering.feeds import BlogRssError
from articles import ORIGINALS, picture_suffix
from blog_archive import Stopped
from clipboard import file_name
from history import JAPAN, japan_day
from nogizaka_downloader import DownloadError, atomic_write_json, load_json, parse_timestamp

if TYPE_CHECKING:
    from articles import ArticleManager

PICTURES_AT_ONCE = 3
HOPELESS = 12  # failures in a row, with nothing that worked before
PATIENCE = 4.0  # seconds before what failed is tried once more
SILENCE = 200.0  # seconds after which the page that was drawing must be gone
LOOKED_AT = 6.0  # seconds since a window has asked how far it is
KEPT_AFTER_SAVING = 3600.0
KEPT = 7 * 86400.0


def _name(text: str, most: int = 60) -> str:
    return file_name(text[:most], "")


def _moment(published: str) -> tuple[int, int, int, int, int, int]:
    """When it was published, as the time of the file, in Japan."""
    try:
        return tuple(parse_timestamp(published).astimezone(JAPAN).timetuple()[:6])  # type: ignore[return-value]
    except Exception:  # an argparse error for anything that is no timestamp
        return tuple(datetime.now(JAPAN).timetuple()[:6])  # type: ignore[return-value]


def _heading(row: dict[str, Any], day: str) -> str:
    """The day and the title of a blog, as a part of a file name."""
    title = str(row["title"] or "").strip()
    return " ".join(filter(None, [day, title and _name(title, 40)])) or "博客"


def span_words(first: str, last: str) -> str:
    """A period the way a file is named: "2026-12", "2026", or from day to day."""
    if not first and last >= "9999":
        return "全部"
    if first == last:
        return first
    if first.endswith("-01-01") and last == f"{first[:4]}-12-31":
        return first[:4]
    if first.endswith("-01") and last == f"{first[:7]}-31":
        return first[:7]
    return f"{first or '最早'} 至 {last if last < '9999' else '现在'}"


class PackDesk:
    def __init__(self, folder: Path, articles: Callable[[], ArticleManager]) -> None:
        self.folder = folder
        self.articles = articles
        self.tell: Callable[[dict[str, Any]], None] = lambda ready: None  # once nobody is looking
        self.looked = 0.0
        self.lock = threading.RLock()
        self.job: dict[str, Any] | None = None
        self.trouble = ""
        self.zip: zipfile.ZipFile | None = None
        self.names: set[str] = set()
        self.touched = 0.0
        self.cancelled = threading.Event()
        self.thread: threading.Thread | None = None
        self.ready = self._left_from_before()

    # -- the file ----------------------------------------------------------

    def _left_from_before(self) -> dict[str, Any] | None:
        """What was finished but not saved is still there after the program was closed."""
        try:
            ready = load_json(self.folder / "ready.json")
        except (OSError, ValueError):
            ready = None
        if not isinstance(ready, dict) or not (self.folder / f"{ready.get('id')}.zip").is_file():
            ready = None
        self._sweep(ready)
        return ready

    def _sweep(self, ready: dict[str, Any] | None, job: dict[str, Any] | None = None) -> None:
        kept = {f"{pack['id']}{end}" for pack, end in ((ready, ".zip"), (job, ".part")) if pack}
        for path in self.folder.glob("*"):
            if path.name not in kept and not (ready and path.name == "ready.json"):
                try:
                    path.unlink()
                except OSError:
                    pass  # still being saved; the next time

    def begin(self, kind: str, title: str, who: str, **more: Any) -> dict[str, Any]:
        with self.lock:
            self._forget_silent()
            if self.job:
                raise DownloadError("上一份还在打包，请等它做完，或者先停止")
            self.folder.mkdir(parents=True, exist_ok=True)
            self.ready, self.trouble, self.names = None, "", set()
            self.cancelled = threading.Event()
            job = {"id": secrets.token_hex(8), "kind": kind, "title": title, "who": who,
                   "done": 0, "total": 0, "count": 0, "failed": 0, "words": ""} | more
            self._sweep(None)
            self.zip = zipfile.ZipFile(self.folder / f"{job['id']}.part", "w", zipfile.ZIP_STORED)
            self.job, self.touched = job, time.monotonic()
            return dict(job)

    def _current(self, number: str) -> dict[str, Any]:
        if not self.job or self.job["id"] != number:
            raise DownloadError("这次打包已经停止了")
        self.touched = time.monotonic()
        return self.job

    def _forget_silent(self) -> None:
        """A page that was closed in the middle of drawing does not come back."""
        if self.job and self.job["kind"] == "messages" and time.monotonic() - self.touched > SILENCE:
            self._drop()

    def _forget_old(self) -> None:
        """A year of photos takes a lot of room, and once saved nobody needs it here."""
        with self.lock:
            if self.ready:
                saved = self.ready["saved"]
                if time.time() - (saved or self.ready["finished"]) > (KEPT_AFTER_SAVING if saved else KEPT):
                    self.ready = None
                    self._sweep(None, self.job)

    def add(self, number: str, name: str, data: bytes, published: str) -> None:
        """Another picture; one with the same name gets a number."""
        with self.lock:
            job = self._current(number)
            stem, dot, suffix = name.rpartition(".")
            count = 2
            while name.casefold() in self.names:
                name, count = f"{stem} ({count}){dot}{suffix}", count + 1
            self.names.add(name.casefold())
            try:
                self.zip.writestr(zipfile.ZipInfo(name, _moment(published)), data)  # type: ignore[union-attr]
            except OSError as exc:
                self._drop()
                self.trouble = "写不进硬盘，请看看剩下的空间还够不够"
                raise DownloadError(self.trouble) from exc
            job["count"] += 1

    def step(self, number: str, **values: Any) -> None:
        """How far the page is, which also says that it is still there."""
        with self.lock:
            self._current(number).update(values)

    def finish(self, number: str, notes: Iterable[str] = ()) -> dict[str, Any]:
        with self.lock:
            job = self._current(number)
            if not job["count"]:
                self._drop()
                self.trouble = "没有做出可以打包的图片"
                raise DownloadError(self.trouble)
            part, whole = self.folder / f"{number}.part", self.folder / f"{number}.zip"
            try:
                self.zip.close()  # type: ignore[union-attr]
                part.replace(whole)
                ready = {
                    "id": number, "kind": job["kind"], "title": job["title"], "who": job["who"],
                    "file": file_name(f"{job['who']} {job['title']}", ".zip"),
                    "count": job["count"], "size": whole.stat().st_size, "notes": list(notes),
                    "finished": time.time(), "saved": 0.0,
                }
                atomic_write_json(self.folder / "ready.json", ready)
            except OSError as exc:
                self._drop()
                self.trouble = "写不进硬盘，请看看剩下的空间还够不够"
                raise DownloadError(self.trouble) from exc
            self.job, self.zip, self.ready = None, None, ready
            return ready

    def _drop(self) -> None:
        if self.zip:
            try:
                self.zip.close()
            except OSError:
                pass  # no room for the list at its end
        self.job, self.zip = None, None
        self._sweep(self.ready)

    def cancel(self) -> dict[str, Any]:
        with self.lock:
            self.cancelled.set()
            self._drop()
            return self.status()

    def forget(self) -> dict[str, Any]:
        """The user does not want the finished one any more."""
        with self.lock:
            self.ready, self.trouble = None, ""
            self._sweep(None, self.job)
            return self.status()

    def status(self) -> dict[str, Any]:
        with self.lock:
            self.looked = time.monotonic()
            self._forget_silent()
            self._forget_old()
            return {"job": dict(self.job) if self.job else None, "ready": self.ready, "trouble": self.trouble}

    def file(self, number: str) -> tuple[Path, str]:
        with self.lock:
            if not self.ready or self.ready["id"] != number:
                raise DownloadError("这份打包已经不在了，请再做一次")
            return self.folder / f"{number}.zip", self.ready["file"]

    def was_saved(self, number: str) -> None:
        with self.lock:
            if self.ready and self.ready["id"] == number:
                self.ready["saved"] = time.time()
                later = threading.Timer(KEPT_AFTER_SAVING + 1, self._forget_old)
                later.daemon = True
                later.start()
                try:
                    atomic_write_json(self.folder / "ready.json", self.ready)
                except OSError as exc:
                    print(f"没有记下已经保存过：{exc}")

    def stop(self) -> None:
        self.cancel()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=10)

    # -- drawn messages ----------------------------------------------------

    def add_page(self, number: str, *, member: str, day: str, part: int, parts: int, suffix: str, data: bytes) -> None:
        """The picture of a day; the folders depend on what is in the whole file."""
        with self.lock:
            job = self._current(number)
            folders = [_name(member)] * job["by_member"] + [day[:7]] * job["by_month"]
            name = day + (f"_{part:02}" if parts > 1 else "") + suffix
            self.add(number, "/".join([*folders, name]), data, f"{day}T03:00:00Z")

    # -- photos of blogs ---------------------------------------------------

    def order_blogs(
        self, service: str, names: list[str], first: str, last: str, *, who: str = "", entry_id: str = "",
    ) -> dict[str, Any]:
        """Goes on by itself, whether a window is open or not."""
        if entry_id:
            row = self.articles().store.get(entry_id)
            who = row["member_name"] or "博客"
            title = _heading(row, japan_day(row["published_at"]))
        else:
            title = f"博客照片 {span_words(first, last)}"
        with self.lock:
            job = self.begin("blogs", title, who, stage="pictures" if entry_id else "list", entry=entry_id)
            self.thread = threading.Thread(
                target=self._work, args=(self.job, self.cancelled, service, names, first, last),
                name="sakamichimsg-pack", daemon=True,
            )
            self.thread.start()
        return job

    def _work(self, job: dict[str, Any], cancelled: threading.Event, service: str, names: list[str],
              first: str, last: str) -> None:
        def pause(seconds: float) -> None:
            if cancelled.wait(seconds):
                raise Stopped

        try:
            notes: list[str] = []
            if job["entry"]:
                rows = [self.articles().store.get(job["entry"])]
            else:
                for name in names:
                    job["words"] = name
                    if trouble := self._read_list(service, name, first, job, pause):
                        notes.append(trouble)
                rows = self.articles().store.of_members(f"{service}:blog", names, first, last)
            notes += self._pictures(job, rows, pause, by_member=len(names) > 1)
            ready = self.finish(job["id"], notes)
            if time.monotonic() - self.looked > LOOKED_AT:
                self.tell(ready)
        except Stopped:
            pass
        except Exception as exc:  # whatever it is, the user has to hear of it
            with self.lock:
                if self.job is job:
                    self._drop()
                if not cancelled.is_set():
                    self.trouble = str(exc)
                    print(f"打包博客照片时出错：{exc}")
        finally:
            self.articles().release()

    def _read_list(
        self, service: str, name: str, first: str, job: dict[str, Any], pause: Callable[[float], None]
    ) -> str:
        """Ask the official site for the blogs of these days; what is known already is used in any case."""
        manager = self.articles()
        if not (number := manager.archive.number(service, name)):
            return f"官网上已经没有{name}的博客，只打包了电脑上有的"
        asked = {"total": 0}
        try:
            for entries in manager.archive.pages(service, number, asked, pause):
                for entry in entries:
                    entry["member"] = entry["member"] or name
                manager.store.discover(reversed(entries), f"{service}:blog", only_new=True)
                job["done"] += len(entries)
                days = [japan_day(entry["publishedAt"]) for entry in entries if entry["publishedAt"]]
                if first and days and min(days) < first:
                    break
        except BlogRssError as exc:
            return f"{name}：{exc}，可能少几篇"
        return ""

    def _pictures(
        self, job: dict[str, Any], rows: list[dict[str, Any]], pause: Callable[[float], None], *, by_member: bool
    ) -> list[str]:
        manager = self.articles()
        years = {japan_day(row["published_at"])[:4] for row in rows}
        wanted = [
            (row, index) for row in rows for index in range(len(manager.pictures_of(row)))
        ]
        if not wanted:
            raise DownloadError("这段时间的博客里没有照片" if rows else "这段时间没有博客")
        with self.lock:
            job.update(stage="pictures", done=0, total=len(wanted), words="")
        smaller = 0
        hopeless = threading.Event()

        def fetch(item: tuple[dict[str, Any], int]) -> bool:
            nonlocal smaller
            pause(0)
            if hopeless.is_set():
                return False
            row, index = item
            try:
                found = manager.picture(row["entry_id"], index, original=True)
                if isinstance(found, Path):
                    data, suffix = found.read_bytes(), found.suffix
                else:
                    data, suffix = found[0], picture_suffix(found[1], str(manager.pictures_of(row)[index].get("url")))
            except (BlogRssError, OSError):
                with self.lock:
                    job["failed"] += 1
                    if job["failed"] >= HOPELESS and not job["count"]:
                        hopeless.set()
                return False
            day = japan_day(row["published_at"])
            folders = [_name(row["member_name"])] * by_member + [day[:4]] * (len(years) > 1)
            pause(0)
            self.add(
                job["id"], "/".join([*folders, f"{_heading(row, day)}_{index + 1:02}{suffix}"]), data, row["published_at"]
            )
            with self.lock:
                smaller += isinstance(found, Path) and not (found.parent.parent / ORIGINALS).is_file()
                job["done"] += 1
            return True

        for again in (False, True):
            with ThreadPoolExecutor(PICTURES_AT_ONCE) as pool:
                results = list(pool.map(fetch, wanted))
            if hopeless.is_set():
                raise DownloadError("官网现在读不到照片，请过一会儿再试")
            wanted = [item for item, worked in zip(wanted, results, strict=True) if not worked]
            if not wanted or again:
                break
            job["failed"] = 0
            pause(PATIENCE)
        notes = [f"有 {len(wanted)} 张没有取到"] if wanted else []
        if smaller:
            notes.append(f"有 {smaller} 张官网上已经没有原图，放的是电脑上存的小图")
        return notes

