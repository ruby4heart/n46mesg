"""A backup of one computer brought into another one, and the birthdays."""

import json
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import ExitStack, closing
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import backup
import secure_store
import server
from birthdays import BIRTHDAYS, next_birthdays
from history import History
from memories import Favorites
from nogizaka_downloader import DownloadError

GROUP = "downloads/nogizaka/group-5"


def message(number, day="2026-03-04"):
    return {"id": number, "type": "text", "text": f"第 {number} 条", "published_at": f"{day}T03:00:00Z"}


class Computer:
    def __init__(self, root):
        self.root = Path(root)
        (self.root / "state").mkdir(parents=True)

    def put(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode())
        return path

    def saved(self, name):
        return json.loads((self.root / name).read_text(encoding="utf-8"))

    def history(self):
        return History(self.root / GROUP)

    def articles(self, rows=()):
        with closing(sqlite3.connect(self.root / "state" / "blog-rss.sqlite3")) as database:
            database.execute(
                "CREATE TABLE IF NOT EXISTS blog_entries (entry_id TEXT PRIMARY KEY, title TEXT, status TEXT,"
                " archive_directory TEXT NOT NULL DEFAULT '', page_paths_json TEXT)"
            )
            database.execute("CREATE TABLE IF NOT EXISTS blog_deliveries (delivery_key TEXT PRIMARY KEY, status TEXT)")
            database.executemany("INSERT INTO blog_entries VALUES (?,?,?,?,?)", rows)
            database.commit()
            return {row[0]: row[1:] for row in database.execute("SELECT * FROM blog_entries")}


class BackupTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.old, self.new = Computer(f"{folder.name}/old"), Computer(f"{folder.name}/new")
        self.file = Path(folder.name) / "backup.zip"
        self.old.put(f"{GROUP}/group.json", {"id": 5, "name": "久保 史緒里"})
        self.old.put(f"{GROUP}/media/1.jpg", b"original" * 100)
        self.old.put(f"{GROUP}/thumbs/1.webp", b"small")
        self.old.history().add([message(1), message(2)])

    def move(self, **options):
        backup.write(self.old.root, self.file, **{"originals": False, "version": "1.7.0"} | options)
        return backup.read_in(self.new.root, self.file)

    def test_messages_arrive_without_the_originals(self):
        result = self.move(nickname="小林")
        self.assertEqual((result["messages"], result["nickname"]), (2, "小林"))
        self.assertEqual([item["id"] for item in self.new.history().read("2026-03")], [1, 2])
        self.assertTrue((self.new.root / GROUP / "thumbs/1.webp").is_file())
        self.assertFalse((self.new.root / GROUP / "media/1.jpg").exists())

    def test_originals_only_when_asked(self):
        self.assertEqual(backup.size(self.old.root)["originals"], 800)
        self.move(originals=True)
        self.assertEqual((self.new.root / GROUP / "media/1.jpg").read_bytes(), b"original" * 100)

    def test_what_is_here_already_stays(self):
        self.new.put(f"{GROUP}/group.json", {"id": 5, "name": "这里的名字"})
        self.new.history().add([message(2) | {"text": "已经翻译"}, message(3)])
        self.assertEqual(self.move()["messages"], 1)
        self.assertEqual(self.new.saved(f"{GROUP}/group.json")["name"], "这里的名字")
        self.assertEqual([item["text"] for item in self.new.history().read("2026-03")], ["第 1 条", "已经翻译", "第 3 条"])
        # Doing it again changes nothing.
        again = backup.read_in(self.new.root, self.file)
        self.assertEqual((again["messages"], again["files"]), (0, 0))

    def test_the_server_of_the_words_is_remembered(self):
        self.old.put("state/online-words.json", {"address": "https://words.example.com", "checked": 1})
        self.move()
        self.assertEqual(self.new.saved("state/online-words.json")["address"], "https://words.example.com")
        self.new.put("state/online-words.json", {"address": "https://other.example.com"})
        self.move()
        self.assertEqual(self.new.saved("state/online-words.json")["address"], "https://other.example.com")

    def test_subtitles_of_both_are_kept(self):
        self.old.put(f"{GROUP}/spoken.json", {"1": [{"text": "a"}], "2": [{"text": "b"}]})
        self.new.put(f"{GROUP}/spoken.json", {"2": [{"text": "这里的"}]})
        self.move()
        self.assertEqual(self.new.saved(f"{GROUP}/spoken.json"), {"1": [{"text": "a"}], "2": [{"text": "这里的"}]})

    def test_marks_and_favorites_of_both_are_kept(self):
        self.old.put("state/reader.json", {"read": {"nogizaka:5": "2026-03-05", "nogizaka:6": "2026-01-01"}, "pinned": ["nogizaka:5"], "later": ["nogizaka:5:1"], "backdrops": {"*": {"veil": 1}, "nogizaka:5": {"veil": 2}}, "beginnings": {"nogizaka:5": "2024-01-01", "nogizaka:7": "2024-02-02"}})
        self.new.put("state/reader.json", {"read": {"nogizaka:5": "2026-03-01", "nogizaka:6": "2026-02-01"}, "pinned": ["nogizaka:7"], "backdrops": {"*": {"veil": 3}}, "beginnings": {"nogizaka:7": "2025-02-02"}, "quiet_hours": ["23:00", "07:00"]})
        self.old.put("state/favorites.json", {"nogizaka:5:1": "2026-03-04"})
        self.new.put("state/favorites.json", {"nogizaka:5:2": "2026-03-05"})
        self.move()
        reader = self.new.saved("state/reader.json")
        self.assertEqual(reader["read"], {"nogizaka:5": "2026-03-05", "nogizaka:6": "2026-02-01"})
        self.assertEqual(reader["pinned"], ["nogizaka:7", "nogizaka:5"])
        self.assertEqual(reader["beginnings"], {"nogizaka:5": "2024-01-01", "nogizaka:7": "2025-02-02"})
        self.assertEqual(reader["later"], ["nogizaka:5:1"])
        self.assertEqual(reader["backdrops"], {"*": {"veil": 3}, "nogizaka:5": {"veil": 2}})
        self.assertEqual(reader["quiet_hours"], ["23:00", "07:00"])
        self.assertEqual(set(self.new.saved("state/favorites.json")), {"nogizaka:5:1", "nogizaka:5:2"})

    def test_reports_with_their_own_photos_come_along(self):
        def meet(changed, note):
            return {"service": "nogizaka", "changed": changed, "note": note}

        self.old.put("state/meets.json", {"a": meet("2026-03-04", "old"), "b": meet("2026-03-04", "there")})
        self.new.put("state/meets.json", {"a": meet("2026-03-05", "here")})
        photo = self.old.root / "downloads" / "meets" / f"{'a' * 20}.jpg"
        photo.parent.mkdir(parents=True)
        photo.write_bytes(b"photo")
        self.move()
        notes = {name: item["note"] for name, item in self.new.saved("state/meets.json").items()}
        self.assertEqual(notes, {"a": "here", "b": "there"})
        self.assertEqual((self.new.root / "downloads" / "meets" / photo.name).read_bytes(), b"photo")

    def test_articles_point_at_this_computer_and_are_not_sent_again(self):
        self.old.articles([
            ("a", "一", "completed", r"C:\Users\downloads\AppData\sakamichimsg\downloads\blog\2026-03-04\井上和\a", "[1]"),
            ("b", "二", "pending", "", "[]"), ("c", "旧", "completed", "", "[]"),
        ])
        self.new.articles([("c", "这里的", "completed", "", "[]")])
        self.assertEqual(self.move()["articles"], 2)
        found = self.new.articles()
        self.assertEqual(found["a"][2], str(self.new.root / "downloads/blog/2026-03-04/井上和/a"))
        self.assertEqual((found["b"][1], found["c"][0]), ("baseline", "这里的"))

    def test_no_login_or_key_is_in_the_file(self):
        self.old.put("state/token.dpapi.json", {"nogizaka": "LOGIN"})
        self.old.put("config.local.json", {
            "watch": {"send_telegram": True, "translation": {"provider": "deepseek", "api_key": "KEY1", "enabled": True}},
            "blog_rss": {"server": "https://rss.example", "server_key": "KEY2", "translation": {"api_key": "KEY3"}},
            "telegram": {"bot_token": "KEY4", "bot_console": {"bot_token": "KEY5"}, "targets": [{"chat_id": "1"}]},
        })
        there = self.move()["config"]
        with zipfile.ZipFile(self.file) as archive:
            content = b"".join(archive.read(name) for name in archive.namelist())
        self.assertNotIn(b"KEY", content)
        self.assertNotIn(b"LOGIN", content)
        # Nothing is sent or translated before it is connected again.
        config = backup.merged_config({}, there)
        self.assertFalse(config["watch"]["send_telegram"])
        self.assertFalse(config["watch"]["translation"]["enabled"])
        self.assertEqual(config["blog_rss"]["server"], "https://rss.example")
        own = backup.merged_config({"telegram": {"bot_token": "OWN"}}, there)
        self.assertEqual(own["telegram"]["bot_token"], "OWN")
        self.assertTrue(own["watch"]["send_telegram"])

    def test_a_damaged_file_changes_nothing(self):
        backup.write(self.old.root, self.file, originals=True, version="1.7.0")
        whole = self.file.read_bytes()
        with zipfile.ZipFile(self.file) as archive:
            packed = max(archive.infolist(), key=lambda item: item.compress_size * bool(item.compress_type))
        before = sorted(self.new.root.rglob("*"))
        start = packed.header_offset + 30 + len(packed.filename.encode())
        for place in range(start, start + packed.compress_size, max(1, packed.compress_size // 12)):
            with self.subTest(place=place):
                self.file.write_bytes(whole[:place] + bytes([whole[place] ^ 0xFF]) + whole[place + 1:])
                with self.assertRaisesRegex(DownloadError, "损坏|不完整"):
                    backup.read_in(self.new.root, self.file)
        self.assertEqual(sorted(self.new.root.rglob("*")), before)

    def test_other_files_are_refused(self):
        self.file.write_bytes(b"no backup")
        with self.assertRaisesRegex(DownloadError, "不是 sakamichimsg 的备份"):
            backup.read_in(self.new.root, self.file)
        for name in ("../outside.txt", "downloads/../../outside.txt", "downloads/..\\outside.txt", "C:/outside.txt"):
            with self.subTest(name=name):
                backup.write(self.old.root, self.file, originals=False, version="1.7.0")
                with zipfile.ZipFile(self.file, "a") as archive:
                    archive.writestr(name, "x")
                backup.read_in(self.new.root, self.file)
                self.assertEqual(list(self.new.root.parent.rglob("*outside*")), [])


class BirthdayTests(unittest.TestCase):
    def test_every_day_exists(self):
        for service, count in (("nogizaka", 33), ("hinatazaka", 26)):
            self.assertEqual(len({name for *_, name in BIRTHDAYS[service]}), count)
            for month, day, _ in BIRTHDAYS[service]:
                date(2027, month, day)

    def test_the_soonest_comes_first_and_own_members_are_known(self):
        found = next_birthdays("nogizaka", date(2026, 12, 23), {7: "井上 和", 8: "川崎 桜"})
        self.assertEqual((found[0]["name"], found[0]["day"], found[0]["in_days"]), ("田村真佑", "2027-01-12", 20))
        self.assertEqual({item["group_id"]: item["name"] for item in found if item["group_id"]}[7], "井上和")
        self.assertEqual(len(found), 33)
        self.assertEqual(next_birthdays("nogizaka", date(2026, 2, 17), {7: "井上 和"})[0]["in_days"], 0)

    def test_the_notice_comes_once_and_only_for_own_members(self):
        notices, told = [], set()

        def first(mark):
            fresh = mark not in told
            told.add(mark)
            return fresh

        reader = SimpleNamespace(may_notify=lambda key, moment: key != "nogizaka:9", first=first)
        today = [{"name": name, "day": "2026-12-23", "in_days": wait, "group_id": group}
                 for name, wait, group in (("甲", 0, 5), ("乙", 0, 0), ("丙", 3, 6), ("丁", 0, 9), ("己", 1, 11))]
        members = [{"service_id": "nogizaka", "group_id": group, "name": name, "chosen_day": "", "first_day": first_day}
                   for group, name, first_day in ((5, "甲", "2026-09-15"), (6, "丙", "2026-09-16"), (9, "丁", "2026-09-15"),
                                                  (8, "乃木坂46", "2026-09-15"), (7, "戊", ""))]
        library = SimpleNamespace(reader=reader, overview=lambda live: {"members": members})
        with patch.object(server, "LIBRARY", library), \
                patch.object(server, "day_in_japan", lambda: date(2026, 12, 23)), \
                patch.object(server, "DESKTOP_NOTICE", lambda text, title, place: notices.append((text, place))), \
                patch.object(server, "farewells_of", lambda service: []), \
                patch.object(server, "member_names", lambda service: {}), \
                patch.object(server, "tell_sign_ups", lambda service: None), \
                patch.object(server, "FORTUNE", SimpleNamespace(refresh_soon=lambda: False)), \
                patch.object(server, "birthdays_of", lambda service: today if service == "nogizaka" else []):
            server.BirthdayNotice.look()
            server.BirthdayNotice.look()
        self.assertEqual(notices.pop(), ("今天是和甲一起的第 100 天", {"service": "nogizaka", "group": 5}))
        self.assertEqual([place["group"] for _, place in notices], [5, 11])
        self.assertIn("今天是甲", notices[0][0])
        self.assertIn("明天是己", notices[1][0])

    def test_a_member_who_leaves_is_told_at_the_right_moments(self):
        notices, told = [], set()
        reader = SimpleNamespace(
            may_notify=lambda key, moment: True, first=lambda mark: mark not in told and not told.add(mark)
        )
        member = {"service": "nogizaka", "group_id": 5, "name": "甲", "told": "2026-09-09", "until": ""}
        with patch.object(server, "LIBRARY", SimpleNamespace(reader=reader)), \
                patch.object(server, "DESKTOP_NOTICE", lambda text, title, place: notices.append(text)):
            for day, until in (("2026-09-10", ""), ("2026-09-11", ""), ("2026-09-12", "2026-09-30"),
                               ("2026-09-20", "2026-09-30"), ("2026-09-28", "2026-09-30"), ("2026-09-29", "2026-09-30"),
                               ("2026-10-20", "")):
                with patch.object(server, "day_in_japan", lambda day=day: date.fromisoformat(day)):
                    server.tell_farewell(member | {"until": until})
        self.assertEqual(notices, [
            "甲公布了毕业，消息和博客可以先收齐", "甲的博客 9月30日关闭，可以先全部收下来", "甲的博客还有 2 天关闭，看看都收齐了没有",
        ])


    def test_members_are_kept_as_they_were_last_read(self):
        session = server.SessionState()
        session.members_read("nogizaka", [{"id": 5}])
        self.assertEqual(session.account("nogizaka"), ("", []), "nobody is signed in there")
        session.connect("one", [{"id": 5}], "nogizaka")
        session.connect("two", [{"id": 7}], "hinatazaka", background=True)
        for service in ("nogizaka", "hinatazaka"):
            session.members_read(service, [{"id": 6}])
        self.assertEqual(session.account("hinatazaka"), ("two", [{"id": 6}]))
        self.assertEqual(session.snapshot(), ("one", "nogizaka", [{"id": 6}]))

    def test_a_subscription_is_told_when_something_has_to_be_done(self):
        notices, told, groups = [], set(), []
        reader = SimpleNamespace(
            may_notify=lambda key, moment: True, seen=told, first=lambda mark: mark not in told and not told.add(mark)
        )
        session = SimpleNamespace(account=lambda service: ("token", groups))

        def day(state, today, end="2027-01-10T03:00:00Z", kind="paid"):
            groups[:] = [{"id": 5, "organization_id": 1, "state": "open", "name": "甲",
                          "subscription": {"type": kind, "state": state, "end_at": end}}]
            with patch.object(server, "day_in_japan", lambda: date.fromisoformat(today)):
                server.tell_subscription("nogizaka", 5, "甲")
                return server.subscription_of("nogizaka", 5)

        with patch.object(server, "LIBRARY", SimpleNamespace(reader=reader)), patch.object(server, "SESSION", session), \
                patch.object(server, "DESKTOP_NOTICE", lambda text, title, place: notices.append((text, place["group"]))):
            self.assertEqual(day("active", "2027-01-01"), {"subscribed": True, "subscription": None})
            for today in ("2026-12-30", "2027-01-05", "2027-01-06"):
                day("cancelled", today)
            self.assertEqual(notices, [("甲的订阅还有 5 天结束，以前的消息可以先收齐", 5)])
            for today in ("2027-01-20", "2027-01-21"):
                day("in_grace_period", today, end=None)
            self.assertIn("扣款没有成功", notices[1][0])
            told.add(day("on_hold", "2027-01-25", end=None)["subscription"]["hides"])
            self.assertTrue(day("on_hold", "2027-01-25", end=None)["subscription"]["hidden"])
            self.assertEqual(len(notices), 3)
            groups.clear()
            self.assertEqual(server.subscription_of("nogizaka", 5), {"subscribed": None, "subscription": None})
            groups.append({"id": 5, "organization_id": 1, "state": "open", "name": "甲", "subscription": None})
            self.assertFalse(server.subscription_of("nogizaka", 5)["subscribed"])


class ConnectTests(unittest.TestCase):
    """Settings that are tried out before they are kept."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = Path(folder.name) / "config.local.json"
        context = ExitStack()
        self.addCleanup(context.close)
        for name in ("lock_up", "unlock"):
            context.enter_context(patch.object(secure_store, name, lambda data, folder: bytes(byte ^ 90 for byte in data)))
        for name, value in {
            "LOCAL_CONFIG_PATH": self.config, "WATCHER": None,
            "get_background_watcher": lambda: SimpleNamespace(status=lambda: {"settings": {}}),
        }.items():
            context.enter_context(patch.object(server, name, value))

    def test_a_key_is_kept_only_when_it_translates(self):
        body = {"provider": "deepseek", "api_key": "sk-secret", "try": True}
        with patch.object(server.TranslationClient, "translate", side_effect=DownloadError("Key 不对")):
            with self.assertRaisesRegex(DownloadError, "Key 不对"):
                server.change_translation(body)
        self.assertFalse(self.config.exists())
        with patch.object(server.TranslationClient, "translate", return_value="今天的彩排结束啦"):
            found = server.change_translation(body)
        self.assertEqual(found["sample"], "今天的彩排结束啦")
        self.assertNotIn("sk-secret", self.config.read_text(encoding="utf-8"))
        # Switching it off keeps the key, and messages no longer wait for it.
        server.change_translation({"provider": "deepseek", "enabled": False})
        translation = server.load_local_config()["watch"]["translation"]
        self.assertEqual((translation["api_key"], translation["enabled"], translation["require_translation"]), ("sk-secret", False, False))
        server.change_translation({"remove": True})
        self.assertFalse(server.load_local_config()["watch"]["translation"].get("api_key"))

    def connect(self):
        found = {"bot_name": "坂道", "bot_username": "saka_bot", "targets": [{"chat_id": "-1001", "chat_name": "我的频道"}]}
        with patch.object(server, "test_telegram_bot", return_value=found):
            return server.connect_telegram({"bot_token": "123456789:" + "A" * 35, "chat_ids": ["-1001"]})

    def test_telegram_is_connected_paused_and_forgotten(self):
        status = self.connect()
        self.assertTrue(status["configured"] and status["send"] and status["protect_content"])
        self.assertEqual(status["targets"], [{"chat_id": "-1001", "name": "我的频道"}])
        self.assertNotIn("A" * 35, json.dumps(status))
        self.assertFalse(server.change_telegram({"send": False})["send"])
        status = server.change_telegram({"disconnect": True})
        self.assertFalse(status["configured"] or status["send"])

    def test_notices_go_where_the_messages_go_unless_told_otherwise(self):
        self.connect()
        with patch.object(server, "telegram_routing_status", dict):
            server.save_telegram_routing(["-1001"], [], [], [], True, False)
        self.assertEqual(server.configured_notification_chat_ids(), ["-1001"])
        self.assertEqual(server.configured_report_chat_ids(), ["-1001"])
        self.assertEqual(server.telegram_config_status()["targets"][0]["name"], "我的频道")


class FavoritesTests(unittest.TestCase):
    def test_a_restored_list_is_read_again(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "favorites.json"
            favorites = Favorites(path)
            favorites.set("nogizaka:5:1", True)
            path.write_text(json.dumps({"nogizaka:5:2": "2026-03-04"}), encoding="utf-8")
            self.assertNotIn("nogizaka:5:2", favorites)
            favorites.forget()
            self.assertIn("nogizaka:5:2", favorites)


if __name__ == "__main__":
    unittest.main()
