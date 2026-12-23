import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from history import History, day_end, day_start, japan_day, slim
from nogizaka_downloader import DownloadError


def message(message_id, moment, **values):
    return {"id": message_id, "member_id": 7, "type": "text", "text": "おはよう",
            "published_at": moment, "updated_at": moment, **values}


class DayTests(unittest.TestCase):
    def test_days_are_those_of_japan(self):
        self.assertEqual(japan_day("2024-05-01T14:59:59Z"), "2024-05-01")
        self.assertEqual(japan_day("2024-05-01T15:00:00Z"), "2024-05-02")
        self.assertEqual(japan_day("2024-12-31T15:00:00Z"), "2025-01-01")
        self.assertEqual(japan_day("2024-05-01T23:30:00+09:00"), "2024-05-01")
        self.assertEqual(japan_day(""), "")
        self.assertEqual(japan_day("nothing"), "")
        self.assertEqual((day_end("2024-05-01") - day_start("2024-05-01")).days, 1)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.history = History(Path(directory.name) / "group-1")

    def test_only_what_the_reader_shows_is_kept(self):
        kept = slim(message(
            1, "2024-05-01T00:00:00Z", type="picture", text="", state="published",
            file="https://x.test/a/b.jpg?Expires=1&Signature=abc", thumbnail="https://x.test/t.png?s=1",
        ))
        self.assertEqual(kept, {
            "id": 1, "member_id": 7, "type": "picture", "published_at": "2024-05-01T00:00:00Z",
            "updated_at": "2024-05-01T00:00:00Z", "file": ".jpg", "thumbnail": ".png",
        })
        self.assertEqual(slim(kept), kept)

    def test_one_file_for_each_month_in_japan(self):
        added = self.history.add([
            message(2, "2024-05-31T15:00:00Z"), message(1, "2024-05-31T14:00:00Z"),
            message(3, "2024-06-03T00:00:00Z"),
        ])
        self.assertEqual(added, 3)
        self.assertEqual(sorted(self.history.stamps()), ["2024-05", "2024-06"])
        self.assertEqual([item["id"] for item in self.history.read("2024-06")], [2, 3])

    def test_adding_again_changes_nothing_and_keeps_a_translation(self):
        first = message(1, "2024-05-01T00:00:00Z")
        self.history.add([first | {"translation_zh": "早上好"}])
        before = self.history.stamps()
        self.assertEqual(self.history.add([first]), 0)
        self.assertEqual(self.history.stamps(), before)
        self.assertEqual(self.history.read("2024-05")[0]["translation_zh"], "早上好")
        self.history.add([first | {"text": "こんばんは"}])
        self.assertNotIn("translation_zh", self.history.read("2024-05")[0])

    def test_unusual_line_breaks_inside_a_message(self):
        text = "一\u2028二\x85三\x0b四\r\n五"
        self.history.add([message(1, "2024-05-01T00:00:00Z", text=text)])
        self.assertEqual(self.history.read("2024-05")[0]["text"], text)

    def test_a_file_that_is_in_use_is_not_overwritten(self):
        self.history.add([message(1, "2024-05-01T00:00:00Z")])
        with patch.object(Path, "read_bytes", side_effect=PermissionError):
            self.assertEqual(self.history.read("2024-05"), [])
            with self.assertRaises(PermissionError):
                self.history.add([message(2, "2024-05-02T00:00:00Z")])
        self.assertEqual([item["id"] for item in self.history.read("2024-05")], [1])

    def test_a_damaged_month_is_set_aside_and_read_again(self):
        self.history.add([message(1, "2024-05-01T00:00:00Z")])
        self.history.save_state(cursor="2024-06-01T00:00:00Z", days=["2024-05-01"])
        path = self.history.directory / "2024-05.jsonl.gz"
        for data in (path.read_bytes()[:-12], b"nothing", b"\x1f\x8b\x08\0\0\0\0\0\0\xff\xff\xff"):
            path.write_bytes(data)
            self.assertEqual(self.history.read("2024-05"), [])
        with self.assertRaisesRegex(DownloadError, "损坏"):
            self.history.add([message(2, "2024-05-02T00:00:00Z")])
        self.assertFalse(self.history.covers("2024-05-01"))
        self.assertEqual(self.history.add([message(2, "2024-05-02T00:00:00Z")]), 1)

    def test_days_that_are_completely_here(self):
        self.assertFalse(self.history.covers("2024-05-01"))
        self.history.add_days(["2024-05-01"])
        self.assertTrue(self.history.covers("2024-05-01"))
        self.assertFalse(self.history.covers("2024-05-02"))
        self.history.save_state(cursor="2024-05-03T14:59:59Z")
        self.assertTrue(self.history.covers("2024-05-02"))
        self.assertFalse(self.history.covers("2024-05-03"))


if __name__ == "__main__":
    unittest.main()
