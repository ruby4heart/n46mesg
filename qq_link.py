"""The way to an AstrBot that runs on another machine, such as a rented server.

There the plugin cannot reach this computer, so this program goes to the plugin:
it asks for what the plugin wants to know, and brings the answers.  Nothing has
to be opened at home; only the server needs one open port.

Both know a secret that is written into the plugin file when it is saved.  The
connection is encrypted with a certificate the plugin made for itself, and only
a plugin that proves to know the secret for exactly that certificate is told
anything.  Somebody in between therefore neither reads nor sends anything.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import secrets
import socket
import ssl
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator
from urllib.parse import urlsplit

import nearby
from nogizaka_downloader import DownloadError


DEFAULT_PORT = 6190
NEARBY = ""  # in place of an address: somewhere on this machine
ASTRBOT_PAGE = 6185  # where the page of AstrBot itself is, unless somebody changed it
WAIT_SECONDS = 25
TIMEOUT = WAIT_SECONDS + 15
CONNECT_TIMEOUT = 12
PROBE_TIMEOUT = 5
IDLE_SECONDS = 30  # the other side closes a connection nobody uses
KEPT_LINES = 3
PAUSES = (2, 5, 10, 20, 30)
ANSWER_TRIES = 4
LARGEST_CALL = 1 << 20
OTHER_PLUGIN = "服务器上的插件不是从这里保存的。请重新保存插件文件，再到 AstrBot 里安装一次"

# Takes what the plugin asks for and gives back the answer, or the path of a file.
Handler = Callable[[str, dict[str, Any], Callable[[], bool]], "dict[str, Any] | Path | bytes"]


class Refused(Exception):
    """Reached, but it is not our plugin."""


class Stranger(Exception):
    """Something took the connection, but does not talk like the plugin."""

    def __init__(self, exc: Exception, page: bool) -> None:
        super().__init__(f"{type(exc).__name__}: {exc}")
        self.page = page
        self.hung_up = isinstance(exc, (ssl.SSLEOFError, ssl.SSLZeroReturnError, ConnectionError))


def answers_like_a_page(host: str, port: int) -> bool:
    """The port of AstrBot's own page is easily taken for the port of the plugin."""
    line = http.client.HTTPConnection(host, port, timeout=PROBE_TIMEOUT)
    try:
        line.request("GET", "/")
        line.getresponse()
        return True
    except (OSError, http.client.HTTPException):
        return False
    finally:
        line.close()


def split_address(text: str) -> tuple[str, int]:
    """ "1.2.3.4", "bot.example.com:7000", also when a whole address was copied."""
    text = "".join(text.split()).replace("：", ":").replace("。", ".")
    if not text:
        raise DownloadError("先填服务器的地址")
    try:
        parts = urlsplit(text if "://" in text else f"//{text}")
        host, port = parts.hostname or "", parts.port or DEFAULT_PORT
        host.encode("idna")
    except ValueError as exc:
        raise DownloadError("这个地址不对，应该像 1.2.3.4 或 bot.example.com:6190") from exc
    if not host or "." not in host and ":" not in host and host != "localhost":
        raise DownloadError("这个地址不对，应该像 1.2.3.4 或 bot.example.com:6190")
    return host, port


def chosen_address(text: str) -> tuple[str, int]:
    """What the user types in; the port goes into the plugin file, so it has to be a free one."""
    host, port = split_address(text)
    if port == ASTRBOT_PAGE:
        raise DownloadError(f"{port} 是 AstrBot 网页的端口，插件要用另外一个。这里只写 IP 或域名，不写端口")
    return host, port


def in_words(host: str, port: int) -> str:
    host = f"[{host}]" if ":" in host else host
    return host if port == DEFAULT_PORT else f"{host}:{port}"


def proof(secret: str, who: str, *parts: str) -> str:
    return hmac.new(bytes.fromhex(secret), "|".join((who, *parts)).encode(), hashlib.sha256).hexdigest()


class NotFound(ConnectionError):
    """No plugin anywhere on this machine."""


def problem_with(exc: Exception, port: int) -> str:
    """What the user can do about it."""
    if isinstance(exc, NotFound):
        return "在这台服务器上还没有找到插件：看看 AstrBot 有没有打开，插件文件有没有装上并启用。装好以后会自动连上"
    if isinstance(exc, Refused):
        return str(exc)
    if isinstance(exc, socket.gaierror):
        return "找不到这个地址，看看有没有写错，或者这台电脑有没有联网"
    if isinstance(exc, ConnectionRefusedError):
        return f"服务器没有在 {port} 端口上等待：看看 AstrBot 有没有打开、插件有没有启用；用 Docker 的话要映射 {port} 端口"
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return f"服务器没有回应：在服务器的防火墙和安全组里放行 TCP {port} 端口"
    if port == ASTRBOT_PAGE and isinstance(exc, Stranger):
        return f"{port} 是 AstrBot 网页的端口，插件要用另外一个。地址里只写 IP 或域名，再重新保存、安装插件"
    if isinstance(exc, Stranger) and exc.page:
        return (
            f"服务器的 {port} 端口通到了一个网页，多半是 AstrBot 自己的。用 Docker 的话，端口映射要写 {port}:{port}，"
            f"不能写 {port}:{ASTRBOT_PAGE}；不用 Docker 的话，在地址后面写上别的端口，再重新保存、安装插件"
        )
    if isinstance(exc, Stranger) and exc.hung_up:
        return (
            f"服务器的 {port} 端口一连上就断开，后面没有插件在等。用 Docker 的话，端口映射要写 {port}:{port}，改完要重建容器；"
            f"这台电脑开着代理软件的话，让这个地址直连"
        )
    if isinstance(exc, (Stranger, ssl.SSLError, http.client.HTTPException, ValueError)):
        return f"服务器的 {port} 端口上是别的程序，不是坂道消息插件。在地址后面写上别的端口，再重新保存、安装插件"
    return "和服务器的连接断了，正在重试"


