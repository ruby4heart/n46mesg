"""Read side of the message archive, for browsing it inside the program.

The archive itself is written by nogizaka_downloader.Archive.  Everything here
works offline and only depends on the files under downloads/.
"""

from __future__ import annotations

import hashlib
import heapq
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import quote, urlparse

import wording
from answering.basics import highlights, japan_day, same_days
from answering.feeds import BlogRssError
from answering.kept import some
from backdrops import Backdrops
from history import History
from memories import Favorites, favorite_key, footprint, latest_at_night, spread, today
from message_site import follows
from nogizaka_downloader import (
    SERVICE_PROFILES,
    DownloadError,
    atomic_write_json,
    format_timestamp,
    get_service_profile,
    load_json,
    message_sort_key,
    safe_extension,
)


KINDS = ("text", "photo", "video", "audio")
REVIEW_PHOTOS = 9
MAX_PAGE_SIZE = 200
TRANSLATED_AT_ONCE = 4
# Messages older than this never count as unread for a member not opened yet,
# so a large existing archive does not start out with thousands of them.
UNREAD_WINDOW = timedelta(days=3)
# What was changed this recently may change again without a new timestamp.
SETTLE_NS = 2_000_000_000
UNSETTLED = -1
AUDIO_TYPES = {"audio", "voice", "sound"}
AUDIO_EXTENSION = re.compile(r"\.(?:aac|flac|m4a|mp3|ogg|opus|wav)$", re.IGNORECASE)
CLOCK_TIME = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
FIRST_DAY = "2011-08-21"  # Nogizaka began; nobody can have been a fan before
QUIET_HOURS = {"enabled": False, "from": "23:00", "until": "08:00"}
GROUP_DIRECTORY = re.compile(r"group-(\d+)")
# What is said in the voice messages and videos of a member, by message ID.
SPOKEN = "spoken.json"


def settled(modified: int) -> int:
    """The time of a change, if another change would show a different one."""
    return modified if abs(time.time_ns() - modified) > SETTLE_NS else UNSETTLED


def message_kind(message: dict[str, Any], file_name: str) -> str:
    declared = str(message.get("type", "")).lower()
    if declared in AUDIO_TYPES or AUDIO_EXTENSION.search(file_name):
        return "audio"
    if declared == "video":
        return "video"
    return "photo" if file_name else "text"


def is_empty(message: dict[str, Any]) -> bool:
    """Taken back by the site, which leaves nothing to show."""
    return not (
        message.get("text") or message.get("file") or message.get("thumbnail")
        or message.get("type") not in {"text", "picture", "video", "voice"}
    )


