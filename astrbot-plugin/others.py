"""Blogs that are neither in the copy nor in the feeds, and translations made because somebody asked.

What was read on the official sites is kept for the next time, up to a limit.
"""

import bz2
import json
import os
import threading
from pathlib import Path

from .answering.feeds import text_version
from .answering.official import OldBlogs
from .answering.people import service_of_member
from .answering.sites import kind_of
from .reading import Reader, day, newest_first, translated

MOST_BLOGS = 1500
MOST_TRANSLATIONS = 500


class Others:
    def __init__(self, path: Path, known, reader: Reader):
        self.path = path
        self.known = known  # under which names the copy has the articles of some days
        self.reader = reader  # which knows the service that translates
        self.blogs: dict[str, dict[str, dict]] = {}  # by source and name
        self.translations: dict[str, dict] = {}
        self.sites = OldBlogs(self._keep)
        self.lock = threading.RLock()

    def load(self) -> None:
        try:
            state = json.loads(bz2.decompress(self.path.read_bytes()))
            self.blogs, self.translations = state["blogs"], state["translations"]
        except (OSError, ValueError, KeyError, TypeError, EOFError):
            pass

    def _save(self) -> None:
        state = {"blogs": self.blogs, "translations": self.translations}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        part.write_bytes(bz2.compress(json.dumps(state, ensure_ascii=False).encode()))
        os.replace(part, self.path)

    def forget(self) -> None:
        with self.lock:
            self.blogs, self.translations = {}, {}
            self.path.unlink(missing_ok=True)

    # -- blogs of the official sites ---------------------------------------------

    def _keep(self, service: str, entries: list[dict]) -> None:
        source = f"{service}:blog"
        with self.lock:
            before = self.blogs.get(source) or {}
            # Behind what the copy and the feeds have of the same moment.
            new = {name: row | {"number": -1} for name, row in Reader.merged(source, {}, entries).items()}
            self.blogs = self.blogs | {source: {name: row for name, row in before.items() if name not in new} | new}

    def _tidy(self) -> None:
        """Without what the copy has as well, and the last ones that were looked up if there are too many."""
        with self.lock:
            for source, rows in self.blogs.items():
                if not rows:
                    continue
                newest = newest_first(rows)
                known = self.known(source, day(newest[-1]), day(newest[0]))
                left = [(name, row) for name, row in rows.items() if name not in known]
                self.blogs = self.blogs | {source: dict(left[-MOST_BLOGS:])}
            self.translations = dict(list(self.translations.items())[-MOST_TRANSLATIONS:])
            self._save()

    def rows(self, source: str) -> list[dict]:
        return newest_first(self.blogs.get(source) or {})

    def look_up(self, names, first: str = "", last: str = "", *, order: str = "", count: int = 0, seconds: float = 22) -> str:
        names = list(names)
        members = [(service, name) for name in names if (service := service_of_member(name))]
        if names and not members:
            return ""
        try:
            return self.sites.look_up(members, first, last, order=order, count=count, seconds=seconds)
        finally:
            self._tidy()

    # -- translations --------------------------------------------------------------

    def of(self, row: dict) -> dict:
        """The translation of an article that came without one."""
        found = self.translations.get(row["id"])
        return found if found and not row["translation"] and found["of"] == text_version(row["body"]) else {}

    def translates(self, source: str, row: dict) -> bool:
        return kind_of(source) == "blog" and bool(self.reader.service())

    def translate(self, source: str, row: dict) -> None:
        answer = translated(row, self.reader.service())
        with self.lock:
            self.translations = {name: value for name, value in self.translations.items() if name != row["id"]} | {row["id"]: answer}
            self._save()
