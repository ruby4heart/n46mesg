"""ZIP files of pictures: how they are named, made and cut into pieces that QQ takes.

Somebody in QQ may ask for the photos of blogs.  They are fetched from the official
site in the background, by the program or, while that is off, by the plugin.
"""

from __future__ import annotations

import contextlib
import re
import secrets
import shutil
import threading
import time
import zipfile
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from http.client import HTTPException
from pathlib import Path
from typing import Any

from .basics import JAPAN, DownloadError, file_name, japan_day, parse_timestamp, picture_suffix
from .feeds import BlogRssError


MOST_BYTES = 190_000_000  # of one file; QQ takes 200 MB
MOST_FILES = 3  # for somebody who asked in QQ, where a message may only be answered a few times
MOST_PICTURES = 800
LEAST_FREE = 1 << 30  # of the disk
KEEP_SECONDS = 60 * 60
AT_ONCE = 3
HOPELESS = 12  # failures in a row, with nothing that worked before
PATIENCE = 4.0  # seconds before what failed is tried once more
Row = dict[str, Any]
Moment = tuple[int, int, int, int, int, int]


NO_QUOTA = re.compile(r"40093002|quota", re.IGNORECASE)


def why_not_sent(error: str) -> str:
    """What to say about a file that QQ did not take."""
    return "QQ 今天能发的文件额度已经用完，明天再发" if NO_QUOTA.search(error) else error


class Stopped(Exception):
    """The user does not want it any more."""


# -- names ------------------------------------------------------------------


def short_name(text: str, most: int = 60) -> str:
    return file_name(text[:most], "")


def file_time(published: str) -> Moment:
    """When it was published, as the time of the file, in Japan."""
    try:
        return tuple(parse_timestamp(published).astimezone(JAPAN).timetuple()[:6])  # type: ignore[return-value]
    except Exception:  # an argparse error for anything that is no timestamp
        return tuple(datetime.now(JAPAN).timetuple()[:6])  # type: ignore[return-value]


def heading(row: Row, day: str) -> str:
    """The day and the title of a blog, as a part of a file name."""
    title = str(row["title"] or "").strip()
    return " ".join(filter(None, [day, title and short_name(title, 40)])) or "博客"


def picture_path(row: Row, index: int, suffix: str, *, by_member: bool, by_year: bool) -> str:
    """Where a photo of a blog is in the ZIP."""
    day = japan_day(row["published_at"])
    folders = [short_name(row["member_name"])] * by_member + [day[:4]] * by_year
    return "/".join([*folders, f"{heading(row, day)}_{index + 1:02}{suffix}"])


def span_words(first: str, last: str) -> str:
    """A period the way a file is named: "2026-12", "2026", or from day to day."""
    if not first and (not last or last >= "9999"):
        return "全部"
    if first == last:
        return first
    if first.endswith("-01-01") and last == f"{first[:4]}-12-31":
        return first[:4]
    if first.endswith("-01"):
        end = (date.fromisoformat(first) + timedelta(days=31)).replace(day=1) - timedelta(days=1)
        if last in {f"{end}", f"{first[:7]}-31"}:
            return first[:7]
    return f"{first or '最早'} 至 {last if last < '9999' else '现在'}"


# -- fetching ---------------------------------------------------------------


def gather(
    items: list[Any], fetch: Callable[[Any], Any], keep: Callable[[Any, Any], None],
    pause: Callable[[float], None], failed: Callable[[int], None] = lambda count: None,
) -> list[Any]:
    """Bring several at the same time, and give back those that could not be had.

    What did not work is tried once more.  `pause` raises Stopped when it is time to end.
    """
    hopeless, lock = threading.Event(), threading.Lock()
    lost, worked = 0, False

    def one(item: Any) -> bool:
        nonlocal lost, worked
        pause(0)
        if hopeless.is_set():
            return False
        try:
            found = fetch(item)
        except (DownloadError, BlogRssError, OSError, HTTPException):
            with lock:
                lost += 1
                failed(lost)
                if lost >= HOPELESS and not worked:
                    hopeless.set()
            return False
        pause(0)
        keep(item, found)
        worked = True
        return True

    for again in (False, True):
        with ThreadPoolExecutor(AT_ONCE) as pool:
            results = list(pool.map(one, items))
        if hopeless.is_set():
            raise DownloadError("官网现在读不到照片，请过一会儿再试")
        items = [item for item, brought in zip(items, results) if not brought]
        if not items or again:
            break
        lost = 0
        failed(0)
        pause(PATIENCE)
    return items