class Line:
    """One encrypted connection to a plugin that has proven who it is."""

    def __init__(self, host: str, port: int, secret: str) -> None:
        # There is no authority that would know this certificate; see hello().
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.http = http.client.HTTPSConnection(host, port, timeout=CONNECT_TIMEOUT, context=context)
        self.used = time.monotonic()
        try:
            self.http.connect()
            self._hello(secret)
            self.http.sock.settimeout(TIMEOUT)
        except (ssl.SSLError, http.client.HTTPException, ConnectionResetError, ConnectionAbortedError, BrokenPipeError, ValueError) as exc:
            self.close()
            raise Stranger(exc, answers_like_a_page(host, port)) from exc
        except BaseException:
            self.close()
            raise

    def _hello(self, secret: str) -> None:
        certificate = hashlib.sha256(self.http.sock.getpeercert(True)).hexdigest()
        mine = secrets.token_hex(16)
        self.headers = {}
        status, answer = self.ask("POST", "/hello", {"nonce": mine})
        if status != 200 or not isinstance(answer.get("nonce"), str) or not isinstance(answer.get("proof"), str):
            raise ValueError("not the plugin")
        if not hmac.compare_digest(answer["proof"].encode(), proof(secret, "astrbot", certificate, mine, answer["nonce"]).encode()):
            raise Refused(OTHER_PLUGIN)
        # Only good for this certificate, whose key nobody else has.
        self.headers = {"Authorization": f"Bearer {proof(secret, 'program', certificate)}"}

    def ask(self, method: str, path: str, body: dict[str, Any] | Path | bytes | None = None) -> tuple[int, dict[str, Any]]:
        if isinstance(body, Path):
            with body.open("rb") as file:
                size = str(body.stat().st_size)
                self.http.request(method, path, file, self.headers | {"Content-Type": "application/octet-stream", "Content-Length": size})
                return self._answer()
        if isinstance(body, bytes):
            self.http.request(method, path, body, self.headers | {"Content-Type": "application/octet-stream"})
            return self._answer()
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        self.http.request(method, path, data, self.headers | {"Content-Type": "application/json"})
        return self._answer()

    def _answer(self) -> tuple[int, dict[str, Any]]:
        response = self.http.getresponse()
        data = response.read(LARGEST_CALL + 1)
        if len(data) > LARGEST_CALL:
            raise ValueError("too long")
        self.used = time.monotonic()
        if response.status == 403:
            raise Refused(OTHER_PLUGIN)
        answer = json.loads(data or b"{}")
        if not isinstance(answer, dict):
            raise ValueError("not the plugin")
        return response.status, answer

    def close(self) -> None:
        self.http.close()

    def interrupt(self) -> None:
        """Ends what another thread is waiting for."""
        try:
            self.http.sock.shutdown(socket.SHUT_RDWR)
        except (OSError, AttributeError, ValueError):
            pass


