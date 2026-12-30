import base64
import json
import tempfile
import time
import unittest
import unittest.mock
from datetime import datetime, timedelta, timezone
from pathlib import Path

import watcher as watcher_module
from nogizaka_downloader import DownloadError, format_timestamp, parse_timestamp
from secure_store import DPAPI_SECRET_MARKER, TokenVault
from watcher import about_member, BackgroundWatcher, TranslationClient, TranslationSettings, WatchSettings


UTC = timezone.utc


class MemoryVault:
    def __init__(self, tokens):
        self.tokens = tokens

    def load(self, service_id):
        return self.tokens.get(service_id, "")

    def services(self):
        return sorted(self.tokens)


class FakeTranslator:
    def __init__(self, settings):
        self.settings = settings

    def translate(self, text, who):
        return "今天也辛苦了！"


class FakeClient:
    def __init__(self, config):
        self.config = config

    def groups(self):
        return [
            {
                "id": 56,
                "organization_id": 1,
                "name": "测试成员",
                "state": "open",
                "priority": 1,
                "subscription": {"type": "paid", "state": "active"},
            }
        ]

    def members(self):
        return [{"id": 56, "name": "测试成员"}]

    def timeline(self, cursor, count=0):
        return {
            "queried_at": "2026-07-17T02:00:00Z",
            "messages": [
                {
                    "id": 1001,
                    "group_id": 56,
                    "member_id": 56,
                    "type": "text",
                    "text": "今日もおつかれ！",
                    "published_at": "2026-07-17T01:00:00Z",
                    "updated_at": "2026-07-17T01:00:00Z",
                }
            ],
        }


class SubscriptionDiscoveryClient:
    discovery_round = 0

    def __init__(self, config):
        self.config = config

    @classmethod
    def reset(cls):
        cls.discovery_round = 0

    def groups(self):
        type(self).discovery_round += 1
        second_cycle = type(self).discovery_round >= 2
        return [
            {
                "id": 56,
                "organization_id": 1,
                "name": "持续订阅",
                "state": "open",
                "priority": 1,
                "subscription": {"type": "paid", "state": "active"},
            },
            {
                "id": 57,
                "organization_id": 1,
                "name": "新订阅",
                "state": "open",
                "priority": 2,
                "subscription": {
                    "type": "paid",
                    "state": "active" if second_cycle else "inactive",
                },
            },
            {
                "id": 58,
                "organization_id": 1,
                "name": "免费分组",
                "state": "open",
                "priority": 3,
                "subscription": {"type": "free", "state": "active"},
            },
        ]

    def members(self):
        return [{"id": self.config.group_id, "name": f"成员{self.config.group_id}"}]

    def timeline(self, cursor, count=0):
        group_id = self.config.group_id
        return {
            "queried_at": "2026-07-17T02:00:00Z",
            "messages": [
                {
                    "id": 1000 + group_id,
                    "group_id": group_id,
                    "member_id": group_id,
                    "type": "text",
                    "text": f"message-{group_id}",
                    "published_at": "2026-07-17T01:00:00Z",
                    "updated_at": "2026-07-17T01:00:00Z",
                }
            ],
        }


def write_config(path, api_key="test-key"):
    path.write_text(
        json.dumps(
            {
                "watch": {
                    "enabled": True,
                    "poll_interval_seconds": 30,
                    "initial_lookback_hours": 24,
                    "download_media": True,
                    "send_telegram": True,
                    "translation": {
                        "enabled": True,
                        "provider": "deepseek",
                        "api_key": api_key,
                        "model": "deepseek-v4-pro",
                        "require_translation": True,
                    },
                    "services": {
                        "nogizaka": {"enabled": True, "group_ids": []},
                        "hinatazaka": {"enabled": False, "group_ids": []},
                    },
                }
            }
        ),
        encoding="utf-8",
    )


