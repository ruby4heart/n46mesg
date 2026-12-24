"""The part of the program that keeps running: service, fetching and tray icon.

It never loads the web view.  While no window is open it also asks Windows to
prefer every other program, so that nobody notices it at work.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from urllib.request import ProxyHandler, Request, build_opener

import autostart
import old_data
import server
from app_paths import APP_NAME, DATA_ROOT
from desktop_common import ICON_PATH, SHOW_AGAIN, ask_to_retry, redirect_output, show_error
from library import fill_nickname


ANY_PROCESS = 0xFFFFFFFF
NORMAL_PRIORITY = 0x20
BELOW_NORMAL_PRIORITY = 0x4000
# Windows shows notifications one after the other, each for some seconds, and does
# not tell which of them was clicked.
NOTICES_APART = 12.0
HOME = {"page": "home"}


def allow_foreground(process_id: int) -> None:
    """Pass on the right to come to the front, which the clicked program has."""
    if os.name == "nt":
        ctypes.windll.user32.AllowSetForegroundWindow(wintypes.DWORD(process_id))


def give_way(enabled: bool) -> None:
    """Run behind all other programs, on the processor's efficient cores."""
    if os.name != "nt":
        return
    try:
        kernel32 = ctypes.WinDLL("kernel32")
        this_process = wintypes.HANDLE(-1)
        kernel32.SetPriorityClass(
            this_process, BELOW_NORMAL_PRIORITY if enabled else NORMAL_PRIORITY
        )
        process_power_throttling, execution_speed = 4, 1
        flag = execution_speed if enabled else 0
        # PROCESS_POWER_THROTTLING_STATE: version, what to control, new state.
        state = (wintypes.ULONG * 3)(1, flag, flag)
        kernel32.SetProcessInformation(
            this_process, process_power_throttling, ctypes.byref(state), ctypes.sizeof(state)
        )
    except (AttributeError, OSError) as exc:  # older Windows
        print(f"无法降低后台优先级：{exc}")


