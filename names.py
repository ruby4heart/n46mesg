"""Finds a member although the name is typed the Chinese way.

The names are written with Japanese characters such as 齋藤 or 遠藤, for which
a Chinese keyboard offers 斋藤 and 远藤.  ui/kanji.json is also read by the page.
"""

from __future__ import annotations

import json
from functools import lru_cache

from app_paths import RESOURCE_ROOT


@lru_cache(maxsize=1)
def _simplified() -> dict[int, str]:
    text = (RESOURCE_ROOT / "ui" / "kanji.json").read_text(encoding="utf-8")
    return str.maketrans(json.loads(text))


def plain_name(name: str) -> str:
    """The same for every way to write a name: no spaces, simplified, lower case."""
    return "".join(name.split()).casefold().translate(_simplified())
