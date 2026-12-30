"""A window of the Message sites on a machine without a screen, such as a rented server.

Signing in needs a real browser window: an account of the site itself, Google,
Apple and LINE all work only there.  On a server that window is drawn on a
screen that exists in memory (Xvfb).  The page of this program shows pictures of
it, and what the user clicks and types in the page is done in the window
(xdotool).  Screen and browser run only while somebody uses them.
"""

from __future__ import annotations

import io
import os
import re
import subprocess
import threading
import time
import zlib
from pathlib import Path
from typing import Any, Callable

from browser_login import BrowserTokenCapture, BrowserUnavailableError


USUAL_SIZE = (1080, 780)
SMALLEST, LARGEST = 360, 1400
QUALITY = 72
LOOK_AGAIN = 0.12  # between two looks at the screen while nothing changes
LONGEST_WAIT = 5.0
NOBODY_LOOKS = 10 * 60  # then the window is closed: while it is open no sign-in is renewed
LONGEST_TEXT = 2000
MOST_EVENTS = 200
CLOSING_SECONDS = 10
BUTTONS = {0: 1, 1: 2, 2: 3}  # of the page → of X
KEYS = {
    "Enter": "Return", "Backspace": "BackSpace", "Tab": "Tab", "Escape": "Escape", "Delete": "Delete",
    "ArrowLeft": "Left", "ArrowRight": "Right", "ArrowUp": "Up", "ArrowDown": "Down",
    "Home": "Home", "End": "End", "PageUp": "Prior", "PageDown": "Next", "Back": "alt+Left",
}
WITH_CONTROL = re.compile(r"[acxz]")


