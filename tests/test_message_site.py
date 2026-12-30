import unittest
from datetime import date, datetime, timedelta, timezone

from history import japan_day
from message_site import follows, receives, situation, site_path
from nogizaka_downloader import format_timestamp

NOW = datetime.now(tz=timezone.utc)
TODAY = date.fromisoformat(japan_day(format_timestamp(NOW)))


def in_days(days):
    return format_timestamp(NOW + timedelta(days=days))


def member(state="active", kind="paid", end=None, **more):
    return {"id": 7, "subscription": {"type": kind, "state": state, "start_at": in_days(-90), "end_at": end, **more}}


def told(group):
    return situation(group, TODAY, lambda moment: japan_day(format_timestamp(moment)))


class SubscriptionTests(unittest.TestCase):
    def test_messages_come_until_the_last_day(self):
        self.assertTrue(receives(member()))
        self.assertTrue(receives(member("in_grace_period")))
        self.assertTrue(receives(member("cancelled", end=in_days(3))), "it was paid for until then")
        self.assertTrue(receives(member("cancelled")))
        self.assertFalse(receives(member("cancelled", end=in_days(-1))))
        for state in ("on_hold", "paused", "expired"):
            self.assertFalse(receives(member(state)), state)
        self.assertFalse(receives({"id": 7, "subscription": None}))

    def test_what_is_paid_for_in_another_way_counts_and_what_is_free_only_when_asked(self):
        self.assertTrue(receives(member(kind="trial", end=in_days(5))))
        self.assertTrue(receives(member(kind="outright_purchase")))
        self.assertFalse(receives(member(kind="free")))
        self.assertTrue(receives(member(kind="free"), also_free=True))

    def test_a_missing_payment_does_not_take_the_member_away(self):
        self.assertTrue(follows(member("on_hold")))
        self.assertFalse(follows(member("expired")))
        self.assertFalse(follows({"id": 7}))

    def test_nothing_is_said_while_it_just_goes_on(self):
        self.assertIsNone(told(member(end=in_days(3))))
        self.assertIsNone(told({"id": 7, "subscription": None}))
        self.assertIsNone(told(member("something new")))

    def test_what_has_to_be_done_something_about_is_urgent(self):
        for state, kind, urgent in (("in_grace_period", "unpaid", True), ("on_hold", "held", True), ("paused", "paused", False)):
            found = told(member(state, store="app_store"))
            self.assertEqual((found["kind"], found["urgent"], found["store"], found["until"]), (kind, urgent, "app_store", ""))

    def test_an_end_is_urgent_in_its_last_week(self):
        for days, urgent in ((20, False), (7, True), (0.001, True)):
            found = told(member("cancelled", end=in_days(days)))
            self.assertEqual((found["kind"], found["urgent"]), ("ends", urgent), days)
            self.assertEqual(found["until"], japan_day(in_days(days)))
        self.assertEqual(told(member("cancelled", end=in_days(-2)))["kind"], "over")
        self.assertEqual(told(member(kind="trial", end=in_days(2)))["kind"], "trial")
        self.assertEqual(told(member("cancelled", end="not a day"))["until"], "")


class AddressTests(unittest.TestCase):
    def test_only_pages_that_the_site_has(self):
        self.assertEqual(site_path(""), "/")
        self.assertEqual(site_path("chat", 56), "/organization/1/talk/timeline/56")
        self.assertEqual(site_path("letter", 56), "/organization/1/talk/timeline/56/letter/template")
        for page, group in (("chat", 0), ("letter", -1), ("//example.com", 56)):
            with self.assertRaises(ValueError):
                site_path(page, group)


if __name__ == "__main__":
    unittest.main()
