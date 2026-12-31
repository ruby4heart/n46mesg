"""Blogs and official news of both groups: what is known, read, kept and announced.

A background thread reads the feeds.  Everything they contain can be read right
away.  What is new is also translated, kept with its pictures and announced, as
far as the user wants that for the source it comes from.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
import tempfile
import threading
import time
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import quote

import wording
from app_paths import RESOURCE_ROOT
from blog_archive import FIRST, BlogArchive, OlderBlogs
from answering.feeds import BlogRssError, entry_text, fetch_feed, text_version
from answering.official import OldBlogs
from answering.pairing import composed, is_picture, lines_of, matched, pieces
from answering.people import called, service_of_member
from blog_rss import (
    BlogDeliveryUncertainError,
    BlogImageRenderer,
    BlogSettings,
    BlogTranslationSettings,
    BlogTranslator,
    fetch_remote_image,
    member_look,
    roman_name,
)
from history import japan_day
from mentioned_dates import find_dates
from answering.basics import picture_suffix, plain_name
from nogizaka_downloader import format_timestamp, parse_timestamp
from organizer import shrink
from official_schedule import OfficialSchedule
from portraits import Portraits, fetch
from answering.sites import (
    CATEGORY_NAMES,
    SERVICES,
    SOURCES,
    article_key,
    kind_of,
    member_number,
    members,
    news_category,
    service_of,
    source_name,
    source_of,
    utc_moment,
)


UTC = timezone.utc
REPORT_SERVICE = "blog"
# An article that turns up later than this is an old one that was edited or moved.
LATE_DAYS = 3
MOST_GIVEN = 100
MOST_LETTERS = 5000  # that the user writes for one line
FRESH_DAYS = 2  # unread when a source is read for the first time
PAGE_SIZE = 40
THUMB_EDGE = 300
ORIGINALS = ".originals"  # lies beside pictures that were kept as they are
MAX_THUMBS = 1500
SEEN_BYTES = 60_000_000
RETRY_SECONDS = (60, 300, 900, 1800, 3600, 21600)

TABLES = """
CREATE TABLE IF NOT EXISTS blog_entries (
    entry_id TEXT PRIMARY KEY,
    feed_url TEXT NOT NULL,
    member_name TEXT NOT NULL,
    title TEXT NOT NULL,
    link TEXT NOT NULL,
    published TEXT NOT NULL,
    entry_json TEXT NOT NULL,
    translation_json TEXT NOT NULL DEFAULT '{}',
    page_paths_json TEXT NOT NULL DEFAULT '[]',
    archive_directory TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_retry_at REAL,
    last_error TEXT NOT NULL DEFAULT '',
    first_seen_at REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    sent_at REAL
);
CREATE TABLE IF NOT EXISTS blog_deliveries (
    entry_id TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL,
    PRIMARY KEY (entry_id, chat_id)
);
CREATE TABLE IF NOT EXISTS blog_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
# Added in 1.6, when news and the second group joined.
NEW_COLUMNS = {
    "source": "TEXT NOT NULL DEFAULT ''",
    "article_key": "TEXT NOT NULL DEFAULT ''",
    "published_at": "TEXT NOT NULL DEFAULT ''",
    "category": "TEXT NOT NULL DEFAULT ''",
    "search": "TEXT NOT NULL DEFAULT ''",
    "dates_json": "TEXT NOT NULL DEFAULT '[]'",
    "read_at": "REAL",
    "favorite_at": "REAL",
    "announced_at": "REAL",
}
INDEXES = """
CREATE INDEX IF NOT EXISTS entries_by_date ON blog_entries (source, published_at);
CREATE INDEX IF NOT EXISTS entries_by_key ON blog_entries (article_key);
"""


def _json(text: Any, kind: type) -> Any:
    try:
        value = json.loads(str(text or ""))
    except ValueError:
        return kind()
    return value if isinstance(value, kind) else kind()


def _translation(row: Any) -> dict[str, Any]:
    return wording.good_translation(_json(row["translation_json"], dict))


def _lines(entry: dict[str, Any], translation: dict[str, Any]) -> tuple[str, ...]:
    """The translation of every line of the article."""
    text = entry_text(entry)
    lines = translation.get("lines")
    if isinstance(lines, list) and len(lines) == len(lines_of(text)) and not _outdated(entry, translation):
        return tuple(map(str, lines))
    return matched(text, str(translation.get("bodyZh") or ""))


