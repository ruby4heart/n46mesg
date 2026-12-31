"""Two doors to the word lists: one that everybody may read at, and one for the owner.

The first only ever sends the same few answers, which are ready in memory, and does not
write down who has asked.  The second one asks for a password, and is encrypted with a
certificate that was made here; whoever does not open its port in the firewall can still
reach it through SSH.
"""

from __future__ import annotations

import gzip
import json
import os
import signal
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from answering.basics import DownloadError
from gate import SHORTEST, Gate, cookie_line

from .book import Book


PORT = int(os.environ.get("WORDS_PORT", "5248"))
DATA = Path(os.environ.get("WORDS_DATA", "/data"))
PAGE = Path(__file__).resolve().parent / "page"
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml"}
FILES = {"/": "index.html", "/page.css": "page.css", "/page.js": "page.js", "/icon.svg": "icon.svg"}
COOKIE = "sakamichiwords"
AT_ONCE = 120  # visitors; whoever comes then is sent away
SLOWEST = 15.0  # seconds
MOST = 2_000_000  # bytes that the owner may send
SAFE = {
    "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'",
}


class Counter:
    """How often it was asked for today, for the owner; nobody else is counted or named."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.day, self.count = "", 0

    def one_more(self, more: int = 1) -> int:
        with self.lock:
            if (today := time.strftime("%Y-%m-%d")) != self.day:
                self.day, self.count = today, 0
            self.count += more
            return self.count


class Door(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, address: tuple[str, int], handler: type, book: Book, *, gate: Gate | None = None,
                 context: ssl.SSLContext | None = None, counter: Counter | None = None) -> None:
        self.book, self.gate, self.context = book, gate, context
        self.counter = counter or Counter()
        self.room = threading.BoundedSemaphore(AT_ONCE)
        self.lists: tuple[str, bytes] = ("", b"")
        super().__init__(address, handler)

    def get_request(self) -> tuple[Any, Any]:
        line, where = self.socket.accept()
        line.settimeout(SLOWEST)
        if self.context:  # the greeting is left to the thread of this visitor
            line = self.context.wrap_socket(line, server_side=True, do_handshake_on_connect=False)
        return line, where

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self.room.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.room.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.room.release()

    def handle_error(self, request: Any, client_address: Any) -> None:
        if not isinstance(sys.exception(), (OSError, TimeoutError)):  # of which the encryption is one
            print(f"出错了：{sys.exception()!r}", flush=True)

    def listing(self) -> bytes:
        """What the public page shows, packed; made once for every version."""
        etag, data = self.lists
        if etag != self.book.etag:
            etag = self.book.etag
            data = gzip.compress(json.dumps(self.book.listing(owner=False), ensure_ascii=False).encode("utf-8"), mtime=0)
            self.lists = etag, data
        return data


class Visitor(BaseHTTPRequestHandler):
    server: Door
    server_version, sys_version = "words", ""
    cookie = ""

    def log_message(self, format: str, *args: Any) -> None:
        """Who asks is nobody's business."""

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/words.json":
            self.server.counter.one_more()
            self._lists()
        elif path == "/list.json":
            self._send(HTTPStatus.OK, self.server.listing(), "application/json", packed=True)
        elif name := FILES.get(path):
            self._file(name)
        else:
            self._say(HTTPStatus.NOT_FOUND, {"error": "这里没有这个页面"})

    do_HEAD = do_GET

    def _lists(self) -> None:
        book = self.server.book
        with book.lock:
            etag, plain, packed = book.etag, book.plain, book.packed
        if self.headers.get("If-None-Match", "").removeprefix("W/") == etag:
            self.send_response(HTTPStatus.NOT_MODIFIED)
            self.send_header("ETag", etag)
            self.end_headers()
            return
        wanted = "gzip" in self.headers.get("Accept-Encoding", "")
        self._send(HTTPStatus.OK, packed if wanted else plain, "application/json", packed=wanted, ETag=etag)

    def _file(self, name: str) -> None:
        text = (PAGE / name).read_text(encoding="utf-8")
        if self.server.gate:
            text = text.replace("<html ", "<html data-owner ", 1)
        self._send(HTTPStatus.OK, text.encode("utf-8"), TYPES[Path(name).suffix])

    def _say(self, status: HTTPStatus, answer: dict[str, Any]) -> None:
        self._send(status, json.dumps(answer, ensure_ascii=False).encode("utf-8"), "application/json")

    def _send(self, status: HTTPStatus, data: bytes, kind: str, *, packed: bool = False, **headers: str) -> None:
        self.send_response(status)
        more = {"Content-Encoding": "gzip"} if packed else {}
        if self.cookie:
            more["Set-Cookie"] = self.cookie
        for name, value in (SAFE | {"Content-Type": f"{kind}; charset=utf-8", "Content-Length": str(len(data)), "Cache-Control": "no-cache", "Vary": "Accept-Encoding"} | headers | more).items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)


