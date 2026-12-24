"""Locations of read-only program files and of the user's own data."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


APP_NAME = "sakamichimsg"
# Lies in the usual folder and says where the data is instead; written by moving.py.
PLACE_FILE = "location.json"
DEFAULT_PORT = 5173


def resource_root() -> Path:
    """Directory holding index.html, blog-studio/ and assets/."""
    bundled = getattr(sys, "_MEIPASS", "")
    return Path(bundled).resolve() if bundled else Path(__file__).resolve().parent


def usual_root() -> Path:
    """Where the data is unless the user has chosen another folder.

    One place for every copy of the program, wherever it was unpacked.  Up to
    version 1.12.1 the portable one kept its data beside the executable, so
    that each new folder started empty; old_data.py finds what is there.
    """
    override = os.environ.get("SAKAMICHIMSG_HOME", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parent
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / APP_NAME


def data_root() -> Path:
    """Directory holding config.local.json, state/ and downloads/."""
    usual = usual_root()
    try:
        chosen = json.loads((usual / PLACE_FILE).read_text(encoding="utf-8")).get("folder")
    except (OSError, ValueError, AttributeError):
        return usual
    return Path(chosen) if isinstance(chosen, str) and Path(chosen).is_absolute() else usual


def program_folder() -> Path:
    """Where the program itself is, and where earlier versions kept their data."""
    return Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent


RESOURCE_ROOT = resource_root()
DATA_ROOT = data_root()
