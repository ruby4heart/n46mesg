import io
import json
import tempfile
import threading
import unittest
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import server


class PayloadTests(unittest.TestCase):
    def test_hinatazaka_profile_uses_supplied_api_contract(self):
        config = server.make_config("test-token", 84, service_id="hinatazaka")
        client = server.ApiClient(config)

        self.assertEqual(
            client.service.api_base,
            "https://api.message.hinatazaka46.com/v2",
        )
        self.assertEqual(
            client._api_headers()["X-Talk-App-Id"],
            "jp.co.sonymusic.communication.keyakizaka 2.5",
        )
        self.assertEqual(
            client._api_headers()["Origin"],
            "https://message.hinatazaka46.com",
        )

    def test_service_archives_are_separated(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(server, "DOWNLOAD_ROOT", Path(directory)):
                nogizaka = server.archive_root("nogizaka", 84)
                hinatazaka = server.archive_root("hinatazaka", 84)

        self.assertNotEqual(nogizaka, hinatazaka)
        self.assertTrue(str(nogizaka).endswith(str(Path("nogizaka") / "group-84")))
        self.assertTrue(str(hinatazaka).endswith(str(Path("hinatazaka") / "group-84")))

    def test_public_group_limits_fields(self):
        result = server.public_group(
            {
                "id": 56,
                "name": "中西 アルノ",
                "state": "open",
                "thumbnail": "https://example.test/avatar.jpg",
                "priority": 999,
                "subscription": {"type": "paid", "state": "active"},
            }
        )
        self.assertEqual(result["id"], 56)
        self.assertNotIn("priority", result)

    def test_message_payload_uses_archived_media(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = server.Archive(root, 56)
            archive.media_dir.mkdir(parents=True)
            media = archive.media_dir / "10_file.jpg"
            media.write_bytes(b"image")
            with patch.object(server, "DOWNLOAD_ROOT", root.parent):
                result = server.message_payload(
                    {"id": 10, "type": "photo", "file": "https://example.test/a.jpg"},
                    archive,
                )
            self.assertTrue(result["file_url"].endswith("/media/10_file.jpg"))
            self.assertTrue(result["file_archived"])

    def test_media_bundle_contains_original_files_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            media = root / "group-56" / "media"
            media.mkdir(parents=True)
            (media / "10_file.jpg").write_bytes(b"image")
            (media / "10_thumbnail.jpg").write_bytes(b"thumbnail")
            (media / "11_file.mp4").write_bytes(b"video")
            (media / "11_file.part").write_bytes(b"partial")
            with patch.object(server, "DOWNLOAD_ROOT", root):
                data, count = server.build_media_bundle(56, [11, 10])

            self.assertEqual(count, 2)
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                self.assertEqual(
                    sorted(archive.namelist()),
                    ["10_file.jpg", "11_file.mp4"],
                )


class SecurityTests(unittest.TestCase):
    def test_successful_connect_encrypts_token_for_background_watcher(self):
        group = {
            "id": 84,
            "organization_id": 1,
            "name": "测试成员",
            "state": "open",
            "priority": 1,
        }
        with (
            patch.object(server, "ApiClient") as api_client,
            patch.object(server, "TOKEN_VAULT") as vault,
            patch.object(server, "SESSION", server.SessionState()),
            patch.object(server, "WATCHER", None),
        ):
            api_client.return_value.groups.return_value = [group]
            groups = server.connect_token("test-token", "hinatazaka")

        self.assertEqual(groups, [group])
        vault.save.assert_called_once_with("hinatazaka", "test-token")

    def test_safe_archive_path_rejects_escape(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(server, "DOWNLOAD_ROOT", Path(directory)):
                with self.assertRaises(ValueError):
                    server.safe_archive_path("../secret.txt")


class TelegramTests(unittest.TestCase):
    bot_token = "123456789:" + "A" * 30

    def setUp(self):
        self.ledger_directory = tempfile.TemporaryDirectory()
        self.test_root = Path(self.ledger_directory.name)
        self.ledger_path = self.test_root / "state" / "telegram-deliveries.sqlite3"
        self.root_patch = patch.object(server, "ROOT", self.test_root)
        self.ledger_patch = patch.object(
            server,
            "TELEGRAM_DELIVERY_LEDGER",
            server.TelegramDeliveryLedger(self.ledger_path),
        )
        self.root_patch.start()
        self.ledger_patch.start()

    def tearDown(self):
        self.ledger_patch.stop()
        self.root_patch.stop()
        self.ledger_directory.cleanup()

    def test_telegram_config_validation(self):
        self.assertEqual(
            server.normalize_telegram_token(self.bot_token),
            self.bot_token,
        )
        self.assertEqual(
            server.normalize_telegram_chat_id("-1001234567890"),
            "-1001234567890",
        )
        self.assertEqual(
            server.normalize_telegram_chat_id("@nogizaka_test"),
            "@nogizaka_test",
        )
        self.assertEqual(
            server.normalize_telegram_chat_ids(
                "@nogizaka_test, 100000001 @nogizaka_test"
            ),
            ["@nogizaka_test", "100000001"],
        )
        with self.assertRaises(server.DownloadError):
            server.normalize_telegram_token("not-a-token")
        with self.assertRaises(server.DownloadError):
            server.normalize_telegram_chat_id("https://t.me/test")

    def test_local_config_is_used_without_exposing_token(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.local.json"
            config_path.write_text(
                json.dumps(
                    {
                        "telegram": {
                            "bot_token": self.bot_token,
                            "chat_id": "100000001",
                            "protect_content": True,
                        }
                    }
                ),
                encoding="utf-8",
            )
            with patch.object(server, "LOCAL_CONFIG_PATH", config_path):
                self.assertEqual(server.resolve_telegram_token(), self.bot_token)
                self.assertEqual(server.resolve_telegram_chat_id(), "100000001")
                status = server.telegram_config_status()

        self.assertTrue(status["configured"])
        self.assertEqual(status["chat_id"], "100000001")
        self.assertNotIn("bot_token", status)
        self.assertNotIn(self.bot_token, json.dumps(status))

    def test_multi_target_config_supports_channel_and_private_chat(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.local.json"
            config_path.write_text(
                json.dumps(
                    {
                        "telegram": {
                            "bot_token": self.bot_token,
                            "targets": [
                                {
                                    "name": "频道",
                                    "chat_id": "@nogizaka_test",
                                    "enabled": True,
                                },
                                {
                                    "name": "私聊",
                                    "chat_id": "100000001",
                                    "enabled": True,
                                },
                                {
                                    "name": "停用",
                                    "chat_id": "999",
                                    "enabled": False,
                                },
                            ],
                        }
                    }
                ),
                encoding="utf-8",
            )
            with patch.object(server, "LOCAL_CONFIG_PATH", config_path):
                self.assertEqual(
                    server.resolve_telegram_chat_ids(),
                    ["@nogizaka_test", "100000001"],
                )
                status = server.telegram_config_status()

        self.assertTrue(status["configured"])
        self.assertEqual(status["chat_ids"], ["@nogizaka_test", "100000001"])
        self.assertEqual(status["target_count"], 2)
        self.assertNotIn(self.bot_token, json.dumps(status))

    def test_background_translation_config_is_saved_without_returning_key(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.local.json"
            config_path.write_text(
                json.dumps({"telegram": {"bot_token": self.bot_token, "chat_id": "123"}}),
                encoding="utf-8",
            )
            public_status = {
                "settings": {"translation": {"api_key_configured": True}}
            }
            with (
                patch.object(server, "LOCAL_CONFIG_PATH", config_path),
                patch.object(server, "get_background_watcher") as get_watcher,
            ):
                get_watcher.return_value.status.return_value = public_status
                result = server.save_watch_translation_config(
                    "deepseek",
                    "secret-translation-key",
                    "deepseek-v4-pro",
                )
            saved = json.loads(config_path.read_text(encoding="utf-8"))
            decrypted = server.TokenVault(
                config_path.parent / "state" / "translation-secrets.dpapi.json"
            ).load("watch_translation")

        self.assertEqual(saved["watch"]["translation"]["api_key"], server.DPAPI_SECRET_MARKER)
        self.assertEqual(decrypted, "secret-translation-key")
        self.assertEqual(saved["telegram"]["chat_id"], "123")
        self.assertNotIn("secret-translation-key", json.dumps(result))

    def test_blog_translation_key_is_dpapi_saved_reused_and_deleted(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.local.json"
            config_path.write_text(
                json.dumps(
                    {
                        "watch": {
                            "translation": {
                                "enabled": True,
                                "provider": "deepseek",
                                "api_key": "watch-secret-key",
                                "model": "deepseek-v4-pro",
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            with (
                patch.object(server, "LOCAL_CONFIG_PATH", config_path),
                patch.object(server, "BLOG_MANAGER", None),
            ):
                saved_status = server.save_blog_translation_config(
                    "openai", "blog-secret-key", "gpt-5.4-mini"
                )
                reused = server.manual_blog_translation_settings("openai", "", "")
                raw = json.loads(config_path.read_text(encoding="utf-8"))
                vault = server.TokenVault(
                    config_path.parent / "state" / "translation-secrets.dpapi.json"
                )
                self.assertEqual(vault.load("blog_translation"), "blog-secret-key")
                deleted_status = server.delete_blog_translation_config()
                remaining_services = vault.services()

        self.assertTrue(saved_status["configured"])
        self.assertEqual(saved_status["source"], "blog")
        self.assertNotIn("blog-secret-key", json.dumps(saved_status))
        self.assertEqual(reused.api_key, "blog-secret-key")
        self.assertEqual(
            raw["blog_rss"]["translation"]["api_key"],
            server.DPAPI_SECRET_MARKER,
        )
        self.assertTrue(deleted_status["configured"])
        self.assertEqual(deleted_status["source"], "watch")
        self.assertNotIn("blog_translation", remaining_services)

    def test_blog_telegram_sends_bilingual_text_before_png(self):
        page = self.test_root / "page.png"
        page.write_bytes(b"\x89PNG\r\n\x1a\nmock")
        events = []

        def send_text(_token, _chat_id, text, _protect):
            events.append(("text", text))
            return 1

        def send_api(_token, method, *_args, **_kwargs):
            events.append(("api", method))
            return {"message_id": 1}

        entry = {
            "member": "井上和",
            "title": "日本語タイトル",
            "published": "2026-07-22T12:00:00+09:00",
            "link": "https://example.test/blog/1",
            "contentText": "日本語の本文です。",
            "translation": {
                "member": "井上和",
                "titleZh": "中文标题",
                "bodyZh": "这是中文正文。",
            },
        }
        with (
            patch.object(server, "local_telegram_config", return_value={"protect_content": True}),
            patch.object(server, "resolve_telegram_token", return_value=self.bot_token),
            patch.object(server, "send_telegram_text", side_effect=send_text),
            patch.object(server, "telegram_api_request", side_effect=send_api),
        ):
            calls = server.send_blog_telegram_entry(entry, [page], "@example_channel")

        self.assertEqual(calls, 2)
        self.assertEqual(events[0][0], "text")
        self.assertEqual(events[1], ("api", "sendPhoto"))
        self.assertIn("中文翻译\n这是中文正文。", events[0][1])
        self.assertIn("日文原文\n日本語の本文です。", events[0][1])
        self.assertIn("原文链接\nhttps://example.test/blog/1", events[0][1])

    def test_a_picture_too_long_for_a_photo_goes_as_a_file(self):
        def page(name, width, height):
            path = self.test_root / name
            path.write_bytes(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + width.to_bytes(4, "big") + height.to_bytes(4, "big"))
            return path

        short, long = page("short.png", 1440, 1800), page("long.png", 1440, 14000)
        self.assertTrue(server.fits_telegram_photo(short))
        self.assertFalse(server.fits_telegram_photo(long))
        self.assertFalse(server.fits_telegram_photo(page("thin.png", 100, 2100)))
        with patch.object(server, "TELEGRAM_PHOTO_LIMIT", 10):
            self.assertFalse(server.fits_telegram_photo(short))

        for pages, method, kind in (([short], "sendPhoto", None), ([long], "sendDocument", None),
                                    ([short, short], "sendMediaGroup", "photo"), ([short, long], "sendMediaGroup", "document")):
            asked = []

            def send_api(_token, method, *args, asked=asked, **kwargs):
                asked.append((method, repr((args, kwargs))))
                return {"message_id": 1}

            with (
                self.subTest(pages=[path.name for path in pages]),
                patch.object(server, "local_telegram_config", return_value={}),
                patch.object(server, "resolve_telegram_token", return_value=self.bot_token),
                patch.object(server, "send_telegram_text", return_value=1),
                patch.object(server, "telegram_api_request", side_effect=send_api),
            ):
                server.send_blog_telegram_entry({"member": "a", "title": "b", "contentText": "c"}, pages, "@example_channel")
                self.assertEqual([name for name, _ in asked], [method])
                if kind:
                    self.assertEqual(asked[0][1].count(f'"type": "{kind}"') + asked[0][1].count(f"'type': '{kind}'")
                                     + asked[0][1].count(f'"type":"{kind}"'), 2)

    def test_plaintext_translation_key_is_migrated_to_windows_dpapi(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.local.json"
            config_path.write_text(
                json.dumps(
                    {
                        "watch": {
                            "translation": {
                                "provider": "deepseek",
                                "api_key": "legacy-plaintext-key",
                                "model": "deepseek-test",
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            with patch.object(server, "LOCAL_CONFIG_PATH", config_path):
                server.migrate_translation_secrets()
                loaded = server.load_local_config()
            raw = json.loads(config_path.read_text(encoding="utf-8"))

        self.assertEqual(raw["watch"]["translation"]["api_key"], server.DPAPI_SECRET_MARKER)
        self.assertEqual(loaded["watch"]["translation"]["api_key"], "legacy-plaintext-key")

    def test_saving_settings_wakes_the_telegram_console(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            server, "LOCAL_CONFIG_PATH", Path(directory) / "config.local.json"
        ), patch.object(server, "TELEGRAM_CONSOLE") as console:
            server.write_local_config({"telegram": {"bot_token": "x"}})
        console.trigger_reconnect.assert_called_once_with()

    def test_enable_auto_subscribed_watch_persists_full_pipeline(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.local.json"
            watcher_status = {
                "running": True,
                "settings": {
                    "subscription_mode": "all_paid_active",
                    "translation": {"api_key_configured": True},
                },
            }
            with (
                patch.object(server, "LOCAL_CONFIG_PATH", config_path),
                patch.object(server, "get_background_watcher") as get_watcher,
            ):
                get_watcher.return_value.status.return_value = watcher_status
                result = server.enable_auto_subscribed_watch(
                    provider="deepseek",
                    api_key="secret-translation-key",
                    model="deepseek-v4-pro",
                    bot_token=self.bot_token,
                    chat_ids=["@nogizaka_test", "100000001"],
                    protect_content=True,
                )
            saved = json.loads(config_path.read_text(encoding="utf-8"))

        self.assertEqual(saved["watch"]["subscription_mode"], "all_paid_active")
        self.assertTrue(saved["watch"]["download_media"])
        self.assertTrue(saved["watch"]["send_telegram"])
        self.assertTrue(saved["watch"]["translation"]["require_translation"])
        self.assertEqual(saved["watch"]["translation"]["api_key"], server.DPAPI_SECRET_MARKER)
        self.assertEqual(
            saved["watch"]["services"],
            {
                "nogizaka": {"enabled": True, "group_ids": []},
                "hinatazaka": {"enabled": True, "group_ids": []},
            },
        )
        self.assertEqual(
            [target["chat_id"] for target in saved["telegram"]["targets"]],
            ["@nogizaka_test", "100000001"],
        )
        get_watcher.return_value.start.assert_called_once_with()
        get_watcher.return_value.trigger.assert_called_once_with()
        self.assertNotIn(self.bot_token, json.dumps(result))
        self.assertNotIn("secret-translation-key", json.dumps(result))

    def test_telegram_text_is_split_at_limit(self):
        chunks = server.split_telegram_text("A" * 5000)
        self.assertEqual([len(chunk) for chunk in chunks], [4096, 904])

    def test_telegram_message_text_is_bilingual(self):
        text = server.telegram_message_text(
            {
                "text": "今日もおつかれ！",
                "translation_zh": "今天也辛苦了！",
                "published_at": "2026-07-16T14:08:37Z",
            },
            "大野 愛実",
        )

        self.assertIn("今日もおつかれ！", text)
        self.assertIn("译：今天也辛苦了！", text)

    def test_picture_is_uploaded_from_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()  # Windows may name it by its short form
            media = root / "group-56" / "media"
            media.mkdir(parents=True)
            picture = media / "165128_file.jpg"
            picture.write_bytes(b"picture")
            with (
                patch.object(server, "DOWNLOAD_ROOT", root),
                patch.object(server, "telegram_api_request") as request,
            ):
                calls = server.send_telegram_message(
                    self.bot_token,
                    "-1001234567890",
                    56,
                    "中西 アルノ",
                    {
                        "id": 165128,
                        "type": "picture",
                        "text": "写真です",
                        "translation_zh": "这是照片",
                        "published_at": "2026-06-13T06:30:30Z",
                    },
                    True,
                )

        self.assertEqual(calls, 1)
        self.assertEqual(request.call_args.args[1], "sendPhoto")
        self.assertEqual(request.call_args.kwargs["file_field"], "photo")
        self.assertEqual(request.call_args.kwargs["file_path"], picture)
        self.assertTrue(request.call_args.args[2]["protect_content"])
        self.assertIn("译：这是照片", request.call_args.args[2]["caption"])

    def test_sync_reports_partial_failures(self):
        messages = [{"id": 1}, {"id": 2}]
        with patch.object(
            server,
            "send_telegram_message",
            side_effect=[1, server.DownloadError("upload failed")],
        ):
            result = server.sync_telegram_messages(
                self.bot_token,
                "-1001234567890",
                56,
                "中西 アルノ",
                messages,
                True,
            )

        self.assertEqual(result["sent_count"], 1)
        self.assertEqual(result["failed_count"], 1)
        self.assertEqual(result["failures"][0]["id"], 2)
        self.assertNotIn(self.bot_token, json.dumps(result))

    def test_sync_sends_each_message_to_every_target(self):
        messages = [{"id": 1}, {"id": 2}]
        with patch.object(server, "send_telegram_message", return_value=1) as send:
            result = server.sync_telegram_messages(
                self.bot_token,
                ["@nogizaka_test", "100000001"],
                56,
                "中西 アルノ",
                messages,
                True,
            )

        self.assertEqual(result["sent_count"], 2)
        self.assertEqual(result["delivery_count"], 4)
        self.assertEqual(result["target_count"], 2)
        self.assertEqual(result["failed_count"], 0)
        self.assertEqual(
            [call.args[1] for call in send.call_args_list],
            ["@nogizaka_test", "100000001", "@nogizaka_test", "100000001"],
        )

    def test_sync_reports_the_target_that_failed(self):
        with patch.object(
            server,
            "send_telegram_message",
            side_effect=[1, server.DownloadError("bot was blocked")],
        ):
            result = server.sync_telegram_messages(
                self.bot_token,
                ["@nogizaka_test", "100000001"],
                56,
                "中西 アルノ",
                [{"id": 1}],
                True,
            )

        self.assertEqual(result["sent_count"], 0)
        self.assertEqual(result["delivery_count"], 1)
        self.assertEqual(result["failed_count"], 1)
        self.assertEqual(result["failures"][0]["chat_id"], "100000001")

    def test_duplicate_sync_is_skipped_after_ledger_restart(self):
        message = [{"id": 1}]
        with patch.object(server, "send_telegram_message", return_value=1) as send:
            first = server.sync_telegram_messages(
                self.bot_token,
                "@nogizaka_test",
                56,
                "中西 アルノ",
                message,
                True,
            )
            server.TELEGRAM_DELIVERY_LEDGER = server.TelegramDeliveryLedger(
                self.ledger_path
            )
            second = server.sync_telegram_messages(
                self.bot_token,
                "@nogizaka_test",
                56,
                "中西 アルノ",
                message,
                True,
            )

        self.assertEqual(send.call_count, 1)
        self.assertEqual(first["delivery_count"], 1)
        self.assertEqual(first["skipped_count"], 0)
        self.assertEqual(second["delivery_count"], 0)
        self.assertEqual(second["skipped_count"], 1)
        self.assertEqual(second["complete_count"], 1)

    def test_partial_failure_retry_only_sends_missing_target(self):
        message = [{"id": 1}]
        with patch.object(
            server,
            "send_telegram_message",
            side_effect=[1, server.DownloadError("bot was blocked")],
        ):
            first = server.sync_telegram_messages(
                self.bot_token,
                ["@nogizaka_test", "100000001"],
                56,
                "中西 アルノ",
                message,
                True,
            )
        with patch.object(server, "send_telegram_message", return_value=1) as retry:
            second = server.sync_telegram_messages(
                self.bot_token,
                ["@nogizaka_test", "100000001"],
                56,
                "中西 アルノ",
                message,
                True,
            )

        self.assertEqual(first["delivery_count"], 1)
        self.assertEqual(first["failed_count"], 1)
        retry.assert_called_once()
        self.assertEqual(retry.call_args.args[1], "100000001")
        self.assertEqual(second["delivery_count"], 1)
        self.assertEqual(second["skipped_count"], 1)
        self.assertEqual(second["failed_count"], 0)

    def test_existing_watcher_state_is_migrated_once(self):
        watch_state = self.test_root / "state" / "watch-state.json"
        watch_state.parent.mkdir(parents=True)
        watch_state.write_text(
            json.dumps(
                {
                    "version": 1,
                    "services": {
                        "nogizaka": {
                            "groups": {
                                "56": {
                                    "cursor": "2026-07-17T00:00:00Z",
                                    "delivered_ids": [1001, 1002],
                                }
                            }
                        }
                    },
                    "notices": {},
                }
            ),
            encoding="utf-8",
        )

        migrated = server.migrate_telegram_delivery_ledger(
            ["@nogizaka_test", "100000001"]
        )
        migrated_again = server.migrate_telegram_delivery_ledger(
            ["@nogizaka_test", "100000001"]
        )

        self.assertEqual(migrated, 4)
        self.assertEqual(migrated_again, 0)
        self.assertEqual(
            server.TELEGRAM_DELIVERY_LEDGER.claim(
                "nogizaka", 56, 1001, "@nogizaka_test"
            ).state,
            "delivered",
        )

    def test_watcher_delivery_sends_to_configured_targets(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.local.json"
            config_path.write_text(
                json.dumps(
                    {
                        "telegram": {
                            "bot_token": self.bot_token,
                            "targets": [
                                {"chat_id": "@nogizaka_test"},
                                {"chat_id": "100000001"},
                            ],
                        }
                    }
                ),
                encoding="utf-8",
            )
            with (
                patch.object(server, "LOCAL_CONFIG_PATH", config_path),
                patch.object(server, "send_telegram_message", return_value=1) as send,
            ):
                server.watcher_delivery(
                    "nogizaka",
                    {"id": 56, "name": "中西 アルノ"},
                    {"id": 1, "type": "text", "text": "test"},
                )
                server.watcher_delivery(
                    "nogizaka",
                    {"id": 56, "name": "中西 アルノ"},
                    {"id": 1, "type": "text", "text": "test"},
                )

        self.assertEqual(
            [call.kwargs["chat_id"] for call in send.call_args_list],
            ["@nogizaka_test", "100000001"],
        )

    def test_watcher_routes_all_notifications_to_private_chat(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.local.json"
            config_path.write_text(
                json.dumps(
                    {
                        "telegram": {
                            "bot_token": self.bot_token,
                            "targets": [{"chat_id": "@example_channel"}],
                            "notification_targets": ["100000001"],
                            "token_expiry_warning_targets": ["100000001"],
                        }
                    }
                ),
                encoding="utf-8",
            )
            with (
                patch.object(server, "LOCAL_CONFIG_PATH", config_path),
                patch.object(server, "send_telegram_text", return_value=1) as send,
            ):
                server.watcher_notification("后台启动")
                server.watcher_token_expiry_warning_notification("Token 即将到期")

        self.assertEqual(
            [call.args[1] for call in send.call_args_list],
            ["100000001", "100000001"],
        )

    def test_recent_telegram_chats_are_deduplicated(self):
        updates = [
            {"message": {"chat": {"id": 123, "type": "private", "first_name": "A"}}},
            {"message": {"chat": {"id": 123, "type": "private", "first_name": "A"}}},
            {"channel_post": {"chat": {"id": -100456, "type": "channel", "title": "News"}}},
        ]
        with patch.object(server, "telegram_api_request", return_value=updates):
            chats = server.list_telegram_chats(self.bot_token)

        self.assertEqual([chat["id"] for chat in chats], ["123", "-100456"])


class RestoreSessionTests(unittest.TestCase):
    def test_restart_reconnects_with_the_first_usable_saved_token(self):
        tokens = {"nogizaka": "", "hinatazaka": "saved-token"}

        class Client:
            def __init__(self, config):
                self.config = config

            def groups(self):
                return [{"id": 1, "service": self.config.service_id}]

        with (
            patch.object(server, "SESSION", server.SessionState()),
            patch.object(server.TOKEN_VAULT, "load", tokens.get),
            patch.object(server, "ApiClient", Client),
        ):
            server.restore_saved_session()
            token, service_id, groups = server.SESSION.snapshot()
        self.assertEqual((token, service_id), ("saved-token", "hinatazaka"))
        self.assertEqual(groups, [{"id": 1, "service": "hinatazaka"}])


class PicturePageTests(unittest.TestCase):
    def test_messages_changed_at_the_same_moment_all_come(self):
        class Client:
            sent = [
                {"id": number, "type": "text", "text": f"第 {number} 条", "updated_at": "2026-05-09T00:00:00Z",
                 "published_at": f"2026-05-0{1 + number // 100}T01:{number % 100 // 60:02}:{number % 60:02}Z"}
                for number in range(450)
            ]
            sent[7] = {"id": 7, "state": "canceled", "type": "text", "published_at": "2026-05-01T01:00:07Z",
                       "updated_at": "2026-05-09T00:00:00Z"}

            def __init__(self, config):
                pass

            def members(self):
                return []

            def timeline(self, cursor, count=200, *created):
                return {"messages": [item for item in self.sent if item["updated_at"] >= cursor][:count]}

        with tempfile.TemporaryDirectory() as directory, patch.multiple(
            server, ApiClient=Client, archive_root=lambda *_: Path(directory)
        ), patch.object(server.time, "sleep"):
            def fetch(until, most):
                return server.fetch_messages(
                    "token", {"id": 1, "name": "佐倉 ひより"}, "2026-05-01T00:00:00Z", until, most, False
                )["messages"]

            self.assertEqual(len(fetch(None, 1000)), 449)
            self.assertEqual(len(fetch("2026-05-03T00:00:00Z", 1000)), 199)
            self.assertEqual(len(fetch(None, 30)), 30)


class HttpEndpointTests(unittest.TestCase):
    def setUp(self):
        self.session_patch = patch.object(server, "SESSION", server.SessionState())
        self.session_patch.start()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.httpd.server_port}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.session_patch.stop()

    def request_json(self, path, method="GET", data=None, origin=None):
        body = None if data is None else json.dumps(data).encode("utf-8")
        headers = {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if origin:
            headers["Origin"] = origin
        request = Request(
            self.base_url + path,
            data=body,
            headers=headers,
            method=method,
        )
        with urlopen(request, timeout=5) as response:
            payload = response.read()
            return response, json.loads(payload) if payload else None

    def test_other_websites_cannot_call_the_local_api(self):
        with patch.object(server, "request_token_maintenance") as requested:
            for origin in ("https://example.test", "null", "http://127.0.0.1:1"):
                with self.subTest(origin=origin), self.assertRaises(HTTPError) as caught:
                    self.request_json(
                        "/api/token-maintenance/login",
                        method="POST",
                        origin=origin,
                        data={"service_id": "nogizaka"},
                    )
                self.assertEqual(caught.exception.code, 403)
                caught.exception.close()
            requested.assert_not_called()
            requested.return_value = {"running": True}
            response, _ = self.request_json(
                "/api/token-maintenance/login",
                method="POST",
                origin=self.base_url,
                data={"service_id": "nogizaka"},
            )
        self.assertEqual(response.status, 202)

    def test_static_files_never_expose_config_state_or_source(self):
        with urlopen(self.base_url + "/blog-studio/app.js", timeout=5) as response:
            self.assertEqual(response.status, 200)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "assets").mkdir()
            (root / "assets" / "public.txt").write_text("public", encoding="utf-8")
            for name in ("config.local.json", "state/message-tokens.dpapi.json", "server.py"):
                path = root / name
                path.parent.mkdir(exist_ok=True)
                path.write_text("private", encoding="utf-8")
            with patch.object(server, "RESOURCE_ROOT", root):
                with urlopen(self.base_url + "/assets/public.txt", timeout=5) as response:
                    self.assertEqual(response.read(), b"public")
                for path in (
                    "/config.local.json",
                    "/state/message-tokens.dpapi.json",
                    "/server.py",
                    "/assets/../config.local.json",
                    "/assets/%2e%2e/config.local.json",
                ):
                    with self.subTest(path=path), self.assertRaises(HTTPError) as caught:
                        urlopen(self.base_url + path, timeout=5)
                    self.assertEqual(caught.exception.code, 404)
                    caught.exception.close()

    def test_second_launch_raises_the_existing_window(self):
        with self.assertRaises(HTTPError) as caught:
            self.request_json("/api/app/show", method="POST", data={})
        self.assertEqual(caught.exception.code, 409)
        caught.exception.close()

        calls = []
        with patch.object(server, "SHOW_WINDOW", lambda: calls.append("shown")):
            _, payload = self.request_json("/api/app/show", method="POST", data={})
        self.assertEqual(payload, {"shown": True})
        self.assertEqual(calls, ["shown"])

    def test_connect_rejects_unknown_service(self):
        with self.assertRaises(HTTPError) as caught:
            self.request_json(
                "/api/connect",
                method="POST",
                data={"token": "test-token", "service_id": "unknown"},
            )
        self.assertEqual(caught.exception.code, 400)
        caught.exception.close()

    def test_telegram_test_endpoint(self):
        expected = {
            "bot_name": "n46msg",
            "bot_username": "n46msg_bot",
            "chat_name": "Private",
            "targets": [{"chat_id": "123", "chat_name": "Private"}],
            "target_count": 1,
        }
        with patch.object(server, "test_telegram_bot", return_value=expected) as tested:
            response, payload = self.request_json(
                "/api/telegram/test",
                method="POST",
                data={"bot_token": "test-token", "chat_ids": ["123"]},
            )

        self.assertEqual(response.status, 200)
        self.assertEqual(payload, expected)
        tested.assert_called_once_with("test-token", ["123"])

    def test_enable_auto_subscribed_watch_endpoint(self):
        expected = {"running": True, "settings": {"subscription_mode": "all_paid_active"}}
        with patch.object(
            server,
            "enable_auto_subscribed_watch",
            return_value=expected,
        ) as enabled:
            response, payload = self.request_json(
                "/api/watch/enable-auto-subscribed",
                method="POST",
                data={
                    "provider": "deepseek",
                    "api_key": "translation-key",
                    "model": "deepseek-v4-pro",
                    "bot_token": "telegram-token",
                    "chat_ids": ["@nogizaka_test", "123"],
                    "protect_content": True,
                },
            )

        self.assertEqual(response.status, 200)
        self.assertEqual(payload, expected)
        self.assertEqual(
            enabled.call_args.kwargs["chat_ids"],
            ["@nogizaka_test", "123"],
        )

    def test_telegram_config_endpoint_never_returns_token(self):
        expected = {
            "configured": True,
            "chat_id": "100000001",
            "chat_ids": ["100000001"],
            "target_count": 1,
            "protect_content": True,
        }
        with patch.object(server, "telegram_config_status", return_value=expected):
            response, payload = self.request_json("/api/telegram/config")

        self.assertEqual(response.status, 200)
        self.assertEqual(payload, expected)
        self.assertNotIn("bot_token", payload)

    def test_the_site_opens_with_the_account_of_the_program(self):
        manager = Mock(**{"request_visit.return_value": {"services": {}}, "status.return_value": {}})
        with patch.object(server, "get_token_maintenance", return_value=manager):
            response, payload = self.request_json(
                "/api/message-site", method="POST", data={"service_id": "hinatazaka"})
            self.assertEqual((response.status, payload), (202, {"services": {}}))
            manager.request_visit.assert_called_once_with("hinatazaka", "/")
            for page, path in (("chat", "/talk/timeline/56"), ("letter", "/talk/timeline/56/letter/template"),
                               ("subscriptions", "/settings/subscription-management")):
                self.request_json("/api/message-site", method="POST",
                                  data={"service_id": "nogizaka", "page": page, "group_id": 56})
                manager.request_visit.assert_called_with("nogizaka", f"/organization/1{path}")
            manager.request_visit.reset_mock()
            for data in ({"page": "chat"}, {"page": "../elsewhere", "group_id": 56}):
                with self.assertRaises(HTTPError) as refused:
                    self.request_json("/api/message-site", method="POST", data={"service_id": "nogizaka", **data})
                self.assertEqual(refused.exception.code, 400)
            manager.request_visit.assert_not_called()
            # Without Edge or Chrome the usual browser has to do.
            manager.request_visit.side_effect = server.BrowserLoginError("没有找到浏览器")
            with patch.object(server.webbrowser, "open") as opened, patch("builtins.print"):
                self.request_json("/api/message-site", method="POST", data={"service_id": "nogizaka"})
            opened.assert_called_once_with("https://message.nogizaka46.com/")

    def test_a_letter_is_only_translated_when_there_is_one(self):
        translator = Mock(**{"compose_letter.return_value": {"letter_ja": "はい", "meaning_zh": "好"}})
        with patch.object(server, "message_translator", return_value=translator):
            response, payload = self.request_json(
                "/api/letter/translate", method="POST", data={"text": " 好 ", "name": "佐倉 ひより"})
            self.assertEqual((response.status, payload["letter_ja"]), (200, "はい"))
            translator.compose_letter.assert_called_once_with("好", "佐倉 ひより")
            for text in ("  ", "长" * 2001):
                with self.assertRaises(HTTPError) as raised:
                    self.request_json("/api/letter/translate", method="POST", data={"text": text})
                self.assertEqual(raised.exception.code, 400)
                raised.exception.close()

    def test_the_page_is_told_when_something_unexpected_happens(self):
        for error, text in ((PermissionError("in use"), "in use"), (KeyError(), "KeyError")):
            with patch.object(server, "startup_status", side_effect=error), patch("builtins.print"):
                with self.assertRaises(HTTPError) as raised:
                    self.request_json("/api/app/startup")
            self.assertEqual(raised.exception.code, 500)
            self.assertIn(text, json.loads(raised.exception.read())["error"])
            raised.exception.close()

    def test_a_key_of_another_computer_does_not_stop_the_rest(self):
        with tempfile.TemporaryDirectory() as name, patch.object(server, "ROOT", Path(name)):
            path = Path(name) / "config.local.json"
            path.write_text(json.dumps({
                "watch": {"enabled": True, "translation": {"api_key": server.DPAPI_SECRET_MARKER, "enabled": True}},
                "blog_rss": {"server_key": server.DPAPI_SECRET_MARKER},
            }), encoding="utf-8")
            error = server.TokenStoreError("无法解密")
            with patch.object(server, "LOCAL_CONFIG_PATH", path), patch.object(server.TokenVault, "load", side_effect=error):
                loaded = server.load_local_config()
                self.assertEqual((loaded["watch"]["translation"]["api_key"], loaded["blog_rss"]["server_key"]), ("", ""))
                self.assertTrue(server.lost_key())
                settings = server.WatchSettings.load(path)
                self.assertTrue(settings.enabled)
                self.assertFalse(settings.translation.enabled or settings.translation.require_translation)

    def test_an_update_is_told_once_with_the_version_before(self):
        with tempfile.TemporaryDirectory() as name, patch.object(server, "ROOT", Path(name)):
            self.assertEqual(server.version_news()["before"], "", "a new installation")
            path = Path(name) / "state" / "version.json"
            path.write_text('{"version": "1.2.3"}', encoding="utf-8")
            with patch.object(server, "MENDED", ["设置"]):
                news = server.version_news()
                self.assertEqual((news["version"], news["before"]), (server.APP_VERSION, "1.2.3"))
                self.assertEqual(server.version_news(), news, "until it has been read")
                self.assertEqual((news["mended"], news["lost_key"]), (["设置"], False))
                server.version_news(seen=True)
                self.assertEqual(server.version_news()["mended"], [])
            self.assertEqual(server.version_news()["before"], "")
            path.unlink()
            with patch.object(server, "in_use", return_value=True), patch.object(server, "APP_VERSION", "9.9"):
                self.assertEqual(server.version_news()["before"], "1.15.0", "it noted nothing yet")

    def test_token_maintenance_status_and_actions_use_safe_endpoints(self):
        safe_status = {
            "running": True,
            "settings": {"enabled": False, "refresh_before_minutes": 15},
            "browser": "Microsoft Edge",
            "services": {
                "nogizaka": {
                    "state": "setup_required",
                    "token_expires_at": "2099-01-01T00:00:00Z",
                }
            },
        }
        with patch.object(server, "token_maintenance_status", return_value=safe_status):
            response, payload = self.request_json("/api/token-maintenance/status")
        self.assertEqual(response.status, 200)
        self.assertEqual(payload, safe_status)
        self.assertNotIn("token", json.dumps(payload).lower().replace("token_expires_at", ""))

        with patch.object(
            server, "save_token_maintenance_config", return_value=safe_status
        ) as saved:
            response, payload = self.request_json(
                "/api/token-maintenance/config",
                method="POST",
                data={
                    "enabled": True,
                    "refresh_before_minutes": 20,
                    "services": {"nogizaka": {"enabled": True}},
                },
            )
        self.assertEqual(response.status, 200)
        self.assertEqual(payload, safe_status)
        self.assertEqual(saved.call_args.kwargs["refresh_before_minutes"], 20)

        with patch.object(
            server, "request_token_maintenance", return_value=safe_status
        ) as requested:
            refresh_response, _ = self.request_json(
                "/api/token-maintenance/refresh",
                method="POST",
                data={"service_id": "nogizaka"},
            )
            login_response, _ = self.request_json(
                "/api/token-maintenance/login",
                method="POST",
                data={"service_id": "hinatazaka"},
            )
        self.assertEqual(refresh_response.status, 202)
        self.assertEqual(login_response.status, 202)
        self.assertEqual(
            requested.call_args_list[0].kwargs,
            {"visible_login": False},
        )
        self.assertEqual(
            requested.call_args_list[1].kwargs,
            {"visible_login": True},
        )

    def test_telegram_sync_endpoint_uses_visible_group(self):
        group = {
            "id": 56,
            "organization_id": 1,
            "name": "中西 アルノ",
            "state": "open",
            "priority": 1,
        }
        server.SESSION.connect("message-token", [group])
        expected = {
            "sent_count": 1,
            "failed_count": 0,
            "api_calls": 1,
            "failures": [],
        }
        with patch.object(
            server,
            "sync_telegram_messages",
            return_value=expected,
        ) as synced:
            response, payload = self.request_json(
                "/api/telegram/sync",
                method="POST",
                data={
                    "bot_token": "test-token",
                    "chat_ids": ["@nogizaka_test", "123"],
                    "group_id": 56,
                    "protect_content": True,
                    "messages": [{"id": 165128, "type": "picture"}],
                },
            )

        self.assertEqual(response.status, 200)
        self.assertEqual(payload, expected)
        self.assertEqual(synced.call_args.kwargs["member_name"], "中西 アルノ")
        self.assertTrue(synced.call_args.kwargs["protect_content"])
        self.assertEqual(
            synced.call_args.kwargs["chat_id"],
            ["@nogizaka_test", "123"],
        )

    def test_blog_status_and_manual_studio_endpoints(self):
        safe_status = {
            "running": True,
            "settings": {
                "enabled": True,
                "translation": {"api_key_configured": True},
            },
            "entries": [],
            "store": {"total": 0},
        }

        class FakeBlogManager:
            @staticmethod
            def status():
                return safe_status

        with patch.object(server, "get_blog_manager", return_value=FakeBlogManager()):
            response, payload = self.request_json("/api/blog/status")
        self.assertEqual(response.status, 200)
        self.assertEqual(payload, safe_status)
        self.assertNotIn("api_key", payload["settings"]["translation"])

        feed = {"feed": {"title": "乃木坂46"}, "entries": [{"id": "blog-1"}]}
        with patch.object(server, "fetch_blog_feed", return_value=feed) as fetched:
            response, payload = self.request_json(
                "/api/blog/fetch-rss",
                method="POST",
                data={"url": "https://rss.example.test/feed", "limit": 3},
            )
        self.assertEqual(response.status, 200)
        self.assertEqual(payload, feed)
        fetched.assert_called_once_with("https://rss.example.test/feed", 3, own_server=True)

        request = Request(self.base_url + "/blog-studio/", method="GET")
        with urlopen(request, timeout=5) as response:
            page = response.read().decode("utf-8")
        self.assertEqual(response.status, 200)
        self.assertIn("<title>博客长图</title>", page)

    def test_blog_pictures_read_from_the_own_server_without_showing_its_key(self):
        own = {"blog_rss": {"server": "https://rss.example.test/hub", "server_key": "secret"}}
        with patch.object(server, "load_local_config", return_value=own), patch.object(
            server, "fetch_blog_feed", return_value={"feed": {}, "entries": []}
        ) as fetched:
            _, health = self.request_json("/api/blog/health")
            for url in (health["defaultFeed"] + "/55389", "https://other.example.test/nogizaka46/blog"):
                self.request_json("/api/blog/fetch-rss", method="POST", data={"url": url, "limit": 1})
        self.assertEqual(health["defaultFeed"], "https://rss.example.test/hub/nogizaka46/blog")
        self.assertNotIn("secret", json.dumps(health))
        self.assertEqual([call.args[0] for call in fetched.call_args_list], [
            "https://rss.example.test/hub/nogizaka46/blog/55389?key=secret",
            "https://other.example.test/nogizaka46/blog",
        ])

    def test_no_telegram_means_no_notice_and_no_error(self):
        with patch.object(server, "load_local_config", return_value={}), patch.object(
            server, "send_telegram_text"
        ) as sent:
            server.watcher_notification("x")
            server.watcher_token_expiry_warning_notification("x")
        sent.assert_not_called()

    def test_blog_manual_translation_never_returns_api_key(self):
        translated = [
            {"id": "blog-1", "member": "井上和", "titleZh": "标题", "bodyZh": "正文"}
        ]

        class FakeTranslator:
            def __init__(self, settings):
                self.settings = settings

            def translate_entries(self, entries, *_args):
                return translated

        with patch.object(server, "BlogTranslator", FakeTranslator):
            body = json.dumps(
                {
                    "provider": "openai",
                    "model": "test-model",
                    "entries": [{"id": "blog-1", "title": "原文", "contentText": "正文"}],
                }
            ).encode("utf-8")
            request = Request(
                self.base_url + "/api/blog/translate",
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Provider-Api-Key": "private-key",
                },
                method="POST",
            )
            with urlopen(request, timeout=5) as response:
                payload = json.loads(response.read())
        self.assertEqual([{name: post[name] for name in translated[0]} for post in payload["posts"]], translated)
        self.assertTrue(all(post["rows"] for post in payload["posts"]))
        self.assertNotIn("private-key", json.dumps(payload))

    def test_blog_credentials_endpoints_return_status_only(self):
        status = {
            "configured": True,
            "provider": "openai",
            "model": "gpt-5.4-mini",
            "source": "blog",
            "source_label": "Blog 工作台专用 Key",
        }
        with patch.object(server, "blog_translation_config_status", return_value=status):
            response, payload = self.request_json("/api/blog/credentials")
        self.assertEqual(response.status, 200)
        self.assertEqual(payload, status)
        self.assertNotIn("api_key", json.dumps(payload))

        with patch.object(server, "save_blog_translation_config", return_value=status) as saved:
            response, payload = self.request_json(
                "/api/blog/credentials",
                method="POST",
                data={"provider": "openai", "api_key": "private-key", "model": "test-model"},
            )
        self.assertEqual(response.status, 200)
        self.assertEqual(payload, status)
        self.assertNotIn("private-key", json.dumps(payload))
        saved.assert_called_once_with(
            provider="openai",
            api_key="private-key",
            model="test-model",
        )

    def test_blog_manual_png_upload_and_send_endpoints(self):
        batch_id = "blog-manual-test-123456"
        png = b"\x89PNG\r\n\x1a\nmock-png"
        with tempfile.TemporaryDirectory() as directory, patch.object(server, "ROOT", Path(directory)):
            request = Request(
                self.base_url
                + f"/api/blog/manual-upload?batch_id={batch_id}&index=1&total=1",
                data=png,
                headers={"Content-Type": "image/png"},
                method="POST",
            )
            with urlopen(request, timeout=5) as response:
                payload = json.loads(response.read())
            uploaded = (
                Path(directory)
                / "state"
                / "blog-manual-uploads"
                / batch_id
                / "page-001.png"
            )
            self.assertEqual(response.status, 200)
            self.assertTrue(payload["uploaded"])
            self.assertEqual(uploaded.read_bytes(), png)

        expected = {
            "sent": True,
            "targets": ["@example_channel"],
            "target_count": 1,
            "page_count": 1,
            "api_calls": 2,
        }
        with patch.object(server, "send_manual_blog_entry", return_value=expected) as sent:
            response, payload = self.request_json(
                "/api/blog/manual-send",
                method="POST",
                data={"batch_id": batch_id, "page_count": 1},
            )
        self.assertEqual(response.status, 200)
        self.assertEqual(payload, expected)
        sent.assert_called_once()

    def test_blog_manual_png_download_endpoint(self):
        batch_id = "blog-download-test-123456"
        png = b"\x89PNG\r\n\x1a\nmock-png"
        with tempfile.TemporaryDirectory() as directory, patch.object(server, "ROOT", Path(directory)):
            upload = Request(
                self.base_url
                + f"/api/blog/manual-upload?batch_id={batch_id}&index=1&total=1",
                data=png,
                headers={"Content-Type": "image/png"},
                method="POST",
            )
            with urlopen(upload, timeout=5) as response:
                self.assertEqual(response.status, 200)

            download = (
                self.base_url
                + f"/api/blog/manual-download?batch_id={batch_id}&index=1"
                + "&filename=%E6%B5%8B%E8%AF%95%E5%8D%9A%E5%AE%A2.png"
            )
            with urlopen(download, timeout=5) as response:
                payload = response.read()
                disposition = response.headers["Content-Disposition"]

        self.assertEqual(payload, png)
        self.assertIn("attachment", disposition)
        self.assertIn("filename*=UTF-8''", disposition)


class FrontendAudioRenderingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = (Path(server.__file__).resolve().parent / "ui" / "tools.js").read_text(
            encoding="utf-8"
        )

    def test_voice_messages_use_audio_card(self):
        self.assertIn('new Set(["audio", "voice", "sound"])', self.script)
        self.assertIn('type = "audio";', self.script)
        self.assertIn("appendAudioPlayer(bubble, msg);", self.script)

    def test_canvas_does_not_load_audio_as_an_image(self):
        self.assertIn(
            'if (msg.type === "text" || msg.type === "audio")',
            self.script,
        )
        self.assertIn('} else if (msg.type === "audio") {', self.script)
        self.assertIn("const AUDIO_HEIGHT = 127;", self.script)

    def test_message_png_uses_local_attachment_download(self):
        self.assertIn("function exportCanvasToBlob()", self.script)
        self.assertIn("/api/blog/manual-upload?batch_id=", self.script)
        self.assertIn("/api/blog/manual-download?batch_id=", self.script)


if __name__ == "__main__":
    unittest.main()
