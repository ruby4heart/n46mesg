import tempfile
import threading
import time
import unittest
import sqlite3
import json
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import server

from telegram_console import (
    ConsoleStore,
    TelegramBotConsole,
    normalize_console_settings,
)

DEFAULT_ADMIN_CHAT_ID = "100000001"


class FakeApi:
    def __init__(self):
        self.calls = []

    def __call__(self, token, method, fields, timeout):
        self.calls.append((token, method, fields, timeout))
        if method == "getMe":
            return {"username": "test_bot"}
        if method == "getWebhookInfo":
            return {"url": ""}
        if method == "getUpdates":
            return []
        return True


class FakeActions:
    def __init__(self):
        self.calls = []
        self.running = True

    def __call__(self, action, payload):
        self.calls.append((action, payload))
        if action == "watch_status":
            return {
                "running": self.running,
                "cycle_running": False,
                "last_cycle_started": "2026-07-17T13:00:00Z",
                "last_cycle_finished": "2026-07-17T13:01:00Z",
                "next_cycle": "2026-07-17T13:03:00Z",
                "messages_sent": 4,
                "services": {
                    "nogizaka": {
                        "state": "ok",
                        "subscriptions_found": 2,
                        "token_expires_at": "2099-07-17T14:00:00Z",
                        "checked_at": "2026-07-17T13:01:00Z",
                    },
                    "hinatazaka": {
                        "state": "ok",
                        "subscriptions_found": 1,
                        "token_expires_at": "2099-07-17T14:00:00Z",
                        "checked_at": "2026-07-17T13:01:00Z",
                    },
                },
                "failure_queue": {"active": 0, "uncertain": 0},
                "daily_report": {
                    "current_period_totals": {
                        "sent": 4,
                        "text": 2,
                        "photo": 1,
                        "video": 1,
                    }
                },
            }
        if action == "watch_stop":
            self.running = False
            return self("watch_status", {})
        if action in {"watch_start", "watch_run"}:
            self.running = True
            return self("watch_status", {})
        if action == "token_maintenance_status":
            return {
                "running": True,
                "mode": "current_chrome_extension",
                "extension_connected": True,
                "extension_version": "1.3.0",
                "extension_last_seen_at": "2026-07-17T13:02:00Z",
                "settings": {
                    "enabled": True,
                    "refresh_before_minutes": 15,
                },
                "services": {
                    "nogizaka": {
                        "enabled": True,
                        "state": "ready",
                        "extension_enrolled": True,
                        "profile_enrolled": True,
                        "token_expires_at": "2099-07-17T14:00:00Z",
                        "next_refresh_at": "2099-07-17T13:45:00Z",
                    },
                    "hinatazaka": {
                        "enabled": True,
                        "state": "setup_required",
                        "extension_enrolled": False,
                        "profile_enrolled": False,
                        "token_expires_at": "",
                        "next_refresh_at": "",
                    },
                },
            }
        if action in {
            "token_maintenance_refresh",
            "token_maintenance_login",
            "token_maintenance_toggle",
            "token_maintenance_toggle_global",
        }:
            return self("token_maintenance_status", {})
        if action == "daily_summary":
            return {"period_key": "2026-07-18", "members": [], "totals": {}}
        if action == "failures":
            return {"items": [], "counts": {}}
        if action == "routing_status":
            return {
                "content_targets": ["@example_channel"],
                "notification_targets": [DEFAULT_ADMIN_CHAT_ID],
                "token_expiry_warning_targets": [DEFAULT_ADMIN_CHAT_ID],
                "report_targets": [DEFAULT_ADMIN_CHAT_ID],
                "protect_content": True,
            }
        if action == "template_status":
            return {
                "enabled": True,
                "show_timestamp": True,
                "show_translation": True,
                "show_original": True,
                "preview": "安全预览",
            }
        if action == "system_status":
            return {"active_failures": 0, "delivery_records": 3, "database_ok": True}
        if action == "health_check":
            return {"ok": True, "errors": []}
        return {}