@dataclass
class GroupArchive:
    """Messages of one member, kept in memory and refreshed when files change."""

    service_id: str
    group_id: int
    root: Path
    messages: list[dict[str, Any]] = field(default_factory=list)
    kinds: dict[int, str] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=lambda: dict.fromkeys(KINDS, 0))
    media: dict[str, str] = field(default_factory=dict)
    small: dict[str, str] = field(default_factory=dict)
    spoken: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    _files: dict[str, tuple[int, dict[str, Any]]] = field(default_factory=dict)
    _months: dict[str, tuple[int, list[dict[str, Any]]]] = field(default_factory=dict)
    _stamps: dict[str, int] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.service_id}:{self.group_id}"

    @staticmethod
    def _stamp(directory: Path) -> int:
        try:
            return settled(directory.stat().st_mtime_ns)
        except OSError:
            return 0

    def refresh(self) -> None:
        changed = False
        for name, read in (
            ("metadata", self._read_messages),
            ("history", self._read_history),
            ("media", self._read_media),
            ("small", self._read_small),
        ):
            stamp = self._stamp(self.root / name)
            if stamp <= 0 or stamp != self._stamps.get(name):
                changed = read() or changed
                self._stamps[name] = stamp
        stamp = self._stamp(self.root / SPOKEN)
        if stamp <= 0 or stamp != self._stamps.get(SPOKEN):
            self.spoken = {
                name: [line | {"zh": wording.RULES.proper(line["zh"])} if line.get("zh") else line for line in lines]
                for name, lines in self.read_optional(SPOKEN, {}).items()
            }
            self._stamps[SPOKEN] = stamp
        if changed:
            self._merge()

    def _merge(self) -> None:
        """Bring the messages of the archive and of the compressed months together."""
        found = {message["id"]: message for _, month in self._months.values() for message in month}
        for _, message in self._files.values():
            old = found.get(message["id"], {})
            if old.get("translation_zh") and not message.get("translation_zh"):
                if old.get("text") == message.get("text"):
                    message = message | {"translation_zh": old["translation_zh"]}
            found[message["id"]] = message
        # Translations of earlier versions were not always put well.
        self.messages = sorted(
            (
                message | {"translation_zh": wording.RULES.proper(message["translation_zh"])} if message.get("translation_zh") else message
                for message in found.values()
                if not is_empty(message) or f"{message['id']}_file" in self.media
            ),
            key=message_sort_key,
        )
        self.kinds = {}
        self.counts = dict.fromkeys(KINDS, 0)
        for message in self.messages:
            name = self.media.get(f"{message['id']}_file") or urlparse(
                str(message.get("file") or "")
            ).path
            kind = message_kind(message, name)
            self.kinds[message["id"]] = kind
            self.counts[kind] += 1

    def _read_history(self) -> bool:
        history = History(self.root)
        months: dict[str, tuple[int, list[dict[str, Any]]]] = {}
        for month, modified in history.stamps().items():
            stamp, known = settled(modified), self._months.get(month)
            months[month] = known if known and known[0] == stamp != UNSETTLED else (stamp, history.read(month))
        changed = months != self._months
        self._months = months
        return changed

    def _read_messages(self) -> bool:
        files: dict[str, tuple[int, dict[str, Any]]] = {}
        try:
            entries = list(os.scandir(self.root / "metadata"))
        except OSError:
            entries = []
        for entry in entries:
            if not entry.name.endswith(".json"):
                continue
            try:
                stamp, known = settled(entry.stat().st_mtime_ns), self._files.get(entry.name)
                if known and known[0] == stamp != UNSETTLED:
                    files[entry.name] = known
                    continue
                message = load_json(Path(entry.path))
            except (OSError, ValueError):
                continue
            if isinstance(message, dict) and isinstance(message.get("id"), int):
                files[entry.name] = (stamp, message)
        changed = files != self._files
        self._files = files
        return changed

    def names_in(self, directory: str) -> dict[str, str]:
        """File name of each finished download, by name without its extension."""
        names: dict[str, str] = {}
        try:
            entries = sorted(entry.name for entry in os.scandir(self.root / directory))
        except OSError:
            return names
        for name in entries:
            stem, _, extension = name.partition(".")
            if extension and not extension.endswith("part"):
                names.setdefault(stem, name)
        return names

    def _read_media(self) -> bool:
        before, self.media = self.media, self.names_in("media")
        return before != self.media

    def contains(self, message: dict[str, Any], needle: str) -> bool:
        """Whether something was written, translated or said in a message."""
        said = self.spoken.get(str(message["id"]), [])
        words = [message.get("text"), message.get("translation_zh"), "".join(str(line.get("text")) for line in said)]
        words.append("".join(str(line.get("zh") or "") for line in said))
        return any(needle in str(text or "").casefold() for text in words)

    def _read_small(self) -> bool:
        self.small = self.names_in("small")
        return False

    def read_optional(self, name: str, default: Any) -> Any:
        try:
            value = load_json(self.root / name)
        except (OSError, ValueError):
            return default
        return value if isinstance(value, type(default)) else default


