import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from answering.basics import highlights, plain_name, same_days
from app_paths import RESOURCE_ROOT
from memories import Favorites, footprint, latest_at_night, longest_streak, moods, spread


class NameTests(unittest.TestCase):
    def test_a_chinese_keyboard_finds_japanese_names(self):
        for typed, name in (
            ("斋藤", "齋藤 飛鳥"), ("飞鸟", "齋藤 飛鳥"), ("远藤", "遠藤 さくら"), ("贺喜", "賀喜 遥香"),
            ("樱", "川﨑 桜"), ("川崎", "川﨑 桜"), ("泽", "久保 沢"), ("sakura", "Endo Sakura"),
        ):
            self.assertIn(plain_name(typed), plain_name(name))

    def test_every_entry_changes_one_character_for_good(self):
        table = json.loads((RESOURCE_ROOT / "ui" / "kanji.json").read_text(encoding="utf-8"))
        for original, simplified in table.items():
            self.assertEqual((len(original), len(simplified)), (1, 1))
            self.assertNotIn(simplified, table)


class FavoritesTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "favorites.json"

    def test_the_latest_mark_comes_first_and_survives_a_restart(self):
        favorites = Favorites(self.path)
        for number in (3, 9, 5):
            favorites.set(f"nogizaka:1:{number}", True)
        favorites.set("nogizaka:1:3", True)  # already there, keeps its place
        favorites.set("nogizaka:1:9", False)
        again = Favorites(self.path)
        self.assertEqual(again.newest_first(), [("nogizaka", 1, 5), ("nogizaka", 1, 3)])
        self.assertIn("nogizaka:1:5", again)
        self.assertNotIn("nogizaka:1:9", again)

    def test_a_damaged_file_is_set_aside(self):
        self.path.write_text('{"nogizaka:1:1": ', encoding="utf-8")
        favorites = Favorites(self.path)
        self.assertEqual(favorites.newest_first(), [])
        favorites.set("nogizaka:1:2", True)
        self.assertEqual(Favorites(self.path).newest_first(), [("nogizaka", 1, 2)])
        self.assertEqual(self.path.with_suffix(".damaged").read_text(encoding="utf-8"), '{"nogizaka:1:1": ')


class SameDayTests(unittest.TestCase):
    def test_every_earlier_year_the_latest_first(self):
        known = ["2023-05-26", "2025-05-26", "2025-05-27", "2026-04-26", "2026-05-26"]
        self.assertEqual(
            same_days("2026-05-26", known), [("1 年前的今天", "2025-05-26"), ("3 年前的今天", "2023-05-26")]
        )

    def test_a_leap_day_is_remembered_every_year(self):
        known = ["2024-02-28", "2024-02-29"]
        self.assertEqual([day for _, day in same_days("2026-02-28", known)], ["2024-02-29", "2024-02-28"])
        self.assertEqual([day for _, day in same_days("2028-02-28", known)], ["2024-02-28"])
        self.assertEqual([day for _, day in same_days("2028-02-29", known)], ["2024-02-29"])

    def test_somebody_new_looks_back_a_few_months(self):
        known = ["2025-12-31", "2025-11-30", "2025-09-30"]
        self.assertEqual(
            same_days("2026-03-30", known), [("半年前的今天", "2025-09-30")]
        )
        self.assertEqual(same_days("2026-01-31", known), [("1 个月前的今天", "2025-12-31")])
        self.assertEqual(same_days("2025-12-31", known), [])  # there is no 31 November


class HighlightTests(unittest.TestCase):
    def message(self, number, group=1, day="2025-05-26", kind="text", favorite=False, text=""):
        return {"id": number, "group_id": group, "day": day, "type": kind, "favorite": favorite, "text": text}

    def test_favourites_first_then_different_days_and_members(self):
        messages = [
            self.message(1, kind="photo", text="a long text"), self.message(2, kind="photo"),
            self.message(3, group=2), self.message(4, day="2024-05-26"), self.message(5, favorite=True),
        ]
        self.assertEqual([item["id"] for item in highlights(messages, 3)], [5, 4, 3])
        self.assertEqual([item["id"] for item in highlights(messages[:2], 3)], [1, 2])


