import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import mending


class MendingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.state = self.root / "state"
        self.state.mkdir()
        self.config = self.root / "config.local.json"
        self.config.write_text('{"watch": {"enabled": true}}', encoding="utf-8")
        with closing(sqlite3.connect(self.state / "blog-rss.sqlite3")) as database, database:
            database.execute("CREATE TABLE entries (title TEXT)")
            database.executemany("INSERT INTO entries VALUES (?)", [("お知らせ" * 50,)] * 200)
        quiet = patch("builtins.print")
        quiet.start()
        self.addCleanup(quiet.stop)

    def entries(self):
        with closing(sqlite3.connect(self.state / "blog-rss.sqlite3")) as database:
            return database.execute("SELECT count(*) FROM entries").fetchone()[0]

    def test_what_is_in_order_is_left_alone(self):
        (self.state / "qq-bot.sqlite3").touch()  # a new one, nothing written yet
        before = {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()}
        self.assertEqual(mending.mend(self.root), [])
        self.assertEqual(before, {path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()})

    def test_the_files_of_a_running_copy_are_left_alone(self):
        self.config.write_bytes(b"\0" * 300)
        with patch.object(mending, "alone", False):
            self.assertEqual(mending.mend(self.root), [])
        self.assertEqual(self.config.read_bytes(), b"\0" * 300)

    def test_a_log_that_cannot_be_written_stops_nothing(self):
        self.config.write_bytes(b"\0" * 300)
        narrow = UnicodeEncodeError("charmap", "已损坏", 0, 3, "character maps to <undefined>")
        with patch("builtins.print", side_effect=narrow):
            self.assertEqual(mending.mend(self.root), ["设置"])

    def test_a_damaged_file_makes_way_for_its_copy(self):
        mending.keep(self.root)
        self.config.write_bytes(b"\0" * 300)
        database = self.state / "blog-rss.sqlite3"
        data = bytearray(database.read_bytes())
        data[4096:12288] = b"\0" * 8192  # the beginning is still good
        database.write_bytes(data)
        self.assertEqual(mending.mend(self.root), ["博客和新闻", "设置"])
        self.assertTrue(json.loads(self.config.read_text(encoding="utf-8"))["watch"]["enabled"])
        self.assertEqual(self.entries(), 200)
        self.assertEqual(len(list((self.state / "damaged").iterdir())), 2, "nothing is deleted")
        self.assertEqual(mending.mend(self.root), [])

    def test_without_a_copy_it_begins_anew(self):
        (self.state / "favorites.json").write_text("[1", encoding="utf-8")
        (self.state / "something.json").write_bytes(b"\xff\xfe")
        self.assertEqual(mending.mend(self.root), ["收藏"])
        self.assertFalse((self.state / "favorites.json").exists())
        (self.state / "something.json").write_bytes(b"\xff\xfe")
        self.assertEqual(mending.mend(self.root), ["一些记录"])

    def test_a_copy_never_becomes_worse(self):
        self.assertEqual(mending.keep(self.root), 2)
        self.config.write_bytes(b"")
        self.assertEqual(mending.keep(self.root), 1, "the database, which may have changed")
        self.assertIn("enabled", (self.state / "kept" / "config.local.json").read_text(encoding="utf-8"))

    def test_a_file_in_use_is_not_damaged(self):
        with closing(sqlite3.connect(self.state / "blog-rss.sqlite3")) as database:
            database.execute("BEGIN EXCLUSIVE")
            with patch.object(mending.sqlite3, "connect", side_effect=sqlite3.OperationalError("locked")):
                self.assertTrue(mending.is_sound(self.state / "blog-rss.sqlite3"))
            database.rollback()

    def test_the_copies_are_made_after_a_while(self):
        keeper = mending.Keeper(self.root)
        with patch.object(mending, "SETTLED_SECONDS", 0), patch.object(keeper.stopping, "wait", side_effect=[False, False, True]):
            keeper._run()
        self.assertTrue((self.state / "kept" / "config.local.json").is_file())


if __name__ == "__main__":
    unittest.main()