class TelegramConsoleTests(unittest.TestCase):
    def make_console(self, directory):
        api = FakeApi()
        actions = FakeActions()
        console = TelegramBotConsole(
            root=Path(directory),
            config_provider=lambda: {
                "bot_console": {
                    "enabled": True,
                    "admin_chat_ids": [DEFAULT_ADMIN_CHAT_ID],
                }
            },
            token_provider=lambda: "123456789:" + "A" * 30,
            api_request=api,
            action_handler=actions,
            version="0.8.2",
        )
        return console, api, actions

    @staticmethod
    def message_update(update_id, chat_id=DEFAULT_ADMIN_CHAT_ID, chat_type="private"):
        return {
            "update_id": update_id,
            "message": {
                "message_id": update_id,
                "text": "/panel",
                "from": {"id": int(chat_id)},
                "chat": {
                    "id": int(chat_id),
                    "type": chat_type,
                    "first_name": "Admin",
                },
            },
        }

    @staticmethod
    def callback_update(update_id, data, message_id=46, chat_id=DEFAULT_ADMIN_CHAT_ID):
        return {
            "update_id": update_id,
            "callback_query": {
                "id": f"callback-{update_id}",
                "data": data,
                "from": {"id": int(chat_id)},
                "message": {
                    "message_id": message_id,
                    "chat": {"id": int(chat_id), "type": "private", "first_name": "Admin"},
                },
            },
        }

    def test_default_admin_and_invalid_admin_values_are_safe(self):
        settings = normalize_console_settings(
            {"bot_console": {"admin_chat_ids": ["@channel", "-1001", ""]}}
        )
        self.assertEqual(settings.admin_chat_ids, ())
        self.assertFalse(settings.enabled)

    def test_console_requires_an_explicit_admin(self):
        settings = normalize_console_settings(
            {"bot_token": "123456789:" + "A" * 30}
        )
        self.assertFalse(settings.enabled)
        settings = normalize_console_settings(
            {
                "bot_token": "123456789:" + "A" * 30,
                "bot_console": {"admin_chat_ids": [DEFAULT_ADMIN_CHAT_ID]},
            }
        )
        self.assertTrue(settings.enabled)

    def test_private_admin_command_sends_button_panel_without_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            console, api, _ = self.make_console(directory)
            console.process_update("secret-bot-token", self.message_update(1))

            sends = [call for call in api.calls if call[1] == "sendMessage"]
            self.assertEqual(len(sends), 1)
            fields = sends[0][2]
            self.assertIn("sakamichimsg 按钮控制台", fields["text"])
            self.assertIn("inline_keyboard", fields["reply_markup"])
            self.assertNotIn("secret-bot-token", str(fields))
            self.assertNotIn("api_key", str(fields).lower())

    def test_group_and_other_user_cannot_control_console(self):
        with tempfile.TemporaryDirectory() as directory:
            console, api, actions = self.make_console(directory)
            update = self.message_update(2, chat_id="12345", chat_type="group")
            console.process_update("token", update)

            self.assertFalse([call for call in api.calls if call[1] == "sendMessage"])
            self.assertFalse(actions.calls)
            status = console.status()
            self.assertEqual(status["unauthorized_updates"], 1)
            self.assertEqual(status["audit"]["last"]["status"], "unauthorized")

    def test_same_update_id_is_never_executed_twice(self):
        with tempfile.TemporaryDirectory() as directory:
            console, api, _ = self.make_console(directory)
            update = self.message_update(3)
            console.process_update("token", update)
            console.process_update("token", update)

            sends = [call for call in api.calls if call[1] == "sendMessage"]
            self.assertEqual(len(sends), 1)
            self.assertEqual(console.status()["audit"]["count"], 1)

    def test_callback_is_answered_before_panel_is_edited(self):
        with tempfile.TemporaryDirectory() as directory:
            console, api, _ = self.make_console(directory)
            console.process_update("token", self.callback_update(4, "m"))

            methods = [call[1] for call in api.calls]
            self.assertEqual(methods[:2], ["answerCallbackQuery", "editMessageText"])

    def test_stop_requires_fresh_confirmation_and_then_stops(self):
        with tempfile.TemporaryDirectory() as directory:
            console, api, actions = self.make_console(directory)
            console.process_update("token", self.callback_update(5, "q:stop", message_id=77))
            edit = [call for call in api.calls if call[1] == "editMessageText"][-1]
            keyboard = edit[2]["reply_markup"]["inline_keyboard"]
            confirm_data = keyboard[0][0]["callback_data"]
            self.assertTrue(confirm_data.startswith("c:"))
            self.assertNotIn("watch_stop", [action for action, _ in actions.calls])

            console.process_update(
                "token",
                self.callback_update(6, confirm_data, message_id=77),
            )
            self.assertIn("watch_stop", [action for action, _ in actions.calls])
            self.assertFalse(actions.running)

    def test_token_maintenance_panel_uses_current_chrome_without_login_window(self):
        with tempfile.TemporaryDirectory() as directory:
            console, api, actions = self.make_console(directory)
            console.process_update("token", self.callback_update(7, "v:ta", message_id=88))
            edit = [call for call in api.calls if call[1] == "editMessageText"][-1]
            self.assertIn("Token 自动维护", edit[2]["text"])
            self.assertIn("当前 Chrome 扩展", edit[2]["text"])
            self.assertNotIn("Bearer", edit[2]["text"])
            self.assertNotIn("登录窗口", str(edit[2]["reply_markup"]))
            self.assertIn("乃木坂后台刷新", str(edit[2]["reply_markup"]))

            console.process_update("token", self.callback_update(8, "a:tmr:n", message_id=88))
            refresh_calls = [
                payload
                for action, payload in actions.calls
                if action == "token_maintenance_refresh"
            ]
            self.assertEqual(refresh_calls, [{"service_id": "nogizaka"}])

    def test_server_console_status_never_exposes_bot_token(self):
        class RunningConsole:
            @staticmethod
            def status():
                return {
                    "running": True,
                    "connected": True,
                    "admin_chat_ids": [DEFAULT_ADMIN_CHAT_ID],
                    "bot_username": "safe_bot",
                    "audit": {"count": 0, "last": None},
                }

        with patch.object(server, "TELEGRAM_CONSOLE", RunningConsole()):
            result = server.telegram_console_status()

        self.assertTrue(result["connected"])
        self.assertNotIn("bot_token", result)
        self.assertNotIn("123456789", str(result))

    def test_server_serializes_every_get_updates_request(self):
        state = {"active": 0, "maximum": 0}
        state_lock = threading.Lock()

        def fake_request(*args, **kwargs):
            with state_lock:
                state["active"] += 1
                state["maximum"] = max(state["maximum"], state["active"])
            time.sleep(0.05)
            with state_lock:
                state["active"] -= 1
            return []

        with patch.object(server, "_telegram_api_request_unlocked", side_effect=fake_request):
            threads = [
                threading.Thread(
                    target=server.telegram_api_request,
                    args=("token", "getUpdates", {}),
                )
                for _ in range(2)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=2)

        self.assertEqual(state["maximum"], 1)

    def test_legacy_audit_database_is_migrated_without_losing_records(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "telegram-console.sqlite3"
            with closing(sqlite3.connect(path)) as connection, connection:
                connection.execute(
                    """
                    CREATE TABLE audit (
                        update_id INTEGER PRIMARY KEY,
                        occurred_at TEXT NOT NULL,
                        user_id TEXT NOT NULL,
                        chat_id TEXT NOT NULL,
                        action TEXT NOT NULL,
                        status TEXT NOT NULL,
                        detail TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    "INSERT INTO audit VALUES (1, '2026-07-17T13:00:00+00:00', '1', '1', 'm', 'ok', '')"
                )

            store = ConsoleStore(path)
            self.assertEqual(store.audit_status()["count"], 1)
            with closing(sqlite3.connect(path)) as connection:
                columns = {
                    row[1] for row in connection.execute("PRAGMA table_info(audit)")
                }
                scope = connection.execute(
                    "SELECT bot_scope FROM audit WHERE update_id = 1"
                ).fetchone()[0]

            self.assertIn("bot_scope", columns)
            self.assertEqual(scope, "legacy")

    def test_first_start_discards_old_updates_without_negative_offset(self):
        with tempfile.TemporaryDirectory() as directory:
            console, api, _ = self.make_console(directory)
            console._initialize_bot(
                "123456789:" + "A" * 30,
                "new-bot-scope",
                console.settings(),
            )

            update_calls = [call for call in api.calls if call[1] == "getUpdates"]
            self.assertTrue(update_calls)
            self.assertEqual(update_calls[0][2]["offset"], 0)
            self.assertNotIn(-1, [call[2]["offset"] for call in update_calls])

    def test_dedicated_console_bot_is_saved_and_cleared_without_exposure(self):
        main_token = "123456789:" + "A" * 30
        control_token = "987654321:" + "B" * 30
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.local.json"
            config_path.write_text(
                json.dumps(
                    {
                        "telegram": {
                            "bot_token": main_token,
                            "targets": [{"chat_id": "@example_channel"}],
                            "report_targets": [DEFAULT_ADMIN_CHAT_ID],
                        }
                    }
                ),
                encoding="utf-8",
            )
            with (
                patch.object(server, "LOCAL_CONFIG_PATH", config_path),
                patch.object(server, "TELEGRAM_CONSOLE", None),
                patch.object(
                    server,
                    "telegram_api_request",
                    return_value={"username": "control_bot"},
                ),
            ):
                saved_status = server.save_telegram_console_bot(control_token)
                resolved = server.resolve_telegram_console_token()
                cleared_status = server.save_telegram_console_bot(clear=True)

            saved = json.loads(config_path.read_text(encoding="utf-8"))
            self.assertEqual(resolved, control_token)
            self.assertEqual(saved["telegram"]["bot_token"], main_token)
            self.assertNotIn("bot_token", saved["telegram"]["bot_console"])
            self.assertTrue(saved_status["dedicated_bot_configured"])
            self.assertFalse(cleared_status["dedicated_bot_configured"])
            self.assertNotIn(control_token, json.dumps(saved_status))


if __name__ == "__main__":
    unittest.main()
