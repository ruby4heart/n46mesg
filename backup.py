"""One file with everything worth keeping, and bringing it into another copy of the program.

Logins, API keys and bot tokens never leave the computer.  Bringing a file in
only adds: what is here already stays as it is.
"""

from __future__ import annotations

import errno
import gzip
import json
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
import zlib
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Callable, Iterable

import letters
import wording
from history import SUFFIX, History
from library import SPOKEN
from meets import merged as merged_meets
from nogizaka_downloader import DownloadError, atomic_write_json, load_json
from portraits import merged_index


KIND = "sakamichimsg-backup"
MANIFEST = "backup.json"
CONFIG = "config.local.json"
DATABASES = {
    # What must not be fetched, sent or shown as new again.
    "blog-rss.sqlite3": ("blog_entries", "blog_deliveries"),
    "telegram-deliveries.sqlite3": ("deliveries",),
}
LISTS = ("reader.json", "favorites.json", "wording.json", "dictionary.json", "online-words.json", "reminders.json", "meets.json")
# Where a config holds something that only belongs to one computer.
SECRETS = (
    ("watch", "translation", "api_key"),
    ("blog_rss", "translation", "api_key"),
    ("blog_rss", "server_key"),
    ("telegram", "bot_token"),
    ("telegram", "bot_console", "bot_token"),
    ("token_maintenance", "browser_path"),
)
GROUP_FILE = re.compile(r"downloads/(nogizaka|hinatazaka)/group-\d+/")
GROUP_MEDIA = re.compile(r"downloads/(?:nogizaka|hinatazaka)/group-\d+/media/")
BLOG_PICTURE = re.compile(r"downloads/blog/.+\.(?:png|jpe?g|webp|gif)", re.IGNORECASE)
PORTRAIT_INDEX = re.compile(r"downloads/portraits/[a-z]+\.json")
LETTERS = re.compile(r"downloads/(?:nogizaka|hinatazaka)/group-\d+/letters\.json")
SUBTITLES = re.compile(rf"downloads/(?:nogizaka|hinatazaka)/group-\d+/{re.escape(SPOKEN)}")
# Pictures, voices and videos are written once and never changed.
PICTURE = re.compile(r".+\.(?:jpe?g|png|webp|gif|heic|avif|mp4|mov|webm|m4a|mp3|aac|ogg|wav)", re.IGNORECASE)
SMALL_PICTURE = 400_000  # bytes; what the program makes smaller itself stays below
UNFINISHED = (".part", ".tmp", ".damaged")
# Always replaced as a whole and never changed, so that two folders can share them.
SHARED = re.compile(r"downloads/(?:[a-z]+/)?group-\d+/(?:media|metadata|small|letters)/|speech/")
# The first versions had no folder for each site.
FIRST_LAYOUT = re.compile(r"downloads/(?=group-\d+/)")


