"""Saving into a folder of the user's own, and the copies of new photos in it."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import photo_folder
from history import History
from nogizaka_downloader import DownloadError
from photo_folder import PhotoFolder, place_for


class Home(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.usual, self.own = self.home / "Pictures" / "sakamichimsg", self.home / "网盘"
        self.own.mkdir()
        change = patch.object(photo_folder, "usual_folder", return_value=self.usual)
        change.start()
        self.addCleanup(change.stop)
        self.state, self.downloads = self.home / "state", self.home / "downloads"
        self.state.mkdir()
        self.photos = self.again()

    def again(self):
        return PhotoFolder(self.state, self.downloads)

    def photo(self, number, moment="2026-12-24T12:05:00Z", *, group=5, name="佐倉 ひより", kind="jpg", data=b"photo"):
        root = self.downloads / "nogizaka" / f"group-{group}"
        for part in ("media", "metadata"):
            (root / part).mkdir(parents=True, exist_ok=True)
        (root / "group.json").write_text(json.dumps({"id": group, "name": name}), encoding="utf-8")
        if moment:
            (root / "metadata" / f"{number}.json").write_text(json.dumps({"id": number, "published_at": moment}))
        path = root / "media" / f"{number}_file.{kind}"
        path.write_bytes(data)
        os.utime(root / "media", ns=(number, time.time_ns()))
        return path

    def copies(self, folder=None):
        folder = folder or self.own
        return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file())


class SavingTests(Home):
    def test_the_user_is_asked_until_told_otherwise(self):
        self.assertIsNone(place_for(self.state, "a.jpg"))
        self.photos.change({"folder": str(self.own)})
        self.assertIsNone(place_for(self.state, "a.jpg"))
        self.photos.change({"ask": False})
        self.assertEqual(place_for(self.state, "a.jpg"), self.own / "a.jpg")

    def test_nothing_is_replaced(self):
        self.photos.change({"folder": str(self.own), "ask": False})
        for expected in ("a.jpg", "a (2).jpg", "a (3).jpg"):
            place = place_for(self.state, "a.jpg")
            self.assertEqual(place.name, expected)
            place.write_bytes(b"x")

    def test_other_files_still_ask(self):
        self.photos.change({"folder": str(self.own), "ask": False})
        for name in ("sakamichimsg-backup.zip", "plugin.zip", "日程.ics"):
            self.assertIsNone(place_for(self.state, name), name)

    def test_a_folder_that_is_gone_asks(self):
        self.photos.change({"folder": str(self.own), "ask": False})
        self.own.rmdir()
        self.assertIsNone(place_for(self.state, "a.jpg"))
        self.assertFalse(self.own.exists())

    def test_without_a_choice_it_is_a_folder_among_the_pictures(self):
        self.photos.change({"ask": False})
        self.assertEqual(place_for(self.state, "a.jpg"), self.usual / "a.jpg")
        self.assertTrue(self.usual.is_dir())

    def test_what_is_not_there_cannot_be_chosen(self):
        with self.assertRaises(DownloadError):
            self.photos.change({"folder": str(self.home / "nowhere")})

    def test_damaged_settings_count_as_none(self):
        for damaged in ("", "[]", '{"ask": "no", "folder": 3}'):
            (self.state / "photo-folder.json").write_text(damaged)
            self.assertEqual(self.photos.settings, photo_folder.SETTINGS)


class CopyTests(Home):
    def switch_on(self, **more):
        self.photos.change({"folder": str(self.own), "auto": True} | more)

    def test_new_ones_are_sorted_by_member_and_named_by_the_time_in_japan(self):
        self.photo(1)
        self.switch_on()
        self.assertEqual(self.photos.collect(), 0)
        self.photo(2, "2026-12-24T16:30:00Z")
        self.photo(3, "2026-12-24T03:00:00Z", group=6, name="橘 あおい", kind="mp4")
        self.photo(4, "2026-12-24T03:00:00Z", kind="m4a")
        self.assertEqual(self.photos.collect(), 2)
        self.assertEqual(self.copies(), ["佐倉 ひより/2026-12-25 01.30.jpg", "橘 あおい/2026-12-24 12.00.mp4"])
        copy = self.own / "佐倉 ひより/2026-12-25 01.30.jpg"
        self.assertEqual(copy.stat().st_mtime, 1798129800)

    def test_all_that_is_here_can_come_along(self):
        for number in (1, 2, 3):
            self.photo(number, data=b"photo %d" % number)
        status = self.photos.status(measure=True)
        self.assertEqual((status["waiting"], status["size"]), (3, 21))
        self.switch_on(all=True)
        self.photos.collect()
        self.assertEqual(self.copies(), [
            "佐倉 ひより/2026-12-24 21.05 (2).jpg", "佐倉 ひより/2026-12-24 21.05 (3).jpg", "佐倉 ひより/2026-12-24 21.05.jpg",
        ])
        self.assertEqual(self.photos.status(measure=True)["waiting"], 0)

    def test_what_was_thrown_away_stays_away(self):
        self.switch_on()
        self.photo(1)
        self.photos.collect()
        (self.own / self.copies()[0]).unlink()
        self.photo(2, "2026-12-25T00:00:00Z")
        self.again().collect()
        self.assertEqual(self.copies(), ["佐倉 ひより/2026-12-25 09.00.jpg"])

    def test_the_copy_is_the_users_own(self):
        original = self.photo(1)
        self.switch_on(all=True)
        self.photos.collect()
        (self.own / self.copies()[0]).write_bytes(b"drawn on")
        self.assertEqual(original.read_bytes(), b"photo")

    def test_a_message_that_only_the_compressed_months_have(self):
        self.photo(7, None)
        History(self.downloads / "nogizaka/group-5").add([{"id": 7, "type": "picture", "published_at": "2025-01-02T03:04:00Z"}])
        self.switch_on(all=True)
        self.photos.collect()
        self.assertEqual(self.copies(), ["佐倉 ひより/2025-01-02 12.04.jpg"])

    def test_one_that_is_still_being_written_waits(self):
        path = self.photo(8, None)
        self.switch_on(all=True)
        self.photos.collect()
        self.assertEqual(self.copies(), [])
        (path.parent.parent / "metadata/8.json").write_text('{"id": 8, "published_at": "2026-12-24T12:05:00Z"}')
        self.photos.collect()
        self.assertEqual(self.copies(), ["佐倉 ひより/2026-12-24 21.05.jpg"])

    def test_a_disk_that_is_not_connected_is_made_up_for(self):
        self.switch_on()
        self.own.rmdir()
        self.photo(1)
        with self.assertRaisesRegex(DownloadError, "找不到"):
            self.photos.collect()
        self.assertFalse(self.own.exists(), "nothing is created on another disk")
        self.own.mkdir()
        self.assertEqual(self.photos.collect(), 1)

    def test_the_thread_tells_what_is_wrong(self):
        self.switch_on()
        self.own.rmdir()
        self.photo(1)
        with patch.object(photo_folder, "FIRST_LOOK", 0.01), patch.object(photo_folder, "NEXT_LOOK", 0.01):
            self.photos.start()
            self.addCleanup(self.photos.stop)
            self.until(lambda: self.photos.status()["trouble"])
            self.own.mkdir()
            self.until(lambda: self.copies())
            self.until(lambda: not self.photos.status()["trouble"])

    def until(self, reached):
        end = time.monotonic() + 10
        while not reached():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.01)


if __name__ == "__main__":
    unittest.main()
