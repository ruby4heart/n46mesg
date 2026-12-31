"""The compressed copy for AstrBot on another machine, which answers while this computer is off.

Now and then this looks for what has changed and packs only that again, see
answering/kept.py.  The plugin is told the name of the newest state each time it
asks for work, and fetches the blocks it does not have yet.  Photos are made
smaller at the moment they are asked for, one at a time and without keeping
anything twice on this computer.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import threading
import time
import zlib
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterable

import wording
from answering import kept
from answering.basics import JAPAN, SERVICES, DownloadError, format_timestamp, japan_day, message_sort_key
from answering.feeds import entry_text, picture_address, stable_entry_id
from answering.sites import CATEGORY_NAMES, KINDS
from library import SETTLE_NS, SPOKEN, UNSETTLED, GroupArchive, MessageLibrary
from nogizaka_downloader import atomic_write_json, load_json
from organizer import shrink


MODES = ("off", "text", "all")
LOOK_SECONDS = 60
DATES_SECONDS = 10 * 60
DAYS_BACK, DAYS_AHEAD = 31, 92
REST_SECONDS = 0.05  # between two members, so that nothing else has to wait
ADDRESS = "/qq-copy/"
PACKED_AS = 3  # changes when everything has to be packed again, although nothing was changed here
WATCHED = ("metadata", "history", "media", "small", SPOKEN, "group.json")


def _json(text: Any) -> dict[str, Any]:
    try:
        value = json.loads(str(text or ""))
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _crc(text: Any) -> int:
    return zlib.crc32(str(text).encode())


class QqCopy:
    def __init__(
        self,
        folder: Path,
        *,
        library: Callable[[], MessageLibrary],
        article_store: Callable[[], Path],
        schedule: Callable[[], Any],
        upcoming: Callable[[str, str, str], list[dict[str, Any]]],
        settings: Callable[[], dict[str, Any]],
        checked: Callable[[], str],
        changed: Callable[[], None],
    ) -> None:
        self.folder = folder
        self.library = library
        self.article_store = article_store
        self.schedule = schedule
        self.upcoming = upcoming
        self.settings = settings  # "mode", and what else the plugin has to know to answer
        self.checked = checked  # when the site was last asked for new messages
        self.changed = changed  # called when there is something new to tell
        self.lock = threading.Lock()
        self.one_photo = threading.Lock()
        self.thread: threading.Thread | None = None
        self.next_look = 0.0
        self.stamp = self.until = ""

    # -- what the plugin asks -----------------------------------------------

    def news(self) -> dict[str, str] | None:
        """The name of the newest state and up to when it is complete; no name if there is to be no copy."""
        with self.lock:
            busy = self.thread is not None and self.thread.is_alive()
            if self.settings()["mode"] == "off":
                if not busy:
                    self.stamp = ""
                    shutil.rmtree(self.folder, ignore_errors=True)
                return {"stamp": ""}
            if time.monotonic() >= self.next_look and not busy:
                self.next_look = time.monotonic() + LOOK_SECONDS
                self.thread = threading.Thread(target=self._look, name="qq-copy", daemon=True)
                self.thread.start()
            return {"stamp": self.stamp, "checked": self.until} if self.stamp else None

    def soon(self) -> None:
        """A setting was changed."""
        self.next_look = 0.0

    def file(self, url: str) -> Path | bytes:
        if name := re.fullmatch(f"{ADDRESS}({kept.BLOCK_NAME.pattern})", url):
            path = self.folder / f"{name[1]}.bz2"
            if path.is_file():
                return path
        elif media := re.fullmatch(rf"{ADDRESS}({'|'.join(SERVICES)})/(\d+)/(\d+)", url):
            if self.settings()["mode"] == "all":
                return self._media(media[1], int(media[2]), media[3])
        raise DownloadError("这个文件已经不在电脑上了")

    def _media(self, service: str, group: int, number: str) -> Path | bytes:
        for root in (root for _, other, root in self.library().directories(service) if other == group):
            archive = GroupArchive(service, group, root)
            if small := archive.names_in("small").get(number):
                return root / "small" / small
            if not (name := archive.names_in("media").get(f"{number}_file")):
                break
            path = root / "media" / name
            if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
                return path
            with self.one_photo:
                return shrink(path.read_bytes())
        raise DownloadError("这个文件已经不在电脑上了")

    # -- looking for changes -------------------------------------------------

    def _look(self) -> None:
        try:
            self._update()
        except Exception as exc:  # the next look may go better
            print(f"没能整理要存到服务器的内容：{type(exc).__name__}: {exc}")

    def _update(self) -> None:
        settings, until = self.settings(), self.checked()
        if settings["mode"] == "off":
            return
        try:
            state = load_json(self.folder / "state.json")
            if state["format"] != kept.FORMAT:
                state = {}
        except (OSError, ValueError, KeyError, TypeError):
            state = {}
        self.folder.mkdir(parents=True, exist_ok=True)
        # Something that was deleted by hand is made again.
        here = {path.stem for path in self.folder.glob("*.bz2")}
        year = japan_day(format_timestamp(datetime.now(JAPAN)))[:4]
        groups = self._groups(state.get("groups") or {}, here, year)
        articles, looked_at = self._articles(state, here, year)
        dates, dated = state.get("dates") or "", state.get("dated") or 0
        if dates not in here or not 0 <= time.time() - dated < DATES_SECONDS:
            dates, dated = self._keep(self._dates()), time.time()
        members = sorted(groups.values(), key=lambda member: member["latest"], reverse=True)
        contents = {
            "format": kept.FORMAT,
            "members": [{name: member[name] for name in ("service", "group", "name", "blocks", "media")} for member in members],
            "articles": {
                source: {name: found["block"] for name, found in periods.items()} for source, periods in articles.items()
            },
            "dates": dates,
            "counts": {
                "messages": sum(member["count"] for member in members),
                "blog": sum(found["count"] for source in articles for found in articles[source].values() if source.endswith("blog")),
            },
        } | settings
        stamp = self._keep(contents)
        atomic_write_json(self.folder / "state.json", {
            "format": kept.FORMAT, "groups": groups, "articles": articles, "looked_at": looked_at, "packed_as": PACKED_AS,
            "dates": dates, "dated": dated, "stamp": stamp,
        })
        before = {state.get("stamp"), self.stamp}
        with self.lock:
            is_new, self.stamp, self.until = stamp != self.stamp, stamp, until
        if is_new:
            self.changed()
        self._tidy({stamp, *before} & {*here, stamp})

    def _tidy(self, states: Iterable[str]) -> None:
        """What the last state needs stays a while; the plugin may be fetching it right now."""
        needed: set[str] = set()
        for name in states:
            try:
                needed |= kept.Kept(self.folder, name, lambda url: (b"", "")).blocks()
            except (OSError, ValueError):
                continue
        for path in self.folder.glob("*.bz2"):
            if path.stem not in needed:
                path.unlink(missing_ok=True)

    def _keep(self, contents: Any) -> str:
        """Pack it, unless the same is there already."""
        raw = kept.as_bytes(contents)
        path = self.folder / f"{(name := kept.block_name(raw))}.bz2"
        if not path.is_file():
            temporary = path.with_suffix(".tmp")
            temporary.write_bytes(kept.packed(raw))
            temporary.replace(path)
        return name

    # -- messages --------------------------------------------------------------

    def _groups(self, before: dict[str, Any], here: set[str], year: str) -> dict[str, Any]:
        library, groups = self.library(), {}
        favorites: dict[tuple[str, int], list[int]] = {}
        for service, group, number in library.favorites.newest_first():
            favorites.setdefault((service, group), []).append(number)
        for service, group, root in list(library.directories()):
            key = f"{service}:{group}"
            loved = sorted(favorites.get((service, group), []))
            stamps = []
            for name in WATCHED:
                try:
                    stamps.append((root / name).stat().st_mtime_ns)
                except OSError:
                    stamps.append(0)
            sign = [PACKED_AS, year, *stamps, zlib.crc32(repr(loved).encode())]
            known = before.get(key)
            if known and known["sign"] == sign and {*known["blocks"].values(), known["media"]} <= here:
                groups[key] = known
                continue
            # What was changed just now may change again without showing it.
            settled = all(abs(time.time_ns() - stamp) > SETTLE_NS for stamp in stamps)
            if found := self._member(service, group, root, year, set(loved)):
                groups[key] = found | {"sign": sign if settled and found.pop("whole") else UNSETTLED}
            time.sleep(REST_SECONDS)
        return groups

    def _member(self, service: str, group: int, root: Path, year: str, loved: set[int]) -> dict[str, Any] | None:
        library = self.library()
        with library.lock:
            # Those of an open window are read already; others are not kept in memory for this.
            archive = library.groups.get(root) or GroupArchive(service, group, root)
            archive.refresh()
            messages, kinds, media, small, spoken = (
                archive.messages, archive.kinds, archive.media, archive.small, archive.spoken
            )
            # A month that something else holds open just now reads as empty.
            whole = all(rows for _, rows in archive._months.values())
        periods: dict[str, list[dict[str, Any]]] = {}
        files, latest = [], ""
        for message in messages:
            moment, number = message_sort_key(message)
            if not (day := japan_day(moment)):
                continue
            kind, latest = kinds[number], moment
            said = spoken.get(str(number), [])
            periods.setdefault(kept.period(day, year), []).append({
                "id": number, "published_at": moment, "type": kind,
                "text": str(message.get("text") or ""), "translation_zh": str(message.get("translation_zh") or ""),
                "favorite": number in loved,
                "said": "\n".join("".join(str(line.get(name) or "") for line in said) for name in ("text", "zh")).strip(),
            })
            if kind in {"photo", "audio"}:
                here = f"{number}_file" in media or (kind == "photo" and str(number) in small)
                files.append({"id": number, "published_at": moment, "type": kind, "here": here})
        if not periods:
            return None
        name = str(archive.read_optional("group.json", {}).get("name") or f"成员 {group}")
        return {
            "service": service, "group": group, "name": name, "latest": latest, "whole": whole,
            "count": sum(map(len, periods.values())),
            "blocks": {period: self._keep(kept.pack_messages(rows)) for period, rows in periods.items()},
            "media": self._keep(kept.pack_media(files)),
        }

    # -- blogs and news ----------------------------------------------------------

    def _articles(self, state: dict[str, Any], here: set[str], year: str) -> tuple[dict[str, Any], list[Any]]:
        path, before = self.article_store(), state.get("articles") or {}
        if state.get("packed_as") != PACKED_AS:
            state, before = {}, {}
        looked_at: list[Any] = [year]
        for file in (path, path.with_name(f"{path.name}-wal")):
            try:
                looked_at += [file.stat().st_mtime_ns, file.stat().st_size]
            except OSError:
                looked_at += [0, 0]
        blocks = {found["block"] for periods in before.values() for found in periods.values()}
        if looked_at == state.get("looked_at") and blocks <= here:
            return before, looked_at
        articles: dict[str, Any] = {f"{service}:{kind}": {} for service in SERVICES for kind in KINDS}
        if not path.is_file():
            return articles, looked_at
        with closing(sqlite3.connect(path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.create_function("crc", 1, _crc, deterministic=True)
            signs: dict[tuple[str, str], list[Any]] = {}
            for source, month, *numbers in db.execute(
                "SELECT source, strftime('%Y-%m', published_at, '+9 hours') AS month, COUNT(*), SUM(rowid),"
                " SUM(crc(title || member_name || category || entry_json)), SUM(crc(translation_json))"
                " FROM blog_entries WHERE month IS NOT NULL GROUP BY source, month ORDER BY source, month"
            ):
                if source in articles:
                    signs.setdefault((source, kept.period(month, year)), []).append([month, *numbers])
            for (source, period), sign in signs.items():
                known = (before.get(source) or {}).get(period)
                if known and known["sign"] == sign and known["block"] in here:
                    articles[source][period] = known
                    continue
                block = self._keep(kept.pack_articles(self._articles_of(db, source, period)))
                articles[source][period] = {"sign": sign, "block": block, "count": sum(numbers[1] for numbers in sign)}
                time.sleep(REST_SECONDS)
        return articles, looked_at

    @staticmethod
    def _articles_of(db: sqlite3.Connection, source: str, period: str) -> Iterable[dict[str, Any]]:
        rows = db.execute(
            "SELECT rowid AS number, * FROM blog_entries WHERE source = ? AND strftime('%Y-%m', published_at, '+9 hours') LIKE ?"
            " ORDER BY published_at, rowid", (source, f"{period}%"),
        )
        for row in rows:
            entry, translation = _json(row["entry_json"]), _json(row["translation_json"])
            name = stable_entry_id(row["article_key"])  # what the plugin will call it
            yield {
                "id": row["entry_id"], "also": name if name != row["entry_id"] else "", "number": row["number"],
                "published_at": row["published_at"], "member_name": row["member_name"],
                "title": row["title"], "title_zh": wording.RULES.proper(str(translation.get("titleZh") or "")),
                "category_name": CATEGORY_NAMES.get(row["category"], ""),
                "body": entry_text(entry), "translation": wording.RULES.proper(str(translation.get("bodyZh") or "")),
                "pictures": [picture_address(picture) for picture in entry.get("images") or []],
            }

    # -- dates -------------------------------------------------------------------

    def _dates(self) -> dict[str, Any]:
        """What is known of the weeks around today, without what the user has to do with the ticket shop."""
        today = date.fromisoformat(japan_day(format_timestamp(datetime.now(JAPAN))))
        first, last = f"{today - timedelta(days=DAYS_BACK)}", f"{today + timedelta(days=DAYS_AHEAD)}"

        def official(item: dict[str, Any]) -> dict[str, Any]:
            return {name: item[name] for name in ("id", "day", "time", "where", "title", "members")}

        coming: dict[str, list[dict[str, Any]]] = {}
        for service in SERVICES:
            coming[service] = found = []
            for item in self.upcoming(service, f"{today}", last):
                values = {"day": item["day"], "time": item["time"], "deadline": bool(item.get("deadline"))}
                if known := item.get("official"):
                    if "signup" not in known:
                        found.append(values | {"official": official(known)})
                else:
                    article = item["article"]
                    found.append(values | {"article": {name: article[name] for name in ("entry_id", "title", "title_zh")}})
        return {
            "schedule": {service: [official(item) for item in self.schedule().items(service, first, last)] for service in SERVICES},
            "coming": coming,
        }
