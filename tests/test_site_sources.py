import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mentioned_dates import find_dates
from nogizaka_downloader import DownloadError
from reminders import Reminders, due_text
from site_sources import article_key, feed_address, member_number, news_category, source_of, split_server, utc_moment, without_key


class SourceTests(unittest.TestCase):
    def test_the_blogs_of_one_member(self):
        self.assertEqual(member_number("nogizaka", "川﨑 桜"), "55400")
        self.assertEqual(member_number("hinatazaka", "坂井新奈"), "41")
        self.assertEqual(member_number("hinatazaka", "川﨑 桜"), "")
        self.assertEqual(
            feed_address("https://rss.example.test/", "k", "hinatazaka:blog", "41"),
            "https://rss.example.test/hinatazaka46/blog/41?key=k",
        )

    def test_a_server_is_understood_in_every_way_it_is_written(self):
        for text in (
            "https://rss.example.test",
            " rss.example.test/ ",
            "https://rss.example.test/nogizaka46/blog",
            "https://rss.example.test/hinatazaka46/news?limit=5",
        ):
            self.assertEqual(split_server(text), ("https://rss.example.test", ""), text)
        self.assertEqual(split_server("http://10.0.0.2:1200/rss/?key=a"), ("http://10.0.0.2:1200/rss", "a"))
        self.assertEqual(without_key("https://x.test/a?key=1&limit=2"), "https://x.test/a?limit=2")

    def test_an_article_is_the_same_wherever_it_was_read(self):
        address = "https://www.nogizaka46.com/s/n46/diary/detail/102345?ima=1&cd=MEMBER"
        self.assertEqual(article_key(address, "x"), article_key("", "http://nogizaka46.com/s/n46/diary/detail/102345"))
        self.assertEqual(article_key("https://www.nogizaka46.com/s/n46/diary/MEMBER", "post-1"), "post-1")
        self.assertEqual(source_of("https://rss.test/hinatazaka46/news"), "hinatazaka:news")

    def test_dates_of_feeds(self):
        self.assertEqual(utc_moment("Wed, 22 Jul 2026 12:00:00 +0900"), "2026-07-22T03:00:00Z")
        self.assertEqual(utc_moment("2026-07-22T12:00:00+09:00"), "2026-07-22T03:00:00Z")
        self.assertEqual(utc_moment("someday"), "")

    def test_categories_of_the_news(self):
        for title, category in {
            "【テレビ】12/24(水)「FNS歌謡祭」出演": "media",
            "「真夏の全国ツアー2026」グッズ販売のお知らせ": "goods",
            "41stシングル発売記念 ミート＆グリート開催決定": "live",
            "41stシングル 収録内容公開": "release",
            "年末年始の営業について": "other",
        }.items():
            self.assertEqual(news_category(title), category, title)
        self.assertEqual(news_category("ライブのお知らせ", "Media"), "media")
        self.assertEqual(news_category("のぎモバステーション配信スタート！ライブを振り返り", "mobile"), "other")
        self.assertEqual(news_category("CMに井上和が出演！", "tieup"), "media")
        self.assertEqual(news_category("12月31日 TBS「CDTVライブ！ライブ！」に出演決定！"), "media")
        self.assertEqual(news_category("第10次応募受付決定！", "meetandgreet"), "live")


