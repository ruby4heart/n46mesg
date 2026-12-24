"""Data of earlier versions, found in their own folders and brought to where it is now."""

import json
import os
import sqlite3
import struct
import tempfile
import time
import unittest
from contextlib import closing, nullcontext
from pathlib import Path
from unittest.mock import patch

import old_data
from history import History
from nogizaka_downloader import DownloadError
from old_data import OldData, bring, holds_data, search, settle
from secure_store import DPAPI_SECRET_MARKER, TokenStoreError, TokenVault

GROUP = "downloads/nogizaka/group-5"
TOKENS = "state/message-tokens.dpapi.json"
KEYS = "state/translation-secrets.dpapi.json"


def message(number, day="2026-03-04"):
    return {"id": number, "type": "text", "text": f"第 {number} 条", "published_at": f"{day}T03:00:00Z"}


def load(vault, name):
    """In place of Windows, which only opens what the same account has saved."""
    if vault._read()[name].startswith("别人"):
        raise TokenStoreError("无法解密")
    return "secret"


class Copy:
    """The folder of one copy of the program."""

    def __init__(self, folder):
        self.folder = Path(folder)
        (self.folder / "state").mkdir(parents=True)

    def put(self, name, value, moment=None):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode())
        if moment:
            os.utime(path, (moment, moment))
        return path

    def saved(self, name):
        return json.loads((self.folder / name).read_text(encoding="utf-8"))

    def table(self, name, table, columns, rows=()):
        with closing(sqlite3.connect(self.folder / "state" / name)) as database:
            database.execute(f"CREATE TABLE IF NOT EXISTS {table} ({columns})")
            database.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * (columns.count(',') + 1))})", rows)
            database.commit()
            return database.execute(f"SELECT * FROM {table}").fetchall()

    def articles(self, rows=()):
        columns = "entry_id TEXT PRIMARY KEY, status TEXT, archive_directory TEXT, page_paths_json TEXT"
        self.table("blog-rss.sqlite3", "blog_deliveries", "delivery_key TEXT PRIMARY KEY")
        return self.table("blog-rss.sqlite3", "blog_entries", columns, rows)

    def everything(self):
        """Every file with its content."""
        return {path.relative_to(self.folder): path.read_bytes() for path in self.folder.rglob("*") if path.is_file()}


class OldDataTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        for name, value in (("remembered", list), ("bins", list), ("usual_places", list), ("program_version", lambda _: "")):
            patcher = patch.object(old_data, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(TokenVault, "load", load)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.here = Copy(self.base / "local")
        self.old = self.copy("soft/1.11.1", 1, 2, 3)

    def copy(self, name, *numbers, used=1000):
        copy = Copy(self.base / name)
        copy.put(f"{GROUP}/group.json", {"id": 5, "name": "佐倉 ひより"})
        copy.put(f"{GROUP}/media/1_file.jpg", b"picture" * 50)
        for number in numbers:
            copy.put(f"{GROUP}/metadata/{number}.json", message(number))
        copy.put(TOKENS, {"version": 1, "tokens": {"nogizaka": "abc"}}, used)
        copy.put("config.local.json", {"watch": {"enabled": True}, "telegram": {"bot_token": "1:a"}}, used)
        copy.put("state/reader.json", {"read": {"nogizaka:5": "2026-03-04"}, "pinned": ["nogizaka:5"]})
        return copy

    def bring(self, copy=None):
        steps = []
        result = bring(self.here.folder, (copy or self.old).folder, lambda *step: steps.append(step), nullcontext)
        self.assertEqual(steps[-1][0], steps[-1][1])
        return result

    def finder(self, **values):
        finder = OldData(self.here.folder, self.base / "x/y/z", nullcontext)
        for name, value in values.items():
            setattr(finder, name, value)
        return finder

    def wait(self, finder):
        until = time.monotonic() + 10
        while (finder.searching or (finder.work or {}).get("state") == "busy") and time.monotonic() < until:
            time.sleep(0.01)
        return finder.status()


class BringTests(OldDataTests):
    def test_everything_arrives_and_the_old_folder_stays_as_it_is(self):
        self.old.put("state/organizer.json", {"pictures": "small"})
        self.old.put("state/window.json", {"bounds": []})
        self.old.put("state/sakamichimsg.log", b"old")
        self.old.put("speech/model.onnx", b"model")
        before = self.old.everything()
        self.bring()
        self.assertEqual(self.old.everything(), before)
        for name in (f"{GROUP}/metadata/3.json", f"{GROUP}/media/1_file.jpg", "state/organizer.json", "speech/model.onnx"):
            self.assertEqual((self.here.folder / name).read_bytes(), before[Path(name)], name)
        for name in ("config.local.json", TOKENS):
            self.assertEqual(self.here.saved(name), self.old.saved(name))
        self.assertEqual(self.here.saved("state/reader.json")["pinned"], ["nogizaka:5"])
        self.assertFalse((self.here.folder / "state/window.json").exists())
        self.assertFalse((self.here.folder / "state/sakamichimsg.log").exists())

    def test_pictures_take_no_room_twice_but_lists_are_separate(self):
        self.bring()
        same = lambda name: os.path.samefile(self.old.folder / name, self.here.folder / name)
        self.assertTrue(same(f"{GROUP}/media/1_file.jpg"))
        self.assertFalse(same(f"{GROUP}/group.json"))
        with patch.object(old_data.backup.os, "link", side_effect=OSError("another disk")):
            other = Copy(self.base / "other")
            bring(other.folder, self.old.folder, lambda *_: None, nullcontext)
        self.assertEqual((other.folder / GROUP / "media/1_file.jpg").read_bytes(), b"picture" * 50)

    def test_what_a_first_start_has_fetched_makes_way(self):
        self.here.articles([("a", "baseline", "", "[]"), ("new", "baseline", "", "[]")])
        picture = str(self.old.folder / "downloads" / "blog" / "a")
        self.old.articles([("a", "sent", picture, json.dumps([picture + "/1.png"]))])
        self.old.table("qq-bot.sqlite3", "chats", "origin TEXT, state TEXT", [("group:1", "on")])
        self.here.table("qq-bot.sqlite3", "chats", "origin TEXT, state TEXT")
        self.bring()
        place = str(self.here.folder / "downloads" / "blog" / "a")
        rows = self.here.articles()
        self.assertEqual([row[:3] for row in rows], [("a", "sent", place)])
        self.assertEqual([Path(page) for page in json.loads(rows[0][3])], [Path(place, "1.png")])
        self.assertEqual(self.here.table("qq-bot.sqlite3", "chats", "origin TEXT, state TEXT"), [("group:1", "on")])

    def test_a_database_that_was_not_closed_is_read_without_a_trace(self):
        self.old.table("qq-bot.sqlite3", "chats", "origin TEXT, state TEXT")
        with closing(sqlite3.connect(self.old.folder / "state/qq-bot.sqlite3")) as database:
            database.execute("PRAGMA journal_mode = WAL")
            database.execute("INSERT INTO chats VALUES ('group:1', 'on')")
            database.commit()  # still in its journal, as after a crash
            before = self.old.everything()
            self.assertTrue(before[Path("state/qq-bot.sqlite3-wal")])
            self.bring()
            self.assertEqual(self.old.everything(), before)
        self.assertEqual(self.here.table("qq-bot.sqlite3", "chats", "origin TEXT, state TEXT"), [("group:1", "on")])
        with closing(sqlite3.connect(self.old.folder / "state/qq-bot.sqlite3")):
            pass
        before = self.old.everything()
        self.bring()
        self.assertEqual(self.old.everything(), before)

    def test_messages_that_are_here_already_stay_beside_the_old_ones(self):
        History(self.here.folder / GROUP).add([message(9)])
        self.here.put(TOKENS, {"version": 1, "tokens": {"hinatazaka": "xyz"}}, 2000)
        self.here.put("config.local.json", {"watch": {"enabled": False}, "nickname": "小林"}, 2000)
        self.bring()
        self.assertTrue((self.here.folder / GROUP / "metadata/1.json").is_file())
        self.assertEqual([item["id"] for item in History(self.here.folder / GROUP).read("2026-03")], [9])
        self.assertEqual(self.here.saved(TOKENS)["tokens"], {"hinatazaka": "xyz", "nogizaka": "abc"})
        # Used last here, so these settings count; what they do not mention is added.
        self.assertEqual(
            self.here.saved("config.local.json"),
            {"watch": {"enabled": False}, "nickname": "小林", "telegram": {"bot_token": "1:a"}},
        )

    def test_the_side_that_was_used_last_decides(self):
        self.here.put(TOKENS, {"version": 1, "tokens": {"nogizaka": "expired"}}, 500)
        self.here.put("config.local.json", {"watch": {"enabled": False}}, 500)
        self.here.table("qq-bot.sqlite3", "chats", "origin TEXT, state TEXT")
        self.old.table("qq-bot.sqlite3", "chats", "origin TEXT, state TEXT", [("group:1", "on")])
        self.bring()
        self.assertEqual(self.here.saved(TOKENS)["tokens"], {"nogizaka": "abc"})
        self.assertTrue(self.here.saved("config.local.json")["watch"]["enabled"])
        self.assertEqual(self.here.table("qq-bot.sqlite3", "chats", "origin TEXT, state TEXT"), [("group:1", "on")])
        kept = next((self.here.folder / "state" / "before").glob("*/message-tokens.dpapi.json"))
        self.assertIn("expired", kept.read_text())

    def test_of_several_folders_the_last_used_one_gives_the_settings(self):
        newer = self.copy("soft/1.12.0", 3, 4, used=5000)
        newer.put("config.local.json", {"watch": {"enabled": False}}, 5000)
        self.bring()
        self.bring(newer)
        self.assertFalse(self.here.saved("config.local.json")["watch"]["enabled"])
        self.assertEqual(self.here.saved("config.local.json")["telegram"], {"bot_token": "1:a"})
        self.assertEqual(len(list((self.here.folder / GROUP / "metadata").iterdir())), 4)

    def test_the_first_layout_gets_its_folder_for_the_site(self):
        first = Copy(self.base / "first")
        first.put("downloads/group-7/metadata/70.json", message(70))
        self.assertTrue(holds_data(first.folder))
        self.bring(first)
        self.assertTrue((self.here.folder / "downloads/nogizaka/group-7/metadata/70.json").is_file())

    def test_what_another_windows_has_locked_is_asked_for_again(self):
        self.old.put(TOKENS, {"version": 1, "tokens": {"nogizaka": "别人的", "hinatazaka": "xyz"}}, 1000)
        self.old.put(KEYS, {"version": 1, "tokens": {"watch_translation": "别人的", "rss_server_key": "mine"}})
        self.old.put("config.local.json", {
            "watch": {"enabled": True, "translation": {"api_key": DPAPI_SECRET_MARKER, "enabled": True, "model": "m"}},
            "blog_rss": {"server_key": DPAPI_SECRET_MARKER},
        })
        self.assertEqual(self.bring()["locked"], 2)
        self.assertEqual(self.here.saved(TOKENS)["tokens"], {"hinatazaka": "xyz"})
        config = self.here.saved("config.local.json")
        self.assertEqual(config["watch"]["translation"], {"api_key": "", "enabled": False, "model": "m", "require_translation": False})
        self.assertEqual(config["blog_rss"]["server_key"], DPAPI_SECRET_MARKER)

    def test_a_damaged_file_does_not_keep_the_others_from_coming(self):
        self.old.put(f"{GROUP}/history/2025-01.jsonl.gz", b"no gzip")
        self.assertEqual(self.bring()["missed"], 1)
        self.assertTrue((self.here.folder / GROUP / "metadata/3.json").is_file())

    def test_a_full_disk_is_told_before_anything_is_copied(self):
        with patch.object(old_data.shutil, "disk_usage", return_value=os.terminal_size((0, 0))) as usage:
            usage.return_value = type("Usage", (), {"free": 1000})
            with self.assertRaisesRegex(DownloadError, "空间不够"):
                self.bring()
        self.assertFalse((self.here.folder / "downloads").exists())

    def test_an_interrupted_start_goes_on_as_a_first_one(self):
        with patch.object(old_data, "_bring_state", side_effect=OSError("stop")), self.assertRaises(OSError):
            self.bring()
        self.here.put("config.local.json", {"watch": {"enabled": False}}, 9000)
        self.bring()
        self.assertTrue(self.here.saved("config.local.json")["watch"]["enabled"])
        self.assertNotIn("began", self.here.saved("state/old-data.json"))

    def test_browser_profiles_change_places_at_the_next_start(self):
        self.here.put("state/webview/EBWebView/Default/Local Storage/x", b"new")
        self.old.put("state/webview/EBWebView/Default/Local Storage/x", b"nickname")
        self.old.put("state/webview/EBWebView/Default/Code Cache/y", b"large")
        self.old.put("state/browser-profile/Default/Cookies", b"login")
        self.bring()
        self.assertEqual((self.here.folder / "state/webview/EBWebView/Default/Local Storage/x").read_bytes(), b"new")
        settle(self.here.folder)
        state = self.here.folder / "state"
        self.assertEqual((state / "webview/EBWebView/Default/Local Storage/x").read_bytes(), b"nickname")
        self.assertEqual((state / "browser-profile/Default/Cookies").read_bytes(), b"login")
        self.assertFalse((state / "webview/EBWebView/Default/Code Cache").exists())
        self.assertFalse((state / "next").exists())


class FindTests(OldDataTests):
    def test_folders_are_found_below_the_usual_places(self):
        (self.base / "soft/node_modules/x/state").mkdir(parents=True)
        self.copy("soft/node_modules/x/y", 1)
        self.assertEqual(list(search([self.base / "soft"], time.monotonic() + 5)), [self.old.folder])
        self.assertEqual(list(search([self.base], time.monotonic() + 5, depth=1)), [self.here.folder] if holds_data(self.here.folder) else [])
        self.assertEqual(list(search([self.base], time.monotonic() - 1)), [])

    def test_a_folder_without_anything_to_miss_is_not_offered(self):
        empty = Copy(self.base / "new")
        empty.put("state/reader.json", {"read": {}})
        empty.put("config.local.json", {})
        finder = self.finder()
        self.assertTrue(holds_data(empty.folder))
        self.assertIsNone(finder.look_at(empty.folder))
        self.assertIsNone(finder.look_at(self.here.folder))
        self.assertEqual(finder.look_at(self.old.folder)["messages"], 3)

    def test_the_version_that_began_empty_is_shown_but_not_chosen(self):
        newest = self.copy("downloads/1.12.1", 3, used=5000)
        for path in newest.folder.rglob("*"):
            os.utime(path, (5000, 5000))
        newest.put("sakamichimsg.exe", b"", 4000)
        versions = {self.old.folder: "1.11.1", newest.folder: "1.12.1"}
        with (
            patch.object(old_data, "remembered", lambda: [newest.folder, self.old.folder, self.base / "gone"]),
            patch.object(old_data, "program_version", versions.get),
        ):
            finder = self.finder()
            finder.begin()
            status = self.wait(finder)
        self.assertEqual([(place["version"], place["wanted"]) for place in status["places"]], [("1.11.1", True), ("1.12.1", False)])
        self.assertEqual(status["gone"], [str(self.base / "gone")])
        place = status["places"][0]
        self.assertEqual((place["members"], place["newest"], place["signed_in"]), (["佐倉 ひより"], "2026-03-04", True))
        with patch.object(old_data, "program_version", lambda _: "1.12.1"):
            alone = self.finder()
            alone.look_at(newest.folder)
            self.assertTrue(alone.status()["places"][0]["wanted"])
            # Written over an older copy, it holds what that one has collected.
            os.utime(newest.folder / GROUP / "metadata/3.json", (3000, 3000))
            alone.look_at(newest.folder)
            alone.look_at(self.old.folder)
            self.assertEqual([place["wanted"] for place in alone.status()["places"]], [True, True])

    def test_a_deleted_folder_is_named_by_its_former_place(self):
        former = "D:\\旧的\\sakamichimsg-1.9.0".encode("utf-16-le")
        note = self.base / "$IABC"
        note.write_bytes(struct.pack("<qqqi", 2, 0, 0, len(former) // 2 + 1) + former + b"\0\0")
        self.assertEqual(old_data._former_place(note), "D:\\旧的\\sakamichimsg-1.9.0")
        self.assertEqual(old_data._former_place(self.base / "none"), "")
        with patch.object(old_data, "bins", lambda: [(self.base / "soft", "D:\\旧的")]):
            finder = self.finder()
            finder.search(thorough=True)
            place, = self.wait(finder)["places"]
        self.assertEqual((place["shown"], place["deleted"]), ("D:\\旧的\\1.11.1", True))

    def test_the_disks_are_gone_through_once_and_a_choice_is_kept(self):
        with patch.object(old_data, "usual_places", return_value=[self.base / "soft"]) as places:
            finder = self.finder()
            finder.found = found = unittest.mock.Mock()
            finder.begin()
            self.assertEqual(self.wait(finder)["offered"], 1)
            finder.leave()
            again = self.finder()
            again.begin()
            self.wait(again)
            self.assertEqual(places.call_count, 1)
            again.search(thorough=True)  # asked for in the settings
            status = self.wait(again)
        found.assert_called_once()
        self.assertEqual((len(status["places"]), status["offered"]), (1, 0))

    def test_a_chosen_folder_may_be_the_one_around_it(self):
        finder = self.finder()
        finder.choose(self.base / "soft")
        self.assertEqual(len(finder.status()["places"]), 1)
        with self.assertRaisesRegex(DownloadError, "没有 sakamichimsg 的消息"):
            finder.choose(Copy(self.base / "nothing").folder)

    def test_bringing_ends_with_a_new_start_that_tells_about_it(self):
        started = unittest.mock.Mock()
        finder = self.finder(start_again=started)
        place = finder.look_at(self.old.folder)
        with patch.object(old_data.autostart, "repair") as repair, patch.object(old_data.time, "sleep"):
            finder.bring([place["id"]])
            finder_thread = [t for t in old_data.threading.enumerate() if t.name == "sakamichimsg-bring"]
            [thread.join(10) for thread in finder_thread]
        self.assertEqual((finder.work["state"], finder.work["messages"]), ("done", 3))
        started.assert_called_once()
        repair.assert_called_once_with(take_over=True)
        after = self.finder()
        after.begin()
        self.assertEqual(after.status()["news"], {"messages": 3, "missed": 0, "locked": 0})
        self.assertIsNone(self.wait(after)["news"])

    def test_a_failure_is_told_and_can_be_tried_again(self):
        finder = self.finder()
        place = finder.look_at(self.old.folder)
        with self.assertRaises(DownloadError):
            finder.bring(["unknown"])
        with patch.object(old_data, "bring", side_effect=DownloadError("C: 盘空间不够")):
            finder.bring([place["id"]])
            self.assertEqual(self.wait(finder)["work"]["error"], "C: 盘空间不够")
        finder.bring([place["id"]])
        self.assertEqual(self.wait(finder)["work"]["state"], "done")
        self.assertTrue(finder.status()["places"][0]["brought"])


@unittest.skipUnless(os.name == "nt", "needs Windows")
class WindowsTests(unittest.TestCase):
    def test_windows_answers(self):
        import winreg

        key = r"Software\Classes\Local Settings\Software\Microsoft\Windows\Shell\MuiCache"
        name = r"D:\soft\sakamichimsg-1.11.1\sakamichimsg.exe"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as opened:
            winreg.SetValueEx(opened, f"{name}.FriendlyAppName", 0, winreg.REG_SZ, "sakamichimsg")
            try:
                self.assertIn(Path(name).parent, old_data.remembered())
            finally:
                winreg.DeleteValue(opened, f"{name}.FriendlyAppName")
        self.assertIn(Path("C:\\"), old_data.drives())
        self.assertIsInstance(old_data.bins(), list)
        self.assertEqual(old_data.program_version(Path("C:\\nowhere")), "")


if __name__ == "__main__":
    unittest.main()
