"""A backup that makes itself: once a week, into a folder that the user has chosen.

What changes (messages, articles, lists, settings) goes into one small file each time,
and the last few of them are kept.  Pictures, voices and videos never change: they are
copied once into a folder beside those files, and stay there when they are cleared away
here.  Bringing it back takes the newest file that is whole, and then the pictures.
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import backup
from app_paths import APP_NAME, program_folder
from moving import in_cloud, is_inside
from nogizaka_downloader import DownloadError, atomic_write_json, load_json


SETTINGS_FILE = "auto-backup.json"
SETTINGS = {"on": False, "folder": "", "originals": True, "since": "", "last": "", "told": ""}
FOLDER = f"{APP_NAME}-backup"
PICTURES = "照片和语音"
OURS = re.compile(r"自动备份 \d{4}-\d\d-\d\d\.zip")
HINT = "怎么恢复.txt"
HINT_TEXT = f"""这是 {APP_NAME} 自动存的备份。

“自动备份 日期.zip”：消息、博客、收藏和设置，每周一份，留着最近几份。
“{PICTURES}”：照片、语音和视频，只存一次，新的会接着加进来。

恢复的方法：在电脑上打开 {APP_NAME}，到“设置 → 程序 → 备份”点“从备份恢复”，
选“自动备份的文件夹…”，再选现在这个文件夹。