def _saved(path: Path, default: Any) -> Any:
    try:
        value = load_json(path)
    except (OSError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


def without_secrets(config: dict[str, Any]) -> dict[str, Any]:
    config = json.loads(json.dumps(config))
    for *path, name in SECRETS:
        section = config
        for step in path:
            section = section.get(step) if isinstance(section, dict) else None
        if isinstance(section, dict):
            section.pop(name, None)
    return config


def _files(root: Path) -> Iterable[tuple[Path, str, int, bool]]:
    """Every file with its name, its size, and whether it is an original."""
    for path in sorted((root / "downloads").rglob("*")):
        name = path.relative_to(root).as_posix()
        if name.endswith(UNFINISHED) or not path.is_file():
            continue
        try:
            length = path.stat().st_size
        except OSError:
            continue  # just being replaced
        large = length > SMALL_PICTURE and bool(BLOG_PICTURE.fullmatch(name))
        yield path, name, length, large or bool(GROUP_MEDIA.match(name))


def pictures(root: Path, *, originals: bool) -> list[tuple[Path, str, int]]:
    """Every picture, voice and video with its name and its size."""
    return [
        (path, name, length) for path, name, length, original in _files(root)
        if PICTURE.fullmatch(name) and (originals or not original)
    ]


def size(root: Path) -> dict[str, int]:
    """How many bytes a backup takes, and how many more with the original pictures."""
    total = {"small": 0, "originals": 0}
    for _, _, length, original in _files(root):
        total["originals" if original else "small"] += length
    return total


def write(
    root: Path, target: Path, *, originals: bool, version: str, nickname: str = "", beside: bool = False
) -> dict[str, int]:
    """Write the backup; the program goes on working in the meantime.

    With ``beside`` the pictures are left out, as they are kept in a folder next to it.
    """
    counts = {"messages": 0, "members": 0, "files": 0}
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        members = set()
        for path, name, _, original in _files(root):
            if (original and not originals) or (beside and PICTURE.fullmatch(name)):
                continue
            try:
                data = path.read_bytes()
            except FileNotFoundError:
                continue  # replaced or removed since it was listed
            if name.endswith(SUFFIX):
                try:
                    counts["messages"] += gzip.decompress(data).count(b"\n") + 1
                except (OSError, EOFError, zlib.error) as exc:
                    print(f"没有放进备份，这个文件已经读不出来：{name}（{exc}）")
                    continue  # it would keep all the others from coming back
            packed = not name.endswith((".json", ".html", ".txt"))
            archive.writestr(name, data, zipfile.ZIP_STORED if packed else zipfile.ZIP_DEFLATED)
            counts["files"] += 1
            if found := GROUP_FILE.match(name):
                members.add(found[0])
        counts["members"] = len(members)
        for name in LISTS:
            if (root / "state" / name).is_file():
                archive.write(root / "state" / name, f"state/{name}")
        for name in DATABASES:
            source, copy = root / "state" / name, target.with_name(f"{target.name}.{name}")
            if not source.is_file():
                continue
            try:
                with closing(sqlite3.connect(source, timeout=30)) as here, closing(sqlite3.connect(copy)) as there:
                    here.backup(there)
                archive.write(copy, f"state/{name}")
            finally:
                copy.unlink(missing_ok=True)
        config = without_secrets(_saved(root / CONFIG, {}))
        archive.writestr(CONFIG, json.dumps(config, ensure_ascii=False))
        manifest = {
            "kind": KIND, "format": 1, "version": version, "nickname": nickname,
            "created": datetime.now(timezone.utc).isoformat(), "originals": originals, "beside": beside, **counts,
        }
        archive.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False))
    return counts


def _open(source: Path) -> tuple[zipfile.ZipFile, dict[str, Any]]:
    try:
        archive = zipfile.ZipFile(source)
        manifest = json.loads(archive.read(MANIFEST))
        if manifest["kind"] != KIND:
            raise KeyError("kind")
    except (zipfile.BadZipFile, zlib.error, KeyError, ValueError, TypeError) as exc:
        raise DownloadError("这不是 sakamichimsg 的备份文件，或者文件不完整") from exc
    if manifest.get("format") != 1:
        archive.close()
        raise DownloadError("这个备份来自更新的版本，请先更新程序")
    return archive, manifest


def about(source: Path) -> dict[str, Any]:
    """What a backup says of itself; an error if it is none."""
    archive, manifest = _open(source)
    archive.close()
    return manifest


def is_whole(source: Path) -> bool:
    """Reads the file from its beginning to its end."""
    try:
        archive, _ = _open(source)
        with closing(archive):
            return archive.testzip() is None
    except (DownloadError, zipfile.BadZipFile, zlib.error, EOFError, OSError):
        return False


def _inside(name: str) -> bool:
    path = PurePosixPath(name)
    return (
        name.startswith("downloads/") and not path.is_absolute()
        and ".." not in path.parts and "\\" not in name and ":" not in name
    )