def article_rows(entry: dict[str, Any], translation: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The article as it is shown: line by line with the translation, and the pictures between them.

    "gap" says how many lines are empty before it.
    """
    lines, spaces = iter(_lines(entry, translation or {})), _spaces(entry)
    paragraphs = [found for part in re.split(r"\n{2,}", entry_text(entry).replace("\r", "")) if (found := pieces(part))]
    rows: list[dict[str, Any]] = []
    for place, paragraph in enumerate(paragraphs):
        gap = spaces[place] if len(spaces) == len(paragraphs) else 1
        for piece in paragraph:
            what = {"photo": int(piece[7:-1])} if is_picture(piece) else {"ja": piece, "zh": next(lines, "")}
            rows.append(what | {"gap": gap if rows else 0})
            gap = 0
    return rows


def _covered_key(source: str, name: str) -> str:
    return f"covered:{source}:{plain_name(name)}" if name else f"covered:{source}"


def _spaces(entry: dict[str, Any]) -> list[int]:
    """How many empty lines come before each paragraph and picture of entry_text()."""
    blocks = entry.get("contentBlocks") or []
    return [block["gap"] for block in blocks] if all("gap" in block for block in blocks) else []


def _search_text(source: str, entry: dict[str, Any], translation: dict[str, Any]) -> str:
    """Everything the user may look for, as plain_name() writes it."""
    parts = (
        entry.get("member") if kind_of(source) == "blog" else "", entry.get("title"), translation.get("titleZh"),
        entry.get("contentText"), translation.get("bodyZh"),
    )
    return "\n".join(plain_name(str(part)) for part in parts if part)


class ArticleStore:
    """All articles, in the database that first held the blogs of one group."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()
        self._ensure_schema()

    def _connect(self) -> closing[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        return closing(connection)

    def _ensure_schema(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock, self._connect() as db, db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(TABLES)
            existing = {row["name"] for row in db.execute("PRAGMA table_info(blog_entries)")}
            for name, definition in NEW_COLUMNS.items():
                if name not in existing:
                    db.execute(f"ALTER TABLE blog_entries ADD COLUMN {name} {definition}")
            db.executescript(INDEXES)
            if "source" not in existing:
                self._adopt_old_rows(db)
            db.execute(
                "UPDATE blog_entries SET status='failed', next_retry_at=0,"
                " last_error='上次处理意外中断' WHERE status='processing'"
            )

    def _adopt_old_rows(self, db: sqlite3.Connection) -> None:
        now = time.time()
        for row in db.execute("SELECT * FROM blog_entries").fetchall():
            entry, translation = _json(row["entry_json"], dict), _translation(row)
            db.execute(
                "UPDATE blog_entries SET source=?, article_key=?, published_at=?, search=?,"
                " read_at=?, announced_at=? WHERE entry_id=?",
                (
                    source_of(row["feed_url"]),
                    article_key(row["link"], str(entry.get("guid") or "")),
                    utc_moment(row["published"]),
                    _search_text(source_of(row["feed_url"]), entry, translation),
                    now, now, row["entry_id"],
                ),
            )
        if db.execute("SELECT 1 FROM blog_metadata WHERE key='feed_initialized' AND value='1'").fetchone():
            db.execute(
                "INSERT OR REPLACE INTO blog_metadata VALUES (?, ?)", (f"checked:{SOURCES[0]}", str(now))
            )

    # -- from the feeds ----------------------------------------------------

    def last_checked(self, source: str) -> float:
        """When this source was read for the last time, 0 if never."""
        with self.lock, self._connect() as db:
            row = db.execute("SELECT value FROM blog_metadata WHERE key=?", (f"checked:{source}",)).fetchone()
        return float(row["value"]) if row else 0.0

    def set_checked(self, source: str, moment: float) -> None:
        with self.lock, self._connect() as db, db:
            db.execute("INSERT OR REPLACE INTO blog_metadata VALUES (?, ?)", (f"checked:{source}", str(moment)))

    def covered(self, source: str, name: str = "") -> list[tuple[str, str]]:
        """The times for which every blog is here, of one member or of everybody."""
        with self.lock, self._connect() as db:
            row = db.execute("SELECT value FROM blog_metadata WHERE key=?", (_covered_key(source, name),)).fetchone()
        return [(str(first), str(last)) for first, last in _json(row["value"], list)] if row else []

    def cover(self, source: str, name: str, first: str, last: str) -> None:
        with self.lock:
            spans: list[tuple[str, str]] = []
            for start, end in sorted([*self.covered(source, name), (first, last)]):
                if spans and start[:16] <= spans[-1][1][:16]:
                    spans[-1] = (spans[-1][0], max(spans[-1][1], end))
                else:
                    spans.append((start, end))
            with self._connect() as db, db:
                db.execute(
                    "INSERT OR REPLACE INTO blog_metadata VALUES (?, ?)", (_covered_key(source, name), json.dumps(spans[-20:]))
                )

    def count(self, source: str, name: str, since: str) -> int:
        """How many blogs there are from that moment on."""
        names = [known for known, _ in self.authors(source) if plain_name(known) == plain_name(name)] if name else []
        if name and not names:
            return 0
        where = f" AND member_name IN ({', '.join('?' * len(names))})" if name else ""
        with self.lock, self._connect() as db:
            return db.execute(
                f"SELECT COUNT(*) FROM blog_entries WHERE source=? AND published_at >= ?{where}", (source, since, *names)
            ).fetchone()[0]

    def latest(self, source: str) -> str:
        """When the last of the articles here was written."""
        with self.lock, self._connect() as db:
            return db.execute("SELECT MAX(published_at) FROM blog_entries WHERE source=?", (source,)).fetchone()[0] or ""

    def discover(
        self, entries: Iterable[dict[str, Any]], source: str, last_checked: float = 0.0, *, only_new: bool = False
    ) -> int:
        """Take in the articles of a feed that are not known yet.

        A new one is "pending" if it was published since the last look at this
        source, and else only there to be read.  Gives back how many are new.
        """
        with self.lock, self._connect() as db, db:
            return sum(self._discover(db, entry, source, last_checked, only_new) for entry in entries)

    @staticmethod
    def _discover(
        db: sqlite3.Connection, entry: dict[str, Any], source: str, last_checked: float, only_new: bool
    ) -> bool:
        now = time.time()
        entry_id, key = str(entry["id"]), str(entry.get("key") or entry["id"])
        published = str(entry.get("publishedAt") or "") or format_timestamp(datetime.now(UTC))
        payload = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
        title = str(entry.get("title") or "")
        dates, category = [], ""
        if kind_of(source) == "news":
            dates = find_dates(f"{title}\n{entry.get('contentText') or ''}", japan_day(published))
            category = news_category(title, str(entry.get("category") or ""))
        row = db.execute(
            "SELECT entry_id, entry_json, translation_json FROM blog_entries"
            " WHERE article_key=? OR entry_id=?", (key, entry_id)
        ).fetchone()
        if row:
            known = _json(row["entry_json"], dict)
            if only_new and entry_text(known):
                return False
            # A server that cannot read the article itself only sends the title.
            if entry_text(entry) and any(
                of(entry) != of(known) for of in (entry_text, _spaces, lambda one: one.get("title"))
            ):
                entry = entry | {"id": row["entry_id"]}
                translation = _translation(row)
                if translation.get("of") == _version(known) and _letters(entry) == _letters(known):
                    translation["of"] = _version(entry)  # nothing to translate again
                db.execute(
                    "UPDATE blog_entries SET last_seen_at=?, entry_json=?, translation_json=?, title=?, search=?,"
                    " category=?, dates_json=? WHERE entry_id=?",
                    (
                        now, json.dumps(entry, ensure_ascii=False, separators=(",", ":")),
                        json.dumps(translation, ensure_ascii=False), title, _search_text(source, entry, translation),
                        category, json.dumps(dates, ensure_ascii=False), row["entry_id"],
                    ),
                )
            return False
        age = now - parse_timestamp(published).timestamp()
        fresh = bool(last_checked) and now - last_checked + LATE_DAYS * 86400 > age
        status = "pending" if fresh else "baseline"
        db.execute(
            "INSERT INTO blog_entries (entry_id, feed_url, member_name, title, link, published,"
            " entry_json, status, first_seen_at, last_seen_at, source, article_key, published_at,"
            " category, search, dates_json, read_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                entry_id, str(entry.get("sourceUrl") or ""),
                str(entry.get("member") or "") if kind_of(source) == "blog" else SERVICES[service_of(source)],
                title, str(entry.get("link") or ""), str(entry.get("published") or ""),
                payload, status, now, now, source, key, published, category,
                _search_text(source, entry, {}), json.dumps(dates, ensure_ascii=False),
                None if fresh or age < FRESH_DAYS * 86400 else now,
            ),
        )
        return True

    def claim_due(self, limit: int = 10) -> list[dict[str, Any]]:
        """Articles to work on now, the oldest first."""
        with self.lock, self._connect() as db, db:
            rows = db.execute(
                "SELECT * FROM blog_entries WHERE status IN ('pending','failed')"
                " AND (next_retry_at IS NULL OR next_retry_at <= ?) AND attempts < 6"
                " ORDER BY published_at, rowid LIMIT ?", (time.time(), limit),
            ).fetchall()
            db.executemany(
                "UPDATE blog_entries SET status='processing', attempts=attempts+1 WHERE entry_id=?",
                [(row["entry_id"],) for row in rows],
            )
        return [
            dict(row) | {
                "attempts": row["attempts"] + 1,
                "entry": _json(row["entry_json"], dict),
                "translation": _translation(row),
            }
            for row in rows
        ]

    def set_translation(self, entry_id: str, translation: dict[str, Any]) -> None:
        with self.lock, self._connect() as db, db:
            row = db.execute("SELECT source, entry_json FROM blog_entries WHERE entry_id=?", (entry_id,)).fetchone()
            if row:
                db.execute(
                    "UPDATE blog_entries SET translation_json=?, search=? WHERE entry_id=?",
                    (
                        json.dumps(translation, ensure_ascii=False),
                        _search_text(row["source"], _json(row["entry_json"], dict), translation), entry_id,
                    ),
                )

    def set_archive(self, entry_id: str, directory: Path) -> None:
        self._change(entry_id, archive_directory=str(directory))

    def set_pages(self, entry_id: str, pages: list[Path]) -> None:
        self._change(entry_id, page_paths_json=json.dumps([str(path) for path in pages], ensure_ascii=False))

    def _change(self, entry_id: str, **values: Any) -> None:
        with self.lock, self._connect() as db, db:
            db.execute(
                f"UPDATE blog_entries SET {', '.join(f'{name}=?' for name in values)} WHERE entry_id=?",
                (*values.values(), entry_id),
            )

    def announced(self, entry_id: str) -> None:
        self._change(entry_id, announced_at=time.time())

    def finished(self, entry_id: str, *, sent: bool) -> None:
        now = {"sent_at": time.time()} if sent else {}
        self._change(entry_id, status="sent" if sent else "archived", next_retry_at=None, last_error="", **now)

    def failed(self, entry_id: str, error: str, attempts: int, *, uncertain: bool = False) -> None:
        delay = RETRY_SECONDS[min(max(attempts - 1, 0), len(RETRY_SECONDS) - 1)]
        self._change(
            entry_id, status="uncertain" if uncertain else "failed",
            next_retry_at=None if uncertain else time.time() + delay, last_error=error[:2000],
        )

    # -- deliveries to Telegram --------------------------------------------

    def delivery_status(self, entry_id: str, chat_id: str) -> str:
        with self.lock, self._connect() as db:
            row = db.execute(
                "SELECT status FROM blog_deliveries WHERE entry_id=? AND chat_id=?", (entry_id, chat_id)
            ).fetchone()
        return str(row["status"]) if row else "pending"

    def mark_delivery(self, entry_id: str, chat_id: str, status: str, error: str = "") -> None:
        with self.lock, self._connect() as db, db:
            db.execute(
                "INSERT INTO blog_deliveries VALUES (?, ?, ?, 1, ?, ?)"
                " ON CONFLICT(entry_id, chat_id) DO UPDATE SET status=excluded.status,"
                " attempts=blog_deliveries.attempts+1, last_error=excluded.last_error,"
                " updated_at=excluded.updated_at",
                (entry_id, chat_id, status, error[:1000], time.time()),
            )

    def retry(self, entry_id: str, *, force_uncertain: bool = False) -> None:
        with self.lock, self._connect() as db, db:
            row = db.execute("SELECT status FROM blog_entries WHERE entry_id=?", (entry_id,)).fetchone()
            if not row:
                raise BlogRssError("找不到这篇记录")
            if row["status"] == "uncertain" and not force_uncertain:
                raise BlogRssError("Telegram 接收状态不明，确认频道未收到后才能强制重试")
            db.execute(
                "UPDATE blog_entries SET status='pending', attempts=0, next_retry_at=0, last_error=''"
                " WHERE entry_id=?", (entry_id,),
            )
            if force_uncertain:
                db.execute(
                    "UPDATE blog_deliveries SET status='pending', last_error=''"
                    " WHERE entry_id=? AND status='uncertain'", (entry_id,),
                )

    def records(self, limit: int = 30) -> list[dict[str, Any]]:
        """What the background did last, for the settings page."""
        with self.lock, self._connect() as db:
            rows = db.execute(
                "SELECT entry_id, source, member_name, title, link, published, status, attempts, last_error,"
                " page_paths_json, first_seen_at, sent_at FROM blog_entries WHERE status != 'baseline'"
                " ORDER BY first_seen_at DESC LIMIT ?", (limit,),
            ).fetchall()
        records = []
        for row in rows:
            record = dict(row)
            record["page_count"] = len(_json(record.pop("page_paths_json"), list))
            for name in ("first_seen_at", "sent_at"):
                record[name] = datetime.fromtimestamp(row[name], UTC).isoformat() if row[name] else ""
            records.append(record)
        return records

    def stats(self) -> dict[str, int]:
        with self.lock, self._connect() as db:
            counts = dict(db.execute("SELECT status, COUNT(*) FROM blog_entries GROUP BY status").fetchall())
        active = sum(counts.get(name, 0) for name in ("pending", "processing", "failed", "uncertain"))
        return counts | {"total": sum(counts.values()), "active": active}

    # -- for the reader ----------------------------------------------------

    def get(self, entry_id: str) -> dict[str, Any]:
        with self.lock, self._connect() as db:
            row = db.execute("SELECT * FROM blog_entries WHERE entry_id=?", (entry_id,)).fetchone()
        if row is None:
            raise BlogRssError("找不到这篇文章")
        return dict(row)

    def headlines(self, most: int = 300) -> list[str]:
        """Of the official news, the newest first."""
        with self.lock, self._connect() as db:
            return [row["title"] for row in db.execute(
                "SELECT title FROM blog_entries WHERE source LIKE '%news' ORDER BY published_at DESC LIMIT ?", (most,)
            )]

    def ids_of(self, keys: list[str]) -> list[str]:
        with self.lock, self._connect() as db:
            known = dict(db.execute("SELECT article_key, entry_id FROM blog_entries").fetchall())
        return [known[key] for key in keys if key in known]

    def select(
        self, where: list[str], values: list[Any], *, limit: int = PAGE_SIZE, before: str = "", order: str = ""
    ) -> list[dict[str, Any]]:
        """The newest articles that fit; "before" continues a list where it ended.

        The first ones instead if the order is "oldest", or "any".
        """
        way = {"oldest": "published_at, rowid", "any": "RANDOM()"}.get(order, "published_at DESC, rowid DESC")
        if before:
            moment, _, position = before.partition("|")
            where = [*where, "(published_at < ? OR (published_at = ? AND rowid < ?))"]
            values = [*values, moment, moment, int(position or 0)]
        with self.lock, self._connect() as db:
            rows = db.execute(
                f"SELECT rowid AS position, * FROM blog_entries WHERE {' AND '.join(where) or '1'}"
                f" ORDER BY {way} LIMIT ?", (*values, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def neighbours(self, row: dict[str, Any]) -> dict[str, dict[str, Any] | None]:
        found = {}
        for name, sign, order in (("newer", ">", "ASC"), ("older", "<", "DESC")):
            with self.lock, self._connect() as db:
                other = db.execute(
                    f"SELECT * FROM blog_entries WHERE source=? AND member_name=? AND (published_at, rowid) {sign}"
                    f" (?, (SELECT rowid FROM blog_entries WHERE entry_id=?))"
                    f" ORDER BY published_at {order}, rowid {order} LIMIT 1",
                    (row["source"], row["member_name"], row["published_at"], row["entry_id"]),
                ).fetchone()
            found[name] = dict(other) if other else None
        return found

    def authors(self, source: str) -> list[tuple[str, int]]:
        with self.lock, self._connect() as db:
            return [
                (row[0], row[1]) for row in db.execute(
                    "SELECT member_name, COUNT(*) FROM blog_entries WHERE source=? AND member_name != ''"
                    " GROUP BY member_name ORDER BY 2 DESC, 1", (source,),
                )
            ]

    def of_members(self, source: str, names: Iterable[str], first: str = "", last: str = "9999") -> list[dict[str, Any]]:
        """All articles of some members from these days in Japan, the earliest first."""
        wanted = {plain_name(name) for name in names}
        written = [name for name, _ in self.authors(source) if plain_name(name) in wanted]
        rows = self.select(
            ["source=?", f"member_name IN ({', '.join('?' * len(written))})"], [source, *written], limit=-1, order="oldest"
        )
        return [row for row in rows if first <= japan_day(row["published_at"]) <= last]

    def unread(self) -> dict[str, int]:
        with self.lock, self._connect() as db:
            rows = db.execute(
                "SELECT source, COUNT(*) FROM blog_entries WHERE read_at IS NULL GROUP BY source"
            ).fetchall()
        return {source: 0 for source in SOURCES} | dict(rows)

    def mark_read(self, entry_id: str = "", source: str = "") -> None:
        """One article, or everything of a source."""
        name, value = ("entry_id", entry_id) if entry_id else ("source", source)
        with self.lock, self._connect() as db, db:
            db.execute(
                f"UPDATE blog_entries SET read_at=? WHERE read_at IS NULL AND {name}=?", (time.time(), value)
            )

    def mark_unread(self, entry_id: str) -> None:
        self._change(entry_id, read_at=None)

    def set_favorite(self, entry_id: str, favorite: bool) -> None:
        self._change(entry_id, favorite_at=time.time() if favorite else None)

    def goodbyes(self, service: str) -> list[dict[str, Any]]:
        """News that may be about a member who is leaving."""
        since = f"{datetime.now(UTC) - timedelta(days=400):%Y-%m-%d}"
        titles = " OR ".join(f"title LIKE '%{word}%'" for word in ("卒業", "クローズ", "終了", "辞退", "解除"))
        rows = self.select(["source=?", "published_at >= ?", f"({titles})"], [f"{service}:news", since], limit=300)
        return [
            {"entry_id": row["entry_id"], "title": row["title"], "published_at": row["published_at"],
             "text": str(_json(row["entry_json"], dict).get("contentText") or "")} for row in rows
        ]

    def linking_to(self, site: str, days: int) -> list[tuple[str, str]]:
        """The group and the content of news with a link to a site, the latest first."""
        since = f"{datetime.now(UTC) - timedelta(days=days):%Y-%m-%d}"
        rows = self.select(["source LIKE '%:news'", "published_at >= ?", "entry_json LIKE ?"], [since, f"%{site}/%"], limit=200)
        return [(row["source"].partition(":")[0], row["entry_json"]) for row in rows]

    def with_dates(self, service: str, first_day: str) -> list[dict[str, Any]]:
        """News that talks about a day from this one on."""
        since = f"{datetime.fromisoformat(first_day) - timedelta(days=200):%Y-%m-%d}"
        rows = self.select(
            ["source=?", "dates_json != '[]'", "published_at >= ?"], [f"{service}:news", since], limit=1000
        )
        return [row for row in rows if any(item["day"] >= first_day for item in _json(row["dates_json"], list))]


class ArticleManager:
    """Reads the feeds in the background and answers the questions of the pages."""

    def __init__(
        self,
        root: Path,
        config_provider: Callable[[], dict[str, Any]],
        target_provider: Callable[[], list[str]],
        sender: Callable[[dict[str, Any], list[Path], str], int],
        notification: Callable[[str], None],
        report_store: Any | None = None,
        feed_fetcher: Callable[..., dict[str, Any] | None] = fetch_feed,
        picture_fetcher: Callable[[str], tuple[bytes, str]] = fetch_remote_image,
        translator_factory: Callable[[BlogTranslationSettings], BlogTranslator] = BlogTranslator,
        renderer_factory: Callable[[Path, BlogSettings], BlogImageRenderer] = BlogImageRenderer,
        portraits: Portraits | None = None, schedule: OfficialSchedule | None = None,
        page_fetcher: Callable[..., Any] = fetch,
    ) -> None:
        self.root = root
        self.config_provider = config_provider
        self.target_provider = target_provider
        self.sender = sender
        self.notification = notification
        self.report_store = report_store
        self.feed_fetcher = feed_fetcher
        self.picture_fetcher = picture_fetcher
        self.translator_factory = translator_factory
        self.renderer_factory = renderer_factory
        self.portraits = portraits
        self.official_schedule = schedule
        # Called with the new articles of one check, and for each one for QQ.
        self.new_articles: Callable[[list[dict[str, Any]]], None] | None = None
        self.article_ready: Callable[[dict[str, Any]], None] | None = None
        # Who can translate if no service is set here, for example one in AstrBot.
        self.helper: Callable[[], Callable[[str, str], str] | None] = lambda: None
        self.store = ArticleStore(root / "state" / "blog-rss.sqlite3")
        self.archive_root = root / "downloads" / "blog"
        self.thumb_root = root / "state" / "article-thumbs"
        self.archive = BlogArchive(self, root / "state" / "blog-archive.json", page_fetcher, self.member_number)
        self.older = OlderBlogs(self, page_fetcher, self.member_number)
        self.old_blogs = OldBlogs(
            lambda service, entries: self.store.discover(reversed(entries), f"{service}:blog", only_new=True),
            lambda address: page_fetcher(address)[0].decode("utf-8", "replace"), self.member_number,
        )
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self.run_lock = threading.Lock()
        self.lock = threading.RLock()
        self.busy: dict[str, threading.Lock] = {}
        self.downloads = threading.Semaphore(6)
        self.given: OrderedDict[str, dict[str, str]] = OrderedDict()  # translations made elsewhere
        self.seen_pictures: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
        self.answers: dict[str, dict[str, str]] = {}
        self.thread: threading.Thread | None = None
        self.last_notice = ""
        self.runtime: dict[str, Any] = {
            "cycle_running": False,
            "last_cycle_finished": "",
            "next_cycle": "",
            "last_error": "",
            "sources": {},
        }

    def settings(self) -> BlogSettings:
        return BlogSettings.load(self.config_provider())

    # -- background --------------------------------------------------------

    def start(self) -> None:
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            self.stop_event.clear()
            self.archive.go_on()
            self.thread = threading.Thread(target=self._loop, name="sakamichimsg-articles", daemon=True)
            self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.wake_event.set()
        self.archive.stop()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=15)

    def trigger(self) -> None:
        self.wake_event.set()

    def status(self) -> dict[str, Any]:
        try:
            settings = self.settings().public()
        except BlogRssError as exc:
            settings = {"enabled": False, "error": str(exc)}
        with self.lock:
            runtime = self.runtime | {"sources": dict(self.runtime["sources"])}
        return runtime | {
            "running": bool(self.thread and self.thread.is_alive()),
            "settings": settings,
            "store": self.store.stats(),
            "entries": self.store.records(),
        }

    def _set_runtime(self, **values: Any) -> None:
        with self.lock:
            self.runtime.update(values)

    def _loop(self) -> None:
        while not self.stop_event.is_set():
            interval = 300
            self.wake_event.clear()
            try:
                settings = self.settings()
                interval = settings.poll_interval_seconds
                if settings.enabled:
                    self.check(settings)
                    if self.official_schedule:
                        self.official_schedule.keep_all()
                    if self.portraits:
                        self.portraits.keep_all(self.stop_event.is_set)
            except Exception as exc:  # the thread has to survive whatever happens
                self._set_runtime(last_error=str(exc)[:1000])
                self._notify_once(f"博客和新闻的后台出错了：{exc}")
            self._set_runtime(next_cycle=(datetime.now(UTC) + timedelta(seconds=interval)).isoformat())
            self.wake_event.wait(interval)
        self._set_runtime(next_cycle="")

    def _notify_once(self, message: str) -> None:
        if message == self.last_notice:
            return
        self.last_notice = message
        try:
            self.notification(message)
        except Exception:
            pass

    def check(self, settings: BlogSettings) -> None:
        """Read every feed once and work on what is new."""
        if not self.run_lock.acquire(blocking=False):
            return
        self._set_runtime(cycle_running=True)
        try:
            errors = {}
            before = {source: self.store.last_checked(source) for source in SOURCES}

            def read(feed: tuple[str, str]) -> None:
                source, url = feed
                try:
                    if not self.stop_event.is_set():
                        self._read(source, url, before[source])
                except BlogRssError as exc:
                    errors[source] = str(exc)
                    self._note(source, error=str(exc))

            # The server asks the official site first, which can take a while.
            with ThreadPoolExecutor(len(SOURCES)) as pool:
                list(pool.map(read, settings.feeds()))
            if self.stop_event.is_set():
                return
            self._set_runtime(last_error="；".join(dict.fromkeys(errors.values())))
            self._work(settings)
        finally:
            self._set_runtime(cycle_running=False, last_cycle_finished=datetime.now(UTC).isoformat())
            self.run_lock.release()

    def _read(self, source: str, url: str, last_checked: float) -> None:
        started = time.time()
        feed = self.feed_fetcher(url, own_server=True, seen=self.answers.setdefault(url, {}))
        if feed is not None:
            entries = feed["entries"]
            # From the last to the first, so that a later row is a newer article.
            self.store.discover(reversed(entries), source, last_checked)
            self._note(source, error="", count=len(entries))
            days = [entry["publishedAt"] for entry in entries if entry.get("publishedAt")]
            if days and kind_of(source) == "blog":
                self.older.fill(source, min(days), format_timestamp(datetime.fromtimestamp(started, UTC)))
        else:
            self._note(source, error="")
        # Written down once in a while is enough to know where to go on.
        if started - self.store.last_checked(source) > 3600:
            self.store.set_checked(source, started)

    def member_number(self, service: str, name: str) -> str:
        """The number of a member on the official site; who is new is only in the list there."""
        return member_number(service, name) or (self.portraits.number(service, name) if self.portraits else "")

    def _note(self, source: str, **values: Any) -> None:
        with self.lock:
            known = self.runtime["sources"].get(source, {})
            self.runtime["sources"] = self.runtime["sources"] | {
                source: known | values | {"checked_at": datetime.now(UTC).isoformat()}
            }

    def _work(self, settings: BlogSettings) -> None:
        fresh: list[dict[str, Any]] = []
        try:
            while records := self.store.claim_due():
                for record in records:
                    if self.stop_event.is_set():
                        self.store.retry(record["entry_id"], force_uncertain=True)
                        continue
                    self._process(record, settings, fresh)
        finally:
            if fresh and self.new_articles:
                self.new_articles(fresh)

    def _process(self, record: dict[str, Any], settings: BlogSettings, fresh: list[dict[str, Any]]) -> None:
        entry_id, attempts, source = record["entry_id"], record["attempts"], record["source"]
        entry, translation = record["entry"], record["translation"]
        flags = settings.sources[source]
        problem: Exception | None = None
        try:
            if flags["translate"] and (settings.translation.api_key or self.helper()) and not translation.get("bodyZh"):
                try:
                    translation = self._translate(entry_id, entry, settings)
                except BlogRssError as exc:
                    problem = exc  # it can still be announced in Japanese
            kept = {}
            if settings.pictures != "online":
                kept = self._keep(entry_id, entry, translation, settings.pictures)
            if not record["announced_at"]:
                self.store.announced(entry_id)
                self._announce(entry_id, flags, fresh)
            if problem:
                raise problem
            pages = self._pages(entry_id, entry, translation, settings) if settings.render_png else []
            if not pages and kind_of(source) == "blog":
                pages = [kept[index] for index in sorted(kept) if kept[index].suffix in {".jpg", ".png"}]
            targets = self.target_provider() if flags["telegram"] else []
            for target in targets:
                self._send(entry | {"translation": translation, "source": source}, pages, target)
            self.store.finished(entry_id, sent=bool(targets))
            if targets:
                self._report("sent", entry, source, len(pages))
        except Exception as exc:
            uncertain = isinstance(exc, BlogDeliveryUncertainError)
            self.store.failed(entry_id, str(exc), attempts, uncertain=uncertain)
            self._report("failed", entry, source)
            if uncertain:
                what = "Telegram 可能已经收到，已停止自动重发"
            elif attempts >= 3:
                what = "连续处理失败"
            else:
                return
            self._notify_once(f"{source_name(source)}：{what}。\n{entry.get('member') or ''} {entry.get('title') or ''}\n{exc}")

    def _announce(self, entry_id: str, flags: dict[str, bool], fresh: list[dict[str, Any]]) -> None:
        article = self.detail(entry_id)
        if flags["notify"]:
            fresh.append(article)
        if flags["qq"] and self.article_ready:
            try:
                self.article_ready(article)
            except Exception as exc:
                print(f"无法把文章交给 QQ：{exc}")

    def _send(self, entry: dict[str, Any], pages: list[Path], target: str) -> None:
        entry_id = str(entry["id"])
        state = self.store.delivery_status(entry_id, target)
        if state == "delivered":
            return
        if state == "uncertain":
            raise BlogDeliveryUncertainError(f"{target}: 上次投递状态不明")
        try:
            self.sender(entry, pages, target)
        except Exception as exc:
            uncertain = isinstance(exc, BlogDeliveryUncertainError)
            self.store.mark_delivery(entry_id, target, "uncertain" if uncertain else "failed", str(exc))
            raise
        self.store.mark_delivery(entry_id, target, "delivered")

    def _report(self, metric: str, entry: dict[str, Any], source: str, page_count: int = 0) -> None:
        if self.report_store is None:
            return
        name = source_name(source) if kind_of(source) == "news" else str(entry.get("member") or source_name(source))

        def number(text: str, below: int) -> int:
            return int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:12], 16) % below + 1

        group, message = number(name, 2_000_000_000), number(str(entry.get("id") or ""), 1_900_000_000)
        try:
            if metric == "failed":
                self.report_store.record_failure(REPORT_SERVICE, group, name, message)
                return
            for index in range(page_count + 1):
                kind = "photo" if index else "text"
                self.report_store.record_message(REPORT_SERVICE, group, name, {"id": message + index, "type": kind})
        except Exception as exc:
            print(f"无法记入日报：{exc}")

    def retry(self, entry_id: str, *, force_uncertain: bool = False) -> dict[str, Any]:
        self.store.retry(entry_id, force_uncertain=force_uncertain)
        self.start()
        self.trigger()
        return self.status()

    # -- translation -------------------------------------------------------

    def take_translations(self, items: Any) -> None:
        """What the plugin in AstrBot has translated while this computer was off.

        It may come before the articles themselves are known here.
        """
        for item in items if isinstance(items, list) else []:
            entry_id = str(item["article"])
            translation = {name: str(item[name]) for name in ("titleZh", "bodyZh", "of")}
            try:
                row = self.store.get(entry_id)
            except BlogRssError:
                self.given[entry_id] = translation
                while len(self.given) > MOST_GIVEN:
                    self.given.popitem(last=False)
                continue
            if not _translation(row).get("bodyZh") and translation["of"] == _version(
                _json(row["entry_json"], dict)
            ):
                self.store.set_translation(entry_id, translation)

    def _translate(self, entry_id: str, entry: dict[str, Any], settings: BlogSettings) -> dict[str, str]:
        translation = self.given.pop(entry_id, {})
        if translation.get("of") != _version(entry):
            ask = None if settings.translation.api_key else self.helper()
            translator = self.translator_factory(settings.translation, *([ask] if ask else []))
            translation = translator.translate_article(entry)
        translation["of"] = _version(entry)
        self.store.set_translation(entry_id, translation)
        return translation

    def translate(self, entry_id: str, again: bool = False) -> None:
        """Because somebody wants to read it now, or does not like how it was put."""
        with self._alone(entry_id):
            row = self.store.get(entry_id)
            entry, translation = _json(row["entry_json"], dict), _translation(row)
            if again or not translation.get("bodyZh") or _outdated(entry, translation):
                self._translate(entry_id, entry, self.settings())

    def edit(self, entry_id: str, words: dict[str, Any] | None) -> None:
        """What the user has written instead of the translation; None brings the automatic one back."""
        with self._alone(entry_id):
            row = self.store.get(entry_id)
            entry, translation = _json(row["entry_json"], dict), _translation(row)
            if words is None:
                self.store.set_translation(entry_id, translation.get("auto") or {})
                return
            text, lines = entry_text(entry), words.get("lines")
            if words.get("of") != _version(entry) or not isinstance(lines, list) or len(lines) != len(lines_of(text)):
                raise BlogRssError("这篇的原文刚刚更新过，请重新打开再改")
            lines = [re.sub(r"\n{2,}", "\n", str(line).replace("\r", "").strip())[:MOST_LETTERS] for line in lines]
            title = " ".join(str(words.get("title") or "").split())[:300]
            if title == str(translation.get("titleZh") or "") and tuple(lines) == _lines(entry, translation):
                return
            auto = translation.get("auto") if translation.get("edited") else {
                name: translation[name] for name in ("titleZh", "bodyZh", "of") if translation.get(name)
            }
            self.store.set_translation(entry_id, {
                "titleZh": title, "bodyZh": composed(text, lines) if any(lines) else "", "of": _version(entry),
                "lines": lines, "edited": int(time.time()), "auto": auto or {},
            })

    def _alone(self, name: str) -> threading.Lock:
        with self.lock:
            return self.busy.setdefault(name, threading.Lock())

    # -- pictures ----------------------------------------------------------

    def _directory(self, entry_id: str, entry: dict[str, Any]) -> Path:
        """Where the article is kept: the day, the member and the article."""
        row = self.store.get(entry_id)
        if row["archive_directory"]:
            return Path(row["archive_directory"])
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", row["member_name"]).strip(" ._")[:80] or "blog"
        day = japan_day(row["published_at"]) or f"{datetime.now():%Y-%m-%d}"
        return self.archive_root / day / name / re.sub(r"[^\w-]", "_", entry_id)[:80]

    @staticmethod
    def _kept(directory: Path) -> dict[int, Path]:
        """The pictures that are on this computer, by their number in the text."""
        found = {}
        for path in sorted((directory / "media").glob("*")):
            if path.stem.isdigit() and path.suffix not in {".img", ".part"}:
                found[int(path.stem) - 1] = path
        return found

    @staticmethod
    def pictures_of(row: dict[str, Any]) -> list[dict[str, Any]]:
        return _json(row["entry_json"], dict).get("images") or []

    def _see(self, url: str) -> tuple[bytes, str]:
        """Pictures just looked at stay in memory for a while."""
        # The list and the article often want the same one at the same time.
        with self._alone(url):
            with self.lock:
                if url in self.seen_pictures:
                    self.seen_pictures.move_to_end(url)
                    return self.seen_pictures[url]
            with self.downloads:
                found = self.picture_fetcher(url)
            with self.lock:
                self.seen_pictures[url] = found
                while sum(len(data) for data, _ in self.seen_pictures.values()) > SEEN_BYTES:
                    self.seen_pictures.popitem(last=False)
        return found

    def release(self) -> None:
        """Forget the pictures held for a window that has been closed."""
        with self.lock:
            self.seen_pictures.clear()

    def _keep(
        self, entry_id: str, entry: dict[str, Any], translation: dict[str, Any], pictures: str,
        *, again: bool = False,
    ) -> dict[int, Path]:
        """Save the article with small or original pictures, "again" if there are some already."""
        directory = self._directory(entry_id, entry)
        directory.mkdir(parents=True, exist_ok=True)
        for name, content in (("entry.json", entry), ("translation.json", translation)):
            if content:
                text = json.dumps(content, ensure_ascii=False, indent=2) + "\n"
                (directory / name).write_text(text, encoding="utf-8")
        self.store.set_archive(entry_id, directory)
        kept = self._kept(directory)
        before = len(kept)
        media = directory / "media"
        media.mkdir(exist_ok=True)
        for index, picture in enumerate(entry.get("images") or []):
            known = kept.get(index)
            if known and not again:
                continue
            try:
                data, content_type = self._see(str(picture.get("url") or ""))
            except BlogRssError:
                continue  # the text is worth keeping all the same
            path = _write_picture(media, index, data, content_type, str(picture.get("url")), small=pictures == "small")
            if known and known != path:
                known.unlink(missing_ok=True)
            kept[index] = path
        if pictures == "original" and (again or not before) and len(kept) >= len(entry.get("images") or []):
            (directory / ORIGINALS).touch()
        return kept

    def lacks_pictures(self, entry_id: str, *, original: bool) -> bool:
        """Whether something of an article is still only on the site."""
        row = self.store.get(entry_id)
        images = len(_json(row["entry_json"], dict).get("images") or [])
        if not images:
            return False
        directory = Path(row["archive_directory"]) if row["archive_directory"] else None
        if directory is None or len(self._kept(directory)) < images:
            return True
        return original and not (directory / ORIGINALS).is_file()

    def _keep_seen(self, entry_id: str, index: int, picture: dict[str, Any], found: tuple[bytes, str]) -> None:
        """What has been read once is here the next time, if the user keeps pictures at all."""
        pictures = self.settings().pictures
        if pictures == "online":
            return
        row = self.store.get(entry_id)
        directory = self._directory(entry_id, _json(row["entry_json"], dict))
        if index in self._kept(directory):
            return
        media = directory / "media"
        media.mkdir(parents=True, exist_ok=True)
        _write_picture(media, index, *found, str(picture.get("url") or ""), small=pictures == "small")
        if not row["archive_directory"]:
            self.store.set_archive(entry_id, directory)

    def keep(self, entry_id: str, *, original: bool = False) -> None:
        """Save the pictures of an article because the user asked for it."""
        with self._alone(entry_id):
            row = self.store.get(entry_id)
            entry, translation = _json(row["entry_json"], dict), _translation(row)
            kept = self._keep(
                entry_id, entry, translation, "original" if original else "small", again=original
            )
        if len(kept) < len(entry.get("images") or []):
            raise BlogRssError("有照片没有保存成功，请检查网络后再试")

    def _pages(
        self, entry_id: str, entry: dict[str, Any], translation: dict[str, Any], settings: BlogSettings
    ) -> list[Path]:
        """The article drawn as pictures; only blogs are made for that."""
        if kind_of(self.store.get(entry_id)["source"]) != "blog":
            return []
        if not translation.get("bodyZh"):
            translation = {"titleZh": str(entry.get("title") or ""), "bodyZh": entry_text(entry)}
        directory = self._directory(entry_id, entry)
        self.store.set_archive(entry_id, directory)
        with tempfile.TemporaryDirectory(prefix="sakamichimsg-") as folder:
            pictures = self._kept(directory)
            for index, picture in enumerate(entry.get("images") or []):
                if index in pictures:
                    continue
                try:
                    data, content_type = self._see(str(picture.get("url") or ""))
                except BlogRssError:
                    continue
                pictures[index] = Path(folder) / f"{index}{picture_suffix(content_type, '')}"
                pictures[index].write_bytes(data)
            portrait = None
            if self.portraits and settings.theme == "official":
                portrait = self.portraits.picture_for(
                    str(entry.get("member") or ""), str(entry.get("published") or ""), str(entry.get("link") or "")
                )
            pages = self.renderer_factory(RESOURCE_ROOT, settings).render(
                entry, translation, pictures, directory / "rendered", portrait
            )
        if not pages:
            raise BlogRssError("博客长图没有生成")
        self.store.set_pages(entry_id, pages)
        return pages

    def picture(
        self, entry_id: str, index: int, *, original: bool = False, reading: bool = False
    ) -> Path | tuple[bytes, str]:
        """A picture to show: from this computer if possible, else from the site."""
        row = self.store.get(entry_id)
        kept = self._kept(Path(row["archive_directory"])).get(index) if row["archive_directory"] else None
        if kept and (not original or (Path(row["archive_directory"]) / ORIGINALS).is_file()):
            return kept
        pictures = _json(row["entry_json"], dict).get("images") or []
        if not 0 <= index < len(pictures):
            raise BlogRssError("没有这张照片")
        try:
            found = self._see(str(pictures[index].get("url") or ""))
        except BlogRssError:
            if kept:
                return kept  # better than nothing
            raise
        if reading and not kept:
            try:
                self._keep_seen(entry_id, index, pictures[index], found)
            except (BlogRssError, OSError) as exc:
                print(f"没有存下博客照片：{exc}")
        return found

    def thumb(self, entry_id: str) -> Path:
        """The small picture of the lists, which is made once."""
        path = self.thumb_root / f"{re.sub(r'[^a-z0-9-]', '_', entry_id[:200])}.jpg"
        with self._alone(path.name):
            if not path.is_file():
                found = self.picture(entry_id, 0)
                data = found.read_bytes() if isinstance(found, Path) else found[0]
                self.thumb_root.mkdir(parents=True, exist_ok=True)
                temporary = path.with_suffix(".part")
                temporary.write_bytes(_thumb(data))
                temporary.replace(path)
                old = sorted(self.thumb_root.glob("*.jpg"), key=lambda item: item.stat().st_mtime)
                for item in old[: max(0, len(old) - MAX_THUMBS)]:
                    item.unlink(missing_ok=True)
        return path

    # -- for the pages -----------------------------------------------------

    def _card(self, row: dict[str, Any], names: dict[int, str] | None = None) -> dict[str, Any]:
        """One article as the lists show it.  "names" are the members of the user."""
        entry, translation = _json(row["entry_json"], dict), _translation(row)
        source = row["source"]
        # A blog belongs to its author, news to everybody it mentions.
        about = plain_name(row["member_name"]) if kind_of(source) == "blog" else row["search"]
        members = [group for group, name in (names or {}).items() if name and name in about]
        return {
            "entry_id": row["entry_id"],
            "source": source,
            "service": service_of(source),
            "kind": kind_of(source),
            "member_name": row["member_name"],
            "title": row["title"],
            "title_zh": str(translation.get("titleZh") or ""),
            "link": row["link"],
            "published_at": row["published_at"],
            "day": japan_day(row["published_at"]),
            "category": row["category"],
            "category_name": CATEGORY_NAMES.get(row["category"], ""),
            "pictures": len(entry.get("images") or []),
            "unread": row["read_at"] is None,
            "favorite": row["favorite_at"] is not None,
            "translated": bool(translation.get("bodyZh")),
            "members": members,
        }

    def for_studio(self, entry_id: str) -> dict[str, Any]:
        """An article as the page for long pictures reads it from a feed."""
        row = self.store.get(entry_id)
        if kind_of(row["source"]) != "blog":
            raise BlogRssError("只有博客可以做成长图")
        entry, translation = _json(row["entry_json"], dict), _translation(row)
        images = [
            {**picture, "proxyUrl": f"/api/site/picture?id={quote(entry_id)}&n={index}"}
            for index, picture in enumerate(entry.get("images") or [], 1)
        ]
        return entry | {
            "id": entry_id, "images": images, "feedTitle": source_name(row["source"]), "stored": True,
            "translation": {"member": row["member_name"], **translation} if translation.get("bodyZh") else None,
        } | self._written(entry, translation)

    @staticmethod
    def _written(entry: dict[str, Any], translation: dict[str, Any]) -> dict[str, Any]:
        """What is needed to show the article line by line, and to change it."""
        return {
            "rows": article_rows(entry, translation), "version": _version(entry),
            "edited": bool(translation.get("edited")), "had_translation": bool((translation.get("auto") or {}).get("bodyZh")),
        }

    def detail(self, entry_id: str, names: dict[int, str] | None = None) -> dict[str, Any]:
        """One article to read."""
        names = {group: plain_name(name) for group, name in (names or {}).items()}
        row = self.store.get(entry_id)
        entry, translation = _json(row["entry_json"], dict), _translation(row)
        directory = Path(row["archive_directory"]) if row["archive_directory"] else None
        kept = self._kept(directory) if directory else {}

        def local(path: Path) -> str:
            try:
                relative = path.resolve().relative_to(self.archive_root.resolve())
            except ValueError:
                return ""
            return "/blog-archive/" + "/".join(quote(part) for part in relative.parts)

        images = {}
        for index in range(len(entry.get("images") or [])):
            url = local(kept[index]) if index in kept else ""
            images[str(index + 1)] = url or f"/api/site/picture?id={quote(entry_id)}&n={index + 1}&reading=1"
        pages = sorted((directory / "rendered").glob("*.png")) if directory else []
        return self._card(row, names) | member_look(row["member_name"], service_of(row["source"])) | {
            "body": entry_text(entry),
            "translation": str(translation.get("bodyZh") or ""),
            "outdated": _outdated(entry, translation),
            "images": images,
            "kept": len(kept),
            "links": entry.get("links") or [],
            "dates": _json(row["dates_json"], list),
            "given_category": str(entry.get("category") or ""),
            "pages": [local(path) for path in pages],
        } | self._written(entry, translation)

    def page(
        self,
        source: str,
        *,
        member: str = "",
        category: str = "",
        query: str = "",
        favorite: bool = False,
        unread: bool = False,
        names: dict[int, str] | None = None,
        only_named: bool = False,
        before: str = "",
        limit: int = PAGE_SIZE,
        loose: bool = False,
    ) -> dict[str, Any]:
        """A part of the list on the left of the pages for blogs and news.

        "older" says that the official site has more.  The list ends where something would be
        missing in between, unless it is to be "loose".
        """
        whole = kind_of(source) == "blog" and not (category or favorite or unread or plain_name(query))
        reached = self.older.reached(service_of(source), member) if whole else ""
        where, values = ["source=?"], [source]
        names = {group: plain_name(name) for group, name in (names or {}).items()}
        if member:
            # The site and a feed do not always write a name in the same way.
            spelled = [name for name, _ in self.store.authors(source) if plain_name(name) == plain_name(member)] or [member]
            where, values = [*where, f"member_name IN ({', '.join('?' * len(spelled))})"], [*values, *spelled]
        if category:
            where, values = [*where, "category=?"], [*values, category]
        if favorite:
            where.append("favorite_at IS NOT NULL")
        if unread:
            where.append("read_at IS NULL")
        if searched := plain_name(query):
            authors = called(query, (name for name, _ in self.store.authors(source)), wording.BOOK.glossary().nicknames)
            where.append(f"(instr(search, ?) OR member_name IN ({', '.join('?' * len(authors))}))")
            values = [*values, searched, *authors]
        if only_named:
            wanted = [name for name in names.values() if name]
            # The first line for a blog is its author.
            fits = "instr(search, ? || char(10)) = 1" if kind_of(source) == "blog" else "instr(search, ?)"
            where, values = [*where, f"({' OR '.join([fits] * len(wanted)) or '0'})"], [*values, *wanted]
            whole = whole and bool(wanted)
        if reached not in {"", FIRST} and not loose:
            where, values = [*where, "published_at >= ?"], [*values, reached[:16]]
        limit = max(1, min(limit, 200))
        rows = self.store.select(where, values, limit=limit + 1, before=before)
        more = len(rows) > limit
        rows = rows[:limit]
        return {
            "articles": [self._card(row, names) for row in rows],
            "next": f"{rows[-1]['published_at']}|{rows[-1]['position']}" if more else "",
            "last": f"{rows[-1]['published_at']}|{rows[-1]['position']}" if rows else before,
            "older": whole and not more and reached != FIRST,
            "whole": whole and not more and reached == FIRST,
            "since": japan_day(reached) if reached not in {"", FIRST} else "",
        }

    def go_back(self, source: str, *, member: str = "", before: str = "", **shown: Any) -> dict[str, Any]:
        """The next part of the list, for which the official site may have to be read first."""
        def found(**more: Any) -> dict[str, Any]:
            return self.page(source, **{"member": member, "before": before, **shown, **more})

        known = self.older.reached(service_of(source), member)
        try:
            added = self.older.read(service_of(source), member, lambda _reached: bool(found(limit=1)["articles"]))
        except BlogRssError as exc:
            return found(loose=True) | {"trouble": str(exc)}
        # Without knowing what is complete, something may have been missing further up.
        return found() | {"again": bool(added and before and not known)}

    def authors(self, source: str) -> list[dict[str, Any]]:
        """Who has written the blogs, and the present members of whom there is none here yet."""
        found = self.store.authors(source)
        known = {plain_name(name) for name, _ in found}
        found += [(name, 0) for name in members(service_of(source)) if plain_name(name) not in known]
        return [{"name": name, "count": count, "roman": roman_name(name)} for name, count in found]

    def neighbours(self, entry_id: str) -> dict[str, dict[str, Any] | None]:
        """The next newer and older article of the same member, or of the same news."""
        found = self.store.neighbours(self.store.get(entry_id))
        return {name: self._card(row) if row else None for name, row in found.items()}

    def on_days(self, service: str, days: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
        """Blogs and news published on these days in Japan, the earliest first."""
        found: dict[str, list[dict[str, Any]]] = {}
        for day in days:
            start = datetime.fromisoformat(f"{day}T00:00:00+09:00")
            rows = self.store.select(
                ["source IN (?, ?)", "published_at >= ?", "published_at < ?"],
                [f"{service}:blog", f"{service}:news", format_timestamp(start), format_timestamp(start + timedelta(days=1))], limit=200,
            )
            found[day] = [self._card(row) for row in reversed(rows)]
        return found

    def names(self) -> list[str]:
        """Everybody who has written a blog that is here."""
        return [name for service in SERVICES for name, _ in self.store.authors(f"{service}:blog")]

    def chosen(
        self, kind: str, *, authors: Iterable[str] | None = None, first: str = "", last: str = "", query: str = "",
        order: str = "", limit: int = 1,
    ) -> list[dict[str, Any]]:
        """The newest blogs or news of both groups, from days in Japan if there are any.

        The first ones ever, or any, if the order is "oldest" or "any".
        """
        where, values = ["source IN (?, ?)"], [f"{service}:{kind}" for service in SERVICES]
        if authors is not None:
            wanted = set(map(plain_name, authors))
            names = [name for source in values for name, _ in self.store.authors(source) if plain_name(name) in wanted]
            where, values = [*where, f"member_name IN ({', '.join('?' * len(names))})"], [*values, *names]
        if query := plain_name(query):
            where, values = [*where, "instr(search, ?)"], [*values, query]
        if first:
            start, end = (datetime.fromisoformat(f"{day}T00:00:00+09:00") for day in (first, last))
            where += ["published_at >= ?", "published_at < ?"]
            values += [format_timestamp(start), format_timestamp(end + timedelta(days=1))]
        return [self._card(row) for row in self.store.select(where, values, limit=limit, order=order)]

    def look_up(
        self, names: Iterable[str], first: str = "", last: str = "", *, order: str = "", count: int = 0,
        seconds: float = 22,
    ) -> str:
        """Have blogs of any year read from the official sites; says what went wrong, if anything."""
        members = []
        for name in names:
            service = service_of_member(name)
            collected = self.archive.of(service, name) if service else None
            # Everything of a member may be here already.
            if service and not (collected and not collected.get("trouble") and last and last < str(collected.get("checked") or "")[:10]):
                members.append((service, name))
        if not members and list(names):
            return ""
        return self.old_blogs.look_up(members, first, last, order=order, count=count, seconds=seconds)

    def translates(self, entry_id: str) -> bool:
        """Whether the user has articles like this one translated."""
        settings = self.settings()
        return bool(settings.translation.api_key or self.helper()) and settings.sources[self.store.get(entry_id)["source"]]["translate"]

    def schedule(self, service: str, first_day: str, names: dict[int, str]) -> list[dict[str, Any]]:
        """The dates of the news from this day on, each with its article."""
        names = {group: plain_name(name) for group, name in names.items()}
        found = []
        for row in self.store.with_dates(service, first_day):
            card = self._card(row, names)
            for item in _json(row["dates_json"], list):
                if item["day"] >= first_day:
                    found.append(item | {"article": card})
        return sorted(found, key=lambda item: (item["day"], item["time"] or "99"))


def _letters(entry: dict[str, Any]) -> str:
    return "".join(entry_text(entry).split())


def _version(entry: dict[str, Any]) -> str:
    return text_version(entry_text(entry))


def _outdated(entry: dict[str, Any], translation: dict[str, Any]) -> bool:
    """Whether the article has been changed since it was translated."""
    return bool(translation.get("of")) and translation["of"] != _version(entry)


def _write_picture(media: Path, index: int, data: bytes, content_type: str, url: str, *, small: bool) -> Path:
    path = media / f"{index + 1:02d}{picture_suffix(content_type, url)}"
    if small:
        try:
            data, path = shrink(data), path.with_suffix(".jpg")
        except Exception:  # an animation or a drawing
            pass
    temporary = path.with_suffix(f".{threading.get_ident()}.part")
    temporary.write_bytes(data)
    temporary.replace(path)
    return path


def _thumb(data: bytes) -> bytes:
    """A square from the upper part of the picture, where the faces are."""
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as picture:
        picture.draft("RGB", (THUMB_EDGE * 2, THUMB_EDGE * 2))
        picture = ImageOps.exif_transpose(picture).convert("RGB")
        picture = ImageOps.fit(picture, (THUMB_EDGE, THUMB_EDGE), centering=(0.5, 0.25))
        buffer = io.BytesIO()
        picture.save(buffer, "JPEG", quality=78, optimize=True)
    return buffer.getvalue()


def news_line(articles: list[dict[str, Any]]) -> tuple[str, str]:
    """Title and text of the notification for the articles of one check."""
    if len(articles) == 1:
        article = articles[0]
        is_news = article["kind"] == "news"
        title = f"{SERVICES[article['service']]} 新闻" if is_news else f"{article['member_name']} 更新了博客"
        return title, article["title_zh"] or article["title"]
    counts = Counter(article["kind"] for article in articles)
    title = "、".join(f"{counts[kind]} {word}" for kind, word in (("blog", "篇新博客"), ("news", "条新闻")) if counts[kind])
    lines = [
        (f"{article['member_name']}：" if article["kind"] == "blog" else "") + (article["title_zh"] or article["title"])
        for article in reversed(articles)
    ]
    text = "\n".join(line if len(line) <= 40 else line[:39] + "…" for line in lines[:4])
    return title, text + (f"\n还有 {len(lines) - 4} 篇" if len(lines) > 4 else "")
