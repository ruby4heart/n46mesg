"""Collects the whole history of every subscription and looks things up by date.

Uses the account that is signed in to the program.  Texts always go into the
small store of history.py.  Pictures, videos and voices stay on the site until
they are looked at, and are only kept where the user asks for it.
"""

from __future__ import annotations

import io
import os
import shutil
import threading
import time
from collections import OrderedDict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from datetime import date, datetime, timedelta, timezone
from itertools import islice
from pathlib import Path
from typing import Any, Callable, Iterable

from history import History, day_end, day_start, japan_day
from library import MessageLibrary
from memories import favorite_key
from nogizaka_downloader import (
    MEDIA_KEYS,
    SERVICE_PROFILES,
    ApiClient,
    Archive,
    DownloadError,
    atomic_write_json,
    format_timestamp,
    get_service_profile,
    load_json,
    media_candidates,
    message_sort_key,
    next_timestamp,
    parse_timestamp,
    visible_groups,
)


BEGINNING = "2016-01-01T00:00:00Z"  # before either site had messages
REPEAT_SECONDS = 6 * 3600
RETRY_SECONDS = 10 * 60
PAGE_PAUSE_SECONDS = 0.15
MEMBERS_AT_ONCE = 3
FILES_AT_ONCE = 6  # as many as a browser asks one server for
ADDRESS_SECONDS = 10 * 60  # how long an address of the site is trusted
ADDRESS_LIMIT = 4000
SEEN_BYTES = 32 * 1024 * 1024
PREVIEW_FILES = 6
SMALL_EDGE = 1280
SMALL_QUALITY = 80
KIND_NAMES = {"photo": "照片", "audio": "语音", "video": "视频"}


def shrink(data: bytes) -> bytes:
    """A copy of a photo that fills a screen but not the disk."""
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as picture:
        colours = picture.info.get("icc_profile")
        picture.draft("RGB", (SMALL_EDGE, SMALL_EDGE))
        picture = ImageOps.exif_transpose(picture)
        picture.thumbnail((SMALL_EDGE, SMALL_EDGE))
        if picture.mode != "RGB":
            layer = picture.convert("RGBA")
            picture = Image.new("RGB", layer.size, "white")
            picture.paste(layer, mask=layer.getchannel("A"))
        buffer = io.BytesIO()
        picture.save(
            buffer, "JPEG", quality=SMALL_QUALITY, optimize=True, progressive=True,
            icc_profile=colours,
        )
    small = buffer.getvalue()
    return data if data.startswith(b"\xff\xd8") and len(data) <= len(small) else small


def directory_size(directory: Path) -> int:
    try:
        return sum(entry.stat().st_size for entry in os.scandir(directory) if entry.is_file())
    except OSError:
        return 0


class Cancelled(Exception):
    pass