登录、API Key 和机器人的 Token 不在里面，恢复以后要重新填一次。
请不要改这里面文件的名字。
"""
KEEP = 4
EVERY = timedelta(days=7)
TELL_AFTER = timedelta(days=21)  # that long without a backup is worth a word
FIRST_LOOK, NEXT_LOOK, AFTER_TROUBLE = 300.0, 900.0, 3600.0  # seconds
SPARE = 200_000_000  # bytes to leave free on the disk


class NotThere(DownloadError):
    """The folder is on a disk that is not connected."""


def read_settings(state: Path) -> dict[str, Any]:
    try:
        saved = load_json(state / SETTINGS_FILE)
    except (OSError, ValueError):
        saved = {}
    saved = saved if isinstance(saved, dict) else {}
    return {name: saved[name] if isinstance(saved.get(name), type(usual)) else usual for name, usual in SETTINGS.items()}


def files_in(folder: Path) -> list[Path]:
    """The backups of a folder, the newest first."""
    try:
        return sorted((path for path in folder.iterdir() if OURS.fullmatch(path.name)), key=lambda path: path.name, reverse=True)
    except OSError:
        return []


def own_folder(chosen: Path, root: Path) -> Path:
    """A folder for nothing but the backups, inside the chosen one unless it is one already."""
    folder = chosen if chosen.name == FOLDER or files_in(chosen) else chosen / FOLDER
    if is_inside(folder, root):
        raise DownloadError("不能放在数据文件夹里面，不然会一起丢。请选别的位置")
    if is_inside(folder, program_folder()):
        raise DownloadError("这是程序自己的文件夹，换新版本时可能被整个删掉。请选别的位置")
    return folder


def plain_size(size: int) -> str:
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{max(1, round(size / 1e6))} MB"


def _moment(text: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


class AutoBackup:
    def __init__(self, root: Path, version: str) -> None:
        self.root = root
        self.state = root / "state"
        self.version = version
        self.lock = threading.RLock()
        self.at_work = threading.Lock()  # one backup or one return at a time
        self.wake = threading.Event()
        self.stopping = False
        self.asked = False  # by the user, before its time
        self.thread: threading.Thread | None = None
        self.work: dict[str, Any] = {}
        self.trouble = ""
        self.pause = 0.005  # between two files, so that the disk has time for others
        # Set by the program.
        self.hold: Callable[[], bool] = lambda: False  # while the data is being moved
        self.writing: Any = nullcontext()  # held while the small file is made
        self.tell: Callable[[str], bool] = lambda text: False  # False: not now

    @property
    def settings(self) -> dict[str, Any]:
        return read_settings(self.state)

    def _remember(self, **values: Any) -> dict[str, Any]:
        with self.lock:
            settings = self.settings | values
            atomic_write_json(self.state / SETTINGS_FILE, settings)
            return settings

    def status(self) -> dict[str, Any]:
        settings = self.settings
        folder = Path(settings["folder"]) if settings["folder"] else None
        last = _moment(settings["last"])
        return {
            "on": settings["on"], "folder": settings["folder"], "originals": settings["originals"],
            "last": settings["last"], "next": (last + EVERY).isoformat() if last else "",
            "trouble": self.trouble if settings["on"] else "", "work": self.work, "keep": KEEP,
            "soon": not self.trouble and self.is_due(datetime.now(UTC)),
            "same_disk": bool(folder) and self._shares_disk(folder),
        }

    def _shares_disk(self, folder: Path) -> bool:
        """Whether one broken disk would take both; what goes to the cloud is safe."""
        try:
            there = folder if folder.is_dir() else folder.parent
            return there.stat().st_dev == self.root.stat().st_dev and not in_cloud(folder)
        except OSError:
            return False

    def consider(self, chosen: str) -> dict[str, Any]:
        """Where the backups would go, before anything is made there."""
        if not Path(chosen).is_dir():
            raise DownloadError("找不到这个文件夹")
        folder = own_folder(Path(chosen), self.root)
        return {"folder": str(folder), "same_disk": self._shares_disk(folder), **backup.size(self.root)}

    def change(self, values: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            settings = self.settings
            if chosen := str(values.get("folder") or ""):
                folder = Path(self.consider(chosen)["folder"])
                try:
                    folder.mkdir(exist_ok=True)
                    with tempfile.TemporaryFile(dir=folder) as file:
                        file.write(b"sakamichimsg")
                except OSError as exc:
                    raise DownloadError("这个位置不能写入，请选别的文件夹") from exc
                if str(folder) != settings["folder"]:
                    settings |= {"folder": str(folder), "last": ""}
            if isinstance(values.get("originals"), bool):
                # What was left out before is copied at once, not only in a week.
                self.asked = self.asked or (values["originals"] and not settings["originals"])
                settings["originals"] = values["originals"]
            if isinstance(values.get("on"), bool):
                if values["on"] and not settings["folder"]:
                    raise DownloadError("先选一个放备份的文件夹")
                if values["on"] and not settings["on"]:
                    settings |= {"since": datetime.now(UTC).isoformat(), "told": ""}
                settings["on"] = values["on"]
            self.asked = self.asked or values.get("now") is True
            self._remember(**settings)
            self.trouble = ""
        self.wake.set()
        return self.status()

    # ---------- once a week ----------

    def start(self) -> None:
        self.stopping = False
        self.thread = threading.Thread(target=self._run, name="sakamichimsg-auto-backup", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stopping = True
        self.wake.set()

    def is_due(self, now: datetime) -> bool:
        settings = self.settings
        if not settings["on"] or not settings["folder"]:
            return False
        last = _moment(settings["last"])
        # A clock that was wrong once must not put it off for years.
        return self.asked or last is None or now - last >= EVERY or last > now + timedelta(days=1)

    def _run(self) -> None:
        wait = FIRST_LOOK
        while not self.stopping:
            self.wake.wait(wait)
            self.wake.clear()
            wait = NEXT_LOOK
            if self.stopping or self.hold() or not self.is_due(datetime.now(UTC)):
                continue
            wait = self.look()

    def look(self) -> float:
        """One backup, or a word about why there is none; gives back the seconds until the next try."""
        before, self.trouble = self.trouble, ""
        try:
            self.save()
            self.asked = False
            return NEXT_LOOK
        except Exception as exc:  # whatever it was, there will be another week
            trouble = str(exc) if isinstance(exc, DownloadError) else "没有存成，过一会儿会自动再试"
            if trouble != before:
                print(f"自动备份没有完成：{exc!r}")
            self.trouble = trouble
            self._tell_trouble(datetime.now(UTC))
            return NEXT_LOOK if isinstance(exc, NotThere) else AFTER_TROUBLE
        finally:
            self.work = {}

    def _tell_trouble(self, now: datetime) -> None:
        settings = self.settings
        since = _moment(settings["last"]) or _moment(settings["since"])
        if since is None or now - since < TELL_AFTER or settings["told"] == since.isoformat():
            return
        if self.tell(f"自动备份已经 {(now - since).days} 天没有存成：{self.trouble}"):
            self._remember(told=since.isoformat())

    def _goes_on(self, folder: Path) -> None:
        settings = self.settings
        if self.stopping or not settings["on"] or Path(settings["folder"]) != folder:
            raise DownloadError("已停下，没有存完")

    def save(self) -> None:
        with self.at_work:
            settings = self.settings
            folder = Path(settings["folder"])
            # Not made anew: under the same letter there may be a disk of somebody else now.
            if not folder.is_dir():
                raise NotThere("找不到备份文件夹。接上那块硬盘后会自动补存；换了地方的话，请重新选一次")
            self._save_pictures(folder / PICTURES, settings["originals"])
            self._save_rest(folder, settings["originals"])
            try:
                (folder / HINT).write_text(HINT_TEXT, encoding="utf-8-sig")
            except OSError:
                pass  # only a help for the reader
            with self.lock:
                self._goes_on(folder)
                self._remember(last=datetime.now(UTC).isoformat(), told="")

    def _save_pictures(self, target: Path, originals: bool) -> None:
        self.work = {"state": "counting", "done": 0, "total": 0}
        wanted = [
            (path, name, length) for path, name, length in backup.pictures(self.root, originals=originals)
            if length and _is_new(path, target / name, length)
        ]
        total = sum(length for *_, length in wanted)
        free = shutil.disk_usage(target.parent).free
        if total + SPARE > free:
            raise DownloadError(f"那里的空间不够：还要存 {plain_size(total)}，只剩 {plain_size(free)}")
        self.work = {"state": "pictures", "done": 0, "total": total}
        for number, (path, name, length) in enumerate(wanted):
            if number % 20 == 0:
                self._goes_on(target.parent)
            try:
                backup.place(path, target / name, share=False)
            except FileNotFoundError:
                if path.exists():
                    raise  # it is the other side that has gone
            self.work = self.work | {"done": self.work["done"] + length}
            time.sleep(self.pause)

    def _save_rest(self, folder: Path, originals: bool) -> None:
        self._goes_on(folder)
        self.work = {"state": "messages", "done": 0, "total": 0}
        made, target = self.state / "auto-backup.tmp", folder / f"自动备份 {datetime.now():%Y-%m-%d}.zip"
        unfinished = target.with_name(target.name + ".part")
        try:
            with self.writing:
                backup.write(self.root, made, originals=originals, version=self.version, beside=True)
            shutil.copyfile(made, unfinished)
            if not backup.is_whole(unfinished):
                raise DownloadError("存好的备份读不出来，那块硬盘可能有问题。以前的备份都还在")
            os.replace(unfinished, target)
        finally:
            for path in (made, unfinished):
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass  # the disk has just gone
        for path in files_in(folder)[KEEP:]:
            path.unlink(missing_ok=True)

    # ---------- the way back ----------

    def look_at(self, chosen: str) -> dict[str, Any]:
        """What a folder with backups has to offer, before anything is changed."""
        folder = Path(chosen)
        folder = folder if files_in(folder) else folder / FOLDER
        for path in files_in(folder):
            if backup.is_whole(path):
                return {"folder": str(folder), "file": path.name, **{
                    name: backup.about(path).get(name) for name in ("created", "messages", "members")
                }}
        raise DownloadError(
            "这里的备份都读不出来" if files_in(folder) else "这个文件夹里没有自动备份。请选名字是 sakamichimsg-backup 的那个"
        )

    def bring_back(self, chosen: str, restore: Callable[[Path], dict[str, Any]]) -> dict[str, Any]:
        """Add the newest whole backup and then the pictures; what is here already stays."""
        if not self.at_work.acquire(blocking=False):
            raise DownloadError("正在备份，请等它存完再恢复")
        try:
            self.work = {"state": "back", "done": 0, "total": 0}
            found = self.look_at(chosen)
            folder = Path(found["folder"])
            pictures = [
                (path, name, length) for path, name, length in backup.pictures(folder / PICTURES, originals=True)
                if not (self.root / name).exists()
            ]
            total, free = sum(length for *_, length in pictures), shutil.disk_usage(self.root).free
            if total + SPARE > free:
                raise DownloadError(f"这台电脑的空间不够：还要 {plain_size(total)}，只剩 {plain_size(free)}")
            result = restore(folder / found["file"])
            self.work = {"state": "back", "done": 0, "total": total}
            for path, name, length in pictures:
                if not (self.root / name).exists():
                    backup.place(path, self.root / name, share=False)
                    result["files"] += 1
                self.work = self.work | {"done": self.work["done"] + length}
            return result | {"created": found["created"], "beside": False}
        except OSError as exc:
            raise DownloadError("没有全部恢复完：读不到备份，或者写不进去。再恢复一次会接着补上") from exc
        finally:
            self.work = {}
            self.at_work.release()


def _is_new(path: Path, copy: Path, length: int) -> bool:
    """Not copied yet, or replaced here since, like the portrait of a member."""
    try:
        there = copy.stat()
    except OSError:
        return True
    return there.st_size != length and path.stat().st_mtime > there.st_mtime + 2
