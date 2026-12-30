"""Automatic Message token maintenance.

A single worker thread signs in, renews tokens before they expire, validates
them, and stores only audit metadata.  The browser work itself lives in
``browser_login``.

Only the site itself can say that a sign-in is over.  Whatever else goes wrong
is tried again quietly: the user is asked to sign in when nothing else helps.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from browser_login import (
    BrowserTokenCapture,
    BrowserUnavailableError,
    SignedOutError,
    TokenKeptError,
    browser_name,
    find_browser,
    profile_name,
    used_profile,
)
from nogizaka_downloader import (
    format_timestamp,
    get_service_profile,
    token_expiry,
)
from secure_store import TokenStoreError, TokenVault


UTC = timezone.utc
SERVICE_IDS = ("nogizaka", "hinatazaka")
CAPTURE_TIMEOUT_SECONDS = 60
# Trying again after a failure takes 5, 10, 20 and then 30 minutes; the user hears of it here.
WORTH_TELLING = 4
SIGNED_OUT_PAUSE = timedelta(hours=6)  # only the user can help; a browser is started now and then
LAST_DAYS = timedelta(hours=48)  # how long before a sign-in that is not extended any more ends
Validator = Callable[[str, str], dict[str, Any]]
ConfigProvider = Callable[[], dict[str, Any]]
Notification = Callable[[str], None]


class SiteUnreachableError(RuntimeError):
    """The computer is offline, or the site does not answer."""


class TokenMaintenanceError(RuntimeError):
    pass


class TokenCapture(Protocol):
    def login(self, service_id: str, *, meanwhile: Callable[[], None]) -> None: ...

    def visit(self, service_id: str, path: str, *, meanwhile: Callable[[], None]) -> None: ...

    def open_another(self, service_id: str, path: str) -> None: ...

    def capture(self, service_id: str, *, timeout: float, worn: str) -> str: ...


@dataclass(frozen=True)
class TokenMaintenanceSettings:
    enabled: bool = True
    refresh_before_minutes: int = 15
    browser_path: str = ""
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
            # On by default: nothing is renewed until the user has signed in.
            enabled=bool(raw.get("enabled", True)),
            refresh_before_minutes=max(5, min(refresh_before, 60)),
            browser_path=str(raw.get("browser_path", "")).strip(),
            services=services,
        )

    def service_enabled(self, service_id: str) -> bool:
        return bool((self.services or {}).get(service_id, False))

    def public(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "refresh_before_minutes": self.refresh_before_minutes,
            "browser_path_configured": bool(self.browser_path),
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

    def remember(self, name: str, value: str) -> None:
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute(
                """
                INSERT INTO meta (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (name, value),
            )

    def recall(self, name: str) -> str:
        with self.lock, closing(self._connect()) as connection:
            row = connection.execute("SELECT value FROM meta WHERE key = ?", (name,)).fetchone()
        return str(row["value"]) if row else ""

    def mark_signed_in(self, service_id: str) -> None:
        self.remember(f"signed_in:{service_id}", format_timestamp(datetime.now(tz=UTC)))

    def signed_in_at(self, service_id: str) -> str:
        return self.recall(f"signed_in:{service_id}")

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


