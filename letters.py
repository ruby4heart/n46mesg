"""The letters the user has sent to a member, which are kept beside the member's messages.

The Message site shows them on a page of their own.  Each one is a text, mostly
together with the sheet it was written on.
"""

from __future__ import annotations

import argparse
import threading
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from nogizaka_downloader import (
    ApiClient,
    DownloadError,
    atomic_write_json,
    format_timestamp,
    load_json,
    parse_timestamp,
)

NAME = "letters.json"
FOLDER = "letters"
AT_ONCE = 100
MOST_PAGES = 40
# The site says nowhere how it gives older ones, so what it understands is found out.
WAYS_BACK = ("created_to", "updated_to")
_LOCK = threading.Lock()


def _moment(value: Any) -> str:
    try:
        return format_timestamp(parse_timestamp(str(value)))
    except (argparse.ArgumentTypeError, OverflowError):
        return ""


def read(root: Path) -> list[dict[str, Any]]:
    """What is kept of one member, the oldest first."""
    try:
        kept = load_json(root / NAME)
    except (OSError, ValueError):
        return []
    letters = kept.get("letters") if isinstance(kept, dict) else None
    return [item for item in letters or [] if isinstance(item, dict) and isinstance(item.get("id"), int)]


def merged(here: Any, there: Any) -> dict[str, Any]:
    """Both sides of a backup; what is here is right in doubt."""
    both: dict[int, dict[str, Any]] = {}
    for side in (there, here):
        for item in side.get("letters") or [] if isinstance(side, dict) else []:
            if isinstance(item, dict) and isinstance(item.get("id"), int):
                both[item["id"]] = item
    return {"letters": sorted(both.values(), key=_order)}


def _order(letter: dict[str, Any]) -> tuple[str, int]:
    return str(letter.get("sent_at") or ""), letter["id"]


def picture(root: Path, letter_id: int) -> Path | None:
    return next(iter(sorted((root / FOLDER).glob(f"{int(letter_id)}.*"))), None)


def _everything(client: ApiClient, known: set[int]) -> list[dict[str, Any]]:
    """The newest ones, and those before them until there is nothing new any more."""
    found: dict[int, dict[str, Any]] = {}

    def take(page: list[dict[str, Any]]) -> bool:
        fresh = {item["id"]: item for item in page if isinstance(item.get("id"), int) and item["id"] not in found}
        found.update(fresh)
        return len(page) >= AT_ONCE and bool(fresh.keys() - known)

    if not take(client.letters(AT_ONCE)):
        return list(found.values())
    for way in WAYS_BACK:
        before = len(found)
        for _ in range(MOST_PAGES):
            oldest = min(filter(None, (_moment(item.get("created_at")) for item in found.values())), default="")
            if not oldest or not take(client.letters(AT_ONCE, **{way: oldest})):
                break
        if len(found) > before:
            break  # the site knew that word
    return list(found.values())


def collect(client: ApiClient, root: Path) -> int:
    """Read what the site has of them; gives back how many are new here."""
    known = {item["id"]: item for item in read(root)}
    try:
        page = _everything(client, set(known))
    except DownloadError as exc:
        if "404" in str(exc):  # nothing was ever sent
            return 0
        raise
    new = 0
    changed = False
    for item in page:
        sent = _moment(item.get("created_at") or item.get("updated_at"))
        if not sent or str(item.get("state") or "") == "deleted":
            continue
        letter = {"id": item["id"], "text": str(item.get("text") or ""), "sent_at": sent}
        address = str(item.get("file") or item.get("thumbnail") or "")
        if address and not picture(root, item["id"]):
            try:
                client.download(address, root / FOLDER / str(item["id"]))
            except DownloadError as exc:  # the words are kept, and it is tried again the next time
                print(f"寄出的信没有存好图片：{exc}")
        new += item["id"] not in known
        if known.get(item["id"]) != letter:
            known[item["id"]] = letter
            changed = True
    if changed:
        with _LOCK:
            atomic_write_json(root / NAME, merged({"letters": list(known.values())}, {"letters": read(root)}))
    return new


class LetterBox:
    """Asks the site for them when somebody opens the chat, but not each time."""

    PAUSE = timedelta(minutes=5)

    def __init__(self, root: Callable[[str, int], Path], client: Callable[[str, int], ApiClient | None]) -> None:
        self.root = root
        self.client = client
        self.asked: dict[tuple[str, int], datetime] = {}

    def kept(self, service_id: str, group_id: int) -> list[dict[str, Any]]:
        root = self.root(service_id, group_id)
        return [
            {"id": item["id"], "text": str(item.get("text") or ""), "sent_at": str(item.get("sent_at") or ""),
             "picture": bool(picture(root, item["id"]))}
            for item in read(root)
        ]

    def look(self, service_id: str, group_id: int) -> list[dict[str, Any]]:
        now = datetime.now(tz=timezone.utc)
        place = (service_id, group_id)
        client = self.client(service_id, group_id)
        root = self.root(service_id, group_id)
        if client and root.is_dir() and now - self.asked.get(place, datetime.min.replace(tzinfo=timezone.utc)) > self.PAUSE:
            self.asked[place] = now
            try:
                collect(client, root)
            except DownloadError as exc:
                print(f"没有读到寄出的信：{exc}")
        return self.kept(service_id, group_id)

    def file(self, service_id: str, group_id: int, letter_id: int) -> Path:
        found = picture(self.root(service_id, group_id), letter_id)
        if not found:
            raise DownloadError("这封信没有图片")
        return found