class VirtualScreen:
    """The screen, pictures of it, and the hands of the user on it."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.lock = threading.RLock()
        self.acting = threading.Lock()  # one after the other, or the letters of a word change places
        self.size = USUAL_SIZE
        self.process: subprocess.Popen[bytes] | None = None
        self.display = ""
        self.looked = 0.0
        self.leaving = False

    @property
    def is_open(self) -> bool:
        return bool(self.process and self.process.poll() is None)

    def wanted_size(self, width: Any, height: Any) -> None:
        """As large as the place for it in the page; counts from the next window on."""
        try:
            self.size = tuple(max(SMALLEST, min(int(side), LARGEST)) for side in (width, height))
        except (TypeError, ValueError):
            self.size = USUAL_SIZE

    def open(self) -> dict[str, str]:
        """The environment for a program that is to be shown on it."""
        with self.lock:
            self.leaving, self.looked = False, self.clock()
            if not self.is_open:
                self._start()
            return {**os.environ, "DISPLAY": self.display}

    def _start(self) -> None:
        width, height = self.size
        reading, writing = os.pipe()
        try:
            self.process = subprocess.Popen(
                # Only through its file: other users of the machine have no business here.
                ["Xvfb", "-displayfd", str(writing), "-screen", "0", f"{width}x{height}x24",
                 "-nolisten", "tcp", "-nolisten", "local", "-noreset"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                pass_fds=(writing,),
            )
        except OSError as exc:
            os.close(reading)
            raise BrowserUnavailableError("服务器上缺少显示窗口的组件 Xvfb，请重新安装一次") from exc
        finally:
            os.close(writing)
        with os.fdopen(reading, "rb") as answer:
            number = answer.readline().strip()  # empty if it could not start
        if not number.isdigit():
            self.close()
            raise BrowserUnavailableError("服务器没能打开登录窗口，请再试一次")
        self.display = f":{int(number)}"

    def close(self) -> None:
        with self.lock:
            process, self.process = self.process, None
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()

    def leave(self) -> None:
        """The user is done with the window."""
        self.leaving = True

    @property
    def is_left(self) -> bool:
        return self.leaving or self.clock() - self.looked > NOBODY_LOOKS

    # -- what is to be seen ------------------------------------------------

    def _grab(self) -> Any:
        from PIL import ImageGrab

        return ImageGrab.grab(xdisplay=self.display).convert("RGB")

    def picture(self, seen: str = "", wait: float = LONGEST_WAIT) -> tuple[str, bytes] | None:
        """The screen and a name for this state of it, as soon as it differs from the one that was seen."""
        until = self.clock() + min(wait, LONGEST_WAIT)
        while self.is_open:
            self.looked = self.clock()
            try:
                image = self._grab()
            except (OSError, ValueError):
                return None  # closed at this very moment
            name = f"{zlib.crc32(image.tobytes()):08x}"
            if name != seen:
                buffer = io.BytesIO()
                image.save(buffer, "JPEG", quality=QUALITY)
                return name, buffer.getvalue()
            if self.clock() >= until:
                break
            time.sleep(LOOK_AGAIN)
        return None

    # -- what is done there --------------------------------------------------

    def _tool(self, *arguments: str, text: str = "") -> None:
        subprocess.run(
            ["xdotool", *arguments], env={**os.environ, "DISPLAY": self.display}, input=text.encode("utf-8"),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, check=False,
        )

    def act(self, events: Any) -> None:
        """Movements, clicks, keys and words, in the order in which they were made."""
        with self.acting:
            for event in events[:MOST_EVENTS] if isinstance(events, list) else []:
                if not self.is_open:
                    return
                if isinstance(event, dict):
                    self._do(event)

    def _do(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "text":
            # Not among the arguments, where every program of the machine could read a password.
            if text := str(event.get("text") or "")[:LONGEST_TEXT]:
                self._tool("type", "--delay", "12", "--file", "-", text=text)
            return
        if kind == "key":
            key = str(event.get("key") or "")
            if event.get("control") and WITH_CONTROL.fullmatch(key):
                self._tool("key", f"ctrl+{key}")
            elif key in KEYS:
                self._tool("key", KEYS[key])
            return
        try:
            place = [str(max(0, min(round(float(event[name])), side - 1))) for name, side in zip("xy", self.size)]
        except (KeyError, TypeError, ValueError, OverflowError):
            return
        button = str(BUTTONS.get(event.get("button"), 1))
        if kind == "move":
            self._tool("mousemove", *place)
        elif kind in {"down", "up"}:
            self._tool("mousemove", *place, f"mouse{kind}", button)
        elif kind == "wheel":
            self._tool("mousemove", *place, "click", "4" if event.get("up") else "5")

    def close_front(self) -> None:
        """The window in front; without a window manager the keys may have no window to go to."""
        self._tool("search", "--onlyvisible", "--name", ".", "windowfocus", "key", "--clearmodifiers", "ctrl+w")


class ScreenCapture(BrowserTokenCapture):
    """The same as on a computer, only that its windows open on the virtual screen."""

    def __init__(self, browser_path: Path, profile_root: Path, stop_event: threading.Event, screen: VirtualScreen) -> None:
        super().__init__(browser_path, profile_root, stop_event)
        self.screen = screen
        self.window: subprocess.Popen[bytes] | None = None

    def _common_arguments(self) -> list[str]:
        return [
            *super()._common_arguments(),
            "--no-sandbox",  # the container is one, and does not let it make another
            "--password-store=basic",
            "--disable-dev-shm-usage",
            "--lang=zh-CN",  # as the page of this program
        ]

    def login_arguments(self, service_id: str, path: str = "/", size: str = "") -> list[str]:
        width, height = self.screen.size
        return [*super().login_arguments(service_id, path, f"{width},{height}"), "--window-position=0,0"]

    def _start_process(self, arguments: list[str], *, visible: bool) -> None:
        self.environment = self.screen.open() if visible else None
        super()._start_process(arguments, visible=visible)
        if visible:
            self.window = self.process

    def _show(self, arguments: list[str], meanwhile: Callable[[], None]) -> None:
        def while_open() -> None:
            meanwhile()
            if self.screen.is_left:
                self._close_window()

        try:
            super()._show(arguments, while_open)
        finally:
            self._close_window()
            self.screen.close()

    def _close_window(self) -> None:
        """As a user would: only then does the browser write down the cookies of the sign-in before it ends."""
        window, until = self.window, time.monotonic() + CLOSING_SECONDS
        while window and window.poll() is None and time.monotonic() < until:
            self.screen.close_front()
            try:
                window.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
        if window and window.poll() is None:
            window.kill()