class Organizer:
    def __init__(
        self,
        *,
        library: MessageLibrary,
        state_path: Path,
        preview_root: Path,
        token: Callable[[str], str],
        client: Callable[[str, str, int], ApiClient],
        roots: Callable[[str, int], list[Path]],
        subscribed: Callable[[str], set[int]],
        fetch: Callable[[str], tuple[bytes, str]],
    ) -> None:
        self.library = library
        self.state_path = state_path
        self.preview_root = preview_root
        self.token = token
        self.client = client
        self.roots = roots
        self.subscribed = subscribed
        self.fetch = fetch
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.ordered = threading.Event()
        self.stopping = threading.Event()
        self.cancelled = threading.Event()
        self.threads: list[threading.Thread] = []
        self.next_run = 0.0
        self.orders: list[dict[str, Any]] = []
        self.run: dict[str, Any] | None = None  # through everything, by itself
        self.errand: dict[str, Any] | None = None  # what somebody is waiting for
        self.last: dict[str, dict[str, Any]] = {}  # by kind of job
        self.unfinished = False
        self.addresses: OrderedDict[tuple[str, int, int], tuple[float, dict[str, str]]] = (
            OrderedDict()
        )
        self.address_locks: dict[tuple[str, int], threading.Lock] = {}
        self.seen: OrderedDict[str, tuple[bytes, str]] = OrderedDict()

    # -- settings ----------------------------------------------------------

    def _settings(self) -> dict[str, Any]:
        try:
            data = load_json(self.state_path)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_settings(self, **values: Any) -> None:
        with self.lock:
            atomic_write_json(self.state_path, self._settings() | values)

    @property
    def enabled(self) -> bool:
        return self._settings().get("enabled") is True

    def set_enabled(self, enabled: bool) -> None:
        self._save_settings(enabled=enabled)  # a run that is going on looks at this
        if enabled:
            self.start(run_now=True)

    # -- the worker --------------------------------------------------------

    @property
    def job(self) -> dict[str, Any] | None:
        return self.errand or self.run

    def start(self, *, run_now: bool = False) -> None:
        with self.lock:
            if any(thread.is_alive() for thread in self.threads):
                if run_now:
                    self.next_run = 0.0
                    self.wake.set()
                return
            self.stopping.clear()
            self.next_run = time.monotonic() + (0.0 if run_now else self._rest())
            # What somebody asked for does not wait for the run through everything.
            self.threads = [
                threading.Thread(target=target, name=f"sakamichimsg-{name}", daemon=True)
                for name, target in (("organizer", self._loop), ("errands", self._serve_orders))
            ]
            for thread in self.threads:
                thread.start()

    def _rest(self) -> float:
        """Seconds until the next run, counted from the last complete one."""
        try:
            finished = parse_timestamp(str(self._settings()["finished_at"]))
        except (KeyError, ValueError):
            return 0.0
        age = (datetime.now(tz=timezone.utc) - finished).total_seconds()
        return max(0.0, REPEAT_SECONDS - max(0.0, age))

    def stop(self) -> None:
        self.stopping.set()
        self.wake.set()
        self.ordered.set()
        for thread in self.threads:
            thread.join(10)
        self.release()

    def cancel(self) -> None:
        """Stop fetching what was asked for.  What is there already stays."""
        with self.lock:
            self.orders.clear()
            self.cancelled.set()

    def signed_in(self) -> None:
        """Go on with what could not be read without a valid sign-in."""
        if self.enabled and self.unfinished:
            self.start(run_now=True)

    def _loop(self) -> None:
        while not self.stopping.is_set():
            if self.enabled and time.monotonic() >= self.next_run:
                self.next_run = time.monotonic() + REPEAT_SECONDS
                self.unfinished = False
                self._work(self._organize_all, {"kind": "messages"})
            else:
                due = self.next_run - time.monotonic() if self.enabled else REPEAT_SECONDS
                self.wake.wait(max(1.0, due))
                self.wake.clear()

    def _serve_orders(self) -> None:
        while not self.stopping.is_set():
            with self.lock:
                self.ordered.clear()
                order = self.orders.pop(0) if self.orders else None
                if order:
                    self.cancelled.clear()
                    self.errand = order
            if order:
                self._work(self._catch_up if order["kind"] == "history" else self._cache_media, order)
            else:
                self.ordered.wait()

    def _order(self, order: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self.orders.append(order)
            self.ordered.set()
        self.start()
        return self.status()

    def _work(self, run: Callable[[dict[str, Any]], None], job: dict[str, Any]) -> None:
        place = "run" if job["kind"] == "messages" else "errand"
        job.update(done=0, total=0, saved=0, problems=[])
        setattr(self, place, job)
        try:
            run(job)
            job["state"] = "partly" if job["problems"] else "done"
        except Cancelled:
            job["state"] = "cancelled"
        except Exception as exc:  # the worker has to survive whatever a site answers
            if job["kind"] == "messages":
                self._retry_soon(exc)
            job["state"] = "failed"
            job["problems"].append(str(exc))
            print(f"整理消息时出错：{exc}")
        finally:
            job["finished_at"] = format_timestamp(datetime.now(tz=timezone.utc))
            with self.lock:
                self.last[job["kind"]] = job
                setattr(self, place, None)

    def _retry_soon(self, reason: Exception) -> None:
        if "HTTP 403" not in str(reason):  # that will not change by itself
            self.unfinished = True
            self.next_run = min(self.next_run, time.monotonic() + RETRY_SECONDS)

    def _pause(self, job: dict[str, Any]) -> None:
        """Between two pages, so that the site is never asked without a rest."""
        self.stopping.wait(PAGE_PAUSE_SECONDS)
        wanted = self.enabled if job["kind"] == "messages" else not self.cancelled.is_set()
        if self.stopping.is_set() or not wanted:
            raise Cancelled

    def _count(self, job: dict[str, Any], name: str, amount: int = 1) -> None:
        with self.lock:
            job[name] += amount

    # -- every message -----------------------------------------------------

    def _root(self, service_id: str, group_id: int) -> Path:
        roots = self.roots(service_id, group_id)
        return next((root for root in roots if root.is_dir()), roots[0])

    def _groups(self, service_id: str, token: str) -> list[dict[str, Any]]:
        """Members whose messages this account may read."""
        groups = visible_groups(self.client(token, service_id, 0).groups())
        return [group for group in groups if isinstance(group.get("subscription"), dict)]

    def _organize_all(self, job: dict[str, Any]) -> None:
        work = []
        for service_id, profile in SERVICE_PROFILES.items():
            token = self.token(service_id)
            if not token:
                continue
            try:
                work += [(service_id, group) for group in self._groups(service_id, token)]
            except DownloadError as exc:
                job["problems"].append(f"{profile.name}：{exc}")
                self._retry_soon(exc)
        if not work and not job["problems"]:
            raise DownloadError("请先登录乃木坂46或日向坂46的 Message 账号")
        job.update(total=len(work), now={})

        def one(item: tuple[str, dict[str, Any]]) -> None:
            service_id, group = item
            self._pause(job)
            try:
                self._organize(job, service_id, group)
            except DownloadError as exc:
                job["problems"].append(f"{group['name']}：{exc}")
                self._retry_soon(exc)  # and go on where it stopped
            with self.lock:
                job["now"] = {name: month for name, month in job["now"].items() if name != group["name"]}
            self._count(job, "done")

        # Several at once: each answer takes its time to come from Japan.
        with ThreadPoolExecutor(max_workers=MEMBERS_AT_ONCE) as workers:
            for _ in workers.map(one, work):
                pass
        if not self.unfinished:
            self._save_settings(finished_at=format_timestamp(datetime.now(tz=timezone.utc)))

    def _progress(self, job: dict[str, Any], group: dict[str, Any], month: str) -> None:
        with self.lock:
            job["now"] = job["now"] | {group["name"]: month}

    def _organize(self, job: dict[str, Any], service_id: str, group: dict[str, Any]) -> None:
        """Go on reading where it stopped the last time."""
        group_id = int(group["id"])
        history = History(self._root(service_id, group_id))
        self._introduce(service_id, group, history.root)
        cursor = str(history.state().get("cursor") or BEGINNING)
        self._progress(job, group, "")
        while True:
            # The token is renewed about once an hour, which may be in between.
            client = self.client(self.token(service_id), service_id, group_id)
            data = client.timeline(cursor)
            page = self._page(data)
            self._count(job, "saved", self._keep(service_id, history, page))
            updated = [str(item["updated_at"]) for item in page if item.get("updated_at")]
            if len(page) < client.config.count or not updated:
                queried = data.get("queried_at")
                if isinstance(queried, str) and queried:
                    history.save_state(cursor=max(cursor, queried, key=parse_timestamp))
                elif updated:
                    history.save_state(cursor=next_timestamp(max(updated)))
                return
            following = next_timestamp(max(updated, key=parse_timestamp))
            if parse_timestamp(following) <= parse_timestamp(cursor):
                return
            cursor = following
            history.save_state(cursor=cursor)
            self._progress(job, group, japan_day(message_sort_key(page[-1])[0])[:7])
            self._pause(job)

    def _introduce(self, service_id: str, group: dict[str, Any], root: Path) -> None:
        """Name and picture, without which the member would only be a number."""
        if not (root / "group.json").is_file():
            group_id = int(group["id"])
            members = self.client(self.token(service_id), service_id, group_id).members()
            Archive(root, group_id).save_group_info(group, members)

    @staticmethod
    def _page(data: dict[str, Any]) -> list[dict[str, Any]]:
        messages = data.get("messages", [])
        if not isinstance(messages, list):
            raise DownloadError("官网返回的消息格式异常")
        return [
            item for item in messages if isinstance(item, dict) and isinstance(item.get("id"), int)
        ]

    def _keep(self, service_id: str, history: History, page: list[dict[str, Any]]) -> int:
        self._remember(service_id, history.root, page)
        directory = history.root / "metadata"
        return history.add(
            item for item in page if not (directory / f"{item['id']}.json").is_file()
        )

    # -- the past of one member ---------------------------------------------

    def order_history(self, order: dict[str, Any]) -> dict[str, Any]:
        """Fetch what a member has sent since a day, or ever, and then the chosen files.

        The words come first: there are few requests to make for them, while the
        files are many and large.
        """
        service = get_service_profile(order["service_id"])
        token = self.token(service.service_id)
        if not token:
            raise DownloadError(f"请先登录{service.name}")
        group_id = int(order["group_id"])
        if self.subscribed(service.service_id) and group_id not in self.subscribed(service.service_id):
            raise DownloadError("没有订阅这位成员，官网不会给出以前的消息")
        return self._order({
            "kind": "history", "photo": "", "audio": False, "video": False, "last": "9999", "stage": "messages",
            "found": 0, "now": {}, **order,
        })

    def _catch_up(self, job: dict[str, Any]) -> None:
        service_id, group_id = job["service_id"], int(job["group_id"])
        token = self.token(service_id)
        group = next((item for item in self._groups(service_id, token) if item["id"] == group_id), None)
        if group is None:
            raise DownloadError("没有订阅这位成员，官网不会给出以前的消息")
        job["member"] = group["name"]
        self._pause(job)
        if job["first"]:
            self._read_since(job, service_id, group, job["first"])
        else:
            self._organize(job, service_id, group)
        job.update(found=job["saved"], saved=0, stage="media")
        if job["photo"] or job["audio"] or job["video"]:
            self._cache_media(job)

    def _read_since(self, job: dict[str, Any], service_id: str, group: dict[str, Any], first: str) -> None:
        group_id = int(group["id"])
        history = History(self._root(service_id, group_id))
        self._introduce(service_id, group, history.root)
        cursor = format_timestamp(day_start(first))
        while True:
            client = self.client(self.token(service_id), service_id, group_id)
            page = self._page(client.timeline(cursor))
            self._count(job, "saved", self._keep(service_id, history, page))
            updated = [str(item["updated_at"]) for item in page if item.get("updated_at")]
            if len(page) < client.config.count or not updated:
                break
            following = next_timestamp(max(updated, key=parse_timestamp))
            if parse_timestamp(following) <= parse_timestamp(cursor):
                break
            cursor = following
            self._progress(job, group, japan_day(message_sort_key(page[-1])[0])[:7])
            self._pause(job)
        # Every message changes no earlier than it is sent, so these days are complete.
        today = japan_day(format_timestamp(datetime.now(tz=timezone.utc)))
        day, days = first, []
        while day < today:
            days.append(day)
            day = str(date.fromisoformat(day) + timedelta(days=1))
        history.add_days(days)

    # -- one day -----------------------------------------------------------

    def day_is_complete(self, service_id: str, day: str, group_id: int = 0) -> bool:
        """Whether everything that was sent on this day is on this computer.

        Members without a subscription cannot be asked for and do not count.
        """
        members = self.subscribed(service_id)
        histories = [
            History(root)
            for root in self.library.roots(service_id, group_id)
            if not members or int(root.name.rpartition("-")[2]) in members
        ]
        return bool(histories) and all(history.covers(day) for history in histories)

    def look_up(self, service_id: str, day: str, group_id: int = 0) -> dict[str, Any]:
        """Ask the site for everything that was sent on one day.

        It can only be asked for changes since a moment.  A message that was
        changed on a later day is therefore left to the run through everything.
        """
        service = get_service_profile(service_id)
        start, end = day_start(day), day_end(day)
        if start > datetime.now(tz=timezone.utc):
            raise DownloadError("这一天还没有到")
        token = self.token(service.service_id)
        if not token:
            raise DownloadError(f"请先登录{service.name}")
        groups = [
            group
            for group in self._groups(service.service_id, token)
            if not group_id or group["id"] == group_id
        ]
        if not groups:
            raise DownloadError("没有订阅，只能看已经保存在这台电脑上的消息")
        found, problems = 0, []
        with ThreadPoolExecutor(max_workers=4) as workers:
            jobs = {
                workers.submit(self._look_up, token, service.service_id, group, start, end): group
                for group in groups
            }
            for job in as_completed(jobs):
                try:
                    found += job.result()
                except DownloadError as exc:
                    problems.append(f"{jobs[job]['name']}：{exc}")
        return {"members": len(groups), "found": found, "problems": problems}

    def _look_up(
        self, token: str, service_id: str, group: dict[str, Any], start: datetime, end: datetime
    ) -> int:
        group_id = int(group["id"])
        history = History(self._root(service_id, group_id))
        client = self.client(token, service_id, group_id)
        cursor = format_timestamp(start)
        found = 0
        while True:
            page = self._page(client.timeline(cursor))
            wanted = [
                item
                for item in page
                if start <= parse_timestamp(message_sort_key(item)[0]) < end
            ]
            if wanted:
                self._introduce(service_id, group, history.root)
                self._keep(service_id, history, wanted)
                found += len(wanted)
            updated = [str(item["updated_at"]) for item in page if item.get("updated_at")]
            if len(page) < client.config.count or not updated:
                break
            cursor = next_timestamp(max(updated, key=parse_timestamp))
            if parse_timestamp(cursor) >= end:
                break
        if end <= datetime.now(tz=timezone.utc) and history.root.is_dir():
            history.add_days([f"{start:%Y-%m-%d}"])
        return found

    # -- media that is not on this computer --------------------------------

    def _remember(self, service_id: str, root: Path, page: Iterable[dict[str, Any]]) -> None:
        """Addresses of media are signed and expire; they are never saved."""
        group_id = int(root.name.rpartition("-")[2])
        with self.lock:
            for message in page:
                urls = dict(media_candidates(message))
                if urls:
                    key = (service_id, group_id, message["id"])
                    self.addresses[key] = (time.monotonic(), urls)
                    self.addresses.move_to_end(key)
            while len(self.addresses) > ADDRESS_LIMIT:
                self.addresses.popitem(last=False)

    def _address(
        self, service_id: str, root: Path, group_id: int, message: dict[str, Any], key: str
    ) -> str:
        """A fresh address, which is valid for every message around it as well."""
        wanted = (service_id, group_id, message["id"])

        def known() -> str:
            with self.lock:
                stored, urls = self.addresses.get(wanted, (0.0, {}))
            return urls.get(key, "") if time.monotonic() - stored < ADDRESS_SECONDS else ""

        with self.lock:
            asking = self.address_locks.setdefault((service_id, group_id), threading.Lock())
        with asking:
            if not known():
                token = self.token(service_id)
                if not token:
                    raise DownloadError(
                        f"没有缓存这个文件，登录{get_service_profile(service_id).name}后才能查看"
                    )
                moment = str(message.get("updated_at") or message.get("published_at") or "")
                client = self.client(token, service_id, group_id)
                self._remember(service_id, root, self._page(client.timeline(moment)))
            if not known():
                raise DownloadError("官网上已经找不到这个文件")
            return known()

    def media(
        self, service_id: str, group_id: int, message_id: int, key: str, *, original: bool = False
    ) -> Path | tuple[bytes, str]:
        """A file to show: from this computer if possible, otherwise from the site."""
        if key not in MEDIA_KEYS:
            raise DownloadError("文件类型无效")
        service_id = get_service_profile(service_id).service_id
        archive, message = self.library.find(service_id, group_id, message_id)
        if name := archive.media.get(f"{message_id}_{key}"):
            return archive.root / "media" / name
        small = archive.small.get(str(message_id)) if key == "file" else ""
        if small and not original:
            return archive.root / "small" / small
        if not message.get(key):
            raise DownloadError("这条消息没有文件")
        try:
            address = self._address(service_id, archive.root, group_id, message, key)
            if key == "file" and archive.kinds[message_id] != "photo":
                return self._preview(service_id, group_id, message_id, address)
            return self._see(f"{service_id}/{group_id}/{message_id}_{key}", address)
        except DownloadError:
            if small:
                return archive.root / "small" / small
            raise

    def _see(self, name: str, address: str) -> tuple[bytes, str]:
        """Pictures just looked at stay in memory for as long as the window is open."""
        with self.lock:
            if name in self.seen:
                self.seen.move_to_end(name)
                return self.seen[name]
        found = self.fetch(address)
        with self.lock:
            self.seen[name] = found
            while sum(len(data) for data, _ in self.seen.values()) > SEEN_BYTES:
                self.seen.popitem(last=False)
        return found

    def _preview(self, service_id: str, group_id: int, message_id: int, address: str) -> Path:
        """A player jumps around in a recording, which needs a file; only a few are kept."""
        stem = self.preview_root / f"{service_id}-{group_id}-{message_id}"
        with self.lock:
            asking = self.address_locks.setdefault((str(stem), 0), threading.Lock())
        with asking:
            for path in self.preview_root.glob(f"{stem.name}.*"):
                if path.suffix != ".part":
                    return path
            old = sorted(self.preview_root.glob("*"), key=lambda path: path.stat().st_mtime)
            for path in old[: max(0, len(old) - PREVIEW_FILES + 1)]:
                try:
                    path.unlink()
                except OSError:
                    pass  # still being played
            return self.client("", service_id, group_id).download(address, stem)

    def release(self) -> None:
        """Forget what was only kept for a window that has been closed."""
        with self.lock:
            self.seen.clear()
            self.addresses.clear()
        shutil.rmtree(self.preview_root, ignore_errors=True)

    # -- media to keep -----------------------------------------------------

    def _missing(self, order: dict[str, Any]) -> list[dict[str, Any]]:
        photo = order.get("photo", "")
        if photo not in {"", "small", "original"}:
            raise DownloadError("照片大小无效")
        wanted = []
        ids = set(order.get("ids") or ())
        for item in self.library.media_between(
            order["service_id"], order["group_id"], order["first"], order["last"]
        ):
            if item["original"] or (ids and item["message"]["id"] not in ids):
                continue
            if item["kind"] == "photo":
                if photo == "original" or (photo == "small" and not item["small"]):
                    wanted.append(item)
            elif order.get(item["kind"]):
                wanted.append(item)
        return wanted

    def media_plan(self, order: dict[str, Any]) -> dict[str, Any]:
        """What the user could choose to keep for these days."""
        everything = order | {"photo": "original", "audio": True, "video": True}
        items = self._missing(everything)
        counts = {kind: sum(item["kind"] == kind for item in items) for kind in KIND_NAMES}
        small = sum(item["kind"] == "photo" and item["small"] for item in items)
        return {"missing": counts, "small_missing": counts["photo"] - small}

    def order_media(self, order: dict[str, Any]) -> dict[str, Any]:
        if not self._missing(order):
            raise DownloadError("选中的内容都已经缓存好了")
        return self._order({"kind": "media", **order})

    def _cache_media(self, job: dict[str, Any]) -> None:
        items = self._missing(job)
        job["total"] = len(items)
        failures = 0
        started = time.monotonic()
        # Neighbours share an answer of the site, so one member comes after the
        # other, and never far ahead: the addresses only last some minutes.
        waiting = iter(items)
        with ThreadPoolExecutor(max_workers=FILES_AT_ONCE) as workers:
            active = {workers.submit(self._cache, item, job) for item in islice(waiting, FILES_AT_ONCE)}
            while active:
                finished, active = wait(active, return_when=FIRST_COMPLETED)
                for future in finished:
                    result = future.result()
                    if isinstance(result, int):
                        job["saved"] += result
                    else:
                        failures += 1
                        reason = result
                    job["done"] += 1
                    passed = time.monotonic() - started
                    job["seconds_left"] = round(passed / job["done"] * (job["total"] - job["done"]))
                    active |= {workers.submit(self._cache, item, job) for item in islice(waiting, 1)}
        if failures:
            job["problems"].append(f"{failures} 个文件没有缓存成功：{reason}")

    def _cache(self, item: dict[str, Any], job: dict[str, Any]) -> int | str:
        """Returns the size of the new file, or why there is none."""
        if self.cancelled.is_set() or self.stopping.is_set():
            raise Cancelled
        root, message = item["root"], item["message"]
        service_id, group_id = item["service_id"], item["group_id"]
        small = item["kind"] == "photo" and job["photo"] == "small"
        try:
            address = self._address(service_id, root, group_id, message, "file")
            if small:
                data = shrink(self.fetch(address)[0])
                path = root / "small" / f"{message['id']}.jpg"
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary = path.with_suffix(".jpg.part")
                temporary.write_bytes(data)
                temporary.replace(path)
                return len(data)
            client = self.client("", service_id, group_id)
            path = client.download(address, root / "media" / f"{message['id']}_file")
            if item["kind"] == "video" and message.get("thumbnail"):
                still = self._address(service_id, root, group_id, message, "thumbnail")
                client.download(still, root / "media" / f"{message['id']}_thumbnail")
            for old in (root / "small").glob(f"{message['id']}.*"):
                old.unlink(missing_ok=True)
            return path.stat().st_size
        except (DownloadError, OSError, ValueError) as exc:
            return str(exc)

    def clear_small(self, service_id: str, group_id: int = 0) -> int:
        """Delete reduced photos, but no originals and nothing of the favourites."""
        freed = 0
        for path, kept in self._small_files(service_id, group_id):
            if not kept:
                size = path.stat().st_size
                path.unlink(missing_ok=True)
                freed += size
        return freed

    def _small_files(self, service_id: str, group_id: int = 0) -> Iterable[tuple[Path, bool]]:
        """Every reduced photo, and whether it belongs to a favourite."""
        service_id = get_service_profile(service_id).service_id
        for root in self.library.roots(service_id, group_id):
            group = int(root.name.rpartition("-")[2])
            for path in (root / "small").glob("*.*"):
                number = path.name.partition(".")[0]
                yield path, number.isdigit() and (
                    favorite_key(service_id, group, int(number)) in self.library.favorites
                )

    # -- report ------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        with self.lock:
            settings, job = self._settings(), self.job
            return {
                "enabled": settings.get("enabled") is True,
                "finished_at": str(settings.get("finished_at") or ""),
                "job": dict(job) if job else None,
                "waiting": len(self.orders),
                "last": {kind: dict(job) for kind, job in self.last.items()},
            }

    def storage(self, service_id: str) -> dict[str, int]:
        roots = self.library.roots(service_id)
        return {
            "text": sum(directory_size(root / "history") for root in roots),
            "archive": sum(directory_size(root / "metadata") for root in roots),
            "small": sum(directory_size(root / "small") for root in roots),
            "small_kept": sum(
                path.stat().st_size for path, kept in self._small_files(service_id) if kept
            ),
            "original": sum(directory_size(root / "media") for root in roots),
        }