class QqLink:
    """Keeps in touch with the plugin for as long as the program runs."""

    def __init__(self, handler: Handler) -> None:
        self.handler = handler
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.place: tuple[str, int, str] | None = None  # host, port, secret
        self.thread: threading.Thread | None = None
        self.stopping = False
        self.connected = False
        self.problem = ""
        self.lines: list[Line] = []
        self.near: tuple[str, int] | None = None  # where on this machine the plugin was found last
        self.listening: Line | None = None
        self.newest: dict[str, str] = {}  # the last call of each kind
        self.session = ""  # another one each time, so that the plugin does not wait for answers of the last one

    # -- switching it on and off -------------------------------------------

    def use(self, place: tuple[str, int, str] | None) -> None:
        """Where the plugin is, or None if it comes to this program by itself."""
        with self.lock:
            if place == self.place:
                return
            self.place, self.connected, self.problem = place, False, ""
            self._drop_lines()
            self.wake.set()
            if place and not self.stopping and not (self.thread and self.thread.is_alive()):
                self.thread = threading.Thread(target=self._run, name="qq-link", daemon=True)
                self.thread.start()

    def start(self, place: tuple[str, int, str] | None) -> None:
        with self.lock:
            self.stopping, self.place, self.session = False, None, secrets.token_hex(6)
            self.use(place)

    def stop(self) -> None:
        with self.lock:
            self.stopping, self.connected = True, False
            self._drop_lines()
            self.wake.set()

    def try_now(self) -> None:
        """Without waiting for the end of a pause; what was wrong before no longer counts."""
        with self.lock:
            self.problem = ""
            self.wake.set()

    # -- connections -------------------------------------------------------

    def _drop_lines(self) -> None:
        while self.lines:
            self.lines.pop().close()
        if self.listening:
            self.listening.interrupt()

    @contextmanager
    def _line(self, place: tuple[str, int, str]) -> Iterator[Line]:
        with self.lock:
            line = self.lines.pop() if self.lines and self.place == place else None
        if line and time.monotonic() - line.used > IDLE_SECONDS:
            line.close()
            line = None
        line = line or self._reach(place)
        try:
            yield line
        except BaseException:
            line.close()
            raise
        with self.lock:
            if self.place == place and not self.stopping and len(self.lines) < KEPT_LINES:
                self.lines.append(line)
            else:
                line.close()

    def _reach(self, place: tuple[str, int, str]) -> Line:
        host, port, secret = place
        if host != NEARBY:
            return Line(host, port, secret)
        if self.near:
            try:
                return Line(*self.near, secret)
            except (OSError, Refused, Stranger):
                self.near = None  # a container that is made anew has another address
        strangers: list[Exception] = []

        def is_plugin(*where: Any) -> bool:
            try:
                Line(*where, secret).close()
                return True
            except Refused as exc:
                strangers.append(exc)
            except (OSError, Stranger):
                pass  # some other program
            return False

        self.near = nearby.find(is_plugin)
        if not self.near:
            raise strangers[0] if strangers else NotFound()
        return Line(*self.near, secret)

    # -- the work ----------------------------------------------------------

    def _run(self) -> None:
        failures, before = 0, None
        while True:
            self.wake.clear()
            with self.lock:
                place = self.place
                if place is None or self.stopping:
                    self.thread = None
                    return
            if place != before:
                failures, before = 0, place
            try:
                with self._line(place) as line:
                    with self.lock:
                        if self.place != place:
                            continue
                        self.listening = line
                        # The first answer comes at once, so that the page can say that it works.
                        wait = WAIT_SECONDS if self.connected else 0
                    status, call = line.ask("GET", f"/calls?wait={wait}&session={self.session}")
                if status != 200:
                    raise ValueError("not the plugin")
                failures = 0
                with self.lock:
                    if self.place == place:
                        self.connected, self.problem = True, ""
                if call.get("id"):
                    self.newest[str(call.get("action"))] = str(call["id"])
                    threading.Thread(target=self._answer, args=(place, call), name="qq-answer", daemon=True).start()
            except Exception as exc:
                # What was fine a moment ago may be so again in a moment.
                failures += 1
                with self.lock:
                    if self.place != place or self.stopping:
                        continue
                    if failures > 1 or not self.connected:
                        problem = problem_with(exc, place[1])
                        if problem != self.problem:
                            print(f"连不上服务器上的 AstrBot 插件（端口 {place[1]}）：{type(exc).__name__}: {exc}")
                        self.connected, self.problem = False, problem
                self.wake.wait(PAUSES[min(failures, len(PAUSES)) - 1])
            finally:
                self.listening = None

    def _answer(self, place: tuple[str, int, str], call: dict[str, Any]) -> None:
        action, body = str(call.get("action") or ""), call.get("body")

        session = self.session

        def still_there() -> bool:
            """A plugin that asks the same once more has given up on the first time."""
            return self.place == place and self.session == session and not self.stopping and self.newest.get(action) == str(call["id"])

        try:
            answer = self.handler(action, body if isinstance(body, dict) else {}, still_there)
        except Exception as exc:
            answer = {"error": str(exc) if isinstance(exc, DownloadError) else "程序出错了"}
            if not isinstance(exc, DownloadError):
                print(f"没能回答 AstrBot 插件：{type(exc).__name__}: {exc}")
        taken = self._bring(place, str(call["id"]), answer)
        if taken is False and isinstance(answer, dict) and answer.get("job"):
            self.handler("untaken", {"id": answer["job"]["id"]}, still_there)

    def _bring(self, place: tuple[str, int, str], call_id: str, answer: dict[str, Any] | Path | bytes) -> bool | None:
        """Whether the plugin took the answer; None if that cannot be known."""
        sent = False
        for attempt in range(ANSWER_TRIES):
            if attempt:
                time.sleep(PAUSES[attempt - 1])
            if self.stopping or self.place != place:
                break
            try:
                with self._line(place) as line:
                    sent = True
                    return line.ask("POST", f"/answer/{call_id}", answer)[1].get("taken") is True
            except FileNotFoundError:
                answer = {"error": "这个文件已经不在电脑上了"}
            except Exception as exc:
                print(f"没能把回答交给 AstrBot 插件：{type(exc).__name__}")
        return None if sent else False