class DateTests(unittest.TestCase):
    def dates(self, text, published="2025-12-18"):
        return [
            (item["day"], item["time"], item["deadline"]) for item in find_dates(text, published)
        ]

    def test_a_period_ends_with_a_deadline(self):
        self.assertEqual(
            self.dates("受付期間：12月20日(土)12:00〜12月25日(木)23:59"),
            [("2025-12-20", "12:00", False), ("2025-12-25", "23:59", True)],
        )
        self.assertEqual(
            self.dates("1月30日(金)〜2日(月) 展示"), [("2026-01-30", "", False), ("2026-02-02", "", False)]
        )
        self.assertEqual(self.dates("応募締切：１月１６日（金）必着"), [("2026-01-16", "", True)])

    def test_the_weekday_tells_the_year(self):
        self.assertEqual(self.dates("3月7日(土)・8日(日)"), [("2026-03-07", "", False), ("2026-03-08", "", False)])
        self.assertEqual(self.dates("3月7日(日)"), [("2027-03-07", "", False)])

    def test_the_hours_of_the_night(self):
        self.assertEqual(self.dates("12/24(水) 25:00〜26:58"), [("2025-12-25", "01:00", False)])
        self.assertEqual(self.dates("1月12日(月・祝)よる10時〜"), [("2026-01-12", "22:00", False)])
        self.assertEqual(self.dates("1月20日(火)深夜1時15分"), [("2026-01-21", "01:15", False)])
        self.assertEqual(self.dates("12月31日(水) 24時まで"), [("2026-01-01", "00:00", True)])

    def test_only_what_one_can_miss_is_a_deadline(self):
        self.assertEqual(
            self.dates("放送日時：12月21日(日)〜12月24日(水)24:15〜24:25"),
            [("2025-12-21", "", False), ("2025-12-25", "00:15", False)],
        )
        self.assertEqual(
            self.dates("1月15日(木)から2月7日(土)まで開催"), [("2026-01-15", "", False), ("2026-02-07", "", True)]
        )
        self.assertEqual(
            self.dates("4月4日(土)～5日(日)のフェス"), [("2026-04-04", "", False), ("2026-04-05", "", False)]
        )
        self.assertEqual(
            self.dates("1月1日(木)～4日(日)の期間中に応募"), [("2026-01-01", "", False), ("2026-01-04", "", True)]
        )

    def test_a_heading_belongs_to_a_date_that_is_only_planned(self):
        found = find_dates("■先行受付\n12月20日(土)13:00予定", "2025-12-18")
        self.assertEqual(found[0]["text"], "先行受付 12月20日(土)13:00予定")

    def test_a_wrong_day_of_the_week(self):
        # 31 December 2026 is a Thursday; the site wrote Wednesday.
        self.assertEqual(self.dates("12月31日(水)23:45～TBS", "2026-12-21"), [("2026-12-31", "23:45", False)])
        self.assertEqual(self.dates("昨年12月31日(水)の放送", "2026-12-21"), [])

    def test_noon(self):
        self.assertEqual(self.dates("本日12月20日(土)正午より"), [("2025-12-20", "12:00", False)])

    def test_a_concert_begins_after_the_doors_open(self):
        self.assertEqual(
            self.dates("3月7日(土) 開場16:30 / 開演18:00\n3月8日(日)【昼】開場 12時 開演 13時半"),
            [("2026-03-07", "18:00", False), ("2026-03-08", "13:30", False)],
        )

    def test_other_numbers_and_past_days_are_left_out(self):
        self.assertEqual(self.dates("1/2の確率 03-1234-5678 第2-3弾 2月30日 12月1日(月)発売"), [])
        self.assertEqual(find_dates("12月25日", "no date"), [])

    def test_the_title_does_not_repeat_a_date_of_the_text(self):
        found = find_dates("【テレビ】12月25日(木)「祭典」出演\n\n12月25日(木) 19:00 放送", "2025-12-18")
        self.assertEqual([(item["time"], item["text"]) for item in found], [("19:00", "12月25日(木) 19:00 放送")])
        found = find_dates("【ラジオ】ゲスト出演\n12/24(水) 21:00〜", "2025-12-18")
        self.assertEqual(found[0]["text"], "【ラジオ】ゲスト出演 12/24(水) 21:00〜")

    def test_the_heading_says_what_a_bare_date_is(self):
        found = find_dates("■チケット当落発表\n1月10日(土) 15:00", "2025-12-18")
        self.assertEqual(found[0]["text"], "チケット当落発表 1月10日(土) 15:00")


class ReminderTests(unittest.TestCase):
    ARTICLE = {"entry_id": "a", "service": "nogizaka", "title": "タイトル", "title_zh": ""}

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.now = datetime(2025, 12, 25, 12, tzinfo=timezone.utc).timestamp()
        self.reminders = Reminders(Path(directory.name) / "reminders.json", clock=lambda: self.now)
        self.shown = []
        self.addCleanup(self.reminders.stop)

    def add(self, hours, time="23:59"):
        at = datetime.fromtimestamp(self.now, timezone.utc) + timedelta(hours=hours)
        return self.reminders.add(self.ARTICLE, "2025-12-26", time, "締切", at.isoformat())

    def test_a_reminder_is_shown_once(self):
        self.reminders.start = lambda: None
        self.reminders.show = lambda item: self.shown.append(item["id"]) or True
        self.add(2)
        self.add(1, "12:00")
        self.add(2)  # the same again
        self.assertEqual(self.reminders.show_due(), 3600)
        self.now += 3600
        self.assertEqual(self.reminders.show_due(), 3600)
        self.now += 40 * 3600  # the computer was off for too long
        self.assertIsNone(self.reminders.show_due())
        self.assertEqual(self.shown, ["a|2025-12-26|12:00"])

    def test_it_waits_until_somebody_can_show_it(self):
        self.reminders.start = lambda: None
        reminder = self.add(1)
        self.now += 7200
        self.assertEqual(self.reminders.show_due(), 60)
        self.assertEqual(self.reminders.list(), [reminder])
        self.assertEqual(due_text(reminder), "12月26日 23:59（日本时间）")

    def test_only_the_future_can_be_reminded_of(self):
        with self.assertRaises(DownloadError):
            self.add(-1)

    def test_the_thread_ends_with_the_last_reminder(self):
        self.reminders.show = lambda item: True
        reminder = self.add(1)
        thread = self.reminders.thread
        self.assertTrue(thread.is_alive())
        self.reminders.remove(reminder["id"])
        thread.join(5)
        self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
