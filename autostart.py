"""Starting with Windows, through the current user's own list of programs.

No administrator rights are involved, and the entry shows up under its name in
the task manager, where the user may switch it off as well.
"""

from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

from app_paths import APP_NAME, RESOURCE_ROOT


# packaging/installer.nsi writes the same entry.
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved"
OLD_LINK = "sakamichimsg-background-watcher.lnk"  # used before version 1.3

if os.name == "nt":
    import winreg


def supported() -> bool:
    return os.name == "nt"


def command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    windowless = Path(sys.executable).with_name("pythonw.exe")
    interpreter = windowless if windowless.exists() else sys.executable
    return f'"{interpreter}" "{RESOURCE_ROOT / "desktop.py"}" --minimized'


def _read(key: str, name: str) -> str | bytes | None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as opened:
            return winreg.QueryValueEx(opened, name)[0]
    except OSError:
        return None


def _delete(key: str, name: str) -> None:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as opened:
            winreg.DeleteValue(opened, name)
    except FileNotFoundError:
        pass


def _write_command() -> None:
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as opened:
        winreg.SetValueEx(opened, APP_NAME, 0, winreg.REG_SZ, command())


def _switched_off(kind: str, name: str) -> bool:
    """Whether the user disabled the entry in the task manager."""
    state = _read(rf"{APPROVED_KEY}\{kind}", name)
    return isinstance(state, bytes) and bool(state) and state[0] % 2 == 1


def _old_link() -> Path:
    csidl_startup = 7
    buffer = ctypes.create_unicode_buffer(260)
    ctypes.windll.shell32.SHGetFolderPathW(None, csidl_startup, None, 0, buffer)
    return Path(buffer.value) / OLD_LINK


def is_enabled() -> bool:
    if not supported():
        return False
    return bool(_read(RUN_KEY, APP_NAME)) and not _switched_off("Run", APP_NAME)


def registered() -> str:
    """The program that starts with Windows now, whichever copy that is."""
    entry = _read(RUN_KEY, APP_NAME) if supported() else None
    return entry.split('"')[1] if isinstance(entry, str) and entry.count('"') >= 2 else ""


def set_enabled(enabled: bool) -> None:
    if not supported():
        raise OSError("只有 Windows 支持开机自动启动")
    _old_link().unlink(missing_ok=True)
    if enabled:
        _write_command()
        _delete(rf"{APPROVED_KEY}\Run", APP_NAME)
    else:
        _delete(RUN_KEY, APP_NAME)


def repair(*, take_over: bool = False) -> None:
    """Take over the entry of an older version, or of a folder that was moved.

    With take_over also from a copy that still exists elsewhere, which would
    otherwise be back after the next sign-in.
    """
    if not supported():
        return
    try:
        if _old_link().exists() and not _switched_off("StartupFolder", OLD_LINK):
            set_enabled(True)
            return
        if program := registered():
            if take_over or not Path(program).exists():
                _write_command()
    except OSError as exc:
        print(f"无法更新开机启动项：{exc}")
