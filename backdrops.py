"""Pictures behind the messages of a member, chosen by the user.

Without one a chat looks as on the Message site.  What was chosen belongs to
the preferences of the reader; the pictures lie beside the messages, so that a
backup takes them along.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from meets import PICTURE_ID, keep_jpeg
from nogizaka_downloader import DownloadError

if TYPE_CHECKING:
    from library import ReaderState

EVERYBODY = "*"
# How it is shown, each with the least, the most and the usual value in percent.
SETTINGS = {"veil": (0, 90, 25), "bubbles": (40, 100, 88), "place": (0, 100, 35), "light": (0, 100, 50)}


class Backdrops:
    def __init__(self, reader: ReaderState, pictures: Path) -> None:
        self.reader = reader
        self.pictures = pictures

    def of(self, key: str) -> dict[str, Any] | None:
        """The one of this member, or else the one for everybody."""
        saved = self.reader.backdrops
        look = saved.get(key, saved.get(EVERYBODY))
        return look | {"everybody": key not in saved} if look else None

    def choose(self, key: str, values: dict[str, Any], everybody: bool = False) -> None:
        """Without a picture the member has none, even if there is one for everybody."""
        picture = str(values.get("picture") or "")
        if picture.startswith("data:"):
            picture = keep_jpeg(self.pictures, picture)
        elif picture and not self.picture(picture).is_file():
            raise DownloadError("这张背景已经不在了，请重新选一张")
        look: dict[str, Any] = {"picture": picture} if picture else {}
        if picture:
            for name, (least, most, usual) in SETTINGS.items():
                value = values.get(name)
                number = value if isinstance(value, (int, float)) and not isinstance(value, bool) else usual
                look[name] = round(min(most, max(least, number)))
        with self.reader.lock:
            saved = self.reader.backdrops
            saved.pop(key, None)
            if everybody:
                saved.pop(EVERYBODY, None)
            if look or (EVERYBODY in saved and not everybody):
                saved[EVERYBODY if everybody else key] = look
            self.reader.set_backdrops(saved)
            self._tidy({other.get("picture") for other in saved.values()})

    def picture(self, picture_id: str) -> Path:
        if not PICTURE_ID.fullmatch(picture_id):
            raise DownloadError("请求无效")
        return self.pictures / f"{picture_id}.jpg"

    def _tidy(self, used: set[Any]) -> None:
        if self.pictures.is_dir():
            for path in self.pictures.iterdir():
                if path.stem not in used:
                    path.unlink(missing_ok=True)
