"""The Message sites in a browser profile owned by this program.

Signing in and visiting a site run in a normal window of the Edge or Chrome already installed on the
computer, but with a private profile directory, so neither a browser extension
nor the user's everyday browser profile is involved.  The saved session is
later reused headlessly to read a fresh bearer token from the Message page.

The site keeps its bearer token for an hour and asks for another one only in
its last ten seconds, or when the API answers 401.  What it is given a new one
for is a cookie, so a sign-in lasts for as long as that cookie does.
"""

from __future__ import annotations

import base64
import hashlib
import itertools
import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse
from urllib.request import ProxyHandler, Request, build_opener

from nogizaka_downloader import get_service_profile, token_expiry


UTC = timezone.utc
SIGNED_OUT_SECONDS = 12.0  # the site asks its API without a token for this long: nobody is signed in
STORING_SECONDS = 1.5  # until the page has stored what it was given
FINISHING_SECONDS = 10.0  # a renewal that is under way is not cut off by the end of the program


class BrowserLoginError(RuntimeError):
    pass


class BrowserUnavailableError(BrowserLoginError):
    pass


class BrowserCaptureTimeout(BrowserLoginError):
    """The page did not get as far as using a token; says nothing about the sign-in."""


class SignedOutError(BrowserLoginError):
    """The site itself no longer accepts the saved sign-in."""


class TokenKeptError(BrowserLoginError):
    """Signed in, but the site goes on using the token it has."""