def _put(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(path)


class PackedSource:
    """The content of a backup file."""

    def __init__(self, archive: zipfile.ZipFile) -> None:
        self.archive = archive
        self.names = [name for name in archive.namelist() if not name.endswith("/")]

    def read(self, name: str) -> bytes:
        return self.archive.read(name)

    def put(self, name: str, target: Path) -> None:
        _put(target, self.archive.read(name))

    def copy_database(self, name: str, copy: Path) -> None:
        copy.write_bytes(self.archive.read(name))

    def passes_over(self, name: str, reason: Exception) -> bool:
        return False  # it was checked as a whole before anything was changed


class FolderSource:
    """The data of another copy of the program, which stays as it is."""

    def __init__(self, folder: Path, root: Path) -> None:
        self.folder = folder
        self.places: dict[str, Path] = {}
        self.sizes: dict[str, int] = {}
        for path, name, length, _ in _files(folder):
            name = FIRST_LAYOUT.sub("downloads/nogizaka/", name)
            if name not in self.places:
                self.places[name], self.sizes[name] = path, length
        for path in [folder / CONFIG, *(folder / "state" / name for name in (*LISTS, *DATABASES))]:
            if path.is_file():
                self.places[path.relative_to(folder).as_posix()] = path
        # Within one disk a file can have two places without taking up more room.
        self.shares = folder.stat().st_dev == root.stat().st_dev
        self.missed = 0

    @property
    def names(self) -> list[str]:
        return list(self.places)

    def room(self, root: Path) -> int:
        """How many bytes the files take up that have to be copied."""
        return sum(
            length for name, length in self.sizes.items()
            if not (self.shares and SHARED.match(name)) and not (root / name).exists()
        )

    def read(self, name: str) -> bytes:
        return self.places[name].read_bytes()

    def put(self, name: str, target: Path) -> None:
        place(self.places[name], target, share=self.shares and bool(SHARED.match(name)))

    def copy_database(self, name: str, copy: Path) -> None:
        copy.unlink(missing_ok=True)
        copy_database(self.places[name], copy)

    def passes_over(self, name: str, reason: Exception) -> bool:
        """One damaged file must not keep all the others from coming."""
        if isinstance(reason, OSError) and (reason.errno == errno.ENOSPC or getattr(reason, "winerror", 0) == 112):
            return False
        print(f"没有带过来：{name}（{reason}）")
        self.missed += 1
        return True


def place(source: Path, target: Path, *, share: bool) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if share:
        try:
            os.link(source, target)
            return
        except OSError:
            pass  # not every kind of disk can do that
    temporary = target.with_name(target.name + ".tmp")
    shutil.copyfile(source, temporary)  # not its attributes: a file may be write-protected there
    moment = source.stat()
    os.utime(temporary, ns=(moment.st_atime_ns, moment.st_mtime_ns))
    temporary.replace(target)


def copy_database(source: Path, target: Path) -> None:
    """With what is still in its journal; what was in the target is gone afterwards."""
    # SQLite leaves files beside a database even when it only reads it, so it gets a copy.
    with tempfile.TemporaryDirectory(dir=target.parent, ignore_cleanup_errors=True) as folder:
        copy = Path(folder) / source.name
        for ending in ("", "-wal", "-journal"):
            part = source.with_name(source.name + ending)
            if part.is_file():
                shutil.copyfile(part, copy.with_name(part.name))
        with closing(sqlite3.connect(copy)) as there, closing(sqlite3.connect(target, timeout=30)) as here:
            there.backup(here)


def fill_database(source: Path, target: Path) -> None:
    """Take over the tables that are still empty here."""
    names = "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    with closing(sqlite3.connect(source)) as there, closing(sqlite3.connect(target, timeout=30)) as here:
        both = {row[0] for row in there.execute(names)} & {row[0] for row in here.execute(names)}
        empty = [name for name in both if not here.execute(f"SELECT 1 FROM {name} LIMIT 1").fetchone()]
    for name in empty:
        _merge_rows(source, target, name)


def _merge_rows(source: Path, target: Path, table: str, change: Any = None) -> int:
    """Add the rows that are not in the target yet."""
    if not target.is_file():
        return 0
    with closing(sqlite3.connect(source)) as there, closing(sqlite3.connect(target, timeout=30)) as here:
        there.row_factory = sqlite3.Row
        known = {row[1] for row in here.execute(f"PRAGMA table_info({table})")}
        added = 0
        for row in there.execute(f"SELECT * FROM {table}"):
            values = {name: row[name] for name in row.keys() if name in known}
            if change:
                values = change(values)
            names = ", ".join(values)
            marks = ", ".join("?" * len(values))
            added += here.execute(
                f"INSERT OR IGNORE INTO {table} ({names}) VALUES ({marks})", list(values.values())
            ).rowcount
        here.commit()
        return added


def merged_reader(here: dict[str, Any], there: dict[str, Any]) -> dict[str, Any]:
    marks = dict(there.get("read") or {})
    for key, moment in (here.get("read") or {}).items():
        marks[key] = max(str(moment), str(marks.get(key, "")))
    beginnings = (there.get("beginnings") or {}) | (here.get("beginnings") or {})
    backdrops = (there.get("backdrops") or {}) | (here.get("backdrops") or {})
    merged = there | here | {"read": marks, "beginnings": beginnings, "backdrops": backdrops}
    for name in ("pinned", "muted", "later", "seen"):
        merged[name] = list(dict.fromkeys([*(here.get(name) or []), *(there.get(name) or [])]))
    return merged


def merged_config(here: dict[str, Any], there: dict[str, Any]) -> dict[str, Any]:
    """The settings of the backup with the logins of this computer."""
    merged = here | without_secrets(there)
    for *path, name in SECRETS:
        source = here
        for step in path:
            source = source.get(step) if isinstance(source, dict) else None
        if isinstance(source, dict) and source.get(name):
            target = merged
            for step in path:
                target = target.setdefault(step, {})
            target[name] = source[name]
    watch = merged.get("watch")
    if isinstance(watch, dict):
        # Without a key or a bot every new message would end up as a failure.
        if not (watch.get("translation") or {}).get("api_key"):
            watch["translation"] = (watch.get("translation") or {}) | {
                "enabled": False, "require_translation": False,
            }
        if not (merged.get("telegram") or {}).get("bot_token"):
            watch["send_telegram"] = False
    return merged


def add_files(
    root: Path, source: PackedSource | FolderSource, added: dict[str, int], step: Callable[[str], None] | None = None
) -> None:
    """Everything below downloads/: messages, pictures, blogs."""
    for name in source.names:
        if step:
            step(name)
        if not _inside(name):
            continue
        try:
            _add_file(root, source, name, added)
        except (OSError, EOFError, ValueError, zlib.error) as exc:
            if not source.passes_over(name, exc):
                raise


def _add_file(root: Path, source: PackedSource | FolderSource, name: str, added: dict[str, int]) -> None:
    target = root / name
    group = GROUP_FILE.match(name)
    if group and name.endswith(SUFFIX) and target.is_file():
        lines = gzip.decompress(source.read(name)).split(b"\n")
        history = History(root / group[0])
        known = {item["id"] for item in history.read(target.name.removesuffix(SUFFIX))}
        messages = [json.loads(line) for line in lines if line]
        added["messages"] += history.add(item for item in messages if item.get("id") not in known)
    elif PORTRAIT_INDEX.fullmatch(name) and target.is_file():
        both = merged_index(_saved(target, {}), json.loads(source.read(name)))
        atomic_write_json(target, both)
    elif LETTERS.fullmatch(name) and target.is_file():
        atomic_write_json(target, letters.merged(_saved(target, {}), json.loads(source.read(name))))
    elif SUBTITLES.fullmatch(name) and target.is_file():
        atomic_write_json(target, json.loads(source.read(name)) | _saved(target, {}))
    elif not target.exists():
        if group and name.endswith("/history/state.json"):
            # Only says something about the months it was written with.
            if any((root / group[0] / "history").glob(f"*{SUFFIX}")):
                return
        source.put(name, target)
        added["files"] += 1
        if group and name.endswith(SUFFIX):
            added["messages"] += gzip.decompress(source.read(name)).count(b"\n") + 1


def add_lists(
    root: Path, source: PackedSource | FolderSource, added: dict[str, int], *, source_leads: bool = False
) -> dict[str, Any]:
    """What was read, marked, noted and sent; gives back the settings of the source.

    Where both sides say something different, this folder is right unless the
    source leads.
    """
    state = root / "state"
    for name in (f"state/{item}" for item in DATABASES):
        if name not in source.names:
            continue
        copy = state / f"{Path(name).name}.adding"
        source.copy_database(name, copy)
        try:
            for table in DATABASES[Path(name).name]:
                change = (lambda values: _here(root, values)) if table == "blog_entries" else None
                count = _merge_rows(copy, root / name, table, change)
                if table == "blog_entries":
                    added["articles"] = count
        finally:
            copy.unlink(missing_ok=True)

    def from_source(name: str, default: Any) -> Any:
        if name not in source.names:
            return default
        value = json.loads(source.read(name))
        return value if isinstance(value, type(default)) else default

    def sides(name: str, default: Any) -> tuple[Any, Any]:
        """The side that is right in doubt, and the other one."""
        both = _saved(state / name, default), from_source(f"state/{name}", default)
        return both[::-1] if source_leads else both

    atomic_write_json(state / "reader.json", merged_reader(*sides("reader.json", {})))
    words = [wording.understood(*(side or None for side in pair)) for pair in zip(sides("dictionary.json", {}), sides("wording.json", {}))]
    if any(any(side.values()) for side in words):
        atomic_write_json(state / "dictionary.json", wording.merged(*words))
    for name in ("favorites.json", "wording.json", "online-words.json"):
        right, other = sides(name, {})
        if right or other:
            atomic_write_json(state / name, other | right)
    right, other = sides("reminders.json", [])
    reminders = {item["id"]: item for item in [*other, *right] if isinstance(item, dict) and item.get("id")}
    atomic_write_json(state / "reminders.json", list(reminders.values()))
    if there := from_source("state/meets.json", {}):
        here = load_json(state / "meets.json") if (state / "meets.json").is_file() else {}
        atomic_write_json(state / "meets.json", merged_meets(here, there))
    return from_source(CONFIG, {})


def read_in(root: Path, source: Path) -> dict[str, Any]:
    """Add the content of a backup; gives back what the user is told about it.

    The merged settings are part of the answer: their file has a lock of its own.
    """
    archive, manifest = _open(source)
    added = {"messages": 0, "files": 0, "articles": 0}
    with closing(archive):
        try:
            damaged = archive.testzip()
        except (zipfile.BadZipFile, zlib.error, EOFError, OSError):
            damaged = "?"
        if damaged:
            raise DownloadError("这个备份文件损坏了，什么都没有改动。请换一份，或重新备份一次")
        packed = PackedSource(archive)
        add_files(root, packed, added)
        config = add_lists(root, packed, added)
        return added | {
            "created": manifest.get("created", ""),
            "nickname": str(manifest.get("nickname") or ""),
            "beside": bool(manifest.get("beside")),
            "config": config,
        }


def _here(root: Path, article: dict[str, Any]) -> dict[str, Any]:
    """Point an article at this computer's folder; nothing of it is to be sent again."""
    if article.get("archive_directory"):
        # The other computer may have been one with Windows. Its user's name can be "downloads" too.
        parts = PureWindowsPath(article["archive_directory"]).parts
        folders = [place for place, part in enumerate(parts) if part == "downloads"]
        if folders:
            article["archive_directory"] = str(root.joinpath(*parts[folders[-1]:]))
        else:
            article["archive_directory"] = ""
    article["page_paths_json"] = "[]"
    if article.get("status") in {"pending", "processing", "failed"}:
        article["status"] = "baseline"
    return article
