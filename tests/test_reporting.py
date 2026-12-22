import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import server
from reporting import (
    CHINA_STANDARD_TIME,
    DailyReportStore,
    format_daily_report,
    latest_completed_report_period,
    public_report_settings,
    report_period_key,
)


class DailyReportStoreTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "operational-stats.sqlite3"
        self.store = DailyReportStore(self.path)

    def tearDown(self):
        self.directory.cleanup()

    def test_missing_config_does_not_schedule_daily_report(self):
        self.assertFalse(public_report_settings({})["enabled"])

    def test_noon_periods_cover_complete_twenty_four_hours(self):
        before_noon = datetime(
            2026, 7, 17, 11, 59, tzinfo=CHINA_STANDARD_TIME
        )
        at_noon = datetime(2026, 7, 17, 12, 0, tzinfo=CHINA_STANDARD_TIME)

        self.assertEqual(report_period_key(before_noon), "2026-07-17")
        self.assertEqual(report_period_key(at_noon), "2026-07-18")
        self.assertEqual(
            latest_completed_report_period(before_noon), "2026-07-16"
        )
        self.assertEqual(latest_completed_report_period(at_noon), "2026-07-17")

    def test_member_counts_are_idempotent_and_survive_restart(self):
        event_time = datetime(2026, 7, 17, 3, 0, tzinfo=timezone.utc)
        photo = {"id": 1001, "type": "photo"}
        video = {"id": 1002, "type": "video"}

        self.assertTrue(
            self.store.record_message(
                "nogizaka", 56, "成员A", photo, created_at=event_time
            )
        )
        self.assertFalse(
            self.store.record_message(
                "nogizaka", 56, "成员A", photo, created_at=event_time
            )
        )
        self.store.record_message(
            "nogizaka", 56, "成员A", video, created_at=event_time
        )
        self.store.record_failure(
            "nogizaka", 56, "成员A", 1003, created_at=event_time
        )
        self.store.record_duplicate(
            "nogizaka", 56, "成员A", 1001, created_at=event_time
        )

        reopened = DailyReportStore(self.path)
        summary = reopened.summary("2026-07-17")

        self.assertEqual(len(summary["members"]), 1)
        member = summary["members"][0]
        self.assertEqual(member["photo"], 1)
        self.assertEqual(member["video"], 1)
        self.assertEqual(member["sent"], 2)
        self.assertEqual(member["failed"], 1)
        self.assertEqual(member["duplicate"], 1)

    def test_report_claim_prevents_duplicate_and_uncertain_resend(self):
        first = self.store.claim_report("2026-07-17", now=1000)
        self.assertEqual(first.state, "acquired")
        self.assertTrue(
            self.store.mark_sent("2026-07-17", first.lease_token, now=1001)
        )
        self.assertEqual(
            self.store.claim_report("2026-07-17", now=2000).state, "sent"
        )

        uncertain = self.store.claim_report("2026-07-18", now=3000)
        self.store.mark_uncertain(
            "2026-07-18", uncertain.lease_token, "read timed out"
        )
        self.assertEqual(
            self.store.claim_report("2026-07-18", now=4000).state,
            "uncertain",
        )

    def test_definite_failure_uses_persistent_backoff(self):
        claim = self.store.claim_report("2026-07-17", now=1000)
        self.assertTrue(
            self.store.mark_failed(
                "2026-07-17", claim.lease_token, "offline", now=1001
            )
        )
        self.assertEqual(
            self.store.claim_report("2026-07-17", now=1050).state, "waiting"
        )
        retry = self.store.claim_report("2026-07-17", now=1061)
        self.assertEqual(retry.state, "acquired")
        self.assertEqual(retry.attempts, 2)

    def test_exhausted_backoff_stops_automatic_resend(self):
        now = 1000.0
        for expected_attempt in range(1, 6):
            claim = self.store.claim_report("2026-07-17", now=now)
            self.assertEqual(claim.state, "acquired")
            self.assertEqual(claim.attempts, expected_attempt)
            self.store.mark_failed(
                "2026-07-17", claim.lease_token, "offline", now=now + 1
            )
            now += 100000

        exhausted = self.store.claim_report("2026-07-17", now=now)
        self.assertEqual(exhausted.state, "failed")
        self.assertEqual(exhausted.attempts, 5)
        self.assertEqual(
            self.store.claim_report("2026-07-17", now=now + 100000).state, "failed"
        )

    def test_manual_resend_can_restart_an_exhausted_report(self):
        now = 1000.0
        for _ in range(5):
            claim = self.store.claim_report("2026-07-17", now=now)
            self.store.mark_failed(
                "2026-07-17", claim.lease_token, "offline", now=now + 1
            )
            now += 100000
        self.assertEqual(self.store.claim_report("2026-07-17", now=now).state, "failed")

        manual = self.store.claim_report("2026-07-17", now=now, manual=True)
        self.assertEqual(manual.state, "acquired")
        self.assertTrue(
            self.store.mark_sent("2026-07-17", manual.lease_token, now=now + 1)
        )
        self.assertEqual(
            self.store.claim_report("2026-07-17", now=now + 2, manual=True).state,
            "sent",
        )

    def test_report_text_contains_each_requested_metric(self):
        summary = {
            "period_key": "2026-07-17",
            "members": [
                {
                    "service_id": "nogizaka",
                    "member_name": "成员A",
                    "text": 2,
                    "photo": 3,
                    "video": 4,
                    "sent": 9,
                    "failed": 1,
                    "duplicate": 5,
                }
            ],
            "totals": {
                "text": 2,
                "photo": 3,
                "video": 4,
                "sent": 9,
                "failed": 1,
                "duplicate": 5,
            },
        }
        text = format_daily_report(
            summary, {"running": True, "last_cycle_finished": "2026-07-17T03:59:00Z"}
        )

        self.assertIn("成员A", text)
        self.assertIn("文字：2", text)
        self.assertIn("图片：3", text)
        self.assertIn("视频：4", text)
        self.assertIn("失败：1", text)
        self.assertIn("跳过重复：5", text)


class TelegramRoutingConfigTests(unittest.TestCase):
    def test_routing_is_persisted_without_exposing_bot_token(self):
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.local.json"
            config_path.write_text(
                json.dumps(
                    {
                        "telegram": {
                            "bot_token": "123456789:" + "A" * 30,
                            "targets": [{"chat_id": "@old_group"}],
                        },
                        "watch": {},
                    }
                ),
                encoding="utf-8",
            )
            report_store = DailyReportStore(Path(directory) / "stats.sqlite3")
            with (
                patch.object(server, "LOCAL_CONFIG_PATH", config_path),
                patch.object(server, "DAILY_REPORT_STORE", report_store),
                patch.object(server, "WATCHER", None),
                patch.object(
                    server,
                    "get_background_watcher",
                    return_value=Mock(
                        daily_report_status=Mock(return_value=report_store.status())
                    ),
                ),
            ):
                result = server.save_telegram_routing(
                    ["@example_channel"],
                    ["100000001"],
                    ["100000001"],
                    ["100000001"],
                    True,
                    True,
                )

            saved = json.loads(config_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["telegram"]["targets"][0]["chat_id"], "@example_channel")
            self.assertEqual(saved["telegram"]["notification_targets"], ["100000001"])
            self.assertEqual(saved["telegram"]["report_targets"], ["100000001"])
            self.assertEqual(saved["watch"]["daily_report"]["hour"], 12)
            self.assertNotIn("bot_token", result)
            self.assertNotIn("123456789", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