class ReaderState:
    """What the user has read, plus preferences of the reader itself."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()
        self._later: tuple[Any, dict[str, set[int]]] = None, {}

    def _load(self) -> dict[str, Any]:
        try:
            data = load_json(self.path)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def read_marks(self) -> dict[str, str]:
        marks = self._load().get("read", {})
        return marks if isinstance(marks, dict) else {}

    def mark_read(self, key: str, published_at: str) -> None:
        with self.lock:
            data = self._load()
            marks = data.setdefault("read", {})
            if published_at > str(marks.get(key, "")):
                marks[key] = published_at
                atomic_write_json(self.path, data)

    def first(self, event: str) -> bool:
        """Whether this happens for the first time, which is then remembered."""
        with self.lock:
            data = self._load()
            seen = data.setdefault("seen", [])
            if event in seen:
                return False
            seen.append(event)
            atomic_write_json(self.path, data)
            return True

    @property
    def seen(self) -> set[str]:
        """Everything that first() was asked about."""
        return {event for event in self._load().get("seen") or [] if isinstance(event, str)}

    def _set(self, **values: Any) -> None:
        with self.lock:
            atomic_write_json(self.path, self._load() | values)

    @property
    def notifications(self) -> bool:
        return self._load().get("notifications") is not False

    def set_notifications(self, enabled: bool) -> None:
        self._set(notifications=enabled)

    @property
    def quiet_hours(self) -> dict[str, Any]:
        saved = self._load().get("quiet_hours")
        return QUIET_HOURS | (saved if isinstance(saved, dict) else {})

    def set_quiet_hours(self, values: dict[str, Any]) -> None:
        wanted = self.quiet_hours | {name: values[name] for name in QUIET_HOURS if name in values}
        if not all(CLOCK_TIME.fullmatch(str(wanted[name])) for name in ("from", "until")):
            raise DownloadError("勿扰时间无效")
        self._set(quiet_hours=wanted | {"enabled": wanted["enabled"] is True})

    def flagged(self, name: str) -> list[str]:
        """Members that are "pinned" or "muted", by their key."""
        keys = self._load().get(name)
        return [key for key in keys if isinstance(key, str)] if isinstance(keys, list) else []

    def flag(self, name: str, key: str, wanted: bool) -> None:
        with self.lock:
            others = [other for other in self.flagged(name) if other != key]
            self._set(**{name: [*others, key] if wanted else others})

    def later(self, group: str) -> set[int]:
        """The messages of a member that the user wants to come back to."""
        try:
            status = self.path.stat()
        except OSError:
            return set()
        stamp = (status.st_mtime_ns, status.st_size, status.st_ino)
        if stamp != self._later[0]:  # asked for every message that is shown
            found: dict[str, set[int]] = {}
            for key in self.flagged("later"):
                member, _, message = key.rpartition(":")
                if message.isdigit():
                    found.setdefault(member, set()).add(int(message))
            self._later = stamp, found
        return self._later[1].get(group, set())

    def forget_later(self, group: str) -> None:
        with self.lock:
            others = [key for key in self.flagged("later") if not key.startswith(f"{group}:")]
            self._set(later=others)

    @property
    def backdrops(self) -> dict[str, dict[str, Any]]:
        saved = self._load().get("backdrops")
        return {key: look for key, look in saved.items() if isinstance(look, dict)} if isinstance(saved, dict) else {}

    def set_backdrops(self, looks: dict[str, dict[str, Any]]) -> None:
        self._set(backdrops=looks)

    @property
    def beginnings(self) -> dict[str, str]:
        """The day the user chose as the first one with a member, by the member's key."""
        saved = self._load().get("beginnings")
        return {str(key): str(day) for key, day in saved.items()} if isinstance(saved, dict) else {}

    def set_beginning(self, key: str, day: str) -> None:
        """Without a day it is the one of the first message again."""
        if day:
            try:
                valid = FIRST_DAY <= date.fromisoformat(day).isoformat() <= today()
            except ValueError:
                valid = False
            if not valid:
                raise DownloadError("请选择今天或者以前的一天")
        with self.lock:
            others = {other: known for other, known in self.beginnings.items() if other != key}
            self._set(beginnings=others | ({key: day} if day else {}))

    def may_notify(self, key: str, now: datetime) -> bool:
        """Whether a new message of this member may show up on the desktop."""
        if not self.notifications or key in self.flagged("muted"):
            return False
        quiet = self.quiet_hours
        if not quiet["enabled"] or quiet["from"] == quiet["until"]:
            return True
        time_of_day = f"{now:%H:%M}"
        if quiet["from"] < quiet["until"]:
            return not quiet["from"] <= time_of_day < quiet["until"]
        return quiet["until"] <= time_of_day < quiet["from"]  # the night has two parts


