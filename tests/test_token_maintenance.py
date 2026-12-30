import base64
import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from browser_login import BrowserCaptureTimeout, SignedOutError, TokenKeptError
from nogizaka_downloader import format_timestamp, token_expiry
from token_maintenance import (
    TokenMaintenanceError,
    TokenMaintenanceManager,
    TokenMaintenanceSettings,
    TokenMaintenanceStore,
)


UTC = timezone.utc


def jwt_with_expiry(minutes):
    expiry = datetime.now(tz=UTC) + timedelta(minutes=minutes)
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


class FakeBrowser:
    """Stands in for the browser: returns a token or raises an error."""

    def __init__(self):
        self.calls = []
        self.results = []
        self.paths = []
        self.worn = []
        self.session_until = None

    def login(self, service_id, *, meanwhile):
        self.calls.append(("login", service_id))

    def visit(self, service_id, path, *, meanwhile):
        self.calls.append(("visit", service_id))
        self.paths.append(path)
        self.during_visit()
        meanwhile()
        meanwhile()

    def during_visit(self):
        pass

    def open_another(self, service_id, path):
        self.calls.append(("another", service_id))
        self.paths.append(path)

    def capture(self, service_id, *, timeout, worn):
        self.calls.append(("capture", service_id))
        self.worn.append(worn)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class TokenMaintenanceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.vault = FakeVault()
        self.browser = FakeBrowser()
        self.notifications = []
        self.told_here = []
        self.validated = []
        self.manager = TokenMaintenanceManager(
            root=self.root,
            token_vault=self.vault,
            config_provider=lambda: {},
            validator=self.validate,
            notification=self.notifications.append,
            capture_factory=lambda settings: self.browser,
            tell_here=self.told_here.append,
        )
        self.addCleanup(self.manager.stop)

    def validate(self, service_id, token):
        self.validated.append((service_id, token))
        self.vault.tokens[service_id] = token
        return {
            "group_count": 2,
            "token_expires_at": format_timestamp(token_expiry(token)),
        }

    def run_queue(self):
        """Do what the worker thread does, without its timing."""
        self.manager._queue_due()
        while task := self.manager._next_task():
            self.manager._run_task(*task)
        return self.manager.status()["services"]

    def test_settings_are_bounded_and_never_expose_the_browser_path(self):
        settings = TokenMaintenanceSettings.load(
            {
                "token_maintenance": {
                    "enabled": True,
                    "refresh_before_minutes": 999,
                    "browser_path": "C:/private/msedge.exe",
                    "services": {"nogizaka": False},
                }
            }
        )
        self.assertEqual(settings.refresh_before_minutes, 60)
        self.assertFalse(settings.service_enabled("nogizaka"))
        self.assertTrue(settings.service_enabled("hinatazaka"))
        self.assertTrue(settings.public()["browser_path_configured"])
        self.assertNotIn("private", json.dumps(settings.public()))

    def test_extension_era_enrolment_still_requires_a_login_in_the_program(self):
        store = TokenMaintenanceStore(self.root / "events.sqlite3")
        with store._connect() as connection:
            connection.execute(
                "INSERT INTO meta VALUES ('enrolled:nogizaka', '2026-01-01T00:00:00Z')"
            )
        connection.close()
        self.assertEqual(store.signed_in_at("nogizaka"), "")
        store.mark_signed_in("nogizaka")
        self.assertTrue(store.signed_in_at("nogizaka"))

    def test_nothing_is_opened_before_the_first_login(self):
        services = self.run_queue()
        self.assertEqual(services["nogizaka"]["state"], "setup_required")
        self.assertEqual(self.browser.calls, [])
        with self.assertRaisesRegex(TokenMaintenanceError, "尚未在本程序中登录"):
            self.manager.request_refresh("nogizaka")

    def test_login_opens_window_then_captures_and_enables_renewal(self):
        token = jwt_with_expiry(60)
        self.browser.results = [token]
        self.manager._enqueue("nogizaka", "login")
        services = self.run_queue()

        self.assertEqual(self.browser.calls, [("login", "nogizaka"), ("capture", "nogizaka")])
        self.assertEqual(self.validated, [("nogizaka", token)])
        self.assertEqual(services["nogizaka"]["state"], "ready")
        self.assertTrue(services["nogizaka"]["signed_in"])
        self.assertTrue(services["nogizaka"]["next_refresh_at"])
        self.assertFalse(services["hinatazaka"]["signed_in"])
        self.assertEqual(self.notifications, [], "a login must not message Telegram")
        self.assertNotIn(token, json.dumps(self.manager.status()))

    def visit(self, service_id="nogizaka", *path):
        with patch.object(self.manager, "trigger"):
            self.manager.request_visit(service_id, *path)
        return self.run_queue()

    def test_a_visit_keeps_the_sign_in_and_stays_quiet(self):
        self.manager.store.mark_signed_in("nogizaka")
        self.vault.tokens["nogizaka"] = jwt_with_expiry(50)
        self.browser.results = [self.vault.tokens["nogizaka"]]
        self.browser.during_visit = lambda: self.assertEqual(
            self.manager.status()["services"]["nogizaka"]["state"], "visiting")
        self.assertEqual(self.visit()["nogizaka"]["state"], "ready")
        self.assertEqual(self.browser.calls, [("visit", "nogizaka"), ("capture", "nogizaka")])
        self.assertEqual((self.validated, self.told_here, self.notifications), ([], [], []))

    def test_after_a_visit_the_members_are_read_again(self):
        self.manager.store.mark_signed_in("nogizaka")
        self.vault.tokens["nogizaka"] = jwt_with_expiry(50)
        read = []

        def again(service_id):
            read.append((service_id, self.manager.status()["services"][service_id]["state"]))
            raise OSError("no network")

        self.manager.back_from_site = again
        self.browser.results = [self.vault.tokens["nogizaka"]]
        self.assertEqual(self.visit()["nogizaka"]["state"], "ready", "the sign-in is as good as before")
        self.assertEqual(read, [("nogizaka", "checking")])

    def test_signing_in_during_a_visit_counts(self):
        self.browser.results = [jwt_with_expiry(60)]
        self.assertTrue(self.visit()["nogizaka"]["signed_in"])
        self.assertEqual(len(self.validated), 1)
        self.assertEqual(self.notifications, [])

    def test_only_having_a_look_is_no_failure(self):
        self.browser.results = [SignedOutError("没有登录")]
        self.assertEqual(self.visit()["nogizaka"]["state"], "setup_required")
        self.assertEqual(self.manager.store.list(), [])

    def test_a_long_visit_that_holds_back_a_renewal_is_told_once(self):
        self.manager.store.mark_signed_in("hinatazaka")
        self.vault.tokens["hinatazaka"] = jwt_with_expiry(1)
        with patch.object(self.manager, "_queue_due"):
            self.browser.results = [SignedOutError("没有登录")]
            self.visit()
        self.assertEqual(len(self.told_here), 1)
        self.assertIn("官网窗口还开着", self.told_here[0])

    def test_a_visit_goes_to_the_page_that_was_asked_for(self):
        for path in (["/organization/1/talk/timeline/7"], []):
            self.browser.results = [SignedOutError("没有登录")]
            self.visit("nogizaka", *path)
        self.assertEqual(self.browser.paths, ["/organization/1/talk/timeline/7", "/"])

    def test_a_second_window_joins_the_first(self):
        def meanwhile():
            self.manager.request_visit("hinatazaka", "/organization/1/settings/subscription-management")
            self.manager.request_login("nogizaka")

        self.browser.during_visit = meanwhile
        self.browser.results = [BrowserCaptureTimeout("a"), BrowserCaptureTimeout("b")]
        self.visit()
        self.assertEqual(self.browser.calls, [
            ("visit", "nogizaka"), ("another", "hinatazaka"), ("another", "nogizaka"),
            ("capture", "hinatazaka"), ("capture", "nogizaka"),
        ])
        self.assertEqual(self.browser.paths, ["/", "/organization/1/settings/subscription-management", "/"])

    def test_expiring_token_is_renewed_without_a_window(self):
        self.manager.store.mark_signed_in("nogizaka")
        self.vault.tokens["nogizaka"] = worn = jwt_with_expiry(10)
        renewed = jwt_with_expiry(60)
        self.browser.results = [renewed]
        self.browser.session_until = datetime(2027, 1, 23, 4, 5, tzinfo=UTC)
        services = self.run_queue()

        self.assertEqual(self.browser.calls, [("capture", "nogizaka")])
        self.assertEqual(self.browser.worn, [worn], "the site has to be told which one is used up")
        self.assertEqual(self.vault.tokens["nogizaka"], renewed)
        self.assertEqual(services["nogizaka"]["state"], "ready")
        self.assertEqual(services["nogizaka"]["session_until"], "2027-01-23T04:05:00Z")
        self.assertEqual(self.notifications, [], "this happens every hour")

        self.run_queue()
        self.assertEqual(len(self.browser.calls), 1, "a fresh token must not be renewed again")

    def test_token_without_expiry_is_not_renewed_in_a_loop(self):
        self.manager.store.mark_signed_in("nogizaka")
        self.vault.tokens["nogizaka"] = "opaque-token"
        self.run_queue()
        self.assertEqual(self.browser.calls, [])

    def test_a_token_that_the_site_keeps_is_no_failure(self):
        token = jwt_with_expiry(10)
        self.manager.store.mark_signed_in("nogizaka")
        for result in (token, TokenKeptError("官网还在用原来的登录")):
            self.vault.tokens["nogizaka"] = token
            self.manager.runtime["nogizaka"] = {}
            self.browser.results, self.browser.calls = [result], []
            service = self.run_queue()["nogizaka"]
            self.assertEqual((self.validated, self.notifications), ([], []))
            self.assertEqual((service["state"], service["last_error"]), ("ready", ""))
            self.assertEqual(service["next_retry_at"], service["token_expires_at"], "then the site gives another one")
            self.run_queue()
            self.assertEqual(len(self.browser.calls), 1)

    def attempt(self, *results, reason="automatic"):
        for result in results:
            self.browser.results = [result]
            self.manager._enqueue("nogizaka", reason)
            self.manager._run_task(*self.manager._next_task())
        return self.manager.status()["services"]["nogizaka"]

    def test_lost_session_asks_for_login(self):
        self.manager.store.mark_signed_in("nogizaka")
        service = self.attempt(SignedOutError("官网不再接受"), SignedOutError("官网不再接受"))
        self.assertEqual(service["state"], "needs_login")
        self.assertFalse(self.manager.renews_itself("nogizaka"))
        self.assertEqual(service["last_error"], "官网不再接受")
        self.assertEqual(self.attempt(jwt_with_expiry(60), reason="login")["state"], "ready")
        self.assertEqual(self.notifications, [], "told where the messages are read")

    def test_a_sign_in_that_is_not_extended_any_more_is_told_in_time(self):
        self.manager.store.mark_signed_in("nogizaka")
        now = datetime.now(tz=UTC).replace(microsecond=0)
        for minutes, hours in ((60, 720), (61, 720), (62, 30)):
            self.browser.session_until = now + timedelta(hours=hours)
            self.attempt(jwt_with_expiry(minutes))
        self.assertEqual(self.told_here, [], "it may be moved on every time")
        for minutes in (63, 64):
            self.attempt(jwt_with_expiry(minutes))
        self.assertEqual((len(self.told_here), len(self.notifications)), (1, 1))
        self.assertIn("期限", self.told_here[0])

    def test_trouble_with_the_site_never_asks_for_a_login(self):
        self.manager.store.mark_signed_in("nogizaka")
        self.vault.tokens["nogizaka"] = jwt_with_expiry(-5)
        trouble = BrowserCaptureTimeout("暂时打不开 Message 官网")
        service = self.attempt(trouble, trouble, trouble)
        self.assertEqual((service["state"], self.notifications), ("retrying", []))
        self.attempt(trouble, trouble, trouble)
        self.assertEqual(len(self.notifications), 1)
        self.assertIn("不需要重新登录", self.notifications[0])
        self.assertTrue(self.manager.renews_itself("nogizaka"))
        self.assertEqual(self.attempt(jwt_with_expiry(60))["state"], "ready")
        self.assertIn("恢复正常", self.notifications[1])
        self.attempt(jwt_with_expiry(70))
        self.assertEqual(len(self.notifications), 2)

    def test_a_removed_browser_is_named(self):
        self.manager.store.mark_signed_in("nogizaka")
        (self.manager.profiles / "chrome").mkdir(parents=True)
        (self.manager.profiles / "chrome" / "Local State").touch()
        with patch("token_maintenance.find_browser", return_value=Path("C:/Edge/msedge.exe")):
            service = self.attempt(SignedOutError("官网上已经不是登录状态"))
        self.assertIn("Google Chrome", service["last_error"])

    def test_no_network_after_starting_the_computer_is_no_failure(self):
        self.manager.store.mark_signed_in("nogizaka")
        self.vault.tokens["nogizaka"] = jwt_with_expiry(-60)
        self.assertTrue(self.manager.renews_itself("nogizaka"))
        self.assertFalse(self.manager.renews_itself("hinatazaka"), "never signed in")
        self.manager.reachable = lambda service_id: False
        service = self.run_queue()["nogizaka"]
        self.assertEqual(service["state"], "retrying")
        self.assertEqual((self.browser.calls, self.notifications), ([], []))
        self.assertTrue(self.manager.renews_itself("nogizaka"))

        self.manager.reachable = lambda service_id: True
        self.manager.runtime["nogizaka"]["next_retry_at"] = ""
        self.browser.results = [SignedOutError("官网不再接受")]
        self.assertEqual(self.run_queue()["nogizaka"]["state"], "needs_login")
        self.assertFalse(self.manager.renews_itself("nogizaka"))

    def test_worker_thread_survives_a_failure_and_handles_the_next_login(self):
        self.browser.results = [RuntimeError("browser crashed"), jwt_with_expiry(60)]
        for expected in ("retrying", "ready"):
            self.manager.request_login("nogizaka")
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                state = self.manager.status()["services"]["nogizaka"]["state"]
                if state == expected and self.manager.active is None:
                    break
                time.sleep(0.02)
            self.assertEqual(state, expected)


if __name__ == "__main__":
    unittest.main()
