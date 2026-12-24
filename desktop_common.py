"""What the background program and its window have in common."""

from __future__ import annotations

import ctypes
import os
import sys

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
    log_path.parent.mkdir(parents=True, exist_ok=True)
    if rotate and log_path.is_file() and log_path.stat().st_size > LOG_LIMIT:
        try:
            log_path.replace(log_path.with_suffix(".old.log"))
        except OSError:
            pass  # still open elsewhere
    stream = log_path.open("a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = stream


def show_error(message: str) -> None:
    print(message)
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, 0x10)


def ask_to_retry(message: str) -> bool:
    """Whether the user, having done what the message says, wants to go on.

    Nothing is printed: this comes before the log is open, and an output passed
    on by another program may not be able to represent the text.
    """
    if os.name != "nt":
        return False
    retry_cancel, information, to_the_front, chose_retry = 0x5, 0x40, 0x10000, 4
    kind = retry_cancel | information | to_the_front
    return ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, kind) == chose_retry