# -- files that are not too large ---------------------------------------------


class Volumes:
    """As many ZIP files as it takes, each of which can be opened alone."""

    def __init__(self, folder: Path, title: str, most: int, files: int) -> None:
        self.folder, self.title, self.most, self.files = folder, title, most, files
        self.lock = threading.Lock()
        self.names: set[str] = set()
        self.parts: list[Path] = []
        self.zip: zipfile.ZipFile | None = None
        self.size = self.count = 0
        folder.mkdir(parents=True, exist_ok=True)

    def add(self, name: str, data: bytes, moment: Moment) -> None:
        """Another file; one with the same name gets a number."""
        with self.lock:
            stem, dot, suffix = name.rpartition(".")
            count = 2
            while name.casefold() in self.names:
                name, count = f"{stem} ({count}){dot}{suffix}", count + 1
            self.names.add(name.casefold())
            needs = len(data) + 2 * len(name.encode()) + 200  # its name is there twice, with some numbers
            if self.zip is None or self.size + needs > self.most and self.size:
                self._next()
            self.zip.writestr(zipfile.ZipInfo(name, moment), data)  # type: ignore[union-attr]
            self.size, self.count = self.size + needs, self.count + 1

    def _next(self) -> None:
        if len(self.parts) == self.files:
            raise DownloadError(
                f"太大了，{self.files} 个 {self.most / 1e6:.0f} MB 的文件也装不下。把时间写短一点，分几次打包"
            )
        self.drop()
        self.parts.append(self.folder / f"{len(self.parts) + 1}.part")
        self.zip, self.size = zipfile.ZipFile(self.parts[-1], "w", zipfile.ZIP_STORED), 0

    def drop(self) -> None:
        if self.zip:
            self.zip.close()
            self.zip = None

    def close(self) -> list[Path]:
        """The finished files, in their order."""
        self.drop()
        whole = len(self.parts)
        return [
            part.replace(part.with_name(file_name(self.title, f" 第{number}份，共{whole}份.zip" if whole > 1 else ".zip")))
            for number, part in enumerate(self.parts, 1)
        ]


def cut(source: Path, folder: Path, title: str, most: int, files: int) -> list[Path]:
    """The same pictures in files of which none is too large."""
    volumes = Volumes(folder, title, most, files)
    try:
        with zipfile.ZipFile(source) as archive:
            for info in archive.infolist():
                volumes.add(info.filename, archive.read(info), info.date_time)
    finally:
        volumes.drop()
    return volumes.close()


# -- for somebody in QQ -------------------------------------------------------


class Pack:
    def __init__(self, umo: str, title: str, most: int) -> None:
        self.number, self.umo, self.title, self.most = secrets.token_hex(8), umo, title, most
        self.done, self.stopped = threading.Event(), threading.Event()
        self.files: list[Path] = []
        self.pictures = self.articles = self.bytes = 0
        self.notes: list[str] = []
        self.trouble = ""

    def pause(self, seconds: float) -> None:
        if self.stopped.wait(seconds):
            raise Stopped


