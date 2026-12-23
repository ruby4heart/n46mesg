"""Reminders for the dates of the news, shown on the desktop when they are due."""

from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from nogizaka_downloader import DownloadError, atomic_write_json, load_json, parse_timestamp


# The computer may have been asleep, so a long wait is cut into pieces.
LONGEST_WAIT = 60.0
# A reminder that came too late is still worth something on the next day.
TOO_LATE_SECONDS = 36 * 60 * 60
MAX_REMINDERS = 200


class Reminders:
    """The reminders that are still to come, and the thread that waits for them."""

    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self.clock = clock
        self.lock = threading.RLock()
        self.changed = threading.Event()
        self.stopping = threading.Event()
        self.thread: threading.Thread | None = None
        # Gives back whether the reminder could be shown.
        self.show: Callable[[dict[str, Any]], bool] | None = None

    def list(self) -> list[dict[str, Any]]:
        with self.lock:
            try:
                saved = load_json(self.path)
            except (OSError, ValueError):
                return []
        found = [item for item in saved if isinstance(item, dict) and item.get("id") and item.get("at")]
        return sorted(found, key=lambda item: item["at"])

    def add(self, article: dict[str, Any], day: str, clock_time: str, text: str, at: str) -> dict[str, Any]:
        moment = parse_timestamp(at).timestamp()
        if moment <= self.clock():
            raise DownloadError("这个时间已经过去了")
        reminder = {
            "id": f"{article['entry_id']}|{day}|{clock_time}",
            "article": article["entry_id"],
            "service": article["service"],
            "title": article["title_zh"] or article["title"],
            "text": " ".join(text.split())[:200],
            "day": day,
            "time": clock_time,
            "at": moment,
        }
        with self.lock:
            others = [item for item in self.list() if item["id"] != reminder["id"]]
            if len(others) >= MAX_REMINDERS:
                raise DownloadError("提醒太多了，请先取消一些")
            atomic_write_json(self.path, [*others, reminder])
        self.start()
        self.changed.set()
        return reminder

    def remove(self, reminder_id: str) -> None:
        with self.lock:
            remaining = [item for item in self.list() if item["id"] != reminder_id]
            atomic_write_json(self.path, remaining)
        self.changed.set()

    # -- waiting -----------------------------------------------------------

    def start(self) -> None:
        """Without any reminder there is no thread either."""
        with self.lock:
            if (self.thread and self.thread.is_alive()) or not self.list():
                return
            self.stopping.clear()
            self.thread = threading.Thread(target=self._run, name="sakamichimsg-reminders", daemon=True)
            self.thread.start()

    def stop(self) -> None:
        self.stopping.set()
        self.changed.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=5)

    def _run(self) -> None:
        while not self.stopping.is_set():
            self.changed.clear()
            wait = self.show_due()
            with self.lock:
                if wait is None:
                    self.thread = None
                    return
            self.changed.wait(min(wait, LONGEST_WAIT))

    def show_due(self) -> float | None:
        """Show what is due; gives back the time until the next one."""
        now = self.clock()
        for reminder in self.list():
            if reminder["at"] > now:
                return reminder["at"] - now
            if now - reminder["at"] < TOO_LATE_SECONDS and not (self.show and self.show(reminder)):
                return LONGEST_WAIT  # nobody there to show it yet
            self.remove(reminder["id"])
        return None


def due_text(reminder: dict[str, Any]) -> str:
    """Such as "12月25日 23:59（日本时间）"."""
    day = datetime.strptime(reminder["day"], "%Y-%m-%d")
    clock_time = f" {reminder['time']}" if reminder["time"] else ""
    return f"{day.month}月{day.day}日{clock_time}（日本时间）"
