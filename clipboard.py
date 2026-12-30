"""Puts a photo, a video or a recording on the Windows clipboard.

It is there as a file, which messengers, mails and folders take, and a photo
also as a picture, for programs that only know those.
"""

from __future__ import annotations

import ctypes
import io
import os
import re
import shutil
import struct
import threading
import time
from ctypes import wintypes
from pathlib import Path

from nogizaka_downloader import DownloadError, safe_extension


SUPPORTED = os.name == "nt"
CF_DIB, CF_HDROP = 8, 15
# Another program may be reading the clipboard at this very moment.
ATTEMPTS, PAUSE = 12, 0.05


def file_name(wanted: str, suffix: str) -> str:
    """A name that Windows accepts, without anything that leads elsewhere."""
    stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", wanted).strip(" .")[:80].rstrip(" .")
    return (stem or "message") + suffix


def file_list(path: Path) -> bytes:
    """The DROPFILES structure of the shell, followed by the names."""
    header_size, wide_characters = 20, 1
    return struct.pack("<IiiII", header_size, 0, 0, 0, wide_characters) + f"{path}\0\0".encode("utf-16-le")


def picture(data: bytes) -> bytes:
    """A bitmap without the header that only files have."""
    from PIL import Image, ImageOps

    file_header = 14
    with Image.open(io.BytesIO(data)) as opened:
        photo = ImageOps.exif_transpose(opened).convert("RGB")
    buffer = io.BytesIO()
    photo.save(buffer, "BMP")
    return buffer.getvalue()[file_header:]


def _put(formats: dict[int, bytes]) -> None:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = (
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    )
    user32.DestroyWindow.argtypes = user32.OpenClipboard.argtypes = (wintypes.HWND,)
    user32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
    user32.SetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
    kernel32.GlobalAlloc.restype = kernel32.GlobalLock.restype = wintypes.LPVOID
    for function in (kernel32.GlobalLock, kernel32.GlobalUnlock, kernel32.GlobalFree):
        function.argtypes = (wintypes.LPVOID,)

    # Without a window of its own nobody may put anything on the clipboard.
    owner = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
    try:
        for _ in range(ATTEMPTS):
            if user32.OpenClipboard(owner):
                break
            time.sleep(PAUSE)
        else:
            raise DownloadError("剪贴板正被别的程序占用，请再试一次")
        try:
            user32.EmptyClipboard()
            for kind, data in formats.items():
                movable = 0x0002
                memory = kernel32.GlobalAlloc(movable, len(data))
                if not memory:
                    raise DownloadError("内存不够，没有复制成功")
                ctypes.memmove(kernel32.GlobalLock(memory), data, len(data))
                kernel32.GlobalUnlock(memory)
                if not user32.SetClipboardData(kind, memory):  # otherwise Windows owns it now
                    error = ctypes.get_last_error()
                    kernel32.GlobalFree(memory)
                    raise DownloadError(f"没有复制成功，请再试一次（Windows 错误 {error}）")
        finally:
            user32.CloseClipboard()
    finally:
        user32.DestroyWindow(owner)


class Clipboard:
    """Keeps the file that was copied last, because it is only read when it is pasted."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._one_at_a_time = threading.Lock()  # each one removes the files of the others

    def copy(self, found: Path | tuple[bytes, str], name: str) -> str:
        """Returns the name of the file."""
        if not SUPPORTED:
            raise DownloadError("只有 Windows 可以复制文件")
        with self._one_at_a_time:
            return self._copy(found, name)

    def _copy(self, found: Path | tuple[bytes, str], name: str) -> str:
        path = self._place(found, name)
        formats = {CF_HDROP: file_list(path.resolve())}
        if path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
            try:
                formats[CF_DIB] = picture(path.read_bytes())
            except (OSError, ValueError) as exc:
                print(f"只能作为文件复制：{exc}")
        _put(formats)
        self._clean(path.parent)
        return path.name

    def _place(self, found: Path | tuple[bytes, str], name: str) -> Path:
        # The same photo may be copied again while its file is still being read.
        directory = self.directory / str(time.time_ns())
        directory.mkdir(parents=True)
        if isinstance(found, Path):
            path = directory / file_name(name, found.suffix.lower())
            try:
                os.link(found, path)  # takes no time and no space
            except OSError:
                shutil.copyfile(found, path)
        else:
            data, content_type = found
            path = directory / file_name(name, safe_extension("", content_type))
            path.write_bytes(data)
        return path

    def _clean(self, keep: Path) -> None:
        for old in self.directory.iterdir():
            if old != keep:
                shutil.rmtree(old, ignore_errors=True)
