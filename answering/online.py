"""Newer word lists from a server, so that nobody has to wait for the next version.

Asked now and then with one plain request that says nothing about who is asking; most
of the time the answer is that nothing is new.  The last lists are kept beside the
other files, so they are there without a connection as well.  See wordserver/.
"""

from __future__ import annotations

import json
import os
import random
import threading
import time
from http.client import HTTPException
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from . import lists
from .basics import DownloadError
from .feeds import BlogRssError, network_trouble, read_limited, unpacked


ADDRESS = ""  # of the server that everybody uses who has not typed in another one
PORT = 5248
FILE = "words.json"
FIRST, EVERY, AFTER_TROUBLE = 15.0, 3600.0, 900.0  # seconds
MOST = 4_000_000  # bytes


def where(typed: Any) -> str:
    """The whole address for what somebody has typed: a number, a name, or all of it."""
    address = str(typed or "").strip()
    if not address:
        return ""
    plain = "://" not in address
    try:
        parts = urlsplit(f"http://{address}" if plain else address)
        port, host = parts.port, parts.hostname
        if host and not host.isascii():  # a name in another script, the way it is asked for
            host = host.encode("idna").decode("ascii")
            parts = parts._replace(netloc=f"{host}:{port}" if port else host)
        elif host and ":" not in host:
            host.encode("idna")  # raises if a part of the name is missing or too long
    except ValueError:
        raise DownloadError("这个地址写得不对") from None
    if parts.scheme not in {"http", "https"} or not host or parts.username or any(letter.isspace() for letter in address):
        raise DownloadError("地址像这样：123.45.67.89 或 https://words.example.com")
    if plain and not port:
        parts = parts._replace(netloc=f"{parts.netloc.rstrip(':')}:{PORT}")
    path = quote(parts.path.removesuffix(f"/{FILE}").rstrip("/"), safe="/%~")
    return parts._replace(path=path, query="", fragment="").geturl()


class OnlineWords:
    def __init__(self, path: Path, usual: str = ADDRESS, changed: Callable[[], None] = lambda: None) -> None:
        self.path = path
        self.usual = where(usual)
        self.changed = changed  # called when there are other lists now
        self.lock = threading.RLock()  # for what is remembered
        self.asking = threading.Lock()  # one question at a time
        self.known: dict[str, Any] = {}
        self.trouble = ""
        self.again = threading.Event()  # do not wait for the next time
        self.over = threading.Event()
        self.thread: threading.Thread | None = None

    # -- what is kept ------------------------------------------------------------

    def load(self) -> None:
        """Go on with the lists of the last time."""
        with self.lock:
            try:
                known = json.loads(self.path.read_text(encoding="utf-8"))
                self.known = known if isinstance(known, dict) else {}
            except (OSError, ValueError, RecursionError):
                self.known = {}
            self._use()

    def _use(self) -> None:
        try:
            lists.use(self.known.get("answer") if self.on and self.address else None)
        except lists.NotALists:
            self.known.pop("answer", None)
            self.known.pop("etag", None)
            lists.use(None)
        self.changed()

    def _keep(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        part = self.path.with_suffix(".part")
        part.write_text(json.dumps(self.known), encoding="utf-8")  # plain letters: there may be broken ones in it
        for left in range(5, -1, -1):
            try:
                os.replace(part, self.path)
                return
            except PermissionError:  # Windows, while a virus scanner looks at it
                if not left:
                    raise
                time.sleep(0.05)

    @property
    def on(self) -> bool:
        return self.known.get("on") is not False

    @property
    def own(self) -> str:
        """The server that was typed in, if it is another one."""
        return str(self.known.get("address") or "")

    @property
    def address(self) -> str:
        return self.own or self.usual

    def choose(self, *, on: bool | None = None, address: Any = None) -> None:
        with self.lock:
            before = self.address
            if address is not None:
                typed = where(address)
                self.known["address"] = "" if typed == self.usual else typed
            if on is not None:
                self.known["on"] = on
            if self.address != before:
                self.trouble = ""
                self.known.pop("etag", None)  # the lists stay until the other server has answered
                if not self.address:
                    self.known.pop("answer", None)
            self._keep()
            self._use()

    def status(self) -> dict[str, Any]:
        with self.lock:
            now, answer = lists.now(), self.known.get("answer") or {}
            return {
                "on": self.on, "address": self.address, "own": bool(self.own), "usual": bool(self.usual),
                "version": now.version, "updated": str(answer.get("updated") or "") if now.version else "",
                "checked": self.known.get("checked") or 0, "trouble": self.trouble if self.on and self.address else "",
                "words": sum(len(now.glossary[kind]) for kind in lists.WORDS), "members": len(now.people),
            }

    # -- asking ------------------------------------------------------------------

    def check(self) -> bool:
        """Ask the server now; tells whether the lists are other ones than before.  Raises DownloadError."""
        with self.asking:
            with self.lock:
                address, etag = self.address, str(self.known.get("etag") or "")
                if not address or not self.on:
                    return False
            try:
                found = self._ask(address, etag)
                if found:
                    lists.read(found[0])  # raises if it is not what it should be
            except (lists.NotALists, BlogRssError) as exc:
                raise self._failed(address, str(exc)) from exc
            except (OSError, HTTPException) as exc:
                raise self._failed(address, network_trouble(exc)) from exc
            with self.lock:
                if address != self.address:
                    return False  # another one was chosen meanwhile
                self.trouble = ""
                self.known["checked"] = int(time.time())
                if found:
                    self.known["answer"], self.known["etag"] = found
                self._keep()
                if found:
                    self._use()
            return bool(found)

    def _failed(self, address: str, trouble: str) -> DownloadError:
        with self.lock:
            if address == self.address:
                self.trouble = trouble
        return DownloadError(trouble)

    @staticmethod
    def _ask(address: str, etag: str) -> tuple[dict[str, Any], str] | None:
        headers = {"User-Agent": "Mozilla/5.0", "Accept": "application/json", "Accept-Encoding": "gzip"}
        if etag:
            headers["If-None-Match"] = etag
        try:
            with urlopen(Request(f"{address}/{FILE}", headers=headers), timeout=30) as response:
                data = unpacked(read_limited(response, MOST, "词库"), str(response.headers.get("Content-Encoding", "")), "词库")
                etag = str(response.headers.get("ETag", ""))
        except HTTPError as exc:
            exc.close()
            if exc.code == 304:
                return None
            raise lists.NotALists("这个地址上不是词库服务器" if exc.code < 500 else f"词库服务器出了问题（{exc.code}）") from exc
        try:
            return json.loads(data), etag
        except (ValueError, RecursionError) as exc:
            raise lists.NotALists("这个地址上不是词库服务器") from exc

    # -- by itself ---------------------------------------------------------------

    def start(self) -> None:
        if self.thread and self.thread.is_alive() and not self.over.is_set():
            return
        self.over = threading.Event()
        self.thread = threading.Thread(target=self._work, args=(self.over,), name="sakamichimsg-words", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.over.set()
        self.again.set()

    def _work(self, over: threading.Event) -> None:
        wait = FIRST
        while True:
            self.again.wait(wait)
            if over.is_set():
                return
            self.again.clear()
            try:
                self.check()
                wait = EVERY * random.uniform(0.9, 1.1)  # so that not everybody asks in the same moment
            except (DownloadError, OSError):
                wait = AFTER_TROUBLE
            except Exception as exc:  # whatever a server says, there is a next time
                print(f"词库没有更新：{type(exc).__name__}: {exc}")
                wait = AFTER_TROUBLE
