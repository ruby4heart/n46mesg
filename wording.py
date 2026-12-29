"""How the user wants certain words translated, such as nicknames and what fans say.

And which names the program knows, so that they are not translated at all.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable

from answering.translating import Wording, word_rule
from app_paths import DATA_ROOT
from nogizaka_downloader import DownloadError, atomic_write_json

MOST = 300
LONGEST = 60
MOST_NAMES = 600  # they also go to a plugin that translates
NAMES_SECONDS = 10 * 60


class WordBook:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.Lock()

    def words(self) -> dict[str, str]:
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(saved, dict):
            return {}
        return {str(ja): str(zh) for ja, zh in saved.items() if str(ja).strip() and str(zh).strip()}

    def change(self, body: dict[str, Any]) -> dict[str, str]:
        """Add or replace one word, or take one out again."""
        ja, zh = (" ".join(str(body.get(name) or "").split()) for name in ("ja", "zh"))
        if not ja:
            raise DownloadError("请先填写日文")
        if max(len(ja), len(zh)) > LONGEST:
            raise DownloadError(f"一条最多 {LONGEST} 个字，太长的句子不用放进来")
        with self.lock:
            words = self.words()
            if body.get("remove") is True:
                words.pop(ja, None)
            elif not zh:
                raise DownloadError("请填写要译成什么")
            elif ja not in words and len(words) >= MOST:
                raise DownloadError(f"最多 {MOST} 条，请先删掉几条用不到的")
            else:
                words = {ja: zh} | {old: text for old, text in words.items() if old != ja}
            atomic_write_json(self.path, words)
        return words

    def rule(self, text: str, *, into_japanese: bool = False) -> str:
        """What the translator is told, only as far as it has to do with this text."""
        pairs = {zh: ja for ja, zh in self.words().items()} if into_japanese else self.words()
        return word_rule(pairs, text)


class KnownNames:
    """Members, and programmes and titles from what the official sites have announced."""

    def __init__(self) -> None:
        self.sources: list[Callable[[], Iterable[str]]] = []  # the most important first
        self.lock = threading.Lock()
        self.found: tuple[str, ...] = ()
        self.until = 0.0

    def all(self) -> tuple[str, ...]:
        with self.lock:
            if time.monotonic() >= self.until:
                names: dict[str, None] = {}
                for source in self.sources:
                    try:
                        names |= dict.fromkeys(source())
                    except (OSError, ValueError, KeyError, DownloadError) as exc:
                        print(f"有些名字没有读到：{exc}")
                self.found, self.until = tuple(list(names)[:MOST_NAMES]), time.monotonic() + NAMES_SECONDS
            return self.found


BOOK = WordBook(DATA_ROOT / "state" / "wording.json")
NAMES = KnownNames()
RULES = Wording(BOOK.words, NAMES.all)