class TokenMaintenanceManager:
    """Runs sign-ins and token renewals one at a time on a worker thread.

    The browser profile can only be used by one browser process, so a window
    that is still open holds back renewals until it is closed.
    """

    TRANSIENT_STATES = {
        "queued", "logging_in", "visiting", "checking", "refreshing", "needs_login", "retrying",
    }
    WINDOWS = {"login", "visit"}  # reasons for which somebody has a window open

    def __init__(
        self,
        root: Path,
        token_vault: TokenVault,
        config_provider: ConfigProvider,
        validator: Validator,
        notification: Notification,
        capture_factory: Callable[[TokenMaintenanceSettings], TokenCapture] | None = None,
        reachable: Callable[[str], bool] = lambda service_id: True,
        tell_here: Notification = lambda message: None,
        back_from_site: Callable[[str], None] = lambda service_id: None,
    ) -> None:
        self.root = root
        self.token_vault = token_vault
        self.config_provider = config_provider
        self.validator = validator
        self.notification = notification
        self.capture_factory = capture_factory or self._browser_capture
        self.reachable = reachable
        # On this computer, for what the user can do something about there.
        self.tell_here = tell_here
        # A window of the site was closed and the sign-in is the same as before.
        self.back_from_site = back_from_site
        self.store = TokenMaintenanceStore(root / "state" / "token-maintenance.sqlite3")
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self.lock = threading.RLock()
        self.thread: threading.Thread | None = None
        self.runtime: dict[str, dict[str, Any]] = {service_id: {} for service_id in SERVICE_IDS}
        # service_id -> "login" | "visit" | "visited" | "manual" | "automatic"
        self.pending: dict[str, str] = {}
        self.active: tuple[str, str] | None = None
        self.visited: set[str] = set()
        self.wanted: dict[str, str] = {}  # service_id -> the page to show in its window

    @property
    def profiles(self) -> Path:
        return self.root / "state" / "browser-profile"

    def _browser(self, settings: TokenMaintenanceSettings) -> Path:
        return find_browser(settings.browser_path, used_profile(self.profiles))

    def _browser_capture(self, settings: TokenMaintenanceSettings) -> TokenCapture:
        return BrowserTokenCapture(self._browser(settings), self.profiles, self.stop_event)

    def _browser_gone(self) -> str:
        """The browser in which the user had signed in, if it is no longer on this computer."""
        used = used_profile(self.profiles)
        try:
            found = profile_name(self._browser(self._settings()))
        except (BrowserUnavailableError, TokenMaintenanceError):
            return ""
        return {"edge": "Microsoft Edge", "chrome": "Google Chrome"}[used] if used and used != found else ""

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
            thread.join(timeout=25)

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

    def status(self) -> dict[str, Any]:
        settings = self._settings()
        now = datetime.now(tz=UTC)
        try:
            browser = browser_name(self._browser(settings))
        except BrowserUnavailableError:
            browser = ""
        services: dict[str, Any] = {}
        with self.lock:
            runtime = json.loads(json.dumps(self.runtime, ensure_ascii=False))
            running = bool(self.thread and self.thread.is_alive())
        for service_id in SERVICE_IDS:
            saved, expiry, token_error = self._token_status(service_id)
            signed_in_at = self.store.signed_in_at(service_id)
            item = runtime.get(service_id, {})
            state = str(item.get("state", ""))
            if state not in self.TRANSIENT_STATES:
                if not settings.enabled or not settings.service_enabled(service_id):
                    state = "disabled"
                elif not signed_in_at:
                    state = "setup_required"
                elif expiry and expiry <= now:
                    state = "expired"
                else:
                    state = "ready"
            next_refresh = ""
            if expiry and signed_in_at:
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
                    "signed_in": bool(signed_in_at),
                    "signed_in_at": signed_in_at,
                    # Until when the site renews it, which moves on with every renewal.
                    "session_until": self.store.recall(f"session_until:{service_id}"),
                    "works": bool(saved and (not expiry or expiry > now)),
                    "token_error": token_error,
                    "last_event": self.store.last_event(service_id),
                }
            )
            services[service_id] = item
        return {
            "running": running,
            "browser": browser,
            "settings": settings.public(),
            "services": services,
            "history": self.store.list(20),
        }

    def renews_itself(self, service_id: str) -> bool:
        """Whether an expired sign-in should come back without the user's help."""
        try:
            settings = self._settings()
        except TokenMaintenanceError:
            return False
        if not settings.enabled or not settings.service_enabled(service_id):
            return False
        if not self.store.signed_in_at(service_id):
            return False
        with self.lock:
            return self.runtime[service_id].get("state") != "needs_login"

    def _enqueue(self, service_id: str, reason: str) -> None:
        with self.lock:
            if self.active and self.active[0] == service_id and reason not in self.WINDOWS | {"visited"}:
                return
            if reason in {"automatic", "visited"} and service_id in self.pending:
                return
            self.pending[service_id] = reason
            state = {"visit": "visiting", "visited": "checking"}.get(reason, "queued")
            self.runtime[service_id].update({"state": state, "last_error": ""})

    def request_refresh(self, service_id: str) -> dict[str, Any]:
        if not self.store.signed_in_at(service_id):
            raise TokenMaintenanceError(
                f"{get_service_profile(service_id).name} 尚未在本程序中登录，请先点击登录按钮"
            )
        self._enqueue(service_id, "manual")
        self.trigger()
        return self.status()

    def request_login(self, service_id: str) -> dict[str, Any]:
        with self.lock:
            if self.active and self.active[1] == "login":
                raise TokenMaintenanceError("登录窗口已经打开，请先完成登录并关闭该窗口")
            if self.active and self.active[1] == "visit":
                return self.request_visit(service_id)
        self._enqueue(service_id, "login")
        self.trigger()
        return self.status()

    def request_visit(self, service_id: str, path: str = "/") -> dict[str, Any]:
        """Show a page of the site itself in a window, with the account of this program."""
        browser = self.capture_factory(self._settings())  # an error reaches the user at once
        with self.lock:
            if self.active and self.active[1] in self.WINDOWS:
                browser.open_another(service_id, path)
                self.visited.add(service_id)
                return self.status()
            self.wanted[service_id] = path
        self._enqueue(service_id, "visit")
        self.trigger()
        return self.status()

    def _while_open(self) -> Callable[[], None]:
        told = False

        def meanwhile() -> None:
            nonlocal told
            if not told and self._running_out():
                told = True
                self.tell_here("官网窗口还开着，登录暂时不能续期。看完请关掉它，之后会继续接收新消息。")

        return meanwhile

    def _visit(self, service_id: str, browser: TokenCapture) -> None:
        with self.lock:
            self.visited = {service_id}
            path = self.wanted.pop(service_id, "/")
        try:
            browser.visit(service_id, path, meanwhile=self._while_open())
        finally:
            with self.lock:
                self.active = None
                visited, self.visited = self.visited, set()
                self.runtime[service_id]["state"] = ""
        if not self.stop_event.is_set():
            # The visitor may have signed in there, or stayed until the token expired.
            for visited_service in sorted(visited):
                self._enqueue(visited_service, "visited")

    def _running_out(self) -> bool:
        soon = datetime.now(tz=UTC) + timedelta(minutes=2)
        for service_id in SERVICE_IDS:
            _, expiry, _ = self._token_status(service_id)
            if expiry and expiry <= soon and self.store.signed_in_at(service_id):
                return True
        return False

    def observe_external_token(self, service_id: str, token: str) -> None:
        """Record a token the user pasted by hand."""
        expiry = token_expiry(token)
        with self.lock:
            if self.pending.get(service_id) != "login":
                self.pending.pop(service_id, None)
            self.runtime[service_id].update(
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
            retry_at = str(self.runtime[service_id].get("next_retry_at", ""))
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
            if not self.store.signed_in_at(service_id):
                continue
            if not self._retry_allowed(service_id, now):
                continue
            saved, expiry, _ = self._token_status(service_id)
            renew_at = now + timedelta(minutes=settings.refresh_before_minutes)
            # A saved token without a readable expiry is left alone; treating it
            # as expired would open the browser again on every pass.
            if not saved or (expiry and expiry <= renew_at):
                self._enqueue(service_id, "automatic")

    def _next_task(self) -> tuple[str, str] | None:
        with self.lock:
            # A user is waiting for a window, so it goes first.
            for service_id in sorted(
                self.pending, key=lambda key: self.pending[key] not in self.WINDOWS
            ):
                self.active = (service_id, self.pending.pop(service_id))
                return self.active
        return None

    def _set_runtime(self, service_id: str, **values: Any) -> None:
        with self.lock:
            self.runtime[service_id].update(values)

    def _run_task(self, service_id: str, reason: str) -> None:
        self._set_runtime(
            service_id,
            state={"login": "logging_in", "visit": "visiting", "visited": "checking"}.get(
                reason, "refreshing"
            ),
            last_attempt_at=format_timestamp(datetime.now(tz=UTC)),
            last_error="",
        )
        try:
            capture = self.capture_factory(self._settings())
            if reason == "visit":
                self._visit(service_id, capture)
                return
            if reason == "login":
                capture.login(service_id, meanwhile=self._while_open())
                self._set_runtime(service_id, state="refreshing")
            elif reason == "automatic" and not self.reachable(service_id):
                raise SiteUnreachableError("暂时连不上官网，稍后自动重试")
            token = capture.capture(
                service_id, timeout=CAPTURE_TIMEOUT_SECONDS, worn=self._worn(service_id, reason)
            )
            self._accept_token(service_id, token, reason)
            if until := getattr(capture, "session_until", None):
                self._note_end(service_id, until, renewed=reason == "automatic")
        except TokenKeptError:
            self._wait_for_expiry(service_id)
        except SiteUnreachableError as exc:
            # Usual right after the computer starts, so nobody needs to know.
            retry_at = datetime.now(tz=UTC) + timedelta(minutes=1)
            self._set_runtime(
                service_id,
                state="retrying",
                last_error=str(exc),
                next_retry_at=format_timestamp(retry_at),
            )
        except Exception as exc:
            if reason == "visited" and not self.store.signed_in_at(service_id):
                self._set_runtime(service_id, state="")  # somebody only had a look
            elif not self.stop_event.is_set():
                detail = str(exc) or type(exc).__name__
                if isinstance(exc, SignedOutError):
                    if gone := self._browser_gone():
                        detail = f"上次是用 {gone} 登录的，这台电脑上现在找不到它了"
                    elif reason == "login":
                        detail = "登录窗口关掉时还没有登录"
                    self._failure(service_id, reason, "needs_login", detail)
                else:
                    self._failure(service_id, reason, "retrying", detail)
        finally:
            with self.lock:
                self.active = None

    def _worn(self, service_id: str, reason: str) -> str:
        """The saved token, where another one is wanted in its place."""
        try:
            saved = self.token_vault.load(service_id)
        except TokenStoreError:
            return ""
        if reason in {"automatic", "manual"}:
            return saved
        expiry = token_expiry(saved) if saved else None
        soon = datetime.now(tz=UTC) + timedelta(minutes=self._settings().refresh_before_minutes)
        return saved if expiry and expiry <= soon else ""

    def _note_end(self, service_id: str, until: datetime, *, renewed: bool) -> None:
        """Until when the site renews the sign-in.  Usually a renewal moves that on, or the user is told in time."""
        end = format_timestamp(until)
        before = self.store.recall(f"session_until:{service_id}")
        self.store.remember(f"session_until:{service_id}", end)
        ends = end == before and until - datetime.now(tz=UTC) < LAST_DAYS
        if renewed and ends and self.store.recall(f"end_told:{service_id}") != end:
            self.store.remember(f"end_told:{service_id}", end)
            name = get_service_profile(service_id).name
            text = f"{name} Message 的登录快到官网给的期限了。方便的时候到“设置 → 账号”重新登录一次，就不会中断。"
            self._notify(text)
            self.tell_here(text)

    def _wait_for_expiry(self, service_id: str) -> None:
        """The sign-in is fine and still in use, and another token is given once it has run out."""
        _, expiry, _ = self._token_status(service_id)
        retry_at = max(expiry or datetime.min.replace(tzinfo=UTC), datetime.now(tz=UTC) + timedelta(minutes=1))
        self._set_runtime(
            service_id, state="", last_error="", next_retry_at=format_timestamp(retry_at)
        )

    def _failure(self, service_id: str, reason: str, state: str, detail: str) -> None:
        detail = detail.strip()[:1000]
        with self.lock:
            item = self.runtime[service_id]
            told = bool(item.get("told"))
            failures = int(item.get("failure_count", 0) or 0) + 1
            pause = timedelta(minutes=min(30, 5 * (2 ** min(failures - 1, 3))))
            if state == "needs_login":
                pause = SIGNED_OUT_PAUSE
            # That somebody has to sign in is told where the messages are read.
            news = state == "retrying" and failures >= WORTH_TELLING and reason in {"automatic", "manual"}
            item.update(
                {
                    "state": state,
                    "last_error": detail,
                    "failure_count": failures,
                    "next_retry_at": format_timestamp(datetime.now(tz=UTC) + pause),
                    "told": news or told,
                }
            )
        self.store.record(service_id, reason, "failed", detail)
        if news and not told:
            self._notify(
                f"{get_service_profile(service_id).name} Message 有一会儿没能续期了。\n"
                f"原因：{detail}\n"
                "登录没有丢，程序会继续自动重试，不需要重新登录。"
            )

    def _accept_token(self, service_id: str, token: str, reason: str) -> None:
        now = datetime.now(tz=UTC)
        captured_expiry = token_expiry(token)
        if captured_expiry and captured_expiry <= now + timedelta(minutes=2):
            raise TokenMaintenanceError("官网给的登录凭证马上就要到期，没有换上")
        if reason in {"automatic", "visited"}:
            try:
                previous_token = self.token_vault.load(service_id)
            except TokenStoreError:
                previous_token = ""
            previous_expiry = token_expiry(previous_token) if previous_token else None
            if token == previous_token or (
                captured_expiry and previous_expiry and captured_expiry <= previous_expiry
            ):
                if reason == "visited" and previous_expiry and previous_expiry > now:
                    # The sign-in has not changed, but perhaps the subscriptions have.
                    try:
                        self.back_from_site(service_id)
                    except Exception as exc:
                        print(f"没能重新读取成员：{exc}")
                    self._set_runtime(service_id, state="")
                    return
                raise TokenKeptError("官网还在用原来的登录，到期后再换")
        result = self.validator(service_id, token)
        expiry_text = str(result.get("token_expires_at", ""))
        with self.lock:
            told = self.runtime[service_id].get("told")
        self.store.mark_signed_in(service_id)
        self.store.record(
            service_id,
            reason,
            "success",
            f"验证到 {int(result.get('group_count', 0) or 0)} 个可见分组",
            expiry_text,
        )
        self._set_runtime(
            service_id,
            state="ready",
            last_success_at=format_timestamp(datetime.now(tz=UTC)),
            last_error="",
            failure_count=0,
            told=False,
            next_retry_at="",
            token_expires_at=expiry_text,
        )
        # A renewal takes place every hour, so it is only worth a word after trouble.
        if told and reason in {"automatic", "manual"}:
            self._notify(f"{get_service_profile(service_id).name} Message 恢复正常了，会把这段时间的消息补上。")

    def _loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                self._queue_due()
                while not self.stop_event.is_set():
                    task = self._next_task()
                    if task is None:
                        break
                    self._run_task(*task)
            except (TokenMaintenanceError, sqlite3.Error) as exc:
                print(f"Token 自动维护异常：{exc}")
            self.wake_event.wait(30)
            self.wake_event.clear()