class FootprintTests(unittest.TestCase):
    def test_emoji_are_counted_as_people_see_them(self):
        self.assertEqual(
            moods("☀️と☀、👍🏻👨‍👩‍👧 ❤️‍🔥 🇯🇵 → ■ ※ 100% ©"),
            ["☀️", "☀️", "👍🏻", "👨‍👩‍👧", "❤‍🔥", "🇯🇵"],
        )

    def test_streak_crosses_months(self):
        days = ["2025-01-05", "2025-01-30", "2025-01-31", "2025-02-01", "2025-03-01"]
        self.assertEqual(
            longest_streak(days), {"days": 3, "first": "2025-01-30", "last": "2025-02-01"}
        )
        self.assertEqual(longest_streak([])["days"], 0)

    def messages(self):
        return [
            # Half past midnight in Japan, still the day before in UTC.
            ({"id": 1, "published_at": "2024-12-31T15:30:00Z", "text": "あけ おめ🎍"}, "text", 1),
            ({"id": 2, "published_at": "2025-01-01T03:00:00Z", "text": None}, "photo", 1),
            ({"id": 3, "published_at": "2024-12-31T14:59:00Z", "text": "🎍"}, "audio", 2),
            ({"id": 4, "text": "没有时间"}, "text", 2),
        ]

    def test_adds_up_in_japanese_time(self):
        result = footprint(self.messages())
        self.assertEqual((result["total"], result["years"]), (3, ["2025", "2024"]))
        self.assertEqual(result["days"], {"2024-12-31": 1, "2025-01-01": 2})
        self.assertEqual({hour: count for hour, count in enumerate(result["hours"]) if count}, {0: 1, 12: 1, 23: 1})
        self.assertEqual(result["busiest"], {"day": "2025-01-01", "count": 2})
        self.assertEqual(result["emoji"], [{"text": "🎍", "count": 2}])
        self.assertEqual(result["letters"], 6)
        self.assertEqual(result["groups"][0], {"group_id": 1, "count": 2})

    def test_one_year(self):
        result = footprint(self.messages(), "2024")
        self.assertEqual((result["total"], result["kinds"]["audio"], result["first"]), (1, 1, "2024-12-31"))
        self.assertEqual(result["years"], ["2025", "2024"])

    def test_nothing_yet(self):
        result = footprint([])
        self.assertEqual((result["total"], result["busiest"], result["first"]), (0, None, ""))

    def test_other_ways_to_write_a_moment(self):
        message = {"id": 1, "published_at": "2025-01-01T00:30:00+09:00"}
        result = footprint([(message, "text", 1)])
        self.assertEqual((result["first"], result["hours"][0]), ("2025-01-01", 1))
        self.assertTrue(datetime.fromisoformat(message["published_at"]))

    def test_the_latest_message_of_a_night(self):
        def at(clock):
            return {"id": int(clock.replace(":", "")), "published_at": f"2025-01-01T{clock}:00+09:00"}

        self.assertEqual(latest_at_night([at("23:50"), at("03:20"), at("05:10"), at("12:00")])["id"], 320)
        self.assertEqual(latest_at_night([at("05:10"), at("21:00")])["id"], 2100)
        self.assertIsNone(latest_at_night([]))

    def test_pictures_from_the_whole_year_and_favourites_first(self):
        photos = [{"id": number, "favorite": number == 7, "cached": number == 2} for number in range(20)]
        chosen = [photo["id"] for photo in spread(photos, 4)]
        self.assertEqual(chosen, [2, 7, 10, 15])
        self.assertEqual([photo["id"] for photo in spread(photos[:3], 9)], [0, 1, 2])
        self.assertEqual(spread([], 9), [])


if __name__ == "__main__":
    unittest.main()
