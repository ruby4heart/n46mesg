"""A folder of the user's own for photos: what is saved goes there without a question,
and new photos of the members get a copy in it, sorted by name.

With a folder that a cloud service keeps in step, the photos reach the phone too.
The copies are the user's: whatever is done to them, the archive is not touched,
and a copy that was thrown away does not come again.
"""

from __future__ import annotations

import filecmp
import os
import re
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from itertools import count
from pathlib import Path
from typing import Any

import backup
from answering.basics import file_name
from app_paths import APP_NAME
from history import JAPAN, History
from nogizaka_downloader import DownloadError, atomic_write_json, load_json, parse_timestamp


SETTINGS_FILE = "photo-folder.json"
SETTINGS = {"folder": "", "ask": True, "auto": False}
ORIGINAL = re.compile(r"(\d+)_file\.(?:jpe?g|png|webp|gif|heic|mp4|mov|webm)", re.IGNORECASE)
SAVED_THERE = {
    ".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic", ".mp4", ".mov", ".webm", ".m4a", ".mp3", ".aac", ".ogg", ".wav",
}
FIRST_LOOK, NEXT_LOOK = 20.0, 30.0  # seconds
WRITE_AFTER = 200  # copies, so that little is done twice after an interruption
COMPLETE = 600.0  # seconds after which nothing more comes that belongs to a file


def usual_folder() -> Path:
    """Beside the other pictures of the user, wherever Windows keeps them."""
    if os.name == "nt":
        import winreg

        key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders"
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as opened:
                return Path(winreg.QueryValueEx(opened, "My Pictures")[0]) / APP_NAME
        except OSError:
            pass
    return Path.home() / "Pictures" / APP_NAME


def read_settings(state: Path) -> dict[str, Any]:
    try:
        saved = load_json(state / SETTINGS_FILE)
    except (OSError, ValueError):
        saved = {}
    saved = saved if isinstance(saved, dict) else {}
    return {name: saved[name] if isinstance(saved.get(name), type(usual)) else usual for name, usual in SETTINGS.items()}


def place_for(state: Path, name: str) -> Path | None:
    """Where a file is saved without asking; None if the user is to choose."""
    settings = read_settings(state)
    if settings["ask"] or Path(name).suffix.lower() not in SAVED_THERE:
        return None
    folder = Path(settings["folder"] or usual_folder())
    try:
        if not settings["folder"]:
            folder.mkdir(parents=True, exist_ok=True)
        return free_name(folder / name) if folder.is_dir() else None
    except OSError:
        return None


def _names(path: Path) -> Iterator[Path]:
    yield path
    for number in count(2):
        yield path.with_name(f"{path.stem} ({number}){path.suffix}")


def free_name(path: Path) -> Path:
    return next(place for place in _names(path) if not place.exists())


