"""Puts right what a power cut or a full disk did to the small files of the program.

While all is well, a copy of each is kept once a day.  Before the files are used, one that
can no longer be read makes way for its copy, or for a new beginning if there is none; the
damaged one is set aside, never deleted.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import closing
from datetime import datetime
from pathlib import Path

LARGEST = 40 << 20
SETTLED_SECONDS = 180.0
DAY = 24 * 3600.0
NAMES = {
    "config.local.json": "设置",
    "message-tokens.dpapi.json": "Message 登录",
    "translation-secrets.dpapi.json": "翻译的密钥",
    "reader.json": "已读和置顶",
    "favorites.json": "收藏",
    "meets.json": "见面会 repo",
    "reminders.json": "提醒",
    "wording.json": "翻译词典",
    "dictionary.json": "翻译词典",
    "blog-rss.sqlite3": "博客和新闻",
    "qq-bot.sqlite3": "QQ 机器人",
    "watch-state.json": "接收进度",
}


alone = True  # False while another copy of the program is using the files


def _say(text: str) -> None:
    """A note for the log; that it cannot be written down must not stop anything."""
    try:
        print(text)
    except (OSError, ValueError):
        pass


def _files(root: Path) -> Iterator[Path]:
    yield root / "config.local.json"
    for kind in ("*.json", "*.sqlite3"):
        yield from sorted((root / "state").glob(kind))


def is_sound(path: Path) -> bool:
    """False only if it is certain that nobody can read this file any more."""
    try:
        if path.suffix == ".json":
            json.loads(path.read_text(encoding="utf-8"))
        elif path.stat().st_size:  # an empty one is a new one
            with closing(sqlite3.connect(path, timeout=5)) as database:
                database.execute("SELECT count(*) FROM sqlite_master").fetchone()
                return path.stat().st_size > LARGEST or database.execute("PRAGMA quick_check(1)").fetchone()[0] == "ok"
    except (sqlite3.OperationalError, OSError):
        return True  # in use, or no permission: that says nothing about what is in it
    except (sqlite3.DatabaseError, ValueError):
        return False
    return True


def _set_aside(path: Path, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    stamp = f"{datetime.now():%Y%m%d-%H%M%S}"
    for part in (path, Path(f"{path}-wal"), Path(f"{path}-shm")):
        if part.is_file():
            part.replace(folder / f"{stamp} {part.name}")


def mend(root: Path) -> list[str]:
    """The parts of the program that had to be put right, by the names the user knows."""
    if not alone:
        return []
    mended = []
    for path in _files(root):
        try:
            if not path.is_file() or is_sound(path):
                continue
            kept = root / "state" / "kept" / path.name
            _set_aside(path, root / "state" / "damaged")
            if kept.is_file() and is_sound(kept):
                shutil.copyfile(kept, path)
            _say(f"{path.name} 已损坏，{'换回了备份' if path.is_file() else '重新开始'}")
            mended.append(NAMES.get(path.name, ""))
        except OSError as exc:
            _say(f"无法修复 {path.name}：{exc}")
    return sorted({name for name in mended if name}) or (["一些记录"] if mended else [])


def keep(root: Path) -> int:
    """Copy whatever is in order; a copy that is the same as before is left alone."""
    folder, count = root / "state" / "kept", 0
    folder.mkdir(parents=True, exist_ok=True)
    for path in _files(root):
        copy, fresh = folder / path.name, folder / f"{path.name}.tmp"
        try:
            if not path.is_file() or not 0 < path.stat().st_size <= LARGEST or not is_sound(path):
                continue
            if path.suffix == ".json":
                data = path.read_bytes()
                if copy.is_file() and copy.read_bytes() == data:
                    continue
                fresh.write_bytes(data)
            else:
                fresh.unlink(missing_ok=True)
                with closing(sqlite3.connect(path, timeout=30)) as here, closing(sqlite3.connect(fresh)) as there:
                    here.backup(there)
            with fresh.open("rb+") as file:
                os.fsync(file.fileno())
            fresh.replace(copy)
            count += 1
        except (OSError, sqlite3.Error) as exc:
            _say(f"无法备份 {path.name}：{exc}")
    return count


class Keeper:
    """Makes the copies while the program is running."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.stopping = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        if self.thread is None:
            self.stopping.clear()
            self.thread = threading.Thread(target=self._run, name="sakamichimsg-keeper", daemon=True)
            self.thread.start()

    def stop(self) -> None:
        self.stopping.set()
        if self.thread is not None:
            self.thread.join(timeout=3)
            self.thread = None

    def _run(self) -> None:
        due = time.time() + SETTLED_SECONDS
        while not self.stopping.wait(30):
            if time.time() >= due:  # the clock on the wall: a computer that sleeps counts too
                due = time.time() + DAY
                try:
                    keep(self.root)
                except OSError as exc:
                    _say(f"无法保留设置的备份：{exc}")