def _ask_running_copy(url: str, path: str, data: bytes | None = None) -> dict[str, Any]:
    request = Request(url + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with build_opener(ProxyHandler({})).open(request, timeout=3) as response:
            answer = json.loads(response.read())
    except (OSError, ValueError):
        return {}
    return answer if isinstance(answer, dict) else {}


def running_version(url: str) -> str | None:
    """The version of the copy that already runs, if there is one."""
    status = _ask_running_copy(url, "api/status")
    return str(status.get("version") or "") if "session_revision" in status else None


def show_running_copy(url: str) -> bool:
    allow_foreground(ANY_PROCESS)
    return _ask_running_copy(url, "api/app/show", b"{}").get("shown") is True


def is_older(version: str, than: str) -> bool:
    def numbers(text: str) -> list[int]:
        return [int(number) for number in re.findall(r"\d+", text)]

    return numbers(version) < numbers(than)


def older_copy_text(version: str) -> str:
    """What to do about an older version, whose window would open instead of this one."""
    return (
        f"旧版 {version} 还在后台运行，要先退出它，才能打开 {server.APP_VERSION}。\n\n"
        "请右键屏幕右下角的托盘图标（可能收在“^”里），选“退出”，然后点“重试”。\n\n"
        "以前的消息和设置不会丢，新版会自己找到它们。"
    )


def notification_text(messages: list[dict[str, Any]]) -> str:
    """One line for the newest of the messages that just arrived."""
    newest = messages[-1]
    translation = str(newest.get("translation_zh") or "").strip()
    text = translation or str(newest.get("text") or "").strip()
    text = " ".join(fill_nickname(text, translated=bool(translation)).split()) or "发来了照片、视频或语音"
    if len(text) > 120:
        text = text[:119] + "…"
    return f"{len(messages)} 条新消息：{text}" if len(messages) > 1 else text


def member_face(place: dict[str, Any] | None) -> Path | None:
    """The picture for a notification that is about one member."""
    if not place or not place.get("group"):
        return None
    try:
        return server.LIBRARY.avatar(place["service"], int(place["group"]))
    except (server.DownloadError, OSError, ValueError):
        return None


class WindowProcess:
    """Starts the window, and talks to it through its standard input."""

    def __init__(self, url: str, on_closed: Callable[[int], None]) -> None:
        self.url = url
        self.on_closed = on_closed
        self.lock = threading.Lock()
        self.process: subprocess.Popen[bytes] | None = None

    @staticmethod
    def program() -> list[str]:
        if getattr(sys, "frozen", False):
            return [sys.executable]
        return [sys.executable, str(Path(__file__).with_name("desktop.py"))]

    def command(self) -> list[str]:
        return [*self.program(), "--window", self.url]

    @property
    def is_open(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def _send(self, command: bytes) -> bool:
        try:
            self.process.stdin.write(command + b"\n")
            self.process.stdin.flush()
            return True
        except OSError:
            return False

    def show(self) -> None:
        with self.lock:
            if self.is_open:
                allow_foreground(self.process.pid)
                if self._send(b"show"):
                    return
                self.process.wait(10)  # it was just closing
            self.process = subprocess.Popen(
                self.command(),
                stdin=subprocess.PIPE,
                creationflags=NORMAL_PRIORITY if os.name == "nt" else 0,
            )
            threading.Thread(target=self._wait, args=(self.process,), daemon=True).start()

    def _wait(self, process: subprocess.Popen[bytes]) -> None:
        code = process.wait()
        try:
            process.stdin.close()
        except OSError:
            pass  # an unsent command
        if code == SHOW_AGAIN:
            self.show()
            return
        if process is self.process:
            self.on_closed(code)

    def close(self) -> None:
        with self.lock:
            if not self.is_open:
                return
            process = self.process
            self._send(b"quit")
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                process.kill()


class BackgroundApp:
    def __init__(self, url: str) -> None:
        self.window = WindowProcess(url, self._on_window_closed)
        self.tray: Any = None
        self.stopped = threading.Event()
        # What the next copy is started with, if this one makes way for it.
        self.again: list[str] | None = None
        # Where a click on the last notification leads.
        self.place: dict[str, Any] | None = None
        self.noticed_at = -NOTICES_APART

    def run(self, *, start_hidden: bool) -> None:
        """Stay until the user quits."""
        self.tray = self._make_tray()
        if not start_hidden or self.tray is None:
            self.show()
        if self.tray is not None:
            try:
                self.tray.run(self._show_tray)
                if not self.stopped.is_set():
                    raise RuntimeError("托盘图标意外结束")
            except Exception as exc:
                self._without_tray(exc)
        self.stopped.wait()
        self.window.close()

    def _make_tray(self) -> Any:
        try:
            import pystray
            from PIL import Image
            from tray import tray_class

            return tray_class(pystray, self.follow_notice)(
                APP_NAME,
                Image.open(ICON_PATH),
                APP_NAME,
                pystray.Menu(
                    pystray.MenuItem("打开主窗口", self.show, default=True),
                    pystray.MenuItem("立即检查更新", self.check_now),
                    pystray.Menu.SEPARATOR,
                    pystray.MenuItem("退出", self.quit),
                ),
            )
        except Exception as exc:
            print(f"托盘图标不可用：{exc}")
            return None

    def _show_tray(self, tray: Any) -> None:
        # Right after sign-in the taskbar may not exist yet.
        for attempt in range(60):
            try:
                tray.visible = True
                return
            except Exception as exc:
                error = exc
            if self.stopped.wait(2):
                return
        self._without_tray(error)

    def _without_tray(self, reason: Exception) -> None:
        """Nothing could bring the window back, so closing it has to quit."""
        print(f"托盘图标不可用：{reason}")
        self.tray = None
        if not self.window.is_open:
            self.show()

    def _on_window_closed(self, code: int) -> None:
        server.release_reader()
        give_way(True)
        if self.tray is None:
            self.quit()
        elif code == 0 and not self.stopped.is_set() and server.LIBRARY.reader.first("tray_hint"):
            self.notify("程序还在托盘里接收新消息。右键托盘图标可以退出。")

    def show(self) -> None:
        give_way(False)
        self.window.show()

    def check_now(self) -> None:
        watcher = server.get_background_watcher()
        watcher.start()
        watcher.trigger()
        server.get_blog_manager().trigger()

    def notify(
        self, message: str, title: str = APP_NAME, place: dict[str, Any] | None = None
    ) -> None:
        """The work of the caller must not stop because of a failed notification."""
        try:
            if self.tray and self.tray.HAS_NOTIFICATION:
                now = time.monotonic()
                unclear = now - self.noticed_at < NOTICES_APART and place != self.place
                self.place, self.noticed_at = HOME if unclear else place, now
                self.tray.face = member_face(place)
                self.tray.notify(message, title[:60])
        except Exception as exc:
            print(f"无法显示通知：{exc}")

    def announce(
        self, service_id: str, group: dict[str, Any], messages: list[dict[str, Any]]
    ) -> None:
        """Called by the watcher when messages have arrived."""
        key = f"{service_id}:{group.get('id')}"
        if server.LIBRARY.reader.may_notify(key, datetime.now()):
            place = {"service": service_id, "group": group.get("id"), "message": messages[0].get("id")}
            self.notify(notification_text(messages), str(group.get("name") or APP_NAME), place)

    def ask_to_sign_in(self, message: str) -> None:
        self.notify(message, place={"page": "settings", "tab": "account"})

    def follow_notice(self) -> None:
        """A notification was clicked."""
        server.NEXT_PLACE = self.place
        self.show()

    def tell_about_old_data(self) -> None:
        """While the window is open, the page tells it."""
        if not self.window.is_open:
            self.notify("找到了以前版本的消息和设置，点这里带过来。", place=HOME)

    def start_again(self) -> None:
        """Everything that was read from the data at the start is out of date."""
        self.again = [] if self.window.is_open else ["--minimized"]
        self.quit()

    def quit(self) -> None:
        self.stopped.set()
        if self.tray is not None:
            self.tray.stop()


def run(port: int | None, *, start_hidden: bool) -> int:
    service = server.LocalService(port=port or server.DEFAULT_PORT)
    replaces_older = False
    while (found := running_version(service.url)) is not None:
        if start_hidden:
            return 0
        if not is_older(found, server.APP_VERSION):
            if show_running_copy(service.url):
                return 0
            break  # it has no window; starting will tell that the port is taken
        if not ask_to_retry(older_copy_text(found)):
            return 0
        replaces_older = True
    redirect_output()
    give_way(start_hidden)
    autostart.repair(take_over=replaces_older)
    old_data.settle(DATA_ROOT)
    try:
        service.start(watch=True)
    except server.ServiceStartError as exc:
        show_error(str(exc))
        return 2
    app = BackgroundApp(service.url)
    server.SHOW_WINDOW = app.show
    server.DESKTOP_NOTICE = app.notify
    watcher = server.get_background_watcher()
    watcher.new_messages = app.announce
    watcher.sign_in_needed = app.ask_to_sign_in
    articles = server.get_blog_manager()
    articles.new_articles = server.announce_articles
    server.OLD_DATA.start_again, server.OLD_DATA.found = app.start_again, app.tell_about_old_data
    if getattr(sys, "frozen", False):
        server.OLD_DATA.begin()
    try:
        app.run(start_hidden=start_hidden)
    finally:
        server.SHOW_WINDOW = server.DESKTOP_NOTICE = None
        watcher.new_messages = watcher.sign_in_needed = articles.new_articles = None
        service.stop()
    if app.again is not None:
        # Otherwise the new process takes itself for a part of this one.
        fresh = os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"}
        subprocess.Popen([*app.window.program(), *app.again], env=fresh)
    return 0
