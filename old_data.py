"""Finding what earlier versions have saved, and bringing it to where the data is now.

Up to version 1.12.1 the portable program kept everything beside its executable.
A new version in a new folder therefore began with nothing, while messages and
settings were still in the folder of the old one.  Nothing is taken away from
there: files are copied, or shared where both places are on the same disk.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import shutil
import sqlite3
import struct
import tempfile
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Any

import autostart
import backup
from app_paths import APP_NAME
from history import japan_day
from library import MessageLibrary
from nogizaka_downloader import DownloadError, atomic_write_json, load_json
from secure_store import DPAPI_SECRET_MARKER, TokenStoreError, TokenVault


CONFIG = backup.CONFIG
STATE_FILE = "old-data.json"
TOKENS = "message-tokens.dpapi.json"
SECRETS = "translation-secrets.dpapi.json"
MARKS = (TOKENS, "reader.json", "blog-rss.sqlite3", "watch-state.json")
GROUPS = ("downloads/nogizaka", "downloads/hinatazaka", "downloads")
# The first version whose folder began empty beside an older one with everything.
STARTED_EMPTY = "1.12.1"
# Browser profiles are open while the program runs, so they change places at the next start.
PROFILES = ("webview", "browser-profile")
WAITING = "next"
# Can be made again, is written anew by every copy, or belongs to this module.
NOT_TAKEN = {*PROFILES, WAITING, "before", "clipboard", "window.json", STATE_FILE}
SKIPPED = {
    "windows", "programdata", "$windows.~bt", "$windows.~ws", "windows.old", "system volume information",
    "recovery", "perflogs", "msocache", "appdata", "node_modules", "_internal", "__pycache__", "site-packages",
}
DEPTH = 6
SECONDS = 60
SPARE = 500_000_000  # bytes to leave free on the disk


def _json(path: Path, default: Any) -> Any:
    try:
        value = load_json(path)
    except (OSError, ValueError):
        return default
    return value if isinstance(value, type(default)) else default


def holds_data(folder: Path) -> bool:
    """Whether the program has kept its data in this folder."""
    try:
        if any((folder / "state" / name).is_file() for name in MARKS):
            return (folder / CONFIG).is_file() or (folder / "downloads").is_dir() or (folder / "state" / TOKENS).is_file()
        return any(path.is_dir() for name in GROUPS for path in (folder / name).glob("group-*"))
    except OSError:
        return False


def tokens(folder: Path) -> dict[str, str]:
    found = _json(folder / "state" / TOKENS, {}).get("tokens")
    return found if isinstance(found, dict) else {}


def in_use(root: Path) -> bool:
    """Whether there is anything here that the user would miss."""
    if tokens(root) or any(_json(root / "state" / name, {}) for name in ("favorites.json", "meets.json")):
        return True
    return bool(MessageLibrary(root / "downloads", root / "state" / "reader.json", None).holdings()["messages"])


def last_use(folder: Path) -> float:
    """When settings or a login were last saved."""
    moments = []
    for path in (folder / CONFIG, folder / "state" / TOKENS):
        try:
            moments.append(path.stat().st_mtime)
        except OSError:
            pass
    return max(moments, default=0.0)


def began_empty(folder: Path, version: str) -> bool:
    """Whether everything in it was fetched by that one version, and not taken over from an older one."""
    if version != STARTED_EMPTY:
        return False
    try:
        installed = (folder / f"{APP_NAME}.exe").stat().st_mtime
        places = [folder / "state", *(path for name in GROUPS for path in (folder / name).glob("group-*/*") if path.is_dir())]
        return not any(
            path.stat().st_mtime < installed for place in places if place.is_dir() for path in place.iterdir()
        )
    except OSError:
        return False


def program_version(folder: Path) -> str:
    """Of the executable in a folder, as "1.11.1"."""
    path = folder / f"{APP_NAME}.exe"
    if os.name != "nt" or not path.is_file():
        return ""
    library = ctypes.WinDLL("version")
    length = library.GetFileVersionInfoSizeW(str(path), None)
    data = ctypes.create_string_buffer(length)
    if not length or not library.GetFileVersionInfoW(str(path), 0, length, data):
        return ""
    found, size = ctypes.c_void_p(), ctypes.c_uint()
    if not library.VerQueryValueW(data, "\\", ctypes.byref(found), ctypes.byref(size)) or size.value < 16:
        return ""
    high, low = struct.unpack_from("<II", ctypes.string_at(found, 16), 8)
    return f"{high >> 16}.{high & 0xFFFF}.{low >> 16}"


# ---------- where to look ----------


def _registry_names(key: str) -> Iterator[tuple[str, Any]]:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as opened:
            for index in range(winreg.QueryInfoKey(opened)[1]):
                name, value, _ = winreg.EnumValue(opened, index)
                yield name, value
    except OSError:
        return


def _registry_keys(key: str) -> list[str]:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as opened:
            return [winreg.EnumKey(opened, index) for index in range(winreg.QueryInfoKey(opened)[0])]
    except OSError:
        return []


def remembered() -> list[Path]:
    """Folders from which Windows has started the program before."""
    if os.name != "nt":
        return []
    programs = [autostart.registered()]
    # Names of programs that were started, as "C:\\folder\\program.exe.FriendlyAppName".
    shell = r"Software\Classes\Local Settings\Software\Microsoft\Windows\Shell\MuiCache"
    programs += [name.rpartition(".")[0] for name, _ in _registry_names(shell)]
    # Programs that have had an icon beside the clock, since Windows 11.
    icons = r"Control Panel\NotifyIconSettings"
    for key in _registry_keys(icons):
        programs += [str(value) for name, value in _registry_names(rf"{icons}\{key}") if name == "ExecutablePath"]
    folders = [
        Path(program).parent for program in programs
        if program and PureWindowsPath(program).name.lower().startswith(APP_NAME) and Path(program).is_absolute()
    ]
    return list(dict.fromkeys(folders))


def drives() -> list[Path]:
    """The disks of this computer, without network and optical drives."""
    if os.name != "nt":
        return []
    removable, fixed = 2, 3
    kind = ctypes.windll.kernel32.GetDriveTypeW
    return [Path(drive) for drive in os.listdrives() if kind(drive) in {removable, fixed}]


def usual_places() -> list[Path]:
    """Where people unpack things, and the disks."""
    home = Path.home()
    cloud = [Path(value) for name in ("OneDrive", "OneDriveConsumer") if (value := os.environ.get(name))]
    likely = [base / name for base in (home, *cloud) for name in ("Desktop", "Downloads", "Documents")]
    return [*likely, home, Path(tempfile.gettempdir()), *drives()]


def bins() -> list[tuple[Path, str]]:
    """Folders in the recycle bin, and where each of them used to be."""
    found = []
    for drive in drives():
        try:
            owners = [path for path in (drive / "$Recycle.Bin").iterdir() if path.is_dir()]
        except OSError:
            continue
        for owner in owners:
            try:
                entries = [path for path in owner.iterdir() if path.name.startswith("$R") and path.is_dir()]
            except OSError:
                continue  # that of somebody else
            for entry in entries:
                found.append((entry, _former_place(entry.with_name("$I" + entry.name[2:]))))
    return found


def _former_place(note: Path) -> str:
    try:
        data = note.read_bytes()
        version, = struct.unpack_from("<q", data)
        return data[28 if version == 2 else 24:].decode("utf-16-le").split("\0")[0]
    except (OSError, struct.error, UnicodeDecodeError):
        return ""


def search(starts: Iterable[Path], until: float, depth: int = DEPTH) -> Iterator[Path]:
    """Folders with data, the nearest first."""
    seen: set[str] = set()
    waiting = deque((start, 0) for start in starts)
    while waiting and time.monotonic() < until:
        folder, level = waiting.popleft()
        key = os.path.normcase(folder)
        if key in seen:
            continue
        seen.add(key)
        try:
            with os.scandir(folder) as found:
                inside = [entry for entry in found if entry.is_dir(follow_symlinks=False) and not entry.is_junction()]
        except OSError:
            continue
        if {entry.name for entry in inside} & {"state", "downloads"} and holds_data(folder):
            yield folder
        elif level < depth:
            waiting.extend(
                (Path(entry.path), level + 1) for entry in inside
                if not entry.name.startswith((".", "$")) and entry.name.lower() not in SKIPPED
            )


# ---------- bringing it here ----------


def _wins(left: Any, right: Any) -> Any:
    """Settings of two sides; the right one counts, unless it says nothing."""
    if isinstance(left, dict) and isinstance(right, dict):
        return left | {name: _wins(left.get(name), value) for name, value in right.items()}
    return left if right in ("", None, [], {}) and left is not None else right


def relocate(root: Path) -> None:
    """Articles, and what waits for QQ, know the full path of their pictures."""
    def here(place: str) -> str:
        parts = PureWindowsPath(place).parts
        folders = [index for index, part in enumerate(parts) if part == "downloads"]
        return str(root.joinpath(*parts[folders[-1]:])) if folders else place

    waiting = root / "state" / "qq-bot.sqlite3"
    if waiting.is_file():
        with closing(sqlite3.connect(waiting, timeout=30)) as database:
            if database.execute("SELECT 1 FROM sqlite_master WHERE name = 'jobs'").fetchone():
                for number, place in database.execute("SELECT id, path FROM jobs WHERE path != ''").fetchall():
                    database.execute("UPDATE jobs SET path = ? WHERE id = ?", (here(place), number))
                database.commit()
    path = root / "state" / "blog-rss.sqlite3"
    if not path.is_file():
        return
    with closing(sqlite3.connect(path, timeout=30)) as database:
        rows = database.execute("SELECT rowid, archive_directory, page_paths_json FROM blog_entries").fetchall()
        for number, directory, pages in rows:
            try:
                pages = json.dumps([here(str(page)) for page in json.loads(pages or "[]")], ensure_ascii=False)
            except (ValueError, TypeError):
                pages = "[]"
            database.execute(
                "UPDATE blog_entries SET archive_directory = ?, page_paths_json = ? WHERE rowid = ?",
                (here(directory) if directory else "", pages, number),
            )
        database.commit()


def _readable(path: Path) -> tuple[dict[str, str], list[str]]:
    """What this account can decrypt, and the names of what it cannot.

    Windows only opens these for the account that saved them.  After it was
    installed again, or on another computer, they are of no use.
    """
    vault, kept, lost = TokenVault(path), {}, []
    saved = _json(path, {}).get("tokens")
    for name, value in (saved if isinstance(saved, dict) else {}).items():
        try:
            vault.load(name)
            kept[name] = value
        except TokenStoreError:
            lost.append(name)
    return kept, lost


def _without_locked(settings: dict[str, Any], kept: Iterable[str]) -> dict[str, Any]:
    """A key that cannot be read must not stand in the settings as if it could."""
    settings = json.loads(json.dumps(settings))
    for section, name in (("watch", "watch_translation"), ("blog_rss", "blog_translation")):
        translation = (settings.get(section) or {}).get("translation") or {}
        if translation.get("api_key") == DPAPI_SECRET_MARKER and name not in kept:
            translation |= {"api_key": "", "enabled": False, "require_translation": False}
    feeds = settings.get("blog_rss") or {}
    if feeds.get("server_key") == DPAPI_SECRET_MARKER and "rss_server_key" not in kept:
        feeds["server_key"] = ""
    return settings


def _tree(source: Path, *, without_caches: bool = False) -> Iterator[tuple[Path, Path]]:
    """Every file with its place below the folder."""
    for folder, names, files in os.walk(source):
        if without_caches:
            names[:] = [name for name in names if "cache" not in name.lower() and name != "Crashpad"]
        for name in files:
            path = Path(folder, name)
            yield path, path.relative_to(source)


def bring(root: Path, folder: Path, step: Callable[[int, int], None], held: Any) -> dict[str, Any]:
    """Add everything from another folder to this one.

    held() gives a context in which no other part of the program changes the
    lists of the user.  Running it again after an interruption goes on.
    """
    fresh = not in_use(root) or _json(root / "state" / STATE_FILE, {}).get("began") == str(folder)
    leads = fresh or last_use(folder) > last_use(root)
    moment = max(last_use(folder), 0.0 if fresh else last_use(root))
    source = backup.FolderSource(folder, root)
    speech = [] if any(_tree(root / "speech")) else [
        (path, Path("speech") / name) for path, name in _tree(folder / "speech")
    ]
    room = source.room(root) + (0 if source.shares else sum(path.stat().st_size for path, _ in speech))
    free = shutil.disk_usage(root).free
    if room + SPARE > free:
        raise DownloadError(
            f"{root.drive or '这个'} 盘空间不够：需要约 {room / 1e9:.1f} GB，现在只剩 {free / 1e9:.1f} GB。腾出空间后再试一次"
        )
    remember(root, began=str(folder) if fresh else None)
    done, total = 0, len(source.names) + len(speech)

    def advance(_name: str = "") -> None:
        nonlocal done
        done += 1
        step(done, total)

    added = {"messages": 0, "files": 0, "articles": 0}
    backup.add_files(root, source, added, advance)
    for path, name in speech:
        backup.place(path, root / name, share=source.shares)
        advance()
    with held():
        _bring_state(root, folder, source, added, fresh=fresh, leads=leads)
        # So that the next folder is compared with when this was used, not with today.
        for path in (root / CONFIG, root / "state" / TOKENS):
            if path.is_file() and moment:
                os.utime(path, (moment, moment))
    if leads:
        _bring_profiles(root / "state" / WAITING, folder / "state")
    remember(root, began=None)
    return added | {"missed": source.missed}


def _bring_state(
    root: Path, folder: Path, source: backup.FolderSource, added: dict[str, int], *, fresh: bool, leads: bool
) -> None:
    here, there = root / "state", folder / "state"
    before = here / "before" / f"{datetime.now():%Y%m%d-%H%M%S}"
    if leads and not fresh:  # keep what is about to be replaced
        for path in [root / CONFIG, *here.glob("*.json")]:
            if path.is_file():
                backup.place(path, before / path.name, share=False)
    if fresh:
        # Nothing but what this start has fetched by itself.
        for path in there.glob("*.sqlite3"):
            backup.copy_database(path, here / path.name)
    settings = backup.add_lists(root, source, added, source_leads=leads)
    for name in (TOKENS, SECRETS):
        ours = _json(here / name, {}).get("tokens") or {}
        theirs, lost = _readable(there / name)
        added["locked"] = added.get("locked", 0) + len(lost)
        if theirs:
            atomic_write_json(here / name, {"version": 1, "tokens": ours | theirs if leads else theirs | ours})
        if name == SECRETS:
            settings = _without_locked(settings, theirs)
    own = _json(root / CONFIG, {})
    if settings:
        atomic_write_json(root / CONFIG, _wins(own, settings) if leads else _wins(settings, own))
    known = {*NOT_TAKEN, *backup.LISTS, TOKENS, SECRETS}
    for path in there.iterdir() if there.is_dir() else ():
        if path.name in known or path.name.endswith((".log", ".tmp", "-wal", "-shm")):
            continue
        new = not (here / path.name).exists()
        if path.suffix == ".sqlite3":
            if new:
                backup.copy_database(path, here / path.name)
            elif not fresh and path.name not in backup.DATABASES:
                backup.copy_database(path, here / "adding.tmp")
                backup.fill_database(here / "adding.tmp", here / path.name)
                (here / "adding.tmp").unlink()
        elif path.is_file() and (new or (leads and path.suffix == ".json")):
            backup.place(path, here / path.name, share=False)
        elif path.is_dir():
            for file, name in _tree(path):
                if not (here / path.name / name).exists():
                    backup.place(file, here / path.name / name, share=False)
    relocate(root)


def _bring_profiles(waiting: Path, there: Path) -> None:
    for name in PROFILES:
        shutil.rmtree(waiting / name, ignore_errors=True)
        for file, place in _tree(there / name, without_caches=True):
            try:
                backup.place(file, waiting / name / place, share=False)
            except OSError as exc:  # a browser that is still open; the login can be repeated
                print(f"没有带过来：{file.name}（{exc}）")


def settle(root: Path, patience: float = 10.0) -> None:
    """Before anything is open: put the browser profiles that were brought in place."""
    waiting = root / "state" / WAITING
    until = time.monotonic() + patience
    for name in PROFILES:
        if not (waiting / name).is_dir():
            continue
        target = root / "state" / name
        while True:
            try:
                if target.exists():
                    shutil.rmtree(target)  # may still be held by the window that has just closed
                (waiting / name).replace(target)
                break
            except OSError as exc:
                if time.monotonic() > until:
                    print(f"暂时无法放好 {name}：{exc}")
                    return
                time.sleep(0.5)
    shutil.rmtree(waiting, ignore_errors=True)


def remember(root: Path, **values: Any) -> None:
    path = root / "state" / STATE_FILE
    atomic_write_json(path, {name: value for name, value in (_json(path, {}) | values).items() if value is not None})


# ---------- for the page ----------


class OldData:
    """What was found, and the work of bringing it here."""

    def __init__(self, root: Path, program: Path, held: Any) -> None:
        self.root = root
        self.program = program
        self.held = held
        self.lock = threading.RLock()
        self.places: dict[str, dict[str, Any]] = {}
        self.gone: list[str] = []
        self.searching = False
        self.work: dict[str, Any] | None = None
        self.news: dict[str, Any] | None = None
        self.used = False
        # Set by the desktop program.
        self.start_again: Callable[[], None] | None = None
        self.found: Callable[[], None] | None = None
        # Where the data was before the user chose another folder, and copies that a move has left.
        self.former: Callable[[], list[Path]] = list
        self.copies: Callable[[], list[Path]] = list

    @property
    def is_busy(self) -> bool:
        return bool(self.work and self.work["state"] == "busy")

    def _saved(self) -> dict[str, Any]:
        return _json(self.root / "state" / STATE_FILE, {})

    def _answered(self) -> dict[str, str]:
        answered = self._saved().get("answered")
        return answered if isinstance(answered, dict) else {}

    def look_at(self, folder: Path, former: str = "") -> dict[str, Any] | None:
        """Add a folder to what is offered, if there is something in it."""
        try:
            folder = folder.resolve()
            if folder in {place.resolve() for place in (self.root, *self.copies())} or not holds_data(folder):
                return None
            saved = MessageLibrary(folder / "downloads", folder / "state" / "reader.json", None).holdings()
        except OSError:
            return None
        signed_in = bool(tokens(folder))
        lists = any(_json(folder / "state" / name, {}) for name in ("favorites.json", "meets.json"))
        if not (saved["messages"] or signed_in or lists):
            return None
        used = last_use(folder)
        version = program_version(folder)
        place = {
            "id": hashlib.sha256(os.path.normcase(folder).encode("utf-8", "surrogatepass")).hexdigest()[:16],
            "path": str(folder),
            "shown": former or str(folder),
            "deleted": bool(former),
            "version": version,
            "began_empty": began_empty(folder, version),
            "messages": saved["messages"],
            "members": saved["members"],
            "newest": japan_day(saved["newest"]) if saved["newest"] else "",
            "signed_in": signed_in,
            "used": datetime.fromtimestamp(used, timezone.utc).isoformat() if used else "",
        }
        with self.lock:
            self.places[place["id"]] = place
        return place

    def choose(self, folder: Path) -> None:
        """A folder that the user points at, which may be the one around it."""
        found = [self.look_at(place) for place in search([folder], time.monotonic() + 10, depth=3)]
        if not any(found):
            raise DownloadError("这个文件夹里没有 sakamichimsg 的消息。请选旧版 sakamichimsg.exe 所在的文件夹")

    def search(self, *, thorough: bool) -> None:
        """Look in the background; a thorough search also goes through the disks."""
        with self.lock:
            if self.searching or self.work:
                return
            self.searching = True
        self.used = in_use(self.root)
        threading.Thread(target=self._search, args=(thorough,), name="sakamichimsg-old-data", daemon=True).start()

    def _search(self, thorough: bool) -> None:
        try:
            known = remembered()
            self.gone = [str(folder) for folder in known if not folder.is_dir()]
            for folder in (self.program, *self.former(), *known):
                self.look_at(folder)
            around = [self.program.parent, self.program.parent.parent]
            until = time.monotonic() + SECONDS
            for folder in search(around, until, depth=2):
                self.look_at(folder)
            if thorough:
                for deleted, former in bins():
                    for folder in search([deleted], until, depth=3):
                        below = folder.relative_to(deleted)
                        self.look_at(folder, str(PureWindowsPath(former or "回收站", *below.parts)))
                for folder in search(usual_places(), until):
                    self.look_at(folder)
                remember(self.root, searched=True)
        except Exception as exc:  # whatever this finds or not, the program goes on
            print(f"查找旧版数据时出了问题：{exc!r}")
        finally:
            self.searching = False
        if self.found and self.offered():
            self.found()

    def begin(self) -> None:
        """At every start; the disks are only gone through once."""
        self.news = self._saved().get("news")
        remember(self.root, news=None)
        self.search(thorough=not self._saved().get("searched"))

    def status(self) -> dict[str, Any]:
        with self.lock:
            answered = self._answered()
            places = sorted(self.places.values(), key=lambda place: (-place["messages"], place["used"]))
            # With an older folder beside it, or with data here, its few messages are not what is missed.
            enough = self.used or not all(place["began_empty"] for place in places)
            shown = [
                place | {
                    "brought": answered.get(place["id"]) == "brought",
                    "wanted": answered.get(place["id"]) != "brought" and not (enough and place["began_empty"]),
                }
                for place in places
            ]
            news, self.news = self.news, None
            return {
                "searching": self.searching,
                "places": shown,
                "offered": sum(place["wanted"] and place["id"] not in answered for place in shown),
                "gone": [folder for folder in self.gone if folder not in {place["shown"] for place in places}],
                "work": self.work,
                "news": news,
                "root": str(self.root),
            }

    def offered(self) -> bool:
        with self.lock:
            news = self.news
            found = self.status()["offered"]
            self.news = news  # only the page takes it
            return bool(found)

    def leave(self) -> None:
        """Do not offer again what was shown; the settings still can."""
        with self.lock:
            remember(self.root, answered={place: "left" for place in self.places} | self._answered())

    def bring(self, wanted: list[str]) -> None:
        with self.lock:
            if self.is_busy:
                raise DownloadError("已经在带过来了")
            places = sorted(
                (self.places[place] for place in wanted if place in self.places), key=lambda place: -place["messages"]
            )
            if not places:
                raise DownloadError("请先选一个文件夹")
            self.work = {"state": "busy", "done": 0, "total": 0, "error": "", "messages": 0}
        threading.Thread(target=self._bring, args=(places,), name="sakamichimsg-bring", daemon=True).start()

    def _bring(self, places: list[dict[str, Any]]) -> None:
        def step(done: int, total: int) -> None:
            self.work = self.work | {"done": done, "total": total}

        told = {"missed": 0, "locked": 0}
        try:
            for place in places:
                added = bring(self.root, Path(place["path"]), step, self.held)
                told = {name: count + added[name] for name, count in told.items()}
                remember(self.root, answered=self._answered() | {place["id"]: "brought"})
            self.leave()  # the others were seen as well
            autostart.repair(take_over=True)  # not the old copy at the next sign-in
        except (DownloadError, OSError, ValueError, sqlite3.Error) as exc:
            text = str(exc) if isinstance(exc, DownloadError) else f"没有全部带过来：{exc}"
            print(f"带旧数据时出了问题：{exc!r}")
            self.work = self.work | {"state": "failed", "error": text}
            return
        library = MessageLibrary(self.root / "downloads", self.root / "state" / "reader.json", None)
        news = {"messages": library.holdings()["messages"], **told}
        self.work = self.work | news | {"state": "done", "again": bool(self.start_again)}
        if self.start_again:
            remember(self.root, news=news)
            time.sleep(1.5)  # let the page tell what happens
            self.start_again()
