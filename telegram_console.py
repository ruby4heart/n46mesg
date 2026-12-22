"""Private, button-driven Telegram control console for the local service."""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from nogizaka_downloader import DownloadError


CHINA_TIME = timezone(timedelta(hours=8))
ACTIVE_FAILURE_STATUSES = {"pending", "retrying", "failed", "uncertain"}
ApiRequest = Callable[[str, str, dict[str, Any], float], Any]
ActionHandler = Callable[[str, dict[str, Any]], Any]


@dataclass(frozen=True)
class ConsoleSettings:
    enabled: bool
    admin_chat_ids: tuple[str, ...]
    poll_timeout_seconds: int


def normalize_console_settings(telegram: Any) -> ConsoleSettings:
    source = telegram if isinstance(telegram, dict) else {}
    raw = source.get("bot_console", {})
    value = raw if isinstance(raw, dict) else {}
    default_enabled = bool(
        str(source.get("bot_token", "")).strip()
        or str(value.get("bot_token", "")).strip()
    )
    admin_values = value.get("admin_chat_ids", [])
    if isinstance(admin_values, (str, int)):
        admin_values = [admin_values]
    admins: list[str] = []
    if isinstance(admin_values, list):
        for item in admin_values:
            selected = str(item).strip()
            if selected.isdigit() and 1 <= len(selected) <= 20 and selected not in admins:
                admins.append(selected)
    try:
        timeout = int(value.get("poll_timeout_seconds", 20))
    except (TypeError, ValueError):
        timeout = 20
    return ConsoleSettings(
        enabled=bool(admins) and value.get("enabled", default_enabled) is not False,
        admin_chat_ids=tuple(admins),
        poll_timeout_seconds=max(5, min(timeout, 30)),
    )


