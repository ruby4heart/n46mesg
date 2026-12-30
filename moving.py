"""Keeping the data in a folder the user has chosen, and moving it there.

A note in the usual folder says where the data is, so that every version finds
it.  A move has two parts.  While the program goes on working, everything large
is copied.  Then the program starts again, and before anything is open it takes
over what has changed since, compares both sides, and only then changes the
note.  Until that moment the old folder counts, whatever happens; afterwards it
stays as it is until the user has it cleared away.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path, PureWindowsPath
from typing import Any

import backup
import old_data
from app_paths import APP_NAME, DATA_ROOT, PLACE_FILE, program_folder, usual_root
from library import MessageLibrary
from nogizaka_downloader import DownloadError, atomic_write_json, load_json


LARGE = ("downloads", "speech")
PARTS = (backup.CONFIG, *LARGE, "state")
# Copied without what a browser fetches again.
PROFILES = {f"state/{name}" for name in old_data.PROFILES}
# Of this moment only.
PASSING = re.compile(r"state/(?:.+\.(?:log|tmp|adding)|clipboard/.*|preview/.*)|.+\.part")
SPARE = 500_000_000  # bytes to leave free on the disk
LONGEST_PATH = 255  # what Windows opens without special settings
WORKERS = 4  # small files mostly wait for the disk and the virus scanner
PROFILE_PATIENCE = 10.0  # seconds, for a window that has just closed
LARGE_FILE = 64 * 1024 * 1024  # copied in pieces of an eighth, to tell how far it is and to stop in between


def note_path() -> Path:
    return usual_root() / PLACE_FILE


def note() -> dict[str, Any]:
    try:
        value = load_json(note_path())
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def remember(**values: Any) -> None:
    """Change the note; what is None is left out, and an empty note is not needed."""
    known = {name: value for name, value in (note() | values).items() if value is not None}
    if known:
        note_path().parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(note_path(), known)
    else:
        note_path().unlink(missing_ok=True)


def is_missing() -> bool:
    """Whether the chosen folder is not there, like one on a disk that is not connected."""
    return not same(DATA_ROOT, usual_root()) and not (DATA_ROOT / "state").is_dir()


def same(left: Path | str, right: Path | str) -> bool:
    try:
        return os.path.normcase(left) == os.path.normcase(right) or os.path.samefile(left, right)
    except OSError:
        return False


def left_behind() -> list[dict[str, Any]]:
    """Copies that moves have left, with the bytes that clearing them gives back."""
    return note().get("left") or []


# ---------- where it may go ----------


def is_inside(folder: Path, outer: Path) -> bool:
    return any(same(place, outer) for place in (folder, *folder.parents))


def _is_program(folder: Path) -> bool:
    return (folder / f"{APP_NAME}.exe").is_file()


def _is_ours(folder: Path) -> bool:
    """A copy that a move has left behind, or has not finished."""
    copies = [*left_behind(), note().get("next")]
    return any(same(folder, copy["folder"]) for copy in copies if copy)


def _content(folder: Path) -> list[str]:
    """What is in a folder, without what every disk or this module puts there."""
    usual = {PLACE_FILE, "desktop.ini", "thumbs.db", "$recycle.bin", "system volume information", ".ds_store"}
    try:
        return [name for name in os.listdir(folder) if name.lower() not in usual]
    except FileNotFoundError:
        return []


def _nearest(folder: Path) -> Path:
    """The folder itself, or the one around it that exists already."""
    return next((place for place in (folder, *folder.parents) if place.is_dir()), folder)


def destination(chosen: Path, root: Path) -> Path:
    """The chosen folder if it is free; otherwise one of its own inside, so that nothing gets mixed up."""
    if same(chosen, root):
        raise DownloadError("数据现在就存在这个文件夹里")
    if is_inside(chosen, root):
        raise DownloadError("不能放进现在的数据文件夹里面，请选别的位置")
    program = program_folder()
    if not same(chosen, usual_root()) and (_is_program(chosen) or is_inside(chosen, program)):
        raise DownloadError("这是程序自己的文件夹，换新版本时可能被整个删掉。请选别的位置")
    whole_disk = chosen.parent == chosen  # an empty one too: things put there later would lie among the data
    if (not _content(chosen) and not whole_disk) or _is_ours(chosen) or old_data.holds_data(chosen):
        return chosen
    for name in (APP_NAME, f"{APP_NAME}-data"):
        inside = chosen / name
        if same(inside, root):
            raise DownloadError("数据现在就存在这个文件夹里")
        if _is_program(inside) or is_inside(inside, program):
            continue
        if not _content(inside) or _is_ours(inside) or old_data.holds_data(inside):
            return inside
    raise DownloadError("这个文件夹里已经有别的东西了，请选一个空的文件夹")


def _check_writing(folder: Path) -> None:
    try:
        with tempfile.TemporaryFile(dir=_nearest(folder)) as file:
            file.write(b"sakamichimsg")
    except OSError as exc:
        raise DownloadError("这个位置不能写入，请选别的文件夹") from exc


def in_cloud(folder: Path) -> bool:
    """Whether OneDrive keeps this folder in step; Windows says where that is."""
    clouds = [value for name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial") if (value := os.environ.get(name))]
    return any(is_inside(folder, Path(cloud)) for cloud in clouds)


def _warning(folder: Path) -> str:
    """What is good to know before the data goes to a place like this."""
    if in_cloud(folder):
        return "这个文件夹会同步到网盘，程序又一直在写入，可能很占网速。只想在手机上看照片，用“新照片自动放一份”更合适。"
    if os.name != "nt":
        return ""
    import ctypes

    removable, remote = 2, 4
    kind = ctypes.windll.kernel32.GetDriveTypeW(folder.anchor)
    if kind == remote or folder.anchor.startswith("\\\\"):
        return "这是网络上的位置，连不上的时候程序打不开。"
    return "这是移动硬盘或 U 盘，没有接上的时候程序打不开。" if kind == removable else ""


# ---------- copying ----------


def _files(root: Path, parts: Iterable[str]) -> Iterator[tuple[Path, str]]:
    """Every file worth taking, with its name below the folder."""
    for part in parts:
        start = root / part
        if start.is_file():
            yield start, part
        for folder, names, files in os.walk(start):
            below = Path(folder).relative_to(root).as_posix()
            if any(below == profile or below.startswith(f"{profile}/") for profile in PROFILES):
                names[:] = [name for name in names if "cache" not in name.lower() and name != "Crashpad"]
            for name in files:
                if not PASSING.fullmatch(f"{below}/{name}"):
                    yield Path(folder, name), f"{below}/{name}"


def _alike(here: os.stat_result, there: os.stat_result) -> bool:
    """Same size and time; memory sticks only keep even seconds, or hundredths."""
    apart = abs(there.st_mtime_ns - here.st_mtime_ns)
    rough = there.st_mtime_ns % 10_000_000 == 0
    return there.st_size == here.st_size and apart <= (2_000_000_000 if rough else 1_000)


def _is_profile(name: str) -> bool:
    return any(name.startswith(f"{profile}/") for profile in PROFILES)


def _changed(root: Path, target: Path, parts: Iterable[str]) -> list[tuple[Path, str, int]]:
    """What the target does not have, or has in another state."""
    changed = []
    for path, name in _files(root, parts):
        try:
            here = path.stat()
        except OSError:
            continue  # just being replaced
        try:
            if _alike(here, (target / name).stat()):
                continue
        except OSError:
            pass
        changed.append((path, name, here.st_size))
    return changed


def _shares(root: Path, target: Path) -> bool:
    """Within one disk a file can have two places without taking up more room."""
    return _nearest(target).stat().st_dev == root.stat().st_dev


def _copy(path: Path, name: str, target: Path, share: bool, until: float) -> None:
    share = share and bool(backup.SHARED.match(name))
    while True:
        try:
            if share:
                (target / name).unlink(missing_ok=True)
            backup.place(path, target / name, share=share)
            return
        except FileNotFoundError:
            if path.exists():
                raise
            return  # replaced or removed since it was listed
        except OSError as exc:
            if not _is_profile(name):
                raise
            if time.monotonic() > until:
                print(f"没有搬过去：{name}（{exc}）")  # the login can be repeated
                return
            time.sleep(0.3)


def _copy_large(path: Path, target: Path, came: Callable[[int], None], stopped: threading.Event) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    unfinished = target.with_name(target.name + ".tmp")
    with path.open("rb") as source, unfinished.open("wb") as copy:
        while not stopped.is_set() and (piece := source.read(LARGE_FILE // 8)):
            copy.write(piece)
            came(len(piece))
    if stopped.is_set():
        unfinished.unlink()
        return
    found = path.stat()
    os.utime(unfinished, ns=(found.st_atime_ns, found.st_mtime_ns))
    unfinished.replace(target)


def mirror(
    root: Path, target: Path, parts: Iterable[str], step: Callable[[int, int], None], stopped: threading.Event
) -> None:
    """Make the parts of both folders the same.  Going on after an interruption is no different."""
    parts = tuple(parts)
    changed = _changed(root, target, parts)
    share = _shares(root, target)
    done, total = 0, sum(size for _, _, size in changed)
    counting = threading.Lock()
    step(done, total)
    until = time.monotonic() + PROFILE_PATIENCE

    def came(size: int) -> None:
        nonlocal done
        with counting:
            done += size
            step(done, total)

    def take(path: Path, name: str, size: int) -> None:
        if size >= LARGE_FILE and not (share and backup.SHARED.match(name)):
            _copy_large(path, target / name, came, stopped)
        else:
            _copy(path, name, target, share, until)
            came(size)

    with ThreadPoolExecutor(WORKERS) as pool:
        work = [pool.submit(take, *one) for one in changed]
        try:
            for one in as_completed(work):
                one.result()
                if stopped.is_set():
                    return
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
    wanted = {name for _, name in _files(root, parts)}
    for path, name in list(_files(target, parts)):
        if name not in wanted:
            path.unlink(missing_ok=True)  # from an earlier attempt, and gone here since


def _writable(function: Callable[[str], Any], path: str, _error: BaseException) -> None:
    os.chmod(path, stat.S_IWRITE)
    function(path)


def clear(folder: Path, itself: bool = True) -> None:
    """Take away the data and nothing else that may lie beside it, then the empty folder."""
    for part in PARTS:
        path = folder / part
        if path.is_dir():
            shutil.rmtree(path, onexc=_writable)
        else:
            path.unlink(missing_ok=True)
    try:
        if itself and not same(folder, usual_root()):
            folder.rmdir()
    except OSError:
        pass  # something else is in it


def _reclaimed(folder: Path) -> int:
    """How many bytes get free when a folder is cleared."""
    total = 0
    for part in PARTS:
        start = folder / part
        paths = [start] if start.is_file() else start.rglob("*")
        for path in paths:
            try:
                found = path.lstat()
            except OSError:
                continue
            if stat.S_ISREG(found.st_mode) and found.st_nlink == 1:
                total += found.st_size
    return total


# ---------- at the start ----------


def settle() -> bool:
    """Finish a move, before anything is open.  Whether the data is somewhere else now."""
    ahead = note().get("next") or {}
    if not ahead.get("ready"):
        return False
    root, target = DATA_ROOT, Path(ahead["folder"])
    try:
        (target / "state").mkdir(parents=True, exist_ok=True)
        mirror(root, target, PARTS, lambda done, total: None, threading.Event())
        missed = [name for _, name, _ in _changed(root, target, PARTS) if not _is_profile(name)]
        if missed:
            raise DownloadError(f"有 {len(missed)} 个文件没有搬成，比如 {missed[0]}")
        old_data.relocate(target)
    except (OSError, DownloadError) as exc:
        print(f"没有搬成：{exc!r}")
        remember(next=ahead | {"ready": False}, trouble=trouble_text(exc))
        return False
    left = [copy for copy in left_behind() if not same(copy["folder"], target) and not same(copy["folder"], root)]
    remember(
        folder=None if same(target, usual_root()) else str(target),
        next=None, trouble=None, left=[*left, {"folder": str(root), "size": _reclaimed(root)}], moved=True,
    )
    return True


def trouble_text(exc: Exception) -> str:
    if isinstance(exc, DownloadError):
        return str(exc)
    if getattr(exc, "winerror", 0) in {112, 39} or getattr(exc, "errno", 0) == 28:
        return "新位置的空间不够了"
    if isinstance(exc, PermissionError):
        return f"有文件读不到或写不进去：{Path(exc.filename or '').name}"
    return f"读写文件时出了问题：{exc.strerror or exc}"


def use(folder: Path, **more: Any) -> None:
    """Go on with a folder as it is.  What is in the present one is offered there."""
    remember(**{
        "folder": None if same(folder, usual_root()) else str(folder),
        "next": None, "trouble": None, "away": None, "former": str(DATA_ROOT),
    } | more)


def do_without() -> None:
    """Begin in the usual folder, because the chosen one cannot be reached."""
    use(usual_root(), away=str(DATA_ROOT))


def is_back() -> Path | None:
    """The chosen folder that could not be reached before, if it is there again."""
    away = note().get("away")
    return Path(away) if away and old_data.holds_data(Path(away)) else None


# ---------- for the page ----------


class Mover:
    """Where the data is, and the work of moving it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.lock = threading.RLock()
        self.stopped = threading.Event()
        self.thread: threading.Thread | None = None
        self.work: dict[str, Any] | None = None
        self.measured: dict[str, Any] = {}
        # Set by the desktop program.
        self.start_again: Callable[[], None] | None = None

    @property
    def is_busy(self) -> bool:
        return bool(self.work and self.work["state"] == "busy")

    def measure(self) -> dict[str, int]:
        """How much there is and how much room is left; going through it takes a moment."""
        sizes = {"messages": 0, "speech": 0}
        for path, name in _files(self.root, PARTS):
            try:
                sizes["speech" if name.startswith("speech/") else "messages"] += path.stat().st_size
            except OSError:
                pass
        disk = shutil.disk_usage(self.root)
        self.measured = {"size": sum(sizes.values()), "speech": sizes["speech"], "free": disk.free, "disk": disk.total}
        return self.measured

    def status(self) -> dict[str, Any]:
        saved = note()
        left = [copy for copy in left_behind() if any((Path(copy["folder"]) / part).exists() for part in PARTS)]
        ahead = saved.get("next")
        return {
            "root": str(self.root),
            "usual": str(usual_root()),
            "is_usual": same(self.root, usual_root()),
            "work": self.work,
            "unfinished": ahead["folder"] if ahead and not self.is_busy else None,
            "trouble": saved.get("trouble"),
            "left": {"folders": [copy["folder"] for copy in left], "size": sum(copy["size"] for copy in left)} if left else None,
            "moved": saved.get("moved") is True,
            **self.measured,
        }

    def look_at(self, chosen: str) -> dict[str, Any]:
        """What would happen with this folder, for the user to agree with."""
        if not chosen or not (PureWindowsPath(chosen).is_absolute() or Path(chosen).is_absolute()):
            raise DownloadError("请先选一个文件夹")
        target = destination(Path(os.path.abspath(chosen)), self.root)
        _check_writing(target)
        free = shutil.disk_usage(_nearest(target)).free
        found = {"folder": str(target), "warning": _warning(target), "free": free}
        if old_data.holds_data(target) and not _is_ours(target):
            saved = MessageLibrary(target / "downloads", target / "state" / "reader.json", None).holdings()
            return found | {"taken": True, "messages": saved["messages"], "members": saved["members"]}
        changed = _changed(self.root, target, PARTS)
        longest = max((len(name) for _, name, _ in changed if not _is_profile(name)), default=0)
        if os.name == "nt" and len(str(target)) + 1 + longest > LONGEST_PATH:
            raise DownloadError("这个文件夹的路径太长了，请选一个短一点的，比如 D:\\sakamichimsg")
        share = _shares(self.root, target)
        room = sum(size for _, name, size in changed if not (share and backup.SHARED.match(name)))
        if room + SPARE > free:
            raise DownloadError(f"那里的空间不够：需要约 {room / 1e9:.1f} GB，现在只剩 {free / 1e9:.1f} GB")
        return found | {"taken": False, "size": sum(size for _, _, size in changed), "room": room}

    def begin(self, chosen: str) -> None:
        with self.lock:
            if self.is_busy:
                raise DownloadError("已经在搬了")
            found = self.look_at(chosen)
            target = Path(found["folder"])
            if found["taken"]:
                self._forget_attempt()
                use(target)
                self._finish(str(target))
                return
            begun = note().get("next") or {}
            made = bool(begun.get("made")) if begun and same(begun["folder"], target) else not target.exists()
            self._forget_attempt(target)
            remember(next={"folder": str(target), "ready": False, "made": made}, trouble=None)
            self.stopped.clear()
            self.work = {"state": "busy", "to": str(target), "done": 0, "total": found["size"], "error": ""}
            self.thread = threading.Thread(target=self._move, args=(target,), name="sakamichimsg-move", daemon=True)
            self.thread.start()

    def _forget_attempt(self, target: Path | None = None) -> None:
        """Clear what an earlier move to somewhere else has copied."""
        ahead = note().get("next")
        again = target and ahead and same(ahead["folder"], target)
        if ahead and not again and not any(same(ahead["folder"], copy["folder"]) for copy in left_behind()):
            try:
                # A folder that was there before stays, although it is empty again.
                clear(Path(ahead["folder"]), itself=bool(ahead.get("made")))
            except OSError as exc:
                print(f"没有清掉搬了一半的文件：{exc}")
        remember(next=None, trouble=None)

    def _move(self, target: Path) -> None:
        def step(done: int, total: int) -> None:
            self.work = self.work | {"done": done, "total": total}

        try:
            target.mkdir(parents=True, exist_ok=True)
            mirror(self.root, target, LARGE, step, self.stopped)
        except Exception as exc:  # the program goes on where it is
            print(f"没有搬成：{exc!r}")
            self.work = self.work | {"state": "failed", "error": trouble_text(exc)}
            return
        if self.stopped.is_set():
            return
        remember(next=(note().get("next") or {}) | {"folder": str(target), "ready": True})
        self._finish(str(target))

    def _finish(self, target: str) -> None:
        self.work = (self.work or {}) | {"state": "done", "to": target, "again": bool(self.start_again)}
        if self.start_again:
            # Lets the page tell what happens.
            threading.Timer(1.5, self.start_again).start()

    def give_up(self) -> None:
        """Stay here; what was copied is cleared."""
        self.stopped.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(30)
        with self.lock:
            if self.work and self.work["state"] == "done":
                raise DownloadError("已经搬好了，正在重新打开")
            self.work = None
            self._forget_attempt()

    def clear_left(self) -> None:
        for copy in left_behind():
            folder = Path(copy["folder"])
            if same(folder, self.root) or any(is_inside(self.root, folder / part) for part in PARTS):
                continue  # never what is in use
            try:
                clear(folder)
            except OSError as exc:
                raise DownloadError(f"没有全部删掉：{trouble_text(exc)}") from exc
        remember(left=None)

    def seen(self) -> None:
        remember(moved=None, trouble=None)