class Owner(Visitor):
    """The same page, but one can change what it shows."""

    @property
    def gate(self) -> Gate:
        assert self.server.gate
        return self.server.gate

    def do_GET(self) -> None:
        if urlsplit(self.path).path != "/api/list":
            super().do_GET()
        elif self._is_inside():
            self._say(HTTPStatus.OK, self._listing())

    def _listing(self, found: dict[str, Any] | None = None) -> dict[str, Any]:
        return (found or self.server.book.listing()) | {"asked": self.server.counter.one_more(0), "port": PORT}

    def _is_inside(self) -> bool:
        if self.gate.knows(self.headers.get("Cookie", "")):
            return True
        self._say(HTTPStatus.UNAUTHORIZED, {"error": "请先输入密码"})
        return False

    def do_POST(self) -> None:
        origin, host = self.headers.get("Origin", ""), self.headers.get("Host", "")
        length = self.headers.get("Content-Length", "")
        if urlsplit(origin).netloc != host or not self.headers.get("Content-Type", "").startswith("application/json"):
            self._say(HTTPStatus.FORBIDDEN, {"error": "请求无效"})
            return
        if not length.isdigit() or int(length) > MOST:
            self.close_connection = True
            self._say(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "文件太大了"})
            return
        try:
            body = json.loads(self.rfile.read(int(length)))
            if not isinstance(body, dict):
                raise ValueError
        except (ValueError, RecursionError):
            self._say(HTTPStatus.BAD_REQUEST, {"error": "请求无效"})
            return
        try:
            self._do(urlsplit(self.path).path, body)
        except DownloadError as exc:
            self._say(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    def _do(self, path: str, body: dict[str, Any]) -> None:
        cookies, where = self.headers.get("Cookie", ""), self.client_address[0]
        if path == "/api/enter":
            self._welcome(self.gate.enter(str(body.get("password") or ""), where))
            self._say(HTTPStatus.OK, self._listing())
        elif not self._is_inside():
            return
        elif path == "/api/change":
            self._say(HTTPStatus.OK, self._listing(self.server.book.change(body)))
        elif path == "/api/leave":
            self.gate.leave(cookies)
            self._welcome("")
            self._say(HTTPStatus.OK, {})
        elif path == "/api/password":
            if len(wanted := str(body.get("password") or "").strip()) < SHORTEST:
                raise DownloadError(f"新密码至少要 {SHORTEST} 位")
            self.gate.enter(str(body.get("old") or ""), where)
            self._welcome(self.gate.enter(self.gate.set_password(wanted), where))
            self._say(HTTPStatus.OK, {})
        else:
            self._say(HTTPStatus.NOT_FOUND, {"error": "请求无效"})

    def _welcome(self, token: str) -> None:
        self.cookie = cookie_line(token, encrypted=isinstance(self.connection, ssl.SSLSocket), cookie=COOKIE)


def own_certificate(path: Path) -> ssl.SSLContext:
    """Made here once.  A browser warns of it, as nobody vouches for it, but what is sent is encrypted."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    try:
        context.load_cert_chain(path)
    except (OSError, ssl.SSLError):
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:  # for nobody else to read
            key, certificate, both = (Path(folder) / name for name in ("key", "certificate", "both"))
            subprocess.run([
                "openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-days", "3650",
                "-subj", "/CN=sakamichi-words", "-addext", "subjectAltName=DNS:sakamichi-words", "-keyout", key, "-out", certificate,
            ], check=True, capture_output=True)
            both.touch(mode=0o600)
            both.write_bytes(key.read_bytes() + certificate.read_bytes())
            os.replace(both, path)
        context.load_cert_chain(path)
    return context


def run() -> None:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    book = Book(DATA / "words.json")
    counter = Counter()
    public = Door(("0.0.0.0", PORT), Visitor, book, counter=counter)
    own = Door(("0.0.0.0", PORT + 1), Owner, book, gate=Gate(DATA / "door.json", cookie=COOKIE),
               context=own_certificate(DATA / "certificate.pem"), counter=counter)
    threading.Thread(target=own.serve_forever, name="owner", daemon=True).start()
    print(f"词库第 {book.now.version} 版：http 端口 {PORT} 给所有人读，https 端口 {PORT + 1} 用密码修改", flush=True)
    public.serve_forever()


if __name__ == "__main__":
    if sys.argv[1:] == ["password"]:
        print(Gate(DATA / "door.json", cookie=COOKIE).set_password())
    elif sys.argv[1:] in ([], ["run"]):
        run()
    else:
        sys.exit("用法：python -m wordserver [run|password]")
