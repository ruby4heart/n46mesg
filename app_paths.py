"""Locations of read-only program files and of the user's own data."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


APP_NAME = "sakamichimsg"
UNINSTALLER = "uninstall.exe"  # written by packaging/installer.nsi


def _is_writable(directory: Path) -> bool:
    # os.access() ignores Windows ACLs, so try a real write.
    try:
        with tempfile.TemporaryFile(dir=directory):
            return True
    except OSError:
        return False


def resource_root() -> Path:
    """Directory holding index.html, blog-studio/ and assets/."""
    bundled = getattr(sys, "_MEIPASS", "")
    return Path(bundled).resolve() if bundled else Path(__file__).resolve().parent


def data_root() -> Path:
    """Directory holding config.local.json, state/ and downloads/.

    The portable program keeps its data beside the executable, where earlier
    versions kept it.  The installed one, recognised by its uninstaller, uses
    the local application data, which updates and uninstalling leave alone.
    """
    override = os.environ.get("SAKAMICHIMSG_HOME", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parent
    portable = Path(sys.executable).resolve().parent
    # Installing over a portable copy must not make its data disappear.
    installed = (portable / UNINSTALLER).exists() and not (portable / "state").is_dir()
    if not installed and _is_writable(portable):
        return portable
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / APP_NAME


RESOURCE_ROOT = resource_root()
DATA_ROOT = data_root()
