"""What the background program and its window have in common."""

from __future__ import annotations

import ctypes
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.request import ProxyHandler, Request, build_opener

from app_paths import APP_NAME, DATA_ROOT, RESOURCE_ROOT


ICON_PATH = RESOURCE_ROOT / "assets" / "icon" / "sakamichimsg.ico"
LOG_LIMIT = 5 * 1024 * 1024
# Exit code of a window that was asked to show while it was closing.
SHOW_AGAIN = 3


def redirect_output(*, rotate: bool = True) -> None:
    """Send print() to a log file, since the packaged program has no console.

    A program that starts it may still pass on an output of its own, which
    often cannot represent Chinese text.
    """
    if sys.stdout is not None and not getattr(sys, "frozen", False):
        return
    log_path = DATA_ROOT / "state" / "sakamichimsg.log"
    if getattr(sys.stdout, "name", None) == str(log_path):
        return  # already done
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if rotate and log_path.is_file() and log_path.stat().st_size > LOG_LIMIT:
        try:
            log_path.replace(log_path.with_suffix(".old.log"))
        except OSError:
            pass  # still open elsewhere
    stream = open(str(log_path), "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = stream


def port_taken(port: int) -> bool:
    """At once, while asking a port where nobody listens takes Windows two seconds."""
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return True
    return False


def ask_running_copy(url: str, path: str, data: bytes | None = None) -> dict[str, Any]:
    request = Request(url + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with build_opener(ProxyHandler({})).open(request, timeout=3) as response:
            answer = json.loads(response.read())
    except (OSError, ValueError):
        return {}
    return answer if isinstance(answer, dict) else {}


def running_version(url: str) -> str | None:
    """The version of the copy that already runs, if there is one."""
    status = ask_running_copy(url, "api/status")
    return str(status.get("version") or "") if "session_revision" in status else None


def program_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, str(Path(__file__).with_name("desktop.py"))]


def start_afresh(*arguments: str) -> None:
    """Start the program once more; this process is about to end."""
    # Otherwise the new process takes itself for a part of this one.
    fresh = os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"}
    subprocess.Popen([*program_command(), *arguments], env=fresh)


def show_error(message: str) -> None:
    print(message)
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, 0x10)


def _ask(message: str, buttons: int, yes: int) -> bool:
    """Whether the user pressed the button for yes.

    Nothing is printed: this comes before the log is open, and an output passed
    on by another program may not be able to represent the text.
    """
    if os.name != "nt":
        return False
    information, to_the_front = 0x40, 0x10000
    return ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, buttons | information | to_the_front) == yes


def ask_to_retry(message: str) -> bool:
    """Whether the user, having done what the message says, wants to go on."""
    retry_cancel, chose_retry = 0x5, 4
    return _ask(message, retry_cancel, chose_retry)


def ask_yes_or_no(message: str) -> bool:
    yes_no, second_is_usual, chose_yes = 0x4, 0x100, 6
    return _ask(message, yes_no | second_is_usual, chose_yes)
