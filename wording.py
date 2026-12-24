"""How the user wants certain words translated, such as nicknames and what fans say."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from app_paths import DATA_ROOT
from nogizaka_downloader import DownloadError, atomic_write_json

MOST = 300
LONGEST = 60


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
        found = {word: meaning for word, meaning in pairs.items() if word in text}
        if not found:
            return ""
        return (
            "下面这些词语固定这样翻译，比其他规则优先："
            + "；".join(f"「{word}」→「{meaning}」" for word, meaning in found.items()) + "。"
        )


BOOK = WordBook(DATA_ROOT / "state" / "wording.json")