class PhotoFolder:
    def __init__(self, state: Path, download_root: Path) -> None:
        self.path = state / SETTINGS_FILE
        self.kept_path = state / "photo-folder-kept.json"
        self.download_root = download_root
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.stopping = False
        self.thread: threading.Thread | None = None
        self.stamps: dict[Path, int] = {}
        self.work = {"done": 0, "total": 0}
        self.trouble = ""

    @property
    def settings(self) -> dict[str, Any]:
        return read_settings(self.path.parent)

    @property
    def folder(self) -> Path:
        return Path(self.settings["folder"] or usual_folder())

    def _kept(self) -> dict[str, list[int]]:
        try:
            kept = load_json(self.kept_path)
        except (OSError, ValueError):
            return {}
        return kept if isinstance(kept, dict) else {}

    def _groups(self) -> Iterator[tuple[str, Path]]:
        for service in ("nogizaka", "hinatazaka"):
            for root in sorted((self.download_root / service).glob("group-*")):
                yield f"{service}:{root.name[6:]}", root

    @staticmethod
    def _originals(root: Path) -> dict[int, os.DirEntry[str]]:
        try:
            with os.scandir(root / "media") as entries:
                return {int(match[1]): entry for entry in entries if (match := ORIGINAL.fullmatch(entry.name))}
        except OSError:
            return {}

    def status(self, *, measure: bool = False) -> dict[str, Any]:
        settings = self.settings
        found = settings | {"folder": str(self.folder), "trouble": self.trouble, **self.work}
        if measure:
            kept, waiting, size = self._kept(), 0, 0
            for key, root in self._groups():
                known = set(kept.get(key, []))
                for number, entry in self._originals(root).items():
                    if number not in known:
                        waiting, size = waiting + 1, size + entry.stat().st_size
            found |= {"waiting": waiting, "size": size}
        return found

    def change(self, values: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            settings = self.settings
            if folder := str(values.get("folder") or ""):
                if not Path(folder).is_dir():
                    raise DownloadError("找不到这个文件夹")
                settings["folder"] = folder
            for name in ("ask", "auto"):
                if isinstance(values.get(name), bool):
                    settings[name] = values[name]
            if settings["auto"] and not self.settings["auto"] and values.get("all") is not True:
                # What is here already stays out.
                atomic_write_json(self.kept_path, {key: sorted(self._originals(root)) for key, root in self._groups()})
            atomic_write_json(self.path, settings)
            self.trouble, self.stamps = "", {}
        self.wake.set()
        return self.status()

    # ---------- the copies ----------

    def start(self) -> None:
        self.stopping = False
        self.thread = threading.Thread(target=self._run, name="sakamichimsg-photo-folder", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stopping = True
        self.wake.set()

    def _run(self) -> None:
        wait = FIRST_LOOK
        while not self.stopping:
            self.wake.wait(wait)
            self.wake.clear()
            wait = NEXT_LOOK
            if not self.stopping and self.settings["auto"]:
                try:
                    self.collect()
                    self.trouble = ""
                except (DownloadError, OSError, ValueError) as exc:
                    self.stamps = {}
                    if not self.trouble:
                        print(f"无法放进照片文件夹：{exc!r}")
                    self.trouble = str(exc) if isinstance(exc, DownloadError) else "现在写不进这个文件夹"

    def collect(self) -> int:
        """Copy what has come since the last time; only looks at members with something new."""
        changed = []
        for key, root in self._groups():
            try:
                stamp = (root / "media").stat().st_mtime_ns
            except OSError:
                continue
            if self.stamps.get(root) != stamp:
                changed.append((key, root, stamp))
        if not changed:
            return 0
        settings = self.settings
        folder = self.folder
        if not settings["folder"]:
            folder.mkdir(parents=True, exist_ok=True)
        if not folder.is_dir():
            raise DownloadError("找不到这个文件夹，接上以后会自动补放")
        kept = self._kept()
        wanted = []
        for key, root, _ in changed:
            known = set(kept.get(key, []))
            wanted += [
                (key, root, number, Path(entry.path))
                for number, entry in self._originals(root).items() if number not in known
            ]
        self.work = {"done": 0, "total": len(wanted)}
        moments: dict[Path, dict[int, str]] = {}
        incomplete = set()
        for key, root, number, path in sorted(wanted, key=lambda item: item[:3:2]):
            if self.stopping or not self.settings["auto"]:
                break
            if self._put(folder, root, number, path, moments):
                kept.setdefault(key, []).append(number)
            else:
                incomplete.add(root)
            self.work = self.work | {"done": self.work["done"] + 1}
            if self.work["done"] % WRITE_AFTER == 0:
                atomic_write_json(self.kept_path, kept)
        else:
            self.stamps |= {root: stamp for _, root, stamp in changed if root not in incomplete}
        if wanted:
            atomic_write_json(self.kept_path, kept)
        done, self.work = self.work["done"], {"done": 0, "total": 0}
        return done

    def _put(self, folder: Path, root: Path, number: int, path: Path, moments: dict[Path, dict[int, str]]) -> bool:
        found = path.stat()
        published = self._published(root, number, moments)
        if published is None:
            if time.time() - found.st_mtime < COMPLETE:
                return False  # what belongs to it is still being written
            published = datetime.fromtimestamp(found.st_mtime, UTC)
        member = _member(root)
        target = folder / file_name(member, "") / f"{published.astimezone(JAPAN):%Y-%m-%d %H.%M}{path.suffix.lower()}"
        for target in _names(target):  # several can come within a minute
            if not target.exists():
                break
            if filecmp.cmp(path, target, shallow=False):
                return True  # from before the settings were lost
        backup.place(path, target, share=False)
        moment = published.timestamp()
        os.utime(target, (moment, moment))  # albums sort by it
        return True

    @staticmethod
    def _published(root: Path, number: int, moments: dict[Path, dict[int, str]]) -> datetime | None:
        try:
            moment = load_json(root / "metadata" / f"{number}.json").get("published_at")
        except (OSError, ValueError, AttributeError):
            if root not in moments:
                history = History(root)
                moments[root] = {
                    message["id"]: str(message.get("published_at") or "")
                    for month in history.stamps() for message in history.read(month)
                }
            moment = moments[root].get(number)
        try:
            return parse_timestamp(str(moment)) if moment else None
        except Exception:  # an argparse error for anything that is no timestamp
            return None


def _member(root: Path) -> str:
    try:
        name = load_json(root / "group.json").get("name")
    except (OSError, ValueError, AttributeError):
        name = ""
    return str(name or f"成员 {root.name[6:]}")
