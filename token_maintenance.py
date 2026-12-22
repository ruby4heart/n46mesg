"""Automatic Message token maintenance coordinated with the user's Chrome extension.

The active manager never launches or controls Chrome.  It schedules work for a
paired extension, validates captured tokens, and stores only audit metadata.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import shutil
import socket
import sqlite3
import struct
import subprocess
import threading
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse
from urllib.request import ProxyHandler, Request, build_opener

from nogizaka_downloader import (
    DownloadError,
    format_timestamp,
    get_service_profile,
    token_expiry,
)
from secure_store import TokenStoreError, TokenVault


UTC = timezone.utc
SERVICE_IDS = ("nogizaka", "hinatazaka")
Validator = Callable[[str, str], dict[str, Any]]
ConfigProvider = Callable[[], dict[str, Any]]
Notification = Callable[[str], None]


class TokenMaintenanceError(RuntimeError):
    pass


class ChromeUnavailableError(TokenMaintenanceError):
    pass


class ChromeCaptureTimeout(TokenMaintenanceError):
    pass


@dataclass(frozen=True)
class TokenMaintenanceSettings:
    enabled: bool = False
    refresh_before_minutes: int = 15
    notify_success: bool = True
    chrome_path: str = ""
    services: dict[str, bool] | None = None

    @classmethod
    def load(cls, config: dict[str, Any]) -> "TokenMaintenanceSettings":
        raw = config.get("token_maintenance", {})
        if not isinstance(raw, dict):
            raw = {}
        raw_services = raw.get("services", {})
        if not isinstance(raw_services, dict):
            raw_services = {}
        services: dict[str, bool] = {}
        for service_id in SERVICE_IDS:
            value = raw_services.get(service_id, True)
            if isinstance(value, dict):
                value = value.get("enabled", True)
            services[service_id] = bool(value)
        try:
            refresh_before = int(raw.get("refresh_before_minutes", 15))
        except (TypeError, ValueError):
            refresh_before = 15
        return cls(
            enabled=bool(raw.get("enabled", False)),
            refresh_before_minutes=max(5, min(refresh_before, 60)),
            notify_success=bool(raw.get("notify_success", True)),
            chrome_path=str(raw.get("chrome_path", "")).strip(),
            services=services,
        )

    def service_enabled(self, service_id: str) -> bool:
        return bool((self.services or {}).get(service_id, False))

    def public(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "refresh_before_minutes": self.refresh_before_minutes,
            "notify_success": self.notify_success,
            "chrome_path_configured": bool(self.chrome_path),
            "services": {
                service_id: {"enabled": self.service_enabled(service_id)}
                for service_id in SERVICE_IDS
            },
        }


class TokenMaintenanceStore:
    """Small durable audit store; no token or cookie value is ever written here."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                occurred_at TEXT NOT NULL,
                service_id TEXT NOT NULL,
                action TEXT NOT NULL,
                status TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT '',
                token_expires_at TEXT NOT NULL DEFAULT ''
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        return connection

    def record(
        self,
        service_id: str,
        action: str,
        status: str,
        detail: str = "",
        token_expires_at: str = "",
    ) -> None:
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute(
                """
                INSERT INTO events (
                    occurred_at, service_id, action, status, detail, token_expires_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    format_timestamp(datetime.now(tz=UTC)),
                    service_id,
                    action,
                    status,
                    detail[:1000],
                    token_expires_at,
                ),
            )

    def mark_enrolled(self, service_id: str) -> None:
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute(
                """
                INSERT INTO meta (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (
                    f"enrolled:{service_id}",
                    format_timestamp(datetime.now(tz=UTC)),
                ),
            )

    def enrolled_at(self, service_id: str) -> str:
        with self.lock, closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT value FROM meta WHERE key = ?",
                (f"enrolled:{service_id}",),
            ).fetchone()
        return str(row["value"]) if row else ""

    def meta(self, key: str, default: str = "") -> str:
        with self.lock, closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT value FROM meta WHERE key = ?",
                (key,),
            ).fetchone()
        return str(row["value"]) if row else default

    def set_meta(self, key: str, value: Any) -> None:
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute(
                """
                INSERT INTO meta (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, str(value)),
            )

    def last_event(self, service_id: str) -> dict[str, Any] | None:
        with self.lock, closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT id, occurred_at, service_id, action, status, detail,
                       token_expires_at
                FROM events WHERE service_id = ? ORDER BY id DESC LIMIT 1
                """,
                (service_id,),
            ).fetchone()
        return dict(row) if row else None

    def list(self, limit: int = 30) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        with self.lock, closing(self._connect()) as connection:
            rows = connection.execute(
                """
                SELECT id, occurred_at, service_id, action, status, detail,
                       token_expires_at
                FROM events ORDER BY id DESC LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
        return [dict(row) for row in rows]


class _WebSocket:
    """Minimal RFC 6455 client sufficient for localhost Chrome DevTools."""

    def __init__(self, url: str, timeout: float = 5.0) -> None:
        parsed = urlparse(url)
        if parsed.scheme != "ws" or parsed.hostname not in {"127.0.0.1", "localhost"}:
            raise TokenMaintenanceError("Chrome 调试地址不是安全的本机 WebSocket")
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
            raise TokenMaintenanceError(
                "Chrome 拒绝本机调试连接：" + first_line.decode("latin-1", "replace")
            )
        expected = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        if f"sec-websocket-accept: {expected}".lower().encode("ascii") not in response.lower():
            self.close()
            raise TokenMaintenanceError("Chrome 调试连接握手校验失败")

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
                raise TokenMaintenanceError("Chrome 调试连接已关闭")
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
                raise TokenMaintenanceError("Chrome 调试连接已结束")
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

    def __enter__(self) -> "_WebSocket":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


def find_chrome(configured: str = "") -> Path:
    candidates: list[Path] = []
    if configured:
        candidates.append(Path(configured).expanduser())
    for environment, suffix in (
        ("PROGRAMFILES", "Google/Chrome/Application/chrome.exe"),
        ("PROGRAMFILES(X86)", "Google/Chrome/Application/chrome.exe"),
        ("LOCALAPPDATA", "Google/Chrome/Application/chrome.exe"),
    ):
        base = os.environ.get(environment, "")
        if base:
            candidates.append(Path(base) / suffix)
    located = shutil.which("chrome.exe") or shutil.which("chrome")
    if located:
        candidates.append(Path(located))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    raise ChromeUnavailableError("找不到 Google Chrome，请先安装 Chrome 或在配置中指定路径")


class ChromeTokenCapture:
    def __init__(
        self,
        chrome_path: Path,
        profile_directory: Path,
        stop_event: threading.Event,
    ) -> None:
        self.chrome_path = chrome_path
        self.profile_directory = profile_directory
        self.stop_event = stop_event
        self.process: subprocess.Popen[bytes] | None = None

    @staticmethod
    def _header(headers: Any, wanted: str) -> str:
        if not isinstance(headers, dict):
            return ""
        for name, value in headers.items():
            if str(name).lower() == wanted.lower():
                if isinstance(value, dict):
                    value = value.get("value", "")
                return str(value).strip()
        return ""

    @staticmethod
    def _local_json(url: str) -> Any:
        opener = build_opener(ProxyHandler({}))
        with opener.open(Request(url), timeout=3) as response:
            return json.loads(response.read())

    def _wait_debug_port(self, port_file: Path, timeout: float = 20.0) -> tuple[int, str]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not self.stop_event.is_set():
            if self.process and self.process.poll() is not None:
                raise TokenMaintenanceError("Chrome 在建立后台连接前已经退出")
            if port_file.is_file():
                try:
                    lines = port_file.read_text(encoding="utf-8").splitlines()
                    port = int(lines[0])
                    browser_path = lines[1].strip()
                    if 1 <= port <= 65535 and browser_path.startswith("/devtools/browser/"):
                        return port, browser_path
                except (OSError, ValueError, IndexError):
                    pass
            self.stop_event.wait(0.15)
        raise TokenMaintenanceError("等待 Chrome 本机调试接口超时")

    def _page_socket(self, port: int) -> str:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not self.stop_event.is_set():
            try:
                targets = self._local_json(f"http://127.0.0.1:{port}/json/list")
            except Exception:
                self.stop_event.wait(0.15)
                continue
            if isinstance(targets, list):
                for target in targets:
                    if isinstance(target, dict) and target.get("type") == "page":
                        websocket_url = str(target.get("webSocketDebuggerUrl", ""))
                        if websocket_url:
                            return websocket_url
            self.stop_event.wait(0.15)
        raise TokenMaintenanceError("找不到 Chrome 自动维护页面")

    def _start_process(self, arguments: list[str], *, visible: bool) -> None:
        creationflags = 0
        if os.name == "nt" and not visible:
            creationflags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if os.name == "nt":
            creationflags |= int(getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        try:
            self.process = subprocess.Popen(
                arguments,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
        except OSError as exc:
            raise ChromeUnavailableError(f"无法启动 Google Chrome：{exc}") from exc

    def _login_arguments(self, service_id: str) -> list[str]:
        """Build a normal Chrome launch that Google may safely authenticate.

        In particular this window must not expose a DevTools port, run headless,
        or carry automation switches.  The authenticated profile is reused only
        after the user closes this window.
        """
        profile = get_service_profile(service_id)
        return [
            str(self.chrome_path),
            f"--user-data-dir={self.profile_directory}",
            "--new-window",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-mode",
            "--window-size=1280,900",
            profile.origin + "/",
        ]

    def login_and_capture(self, service_id: str, *, timeout: float) -> str:
        """Let the user sign in normally, then capture from the saved session."""
        self.profile_directory.mkdir(parents=True, exist_ok=True)
        self._start_process(self._login_arguments(service_id), visible=True)
        deadline = time.monotonic() + max(30, timeout)
        try:
            while time.monotonic() < deadline and not self.stop_event.is_set():
                if self.process and self.process.poll() is not None:
                    self.process = None
                    break
                self.stop_event.wait(0.25)
            else:
                if self.stop_event.is_set():
                    raise TokenMaintenanceError("Token 自动维护已停止")
                raise ChromeCaptureTimeout(
                    "等待专用登录窗口关闭超时；登录成功后需要关闭整个专用 Chrome 窗口"
                )
        except Exception:
            self.close()
            raise

        # The normal browser has persisted the Google/Message session.  Only
        # now attach to the same dedicated profile, after Google sign-in is over.
        return self.capture(service_id, visible=False, timeout=75.0)

    @staticmethod
    def _command(websocket: _WebSocket, command_id: int, method: str, params: dict[str, Any] | None = None) -> None:
        websocket.send_json({"id": command_id, "method": method, "params": params or {}})

    def capture(self, service_id: str, *, visible: bool, timeout: float) -> str:
        profile = get_service_profile(service_id)
        self.profile_directory.mkdir(parents=True, exist_ok=True)
        port_file = self.profile_directory / "DevToolsActivePort"
        try:
            port_file.unlink(missing_ok=True)
        except OSError:
            pass
        arguments = [
            str(self.chrome_path),
            f"--user-data-dir={self.profile_directory}",
            "--remote-debugging-address=127.0.0.1",
            "--remote-debugging-port=0",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-sync",
            "--disable-component-update",
            "--disable-features=Translate,MediaRouter",
            "--window-size=1280,900",
        ]
        if not visible:
            arguments.append("--headless=new")
        arguments.append("about:blank")
        self._start_process(arguments, visible=visible)
        try:
            port, _ = self._wait_debug_port(port_file)
            page_socket = self._page_socket(port)
            with _WebSocket(page_socket, timeout=5) as websocket:
                self._command(websocket, 1, "Network.enable")
                self._command(websocket, 2, "Page.enable")
                self._command(
                    websocket,
                    3,
                    "Page.navigate",
                    {"url": profile.origin + "/"},
                )
                request_urls: dict[str, str] = {}
                pending_headers: dict[str, dict[str, Any]] = {}
                deadline = time.monotonic() + max(10, timeout)
                while time.monotonic() < deadline and not self.stop_event.is_set():
                    event = websocket.receive_json(min(1.0, deadline - time.monotonic()))
                    if not event:
                        continue
                    method = str(event.get("method", ""))
                    params = event.get("params", {})
                    if not isinstance(params, dict):
                        continue
                    request_id = str(params.get("requestId", ""))
                    if method == "Network.requestWillBeSent":
                        request = params.get("request", {})
                        if not isinstance(request, dict):
                            continue
                        url = str(request.get("url", ""))
                        request_urls[request_id] = url
                        candidates = [request.get("headers", {})]
                        if request_id in pending_headers:
                            candidates.append(pending_headers.pop(request_id))
                    elif method == "Network.requestWillBeSentExtraInfo":
                        candidates = [params.get("headers", {})]
                        url = request_urls.get(request_id, "")
                        if not url:
                            pending_headers[request_id] = params.get("headers", {})
                            continue
                    else:
                        continue
                    if not url.startswith(profile.api_base + "/"):
                        continue
                    for headers in candidates:
                        authorization = self._header(headers, "authorization")
                        if authorization.lower().startswith("bearer "):
                            token = authorization[7:].strip()
                            if token:
                                return token
                if self.stop_event.is_set():
                    raise TokenMaintenanceError("Token 自动维护已停止")
                raise ChromeCaptureTimeout(
                    "官网没有生成新的 Token；登录可能已失效，请打开专用登录窗口"
                )
        finally:
            self.close()

    def close(self) -> None:
        process = self.process
        self.process = None
        if process and process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=8)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    process.kill()
                except OSError:
                    pass


class TokenMaintenanceManager:
    """Coordinates refresh jobs that are executed by the user's normal Chrome.

    The manager never starts or controls a browser process.  A paired Manifest
    V3 extension polls for work, opens an inactive tab in the existing Chrome
    profile, and submits only an allow-listed Message bearer token.
    """

    CLAIM_SECONDS = 150

    def __init__(
        self,
        root: Path,
        token_vault: TokenVault,
        config_provider: ConfigProvider,
        validator: Validator,
        notification: Notification,
        capture_factory: Any = None,
    ) -> None:
        self.root = root
        self.token_vault = token_vault
        self.config_provider = config_provider
        self.validator = validator
        self.notification = notification
        self.store = TokenMaintenanceStore(root / "state" / "token-maintenance.sqlite3")
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self.lock = threading.RLock()
        self.thread: threading.Thread | None = None
        self.runtime: dict[str, dict[str, Any]] = {service_id: {} for service_id in SERVICE_IDS}
        self.pending: dict[str, dict[str, Any]] = {}
        self.inflight: dict[str, dict[str, Any]] = {}
        self.extension_last_seen_at = ""
        self.extension_version = ""

    def start(self) -> None:
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            self.stop_event.clear()
            self.thread = threading.Thread(
                target=self._loop,
                name="sakamichimsg-token-maintenance",
                daemon=True,
            )
            self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.wake_event.set()
        thread = self.thread
        if thread and thread.is_alive():
            thread.join(timeout=12)

    def trigger(self) -> None:
        self.start()
        self.wake_event.set()

    def _settings(self) -> TokenMaintenanceSettings:
        try:
            config = self.config_provider()
        except Exception as exc:
            raise TokenMaintenanceError(f"读取 Token 自动维护配置失败：{exc}") from exc
        return TokenMaintenanceSettings.load(config if isinstance(config, dict) else {})

    def _token_status(self, service_id: str) -> tuple[bool, datetime | None, str]:
        try:
            token = self.token_vault.load(service_id)
        except TokenStoreError as exc:
            return False, None, str(exc)
        return bool(token), token_expiry(token) if token else None, ""

    def _extension_online(self, now: datetime) -> bool:
        if not self.extension_last_seen_at:
            return False
        try:
            seen = datetime.fromisoformat(self.extension_last_seen_at.replace("Z", "+00:00"))
        except ValueError:
            return False
        return seen >= now - timedelta(minutes=3)

    def status(self) -> dict[str, Any]:
        settings = self._settings()
        now = datetime.now(tz=UTC)
        services: dict[str, Any] = {}
        with self.lock:
            runtime = json.loads(json.dumps(self.runtime, ensure_ascii=False))
            running = bool(self.thread and self.thread.is_alive())
            extension_last_seen_at = self.extension_last_seen_at
            extension_version = self.extension_version
            extension_connected = self._extension_online(now)
        for service_id in SERVICE_IDS:
            saved, expiry, token_error = self._token_status(service_id)
            enrolled_at = self.store.enrolled_at(service_id)
            item = runtime.get(service_id, {})
            state = str(item.get("state", ""))
            transient = {"waiting_extension", "refreshing", "needs_login"}
            if state not in transient:
                if not settings.enabled or not settings.service_enabled(service_id):
                    state = "disabled"
                elif not enrolled_at:
                    state = "setup_required"
                elif expiry and expiry <= now:
                    state = "expired"
                else:
                    state = "ready"
            next_refresh = ""
            if expiry:
                next_refresh = format_timestamp(
                    expiry - timedelta(minutes=settings.refresh_before_minutes)
                )
            item.update(
                {
                    "service_id": service_id,
                    "service_name": get_service_profile(service_id).name,
                    "enabled": settings.service_enabled(service_id),
                    "state": state,
                    "token_saved": saved,
                    "token_expires_at": format_timestamp(expiry) if expiry else "",
                    "next_refresh_at": next_refresh,
                    "extension_enrolled": bool(enrolled_at),
                    "extension_enrolled_at": enrolled_at,
                    # Kept for older management clients; this no longer means a
                    # separate Chrome profile.
                    "profile_enrolled": bool(enrolled_at),
                    "profile_enrolled_at": enrolled_at,
                    "token_error": token_error,
                    "last_event": self.store.last_event(service_id),
                }
            )
            services[service_id] = item
        return {
            "running": running,
            "mode": "current_chrome_extension",
            "settings": settings.public(),
            "extension_connected": extension_connected,
            "extension_last_seen_at": extension_last_seen_at,
            "extension_version": extension_version,
            "services": services,
            "history": self.store.list(20),
        }

    def _enqueue(self, service_id: str, reason: str) -> None:
        profile = get_service_profile(service_id)
        now_text = format_timestamp(datetime.now(tz=UTC))
        with self.lock:
            if profile.service_id not in self.pending and profile.service_id not in self.inflight:
                self.pending[profile.service_id] = {
                    "reason": reason,
                    "queued_at": now_text,
                }
            elif profile.service_id in self.pending and reason == "manual":
                self.pending[profile.service_id]["reason"] = "manual"
            self.runtime[profile.service_id].update(
                {
                    "state": "waiting_extension",
                    "queued_at": now_text,
                    "last_error": "",
                }
            )

    def request_refresh(self, service_id: str) -> dict[str, Any]:
        self._enqueue(service_id, "manual")
        self.trigger()
        return self.status()

    def request_login(self, service_id: str) -> dict[str, Any]:
        # Backward-compatible endpoint: current Chrome performs the refresh and
        # the program never launches a second browser window.
        return self.request_refresh(service_id)

    def observe_external_token(self, service_id: str, token: str) -> None:
        expiry = token_expiry(token)
        with self.lock:
            self.pending.pop(service_id, None)
            self.inflight.pop(service_id, None)
            self.runtime.setdefault(service_id, {}).update(
                {
                    "state": "ready",
                    "last_success_at": format_timestamp(datetime.now(tz=UTC)),
                    "last_error": "",
                    "token_expires_at": format_timestamp(expiry) if expiry else "",
                }
            )
        self.wake_event.set()

    def _notify(self, message: str) -> None:
        try:
            self.notification(message)
        except Exception as exc:
            print(f"Token 自动维护通知失败：{exc}")

    def _retry_allowed(self, service_id: str, now: datetime) -> bool:
        with self.lock:
            retry_at = str(self.runtime.get(service_id, {}).get("next_retry_at", ""))
        if not retry_at:
            return True
        try:
            return datetime.fromisoformat(retry_at.replace("Z", "+00:00")) <= now
        except ValueError:
            return True

    def _queue_due(self) -> None:
        settings = self._settings()
        if not settings.enabled:
            return
        now = datetime.now(tz=UTC)
        for service_id in SERVICE_IDS:
            if not settings.service_enabled(service_id):
                continue
            if not self.store.enrolled_at(service_id):
                continue
            _, expiry, _ = self._token_status(service_id)
            if not self._retry_allowed(service_id, now):
                continue
            if expiry is None or expiry <= now + timedelta(minutes=settings.refresh_before_minutes):
                self._enqueue(service_id, "automatic")

    def _reclaim_expired_claims(self) -> None:
        now_value = time.time()
        with self.lock:
            for service_id, task in list(self.inflight.items()):
                if float(task.get("claim_expires_at", 0)) > now_value:
                    continue
                self.inflight.pop(service_id, None)
                self.pending[service_id] = {
                    "reason": str(task.get("reason", "automatic")),
                    "queued_at": format_timestamp(datetime.now(tz=UTC)),
                }
                self.runtime[service_id]["state"] = "waiting_extension"

    def extension_poll(
        self,
        *,
        extension_version: str = "",
        browser_session_id: str = "",
    ) -> dict[str, Any]:
        settings = self._settings()
        now = datetime.now(tz=UTC)
        session_id = browser_session_id.strip()[:100]
        with self.lock:
            self.extension_last_seen_at = format_timestamp(now)
            self.extension_version = extension_version.strip()[:40]
        if session_id and self.store.meta("extension_browser_session") != session_id:
            self.store.set_meta("extension_browser_session", session_id)
            if settings.enabled:
                for service_id in SERVICE_IDS:
                    if settings.service_enabled(service_id):
                        self._enqueue(service_id, "startup")
        self._queue_due()
        self._reclaim_expired_claims()
        selected: dict[str, Any] | None = None
        with self.lock:
            for service_id in SERVICE_IDS:
                pending = self.pending.pop(service_id, None)
                if pending is None:
                    continue
                job_id = secrets.token_urlsafe(18)
                selected = {
                    "job_id": job_id,
                    "service_id": service_id,
                    "service_name": get_service_profile(service_id).name,
                    "page_url": get_service_profile(service_id).origin + "/",
                    "reason": str(pending.get("reason", "automatic")),
                    "claim_expires_at": time.time() + self.CLAIM_SECONDS,
                }
                self.inflight[service_id] = selected
                self.runtime[service_id].update(
                    {
                        "state": "refreshing",
                        "last_attempt_at": format_timestamp(now),
                        "last_error": "",
                    }
                )
                break
        public_task = None
        if selected:
            public_task = {
                key: selected[key]
                for key in ("job_id", "service_id", "service_name", "page_url", "reason")
            }
        return {
            "paired": True,
            "mode": "current_chrome_extension",
            "maintenance_enabled": settings.enabled,
            "poll_after_seconds": 30,
            "task": public_task,
        }

    def _failure(
        self,
        service_id: str,
        detail: str,
        *,
        job_id: str = "",
    ) -> dict[str, Any]:
        profile = get_service_profile(service_id)
        detail = detail.strip()[:1000] or "当前 Chrome 没有生成 Message Token"
        with self.lock:
            active = self.inflight.get(profile.service_id)
            if job_id and (
                not active
                or not hmac.compare_digest(str(active.get("job_id", "")), job_id)
            ):
                raise TokenMaintenanceError("自动维护任务已经过期")
            self.inflight.pop(profile.service_id, None)
            self.pending.pop(profile.service_id, None)
            item = self.runtime[profile.service_id]
            failures = int(item.get("failure_count", 0) or 0) + 1
            old_error = str(item.get("last_notified_error", ""))
            delay_minutes = min(30, 5 * (2 ** min(failures - 1, 3)))
            retry_at = datetime.now(tz=UTC) + timedelta(minutes=delay_minutes)
            item.update(
                {
                    "state": "needs_login",
                    "last_error": detail,
                    "failure_count": failures,
                    "next_retry_at": format_timestamp(retry_at),
                }
            )
            should_notify = old_error != detail or failures == 1
            if should_notify:
                item["last_notified_error"] = detail
        self.store.record(profile.service_id, "extension_refresh", "failed", detail)
        if should_notify:
            self._notify(
                f"{profile.name} Message Token 自动维护失败。\n"
                f"原因：{detail}\n"
                "请确认日常 Chrome 保持开启、扩展已启用，并且 Message 官网仍处于登录状态。"
            )
        return self.status()

    def report_extension_failure(
        self,
        service_id: str,
        *,
        job_id: str,
        detail: str,
    ) -> dict[str, Any]:
        return self._failure(service_id, detail, job_id=job_id)

    def submit_extension_token(
        self,
        service_id: str,
        token: str,
        *,
        job_id: str = "",
    ) -> dict[str, Any]:
        profile = get_service_profile(service_id)
        with self.lock:
            active = self.inflight.get(profile.service_id)
            if job_id and (not active or not hmac.compare_digest(str(active.get("job_id", "")), job_id)):
                raise TokenMaintenanceError("自动维护任务已经过期")
            reason = str(active.get("reason", "automatic")) if active else "passive"
        captured_expiry = token_expiry(token)
        if captured_expiry and captured_expiry <= datetime.now(tz=UTC) + timedelta(minutes=2):
            self._failure(profile.service_id, "官网返回的 Token 剩余时间不足", job_id=job_id)
            raise TokenMaintenanceError("官网返回的 Token 剩余时间不足，未替换当前 Token")
        try:
            previous_token = self.token_vault.load(profile.service_id)
        except TokenStoreError:
            previous_token = ""
        previous_expiry = token_expiry(previous_token) if previous_token else None
        settings = self._settings()
        renewal_required = reason == "automatic"
        if renewal_required and previous_token:
            unchanged = token == previous_token
            not_extended = bool(captured_expiry and previous_expiry and captured_expiry <= previous_expiry)
            if unchanged or not_extended:
                self._failure(
                    profile.service_id,
                    "官网仍在使用旧 Token，稍后将自动重试",
                    job_id=job_id,
                )
                raise TokenMaintenanceError("官网返回的 Token 有效期没有延长，未替换当前 Token")
        try:
            result = self.validator(profile.service_id, token)
        except Exception as exc:
            self._failure(profile.service_id, str(exc), job_id=job_id)
            raise
        expiry_text = str(result.get("token_expires_at", ""))
        self.store.mark_enrolled(profile.service_id)
        action = "passive_capture" if reason == "passive" else f"extension_{reason}"
        self.store.record(
            profile.service_id,
            action,
            "success",
            f"验证到 {int(result.get('group_count', 0) or 0)} 个可见分组",
            expiry_text,
        )
        with self.lock:
            self.inflight.pop(profile.service_id, None)
            self.pending.pop(profile.service_id, None)
            self.runtime[profile.service_id].update(
                {
                    "state": "ready",
                    "last_success_at": format_timestamp(datetime.now(tz=UTC)),
                    "last_error": "",
                    "failure_count": 0,
                    "next_retry_at": "",
                    "token_expires_at": expiry_text,
                }
            )
        if settings.notify_success and reason in {"automatic", "manual"}:
            self._notify(
                f"{profile.name} Message Token 已通过日常 Chrome 自动更新。\n"
                f"新到期时间：{expiry_text or '官网未提供'}\n"
                "后台已立即安排补抓，重复内容不会再次推送。"
            )
        result = dict(result)
        result["capture_reason"] = reason
        return result

    def _loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                self._queue_due()
                self._reclaim_expired_claims()
            except TokenMaintenanceError as exc:
                print(exc)
            self.wake_event.wait(30)
            self.wake_event.clear()
