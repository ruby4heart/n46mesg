import base64
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from nogizaka_downloader import format_timestamp, token_expiry
from token_maintenance import (
    TokenMaintenanceError,
    TokenMaintenanceManager,
    TokenMaintenanceSettings,
    TokenMaintenanceStore,
)


UTC = timezone.utc


def jwt_with_expiry(expiry):
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=")
    payload = base64.urlsafe_b64encode(
        json.dumps({"exp": int(expiry.timestamp())}).encode()
    ).decode().rstrip("=")
    return f"{header}.{payload}.signature"


class FakeVault:
    def __init__(self):
        self.tokens = {}

    def load(self, service_id):
        return self.tokens.get(service_id, "")

    def services(self):
        return sorted(self.tokens)


class TokenMaintenanceTests(unittest.TestCase):
    def test_settings_are_bounded_and_never_expose_chrome_path(self):
        settings = TokenMaintenanceSettings.load(
            {
                "token_maintenance": {
                    "enabled": True,
                    "refresh_before_minutes": 999,
                    "notify_success": False,
                    "chrome_path": "C:/private/chrome.exe",
                    "services": {"nogizaka": False},
                }
            }
        )
        public = settings.public()
        self.assertEqual(settings.refresh_before_minutes, 60)
        self.assertFalse(settings.service_enabled("nogizaka"))
        self.assertTrue(settings.service_enabled("hinatazaka"))
        self.assertTrue(public["chrome_path_configured"])
        self.assertNotIn("chrome_path", public)

    def test_audit_store_tracks_enrollment_and_browser_session_without_tokens(self):
        with tempfile.TemporaryDirectory() as directory:
            store = TokenMaintenanceStore(Path(directory) / "events.sqlite3")
            store.mark_enrolled("nogizaka")
            store.set_meta("extension_browser_session", "browser-session-1")
            store.record(
                "nogizaka",
                "extension_startup",
                "success",
                "验证到 2 个可见分组",
                "2099-01-01T00:00:00Z",
            )
            self.assertTrue(store.enrolled_at("nogizaka"))
            self.assertEqual(store.meta("extension_browser_session"), "browser-session-1")
            event = store.last_event("nogizaka")
            self.assertEqual(event["status"], "success")
            self.assertNotIn("token", event)

    def make_manager(self, root, vault, validator, notifications=None):
        notification_target = notifications if notifications is not None else []
        return TokenMaintenanceManager(
            root=root,
            token_vault=vault,
            config_provider=lambda: {
                "token_maintenance": {
                    "enabled": True,
                    "notify_success": True,
                    "refresh_before_minutes": 15,
                }
            },
            validator=validator,
            notification=notification_target.append,
            capture_factory=lambda *args: (_ for _ in ()).throw(
                AssertionError("manager must never launch a dedicated Chrome")
            ),
        )

    def test_new_browser_session_queues_current_chrome_startup_task(self):
        with tempfile.TemporaryDirectory() as directory:
            manager = self.make_manager(Path(directory), FakeVault(), lambda *_: {})
            response = manager.extension_poll(
                extension_version="1.3.0",
                browser_session_id="browser-session-1",
            )
            status = manager.status()

        self.assertEqual(response["mode"], "current_chrome_extension")
        self.assertEqual(response["task"]["service_id"], "nogizaka")
        self.assertEqual(response["task"]["reason"], "startup")
        self.assertTrue(response["task"]["page_url"].startswith("https://message."))
        self.assertTrue(status["extension_connected"])
        self.assertEqual(status["extension_version"], "1.3.0")
        self.assertNotIn("chrome_path", status)
        self.assertNotIn("profile_directory", status)

    def test_extension_capture_enrolls_current_chrome_and_saves_validated_token(self):
        expiry = datetime.now(tz=UTC) + timedelta(hours=1)
        token = jwt_with_expiry(expiry)
        vault = FakeVault()
        notifications = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def validator(service_id, supplied):
                vault.tokens[service_id] = supplied
                return {
                    "group_count": 2,
                    "token_expires_at": format_timestamp(token_expiry(supplied)),
                }

            manager = self.make_manager(root, vault, validator, notifications)
            task = manager.extension_poll(
                extension_version="1.3.0",
                browser_session_id="browser-session-2",
            )["task"]
            result = manager.submit_extension_token(
                task["service_id"], token, job_id=task["job_id"]
            )
            status = manager.status()["services"]["nogizaka"]

        self.assertEqual(result["capture_reason"], "startup")
        self.assertEqual(vault.tokens["nogizaka"], token)
        self.assertTrue(status["extension_enrolled"])
        self.assertEqual(status["state"], "ready")
        self.assertFalse(notifications, "startup refresh should not spam Telegram")

    def test_automatic_refresh_refuses_same_token_and_preserves_old_value(self):
        expiry = datetime.now(tz=UTC) + timedelta(minutes=10)
        token = jwt_with_expiry(expiry)
        vault = FakeVault()
        vault.tokens["nogizaka"] = token
        validator_calls = []
        notifications = []
        with tempfile.TemporaryDirectory() as directory:
            manager = self.make_manager(
                Path(directory),
                vault,
                lambda *args: validator_calls.append(args) or {},
                notifications,
            )
            manager.store.mark_enrolled("nogizaka")
            manager.store.set_meta("extension_browser_session", "existing-session")
            manager._queue_due()
            task = manager.extension_poll(
                extension_version="1.3.0",
                browser_session_id="existing-session",
            )["task"]
            self.assertEqual(task["reason"], "automatic")
            with self.assertRaises(TokenMaintenanceError):
                manager.submit_extension_token(
                    "nogizaka", token, job_id=task["job_id"]
                )
            status = manager.status()["services"]["nogizaka"]

        self.assertEqual(vault.tokens["nogizaka"], token)
        self.assertFalse(validator_calls)
        self.assertEqual(status["state"], "needs_login")
        self.assertIn("旧 Token", status["last_error"])
        self.assertTrue(notifications)

    def test_extension_timeout_is_private_failure_and_stale_job_cannot_override(self):
        notifications = []
        with tempfile.TemporaryDirectory() as directory:
            manager = self.make_manager(
                Path(directory), FakeVault(), lambda *_: {}, notifications
            )
            task = manager.extension_poll(
                extension_version="1.3.0",
                browser_session_id="browser-session-3",
            )["task"]
            manager.report_extension_failure(
                task["service_id"],
                job_id=task["job_id"],
                detail="当前 Chrome 没有生成 Token",
            )
            with self.assertRaises(TokenMaintenanceError):
                manager.report_extension_failure(
                    task["service_id"],
                    job_id=task["job_id"],
                    detail="过期任务",
                )

        self.assertTrue(notifications)


if __name__ == "__main__":
    unittest.main()