class ConsoleStore:
    """Update cursor, audit log and recent chats in one local SQLite file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute(
            "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS audit (
                bot_scope TEXT NOT NULL,
                update_id INTEGER NOT NULL,
                occurred_at TEXT NOT NULL,
                user_id TEXT NOT NULL,
                chat_id TEXT NOT NULL,
                action TEXT NOT NULL,
                status TEXT NOT NULL,
                detail TEXT NOT NULL,
                PRIMARY KEY (bot_scope, update_id)
            )
            """
        )
        audit_columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(audit)")
        }
        if audit_columns and "bot_scope" not in audit_columns:
            connection.execute("ALTER TABLE audit RENAME TO audit_legacy")
            connection.execute(
                """
                CREATE TABLE audit (
                    bot_scope TEXT NOT NULL,
                    update_id INTEGER NOT NULL,
                    occurred_at TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    chat_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    PRIMARY KEY (bot_scope, update_id)
                )
                """
            )
            connection.execute(
                """
                INSERT INTO audit
                (bot_scope, update_id, occurred_at, user_id, chat_id, action, status, detail)
                SELECT 'legacy', update_id, occurred_at, user_id, chat_id, action, status, detail
                FROM audit_legacy
                """
            )
            connection.execute("DROP TABLE audit_legacy")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS recent_chats (
                chat_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                type TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        connection.commit()
        return connection

    def meta(self, key: str, default: str = "") -> str:
        with self.lock, closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT value FROM meta WHERE key = ?", (key,)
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

    def claim(
        self,
        update_id: int,
        user_id: str,
        chat_id: str,
        action: str,
        bot_scope: str = "default",
    ) -> bool:
        timestamp = datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
        with self.lock, closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO audit
                (bot_scope, update_id, occurred_at, user_id, chat_id, action, status, detail)
                VALUES (?, ?, ?, ?, ?, ?, 'processing', '')
                """,
                (bot_scope[:40], int(update_id), timestamp, user_id, chat_id, action[:120]),
            )
            return cursor.rowcount > 0

    def finish(
        self,
        update_id: int,
        status: str,
        detail: str = "",
        bot_scope: str = "default",
    ) -> None:
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute(
                """
                UPDATE audit SET status = ?, detail = ?
                WHERE bot_scope = ? AND update_id = ?
                """,
                (status[:32], detail[:1000], bot_scope[:40], int(update_id)),
            )

    def remember_chat(self, chat: Any) -> None:
        if not isinstance(chat, dict) or chat.get("id") is None:
            return
        chat_id = str(chat["id"])
        name = str(
            chat.get("title")
            or chat.get("username")
            or " ".join(
                str(part).strip()
                for part in (chat.get("first_name"), chat.get("last_name"))
                if str(part or "").strip()
            )
            or chat_id
        )
        timestamp = datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute(
                """
                INSERT INTO recent_chats (chat_id, name, type, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    name = excluded.name,
                    type = excluded.type,
                    updated_at = excluded.updated_at
                """,
                (chat_id, name[:200], str(chat.get("type", ""))[:40], timestamp),
            )

    def recent_chats(self, limit: int = 100) -> list[dict[str, str]]:
        capped = max(1, min(int(limit), 100))
        with self.lock, closing(self._connect()) as connection:
            rows = connection.execute(
                """
                SELECT chat_id, name, type FROM recent_chats
                ORDER BY updated_at DESC LIMIT ?
                """,
                (capped,),
            ).fetchall()
        return [
            {"id": str(row["chat_id"]), "name": str(row["name"]), "type": str(row["type"])}
            for row in rows
        ]

    def audit_status(self) -> dict[str, Any]:
        with self.lock, closing(self._connect()) as connection:
            count = int(connection.execute("SELECT COUNT(*) FROM audit").fetchone()[0])
            row = connection.execute(
                """
                SELECT occurred_at, user_id, action, status, detail
                FROM audit ORDER BY update_id DESC LIMIT 1
                """
            ).fetchone()
        return {
            "count": count,
            "last": dict(row) if row is not None else None,
        }


class TelegramBotConsole:
    def __init__(
        self,
        *,
        root: Path,
        config_provider: Callable[[], dict[str, Any]],
        token_provider: Callable[[], str],
        api_request: ApiRequest,
        action_handler: ActionHandler,
        version: str,
        management_url: str = "http://127.0.0.1:5173/",
    ) -> None:
        self.root = root
        self.config_provider = config_provider
        self.token_provider = token_provider
        self.api_request = api_request
        self.action_handler = action_handler
        self.version = version
        self.management_url = management_url
        self.store = ConsoleStore(root / "state" / "telegram-console.sqlite3")
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self.thread: threading.Thread | None = None
        self.lock = threading.RLock()
        self.pending_confirmations: dict[str, dict[str, Any]] = {}
        self.started_at = ""
        self.runtime: dict[str, Any] = {
            "running": False,
            "connected": False,
            "last_poll_at": "",
            "last_update_at": "",
            "last_error": "",
            "processed_updates": 0,
            "unauthorized_updates": 0,
            "bot_username": "",
        }

    def settings(self) -> ConsoleSettings:
        try:
            return normalize_console_settings(self.config_provider())
        except (DownloadError, OSError, ValueError):
            return normalize_console_settings({})

    def start(self) -> None:
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            self.stop_event.clear()
            self.wake_event.clear()
            self.started_at = datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
            self.thread = threading.Thread(
                target=self._loop,
                name="telegram-bot-console",
                daemon=True,
            )
            self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.wake_event.set()
        thread = self.thread
        if thread and thread.is_alive():
            thread.join(timeout=self.settings().poll_timeout_seconds + 8)

    def status(self) -> dict[str, Any]:
        settings = self.settings()
        with self.lock:
            runtime = json.loads(json.dumps(self.runtime, ensure_ascii=False))
        runtime.update(
            {
                "enabled": settings.enabled,
                "admin_chat_ids": list(settings.admin_chat_ids),
                "poll_timeout_seconds": settings.poll_timeout_seconds,
                "started_at": self.started_at,
                "audit": self.store.audit_status(),
            }
        )
        return runtime

    def recent_chats(self) -> list[dict[str, str]]:
        return self.store.recent_chats()

    def trigger_reconnect(self) -> None:
        self.wake_event.set()

    def _set_runtime(self, **values: Any) -> None:
        with self.lock:
            self.runtime.update(values)

    def _wait(self, seconds: float) -> None:
        self.wake_event.wait(max(0.1, seconds))
        self.wake_event.clear()

    def _call(
        self,
        token: str,
        method: str,
        fields: dict[str, Any] | None = None,
        timeout: float = 15,
    ) -> Any:
        return self.api_request(token, method, fields or {}, timeout)

    def _loop(self) -> None:
        self._set_runtime(running=True)
        active_fingerprint = ""
        try:
            while not self.stop_event.is_set():
                settings = self.settings()
                if not settings.enabled:
                    self._set_runtime(connected=False, last_error="Bot 按钮控制台已关闭")
                    self._wait(3)
                    continue
                try:
                    token = self.token_provider()
                    fingerprint = hashlib.sha256(token.encode("utf-8")).hexdigest()[:20]
                    if fingerprint != active_fingerprint:
                        self._initialize_bot(token, fingerprint, settings)
                        active_fingerprint = fingerprint
                    try:
                        offset = int(self.store.meta("next_offset", "0"))
                    except ValueError:
                        offset = 0
                    updates = self._call(
                        token,
                        "getUpdates",
                        {
                            "offset": offset,
                            "limit": 50,
                            "timeout": settings.poll_timeout_seconds,
                            "allowed_updates": [
                                "message",
                                "callback_query",
                                "channel_post",
                                "my_chat_member",
                            ],
                        },
                        settings.poll_timeout_seconds + 10,
                    )
                    self._set_runtime(
                        connected=True,
                        last_poll_at=datetime.now(tz=timezone.utc).isoformat(timespec="seconds"),
                        last_error="",
                    )
                    if not isinstance(updates, list):
                        raise DownloadError("Telegram getUpdates 返回无效数据")
                    for update in updates:
                        if not isinstance(update, dict):
                            continue
                        try:
                            update_id = int(update.get("update_id"))
                        except (TypeError, ValueError):
                            continue
                        try:
                            self.process_update(token, update, settings)
                        finally:
                            self.store.set_meta("next_offset", update_id + 1)
                except (DownloadError, OSError, ValueError, sqlite3.Error) as exc:
                    self._set_runtime(connected=False, last_error=str(exc)[:500])
                    self._wait(60 if "Conflict" in str(exc) else 3)
                except Exception as exc:  # keep the remote console alive after one bad update
                    self._set_runtime(connected=False, last_error=f"控制台异常：{exc}"[:500])
                    self._wait(3)
        finally:
            self._set_runtime(running=False, connected=False)

    def _initialize_bot(
        self,
        token: str,
        fingerprint: str,
        settings: ConsoleSettings,
    ) -> None:
        webhook = self._call(token, "getWebhookInfo", timeout=12)
        if isinstance(webhook, dict) and str(webhook.get("url", "")).strip():
            raise DownloadError("Bot 已配置 Webhook，无法同时启用本地按钮控制台")
        stored_fingerprint = self.store.meta("bot_fingerprint")
        if stored_fingerprint != fingerprint:
            next_offset = 0
            for _ in range(20):
                pending = self._call(
                    token,
                    "getUpdates",
                    {
                        "offset": next_offset,
                        "limit": 100,
                        "timeout": 0,
                        "allowed_updates": [
                            "message",
                            "callback_query",
                            "channel_post",
                            "my_chat_member",
                        ],
                    },
                    12,
                )
                if not isinstance(pending, list) or not pending:
                    break
                latest = next_offset - 1
                for item in pending:
                    if not isinstance(item, dict):
                        continue
                    try:
                        latest = max(latest, int(item.get("update_id", 0)))
                    except (TypeError, ValueError):
                        pass
                if latest < next_offset:
                    break
                next_offset = latest + 1
                if len(pending) < 100:
                    break
            self.store.set_meta("next_offset", next_offset)
            self.store.set_meta("bot_fingerprint", fingerprint)
        bot = self._call(token, "getMe", timeout=12)
        username = str(bot.get("username", "")) if isinstance(bot, dict) else ""
        self._set_runtime(bot_username=username)
        commands = [
            {"command": "start", "description": "打开按钮控制台"},
            {"command": "panel", "description": "打开主控制台"},
            {"command": "status", "description": "查看运行状态"},
            {"command": "help", "description": "查看使用说明"},
        ]
        for admin_id in settings.admin_chat_ids:
            self._call(
                token,
                "setMyCommands",
                {
                    "commands": commands,
                    "scope": {"type": "chat", "chat_id": int(admin_id)},
                },
                12,
            )

    @staticmethod
    def _event_context(update: dict[str, Any]) -> tuple[str, str, str, dict[str, Any] | None]:
        callback = update.get("callback_query")
        if isinstance(callback, dict):
            sender = callback.get("from", {})
            message = callback.get("message", {})
            chat = message.get("chat", {}) if isinstance(message, dict) else {}
            return (
                str(sender.get("id", "")) if isinstance(sender, dict) else "",
                str(chat.get("id", "")) if isinstance(chat, dict) else "",
                str(chat.get("type", "")) if isinstance(chat, dict) else "",
                chat if isinstance(chat, dict) else None,
            )
        for key in ("message", "channel_post", "my_chat_member"):
            event = update.get(key)
            if not isinstance(event, dict):
                continue
            sender = event.get("from", {})
            chat = event.get("chat", {})
            return (
                str(sender.get("id", "")) if isinstance(sender, dict) else "",
                str(chat.get("id", "")) if isinstance(chat, dict) else "",
                str(chat.get("type", "")) if isinstance(chat, dict) else "",
                chat if isinstance(chat, dict) else None,
            )
        return "", "", "", None

    @staticmethod
    def _action_name(update: dict[str, Any]) -> str:
        callback = update.get("callback_query")
        if isinstance(callback, dict):
            return "button:" + str(callback.get("data", ""))[:100]
        message = update.get("message")
        if isinstance(message, dict):
            return "command:" + str(message.get("text", "")).split()[0][:80]
        return "ignored-update"

    def process_update(
        self,
        token: str,
        update: dict[str, Any],
        settings: ConsoleSettings | None = None,
    ) -> None:
        selected_settings = settings or self.settings()
        update_id = int(update.get("update_id", 0))
        user_id, chat_id, chat_type, chat = self._event_context(update)
        self.store.remember_chat(chat)
        action = self._action_name(update)
        bot_scope = self.store.meta("bot_fingerprint", "default")
        if not self.store.claim(update_id, user_id, chat_id, action, bot_scope):
            return
        authorized = (
            chat_type == "private"
            and user_id == chat_id
            and chat_id in selected_settings.admin_chat_ids
        )
        if not authorized:
            self.store.finish(update_id, "unauthorized", bot_scope=bot_scope)
            self._set_runtime(
                unauthorized_updates=int(self.runtime.get("unauthorized_updates", 0)) + 1
            )
            callback = update.get("callback_query")
            if isinstance(callback, dict) and callback.get("id"):
                try:
                    self._call(
                        token,
                        "answerCallbackQuery",
                        {
                            "callback_query_id": str(callback["id"]),
                            "text": "无权操作",
                            "show_alert": True,
                        },
                        10,
                    )
                except (DownloadError, OSError):
                    pass
            return
        try:
            callback = update.get("callback_query")
            if isinstance(callback, dict):
                self._handle_callback(token, callback, user_id, chat_id)
            else:
                message = update.get("message")
                if isinstance(message, dict):
                    self._handle_message(token, message, chat_id)
            self.store.finish(update_id, "ok", bot_scope=bot_scope)
            self._set_runtime(
                last_update_at=datetime.now(tz=timezone.utc).isoformat(timespec="seconds"),
                processed_updates=int(self.runtime.get("processed_updates", 0)) + 1,
            )
        except Exception as exc:
            self.store.finish(update_id, "error", str(exc), bot_scope)
            raise

    def _handle_message(self, token: str, message: dict[str, Any], chat_id: str) -> None:
        text = str(message.get("text", "")).strip()
        command = text.split()[0].split("@", 1)[0].lower() if text else ""
        if command == "/help":
            panel_text, keyboard = self._help_panel()
        else:
            panel_text, keyboard = self._main_panel()
        self._send_panel(token, chat_id, panel_text, keyboard)

    def _handle_callback(
        self,
        token: str,
        callback: dict[str, Any],
        user_id: str,
        chat_id: str,
    ) -> None:
        callback_id = str(callback.get("id", ""))
        data = str(callback.get("data", ""))
        message = callback.get("message", {})
        message_id = int(message.get("message_id", 0)) if isinstance(message, dict) else 0
        self._call(
            token,
            "answerCallbackQuery",
            {"callback_query_id": callback_id, "text": "正在处理…"},
            10,
        )
        try:
            if data == "m":
                text, keyboard = self._main_panel()
            elif data == "v:w":
                text, keyboard = self._watch_panel()
            elif data == "v:b":
                text, keyboard = self._blog_panel()
            elif data == "v:t":
                text, keyboard = self._token_panel()
            elif data == "v:ta":
                text, keyboard = self._token_maintenance_panel()
            elif data == "v:th":
                text, keyboard = self._token_help_panel()
            elif data.startswith("v:s:"):
                text, keyboard = self._stats_panel(self._tail_int(data))
            elif data.startswith("v:f:"):
                text, keyboard = self._failures_panel(self._tail_int(data))
            elif data.startswith("v:d:"):
                text, keyboard = self._failure_detail_panel(self._tail_int(data))
            elif data == "v:r":
                text, keyboard = self._routing_panel()
            elif data == "v:y":
                text, keyboard = self._system_panel()
            elif data == "v:h":
                text, keyboard = self._help_panel()
            elif data.startswith("a:"):
                text, keyboard = self._run_action(data, user_id, chat_id, message_id)
            elif data.startswith("q:"):
                text, keyboard = self._confirmation_panel(data, user_id, chat_id, message_id)
            elif data.startswith("c:"):
                text, keyboard = self._run_confirmation(data[2:], user_id, chat_id, message_id)
            else:
                text, keyboard = self._main_panel("按钮已经过期，请重新选择。")
        except (DownloadError, OSError, ValueError, sqlite3.Error) as exc:
            self._set_runtime(last_error=str(exc)[:500])
            self._edit_panel(
                token,
                chat_id,
                message_id,
                f"❌ 操作失败\n\n{str(exc)[:1200]}",
                self._back_keyboard("m"),
            )
            raise
        self._edit_panel(token, chat_id, message_id, text, keyboard)

    @staticmethod
    def _tail_int(data: str) -> int:
        try:
            return max(0, int(data.rsplit(":", 1)[-1]))
        except ValueError:
            return 0

    @staticmethod
    def _service_from_code(value: str) -> str:
        return {"n": "nogizaka", "h": "hinatazaka"}.get(value, "")

    @staticmethod
    def _button(text: str, data: str | None = None, url: str | None = None) -> dict[str, str]:
        result = {"text": text}
        if url:
            result["url"] = url
        else:
            result["callback_data"] = data or "m"
        return result

    @classmethod
    def _back_keyboard(cls, view: str = "m") -> dict[str, Any]:
        return {"inline_keyboard": [[cls._button("⬅️ 返回", view), cls._button("🏠 主菜单", "m")]]}

    def _send_panel(
        self,
        token: str,
        chat_id: str,
        text: str,
        keyboard: dict[str, Any],
    ) -> None:
        self._call(
            token,
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": text[:4096],
                "protect_content": True,
                "reply_markup": keyboard,
            },
            20,
        )

    def _edit_panel(
        self,
        token: str,
        chat_id: str,
        message_id: int,
        text: str,
        keyboard: dict[str, Any],
    ) -> None:
        try:
            self._call(
                token,
                "editMessageText",
                {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": text[:4096],
                    "reply_markup": keyboard,
                },
                20,
            )
        except DownloadError as exc:
            if "message is not modified" not in str(exc).lower():
                raise

    @staticmethod
    def _display_time(value: Any) -> str:
        raw = str(value or "").strip()
        if not raw:
            return "—"
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(CHINA_TIME).strftime("%m-%d %H:%M:%S")
        except ValueError:
            return raw[:30]

    @staticmethod
    def _remaining(value: Any) -> str:
        raw = str(value or "").strip()
        if not raw:
            return "未保存"
        try:
            expiry = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            seconds = int((expiry - datetime.now(tz=timezone.utc)).total_seconds())
        except ValueError:
            return "时间无效"
        if seconds <= 0:
            return "已到期"
        minutes, second = divmod(seconds, 60)
        return f"{minutes}分{second}秒"

    @staticmethod
    def _watch_state(status: dict[str, Any]) -> str:
        if status.get("cycle_running"):
            return "🟡 正在检查"
        if status.get("running"):
            return "🟢 正在运行"
        return "⚪ 已停止"

    def _main_panel(self, notice: str = "") -> tuple[str, dict[str, Any]]:
        status = self.action_handler("watch_status", {})
        blog = self.action_handler("blog_status", {})
        report = status.get("daily_report", {}) if isinstance(status, dict) else {}
        totals = report.get("current_period_totals", {}) if isinstance(report, dict) else {}
        failures = status.get("failure_queue", {}) if isinstance(status, dict) else {}
        services = status.get("services", {}) if isinstance(status, dict) else {}
        lines = [
            "🖥 sakamichimsg 按钮控制台",
            f"后台：{self._watch_state(status)}",
            f"上次完成：{self._display_time(status.get('last_cycle_finished'))}",
            f"下次检查：{self._display_time(status.get('next_cycle'))}",
            "",
        ]
        for service_id, label in (("nogizaka", "乃木坂46"), ("hinatazaka", "日向坂46")):
            service = services.get(service_id, {}) if isinstance(services, dict) else {}
            lines.append(
                f"{label}：{service.get('state', '尚未检查')} · "
                f"订阅 {int(service.get('subscriptions_found', 0) or 0)} · "
                f"Token {self._remaining(service.get('token_expires_at'))}"
            )
        blog_settings = blog.get("settings", {}) if isinstance(blog, dict) else {}
        blog_store = blog.get("store", {}) if isinstance(blog, dict) else {}
        lines.append(
            "Blog RSS："
            + (
                "🟢 运行中"
                if blog.get("running") and blog_settings.get("enabled")
                else "⚪ 已关闭"
            )
            + f" · 已发送 {int(blog_store.get('sent', 0) or 0)}"
            + f" · 待处理 {int(blog_store.get('active', 0) or 0)}"
        )
        lines.extend(
            [
                "",
                (
                    f"当前周期：成功 {int(totals.get('sent', 0) or 0)} / "
                    f"文字 {int(totals.get('text', 0) or 0)} / "
                    f"图片 {int(totals.get('photo', 0) or 0)} / "
                    f"视频 {int(totals.get('video', 0) or 0)}"
                ),
                (
                    f"失败队列：活动 {int(failures.get('active', 0) or 0)} / "
                    f"状态不明 {int(failures.get('uncertain', 0) or 0)}"
                ),
            ]
        )
        if notice:
            lines.extend(["", f"✅ {notice}"])
        keyboard = {
            "inline_keyboard": [
                [self._button("🔄 刷新状态", "m"), self._button("▶️ 立即检查", "a:run")],
                [self._button("⚙️ 后台控制", "v:w"), self._button("🔑 Token 状态", "v:t")],
                [self._button("📰 Blog RSS", "v:b")],
                [self._button("📊 运行统计", "v:s:0"), self._button("⚠️ 失败队列", "v:f:0")],
                [self._button("📤 分流与模板", "v:r"), self._button("🧰 系统信息", "v:y")],
                [self._button("ℹ️ 使用说明", "v:h")],
            ]
        }
        return "\n".join(lines), keyboard

    def _watch_panel(self, notice: str = "") -> tuple[str, dict[str, Any]]:
        status = self.action_handler("watch_status", {})
        lines = [
            "⚙️ 后台控制",
            f"状态：{self._watch_state(status)}",
            f"上次开始：{self._display_time(status.get('last_cycle_started'))}",
            f"上次完成：{self._display_time(status.get('last_cycle_finished'))}",
            f"下次检查：{self._display_time(status.get('next_cycle'))}",
            f"累计发送：{int(status.get('messages_sent', 0) or 0)}",
        ]
        if notice:
            lines.extend(["", f"✅ {notice}"])
        keyboard = {
            "inline_keyboard": [
                [self._button("▶️ 启动监控", "a:start"), self._button("⏹ 停止监控", "q:stop")],
                [self._button("🔁 立即检查", "a:run"), self._button("📋 刷新结果", "v:w")],
                [self._button("⬅️ 返回", "m"), self._button("🏠 主菜单", "m")],
            ]
        }
        return "\n".join(lines), keyboard

    def _blog_panel(self, notice: str = "") -> tuple[str, dict[str, Any]]:
        status = self.action_handler("blog_status", {})
        settings = status.get("settings", {}) if isinstance(status, dict) else {}
        store = status.get("store", {}) if isinstance(status, dict) else {}
        translation = settings.get("translation", {}) if isinstance(settings, dict) else {}
        lines = [
            "📰 乃木坂46 Blog RSS",
            "自动监控：" + ("🟢 已启用" if settings.get("enabled") else "⚪ 已关闭"),
            f"线程：{'运行中' if status.get('running') else '未运行'}"
            + (" · 正在翻译/排版" if status.get("cycle_running") else ""),
            f"检查间隔：{int(settings.get('poll_interval_seconds', 0) or 0)} 秒",
            f"图片模板：{settings.get('theme') or 'official'} · PNG {'开启' if settings.get('render_png') else '关闭'}",
            f"自动发送：{'开启' if settings.get('auto_send') else '关闭'}",
            f"翻译：{translation.get('provider', '—')} · Key {'已配置' if translation.get('api_key_configured') else '未配置'}",
            "",
            (
                f"记录：总计 {int(store.get('total', 0) or 0)} / "
                f"基线 {int(store.get('baseline', 0) or 0)} / "
                f"已发送 {int(store.get('sent', 0) or 0)} / "
                f"待处理 {int(store.get('active', 0) or 0)}"
            ),
            f"上次完成：{self._display_time(status.get('last_cycle_finished'))}",
            f"下次检查：{self._display_time(status.get('next_cycle'))}",
        ]
        if status.get("last_error"):
            lines.extend(["", f"最近错误：{str(status.get('last_error'))[:300]}"])
        if notice:
            lines.extend(["", f"✅ {notice}"])
        studio_url = self.management_url.rstrip("/") + "/blog-studio/"
        keyboard = {
            "inline_keyboard": [
                [self._button("▶️ 启动", "a:bstart"), self._button("🔁 立即检查", "a:brun")],
                [self._button("⏹ 停止 Blog 监控", "q:bstop")],
                [self._button("🖼 打开排版与 PNG 工作台", url=studio_url)],
                [self._button("🔄 刷新", "v:b"), self._button("🏠 主菜单", "m")],
            ]
        }
        return "\n".join(lines), keyboard

    def _token_panel(self) -> tuple[str, dict[str, Any]]:
        status = self.action_handler("watch_status", {})
        maintenance = self.action_handler("token_maintenance_status", {})
        services = status.get("services", {}) if isinstance(status, dict) else {}
        maintenance_settings = (
            maintenance.get("settings", {}) if isinstance(maintenance, dict) else {}
        )
        lines = ["🔑 Message Token 状态"]
        for service_id, label in (("nogizaka", "乃木坂46"), ("hinatazaka", "日向坂46")):
            service = services.get(service_id, {}) if isinstance(services, dict) else {}
            expiry = service.get("token_expires_at")
            lines.extend(
                [
                    "",
                    f"【{label}】",
                    f"状态：{service.get('state', '尚未检查')}",
                    f"到期：{self._display_time(expiry)}",
                    f"剩余：{self._remaining(expiry)}",
                    f"最近检查：{self._display_time(service.get('checked_at'))}",
                ]
            )
        lines.extend(
            [
                "",
                "自动维护：" + ("🟢 已启用" if maintenance_settings.get("enabled") else "⚪ 未启用"),
                "安全限制：控制台不会显示、接收或发送 Token。",
            ]
        )
        keyboard = {
            "inline_keyboard": [
                [self._button("🤖 自动维护", "v:ta"), self._button("🔄 重新检查", "v:t")],
                [self._button("❓ 获取方法", "v:th")],
                [
                    self._button("🌐 乃木坂46 官网", url="https://message.nogizaka46.com/"),
                    self._button("🌐 日向坂46 官网", url="https://message.hinatazaka46.com/"),
                ],
                [self._button("⬅️ 返回", "m"), self._button("🏠 主菜单", "m")],
            ]
        }
        return "\n".join(lines), keyboard

    def _token_maintenance_panel(self, notice: str = "") -> tuple[str, dict[str, Any]]:
        status = self.action_handler("token_maintenance_status", {})
        settings = status.get("settings", {}) if isinstance(status, dict) else {}
        services = status.get("services", {}) if isinstance(status, dict) else {}
        state_labels = {
            "disabled": "⚪ 已关闭",
            "setup_required": "🟠 需要首次登录",
            "queued": "🟡 已排队",
            "waiting_extension": "🟡 等待当前 Chrome 扩展",
            "refreshing": "🟡 后台刷新中",
            "waiting_login": "🟡 等待当前 Chrome",
            "ready": "🟢 就绪",
            "expired": "🔴 Token 已过期",
            "needs_login": "🔴 需要重新登录",
            "setup_failed": "🔴 登录建立失败",
        }
        lines = [
            "🤖 Token 自动维护",
            "总开关：" + ("🟢 已启用" if settings.get("enabled") else "⚪ 已关闭"),
            f"提前刷新：{int(settings.get('refresh_before_minutes', 15) or 15)} 分钟",
            "当前 Chrome 扩展：" + ("在线" if status.get("extension_connected") else "离线"),
            f"扩展版本：{status.get('extension_version') or '—'}",
            f"最近连接：{self._display_time(status.get('extension_last_seen_at'))}",
        ]
        for service_id, label in (("nogizaka", "乃木坂46"), ("hinatazaka", "日向坂46")):
            item = services.get(service_id, {}) if isinstance(services, dict) else {}
            state = str(item.get("state", "setup_required"))
            lines.extend(
                [
                    "",
                    f"【{label}】",
                    "站点开关：" + ("开启" if item.get("enabled") else "关闭"),
                    f"状态：{state_labels.get(state, state)}",
                    "当前 Chrome 捕获：" + (
                        "已建立"
                        if item.get("extension_enrolled") or item.get("profile_enrolled")
                        else "尚未建立"
                    ),
                    f"Token 到期：{self._display_time(item.get('token_expires_at'))}",
                    f"下次刷新：{self._display_time(item.get('next_refresh_at'))}",
                ]
            )
            if item.get("last_error"):
                lines.append(f"最近错误：{str(item.get('last_error'))[:180]}")
        if notice:
            lines.extend(["", f"✅ {notice}"])
        keyboard = {
            "inline_keyboard": [
                [self._button("🔄 刷新状态", "v:ta"), self._button("总开关", "q:tmg")],
                [self._button("乃木坂后台刷新", "a:tmr:n"), self._button("日向坂后台刷新", "a:tmr:h")],
                [self._button("乃木坂站点开关", "q:tmt:n"), self._button("日向坂站点开关", "q:tmt:h")],
                [self._button("⬅️ 返回", "v:t"), self._button("🏠 主菜单", "m")],
            ]
        }
        return "\n".join(lines), keyboard

    def _token_help_panel(self) -> tuple[str, dict[str, Any]]:
        text = (
            "❓ 重新获取 Message Token\n\n"
            "1. 在运行本程序的电脑上打开对应 Message 官网。\n"
            "2. 确认账号已经登录。\n"
            "3. 使用配套 Chrome 扩展复制当前页面显示的配对码。\n"
            "4. 扩展捕获后，Token 会使用 Windows DPAPI 加密保存在本机。\n"
            "5. 回到这里点击“重新检查”。\n\n"
            "自动维护首次使用时，请在日常 Chrome 安装 v1.3.0 扩展，粘贴管理页面的持久配对码并启用。\n\n"
            "不要把 Token 粘贴到 Telegram。"
        )
        return text, self._back_keyboard("v:t")

    def _stats_panel(self, page: int = 0) -> tuple[str, dict[str, Any]]:
        summary = self.action_handler("daily_summary", {})
        members = summary.get("members", []) if isinstance(summary, dict) else []
        totals = summary.get("totals", {}) if isinstance(summary, dict) else {}
        page_size = 5
        max_page = max(0, (len(members) - 1) // page_size)
        selected = min(page, max_page)
        lines = [
            "📊 当前运行统计",
            f"报告周期：{summary.get('period_key', '—')}",
            (
                f"合计：文字 {int(totals.get('text', 0) or 0)} / "
                f"图片 {int(totals.get('photo', 0) or 0)} / "
                f"视频 {int(totals.get('video', 0) or 0)}"
            ),
            (
                f"成功 {int(totals.get('sent', 0) or 0)} / "
                f"失败 {int(totals.get('failed', 0) or 0)} / "
                f"重复 {int(totals.get('duplicate', 0) or 0)}"
            ),
        ]
        if not members:
            lines.extend(["", "本周期还没有成员统计记录。"])
        service_labels = {"nogizaka": "乃木坂46", "hinatazaka": "日向坂46"}
        for item in members[selected * page_size : (selected + 1) * page_size]:
            lines.extend(
                [
                    "",
                    f"【{service_labels.get(str(item.get('service_id', '')), item.get('service_id', ''))} · {item.get('member_name', '')}】",
                    (
                        f"文字 {int(item.get('text', 0) or 0)} / "
                        f"图片 {int(item.get('photo', 0) or 0)} / "
                        f"视频 {int(item.get('video', 0) or 0)}"
                    ),
                    (
                        f"成功 {int(item.get('sent', 0) or 0)} / "
                        f"失败 {int(item.get('failed', 0) or 0)} / "
                        f"重复 {int(item.get('duplicate', 0) or 0)}"
                    ),
                ]
            )
        rows: list[list[dict[str, str]]] = []
        if max_page:
            rows.append(
                [
                    self._button("◀️ 上一页", f"v:s:{max(0, selected - 1)}"),
                    self._button(f"{selected + 1}/{max_page + 1}", f"v:s:{selected}"),
                    self._button("下一页 ▶️", f"v:s:{min(max_page, selected + 1)}"),
                ]
            )
        rows.extend(
            [
                [self._button("📨 检查并补发到期日报", "a:due")],
                [self._button("🔄 刷新统计", f"v:s:{selected}")],
                [self._button("⬅️ 返回", "m"), self._button("🏠 主菜单", "m")],
            ]
        )
        return "\n".join(lines), {"inline_keyboard": rows}

    def _active_failures(self) -> list[dict[str, Any]]:
        result = self.action_handler("failures", {"limit": 100})
        items = result.get("items", []) if isinstance(result, dict) else []
        return [item for item in items if str(item.get("status", "")) in ACTIVE_FAILURE_STATUSES]

    def _failures_panel(self, page: int = 0) -> tuple[str, dict[str, Any]]:
        items = self._active_failures()
        page_size = 5
        max_page = max(0, (len(items) - 1) // page_size)
        selected = min(page, max_page)
        lines = ["⚠️ 失败队列", f"活动记录：{len(items)}"]
        rows: list[list[dict[str, str]]] = []
        if not items:
            lines.extend(["", "当前没有需要处理的失败记录。"])
        labels = {"pending": "等待", "retrying": "重试中", "failed": "已停止", "uncertain": "状态不明"}
        for item in items[selected * page_size : (selected + 1) * page_size]:
            failure_id = int(item.get("id", 0))
            member = str(item.get("member_name", ""))[:14] or "未知成员"
            status = labels.get(str(item.get("status", "")), str(item.get("status", "")))
            rows.append([self._button(f"#{failure_id} · {member} · {status}", f"v:d:{failure_id}")])
        if max_page:
            rows.append(
                [
                    self._button("◀️", f"v:f:{max(0, selected - 1)}"),
                    self._button(f"{selected + 1}/{max_page + 1}", f"v:f:{selected}"),
                    self._button("▶️", f"v:f:{min(max_page, selected + 1)}"),
                ]
            )
        rows.extend(
            [
                [self._button("🔄 刷新队列", f"v:f:{selected}")],
                [self._button("⬅️ 返回", "m"), self._button("🏠 主菜单", "m")],
            ]
        )
        return "\n".join(lines), {"inline_keyboard": rows}

    def _failure_detail_panel(self, failure_id: int) -> tuple[str, dict[str, Any]]:
        item = self.action_handler("failure_get", {"id": failure_id})
        if not isinstance(item, dict):
            return "⚠️ 找不到这条失败记录。", self._back_keyboard("v:f:0")
        lines = [
            f"⚠️ 失败记录 #{failure_id}",
            f"成员：{item.get('member_name', '')}",
            f"站点：{item.get('service_id', '')}",
            f"消息 ID：{item.get('message_id', '')}",
            f"阶段：{item.get('stage', '')}",
            f"状态：{item.get('status', '')}",
            f"尝试次数：{int(item.get('attempts', 0) or 0)}",
            f"最近失败：{self._display_time(item.get('last_failed_at'))}",
            "",
            "错误：",
            str(item.get("error", ""))[:1000] or "—",
        ]
        preview = str(item.get("message_preview", "")).strip()
        if preview:
            lines.extend(["", "消息预览：", preview[:300]])
        rows: list[list[dict[str, str]]] = []
        if str(item.get("status", "")) == "uncertain":
            rows.append(
                [
                    self._button("✅ 视为已发送", f"q:assume:{failure_id}"),
                    self._button("⚠️ 强制重发", f"q:force:{failure_id}"),
                ]
            )
        elif str(item.get("status", "")) in {"pending", "failed"}:
            rows.append(
                [
                    self._button("🔁 立即重试", f"a:retry:{failure_id}"),
                    self._button("🚫 忽略", f"q:dismiss:{failure_id}"),
                ]
            )
        rows.extend(
            [
                [self._button("🔄 刷新详情", f"v:d:{failure_id}")],
                [self._button("⬅️ 返回队列", "v:f:0"), self._button("🏠 主菜单", "m")],
            ]
        )
        return "\n".join(lines), {"inline_keyboard": rows}

    @staticmethod
    def _targets(value: Any) -> str:
        return "、".join(str(item) for item in value) if isinstance(value, list) and value else "未配置"

    def _routing_panel(self, notice: str = "") -> tuple[str, dict[str, Any]]:
        routing = self.action_handler("routing_status", {})
        template = self.action_handler("template_status", {})
        lines = [
            "📤 Telegram 分流与模板",
            f"抓取内容：{self._targets(routing.get('content_targets'))}",
            f"后台通知：{self._targets(routing.get('notification_targets'))}",
            f"Token 提醒：{self._targets(routing.get('token_expiry_warning_targets'))}",
            f"每日报告：{self._targets(routing.get('report_targets'))}",
            f"内容保护：{'开启' if routing.get('protect_content') else '关闭'}",
            "",
            f"自定义模板：{'开启' if template.get('enabled') else '关闭'}",
            f"时间：{'显示' if template.get('show_timestamp') else '隐藏'}",
            f"译文：{'显示' if template.get('show_translation') else '隐藏'}",
            f"原文：{'显示' if template.get('show_original') else '隐藏'}",
            "",
            "模板预览：",
            str(template.get("preview", ""))[:900] or "—",
        ]
        if notice:
            lines.extend(["", f"✅ {notice}"])
        keyboard = {
            "inline_keyboard": [
                [self._button("🔒 切换内容保护", "q:protect"), self._button("🧪 测试模板", "q:testtmpl")],
                [self._button("模板 开/关", "a:tmpl:enabled"), self._button("时间 显/隐", "a:tmpl:show_timestamp")],
                [self._button("译文 显/隐", "a:tmpl:show_translation"), self._button("原文 显/隐", "a:tmpl:show_original")],
                [self._button("🌐 打开网页管理页", url=self.management_url)],
                [self._button("🔄 刷新", "v:r")],
                [self._button("⬅️ 返回", "m"), self._button("🏠 主菜单", "m")],
            ]
        }
        return "\n".join(lines), keyboard

    def _system_panel(self, notice: str = "") -> tuple[str, dict[str, Any]]:
        system = self.action_handler("system_status", {})
        console = self.status()
        audit = console.get("audit", {}) if isinstance(console, dict) else {}
        last = audit.get("last") if isinstance(audit, dict) else None
        lines = [
            "🧰 系统信息与诊断",
            f"版本：{self.version}",
            f"Bot 控制线程：{'运行中' if console.get('running') else '已停止'}",
            f"Telegram 连接：{'正常' if console.get('connected') else '未连接'}",
            f"启动时间：{self._display_time(console.get('started_at'))}",
            f"最近轮询：{self._display_time(console.get('last_poll_at'))}",
            f"已处理按钮/命令：{int(console.get('processed_updates', 0) or 0)}",
            f"拒绝未授权请求：{int(console.get('unauthorized_updates', 0) or 0)}",
            f"审计记录：{int(audit.get('count', 0) or 0)}",
            f"失败队列活动：{int(system.get('active_failures', 0) or 0)}",
            f"Telegram 投递记录：{int(system.get('delivery_records', 0) or 0)}",
            f"数据库：{'正常' if system.get('database_ok') else '异常'}",
        ]
        error = str(console.get("last_error", "")).strip()
        if error:
            lines.extend(["", f"最近控制台错误：{error[:700]}"])
        if last:
            lines.extend(
                [
                    "",
                    f"最近操作：{last.get('action', '')}",
                    f"结果：{last.get('status', '')} · {self._display_time(last.get('occurred_at'))}",
                ]
            )
        if notice:
            lines.extend(["", f"✅ {notice}"])
        keyboard = {
            "inline_keyboard": [
                [self._button("🩺 运行健康检查", "a:health"), self._button("🔄 刷新", "v:y")],
                [self._button("🌐 打开管理页", url=self.management_url)],
                [self._button("⬅️ 返回", "m"), self._button("🏠 主菜单", "m")],
            ]
        }
        return "\n".join(lines), keyboard

    def _help_panel(self) -> tuple[str, dict[str, Any]]:
        text = (
            "ℹ️ Bot 按钮控制台说明\n\n"
            "可用命令：/start /panel /status /help\n\n"
            "这里可以查看运行状态、启动或停止监控、立即检查、查看 Token 有效期、"
            "Token 自动维护、Blog RSS 翻译与 PNG、运行统计、日报、失败队列、Telegram 分流、模板和系统诊断。\n\n"
            "安全限制：\n"
            "• 仅允许配置中的管理员私聊使用。\n"
            "• 群组、频道及其他用户无法操作。\n"
            "• 不显示 Bot Token、Message Token 或翻译 API Key。\n"
            "• 危险操作需要二次确认。\n"
            "• 电脑关机、断网或本地程序退出时，控制台无法响应。"
        )
        return text, self._back_keyboard("m")

    def _run_action(
        self,
        data: str,
        user_id: str,
        chat_id: str,
        message_id: int,
    ) -> tuple[str, dict[str, Any]]:
        parts = data.split(":")
        action = parts[1] if len(parts) > 1 else ""
        if action == "run":
            self.action_handler("watch_run", {})
            return self._watch_panel("已经通知后台立即检查；重复点击不会并行启动第二轮。")
        if action == "start":
            self.action_handler("watch_start", {})
            return self._watch_panel("后台监控已启动。")
        if action == "brun":
            self.action_handler("blog_run", {})
            return self._blog_panel("已经通知 Blog RSS 后台立即检查。")
        if action == "bstart":
            self.action_handler("blog_start", {})
            return self._blog_panel("Blog RSS 后台线程已启动。")
        if action == "due":
            result = self.action_handler("daily_send_due", {})
            last = result.get("last_run") if isinstance(result, dict) else None
            notice = "已检查到期日报。"
            if isinstance(last, dict) and last.get("status") == "sent":
                notice = "到期日报已经发送或此前已发送，不会重复投递。"
            text, keyboard = self._stats_panel(0)
            return text + "\n\n✅ " + notice, keyboard
        if action == "retry" and len(parts) >= 3:
            failure_id = int(parts[2])
            self.action_handler("failure_retry", {"id": failure_id, "force": False})
            return self._failure_detail_panel(failure_id)
        if action == "tmpl" and len(parts) >= 3:
            field = parts[2]
            self.action_handler("template_toggle", {"field": field})
            return self._routing_panel("模板显示设置已保存，后续推送立即使用。")
        if action == "health":
            result = self.action_handler("health_check", {})
            notice = "健康检查通过。" if result.get("ok") else "健康检查发现异常，请查看状态。"
            return self._system_panel(notice)
        if action == "tmr" and len(parts) >= 3:
            service_id = self._service_from_code(parts[2])
            if not service_id:
                return self._token_maintenance_panel("站点参数已经失效。")
            self.action_handler(
                "token_maintenance_refresh", {"service_id": service_id}
            )
            return self._token_maintenance_panel("后台刷新已排队；不会弹出可见窗口。")
        return self._main_panel("未知操作，已返回主菜单。")

    def _confirmation_panel(
        self,
        data: str,
        user_id: str,
        chat_id: str,
        message_id: int,
    ) -> tuple[str, dict[str, Any]]:
        parts = data.split(":")
        action = parts[1] if len(parts) > 1 else ""
        payload: dict[str, Any] = {}
        label = "执行这个操作"
        if action == "stop":
            label = "停止后台自动监控"
        elif action == "bstop":
            label = "停止 Blog RSS 自动监控（设置和历史记录仍保留）"
        elif action == "protect":
            label = "切换 Telegram 内容保护"
        elif action == "testtmpl":
            label = "向个人报告目标发送一条模板测试消息"
        elif action == "tmg":
            label = "切换 Token 自动维护总开关"
        elif action == "tmt" and len(parts) >= 3:
            service_id = self._service_from_code(parts[2])
            if not service_id:
                return self._token_maintenance_panel("确认操作已经失效。")
            payload["service_id"] = service_id
            service_name = "乃木坂46" if service_id == "nogizaka" else "日向坂46"
            label = f"切换 {service_name} 自动维护站点开关"
        elif action in {"dismiss", "force", "assume"} and len(parts) >= 3:
            payload["id"] = int(parts[2])
            label = {
                "dismiss": "忽略这条失败记录",
                "force": "解除状态不明锁定并强制重新发送（可能重复）",
                "assume": "把状态不明记录视为已经发送",
            }[action]
        else:
            return self._main_panel("确认操作已经失效。")
        nonce = secrets.token_urlsafe(6)
        self.pending_confirmations[nonce] = {
            "action": action,
            "payload": payload,
            "user_id": user_id,
            "chat_id": chat_id,
            "message_id": int(message_id),
            "expires_at": time.monotonic() + 90,
        }
        text = f"⚠️ 操作确认\n\n即将：{label}\n\n确认按钮 90 秒内有效。"
        keyboard = {
            "inline_keyboard": [
                [self._button("✅ 确认执行", f"c:{nonce}"), self._button("取消", "m")]
            ]
        }
        return text, keyboard

    def _run_confirmation(
        self,
        nonce: str,
        user_id: str,
        chat_id: str,
        message_id: int,
    ) -> tuple[str, dict[str, Any]]:
        pending = self.pending_confirmations.pop(nonce, None)
        if (
            not pending
            or pending.get("user_id") != user_id
            or pending.get("chat_id") != chat_id
            or int(pending.get("message_id", 0)) != int(message_id)
            or float(pending.get("expires_at", 0)) < time.monotonic()
        ):
            return self._main_panel("确认按钮已过期，没有执行任何操作。")
        action = str(pending.get("action", ""))
        payload = pending.get("payload", {})
        if action == "stop":
            self.action_handler("watch_stop", {})
            return self._watch_panel("后台自动监控已停止，Bot 控制台仍保持在线。")
        if action == "bstop":
            self.action_handler("blog_stop", {})
            return self._blog_panel("Blog RSS 自动监控已停止；设置和历史记录仍保留。")
        if action == "protect":
            self.action_handler("toggle_protect", {})
            return self._routing_panel("内容保护设置已切换。")
        if action == "testtmpl":
            self.action_handler("template_test", {})
            return self._routing_panel("模板测试消息已经发送到个人报告目标。")
        if action == "tmg":
            self.action_handler("token_maintenance_toggle_global", {})
            return self._token_maintenance_panel("Token 自动维护总开关已切换。")
        if action == "tmt":
            self.action_handler(
                "token_maintenance_toggle",
                {"service_id": str(payload.get("service_id", ""))},
            )
            return self._token_maintenance_panel("站点自动维护开关已切换。")
        failure_id = int(payload.get("id", 0))
        if action == "dismiss":
            self.action_handler("failure_dismiss", {"id": failure_id})
            return self._failures_panel(0)
        if action == "force":
            self.action_handler("failure_retry", {"id": failure_id, "force": True})
            return self._failure_detail_panel(failure_id)
        if action == "assume":
            self.action_handler("failure_assume", {"id": failure_id})
            return self._failures_panel(0)
        return self._main_panel("确认操作已经失效。")