class BlogPacks:
    """Makes one at a time; whoever asked for it gets it as soon as it is there."""

    def __init__(self, folder: Path, articles: Callable[[], Any], release: Callable[[], None]) -> None:
        self.folder = folder
        self.articles = articles
        self.release = release  # what was held to read the articles
        self.lock = threading.Lock()
        self.packs: dict[str, Pack] = {}

    def order(self, umo: str, title: str, most: int, find: Callable[[], tuple[list[Row], str]]) -> Pack:
        """`find` says which blogs are meant, and what is to be said about them."""
        with self.lock:
            if any(not pack.done.is_set() for pack in self.packs.values()):
                raise DownloadError("正在打包另一份，等它做好以后再发一次。")
            pack = Pack(umo, title, most)
            self.packs[pack.number] = pack
        self.tidy()
        threading.Thread(target=self._work, args=(pack, find), name="qq-pack", daemon=True).start()
        return pack

    def of(self, umo: str, number: str) -> Pack | None:
        pack = self.packs.get(number)
        return pack if pack and pack.umo == umo else None

    def stop(self, umo: str) -> bool:
        """Whether there was anything to stop."""
        found = [pack for pack in self.packs.values() if pack.umo == umo and not pack.done.is_set()]
        for pack in found:
            pack.stopped.set()
        return bool(found)

    def forget(self, number: str) -> None:
        with self.lock:
            self.packs.pop(number, None)
        self.tidy()

    def tidy(self) -> None:
        """Whatever nobody waits for any more, also from before the last start."""
        if self.folder.is_dir():
            for path in self.folder.iterdir():
                if path.name not in self.packs:
                    shutil.rmtree(path, ignore_errors=True)

    def _work(self, pack: Pack, find: Callable[[], tuple[list[Row], str]]) -> None:
        try:
            self._make(pack, find)
        except Stopped:
            pack.trouble = "已经停下来了，没有打包。"
        except Exception as exc:  # whatever it is, somebody is waiting
            print(f"没能打包博客照片：{type(exc).__name__}: {exc}")
            known = isinstance(exc, (DownloadError, BlogRssError))
            pack.trouble = f"没有打包成：{exc if known else '硬盘写不进去' if isinstance(exc, OSError) else type(exc).__name__}。"
        finally:
            with contextlib.suppress(Exception):
                self.release()
            if pack.trouble:
                shutil.rmtree(self.folder / pack.number, ignore_errors=True)
            pack.done.set()
            later = threading.Timer(KEEP_SECONDS, self.forget, [pack.number])
            later.daemon = True
            later.start()

    def _make(self, pack: Pack, find: Callable[[], tuple[list[Row], str]]) -> None:
        rows, note = find()
        pack.pause(0)
        rows = [row for row in rows if row["pictures"]]
        wanted = [(row, index) for row in rows for index in range(row["pictures"])]
        about = f"（{note}）" if note else ""
        if not wanted:
            raise DownloadError(f"没有找到{pack.title}{about}")
        if len(wanted) > MOST_PICTURES:
            raise DownloadError(f"一共有 {len(wanted)} 张照片，一次最多 {MOST_PICTURES} 张。把时间写短一点，分几次打包")
        folder = self.folder / pack.number
        volumes = Volumes(folder, pack.title, pack.most, MOST_FILES)
        if shutil.disk_usage(folder).free < LEAST_FREE:
            raise DownloadError("硬盘剩下的空间不到 1 GB")
        shape = {
            "by_member": len({row["member_name"] for row in rows}) > 1,
            "by_year": len({japan_day(row["published_at"])[:4] for row in rows}) > 1,
        }

        def fetch(item: tuple[Row, int]) -> tuple[bytes, str]:
            found = self.articles().picture(item[0]["entry_id"], item[1], original=True)
            if isinstance(found, Path):
                return found.read_bytes(), found.suffix
            return found[0], picture_suffix(found[1].partition(";")[0].strip(), "")

        def keep(item: tuple[Row, int], found: tuple[bytes, str]) -> None:
            row, index = item
            volumes.add(picture_path(row, index, found[1], **shape), found[0], file_time(row["published_at"]))

        try:
            missed = gather(wanted, fetch, keep, pack.pause)
        finally:
            volumes.drop()
        if not volumes.count:
            raise DownloadError("官网现在读不到照片，请过一会儿再试")
        pack.files = volumes.close()
        pack.articles, pack.pictures = len(rows), volumes.count
        pack.bytes = sum(path.stat().st_size for path in pack.files)
        pack.notes = [*filter(None, [note]), *([f"有 {len(missed)} 张没有取到"] if missed else [])]
