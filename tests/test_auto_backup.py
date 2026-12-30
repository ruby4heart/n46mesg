import json
import os
import shutil
import tempfile
import threading
import time
import unittest
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import auto_backup
import backup
from auto_backup import AutoBackup, FOLDER, HINT, PICTURES, files_in
from nogizaka_downloader import DownloadError
from tests.test_backup import GROUP, Computer, message


class AutoBackupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.old, self.new = Computer(f"{folder.name}/old"), Computer(f"{folder.name}/new")
        self.disk = Path(folder.name) / "disk"
        self.disk.mkdir()
        self.folder = self.disk / FOLDER
        self.old.put(f"{GROUP}/group.json", {"id": 5, "name": "久保 史緒里"})
        self.old.put(f"{GROUP}/media/1.jpg", b"original" * 100)
        self.old.put(f"{GROUP}/thumbs/1.webp", b"small")
        self.old.history().add([message(1), message(2)])
        self.auto = self.maker(self.old)

    def maker(self, computer):
        auto = AutoBackup(computer.root, "2.2.0")
        auto.pause = 0
        return auto

    def switch_on(self, **values):
        return self.auto.change({"folder": str(self.disk), "on": True} | values)

    def saved(self):
        return {path.relative_to(self.folder / PICTURES).as_posix() for path in (self.folder / PICTURES).rglob("*") if path.is_file()}

    def test_a_week_is_kept_and_comes_back_at_once(self):
        self.assertTrue(self.switch_on()["soon"])
        self.auto.look()
        status = self.auto.status()
        self.assertEqual((status["trouble"], status["work"], status["soon"]), ("", {}, False))
        self.assertEqual(self.saved(), {f"{GROUP}/media/1.jpg", f"{GROUP}/thumbs/1.webp"})
        [file] = files_in(self.folder)
        with zipfile.ZipFile(file) as archive:
            self.assertFalse([name for name in archive.namelist() if backup.PICTURE.fullmatch(name)])
        self.assertIn("自动备份的文件夹", (self.folder / HINT).read_text(encoding="utf-8-sig"))
        self.assertFalse(list(self.old.root.glob("state/*.tmp")) + list(self.folder.glob("*.part")))

        other = self.maker(self.new)
        for chosen in (self.disk, self.folder):  # the folder itself, or the one around it
            found = other.look_at(str(chosen))
            self.assertEqual((found["file"], found["messages"]), (file.name, 2))
        result = other.bring_back(str(self.disk), lambda path: backup.read_in(self.new.root, path))
        self.assertEqual((result["messages"], result["beside"]), (2, False))
        self.assertEqual((self.new.root / GROUP / "media/1.jpg").read_bytes(), b"original" * 100)
        self.assertEqual([item["id"] for item in self.new.history().read("2026-03")], [1, 2])
        # Once more adds nothing.
        self.assertEqual(other.bring_back(str(self.disk), lambda path: backup.read_in(self.new.root, path))["files"], 0)

    def test_one_file_alone_tells_that_the_pictures_are_beside_it(self):
        self.switch_on()
        self.auto.save()
        self.assertTrue(backup.read_in(self.new.root, files_in(self.folder)[0])["beside"])

    def test_only_new_pictures_are_copied_and_none_is_taken_away(self):
        self.switch_on()
        self.auto.save()
        (self.old.root / GROUP / "media/1.jpg").unlink()  # cleared to save space
        self.old.put(f"{GROUP}/media/2.jpg", b"second")
        face = self.old.put(f"{GROUP}/thumbs/1.webp", b"another face")
        os.utime(face, (time.time() + 60, time.time() + 60))
        self.old.put(f"{GROUP}/media/3.jpg", b"")  # nothing worth keeping
        with mock.patch.object(backup, "place", wraps=backup.place) as place:
            self.auto.save()
        self.assertEqual({call.args[0].name for call in place.call_args_list}, {"2.jpg", "1.webp"})
        self.assertEqual(self.saved(), {f"{GROUP}/media/1.jpg", f"{GROUP}/media/2.jpg", f"{GROUP}/thumbs/1.webp"})
        self.assertEqual((self.folder / PICTURES / GROUP / "thumbs/1.webp").read_bytes(), b"another face")

    def test_without_the_originals(self):
        self.switch_on(originals=False)
        self.auto.save()
        self.assertEqual(self.saved(), {f"{GROUP}/thumbs/1.webp"})
        # Wanted after all: at once, not in a week.
        self.assertTrue(self.auto.change({"originals": True})["soon"])
        self.auto.look()
        self.assertIn(f"{GROUP}/media/1.jpg", self.saved())

    def test_the_last_four_stay_and_other_files_are_left_alone(self):
        self.switch_on()
        for name in ("自动备份 2026-01-01.zip", "自动备份 2026-01-08.zip", "自动备份 2026-01-15.zip", "自动备份 2026-01-22.zip", "sakamichimsg-backup-20260101.zip", "自动备份 2026-01-01 留着.zip"):
            (self.folder / name).write_bytes(b"x")
        self.auto.save()
        self.assertEqual(len(files_in(self.folder)), 4)
        self.assertFalse((self.folder / "自动备份 2026-01-01.zip").exists())
        self.assertTrue((self.folder / "自动备份 2026-01-01 留着.zip").exists())
        self.assertTrue((self.folder / "sakamichimsg-backup-20260101.zip").exists())

    def test_a_file_that_cannot_be_read_back_replaces_nothing(self):
        self.switch_on()
        old = [self.folder / f"自动备份 2026-01-0{day}.zip" for day in range(1, 7)]
        for path in old:
            path.write_bytes(b"x")
        with mock.patch.object(backup, "is_whole", return_value=False):
            self.auto.look()
        self.assertIn("以前的备份都还在", self.auto.status()["trouble"])
        self.assertEqual(sorted(files_in(self.folder)), old)
        self.assertFalse(list(self.folder.glob("*.part")))

    def test_the_newest_one_that_is_whole_is_used(self):
        self.switch_on()
        self.auto.save()
        [good] = files_in(self.folder)
        damaged = self.folder / "自动备份 2099-01-01.zip"
        content = good.read_bytes()
        damaged.write_bytes(content[:len(content) // 2])
        self.assertEqual(self.auto.look_at(str(self.folder))["file"], good.name)
        good.unlink()
        with self.assertRaisesRegex(DownloadError, "都读不出来"):
            self.auto.look_at(str(self.folder))
        with self.assertRaisesRegex(DownloadError, "没有自动备份"):
            self.auto.look_at(str(self.old.root))

    def test_a_disk_that_is_away_is_waited_for(self):
        self.switch_on()
        self.auto.look()
        shutil.rmtree(self.disk)
        self.auto.change({"now": True})
        self.assertEqual(self.auto.look(), auto_backup.NEXT_LOOK)
        self.assertIn("接上那块硬盘后会自动补存", self.auto.status()["trouble"])
        self.assertFalse(self.disk.exists())  # nothing is made in its place
        self.assertTrue(self.auto.is_due(datetime.now(UTC)))
        self.folder.mkdir(parents=True)
        self.auto.look()
        self.assertEqual((self.auto.status()["trouble"], len(files_in(self.folder))), ("", 1))

    def test_too_little_space_is_said_before_anything_is_copied(self):
        self.switch_on()
        with mock.patch.object(auto_backup.shutil, "disk_usage", return_value=mock.Mock(free=1000)):
            self.auto.look()
        self.assertIn("空间不够", self.auto.status()["trouble"])
        self.assertFalse((self.folder / PICTURES).exists())

    def test_when_it_is_time(self):
        now = datetime.now(UTC)
        self.assertFalse(self.auto.is_due(now))
        self.switch_on()
        self.auto.save()
        self.assertFalse(self.auto.is_due(now + timedelta(days=6)))
        self.assertTrue(self.auto.is_due(now + timedelta(days=7, minutes=1)))
        self.assertTrue(self.auto.is_due(now - timedelta(days=400)))  # the clock was wrong
        self.assertFalse(self.auto.change({"on": False})["soon"])
        self.assertFalse(self.auto.is_due(now + timedelta(days=70)))
        self.assertEqual(len(files_in(self.folder)), 1)  # what is there stays

    def test_places_that_would_be_lost_with_the_data(self):
        inside = self.old.root / "downloads"
        with self.assertRaisesRegex(DownloadError, "一起丢"):
            self.auto.consider(str(inside))
        with mock.patch.object(auto_backup, "program_folder", return_value=self.disk), self.assertRaisesRegex(DownloadError, "程序自己的文件夹"):
            self.auto.consider(str(self.disk))
        with self.assertRaisesRegex(DownloadError, "找不到"):
            self.auto.change({"folder": str(self.disk / "none"), "on": True})
        with self.assertRaisesRegex(DownloadError, "先选一个"):
            self.auto.change({"on": True})
        found = self.auto.consider(str(self.disk))
        self.assertEqual((found["folder"], found["same_disk"], found["originals"]), (str(self.folder), True, 800))
        self.assertFalse(self.folder.exists())  # only looked at
        with mock.patch.dict(os.environ, {"OneDrive": str(self.disk)}):
            self.assertFalse(self.auto.consider(str(self.disk))["same_disk"])
        self.switch_on()
        self.assertEqual(self.auto.consider(str(self.folder))["folder"], str(self.folder))

    def test_another_folder_in_the_middle_starts_anew(self):
        self.switch_on()
        other = self.disk.parent / "other"
        other.mkdir()
        place = backup.place

        def change_meanwhile(*arguments, **options):
            place(*arguments, **options)
            self.auto.change({"folder": str(other)})

        with mock.patch.object(backup, "place", change_meanwhile):
            self.auto.look()
        self.assertEqual(self.auto.settings["last"], "")
        self.auto.look()
        self.assertEqual(len(files_in(other / FOLDER)), 1)
        self.assertEqual(files_in(self.folder), [])

    def test_three_weeks_without_one_are_told_once(self):
        told = []
        self.auto.tell = lambda text: told.append(text) or True
        self.switch_on()
        shutil.rmtree(self.disk)
        self.auto.look()
        self.assertEqual(told, [])
        self.auto._remember(since=(datetime.now(UTC) - timedelta(days=22)).isoformat())
        self.auto.look()
        self.auto.look()
        self.assertEqual(len(told), 1)
        self.assertIn("22 天", told[0])
        self.auto.tell = lambda text: False  # not at night: it is still to be told
        self.auto._remember(told="")
        self.auto.look()
        self.assertEqual(self.auto.settings["told"], "")

    def test_the_worker(self):
        self.auto.start()
        self.addCleanup(self.auto.stop)
        self.switch_on()
        until = time.monotonic() + 10
        while not self.auto.settings["last"] and time.monotonic() < until:
            time.sleep(0.02)
        self.assertEqual(len(files_in(self.folder)), 1)
        self.auto.stop()
        self.auto.thread.join(5)
        self.assertFalse(self.auto.thread.is_alive())

    def test_nothing_starts_while_the_data_moves(self):
        busy = threading.Event()
        self.auto.hold = lambda: busy.set() or True
        self.auto.start()
        self.addCleanup(self.auto.stop)
        self.switch_on()
        self.assertTrue(busy.wait(5))
        time.sleep(0.05)
        self.assertEqual(files_in(self.folder), [])

    def test_not_two_at_a_time(self):
        self.switch_on()
        with self.auto.at_work, self.assertRaisesRegex(DownloadError, "正在备份"):
            self.auto.bring_back(str(self.disk), lambda path: {})

    def test_damaged_settings(self):
        (self.old.root / "state" / auto_backup.SETTINGS_FILE).write_text(json.dumps({"on": "yes", "folder": 3, "last": "x"}))
        self.assertEqual((self.auto.status()["on"], self.auto.status()["folder"]), (False, ""))
        (self.old.root / "state" / auto_backup.SETTINGS_FILE).write_text("[")
        self.assertFalse(self.auto.status()["on"])

    def test_the_settings_do_not_travel(self):
        self.switch_on()
        self.auto.save()
        backup.read_in(self.new.root, files_in(self.folder)[0])
        self.assertFalse((self.new.root / "state" / auto_backup.SETTINGS_FILE).exists())


if __name__ == "__main__":
    unittest.main()
