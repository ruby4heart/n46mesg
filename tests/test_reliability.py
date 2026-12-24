import json
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import server
from nogizaka_downloader import DownloadError
from watcher import (
    BackgroundWatcher,
    FailureQueue,
    ServiceSettings,
    TranslationSettings,
    WatchSettings,
)


UTC = timezone.utc


class TelegramDeliveryLedgerReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.path = self.root / "telegram-deliveries.sqlite3"
        self.ledger = server.TelegramDeliveryLedger(self.path)
        self.identity = ("nogizaka", 56, 1001, "@nogizaka_test")

    def tearDown(self):
        self.directory.cleanup()

    def test_claim_transitions_acquired_in_flight_and_delivered(self):
        acquired = self.ledger.claim(*self.identity)
        in_flight = self.ledger.claim(*self.identity)

        self.assertEqual(acquired.state, "acquired")
        self.assertTrue(acquired.lease_token)
        self.assertGreater(acquired.expires_at, time.time())
        self.assertEqual(in_flight.state, "in_flight")
        self.assertFalse(in_flight.lease_token)
        self.assertTrue(
            self.ledger.mark_delivered(*self.identity, acquired.lease_token)
        )
        self.assertEqual(self.ledger.claim(*self.identity).state, "delivered")

    def test_old_lease_cannot_release_replacement_claim(self):
        first = self.ledger.claim(*self.identity)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                "UPDATE claims SET claimed_at = ?",
                (time.time() - self.ledger.CLAIM_TTL_SECONDS - 1,),
            )

        replacement = self.ledger.claim(*self.identity)
        self.assertEqual(replacement.state, "acquired")
        self.assertNotEqual(first.lease_token, replacement.lease_token)

        self.ledger.release(*self.identity, first.lease_token)

        still_owned = self.ledger.claim(*self.identity)
        self.assertEqual(still_owned.state, "in_flight")
        self.assertTrue(
            self.ledger.mark_delivered(*self.identity, replacement.lease_token)
        )

    def test_expired_claim_does_not_block_forgetting_delivery(self):
        claim = self.ledger.claim(*self.identity)
        self.assertTrue(self.ledger.mark_delivered(*self.identity, claim.lease_token))
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                """
                INSERT INTO claims
                (service_id, group_id, message_id, chat_id, claimed_at, lease_token)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    *self.identity,
                    time.time() - self.ledger.CLAIM_TTL_SECONDS - 1,
                    "stale-lease",
                ),
            )

        self.assertTrue(self.ledger.forget(*self.identity))
        self.assertEqual(self.ledger.claim(*self.identity).state, "acquired")

    def test_migration_marker_prevents_reseed_after_forget(self):
        watch_state = self.root / "watch-state.json"
        watch_state.write_text(
            json.dumps(
                {
                    "version": 1,
                    "services": {
                        "nogizaka": {
                            "groups": {
                                "56": {
                                    "cursor": "2026-07-17T00:00:00Z",
                                    "delivered_ids": [1001],
                                }
                            }
                        }
                    },
                    "notices": {},
                }
            ),
            encoding="utf-8",
        )

        self.assertEqual(
            self.ledger.seed_from_watch_state(watch_state, ["@nogizaka_test"]),
            1,
        )
        self.assertTrue(self.ledger.forget(*self.identity))
        self.assertEqual(
            self.ledger.seed_from_watch_state(watch_state, ["@nogizaka_test"]),
            0,
        )
        claim = self.ledger.claim(*self.identity)
        self.assertEqual(claim.state, "acquired")

    def test_usernames_are_canonicalized_case_insensitively(self):
        self.assertEqual(
            server.normalize_telegram_chat_id("@Nogizaka_Test"),
            "@nogizaka_test",
        )
        self.assertEqual(
            server.normalize_telegram_chat_ids(
                ["@Nogizaka_Test", "@nogizaka_test", "100000001"]
            ),
            ["@nogizaka_test", "100000001"],
        )

    def test_uncertain_delivery_requires_explicit_resolution(self):
        claim = self.ledger.claim(*self.identity)
        self.ledger.record_uncertain(
            *self.identity,
            claim.lease_token,
            "request timed out after upload",
        )

        uncertain = self.ledger.claim(*self.identity)
        self.assertEqual(uncertain.state, "uncertain")
        record = self.ledger.list()[0]
        self.assertEqual(record["status"], "uncertain")
        self.assertIn("timed out", record["error"])

        self.assertTrue(self.ledger.assume_delivered(*self.identity))
        self.assertEqual(self.ledger.claim(*self.identity).state, "delivered")

        second_identity = ("nogizaka", 56, 1002, "@nogizaka_test")
        second_claim = self.ledger.claim(*second_identity)
        self.ledger.record_uncertain(
            *second_identity,
            second_claim.lease_token,
            "connection reset",
        )
        self.assertTrue(self.ledger.allow_uncertain_retry(*second_identity))
        self.assertEqual(self.ledger.claim(*second_identity).state, "acquired")

    def test_stale_lease_cannot_replace_confirmed_delivery_with_uncertain(self):
        stale = self.ledger.claim(*self.identity)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                "UPDATE claims SET claimed_at = ?",
                (time.time() - self.ledger.CLAIM_TTL_SECONDS - 1,),
            )
        replacement = self.ledger.claim(*self.identity)
        self.assertTrue(
            self.ledger.mark_delivered(*self.identity, replacement.lease_token)
        )

        self.ledger.record_uncertain(
            *self.identity,
            stale.lease_token,
            "late timeout from stale sender",
        )

        self.assertEqual(self.ledger.claim(*self.identity).state, "delivered")
        self.assertEqual(self.ledger.list()[0]["status"], "delivered")

    def test_sync_persists_uncertain_result_and_never_blindly_resends(self):
        with patch.object(
            server,
            "TELEGRAM_DELIVERY_LEDGER",
            self.ledger,
        ):
            with patch.object(
                server,
                "send_telegram_message",
                side_effect=server.TelegramDeliveryUncertainError("read timed out"),
            ):
                first = server.sync_telegram_messages(
                    "123456789:" + "A" * 30,
                    "@nogizaka_test",
                    56,
                    "测试成员",
                    [{"id": 1001, "type": "text", "text": "test"}],
                    True,
                )

            with patch.object(server, "send_telegram_message") as resend:
                second = server.sync_telegram_messages(
                    "123456789:" + "A" * 30,
                    "@NOGIZAKA_TEST",
                    56,
                    "测试成员",
                    [{"id": 1001, "type": "text", "text": "test"}],
                    True,
                )

        self.assertEqual(first["uncertain_count"], 1)
        self.assertEqual(self.ledger.claim(*self.identity).state, "uncertain")
        resend.assert_not_called()
        self.assertEqual(second["uncertain_count"], 1)
        self.assertEqual(second["delivery_count"], 0)

    def test_watcher_partial_failure_retries_only_original_failed_target(self):
        config_path = self.root / "config.local.json"

        def write_targets(targets):
            config_path.write_text(
                json.dumps(
                    {
                        "telegram": {
                            "bot_token": "123456789:" + "A" * 30,
                            "targets": [{"chat_id": target} for target in targets],
                            "protect_content": True,
                        }
                    }
                ),
                encoding="utf-8",
            )

        write_targets(["@success_target", "100000001"])
        message = {"id": 1001, "type": "text", "text": "test"}
        group = {"id": 56, "name": "测试成员"}
        with (
            patch.object(server, "ROOT", self.root),
            patch.object(server, "LOCAL_CONFIG_PATH", config_path),
            patch.object(server, "TELEGRAM_DELIVERY_LEDGER", self.ledger),
            patch.object(
                server,
                "send_telegram_message",
                side_effect=[1, DownloadError("private bot blocked")],
            ) as first_send,
        ):
            with self.assertRaises(DownloadError):
                server.watcher_delivery("nogizaka", group, message)

            self.assertEqual(
                [call.kwargs["chat_id"] for call in first_send.call_args_list],
                ["@success_target", "100000001"],
            )
            self.assertEqual(message["_telegram_retry_targets"], ["100000001"])

            # Configuration drift must not redirect an old queued message to a new target.
            write_targets(["@new_target"])
            with patch.object(server, "send_telegram_message", return_value=1) as retry:
                server.watcher_delivery("nogizaka", group, message)

        retry.assert_called_once()
        self.assertEqual(retry.call_args.kwargs["chat_id"], "100000001")
        self.assertNotIn("_telegram_retry_targets", message)


class FailureQueueReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "watch-failures.sqlite3"
        self.queue = FailureQueue(self.path)
        self.group = {"id": 56, "name": "测试成员"}
        self.message = {
            "id": 1001,
            "group_id": 56,
            "type": "text",
            "text": "失敗するメッセージ",
            "published_at": "2026-07-17T01:00:00Z",
            "updated_at": "2026-07-17T01:00:00Z",
        }

    def tearDown(self):
        self.directory.cleanup()

    def test_record_claim_and_backoff_are_lease_protected(self):
        failure_id = self.queue.record(
            "nogizaka",
            self.group,
            self.message,
            "translation",
            "temporary failure",
            now=1_000,
        )
        first = self.queue.get(failure_id)
        self.assertEqual(first["attempts"], 1)
        self.assertEqual(first["status"], "pending")
        self.assertEqual(first["next_retry_at"], 1_060)
        self.assertEqual(self.queue.claim_due(now=1_059), [])

        claimed = self.queue.claim_due(now=1_060)
        self.assertEqual(len(claimed), 1)
        lease = claimed[0]["lease_token"]
        self.assertTrue(lease)
        self.assertEqual(self.queue.claim_due(now=1_060), [])
        self.assertFalse(
            self.queue.fail_claim(
                failure_id,
                "not-the-owner",
                "translation",
                "still failing",
                now=1_060,
            )
        )
        self.assertEqual(self.queue.get(failure_id)["status"], "retrying")

        self.assertTrue(
            self.queue.fail_claim(
                failure_id,
                lease,
                "translation",
                "still failing",
                now=1_060,
            )
        )
        second = self.queue.get(failure_id)
        self.assertEqual(second["attempts"], 2)
        self.assertEqual(second["status"], "pending")
        self.assertEqual(second["next_retry_at"], 1_360)

        claimed_again = self.queue.claim_due(now=1_360)[0]
        self.assertTrue(
            self.queue.fail_claim(
                failure_id,
                claimed_again["lease_token"],
                "translation",
                "permanent failure",
                now=1_360,
            )
        )
        exhausted = self.queue.get(failure_id)
        self.assertEqual(exhausted["attempts"], 3)
        self.assertEqual(exhausted["status"], "failed")
        self.assertIsNone(exhausted["next_retry_at"])

    def test_record_does_not_overwrite_an_active_retry_lease(self):
        failure_id = self.queue.record(
            "nogizaka",
            self.group,
            self.message,
            "archive",
            "first error",
            now=1_000,
        )
        claimed = self.queue.claim_due(now=1_060)[0]

        same_id = self.queue.record(
            "nogizaka",
            self.group,
            self.message,
            "telegram",
            "racing writer",
            uncertain=True,
            now=1_061,
        )

        current = self.queue.get(failure_id)
        self.assertEqual(same_id, failure_id)
        self.assertEqual(current["status"], "retrying")
        self.assertEqual(current["stage"], "archive")
        self.assertEqual(current["lease_token"], claimed["lease_token"])
        self.assertEqual(current["attempts"], 1)

    def test_stale_non_telegram_retry_gets_new_lease(self):
        failure_id = self.queue.record(
            "nogizaka",
            self.group,
            self.message,
            "archive",
            "disk busy",
            now=1_000,
        )
        first = self.queue.claim_due(now=1_060)[0]
        replacement = self.queue.claim_due(now=first["lease_expires_at"] + 1)[0]

        self.assertNotEqual(first["lease_token"], replacement["lease_token"])
        self.assertFalse(
            self.queue.resolve_claim(failure_id, first["lease_token"])
        )
        self.assertEqual(self.queue.get(failure_id)["status"], "retrying")
        self.assertTrue(
            self.queue.resolve_claim(failure_id, replacement["lease_token"])
        )

    def test_stale_telegram_retry_becomes_uncertain_without_reclaim(self):
        failure_id = self.queue.record(
            "nogizaka",
            self.group,
            self.message,
            "telegram",
            "sending",
            now=1_000,
        )
        first = self.queue.claim_due(now=1_060)[0]

        reclaimed = self.queue.claim_due(now=first["lease_expires_at"] + 1)

        self.assertEqual(reclaimed, [])
        current = self.queue.get(failure_id)
        self.assertEqual(current["status"], "uncertain")
        self.assertIsNone(current["next_retry_at"])
        self.assertEqual(current["lease_token"], "")
        self.assertIsNone(current["lease_expires_at"])

    def test_telegram_queue_defers_while_telegram_sending_is_disabled(self):
        root = self.path.parent
        watcher = BackgroundWatcher(
            root=root,
            token_vault=_MemoryVault(),
            delivery=lambda *_: self.fail("disabled Telegram must not deliver"),
            notification=lambda _: None,
            client_factory=lambda _: self.fail("deferred retry must not call API"),
        )
        failure_id = watcher.failures.record(
            "nogizaka",
            self.group,
            self.message,
            "telegram",
            "target temporarily unavailable",
            telegram_required=True,
            download_media_required=False,
            telegram_targets=["@original_target"],
            now=0,
        )
        settings = WatchSettings(
            enabled=True,
            poll_interval_seconds=30,
            initial_lookback_hours=24,
            subscription_mode="all_paid_active",
            download_media=False,
            send_telegram=False,
            translation=TranslationSettings(
                enabled=False,
                provider="deepseek",
                api_key="",
                model="deepseek-v4-pro",
                require_translation=False,
            ),
            services={
                "nogizaka": ServiceSettings(True, ()),
                "hinatazaka": ServiceSettings(False, ()),
            },
        )

        before = time.time()
        watcher._retry_due_failures(settings)

        deferred = watcher.failures.get(failure_id)
        self.assertEqual(deferred["status"], "pending")
        self.assertEqual(deferred["stage"], "telegram")
        self.assertEqual(deferred["attempts"], 1)
        self.assertGreaterEqual(deferred["next_retry_at"], before + 299)
        self.assertIsNone(deferred["resolved_at"])
        self.assertFalse((root / "state" / "watch-state.json").exists())


class _MemoryVault:
    def load(self, service_id):
        return "test-token" if service_id == "nogizaka" else ""

    def services(self):
        return ["nogizaka"]


class _TwoMessageClient:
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
                    "id": message_id,
                    "group_id": 56,
                    "member_id": 56,
                    "type": "text",
                    "text": f"message-{message_id}",
                    "published_at": "2026-07-17T01:00:00Z",
                    "updated_at": "2026-07-17T01:00:00Z",
                }
                for message_id in (1001, 1002)
            ],
        }


class PoisonMessageIsolationTests(unittest.TestCase):
    def test_failed_message_is_queued_without_blocking_later_message_or_cursor(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            delivered = []

            def delivery(service_id, group, message):
                if message["id"] == 1001:
                    raise DownloadError("Telegram target unavailable")
                delivered.append(message["id"])

            watcher = BackgroundWatcher(
                root=root,
                token_vault=_MemoryVault(),
                delivery=delivery,
                notification=lambda _: None,
                client_factory=_TwoMessageClient,
                translator_factory=lambda _: None,
            )
            settings = WatchSettings(
                enabled=True,
                poll_interval_seconds=30,
                initial_lookback_hours=24,
                subscription_mode="all_paid_active",
                download_media=False,
                send_telegram=True,
                translation=TranslationSettings(
                    enabled=False,
                    provider="deepseek",
                    api_key="",
                    model="deepseek-v4-pro",
                    require_translation=False,
                ),
                services={
                    "nogizaka": ServiceSettings(True, ()),
                    "hinatazaka": ServiceSettings(False, ()),
                },
            )

            watcher.run_once(settings)

            self.assertEqual(delivered, [1002])
            failures = watcher.list_failures()
            self.assertEqual(failures["counts"]["active"], 1)
            self.assertEqual(failures["items"][0]["message_id"], 1001)
            self.assertEqual(failures["items"][0]["stage"], "telegram")
            state = json.loads(
                (root / "state" / "watch-state.json").read_text(encoding="utf-8")
            )
            group_state = state["services"]["nogizaka"]["groups"]["56"]
            self.assertEqual(group_state["delivered_ids"], [1002])
            self.assertGreater(
                datetime.fromisoformat(group_state["cursor"].replace("Z", "+00:00")),
                datetime(2026, 7, 17, 1, 0, tzinfo=UTC),
            )


class ManagementApiRouteTests(unittest.TestCase):
    def setUp(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.httpd.server_port}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)

    def request_json(self, path, method="GET", data=None):
        body = None if data is None else json.dumps(data).encode("utf-8")
        headers = {"Content-Type": "application/json"} if body is not None else {}
        request = Request(
            self.base_url + path,
            data=body,
            headers=headers,
            method=method,
        )
        with urlopen(request, timeout=5) as response:
            payload = response.read()
            return response.status, json.loads(payload) if payload else None

    def test_failure_list_retry_and_dismiss_routes(self):
        expected_list = {
            "items": [{"id": 7, "status": "failed"}],
            "counts": {"active": 1},
        }
        retried = {"items": [{"id": 7, "status": "pending"}]}
        dismissed = {"items": [{"id": 7, "status": "dismissed"}]}
        with patch.object(server, "get_background_watcher") as get_watcher:
            watcher = get_watcher.return_value
            watcher.list_failures.return_value = expected_list
            watcher.retry_failure.return_value = retried
            watcher.dismiss_failure.return_value = dismissed

            status, listed = self.request_json("/api/watch/failures?limit=25")
            retry_status, retry_result = self.request_json(
                "/api/watch/failures/retry", "POST", {"id": 7}
            )
            dismiss_status, dismiss_result = self.request_json(
                "/api/watch/failures/dismiss", "POST", {"id": 7}
            )

        self.assertEqual(status, 200)
        self.assertEqual(listed, expected_list)
        watcher.list_failures.assert_called_once_with(25)
        self.assertEqual(retry_status, 200)
        self.assertEqual(retry_result, retried)
        watcher.retry_failure.assert_called_once_with(7)
        self.assertEqual(dismiss_status, 200)
        self.assertEqual(dismiss_result, dismissed)
        watcher.dismiss_failure.assert_called_once_with(7)

    def test_delivery_list_and_forget_routes(self):
        listed = {
            "items": [
                {
                    "service_id": "nogizaka",
                    "group_id": 56,
                    "message_id": 1001,
                    "chat_id": "@nogizaka_test",
                }
            ],
            "count": 1,
        }
        with (
            patch.object(server, "telegram_delivery_records", return_value=listed) as records,
            patch.object(
                server,
                "forget_telegram_delivery",
                return_value={"removed": True},
            ) as forget,
            patch.object(
                server,
                "assume_telegram_delivery",
                return_value={"assumed_delivered": True},
            ) as assume,
        ):
            status, result = self.request_json("/api/telegram/deliveries?limit=15")
            forget_status, forget_result = self.request_json(
                "/api/telegram/deliveries/forget",
                "POST",
                {
                    "service_id": "nogizaka",
                    "group_id": 56,
                    "message_id": 1001,
                    "chat_id": "@Nogizaka_Test",
                },
            )
            assume_status, assume_result = self.request_json(
                "/api/telegram/deliveries/assume",
                "POST",
                {
                    "service_id": "nogizaka",
                    "group_id": 56,
                    "message_id": 1001,
                    "chat_id": "@Nogizaka_Test",
                },
            )

        self.assertEqual(status, 200)
        self.assertEqual(result, listed)
        records.assert_called_once_with(15)
        self.assertEqual(forget_status, 200)
        self.assertEqual(forget_result, {"removed": True})
        forget.assert_called_once_with(
            service_id="nogizaka",
            group_id=56,
            message_id=1001,
            chat_id="@Nogizaka_Test",
        )
        self.assertEqual(assume_status, 200)
        self.assertEqual(assume_result, {"assumed_delivered": True})
        assume.assert_called_once_with(
            service_id="nogizaka",
            group_id=56,
            message_id=1001,
            chat_id="@Nogizaka_Test",
        )

    def test_uncertain_failure_retry_requires_explicit_force(self):
        record = {
            "id": 7,
            "service_id": "nogizaka",
            "group_id": 56,
            "message_id": 1001,
            "status": "uncertain",
            "payload_json": json.dumps(
                {
                    "group": {"id": 56},
                    "message": {"id": 1001},
                    "telegram_targets": ["@nogizaka_test"],
                }
            ),
        }
        with tempfile.TemporaryDirectory() as directory:
            ledger = server.TelegramDeliveryLedger(
                Path(directory) / "telegram-deliveries.sqlite3"
            )
            identity = ("nogizaka", 56, 1001, "@nogizaka_test")
            claim = ledger.claim(*identity)
            ledger.record_uncertain(
                *identity,
                claim.lease_token,
                "request timed out",
            )
            with (
                patch.object(server, "get_background_watcher") as get_watcher,
                patch.object(server, "TELEGRAM_DELIVERY_LEDGER", ledger),
            ):
                watcher = get_watcher.return_value
                watcher.failures.get.return_value = record
                watcher.retry_failure.return_value = {
                    "items": [{"id": 7, "status": "pending"}]
                }

                with self.assertRaises(HTTPError) as rejected:
                    self.request_json(
                        "/api/watch/failures/retry",
                        "POST",
                        {"id": 7},
                    )
                self.assertEqual(rejected.exception.code, 400)
                rejected.exception.close()
                self.assertEqual(ledger.claim(*identity).state, "uncertain")

                status, result = self.request_json(
                    "/api/watch/failures/retry",
                    "POST",
                    {"id": 7, "force": True},
                )

            self.assertEqual(ledger.claim(*identity).state, "acquired")

        self.assertEqual(status, 200)
        self.assertEqual(result["uncertain_records_cleared"], 1)
        watcher.retry_failure.assert_called_once_with(7)


if __name__ == "__main__":
    unittest.main()