class TokenVaultTests(unittest.TestCase):
    def test_dpapi_round_trip_does_not_store_plaintext(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tokens.json"
            vault = TokenVault(path)
            token = "header.payload.signature-sensitive"
            vault.save("nogizaka", token)

            self.assertEqual(vault.load("nogizaka"), token)
            self.assertNotIn(token, path.read_text(encoding="utf-8"))
            self.assertEqual(vault.services(), ["nogizaka"])


class WordsToSayTests(unittest.TestCase):
    def test_japanese_with_its_reading_line_by_line(self):
        client = TranslationClient(TranslationSettings(True, "deepseek", "x", "m", False))
        answer = {"lines": [{"ja": "中国から来ました", "kana": "ちゅうごく から きました", "zh": "我来自中国"}]}
        with unittest.mock.patch.object(client, "_ask", return_value=answer) as ask:
            self.assertEqual(client.lines_to_say(["我来自中国"], "井上 和"), answer["lines"])
            self.assertIn("井上 和", ask.call_args.args[0])
            for wrong in ([], ["x"], [{"ja": "はい", "kana": ""}]):
                ask.return_value = {"lines": wrong}
                with self.assertRaises(DownloadError):
                    client.lines_to_say(["我来自中国"], "井上 和")

    def test_names_stay_as_they_are_in_messages(self):
        client = TranslationClient(TranslationSettings(True, "deepseek", "x", "m", False))
        with unittest.mock.patch.object(client, "_ask", return_value={"translation_zh": "和さくたん一起"}) as ask:
            self.assertEqual(client.translate("さくたんと一緒"), "和さくたん一起")
            client.translate("さくたんと一緒", about_member("nogizaka", "井上 和"))
        self.assertIn("一律照抄日文原文", ask.call_args.args[0])
        self.assertIn("日本偶像（乃木坂46的井上 和）发给粉丝的消息", ask.call_args.args[0])


class WatchSettingsTests(unittest.TestCase):
    def test_missing_config_keeps_background_watcher_disabled(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = WatchSettings.load(Path(directory) / "config.local.json")

        self.assertFalse(settings.enabled)
        self.assertFalse(settings.translation.enabled)

    def test_load_decrypts_dpapi_translation_secret(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "config.local.json"
            secret = "secret-translation-key"
            TokenVault(root / "state" / "translation-secrets.dpapi.json").save(
                "watch_translation",
                secret,
            )
            write_config(path, api_key=DPAPI_SECRET_MARKER)

            settings = WatchSettings.load(path)

        self.assertEqual(settings.translation.api_key, secret)

    def test_public_settings_never_return_api_key(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.local.json"
            write_config(path, api_key="secret-translation-key")
            public = WatchSettings.load(path).public()

        encoded = json.dumps(public)
        self.assertTrue(public["translation"]["api_key_configured"])
        self.assertEqual(public["subscription_mode"], "all_paid_active")
        self.assertNotIn("secret-translation-key", encoded)


class BackgroundWatcherTests(unittest.TestCase):
    @staticmethod
    def jwt_with_expiry(expiry):
        payload = base64.urlsafe_b64encode(
            json.dumps({"exp": int(expiry.timestamp())}).encode()
        ).decode().rstrip("=")
        return f"header.{payload}.signature"

    def test_background_start_sends_one_telegram_notice(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_config(root / "config.local.json")
            notifications = []
            watcher = BackgroundWatcher(
                root=root,
                token_vault=MemoryVault({"nogizaka": "test-token"}),
                delivery=lambda *_: None,
                notification=notifications.append,
                client_factory=FakeClient,
                translator_factory=FakeTranslator,
            )

            watcher.start()
            watcher.start()
            deadline = time.monotonic() + 3
            while not notifications and time.monotonic() < deadline:
                time.sleep(0.01)
            watcher.stop()

            started = [message for message in notifications if "后台持续抓取已启动" in message]
            self.assertEqual(len(started), 1)
            self.assertIn("监控站点：乃木坂46", started[0])
            self.assertIn("检查间隔：30 秒", started[0])

    def test_pipeline_translates_delivers_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_config(root / "config.local.json")
            delivered = []
            notifications = []
            watcher = BackgroundWatcher(
                root=root,
                token_vault=MemoryVault({"nogizaka": "test-token"}),
                delivery=lambda service, group, message: delivered.append(
                    (service, group, dict(message))
                ),
                notification=notifications.append,
                client_factory=FakeClient,
                translator_factory=FakeTranslator,
            )
            settings = WatchSettings.load(root / "config.local.json")

            watcher.run_once(settings)
            watcher.run_once(settings)

            self.assertEqual(len(delivered), 1)
            self.assertEqual(delivered[0][0], "nogizaka")
            self.assertEqual(delivered[0][2]["translation_zh"], "今天也辛苦了！")
            self.assertEqual(notifications, [])
            metadata = json.loads(
                (root / "downloads" / "nogizaka" / "group-56" / "metadata" / "1001.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(metadata["translation_zh"], "今天也辛苦了！")

    def test_paid_subscription_discovery_tracks_changes_each_cycle(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_config(root / "config.local.json")
            SubscriptionDiscoveryClient.reset()
            delivered = []
            watcher = BackgroundWatcher(
                root=root,
                token_vault=MemoryVault({"nogizaka": "test-token"}),
                delivery=lambda service, group, message: delivered.append(
                    (service, int(group["id"]), int(message["id"]))
                ),
                notification=lambda _: None,
                client_factory=SubscriptionDiscoveryClient,
                translator_factory=FakeTranslator,
            )
            settings = WatchSettings.load(root / "config.local.json")

            watcher.run_once(settings)
            watcher.run_once(settings)

            self.assertEqual(
                delivered,
                [("nogizaka", 56, 1056), ("nogizaka", 57, 1057)],
            )
            service = watcher.status()["services"]["nogizaka"]
            self.assertEqual(service["groups_discovered"], 3)
            self.assertEqual(service["subscriptions_found"], 2)
            self.assertFalse((root / "downloads" / "nogizaka" / "group-58").exists())

    def test_messages_go_on_until_a_cancelled_subscription_ends(self):
        class Leaving(SubscriptionDiscoveryClient):
            def groups(self):
                tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
                states = (("cancelled", "paid", tomorrow), ("cancelled", "paid", "2026-07-01T00:00:00Z"),
                          ("in_grace_period", "paid", None), ("active", "trial", tomorrow), ("on_hold", "paid", None))
                return [{"id": group, "organization_id": 1, "name": f"成员{group}", "state": "open",
                         "subscription": {"type": kind, "state": state, "end_at": end}}
                        for group, (state, kind, end) in enumerate(states, 61)]

        delivered, read = [], []
        with tempfile.TemporaryDirectory() as directory:
            watcher, settings, _ = self.make(
                Path(directory), Leaving, delivery=lambda service, group, message: delivered.append(int(group["id"])))
            watcher.members_read = lambda service, groups: read.append((service, len(groups)))
            watcher.run_once(settings)
        self.assertEqual(sorted(delivered), [61, 63, 64])
        self.assertEqual(read, [("nogizaka", 5)], "the first page shows the subscriptions as they are now")

    def make(self, root, client=FakeClient, token="test-token", **options):
        write_config(root / "config.local.json")
        notifications = []
        watcher = BackgroundWatcher(
            root=root,
            token_vault=MemoryVault({"nogizaka": token}),
            delivery=options.pop("delivery", lambda *_: None),
            notification=notifications.append,
            client_factory=client,
            translator_factory=FakeTranslator,
            **options,
        )
        return watcher, WatchSettings.load(root / "config.local.json"), notifications

    def test_quiet_checks_leave_the_disk_and_the_site_alone(self):
        calls = []

        class QuietClient(FakeClient):
            silent = False

            def members(self):
                calls.append("members")
                return super().members()

            def timeline(self, cursor, count=0):
                calls.append(cursor)
                if not QuietClient.silent:
                    return super().timeline(cursor, count)
                return {"queried_at": QuietClient.now, "messages": []}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            watcher, settings, _ = self.make(root, QuietClient)
            watcher.run_once(settings)
            QuietClient.silent = True
            QuietClient.now = "2026-07-17T01:30:00Z"
            watcher.run_once(settings)
            state = {
                path: path.stat().st_mtime_ns
                for path in root.rglob("*")
                if path.is_file() and path.suffix != ".sqlite3"
            }
            time.sleep(0.02)
            QuietClient.now = "2026-07-17T01:32:00Z"
            with unittest.mock.patch.object(watcher_module.Archive, "export", side_effect=self.fail):
                watcher.run_once(settings)
            changed = [path.name for path, time_ in state.items() if path.stat().st_mtime_ns != time_]
            self.assertEqual(changed, [])
            self.assertEqual(calls.count("members"), 1)
            self.assertEqual(calls[-1], calls[-2], "the position is only moved on now and then")

    def test_no_message_is_passed_over_when_many_were_changed_at_once(self):
        def moment(seconds):
            return format_timestamp(datetime.now(tz=UTC).replace(microsecond=0) - timedelta(seconds=seconds))

        touched, later = moment(60), moment(59)

        class BusyClient(FakeClient):
            latest = moment(58)
            sent = [
                {"id": number, "group_id": 56, "member_id": 56, "type": "text", "text": f"第 {number} 条",
                 "published_at": moment(4000 - number), "updated_at": touched if number < 450 else later}
                for number in range(1, 461)
            ]
            sent.append({"id": 999, "state": "canceled", "type": "text", "published_at": moment(4000),
                         "updated_at": latest})

            def timeline(self, cursor, count=0):
                since = parse_timestamp(cursor)
                page = [item for item in self.sent if parse_timestamp(item["updated_at"]) >= since]
                return {"queried_at": self.latest, "messages": page[:count or 200]}

        with tempfile.TemporaryDirectory() as directory:
            watcher, settings, _ = self.make(Path(directory), BusyClient)
            arrived = []
            watcher.new_messages = lambda service, group, messages: arrived.extend(messages)
            watcher.run_once(settings)
            self.assertEqual(sorted(item["id"] for item in arrived), list(range(1, 461)))
            watcher.run_once(settings)
            self.assertEqual(len(arrived), 460)

    def test_complete_message_is_handed_on_even_if_telegram_fails(self):
        def broken(*_):
            raise OSError("no connection to Telegram")

        with tempfile.TemporaryDirectory() as directory:
            watcher, settings, _ = self.make(Path(directory), delivery=broken)
            ready = []
            watcher.message_ready = lambda service, group, message: ready.append(
                (service, group["id"], message["id"], message["translation_zh"])
            )
            watcher.run_once(settings)
            self.assertEqual(ready, [("nogizaka", 56, 1001, "今天也辛苦了！")])

        def also_broken(*_):
            raise RuntimeError("QQ")

        with tempfile.TemporaryDirectory() as directory:
            delivered = []
            watcher, settings, _ = self.make(
                Path(directory), delivery=lambda *_: delivered.append(1)
            )
            watcher.message_ready = also_broken
            watcher.run_once(settings)
            self.assertEqual(delivered, [1])

    def test_expired_token_that_renews_itself_is_no_alarm(self):
        expired = self.jwt_with_expiry(datetime.now(tz=UTC) - timedelta(hours=9))
        renewing = [True]
        with tempfile.TemporaryDirectory() as directory:
            watcher, settings, notifications = self.make(
                Path(directory), token=expired, renews_itself=lambda service_id: renewing[0]
            )
            shown = []
            watcher.sign_in_needed = shown.append
            watcher.run_once(settings)
            self.assertEqual(watcher.status()["services"]["nogizaka"]["state"], "renewing")
            self.assertEqual((notifications, shown), ([], []))
            renewing[0] = False
            watcher.run_once(settings)
            watcher.run_once(settings)
            self.assertEqual(len(notifications), 1)
            self.assertEqual(len(shown), 1)
            self.assertIn("乃木坂46", shown[0])

    def test_a_token_refused_before_its_time_is_renewed_first(self):
        class Refusing(FakeClient):
            def groups(self):
                raise DownloadError("认证失败（401）：请更新 乃木坂46 Message Token")

        with tempfile.TemporaryDirectory() as directory:
            renewed = []
            watcher, settings, notifications = self.make(
                Path(directory), token=self.jwt_with_expiry(datetime.now(tz=UTC) + timedelta(hours=1)),
                client=Refusing, renews_itself=lambda service_id: True, renew=renewed.append,
            )
            watcher.run_once(settings)
            self.assertEqual(watcher.status()["services"]["nogizaka"]["state"], "renewing")
            self.assertEqual((renewed, notifications), (["nogizaka"], []))
            watcher.run_once(settings)  # it was of no use
            self.assertEqual(watcher.status()["services"]["nogizaka"]["state"], "token_expired")
            self.assertEqual((len(renewed), len(notifications)), (1, 1))

    def test_expired_token_notifies_without_calling_api(self):
        expired = self.jwt_with_expiry(datetime.now(tz=UTC) - timedelta(hours=1))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_config(root / "config.local.json")
            notifications = []
            watcher = BackgroundWatcher(
                root=root,
                token_vault=MemoryVault({"nogizaka": expired}),
                delivery=lambda *_: self.fail("expired token must not deliver"),
                notification=notifications.append,
                client_factory=lambda _: self.fail("expired token must not call API"),
            )
            settings = WatchSettings.load(root / "config.local.json")
            watcher.run_once(settings)
            watcher.run_once(settings)

            self.assertEqual(len(notifications), 1)
            self.assertIn("需要重新登录一次", notifications[0])
            self.assertIn("北京时间", notifications[0])
            self.assertEqual(watcher.status()["services"]["nogizaka"]["state"], "token_expired")

    def test_token_expiring_within_five_minutes_sends_one_notice(self):
        expiring = self.jwt_with_expiry(datetime.now(tz=UTC) + timedelta(minutes=3))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_config(root / "config.local.json")
            notifications = []
            expiry_notifications = []
            watcher = BackgroundWatcher(
                root=root,
                token_vault=MemoryVault({"nogizaka": expiring}),
                delivery=lambda *_: None,
                notification=notifications.append,
                token_expiry_notification=expiry_notifications.append,
                client_factory=FakeClient,
                translator_factory=FakeTranslator,
            )
            settings = WatchSettings.load(root / "config.local.json")

            watcher.run_once(settings)
            watcher.run_once(settings)

            self.assertEqual(notifications, [])
            self.assertEqual(len(expiry_notifications), 1)
            self.assertIn("登录快到期了", expiry_notifications[0])
            self.assertIn("不足 5 分钟", expiry_notifications[0])

    def test_token_with_more_than_five_minutes_remaining_does_not_notify(self):
        valid = self.jwt_with_expiry(datetime.now(tz=UTC) + timedelta(minutes=10))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_config(root / "config.local.json")
            notifications = []
            watcher = BackgroundWatcher(
                root=root,
                token_vault=MemoryVault({"nogizaka": valid}),
                delivery=lambda *_: None,
                notification=notifications.append,
                client_factory=FakeClient,
                translator_factory=FakeTranslator,
            )

            watcher.run_once(WatchSettings.load(root / "config.local.json"))

            self.assertEqual(notifications, [])


if __name__ == "__main__":
    unittest.main()
