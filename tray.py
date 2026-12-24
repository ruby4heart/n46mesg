"""The tray icon, which also tells when a notification is clicked.

pystray leaves both out: the click, and a picture beside the text.
"""

from __future__ import annotations

import ctypes
import tempfile
from pathlib import Path
from typing import Any, Callable


NOTICE_CLICKED = 0x0405  # NIN_BALLOONUSERCLICK
FACE_SIZES = (32, 48, 64)


def face_icon(picture: Path, target: Path) -> None:
    """The round picture of a member as an icon file."""
    from PIL import Image, ImageDraw, ImageOps

    size, finer = max(FACE_SIZES), 4
    with Image.open(picture) as opened:
        face = ImageOps.fit(opened.convert("RGB"), (size, size), Image.Resampling.LANCZOS)
    circle = Image.new("L", (size * finer, size * finer), 0)
    ImageDraw.Draw(circle).ellipse((0, 0, size * finer - 1, size * finer - 1), fill=255)
    face.putalpha(circle.resize((size, size), Image.Resampling.LANCZOS))
    face.save(target, "ICO", sizes=[(edge, edge) for edge in FACE_SIZES])


def tray_class(pystray: Any, clicked: Callable[[], None]) -> type:
    """pystray's icon with a click on its notifications, and `face` for the next of them."""

    class TrayIcon(pystray.Icon):
        face: Path | None = None
        _face_handle = None

        def _on_notify(self, wparam: Any, lparam: Any) -> None:
            if lparam == NOTICE_CLICKED:
                clicked()
            else:
                super()._on_notify(wparam, lparam)

        def _notify(self, message: str, title: str | None = None) -> None:
            try:
                handle = self._load_face() if self.face else None
            except Exception as exc:
                print(f"通知里没有放上头像：{exc}")
                handle = None
            if not handle:
                super()._notify(message, title)
                return
            from pystray._util import win32

            own_picture, large = 0x4, 0x20
            self._message(
                win32.NIM_MODIFY,
                win32.NIF_INFO,
                szInfo=message,
                szInfoTitle=title or self.title or "",
                dwInfoFlags=own_picture | large,
                hBalloonIcon=handle,
            )

        def _load_face(self) -> Any:
            from pystray._util import win32

            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "face.ico"
                face_icon(self.face, path)
                # Windows insists on the size that it calls the default.
                handle = win32.LoadImage(
                    None, str(path), win32.IMAGE_ICON, 0, 0, win32.LR_DEFAULTSIZE | win32.LR_LOADFROMFILE
                )
            if self._face_handle:
                ctypes.windll.user32.DestroyIcon(ctypes.c_void_p(self._face_handle))
            self._face_handle = handle
            return handle

    return TrayIcon