class MessageLibrary:
    def __init__(
        self,
        download_root: Path,
        state_path: Path,
        fetch: Callable[[str], tuple[bytes, str]],
    ) -> None:
        self.download_root = download_root
        self.reader = ReaderState(state_path)
        self.favorites = Favorites(state_path.with_name("favorites.json"))
        self.backdrops = Backdrops(self.reader, download_root / "backdrops")
        self.fetch = fetch
        self.lock = threading.RLock()
        self.groups: dict[Path, GroupArchive] = {}

    def release(self) -> None:
        """Forget the messages held for a window that has been closed."""
        with self.lock:
            self.groups.clear()

    # -- archive discovery -------------------------------------------------

    def directories(self, service_id: str = "") -> Iterable[tuple[str, int, Path]]:
        for service in SERVICE_PROFILES:
            if service_id and service != service_id:
                continue
            parents = [self.download_root / service]
            if service == "nogizaka":
                # The first versions had no directory per site.
                parents.append(self.download_root)
            seen: set[int] = set()
            for parent in parents:
                try:
                    entries = sorted(os.scandir(parent), key=lambda entry: entry.name)
                except OSError:
                    continue
                for entry in entries:
                    match = GROUP_DIRECTORY.fullmatch(entry.name)
                    if not match or not entry.is_dir() or int(match[1]) in seen:
                        continue
                    seen.add(int(match[1]))
                    yield service, int(match[1]), Path(entry.path)

    def holdings(self) -> dict[str, Any]:
        """How many messages there are and from whom, without reading all of them."""
        count, members, newest = 0, [], ""
        for service_id, group_id, root in self.directories():
            history = History(root)
            found = {message["id"]: message for month in history.stamps() for message in history.read(month)}
            try:
                single = {entry.name[:-5] for entry in os.scandir(root / "metadata") if entry.name.endswith(".json")}
            except OSError:
                single = set()
            single = {int(name) for name in single if name.isdigit()} - found.keys()
            if not found and not single:
                continue
            count += len(found) + len(single)
            members.append(self.names(service_id).get(group_id) or f"成员 {group_id}")
            moments = [str(message.get("published_at") or "") for message in found.values()]
            if single:
                try:
                    latest = load_json(root / "metadata" / f"{max(single)}.json")
                    moments.append(str(latest.get("published_at") or ""))
                except (OSError, ValueError, AttributeError):
                    pass
            newest = max([newest, *moments])
        return {"messages": count, "members": members, "newest": newest}

    def names(self, service_id: str) -> dict[int, str]:
        """The members with local messages, without reading these."""
        found = {}
        for _, group_id, root in self.directories(service_id):
            try:
                name = json.loads((root / "group.json").read_text(encoding="utf-8")).get("name")
            except (OSError, ValueError, AttributeError):
                continue
            if name:
                found[group_id] = str(name)
        return found

    def _archives(self, service_id: str = "") -> list[GroupArchive]:
        found = {
            root: self.groups.get(root) or GroupArchive(service, group_id, root)
            for service, group_id, root in self.directories(service_id)
        }
        for archive in found.values():
            archive.refresh()
        self.groups.update(found)
        return list(found.values())

    def _archive(self, service_id: str, group_id: int) -> GroupArchive:
        service = get_service_profile(service_id).service_id
        for archive in self._archives(service):
            if archive.group_id == group_id:
                return archive
        raise DownloadError("这位成员还没有本地消息")

    def roots(self, service_id: str, group_id: int = 0) -> list[Path]:
        with self.lock:
            return [
                archive.root
                for archive in self._archives(get_service_profile(service_id).service_id)
                if not group_id or archive.group_id == group_id
            ]

    # -- payloads ----------------------------------------------------------

    def _file_url(self, path: Path) -> str:
        relative = path.relative_to(self.download_root)
        return "/archive/" + "/".join(quote(part) for part in relative.parts)

    def _media_url(self, archive: GroupArchive, message: dict[str, Any], key: str) -> str:
        name = archive.media.get(f"{message['id']}_{key}")
        if name:
            return self._file_url(archive.root / "media" / name)
        remote = message.get(key)
        if not isinstance(remote, str) or not remote:
            return ""
        small = archive.small.get(str(message["id"]))
        if small and key == "file":
            return self._file_url(archive.root / "small" / small)
        if remote.startswith("http"):
            return f"/api/media?url={quote(remote, safe='')}"
        if key == "thumbnail" and archive.kinds[message["id"]] == "photo" and (
            small or f"{message['id']}_file" in archive.media
        ):
            return ""  # the picture itself is here, no need to ask the site
        return self._site_url(archive, message, key)

    @staticmethod
    def _site_url(archive: GroupArchive, message: dict[str, Any], key: str) -> str:
        """Answered by the program itself, which asks the site for the file."""
        remote = str(message.get(key) or "")
        extension = safe_extension(remote) if "/" in remote else remote
        return (
            f"/api/library/media/{archive.service_id}/{archive.group_id}"
            f"/{message['id']}_{key}{extension}"
        )

    def _payload(self, archive: GroupArchive, message: dict[str, Any]) -> dict[str, Any]:
        original = f"{message['id']}_file" in archive.media
        small = not original and str(message["id"]) in archive.small
        return {
            "id": message["id"],
            "service_id": archive.service_id,
            "group_id": archive.group_id,
            "member_id": message.get("member_id"),
            "type": archive.kinds[message["id"]],
            "text": str(message.get("text") or ""),
            "translation_zh": str(message.get("translation_zh") or ""),
            "spoken": archive.spoken.get(str(message["id"]), []),
            "published_at": message_sort_key(message)[0],
            "file_url": self._media_url(archive, message, "file"),
            "thumbnail_url": self._media_url(archive, message, "thumbnail"),
            "file_archived": original,
            "cached": "original" if original else "small" if small else "",
            "original_url": small and self._site_url(archive, message, "file"),
            "silent": bool(message.get("is_silent")),
            "favorite": favorite_key(archive.service_id, archive.group_id, message["id"])
            in self.favorites,
            "later": message["id"] in self.reader.later(archive.key),
        }

    def _avatar_url(self, service_id: str, group_id: int, member_id: Any = None) -> str:
        member = f"&member={int(member_id)}" if isinstance(member_id, int) else ""
        return f"/api/library/avatar?service={service_id}&group={group_id}{member}"

    def overview(self, live_groups: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        """Every member with local messages or an active subscription."""
        with self.lock:
            marks = self.reader.read_marks()
            pinned, muted = self.reader.flagged("pinned"), self.reader.flagged("muted")
            beginnings = self.reader.beginnings
            fallback = format_timestamp(datetime.now(tz=timezone.utc) - UNREAD_WINDOW)
            members: list[dict[str, Any]] = []
            for archive in self._archives():
                info = archive.read_optional("group.json", {})
                mark = str(marks.get(archive.key, fallback))
                # What came since, and what the user marked to come back to.
                kept = self.reader.later(archive.key)
                later = [message["id"] for message in archive.messages if message["id"] in kept] if kept else []
                fresh = []
                for message in reversed(archive.messages):
                    if message_sort_key(message)[0] <= mark:
                        break
                    fresh.append(message["id"])
                unread = [*later, *(item for item in reversed(fresh) if item not in kept)]
                latest = archive.messages[-1] if archive.messages else None
                members.append(
                    {
                        "service_id": archive.service_id,
                        "group_id": archive.group_id,
                        "name": str(info.get("name") or f"成员 {archive.group_id}"),
                        "avatar_url": self._avatar_url(archive.service_id, archive.group_id),
                        "count": len(archive.messages),
                        "counts": archive.counts,
                        "unread": len(unread),
                        "later": len(later),
                        "first_unread": unread[0] if unread else 0,
                        "first_later": later[0] if later else 0,
                        "latest": self._payload(archive, latest) if latest else None,
                        "first_day": japan_day(message_sort_key(archive.messages[0])[0]) if latest else "",
                    }
                )
            known = {(item["service_id"], item["group_id"]) for item in members}
            for service_id, groups in live_groups.items():
                for group in groups:
                    if (service_id, group["id"]) in known or not follows(group):
                        continue
                    thumbnail = quote(str(group.get("thumbnail") or ""), safe="")
                    members.append(
                        {
                            "service_id": service_id,
                            "group_id": group["id"],
                            "name": str(group["name"]),
                            "avatar_url": f"/api/media?url={thumbnail}" if thumbnail else "",
                            "count": 0,
                            "counts": dict.fromkeys(KINDS, 0),
                            "unread": 0,
                            "later": 0,
                            "first_unread": 0,
                            "first_later": 0,
                            "latest": None,
                            "first_day": "",
                        }
                    )
            members.sort(
                key=lambda item: (item["latest"] or {}).get("published_at", ""), reverse=True
            )
            for member in members:
                key = f"{member['service_id']}:{member['group_id']}"
                member["pinned"], member["muted"] = key in pinned, key in muted
                member["chosen_day"] = beginnings.get(key, "")
                member["backdrop"] = self.backdrops.of(key)
            return {
                "members": members,
                "connected": [service for service, groups in live_groups.items() if groups],
                "notifications": self.reader.notifications,
                "quiet_hours": self.reader.quiet_hours,
            }

    def messages(
        self,
        *,
        service_id: str = "",
        group_id: int = 0,
        kinds: Iterable[str] = (),
        text: str = "",
        before: int = 0,
        after: int = 0,
        around: int = 0,
        since: str = "",
        limit: int = 40,
    ) -> dict[str, Any]:
        """One page of messages in chronological order.

        `before`, `after` and `around` are message IDs, and `since` is a day in
        Japan; without any of them the newest page is returned.
        """
        limit = max(1, min(int(limit), MAX_PAGE_SIZE))
        wanted = set(kinds)
        if wanted - set(KINDS):
            raise DownloadError("消息类型无效")
        needle = text.strip().casefold()
        with self.lock:
            archives = (
                [self._archive(service_id, group_id)]
                if group_id
                else self._archives(service_id and get_service_profile(service_id).service_id)
            )

            def matching(archive: GroupArchive) -> list[tuple[GroupArchive, dict[str, Any]]]:
                return [
                    (archive, message)
                    for message in archive.messages
                    if (not wanted or archive.kinds[message["id"]] in wanted)
                    and (not needle or archive.contains(message, needle))
                ]

            items = list(
                heapq.merge(*map(matching, archives), key=lambda item: message_sort_key(item[1]))
            )
            start, end = max(0, len(items) - limit), len(items)
            anchor = before or after or around
            if anchor:
                position = next(
                    (index for index, item in enumerate(items) if item[1]["id"] == anchor), None
                )
                if position is None:
                    raise DownloadError("找不到这条消息")
                if before:
                    start, end = max(0, position - limit), position
                elif after:
                    start, end = position + 1, min(len(items), position + 1 + limit)
                else:
                    start = max(0, position - limit // 2)
                    end = min(len(items), start + limit)
            elif since:
                start = next(
                    (index for index, item in enumerate(items) if japan_day(message_sort_key(item[1])[0]) >= since),
                    start,
                )
                end = min(len(items), start + limit)
            result: dict[str, Any] = {
                "messages": [self._payload(*item) for item in items[start:end]],
                "has_older": start > 0,
                "has_newer": end < len(items),
                "total": len(items),
            }
            if group_id:
                result["members"] = self._senders(archives[0])
            return result

    def _senders(self, archive: GroupArchive) -> dict[str, dict[str, str]]:
        return {
            str(member["id"]): {
                "name": str(member.get("name") or ""),
                "avatar_url": self._avatar_url(
                    archive.service_id, archive.group_id, member["id"]
                ),
            }
            for member in archive.read_optional("members.json", [])
            if isinstance(member, dict) and isinstance(member.get("id"), int)
        }

    # -- by date -----------------------------------------------------------

    def _between(
        self, service_id: str, group_id: int, first: str, last: str
    ) -> Iterable[tuple[GroupArchive, dict[str, Any], str]]:
        """Messages published on these days in Japan, one member after the other."""
        service = get_service_profile(service_id).service_id
        for archive in self._archives(service):
            if group_id and archive.group_id != group_id:
                continue
            for message in archive.messages:
                day = japan_day(message_sort_key(message)[0])
                if day and first <= day <= last:
                    yield archive, message, day

    def extent(self, service_id: str, group_id: int, first: str) -> dict[str, Any]:
        """How many messages of a member there are since a day, and when the first was sent."""
        with self.lock:
            days = [day for _, _, day in self._between(service_id, group_id, first, "9999")]
        return {"count": len(days), "oldest": min(days, default="")}

    def tally(self, service_id: str, group_id: int, first: str, last: str) -> dict[str, Any]:
        """What making pictures of these days means: how many days and messages of whom,
        what has no translation yet, and what is still on the site."""
        parts: dict[tuple[int, str], set[str]] = {}
        count, bare, away = 0, 0, 0
        with self.lock:
            for archive, message, day in self._between(service_id, group_id, first, last):
                parts.setdefault((archive.group_id, day[:7]), set()).add(day)
                count += 1
                bare += bool(message.get("text") and not message.get("translation_zh"))
                key = {"photo": "file", "video": "thumbnail"}.get(archive.kinds[message["id"]], "")
                away += bool(key and self._media_url(archive, message, key).startswith("/api/"))
        return {
            "messages": count, "untranslated": bare, "away": away, "days": sum(len(days) for days in parts.values()),
            "parts": [{"group": group, "month": month, "days": len(days)} for (group, month), days in sorted(parts.items())],
        }

    def period(self, service_id: str, group_id: int, first: str, last: str) -> dict[str, Any]:
        """The messages of one member, day by day, as they are shown."""
        days: dict[str, list[dict[str, Any]]] = {}
        with self.lock:
            found = sorted(self._between(service_id, group_id, first, last), key=lambda item: message_sort_key(item[1]))
            for archive, message, day in found:
                days.setdefault(day, []).append(self._payload(archive, message))
            return {
                "days": [{"day": day, "messages": messages} for day, messages in days.items()],
                "senders": self._senders(found[0][0]) if found else {},
            }

    def calendar(self, service_id: str, group_id: int = 0) -> dict[str, int]:
        """How many messages there are on each day."""
        days: dict[str, int] = {}
        with self.lock:
            for _, _, day in self._between(service_id, group_id, "", "9999"):
                days[day] = days.get(day, 0) + 1
        return days

    def day(self, service_id: str, day: str, group_id: int = 0) -> dict[str, Any]:
        """Everything of one day, from all members in the order it arrived."""
        with self.lock:
            found = list(self._between(service_id, group_id, day, day))
            found.sort(key=lambda item: message_sort_key(item[1]))
            archives = {archive.group_id: archive for archive, _, _ in found}
            return {
                "messages": [self._payload(archive, message) for archive, message, _ in found],
                "senders": {
                    str(group): self._senders(archive) for group, archive in archives.items()
                },
            }

    def chosen(
        self, members: Iterable[dict[str, Any]], first: str = "", last: str = "", *,
        kinds: Iterable[str] = (), text: str = "", limit: int = 1, order: str = "",
    ) -> tuple[list[dict[str, Any]], int]:
        """The newest messages of some members that fit, the earliest first, and how many there are.

        The first ones ever, or any, if the order is "oldest" or "any".
        """
        wanted, needle = set(kinds), text.casefold()
        names = {(member["service_id"], member["group_id"]): member["name"] for member in members}
        with self.lock:
            found = [
                (archive, message, day)
                for service in {service for service, _ in names}
                for archive, message, day in self._between(service, 0, first, last or "9999")
                if (service, archive.group_id) in names
                and (not wanted or archive.kinds[message["id"]] in wanted)
                and (not needle or archive.contains(message, needle))
            ]
            found.sort(key=lambda item: message_sort_key(item[1]))
            return [
                self._payload(archive, message) | {"day": day, "name": names[archive.service_id, archive.group_id]}
                for archive, message, day in some(found, limit, order)
            ], len(found)

    def media_between(
        self, service_id: str, group_id: int, first: str, last: str
    ) -> list[dict[str, Any]]:
        """Every message of these days with a photo, video or voice, and what is here of it."""
        with self.lock:
            return [
                {
                    "root": archive.root,
                    "service_id": archive.service_id,
                    "group_id": archive.group_id,
                    "message": message,
                    "kind": archive.kinds[message["id"]],
                    "original": f"{message['id']}_file" in archive.media,
                    "small": str(message["id"]) in archive.small,
                }
                for archive, message, _ in self._between(service_id, group_id, first, last)
                if message.get("file")
            ]

    def find(
        self, service_id: str, group_id: int, message_id: int
    ) -> tuple[GroupArchive, dict[str, Any]]:
        with self.lock:
            archive = self._archive(service_id, group_id)
            for message in archive.messages:
                if message["id"] == message_id:
                    return archive, message
        raise DownloadError("找不到这条消息")

    # -- memories ----------------------------------------------------------

    def favorite_messages(self, service_id: str, group_id: int = 0) -> dict[str, Any]:
        """What was marked, the latest mark first."""
        service = get_service_profile(service_id).service_id
        with self.lock:
            archives = {archive.group_id: archive for archive in self._archives(service)}
            messages: dict[int, dict[int, dict[str, Any]]] = {}
            found = []
            for marked_service, group, message_id in self.favorites.newest_first():
                if marked_service != service or (group_id and group != group_id):
                    continue
                archive = archives.get(group)
                if archive and group not in messages:
                    messages[group] = {message["id"]: message for message in archive.messages}
                message = messages.get(group, {}).get(message_id)
                if message:
                    found.append(self._payload(archive, message))
            return {
                "messages": found,
                "senders": {str(group): self._senders(archives[group]) for group in messages},
            }

    def set_favorite(self, service_id: str, group_id: int, message_id: int, marked: bool) -> None:
        service = get_service_profile(service_id).service_id
        if marked:
            self.find(service, group_id, message_id)
        self.favorites.set(favorite_key(service, group_id, message_id), marked)

    def on_this_day(self, service_id: str, day: str, limit: int = 0) -> dict[str, Any]:
        """The same date in earlier years; at most `limit` messages, if given."""
        with self.lock:
            moments = []
            senders: dict[str, Any] = {}
            for label, other in same_days(day, self.calendar(service_id)):
                found = self.day(service_id, other)
                senders |= found["senders"]
                moments.append({"label": label, "day": other, "messages": found["messages"]})
        if limit:
            everything = [
                message | {"label": moment["label"], "day": moment["day"]}
                for moment in moments
                for message in moment["messages"]
            ]
            return {
                "messages": highlights(everything, limit),
                "total": len(everything),
            }
        return {"day": day, "moments": moments, "senders": senders}

    def footprint(self, service_id: str, group_id: int = 0, year: str = "") -> dict[str, Any]:
        service = get_service_profile(service_id).service_id
        with self.lock:
            archives = [
                archive
                for archive in self._archives(service)
                if not group_id or archive.group_id == group_id
            ]
            result = footprint(
                [
                    (message, archive.kinds[message["id"]], archive.group_id)
                    for archive in archives
                    for message in archive.messages
                ],
                year,
            )
            result["first_message"] = result["longest_message"] = None
            if group_id and archives and result["total"]:
                chosen = [
                    message
                    for message in archives[0].messages
                    if not year or japan_day(message_sort_key(message)[0])[:4] == year
                ]
                longest = max(chosen, key=lambda message: len(str(message.get("text") or "")))
                result["first_message"] = self._payload(archives[0], chosen[0])
                result["longest_message"] = self._payload(archives[0], longest)
            return result

    def review(self, service_id: str, group_id: int, year: str) -> dict[str, Any]:
        """One year of one member: the footprint, and what makes it worth telling."""
        with self.lock:
            archive = self._archive(service_id, group_id)
            result = self.footprint(service_id, group_id, year)
            of_year = [item for item in archive.messages if japan_day(message_sort_key(item)[0])[:4] == year]
            latest = latest_at_night(of_year)
            payloads = [self._payload(archive, item) for item in of_year if archive.kinds[item["id"]] == "photo"]
            loved = sum(favorite_key(archive.service_id, group_id, item["id"]) in self.favorites for item in of_year)
            return result | {
                "year": year,
                "photos": spread(payloads, REVIEW_PHOTOS),
                "latest_at_night": self._payload(archive, latest) if latest else None,
                "favorites": loved,
            }

    # -- changes -----------------------------------------------------------

    def set_later(self, service_id: str, group_id: int, message_id: int, wanted: bool) -> None:
        service = get_service_profile(service_id).service_id
        if wanted:
            self.find(service, group_id, message_id)
        self.reader.flag("later", favorite_key(service, group_id, message_id), wanted)

    def mark_read(self, service_id: str, group_id: int, *, everything: bool = False) -> None:
        """Up to the newest one; what was marked for later stays, unless everything is meant."""
        with self.lock:
            archive = self._archive(service_id, group_id)
            if everything:
                self.reader.forget_later(archive.key)
            if archive.messages:
                self.reader.mark_read(archive.key, message_sort_key(archive.messages[-1])[0])

    def group_info(self, service_id: str, group_id: int) -> dict[str, Any] | None:
        try:
            with self.lock:
                return self._archive(service_id, group_id).read_optional("group.json", {}) or None
        except DownloadError:
            return None

    def translate(
        self,
        service_id: str,
        group_id: int,
        message_id: int,
        translator: Callable[[str], str],
    ) -> str:
        _, message = self.find(service_id, group_id, message_id)
        original = str(message.get("text") or "").strip()
        if not original:
            raise DownloadError("这条消息没有文字")
        return self.keep_translation(service_id, group_id, message_id, translator(original))

    def translate_many(
        self, service_id: str, group_id: int, message_ids: Iterable[int], translator: Callable[[str], str]
    ) -> tuple[dict[int, str], str]:
        """The translations of some messages, kept together, and why the last failed one did not work."""
        wanted = set(message_ids)
        with self.lock:
            texts = {
                message["id"]: text for message in self._archive(service_id, group_id).messages
                if message["id"] in wanted and (text := str(message.get("text") or "").strip())
            }
        trouble = ""

        def one(item: tuple[int, str]) -> tuple[int, str]:
            nonlocal trouble
            try:
                return item[0], translator(item[1])
            except (DownloadError, BlogRssError, OSError) as exc:
                trouble = str(exc)
                return item[0], ""

        with ThreadPoolExecutor(TRANSLATED_AT_ONCE) as pool:
            found = {message_id: text for message_id, text in pool.map(one, texts.items()) if text}
        self.keep_translations(service_id, group_id, found)
        return found, trouble

    def keep_translation(self, service_id: str, group_id: int, message_id: int, translation: str) -> str:
        self.find(service_id, group_id, message_id)
        self.keep_translations(service_id, group_id, {message_id: translation})
        return translation

    def keep_translations(self, service_id: str, group_id: int, translations: dict[int, str]) -> None:
        with self.lock:
            archive = self._archive(service_id, group_id)
            messages = [message for message in archive.messages if message["id"] in translations]
        slim = []
        for message in messages:
            translated = {"translation_zh": translations[message["id"]]}
            path = archive.root / "metadata" / f"{message['id']}.json"
            if path.is_file():
                atomic_write_json(path, load_json(path) | translated)
            else:
                slim.append(message | translated)
        if slim:  # a whole month is written again for each time
            History(archive.root).add(slim)

    def set_spoken(self, service_id: str, group_id: int, message_id: int, lines: list[dict[str, Any]]) -> None:
        """Keep what is said in a voice message; without lines it is forgotten."""
        with self.lock:
            archive, _ = self.find(service_id, group_id, message_id)
            spoken = archive.spoken | {str(message_id): lines}
            if not lines:
                spoken.pop(str(message_id))
            archive.spoken = spoken
            atomic_write_json(archive.root / SPOKEN, spoken)

    # -- avatars -----------------------------------------------------------

    def avatar(self, service_id: str, group_id: int, member_id: int = 0) -> Path:
        """Local copy of a profile picture; its remote URL expires."""
        with self.lock:
            archive = self._archive(service_id, group_id)
        source = archive.read_optional("group.json", {})
        if member_id:
            source = next(
                (
                    member
                    for member in archive.read_optional("members.json", [])
                    if isinstance(member, dict) and member.get("id") == member_id
                ),
                source,
            )
        url = str(source.get("thumbnail") or "")
        directory = archive.root / "avatars"
        owner = f"member-{member_id}" if member_id else "group"
        parsed = urlparse(url)
        # The signature in the query changes every time, the path only with the picture.
        version = hashlib.sha256(parsed.path.encode("utf-8")).hexdigest()[:12]
        saved = sorted(directory.glob(f"{owner}-*"), key=lambda path: path.stat().st_mtime)
        for path in saved:
            if path.stem == f"{owner}-{version}":
                return path
        try:
            data, content_type = self.fetch(url)
        except (DownloadError, OSError):
            if saved:
                return saved[-1]
            raise FileNotFoundError(url) from None
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{owner}-{version}{safe_extension(url, content_type)}"
        path.write_bytes(data)
        return path
