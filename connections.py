"""GET requests over connections that stay open.

A new connection costs several round trips to Japan before the first byte
arrives, and urllib makes one for every single file.  Here the next request to
the same server goes out over a connection that is open already.
"""

from __future__ import annotations

import base64
import io
import threading
import time
from http.client import (
    BadStatusLine,
    HTTPConnection,
    HTTPException,
    HTTPResponse,
    HTTPSConnection,
)
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import Request, getproxies, proxy_bypass, urlopen


IDLE_SECONDS = 40.0  # servers close an unused connection after about a minute
IDLE_LIMIT = 8  # for each server
SMALL_ANSWER = 64 * 1024


class Answer:
    """What a request brought, used like the result of urlopen()."""

    def __init__(self, lines: "Lines", key: tuple[str, ...], line: HTTPConnection, response: HTTPResponse) -> None:
        self._lines, self._key, self._line, self._response = lines, key, line, response
        self.status = response.status
        self.headers = response.headers

    def read(self, size: int | None = None) -> bytes:
        try:
            data = self._response.read() if size is None else self._response.read(size)
        except HTTPException as exc:
            raise URLError(exc) from exc
        if not data and self._response.length:  # read(size) would pass for the end
            raise URLError("传到一半就断开了")
        return data

    def __enter__(self) -> "Answer":
        return self

    def __exit__(self, *_: Any) -> None:
        # Only a connection whose answer was read to the end can be used again.
        if self._response.isclosed() and not self._response.will_close:
            self._lines.give_back(self._key, self._line)
        else:
            self._line.close()


class Lines:
    """Open connections, by server."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.idle: dict[tuple[str, ...], list[tuple[float, HTTPConnection]]] = {}

    def open(self, request: Request, timeout: float) -> Any:
        """Like urlopen(), for requests without a body."""
        address = urlsplit(request.full_url)
        proxy = self._proxy(address.scheme, address.hostname or "")
        if address.scheme not in {"http", "https"} or (address.scheme == "http" and proxy):
            return urlopen(request, timeout=timeout)
        key = (address.scheme, address.netloc, proxy)
        target = (address.path or "/") + (f"?{address.query}" if address.query else "")
        while True:
            line = self._take(key)
            used_before = line is not None
            if line is None:
                line = self._connect(key, timeout)
            elif line.sock is not None:
                line.sock.settimeout(timeout)
            try:
                line.request("GET", target, headers=dict(request.header_items()))
                response = line.getresponse()
            except (ConnectionError, BadStatusLine) as exc:  # includes RemoteDisconnected
                line.close()
                if used_before:
                    continue  # it had been closed at the other end
                raise URLError(exc) from exc
            except (OSError, HTTPException) as exc:
                line.close()
                raise URLError(exc) from exc
            answer = Answer(self, key, line, response)
            if response.status < 300 or response.status == 304:
                return answer
            with answer:
                body = response.read(SMALL_ANSWER)
            if response.status in {301, 302, 303, 307, 308}:
                return urlopen(request, timeout=timeout)
            raise HTTPError(
                request.full_url, response.status, response.reason, response.headers, io.BytesIO(body)
            )

    @staticmethod
    def _proxy(scheme: str, host: str) -> str:
        """Host and port of the proxy that Windows is set to, with its sign-in."""
        proxy = getproxies().get(scheme, "")
        return "" if not proxy or proxy_bypass(host) else proxy.split("://", 1)[-1].rstrip("/")

    @staticmethod
    def _connect(key: tuple[str, ...], timeout: float) -> HTTPConnection:
        scheme, server, proxy = key
        if scheme == "http":
            return HTTPConnection(server, timeout=timeout)
        if not proxy:
            return HTTPSConnection(server, timeout=timeout)
        user, _, place = proxy.rpartition("@")
        line = HTTPSConnection(place, timeout=timeout)
        headers = {}
        if user:
            secret = base64.b64encode(unquote(user).encode()).decode("ascii")
            headers["Proxy-Authorization"] = f"Basic {secret}"
        line.set_tunnel(server, headers=headers)
        return line

    def _take(self, key: tuple[str, ...]) -> HTTPConnection | None:
        with self.lock:
            lines = self.idle.get(key, [])
            while lines:
                since, line = lines.pop()
                if time.monotonic() - since < IDLE_SECONDS:
                    return line
                line.close()
        return None

    def give_back(self, key: tuple[str, ...], line: HTTPConnection) -> None:
        with self.lock:
            now = time.monotonic()
            for lines in self.idle.values():
                while lines and now - lines[0][0] >= IDLE_SECONDS:
                    lines.pop(0)[1].close()
            lines = self.idle.setdefault(key, [])
            if len(lines) < IDLE_LIMIT:
                lines.append((now, line))
                return
        line.close()


_lines = Lines()
open_url = _lines.open
