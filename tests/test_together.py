import base64
import unittest
from datetime import date, timedelta

import server
from nogizaka_downloader import DownloadError
from together import together


def on(since, today):
    return together(since, date.fromisoformat(today))


class TogetherTests(unittest.TestCase):
    def test_the_first_day_is_day_one(self):
        whole = on("2026-12-24", "2026-12-24")
        self.assertEqual(whole["days"], 1)
        self.assertEqual((whole["next"]["words"], whole["next"]["in_days"], whole["next"]["share"]), ("第 100 天", 99, 0))
        self.assertIsNone(on("2026-12-25", "2026-12-24"))

    def test_a_day_worth_a_word_is_that_day_and_then_makes_room_for_the_next(self):
        self.assertEqual(on("2026-01-01", "2026-04-10")["next"], {
            "day": "2026-04-10", "words": "第 100 天", "in_days": 0, "share": 1.0})
        self.assertEqual(on("2026-01-01", "2026-04-11")["next"]["words"], "第 200 天")
        self.assertEqual(on("2026-01-01", "2026-04-11")["next"]["in_days"], 99)

    def test_years_and_round_numbers_take_turns(self):
        words, day = [], date(2020, 1, 1)
        while day < date(2024, 12, 31):
            found = together("2020-01-01", day)["next"]
            words.append(found["words"])
            day = date.fromisoformat(found["day"]) + timedelta(days=1)
        self.assertEqual(words[:9], [
            "第 100 天", "第 200 天", "第 300 天", "1 周年", "第 500 天", "2 周年", "第 1,000 天", "3 周年", "4 周年"])

    def test_the_29th_of_february_has_a_year_every_year(self):
        self.assertEqual(on("2024-02-29", "2025-02-28")["next"]["words"], "1 周年")
        self.assertEqual(on("2024-02-29", "2028-02-29")["next"]["words"], "4 周年")

    def test_the_share_grows_from_one_to_the_next(self):
        shares = [together("2024-03-05", date(2025, 3, 6) + timedelta(days=n))["next"]["share"] for n in range(134)]
        self.assertEqual(shares, sorted(shares))
        self.assertTrue(0 < shares[0] < 0.05 and shares[-1] == 1)

    def test_the_chosen_day_counts_before_the_first_message(self):
        member = {"name": "佐倉 ひより", "chosen_day": "", "first_day": "2024-03-05"}
        self.assertEqual(server.together_with(member)["since"], "2024-03-05")
        self.assertEqual(server.together_with(member | {"chosen_day": "2023-01-01"})["since"], "2023-01-01")
        self.assertIsNone(server.together_with(member | {"first_day": ""}))
        self.assertIsNone(server.together_with(member | {"name": "日向坂46"}))


class DrawnPictureTests(unittest.TestCase):
    def test_only_a_whole_picture_is_taken(self):
        letters = base64.b64encode(b"picture").decode()
        self.assertEqual(server.drawn_picture(f"data:image/jpeg;base64,{letters}"), b"picture")
        for broken in ("", letters, f"data:text/html;base64,{letters}", f"data:image/jpeg;base64,{letters[:-1]}", None, {}):
            with self.assertRaises(DownloadError):
                server.drawn_picture(broken)


if __name__ == "__main__":
    unittest.main()
