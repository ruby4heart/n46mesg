"""Puts a photo of a member on the Windows desktop, and the old picture back.

A photo taken upright would lose its head and feet on a wide screen.  It is
then shown whole, on a soft enlargement of itself.
"""

from __future__ import annotations

import ctypes
import io
import os
import time
from pathlib import Path
from typing import Any

from nogizaka_downloader import DownloadError, atomic_write_json, load_json


SUPPORTED = os.name == "nt"
# Up to this much of a photo may be cut off to fill the screen.
MAX_CUT = 0.3
FACE_HEIGHT = 0.35  # what is cut off comes from below rather than from above
DESKTOP_KEY = r"Control Panel\Desktop"
FILL = {"WallpaperStyle": "10", "TileWallpaper": "0"}


def compose(data: bytes, size: tuple[int, int]) -> bytes:
    """A JPEG of exactly this size that shows the photo well."""
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

    with Image.open(io.BytesIO(data)) as opened:
        colours = opened.info.get("icc_profile")
        photo = ImageOps.exif_transpose(opened).convert("RGB")
    width, height = size
    scale = max(width / photo.width, height / photo.height)
    shown = (width * height) / (photo.width * scale * photo.height * scale)
    filling = ImageOps.fit(photo, size, Image.Resampling.LANCZOS, centering=(0.5, FACE_HEIGHT))
    if shown >= 1 - MAX_CUT:
        screen = filling
    else:
        # Blurring a small copy looks the same and takes a fraction of the time.
        small = filling.resize((max(1, width // 8), max(1, height // 8)))
        soft = small.filter(ImageFilter.GaussianBlur(width / 8 / 40)).resize(size, Image.Resampling.BICUBIC)
        screen = ImageEnhance.Brightness(soft).enhance(0.72)
        whole = ImageOps.contain(photo, size, Image.Resampling.LANCZOS)
        left, top = (width - whole.width) // 2, (height - whole.height) // 2
        shadow = Image.new("L", size, 0)
        ImageDraw.Draw(shadow).rectangle(
            (left, top, left + whole.width, top + whole.height), fill=150
        )
        shadow = shadow.resize(small.size).filter(ImageFilter.GaussianBlur(width / 8 / 60))
        screen.paste((0, 0, 0), mask=shadow.resize(size, Image.Resampling.BICUBIC))
        screen.paste(whole, (left, top))
    buffer = io.BytesIO()
    screen.save(buffer, "JPEG", quality=93, subsampling=0, icc_profile=colours)
    return buffer.getvalue()


def screen_size() -> tuple[int, int]:
    """Real pixels of the main screen, whatever its scaling."""
    desktop_width, desktop_height = 118, 117
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    user32.GetDC.restype = ctypes.c_void_p
    context = ctypes.c_void_p(user32.GetDC(None))
    try:
        size = (
            gdi32.GetDeviceCaps(context, desktop_width),
            gdi32.GetDeviceCaps(context, desktop_height),
        )
    finally:
        user32.ReleaseDC(None, context)
    return size if min(size) > 0 else (1920, 1080)


def _read_desktop() -> dict[str, str]:
    import winreg

    get_wallpaper = 0x0073
    path = ctypes.create_unicode_buffer(32768)
    ctypes.windll.user32.SystemParametersInfoW(get_wallpaper, len(path), path, 0)
    found = {"path": path.value}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, DESKTOP_KEY) as key:
        for name, usual in FILL.items():
            try:
                found[name] = str(winreg.QueryValueEx(key, name)[0])
            except OSError:
                found[name] = usual
    return found


def _change_desktop(path: str, style: dict[str, str]) -> None:
    import winreg

    set_wallpaper, save_and_announce = 0x0014, 0x03
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, DESKTOP_KEY, 0, winreg.KEY_SET_VALUE) as key:
        for name in FILL:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, style.get(name, FILL[name]))
    if not ctypes.windll.user32.SystemParametersInfoW(set_wallpaper, 0, path, save_and_announce):
        raise DownloadError("Windows 没有接受这张壁纸")


class Wallpaper:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.before = directory / "before.json"

    def status(self) -> dict[str, Any]:
        return {
            "supported": SUPPORTED,
            "can_restore": SUPPORTED and self.before.is_file(),
            "screen": screen_size() if SUPPORTED else None,
        }

    def _check(self) -> None:
        if not SUPPORTED:
            raise DownloadError("只有 Windows 可以更换桌面壁纸")

    def show(self, data: bytes) -> dict[str, Any]:
        self._check()
        self.directory.mkdir(parents=True, exist_ok=True)
        current = _read_desktop()
        # After a second photo the way back still leads to the user's own picture.
        if Path(current["path"]).parent != self.directory:
            atomic_write_json(self.before, current)
        path = self.directory / f"wallpaper-{time.time_ns()}.jpg"
        path.write_bytes(compose(data, screen_size()))
        _change_desktop(str(path), FILL)
        self._clean(path)
        return self.status()

    def restore(self) -> dict[str, Any]:
        self._check()
        try:
            before = load_json(self.before)
        except (OSError, ValueError) as exc:
            raise DownloadError("没有可以换回的壁纸") from exc
        if before["path"] and not Path(before["path"]).is_file():
            raise DownloadError("原来的壁纸文件已经不在了，请到 Windows 设置里选择")
        _change_desktop(before["path"], before)
        self.before.unlink(missing_ok=True)
        self._clean(None)
        return self.status()

    def _clean(self, keep: Path | None) -> None:
        for path in self.directory.glob("wallpaper-*.jpg"):
            if path != keep:
                path.unlink(missing_ok=True)
