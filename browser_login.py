"""The Message sites in a browser profile owned by this program.

Signing in and visiting a site run in a normal window of the Edge or Chrome already installed on the
computer, but with a private profile directory, so neither a browser extension
nor the user's everyday browser profile is involved.  The saved session is
later reused headlessly to read a fresh bearer token from the Message page.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse
from urllib.request import ProxyHandler, Request, build_opener

from nogizaka_downloader import get_service_profile


class BrowserLoginError(RuntimeError):
    pass


class BrowserUnavailableError(BrowserLoginError):
    pass


class BrowserCaptureTimeout(BrowserLoginError):
    pass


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


def find_browser(configured: str = "") -> Path:
    """Locate Chrome, or the Edge that ships with Windows."""
    candidates: list[Path] = []
    if configured:
        candidates.append(Path(configured).expanduser())
    for suffix in (
        "Google/Chrome/Application/chrome.exe",
        "Microsoft/Edge/Application/msedge.exe",
    ):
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


class BrowserTokenCapture:
    """Runs one sign-in or one token capture at a time on the private profile."""

    def __init__(
        self,
        browser_path: Path,
        profile_root: Path,
        stop_event: threading.Event,
    ) -> None:
        self.browser_path = browser_path
        # Edge and Chrome cannot read each other's encrypted cookies.
        self.profile_directory = profile_root / (
            "edge" if browser_name(browser_path) == "Microsoft Edge" else "chrome"
        )
        self.stop_event = stop_event
        self.process: subprocess.Popen[bytes] | None = None

    def _common_arguments(self) -> list[str]:
        return [
            str(self.browser_path),
            f"--user-data-dir={self.profile_directory}",
            "--no-first-run",
            "--no-default-browser-check",
            "--window-size=1080,820",
        ]

    def login_arguments(self, service_id: str) -> list[str]:
        """Build a plain browser launch in which Google permits sign-in.

        This window must not expose a DevTools port, run headless, or carry
        automation switches.
        """
        return [
            *self._common_arguments(),
            "--disable-background-mode",
            # A window of its own, without tabs and address bar.
            f"--app={get_service_profile(service_id).origin}/",
        ]

    def capture_arguments(self) -> list[str]:
        return [
            *self._common_arguments(),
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
            )
        except OSError as exc:
            raise BrowserUnavailableError(f"无法启动登录浏览器：{exc}") from exc

    def visit(self, service_id: str, *, meanwhile: Callable[[], None]) -> None:
        """Show the site, signed in, and return once the user has closed it."""
        self._start_process(self.login_arguments(service_id), visible=True)
        try:
            while self.process and self.process.poll() is None:
                if self.stop_event.wait(0.25):
                    return
                meanwhile()
        finally:
            # A window that is still being read outlives the program.
            self.process = None

    def open_another(self, service_id: str) -> None:
        """One more window of the browser that is open already, which takes this over."""
        self._start_process(self.login_arguments(service_id), visible=True)
        threading.Thread(target=self.process.wait, daemon=True).start()
        self.process = None

    def login(self, service_id: str, *, timeout: float) -> None:
        """Open the sign-in window and return once the user has closed it."""
        self._start_process(self.login_arguments(service_id), visible=True)
        deadline = time.monotonic() + timeout
        try:
            while self.process and self.process.poll() is None:
                if self.stop_event.wait(0.25):
                    raise BrowserLoginError("程序正在退出，登录已取消")
                if time.monotonic() >= deadline:
                    raise BrowserCaptureTimeout("等待登录窗口关闭超时；登录成功后请关闭整个登录窗口")
        finally:
            self.close()

    def capture(self, service_id: str, *, timeout: float) -> str:
        """Open the Message page headlessly and return the bearer token it uses."""
        port_file = self.profile_directory / "DevToolsActivePort"
        port_file.unlink(missing_ok=True)
        self._start_process(self.capture_arguments(), visible=False)
        browser_socket = ""
        try:
            port, browser_socket = self._wait_debug_port(port_file)
            with DevToolsSocket(self._page_socket(port), timeout=5) as websocket:
                token = self._wait_token(websocket, service_id, timeout)
            # Let the page finish storing the renewed session before it closes.
            self.stop_event.wait(1.5)
            return token
        finally:
            self.close(browser_socket)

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
    ) -> str:
        profile = get_service_profile(service_id)
        for command_id, (method, params) in enumerate(
            (
                ("Network.enable", {}),
                ("Page.enable", {}),
                ("Page.navigate", {"url": profile.origin + "/"}),
            ),
            start=1,
        ):
            websocket.send_json({"id": command_id, "method": method, "params": params})
        # The two request events arrive in either order, and only one of them
        # carries the URL, so remember whichever half came first.
        urls: dict[str, str] = {}
        tokens: dict[str, str] = {}
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not self.stop_event.is_set():
            event = websocket.receive_json(min(1.0, max(0.05, deadline - time.monotonic())))
            params = (event or {}).get("params")
            if not isinstance(params, dict):
                continue
            request_id = str(params.get("requestId", ""))
            if event["method"] == "Network.requestWillBeSent":
                request = params.get("request", {})
                urls[request_id] = str(request.get("url", ""))
                token = self._bearer(request.get("headers"))
            elif event["method"] == "Network.requestWillBeSentExtraInfo":
                token = self._bearer(params.get("headers"))
            else:
                continue
            if token:
                tokens[request_id] = token
            if request_id in tokens and urls.get(request_id, "").startswith(
                profile.api_base + "/"
            ):
                return tokens[request_id]
        if self.stop_event.is_set():
            raise BrowserLoginError("程序正在退出，Token 刷新已取消")
        raise BrowserCaptureTimeout("Message 官网没有生成 Token；请重新登录，并在登录完成后关闭登录窗口")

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