class DevToolsSocket:
    """Minimal RFC 6455 client sufficient for the login browser's localhost DevTools."""

    def __init__(self, url: str, timeout: float = 5.0) -> None:
        parsed = urlparse(url)
        if parsed.scheme != "ws" or parsed.hostname not in {"127.0.0.1", "localhost"}:
            raise BrowserLoginError("浏览器调试地址不是安全的本机 WebSocket")
        self.host = parsed.hostname
        self.port = parsed.port or 80
        self.path = parsed.path or "/"
        if parsed.query:
            self.path += "?" + parsed.query
        self.socket = socket.create_connection((self.host, self.port), timeout=timeout)
        self.socket.settimeout(timeout)
        key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        request = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {self.host}:{self.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        self.socket.sendall(request)
        response = self._read_headers()
        first_line = response.split(b"\r\n", 1)[0]
        if b" 101 " not in first_line:
            self.close()
            raise BrowserLoginError(
                "浏览器拒绝本机调试连接：" + first_line.decode("latin-1", "replace")
            )
        expected = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        if f"sec-websocket-accept: {expected}".lower().encode("ascii") not in response.lower():
            self.close()
            raise BrowserLoginError("浏览器调试连接握手校验失败")

    def _read_headers(self) -> bytes:
        data = bytearray()
        while b"\r\n\r\n" not in data:
            chunk = self.socket.recv(4096)
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > 65536:
                break
        return bytes(data)

    def _read_exact(self, size: int) -> bytes:
        data = bytearray()
        while len(data) < size:
            chunk = self.socket.recv(size - len(data))
            if not chunk:
                raise BrowserLoginError("浏览器调试连接已关闭")
            data.extend(chunk)
        return bytes(data)

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        mask = secrets.token_bytes(4)
        length = len(payload)
        header = bytearray([0x80 | opcode])
        if length < 126:
            header.append(0x80 | length)
        elif length <= 0xFFFF:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask)
        masked = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
        self.socket.sendall(bytes(header) + masked)

    def send_json(self, value: dict[str, Any]) -> None:
        self._send_frame(0x1, json.dumps(value, separators=(",", ":")).encode("utf-8"))

    def receive_json(self, timeout: float = 1.0) -> dict[str, Any] | None:
        self.socket.settimeout(max(0.05, timeout))
        fragments = bytearray()
        started = False
        while True:
            try:
                header = self._read_exact(2)
            except socket.timeout:
                return None
            fin = bool(header[0] & 0x80)
            opcode = header[0] & 0x0F
            masked = bool(header[1] & 0x80)
            length = header[1] & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else b""
            payload = self._read_exact(length) if length else b""
            if masked:
                payload = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
            if opcode == 0x8:
                raise BrowserLoginError("浏览器调试连接已结束")
            if opcode == 0x9:
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue
            if opcode == 0x1:
                fragments = bytearray(payload)
                started = True
            elif opcode == 0x0 and started:
                fragments.extend(payload)
            else:
                continue
            if not fin:
                continue
            try:
                decoded = json.loads(fragments.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None
            return decoded if isinstance(decoded, dict) else None

    def close(self) -> None:
        try:
            self.socket.close()
        except OSError:
            pass

    def __enter__(self) -> "DevToolsSocket":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


def find_browser(configured: str = "", signed_in: str = "") -> Path:
    """Locate the browser that holds the sign-in, else Chrome, or the Edge that ships with Windows."""
    candidates: list[Path] = []
    if configured:
        candidates.append(Path(configured).expanduser())
    programs = ["Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"]
    if signed_in == "edge":
        programs.reverse()
    for suffix in programs:
        for environment in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(environment, "")
            if base:
                candidates.append(Path(base) / suffix)
    for command in ("chrome", "msedge", "google-chrome", "microsoft-edge", "chromium"):
        located = shutil.which(command)
        if located:
            candidates.append(Path(located))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise BrowserUnavailableError(
        "找不到 Microsoft Edge 或 Google Chrome，请安装其中之一，"
        "或在 config.local.json 的 token_maintenance.browser_path 中指定路径"
    )


def browser_name(path: Path) -> str:
    return "Microsoft Edge" if "edge" in path.stem.lower() else "Google Chrome"


def profile_name(path: Path) -> str:
    """Edge and Chrome cannot read each other's encrypted cookies, so each has a folder."""
    return "edge" if browser_name(path) == "Microsoft Edge" else "chrome"


def used_profile(profile_root: Path) -> str:
    """Of which browser the folder was used last; installing another one must not sign anybody out."""
    used: dict[str, float] = {}
    for name in ("chrome", "edge"):
        try:
            used[name] = (profile_root / name / "Local State").stat().st_mtime
        except OSError:
            pass
    return max(used, key=lambda name: used[name]) if used else ""


class BrowserTokenCapture:
    """Runs one sign-in or one token capture at a time on the private profile."""

    def __init__(
        self,
        browser_path: Path,
        profile_root: Path,
        stop_event: threading.Event,
    ) -> None:
        self.browser_path = browser_path
        self.profile_directory = profile_root / profile_name(browser_path)
        self.stop_event = stop_event
        self.process: subprocess.Popen[bytes] | None = None
        # Until when the site takes the sign-in; known after a capture.
        self.session_until: datetime | None = None
        # For the browser, where it differs from the one of this program.
        self.environment: dict[str, str] | None = None

    def _common_arguments(self) -> list[str]:
        return [
            str(self.browser_path),
            f"--user-data-dir={self.profile_directory}",
            "--no-first-run",
            "--no-default-browser-check",
        ]

    def login_arguments(self, service_id: str, path: str = "/", size: str = "1080,820") -> list[str]:
        """Build a plain browser launch in which Google permits sign-in.

        This window must not expose a DevTools port, run headless, or carry
        automation switches.
        """
        return [
            *self._common_arguments(),
            "--disable-background-mode",
            f"--window-size={size}",
            # A window of its own, without tabs and address bar.
            f"--app={get_service_profile(service_id).origin}{path}",
        ]

    def visit_arguments(self, service_id: str, path: str) -> list[str]:
        """The site is made for telephones, and fills a window that is as narrow as one."""
        return self.login_arguments(service_id, path, "520,860")

    def capture_arguments(self) -> list[str]:
        return [
            *self._common_arguments(),
            "--window-size=1080,820",
            "--headless=new",
            "--remote-debugging-address=127.0.0.1",
            "--remote-debugging-port=0",
            "--disable-sync",
            "--disable-component-update",
            "--disable-features=Translate,MediaRouter",
            "about:blank",
        ]

    def _start_process(self, arguments: list[str], *, visible: bool) -> None:
        self.profile_directory.mkdir(parents=True, exist_ok=True)
        # Renewals happen while the user is busy with something else.
        priority = 0 if os.name != "nt" else 0x20 if visible else 0x4000
        try:
            self.process = subprocess.Popen(
                arguments,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=priority,
                env=self.environment,
            )
        except OSError as exc:
            raise BrowserUnavailableError(f"无法启动登录浏览器：{exc}") from exc

    def visit(self, service_id: str, path: str, *, meanwhile: Callable[[], None]) -> None:
        """Show a page of the site, signed in, and return once the user has closed it."""
        self._show(self.visit_arguments(service_id, path), meanwhile)

    def _show(self, arguments: list[str], meanwhile: Callable[[], None]) -> None:
        self._start_process(arguments, visible=True)
        try:
            while self.process and self.process.poll() is None:
                if self.stop_event.wait(0.25):
                    return
                meanwhile()
        finally:
            # A window that is still being read outlives the program.
            self.process = None

    def open_another(self, service_id: str, path: str) -> None:
        """One more window of the browser that is open already, which takes this over."""
        self._start_process(self.visit_arguments(service_id, path), visible=True)
        threading.Thread(target=self.process.wait, daemon=True).start()
        self.process = None

    def login(self, service_id: str, *, meanwhile: Callable[[], None] = lambda: None) -> None:
        """Open the sign-in window and return once the user has closed it, however long that takes.

        It is never closed from here: a browser that is ended loses the cookies
        it has not written yet, and with them the sign-in that was just made.
        """
        self._show(self.login_arguments(service_id), meanwhile)
        if self.stop_event.is_set():
            raise BrowserLoginError("程序正在退出，登录已取消")

    def capture(self, service_id: str, *, timeout: float, worn: str = "") -> str:
        """Open the Message page headlessly and return the bearer token it uses.

        ``worn`` is a token that is about to run out: the page is made to ask
        for another one.
        """
        port_file = self.profile_directory / "DevToolsActivePort"
        self._close_leftover(port_file)
        port_file.unlink(missing_ok=True)
        self._start_process(self.capture_arguments(), visible=False)
        browser_socket = ""
        try:
            port, browser_socket = self._wait_debug_port(port_file)
            with DevToolsSocket(self._page_socket(port), timeout=5) as websocket:
                token = self._wait_token(websocket, service_id, timeout, worn)
                self.session_until = self._session_end(websocket, service_id)
            return token
        finally:
            self.close(browser_socket)

    @staticmethod
    def _close_leftover(port_file: Path) -> None:
        """End a hidden browser that outlived the program; it would keep the folder to itself."""
        try:
            port, path = port_file.read_text(encoding="utf-8").split()[:2]
            address = f"ws://127.0.0.1:{int(port)}{path}"
            if not path.startswith("/devtools/browser/"):
                return
            with DevToolsSocket(address, timeout=2) as websocket:
                websocket.send_json({"id": 1, "method": "Browser.close"})
                for _ in range(20):
                    websocket.receive_json(0.5)  # ends with an error once the browser is gone
        except (BrowserLoginError, OSError, ValueError):
            pass

    def _wait_debug_port(self, port_file: Path, timeout: float = 20.0) -> tuple[int, str]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not self.stop_event.is_set():
            if self.process and self.process.poll() is not None:
                raise BrowserLoginError("登录浏览器没有正常启动；如果登录窗口仍然打开，请先关闭它")
            try:
                lines = port_file.read_text(encoding="utf-8").splitlines()
                port = int(lines[0])
                path = lines[1].strip()
                if 1 <= port <= 65535 and path.startswith("/devtools/browser/"):
                    return port, f"ws://127.0.0.1:{port}{path}"
            except (OSError, ValueError, IndexError):
                pass
            self.stop_event.wait(0.15)
        raise BrowserLoginError("等待登录浏览器的本机接口超时")

    def _page_socket(self, port: int) -> str:
        opener = build_opener(ProxyHandler({}))
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not self.stop_event.is_set():
            try:
                with opener.open(
                    Request(f"http://127.0.0.1:{port}/json/list"), timeout=3
                ) as response:
                    targets = json.loads(response.read())
            except (OSError, ValueError):
                targets = []
            for target in targets:
                if target.get("type") == "page" and target.get("webSocketDebuggerUrl"):
                    return str(target["webSocketDebuggerUrl"])
            self.stop_event.wait(0.15)
        raise BrowserLoginError("找不到登录浏览器的 Message 页面")

    @staticmethod
    def _bearer(headers: Any) -> str:
        if not isinstance(headers, dict):
            return ""
        for name, value in headers.items():
            if str(name).lower() == "authorization":
                scheme, _, token = str(value).strip().partition(" ")
                return token.strip() if scheme.lower() == "bearer" else ""
        return ""

    def _wait_token(
        self,
        websocket: DevToolsSocket,
        service_id: str,
        timeout: float,
        worn: str = "",
    ) -> str:
        profile = get_service_profile(service_id)
        numbers = itertools.count(1)

        def send(method: str, **params: Any) -> None:
            websocket.send_json({"id": next(numbers), "method": method, "params": params})

        def too_old(token: str) -> bool:
            expiry = token_expiry(token)
            return token == worn or bool(expiry and expiry <= datetime.now(tz=UTC) + timedelta(minutes=2))

        send("Network.enable")
        send("Page.enable")
        # Every request to the API waits for an answer below.
        send("Fetch.enable", patterns=[{"urlPattern": profile.api_base + "/*"}])
        send("Page.navigate", url=profile.origin + "/")
        renewal = profile.api_base + "/update_token"
        renewals: set[str] = set()
        asked = 0.0  # when the page was told that its token has run out
        nameless = 0.0  # when it first asked for something without a token
        deadline = time.monotonic() + timeout
        while True:
            now = time.monotonic()
            if self.stop_event.is_set() and not (asked and now < asked + FINISHING_SECONDS):
                raise BrowserLoginError("程序正在退出，Token 刷新已取消")
            if nameless and not asked and now > nameless + SIGNED_OUT_SECONDS:
                raise SignedOutError("官网上已经不是登录状态")
            if now >= deadline:
                break
            event = websocket.receive_json(min(0.5, max(0.05, deadline - now))) or {}
            method, params = event.get("method"), event.get("params")
            if not isinstance(params, dict):
                continue
            if method == "Fetch.requestPaused":
                request = params.get("request", {})
                token = self._bearer(request.get("headers"))
                preflight = str(request.get("method", "")).upper() == "OPTIONS"
                if token and not too_old(token):
                    send("Fetch.disable")  # lets everything go on that is waiting
                    # Let the page finish storing the renewed session before it closes.
                    time.sleep(STORING_SECONDS)
                    return token
                if token and not preflight:
                    # What the API would answer a little later anyway.
                    asked = asked or now
                    send(
                        "Fetch.fulfillRequest",
                        requestId=params.get("requestId"),
                        responseCode=401,
                        responseHeaders=[
                            {"name": "Access-Control-Allow-Origin", "value": profile.origin},
                            {"name": "Access-Control-Allow-Credentials", "value": "true"},
                            {"name": "Content-Type", "value": "application/json"},
                        ],
                        body=base64.b64encode(b'{"code":"unauthorized","message":""}').decode("ascii"),
                    )
                    continue
                if str(request.get("url", "")).startswith(renewal):
                    asked = asked or now
                elif not preflight:
                    nameless = nameless or now
                send("Fetch.continueRequest", requestId=params.get("requestId"))
            elif method == "Network.requestWillBeSent":
                if str(params.get("request", {}).get("url", "")).startswith(renewal):
                    renewals.add(str(params.get("requestId", "")))
            elif method == "Network.responseReceived" and params.get("requestId") in renewals:
                status = int(params.get("response", {}).get("status", 0) or 0)
                if status == 400:  # the one answer upon which the site signs out
                    time.sleep(STORING_SECONDS)
                    raise SignedOutError("官网不再接受以前的登录")
                if status >= 400:
                    raise BrowserLoginError(f"官网暂时没有给新的登录凭证（{status}）")
            elif method == "Network.loadingFailed" and params.get("requestId") in renewals:
                raise BrowserLoginError("续期时网络断开了")
        if asked:
            raise TokenKeptError("官网还在用原来的登录，到期后再换")
        raise BrowserCaptureTimeout("暂时打不开 Message 官网")

    @staticmethod
    def _session_end(websocket: DevToolsSocket, service_id: str) -> datetime | None:
        """When the cookie runs out for which the site is given new tokens; its value is left alone."""
        profile = get_service_profile(service_id)
        request = 100_000
        try:
            websocket.send_json({
                "id": request, "method": "Network.getCookies",
                "params": {"urls": [profile.api_base + "/update_token"]},
            })
            for _ in range(200):
                answer = websocket.receive_json(2.0)
                if answer is None:
                    return None
                if answer.get("id") == request:
                    cookies = answer.get("result", {}).get("cookies", [])
                    ends = [
                        float(cookie.get("expires", -1)) for cookie in cookies
                        if cookie.get("httpOnly") and float(cookie.get("expires", -1)) > 0
                    ]
                    return datetime.fromtimestamp(max(ends), tz=UTC) if ends else None
        except (BrowserLoginError, OSError, ValueError, OverflowError):
            pass
        return None

    def close(self, browser_socket: str = "") -> None:
        process, self.process = self.process, None
        if process is None or process.poll() is not None:
            return
        if browser_socket:
            # Killing the browser loses cookies it has not flushed yet, which
            # would throw away a session the site has just renewed.
            try:
                with DevToolsSocket(browser_socket, timeout=5) as websocket:
                    websocket.send_json({"id": 1, "method": "Browser.close"})
                process.wait(timeout=10)
                return
            except (BrowserLoginError, OSError, subprocess.TimeoutExpired):
                pass
        try:
            process.terminate()
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
        except OSError:
            pass
