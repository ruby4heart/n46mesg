"""ZIP files on their way to a private chat in QQ.

They are kept apart from the one of the pack window, which may be deleted or made anew
in the meantime, and are cut into several if QQ would not take the whole.
"""

from __future__ import annotations

import os
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from answering.basics import DownloadError
from answering.packing import cut
from qq_bot import QqBotQueue


MOST_FILES = 10  # of one ZIP; what QQ takes in a day is limited too
NOT_CONNECTED = "AstrBot 现在没有连上，连上以后再发"
OLD_PLUGIN = "AstrBot 里的插件是旧版。到“设置 → 转发 → QQ”里重新保存插件文件，再到 AstrBot 安装一次，就能发了"
OLD_ASTRBOT = "你的 AstrBot 只能发 10 MB 以内的文件，升级到 4.28 以上再发"
TOO_LARGE = "太大了，QQ 每天能发的文件有限。选短一点的时间分几次打包，或者保存以后用别的办法传"


class Parcels:
    def __init__(self, folder: Path, queue: QqBotQueue) -> None:
        self.folder = folder
        self.queue = queue
        self.arrived: Callable[[str], None] = lambda number: None  # a whole ZIP is there
        self.lock = threading.RLock()
        self.cutting: dict[str, tuple[str, str]] = {}  # which ZIP: its folder, and for whom
        self.troubles: dict[str, str] = {}

    # -- for the window ------------------------------------------------------

    def _problem(self, umo: str, size: int) -> str:
        """Why nothing can be sent to this chat at the moment."""
        if not self.queue.connected:
            return NOT_CONNECTED
        most = self.queue.file_bytes(umo)
        if most is None:
            return "这个 QQ 机器人不在线"
        if not most:
            return OLD_PLUGIN
        if size > most * MOST_FILES:
            return OLD_ASTRBOT if most < 100e6 else TOO_LARGE
        return ""

    def about(self, number: str, size: int) -> dict[str, Any] | None:
        """Where a ZIP can go and how far it is; nothing for somebody who does not use QQ."""
        if not self.queue.has_chats() and not self.queue.connected:
            return None
        chats = [
            {"umo": chat["umo"], "label": chat["label"], "problem": self._problem(chat["umo"], size)}
            for chat in self.queue.private_chats()
        ]
        return {"chats": chats, "sent": self._sent(number)}

    def _sent(self, number: str) -> dict[str, Any] | None:
        with self.lock:
            if number in self.cutting:
                return {"state": "cutting", "label": self.cutting[number][1], "done": 0, "total": 0, "words": ""}
            if number in self.troubles:
                return {"state": "failed", "label": "", "done": 0, "total": 0, "words": self.troubles[number]}
        rows = self.queue.parcel(f"pack:{number}:")
        if not rows:
            return None
        states = [row["status"] for row in rows]
        words = next((row["error"] for row in rows if row["error"] and row["status"] != "sent"), "")
        if {"waiting", "sending"} & set(states):
            state, words = "sending", rows[0]["problem"] or words if "sending" not in states else ""
        elif set(states) == {"sent"}:
            state = "sent"
        else:
            state = "failed" if {"failed", "skipped"} & set(states) else "uncertain"
        return {"state": state, "label": rows[0]["label"], "done": states.count("sent"), "total": len(rows), "words": words}

    # -- sending ---------------------------------------------------------------

    def send(self, number: str, source: Path, who: str, title: str, umo: str) -> None:
        chat = next((chat for chat in self.queue.private_chats() if chat["umo"] == umo), None)
        if chat is None:
            raise DownloadError("只能发到已经允许的私聊")
        if problem := self._problem(umo, source.stat().st_size):
            raise DownloadError(problem)
        with self.lock:
            if (now := self._sent(number)) and now["state"] in {"cutting", "sending"}:
                raise DownloadError("已经在发了")
            folder = self.folder / f"{number}-{time.time_ns()}"
            folder.mkdir(parents=True)
            self.cutting[number] = (folder.name, chat["label"])
            self.troubles.pop(number, None)
        try:
            whole = folder / "whole"
            try:
                os.link(source, whole)
            except OSError:  # a disk that does not know this
                shutil.copyfile(source, whole)
        except OSError as exc:
            self._give_up(number, "写不进硬盘，请看看剩下的空间还够不够")
            raise DownloadError(self.troubles.pop(number)) from exc
        most = self.queue.file_bytes(umo) or 0
        threading.Thread(target=self._send, args=(number, folder, who, title, umo, most), name="qq-parcel", daemon=True).start()

    def _send(self, number: str, folder: Path, who: str, title: str, umo: str, most: int) -> None:
        try:
            whole = folder / "whole"
            if whole.stat().st_size <= most:
                files = [whole.replace(folder / f"{title}.zip")]
            else:
                files = cut(whole, folder, title, most, MOST_FILES)
                whole.unlink()
            self.queue.enqueue(
                f"pack:{number}:{time.time_ns()}", who, time.time(),
                [{"kind": "file", "text": "", "path": str(path)} for path in files], [umo],
            )
            with self.lock:
                self.cutting.pop(number, None)
        except Exception as exc:  # the window has to hear of it
            print(f"没能准备要发到 QQ 的 ZIP：{type(exc).__name__}: {exc}")
            self._give_up(number, str(exc) if isinstance(exc, DownloadError) else "写不进硬盘，请看看剩下的空间还够不够")

    def _give_up(self, number: str, why: str) -> None:
        with self.lock:
            self.troubles[number] = why
            self.cutting.pop(number, None)
        self.tidy()

    def tidy(self) -> None:
        """Delete what has arrived, or what will not be sent any more."""
        if not self.folder.is_dir():
            return
        with self.lock:
            preparing = {folder for folder, _ in self.cutting.values()}
            needed = {Path(path).parent.name for path in self.queue.files_on_the_way()}
            for folder in self.folder.iterdir():
                if folder.name in preparing | needed:
                    continue
                number = folder.name.partition("-")[0]
                if (now := self._sent(number)) and now["state"] == "sent":
                    self.arrived(number)
                shutil.rmtree(folder, ignore_errors=True)
