"""Collects the whole history of every subscription and looks things up by date.

Uses the account that is signed in to the program.  Texts always go into the
small store of history.py.  Pictures, videos and voices stay on the site until
they are looked at, and are only kept where the user asks for it.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import threading
import time
from collections import OrderedDict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from datetime import date, datetime, timedelta, timezone
from itertools import islice
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

import letters
from history import READING, History, day_end, day_start, japan_day
from library import MessageLibrary
from memories import favorite_key
from nogizaka_downloader import (
    BEGINNING,
    MEDIA_KEYS,
    SERVICE_PROFILES,
    ApiClient,
    Archive,
    DownloadError,
    Page,
    atomic_write_json,
    format_timestamp,
    get_service_profile,
    is_withdrawn,
    load_json,
    media_candidates,
    message_sort_key,
    parse_timestamp,
    read_timeline,
    readable_groups,
)


REPEAT_SECONDS = 6 * 3600
RETRY_SECONDS = 10 * 60
PAGE_PAUSE_SECONDS = 0.15
PATIENCE = (5, 20, 60)  # seconds to wait when the network is gone, each time a bit longer
SIGN_IN_SECONDS = 100  # until an expired sign-in has renewed itself
OVERLAP = timedelta(days=1)  # read again, in case something appeared late
PAGES_FURTHER = 5  # on, for messages of a day that were changed later
ROUNDS = 3  # of trying to get a file
MEMBERS_AT_ONCE = 3
FILES_AT_ONCE = 6  # as many as a browser asks one server for
ADDRESS_SECONDS = 10 * 60  # how long an address of the site is trusted
ADDRESS_LIMIT = 12_000
SEEN_BYTES = 32 * 1024 * 1024
PREVIEW_FILES = 6
SMALL_EDGE = 1280
SMALL_QUALITY = 80
ORDERED = ("service_id", "group_id", "first", "last", "photo", "audio", "video")
NEW_ORDER = {
    "kind": "history", "first": "", "last": "9999", "photo": "", "audio": False, "video": False,
    "stage": "messages", "found": 0, "now": {},
}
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
        renew: Callable[[str], None] = lambda service_id: None,
    ) -> None:
        self.library = library
        self.state_path = state_path
        self.preview_root = preview_root
        self.token = token
        self.client = client
        self.roots = roots
        self.subscribed = subscribed
        self.fetch = fetch
        self.renew = renew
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
        # Since when all addresses of a member were read, and at what time that was.
        self.gone_through: dict[tuple[str, int], tuple[float, str]] = {}
        self.seen: OrderedDict[str, tuple[bytes, str]] = OrderedDict()

    # -- settings ----------------------------------------------------------

    def _settings(self) -> dict[str, Any]:
        try:
            with self.lock:  # Windows does not replace a file that is being read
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
            # What somebody asked for before the program was closed.
            self.orders = [order for order in self.orders if order["kind"] != "history"] + [
                NEW_ORDER | order for order in self._settings().get("orders") or []
            ]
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
        settings = self._settings()
        if settings.get("reading") != READING:
            return 0.0  # that one had gaps
        try:
            finished = parse_timestamp(str(settings["finished_at"]))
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
            self._keep_orders()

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
        self.start()  # which brings back what is left from the last time
        with self.lock:
            self.orders.append(order)
            self._keep_orders()
            self.ordered.set()
        return self.status()

    def _keep_orders(self) -> None:
        """Older messages are still fetched after the program was closed in between."""
        waiting = [self.errand, *self.orders] if self.errand else self.orders
        orders = [
            {name: order[name] for name in ORDERED if name in order}
            for order in waiting if order["kind"] == "history" and order.get("state") is None
        ]
        if orders or "orders" in self._settings():
            try:
                self._save_settings(orders=orders)
            except OSError as exc:  # fetching itself does not depend on it
                print(f"没有记下要补抓的消息：{exc}")

    @property
    def resumes(self) -> bool:
        return bool(self._settings().get("orders"))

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
                if place == "errand" and not (job["state"] == "cancelled" and self.stopping.is_set()):
                    self._keep_orders()
                self.last[job["kind"]] = job
                setattr(self, place, None)

    def _retry_soon(self, reason: Exception) -> None:
        if "HTTP 403" not in str(reason):  # that will not change by itself
            self.unfinished = True
            self.next_run = min(self.next_run, time.monotonic() + RETRY_SECONDS)

    def _pause(self, job: dict[str, Any], seconds: float | None = None) -> None:
        """Between two pages, so that the site is never asked without a rest."""
        until = time.monotonic() + (PAGE_PAUSE_SECONDS if seconds is None else seconds)
        while (left := until - time.monotonic()) > 0 and not self.stopping.wait(min(left, 0.5)):
            if job["kind"] != "messages" and self.cancelled.is_set():
                break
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
        return readable_groups(self.client(token, service_id, 0).groups())

    def _patiently(
        self, job: dict[str, Any], service_id: str, group_id: int, request: Callable[[ApiClient], Any],
        *, patience: Iterable[float] | None = None,
    ) -> Any:
        """Ask the site, and do not give up because the network was gone for a moment."""
        waits = iter(PATIENCE if patience is None else patience)
        used = ""
        while True:
            # The token is renewed about once an hour, which may be in between.
            token = self.token(service_id)
            try:
                answer = request(self.client(token, service_id, group_id))
                job.pop("trouble", None)
                return answer
            except DownloadError as exc:
                reason = str(exc)
                if "401" in reason and token not in {used, job.get("refused")}:
                    used = token
                    self._await_sign_in(job, service_id, token)
                    if self.token(service_id) != token:
                        continue
                    job["refused"] = token  # nobody has to wait for that once more
                wait_for = next(waits, None)
                if wait_for is None or re.search(r"40[0-9]", reason):
                    raise
                job["trouble"] = "network"
                self._pause(job, wait_for)

    def _await_sign_in(self, job: dict[str, Any], service_id: str, token: str) -> None:
        self.renew(service_id)
        job["trouble"] = "sign-in"
        until = time.monotonic() + SIGN_IN_SECONDS
        while self.token(service_id) == token and time.monotonic() < until:
            self._pause(job, 0.5)

    def _read(
        self, job: dict[str, Any], service_id: str, group: dict[str, Any], history: History, start: str
    ) -> Iterator[Page]:
        """Everything that was changed since a moment, which is kept page by page."""
        group_id = int(group["id"])

        def ask(position: str, count: int, *created: str) -> dict[str, Any]:
            return self._patiently(
                job, service_id, group_id, lambda client: client.timeline(position, count, *created)
            )

        count = self.client("", service_id, group_id).config.count
        for page in read_timeline(ask, start, count):
            self._count(job, "saved", self._keep(service_id, history, page.messages))
            if page.is_cut:
                job["problems"].append(f"官网没有给全{group['name']}在 {japan_day(page.position)} 更新的消息")
            yield page
            if page.messages:
                self._progress(job, group, japan_day(message_sort_key(page.messages[-1])[0])[:7])
            self._pause(job)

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
                if group.get("state") == "open" or not re.search(r"40[34]", str(exc)):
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
            self._save_settings(finished_at=format_timestamp(datetime.now(tz=timezone.utc)), reading=READING)

    def _progress(self, job: dict[str, Any], group: dict[str, Any], month: str) -> None:
        with self.lock:
            job["now"] = job["now"] | {group["name"]: month}

    def _organize(
        self, job: dict[str, Any], service_id: str, group: dict[str, Any], *, again: bool = False
    ) -> None:
        """Go on reading where it stopped the last time, or once more from the first message."""
        history = History(self._root(service_id, int(group["id"])))
        self._introduce(service_id, group, history.root)
        self._progress(job, group, "")
        self._read_before(job, service_id, group, history, again=again)
        self._read_letters(job, service_id, group, history.root)
        known = str(history.state().get("cursor") or "")
        start = BEGINNING if again or not known else max(
            BEGINNING, format_timestamp(parse_timestamp(known) - OVERLAP), key=parse_timestamp
        )
        reached = known or start
        for page in self._read(job, service_id, group, history, start):
            reached = max(reached, page.queried_at or page.position, key=parse_timestamp)
            if not known:  # otherwise everything up to there is known to be here
                history.save_state(cursor=page.position)
        history.save_state(cursor=reached, whole=format_timestamp(datetime.now(tz=timezone.utc)))

    def _read_before(
        self, job: dict[str, Any], service_id: str, group: dict[str, Any], history: History, *, again: bool
    ) -> None:
        """What was sent on the day before the subscription began."""
        began = str(group["subscription"].get("start_at") or "-")
        if not again and history.state().get("subscribed") == began:
            return
        try:
            messages = self._patiently(
                job, service_id, int(group["id"]), lambda client: client.past_messages(), patience=()
            )
        except DownloadError as exc:
            # Everything else does not depend on these few.
            if "401" in str(exc) or not re.search(r"40[0-9]", str(exc)):
                return  # and ask again the next time
            messages = []
        self._count(job, "saved", self._keep(service_id, history, messages))
        history.save_state(subscribed=began)

    def _read_letters(self, job: dict[str, Any], service_id: str, group: dict[str, Any], root: Path) -> None:
        """What the user wrote to the member; the messages do not depend on it."""
        try:
            self._patiently(
                job, service_id, int(group["id"]), lambda client: letters.collect(client, root), patience=()
            )
        except DownloadError as exc:
            print(f"没有读到寄给{group['name']}的信：{exc}")

    def _introduce(self, service_id: str, group: dict[str, Any], root: Path) -> None:
        """Name and picture, without which the member would only be a number."""
        if not (root / "group.json").is_file():
            group_id = int(group["id"])
            members = self.client(self.token(service_id), service_id, group_id).members()
            Archive(root, group_id).save_group_info(group, members)

    def _keep(self, service_id: str, history: History, page: list[dict[str, Any]]) -> int:
        page = [item for item in page if isinstance(item.get("id"), int) and not is_withdrawn(item)]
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
        return self._order(NEW_ORDER | order)

    def _catch_up(self, job: dict[str, Any]) -> None:
        service_id, group_id = job["service_id"], int(job["group_id"])
        if not self.token(service_id):  # the program has just been started
            self._await_sign_in(job, service_id, "")
        if not self.token(service_id):
            raise DownloadError(f"请先登录{get_service_profile(service_id).name}")
        groups = self._patiently(
            job, service_id, group_id, lambda _: self._groups(service_id, self.token(service_id))
        )
        group = next((item for item in groups if item["id"] == group_id), None)
        if group is None:
            raise DownloadError("没有订阅这位成员，官网不会给出以前的消息")
        job["member"] = group["name"]
        self._pause(job)
        if job["first"]:
            self._read_since(job, service_id, group, job["first"])
        else:
            self._organize(job, service_id, group, again=True)
        job.update(self.library.extent(service_id, group_id, job["first"]))
        job.update(found=job["saved"], saved=0, stage="media")
        if job["photo"] or job["audio"] or job["video"]:
            self._cache_media(job)

    def _read_since(self, job: dict[str, Any], service_id: str, group: dict[str, Any], first: str) -> None:
        history = History(self._root(service_id, int(group["id"])))
        self._introduce(service_id, group, history.root)
        self._read_before(job, service_id, group, history, again=True)
        self._read_letters(job, service_id, group, history.root)
        start = format_timestamp(day_start(first))
        if not [page for page in self._read(job, service_id, group, history, start) if page.is_cut]:
            self._complete_since(history, first)

    @staticmethod
    def _complete_since(history: History, first: str) -> None:
        """Every message changes no earlier than it is sent, so these days are complete."""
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

    def missing_since(self, service_id: str, group_id: int, first: str, last: str) -> str | None:
        """From which day on messages of these days may still be only on the site, or None.

        Without a first day that is "" if nothing has been read yet from the very beginning.
        """
        if not self.token(service_id) or group_id not in (self.subscribed(service_id) or {group_id}):
            return None  # nobody to ask
        root = next(iter(self.library.roots(service_id, group_id)), None)
        state = History(root).state() if root else {}
        now = datetime.now(tz=timezone.utc)
        last = min(last, japan_day(format_timestamp(now - timedelta(days=1))))
        if cursor := str(state.get("cursor") or ""):
            first = max(first, japan_day(cursor))  # what was sent before that has been read
        known = set(state.get("days") or ())
        while first and first in known:
            first = str(date.fromisoformat(first) + timedelta(days=1))
        return first if first <= last else None

    def look_up(self, service_id: str, day: str, group_id: int = 0) -> dict[str, Any]:
        """Ask the site for everything that was sent on one day.

        It can only be asked for changes since a moment.  Messages of that day
        that were changed much later are therefore left to the run through
        everything, and the day does not count as complete.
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
        found: set[int] = set()
        further = 0
        for page in read_timeline(client.timeline, format_timestamp(start), client.config.count):
            if page.messages:
                self._introduce(service_id, group, history.root)
                self._keep(service_id, history, page.messages)
            found.update(
                item["id"] for item in page.messages
                if isinstance(item.get("id"), int) and not is_withdrawn(item)
                and start <= parse_timestamp(message_sort_key(item)[0]) < end
            )
            further += parse_timestamp(page.position) >= end
            if further > PAGES_FURTHER:
                return len(found)
        if history.root.is_dir():
            self._complete_since(history, f"{start:%Y-%m-%d}")
        return len(found)

    # -- media that is not on this computer --------------------------------

    def _remember(self, service_id: str, root: Path, page: Iterable[dict[str, Any]]) -> None:
        """Addresses of media are signed and expire; they are never saved."""
        group_id = int(root.name.rpartition("-")[2])
        with self.lock:
            for message in page:
                urls = dict(media_candidates(message))
                if urls and isinstance(message.get("id"), int):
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
                self._search(client, service_id, root, group_id, moment, lambda: bool(known()))
            if not known():
                raise DownloadError("官网上已经找不到这个文件")
            return known()

    def _search(
        self, client: ApiClient, service_id: str, root: Path, group_id: int, moment: str,
        is_found: Callable[[], bool],
    ) -> None:
        """Read on until a message comes, which can have been changed since it was kept."""
        member = (service_id, group_id)
        with self.lock:
            read_at, since = self.gone_through.get(member, (0.0, ""))
        if since and time.monotonic() - read_at < ADDRESS_SECONDS and parse_timestamp(since) <= parse_timestamp(moment):
            return  # it was not there
        started = time.monotonic()
        for number, page in enumerate(read_timeline(client.timeline, moment, client.config.count)):
            self._remember(service_id, root, page.messages)
            if number == 0 and not is_found():
                try:
                    self._remember(service_id, root, client.past_messages())
                except DownloadError:
                    pass  # it may still be among the others
            if is_found():
                return
        with self.lock:
            self.gone_through[member] = (started, moment)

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
            self.gone_through.clear()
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
        for round_number in range(1, ROUNDS + 1):
            items, reason = self._cache_all(items, job)
            if not items or round_number == ROUNDS:
                break
            if "401" in reason and (token := self.token(job["service_id"])):
                self._await_sign_in(job, job["service_id"], token)
            job["trouble"] = "network"
            self._pause(job, PATIENCE[0])
        job.pop("trouble", None)
        if items:
            job["failed"] = len(items)
            job["problems"].append(f"{len(items)} 个文件没有存好：{reason}")

    def _cache_all(self, items: list[dict[str, Any]], job: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
        """Gives back what did not work, and why the last of it did not."""
        failed, reason = [], ""
        started, tried = time.monotonic(), 0
        # Neighbours share an answer of the site, so one member comes after the
        # other, and never far ahead: the addresses only last some minutes.
        waiting = iter(items)
        with ThreadPoolExecutor(max_workers=FILES_AT_ONCE) as workers:
            active = {
                workers.submit(self._cache, item, job): item for item in islice(waiting, FILES_AT_ONCE)
            }
            while active:
                for future in wait(active, return_when=FIRST_COMPLETED).done:
                    item, result = active.pop(future), future.result()
                    if isinstance(result, int):
                        job["saved"] += result
                        job["done"] += 1
                        job.pop("trouble", None)
                    else:
                        failed.append(item)
                        reason = result
                    tried += 1
                    passed = time.monotonic() - started
                    job["seconds_left"] = round(passed / tried * (len(items) - tried))
                    for item in islice(waiting, 1):
                        active[workers.submit(self._cache, item, job)] = item
        return failed, reason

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
