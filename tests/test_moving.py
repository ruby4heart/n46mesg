"""The data in a folder of the user's choice, and moving it there."""

import json
import os
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import app_paths
import data_ready
import moving
import old_data
from nogizaka_downloader import DownloadError


def put(path, content="x", moment=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    if moment:
        os.utime(path, (moment, moment))
    return path


def content(root):
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*")) if path.is_file() and path.name != app_paths.PLACE_FILE
    }


class Place(unittest.TestCase):
    """A usual folder with data, and room for others beside it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.disk = Path(folder.name).resolve()
        self.usual, self.new = self.disk / "usual", self.disk / "D" / "坂道消息"
        put(self.usual / "config.local.json", '{"watch": {"enabled": true}}')
        put(self.usual / "downloads/nogizaka/group-5/metadata/1.json", '{"id": 1}')
        put(self.usual / "downloads/nogizaka/group-5/media/1.jpg", b"p" * 900)
        put(self.usual / "downloads/nogizaka/group-5/history/2026-01.jsonl.gz", b"history")
        put(self.usual / "speech/model.bin", b"m" * 500)
        put(self.usual / "state/reader.json", "{}")
        put(self.usual / "state/sakamichimsg.log", "log")
        put(self.usual / "state/webview/EBWebView/Default/Local Storage/a.ldb", "nickname")
        put(self.usual / "state/webview/EBWebView/Default/Cache/data_0", "again")
        for name, value in {
            "SAKAMICHIMSG_HOME": str(self.usual), "OneDrive": "", "OneDriveConsumer": "", "OneDriveCommercial": "",
        }.items():
            change = patch.dict(os.environ, {name: value})
            change.start()
            self.addCleanup(change.stop)
        self.spare = patch.object(moving, "SPARE", 0)
        self.spare.start()
        self.addCleanup(self.spare.stop)
        self.start_in(self.usual)

    def start_in(self, root):
        """What a new process would find."""
        change = patch.object(moving, "DATA_ROOT", root)
        change.start()
        self.addCleanup(change.stop)
        self.mover = moving.Mover(root)

    def wait(self):
        self.mover.thread.join(20)
        self.assertFalse(self.mover.thread.is_alive())

    def move(self, target):
        """All of a move, with the start that finishes it."""
        self.mover.begin(str(target))
        self.wait()
        self.assertEqual(self.mover.work["state"], "done", self.mover.work)
        self.assertTrue(moving.settle())
        self.start_in(app_paths.data_root())


class NoteTests(Place):
    def test_the_data_is_in_the_usual_folder_unless_the_note_names_another(self):
        self.assertEqual(app_paths.data_root(), self.usual)
        moving.remember(folder=str(self.new))
        self.assertEqual(app_paths.data_root(), self.new)
        for damaged in ("", "[]", '{"folder": 5}', '{"folder": "beside"}', '{"folder": null}'):
            moving.note_path().write_text(damaged)
            self.assertEqual(app_paths.data_root(), self.usual, damaged)

    def test_an_empty_note_is_not_kept(self):
        moving.remember(folder=str(self.new))
        moving.remember(folder=None)
        self.assertFalse(moving.note_path().exists())


class DestinationTests(Place):
    def where(self, chosen):
        return moving.destination(chosen, self.usual)

    def test_a_free_folder_is_used_itself(self):
        self.assertEqual(self.where(self.new), self.new)
        self.new.mkdir(parents=True)
        put(self.new / "desktop.ini")
        self.assertEqual(self.where(self.new), self.new)

    def test_a_whole_disk_gets_a_folder_even_when_it_is_empty(self):
        disk = Path(self.disk.anchor)
        with patch.object(moving, "_content", return_value=[]):
            self.assertEqual(self.where(disk), disk / "sakamichimsg")

    def test_a_folder_with_other_things_gets_one_of_its_own_inside(self):
        put(self.disk / "D" / "照片.jpg")
        self.assertEqual(self.where(self.disk / "D"), self.disk / "D" / "sakamichimsg")
        # A folder of that name with the program in it would be thrown away with the next version.
        put(self.disk / "D" / "sakamichimsg" / "sakamichimsg.exe")
        self.assertEqual(self.where(self.disk / "D"), self.disk / "D" / "sakamichimsg-data")

    def test_places_that_cannot_work_are_refused(self):
        put(self.disk / "program" / "sakamichimsg.exe")
        for place in (self.usual, self.usual / "downloads", self.disk / "program"):
            with self.subTest(place=place), self.assertRaises(DownloadError):
                self.where(place)
        with patch.object(moving, "program_folder", return_value=self.disk / "app"):
            with self.assertRaises(DownloadError):
                self.where(self.disk / "app" / "data")

    def test_the_folder_around_the_present_one_is_told_apart(self):
        inside = self.disk / "D" / "sakamichimsg"
        put(inside / "state/reader.json")
        with self.assertRaisesRegex(DownloadError, "就存在"):
            moving.destination(self.disk / "D", inside)

    def test_too_little_room_is_told_before_anything_happens(self):
        with patch.object(moving, "_shares", return_value=False), patch.object(moving, "SPARE", 10**15):
            with self.assertRaisesRegex(DownloadError, "空间不够"):
                self.mover.begin(str(self.new))
        self.assertFalse(self.new.exists())
        self.assertIsNone(self.mover.work)

    def test_a_place_that_cannot_be_written_to(self):
        with patch.object(moving.tempfile, "TemporaryFile", side_effect=PermissionError(13, "denied")), self.assertRaisesRegex(DownloadError, "不能写入"):
            self.mover.look_at(str(self.new))

    def test_looking_changes_nothing(self):
        found = self.mover.look_at(str(self.new))
        self.assertFalse(found["taken"])
        self.assertGreater(found["size"], 1400)
        self.assertFalse(self.new.parent.exists())
        self.assertFalse(moving.note_path().exists())
        for nothing in ("", "beside"):
            with self.assertRaises(DownloadError):
                self.mover.look_at(nothing)


class MoveTests(Place):
    def test_everything_is_there_afterwards_and_the_old_folder_stays(self):
        for shares in (True, False):
            with self.subTest(shares=shares), patch.object(moving, "_shares", return_value=shares):
                before = content(self.usual)
                target = self.disk / f"to-{shares}"
                self.move(target)
                self.assertEqual(app_paths.data_root(), target)
                expected = {name: data for name, data in before.items() if "Cache" not in name and "log" not in name}
                self.assertEqual(content(target), expected)
                self.assertEqual(content(self.usual), before)
                status = self.mover.status()
                self.assertTrue(status["moved"])
                self.assertEqual(status["left"]["folders"], [str(self.usual)])
                self.assertIsNone(status["unfinished"])
                self.mover.seen()
                self.assertFalse(self.mover.status()["moved"])
                moving.note_path().unlink()
                self.start_in(self.usual)

    def test_what_changes_in_the_meantime_comes_along(self):
        put(self.usual / "downloads/nogizaka/group-5/media/2.jpg", "soon gone")
        self.mover.begin(str(self.new))
        self.wait()
        self.assertEqual(moving.note()["next"], {"folder": str(self.new), "ready": True, "made": True})
        self.assertEqual(app_paths.data_root(), self.usual, "the old folder counts until the end")
        put(self.usual / "downloads/nogizaka/group-5/history/2026-01.jsonl.gz", b"longer history")
        put(self.usual / "downloads/nogizaka/group-5/metadata/3.json", '{"id": 3}')
        put(self.usual / "state/reader.json", '{"read": 1}')
        (self.usual / "downloads/nogizaka/group-5/media/2.jpg").unlink()
        self.assertTrue(moving.settle())
        self.assertEqual((self.new / "downloads/nogizaka/group-5/history/2026-01.jsonl.gz").read_bytes(), b"longer history")
        self.assertTrue((self.new / "downloads/nogizaka/group-5/metadata/3.json").is_file())
        self.assertEqual((self.new / "state/reader.json").read_text(), '{"read": 1}')
        self.assertFalse((self.new / "downloads/nogizaka/group-5/media/2.jpg").exists())
        self.assertFalse(moving.settle(), "once is enough")

    def test_a_large_file_is_copied_in_pieces(self):
        steps = []
        for second, (size, stop_after) in enumerate(((50, None), (300, None), (300, 3)), 1_700_000_000):
            stopped = threading.Event()
            put(self.usual / "speech/model.bin", os.urandom(size))
            # Written twice within one tick of the clock, the file would look as if nothing had changed.
            os.utime(self.usual / "speech/model.bin", (second, second + 0.123))
            steps.clear()

            def step(done, total):
                steps.append((done, total))
                if len(steps) == stop_after:
                    stopped.set()

            with patch.object(moving, "LARGE_FILE", 80), patch.object(moving, "_shares", return_value=False):
                moving.mirror(self.usual, self.new, ["speech"], step, stopped)
            if stop_after:
                self.assertEqual(steps[-1], (20, 300))
                self.assertFalse((self.new / "speech/model.bin.tmp").exists())
            else:
                self.assertEqual(steps[-1], (size, size))
                self.assertEqual(content(self.new), {"speech/model.bin": (self.usual / "speech/model.bin").read_bytes()})

    def test_a_disk_that_keeps_rough_times_does_not_get_everything_twice(self):
        one, two = self.disk / "one", self.disk / "two"
        for path, content_, moment in ((one, "aa", 1_766_000_001_234_567_800), (two, "bb", 1_766_000_000_000_000_000)):
            put(path, content_)
            os.utime(path, ns=(moment, moment))
        self.assertTrue(moving._alike(one.stat(), two.stat()))
        os.utime(two, ns=(1_766_000_001_111_111_100,) * 2)
        self.assertFalse(moving._alike(one.stat(), two.stat()), "written again within a second")

    def test_the_program_starts_again_when_the_large_part_is_done(self):
        started = threading.Event()
        self.mover.start_again = started.set
        with patch.object(moving.threading, "Timer", lambda _seconds, run: threading.Thread(target=run)):
            self.mover.begin(str(self.new))
            self.wait()
            self.assertTrue(started.wait(5))
        self.assertTrue(self.mover.work["again"])

    def test_a_problem_leaves_everything_as_it_was(self):
        def broken(source, target, *, share):
            raise OSError(28, "No space left on device")

        with patch.object(moving.backup, "place", broken):
            self.mover.begin(str(self.new))
            self.wait()
        self.assertEqual(self.mover.work["state"], "failed")
        self.assertIn("空间", self.mover.work["error"])
        self.assertFalse(moving.settle())
        self.assertEqual(app_paths.data_root(), self.usual)
        self.assertEqual(self.mover.status()["unfinished"], str(self.new))
        self.move(self.new)  # and it can be tried again
        self.assertEqual(app_paths.data_root(), self.new)

    def test_a_problem_at_the_end_leaves_everything_as_it_was(self):
        self.mover.begin(str(self.new))
        self.wait()
        with patch.object(moving, "PROFILE_PATIENCE", 0.1), patch.object(
            moving.backup, "place", side_effect=PermissionError(13, "denied", "a/reader.json")
        ):
            self.assertFalse(moving.settle())
        self.assertEqual(app_paths.data_root(), self.usual)
        self.assertIn("reader.json", self.mover.status()["trouble"])
        self.assertFalse(moving.settle(), "not again at every start")

    def test_the_user_can_stop_it(self):
        begun, go_on = threading.Event(), threading.Event()
        place = moving.backup.place

        def slow(*args, **options):
            begun.set()
            go_on.wait(10)
            place(*args, **options)

        with patch.object(moving.backup, "place", slow):
            self.mover.begin(str(self.new))
            begun.wait(10)
            with self.assertRaisesRegex(DownloadError, "已经在搬"):
                self.mover.begin(str(self.disk / "other"))
            threading.Timer(0.2, go_on.set).start()
            self.mover.give_up()
        self.assertIsNone(self.mover.status()["work"])
        self.assertFalse(self.new.exists())
        self.assertFalse(moving.note_path().exists())

    def test_a_folder_the_user_made_is_still_there_after_stopping(self):
        self.new.mkdir(parents=True)
        for _ in range(2):
            begun, go_on = threading.Event(), threading.Event()
            place = moving.backup.place

            def slow(*args, **options):
                begun.set()
                go_on.wait(10)
                place(*args, **options)

            with patch.object(moving.backup, "place", slow):
                self.mover.begin(str(self.new))
                begun.wait(10)
                threading.Timer(0.1, go_on.set).start()
                self.mover.give_up()
            self.assertEqual(list(self.new.iterdir()), [])

    def test_another_choice_clears_what_the_first_one_has_copied(self):
        put(self.new / "downloads/nogizaka/group-5/media/1.jpg", "half")
        put(self.new / "holiday.jpg", "mine")
        moving.remember(next={"folder": str(self.new), "ready": False})
        self.move(self.disk / "other")
        self.assertEqual(content(self.new), {"holiday.jpg": b"mine"})

    def test_paths_inside_the_data_follow(self):
        article = self.usual / "downloads/blog/2026/7"
        page = put(article / "page-1.png")
        with closing(sqlite3.connect(self.usual / "state/blog-rss.sqlite3")) as database:
            database.execute("CREATE TABLE blog_entries (archive_directory TEXT, page_paths_json TEXT)")
            database.execute("INSERT INTO blog_entries VALUES (?, ?)", (str(article), json.dumps([str(page)])))
            database.commit()
        with closing(sqlite3.connect(self.usual / "state/qq-bot.sqlite3")) as database:
            database.execute("CREATE TABLE jobs (id INTEGER, path TEXT)")
            database.executemany("INSERT INTO jobs VALUES (?, ?)", [(1, str(page)), (2, "")])
            database.commit()
        self.move(self.new)
        there = str(self.new / "downloads/blog/2026/7")
        with closing(sqlite3.connect(self.new / "state/blog-rss.sqlite3")) as database:
            self.assertEqual(database.execute("SELECT * FROM blog_entries").fetchone(), (there, json.dumps([str(Path(there, "page-1.png"))], ensure_ascii=False)))
        with closing(sqlite3.connect(self.new / "state/qq-bot.sqlite3")) as database:
            self.assertEqual(database.execute("SELECT path FROM jobs").fetchall(), [(str(Path(there, "page-1.png")),), ("",)])


class LeftTests(Place):
    def test_the_old_copy_goes_when_the_user_says_so(self):
        put(self.usual / "notes.txt", "mine")
        self.move(self.new)
        after = content(self.new)
        self.mover.clear_left()
        self.assertEqual(content(self.usual), {"notes.txt": b"mine"})
        self.assertEqual(content(self.new), after)
        self.assertEqual(app_paths.data_root(), self.new, "the note stays")
        self.assertIsNone(self.mover.status()["left"])

    def test_and_back_to_the_usual_folder(self):
        """The copy there is older, and whatever has gone since is gone there too."""
        self.move(self.new)
        (self.new / "downloads/nogizaka/group-5/metadata/1.json").unlink()
        put(self.new / "state/reader.json", '{"read": 2}')
        found = self.mover.look_at(str(self.usual))
        self.assertFalse(found["taken"])
        self.move(self.usual)
        self.assertEqual(app_paths.data_root(), self.usual)
        self.assertTrue(self.mover.status()["is_usual"])
        self.assertEqual((self.usual / "state/reader.json").read_text(), '{"read": 2}')
        self.assertFalse((self.usual / "downloads/nogizaka/group-5/metadata/1.json").exists())
        self.assertEqual(self.mover.status()["left"]["folders"], [str(self.new)])
        self.mover.clear_left()
        self.assertFalse(self.new.exists())
        self.assertTrue((self.usual / "state/reader.json").is_file())

    def test_several_moves_leave_several_copies(self):
        self.move(self.new)
        self.move(self.disk / "E")
        self.assertEqual(self.mover.status()["left"]["folders"], [str(self.usual), str(self.new)])
        self.mover.clear_left()
        self.assertEqual(content(self.usual), {})
        self.assertFalse(self.new.exists())

    def test_what_is_in_use_is_never_cleared(self):
        moving.remember(left=[{"folder": str(self.usual), "size": 1}])
        before = content(self.usual)
        self.mover.clear_left()
        self.assertEqual(content(self.usual), before)

    def test_a_copy_is_not_offered_as_old_data(self):
        self.move(self.new)
        old = old_data.OldData(self.new, self.disk / "app", None)
        old.former = lambda: [self.usual]
        put(self.usual / "state/message-tokens.dpapi.json", '{"version": 1, "tokens": {"nogizaka": "x"}}')
        self.assertIsNotNone(old.look_at(self.usual))
        old.copies = lambda: [Path(copy["folder"]) for copy in moving.left_behind()]
        self.assertIsNone(old.look_at(self.usual))


class TakenTests(Place):
    def test_a_folder_with_data_is_used_as_it_is(self):
        put(self.new / "state/reader.json", '{"there": 1}')
        put(self.new / "downloads/nogizaka/group-9/metadata/1.json", '{"id": 1}')
        self.assertTrue(self.mover.look_at(str(self.new))["taken"])
        before = content(self.new)
        self.mover.begin(str(self.new))
        self.assertEqual(self.mover.work["state"], "done")
        self.assertEqual(app_paths.data_root(), self.new)
        self.assertEqual(content(self.new), before)
        self.assertEqual(moving.note()["former"], str(self.usual), "which can be brought over there")


class ReadyTests(Place):
    """Before the program opens its data."""

    def start(self, *, hidden=False, retry=(), yes=()):
        with (
            patch.object(data_ready, "running_version", return_value=None),
            patch.object(data_ready, "ask_to_retry", side_effect=list(retry)) as self.retries,
            patch.object(data_ready, "ask_yes_or_no", side_effect=list(yes)) as self.questions,
            patch.object(data_ready, "start_afresh") as self.afresh,
            patch.object(data_ready.time, "sleep"),
            patch.object(data_ready, "DISK_PATIENCE", 0.05),
        ):
            return data_ready.go_on(None, start_hidden=hidden)

    def test_usually_nothing_is_asked(self):
        self.assertTrue(self.start())
        self.afresh.assert_not_called()

    def test_a_move_is_finished_and_the_program_starts_there(self):
        self.mover.begin(str(self.new))
        self.wait()
        self.assertFalse(self.start(hidden=True))
        self.afresh.assert_called_once_with("--minimized")
        self.assertEqual(app_paths.data_root(), self.new)

    def test_a_copy_that_still_runs_is_not_disturbed(self):
        self.mover.begin(str(self.new))
        self.wait()
        with patch.object(data_ready, "running_version", return_value="1.14.0"):
            self.assertTrue(data_ready.go_on(None, start_hidden=False))
        self.assertEqual(app_paths.data_root(), self.usual)

    def test_a_disk_that_is_not_connected(self):
        moving.remember(folder=str(self.new))
        self.start_in(self.new)
        self.assertFalse(self.start(retry=[True, False], yes=[False]))
        self.assertEqual(self.retries.call_count, 2)
        self.assertFalse(self.new.exists(), "nothing is created there")
        self.assertEqual(app_paths.data_root(), self.new)

        self.assertFalse(self.start(hidden=True, retry=[False], yes=[True]))
        self.afresh.assert_called_once_with("--minimized")
        self.assertEqual(app_paths.data_root(), self.usual)

    def test_and_connected_again(self):
        moving.remember(folder=str(self.new))
        self.start_in(self.new)
        self.start(retry=[False], yes=[True])
        self.start_in(self.usual)
        self.assertTrue(self.start())
        put(self.new / "state/reader.json")
        put(self.new / "config.local.json")
        self.assertTrue(self.start(hidden=True), "nobody is there to ask")
        self.assertFalse(self.start(yes=[True]))
        self.assertEqual(app_paths.data_root(), self.new)
        self.assertEqual(moving.note()["former"], str(self.usual))


if __name__ == "__main__":
    unittest.main()
