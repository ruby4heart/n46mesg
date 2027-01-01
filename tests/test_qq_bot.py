import http.client
import json
import sqlite3
import tempfile
import threading
import time
import unittest
import zipfile
from datetime import datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import packs
import qq_bot
import qq_parcels
import server
from answering import basics
from answering.basics import BEIJING, night_end
from nogizaka_downloader import DownloadError


GROUP = "qqbot:GroupMessage:G1"
OTHER = "qqbot:GroupMessage:G2"
PRIVATE = "qqbot:FriendMessage:U1"
PLUGIN = {"version": "1.0.0", "robots": [{"id": "qqbot", "name": "qq_official"}]}
NOON = datetime(2026, 12, 23, 12, tzinfo=BEIJING).timestamp()
HOUR = 3600


def text(value):
    return basics.message_parts(value, None, "text")


class QueueCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.now = NOON
        self.queue = qq_bot.QqBotQueue(Path(folder.name) / "state" / "qq.sqlite3", lambda: self.now)

    def subscribe(self, umo=GROUP, platform="qq_official"):
        self.queue.request_chat(umo, "测试群", platform, "group")
        self.queue.change_chat(umo, "on")

    def send(self, message="nogizaka:7:1", value="おはよう", age=0):
        self.queue.enqueue(message, "山下 美月", self.now - age, text(value))

    def next(self, plugin=PLUGIN):
        return self.queue.next_job(0, plugin)

    def record(self):
        return self.queue.status()["records"][0]


class QueueTests(QueueCase):
    def test_only_allowed_chats_receive_messages_and_only_once(self):
        self.assertFalse(self.queue.has_chats())
        self.assertEqual(self.queue.request_chat(GROUP, "", "qq_official", "group"), ("pending", True))
        self.assertEqual(self.queue.request_chat(GROUP, "", "qq_official", "group"), ("pending", False))
        self.send()
        self.assertIsNone(self.next())
        self.assertFalse(self.queue.has_chats())
        self.queue.change_chat(GROUP, "on")
        self.assertIsNone(self.next(), "messages from before are not sent later")
        self.send()
        self.send()
        job = self.next()
        self.assertEqual((job["umo"], job["text"], job["scene"]), (GROUP, "おはよう", "group"))
        self.queue.finish(job["id"], ok=True)
        self.send()
        self.assertIsNone(self.next())
        self.assertEqual(self.queue.status()["counts"], {"sent": 1})

    def test_robot_that_is_not_signed_in_costs_no_attempt(self):
        self.subscribe()
        self.send()
        self.assertIsNone(self.next({"robots": []}))
        self.assertIsNone(self.next({"robots": [{"id": "another"}]}))
        self.assertEqual(self.record()["status"], "waiting")
        self.assertIsNotNone(self.next())

    def test_a_chat_is_told_that_photos_of_an_article_are_missing(self):
        self.subscribe()
        photos = [{"kind": "photo", "text": "", "path": name} for name in "ab"]
        self.queue.enqueue("article:blog-1", "山下 美月", self.now, [*text("ブログ"), *photos])
        self.queue.finish(self.next()["id"], ok=True)
        first, second = self.next(), None
        self.queue.finish(first["id"], ok=False, error="500")
        self.queue.finish(self.next()["id"], ok=True)
        self.assertIsNone(self.next())  # not yet, as it may work in a minute
        self.now += qq_bot.RETRY_SECONDS[0] + 1
        self.assertEqual(self.next()["id"], first["id"])
        self.queue.finish(first["id"], ok=False, error="500")
        second = self.next()
        self.assertEqual(second["text"], "上面这篇博客没有发全，稍后会自动再试。也可以发送“/坂道 博客 山下 美月”再看")
        self.queue.finish(second["id"], ok=True)
        for wait in qq_bot.RETRY_SECONDS[1:]:
            self.now += wait + 1
            self.assertEqual(self.next()["id"], first["id"])
            self.queue.finish(first["id"], ok=False, error="500")
        self.now += 100_000
        self.assertIsNone(self.next())  # and it is said only once

    def test_a_photo_that_may_not_have_arrived_is_told_too(self):
        self.subscribe()
        photos = [{"kind": "photo", "text": "", "path": name} for name in "ab"]
        self.queue.enqueue("article:blog-1", "山下 美月", self.now, [*text("ブログ"), *photos])
        self.queue.finish(self.next()["id"], ok=False, uncertain=True, error="?")  # a text that is seen to be there or not
        for _ in photos:
            self.queue.finish(self.next()["id"], ok=False, uncertain=True, error="?")
        said = self.next()
        self.assertEqual(said["text"], "上面这篇博客可能没有发全，发送“/坂道 博客 山下 美月”可以再看")
        self.queue.finish(said["id"], ok=True)
        self.now += 100_000
        self.assertIsNone(self.next())  # once, and the photos do not come twice

    def test_a_long_text_stays_in_order(self):
        self.subscribe()
        self.queue.enqueue("article:blog-1", "山下 美月", self.now, [*text("一"), *text("二"), *text("三")])
        self.send(value="別の話")
        first = self.next()
        self.queue.finish(first["id"], ok=False, error="500")
        other = self.next()
        self.assertEqual(other["text"], "別の話")  # but nothing else has to wait
        self.queue.finish(other["id"], ok=True)
        self.assertIsNone(self.next())
        self.now += qq_bot.RETRY_SECONDS[0] + 1
        for expected in "一二三":
            job = self.next()
            self.assertEqual(job["text"], expected)
            self.queue.finish(job["id"], ok=True)

    def test_when_the_robot_may_speak_first(self):
        self.assertFalse(self.queue.may_speak(GROUP))
        self.queue.request_chat(GROUP, "", "qq_official", "group")
        self.assertFalse(self.queue.may_speak(GROUP))
        self.queue.change_chat(GROUP, "on")
        self.assertTrue(self.queue.may_speak(GROUP))
        noon, self.now = self.now, self.now - 11 * 60 * 60  # an official robot has to be quiet at night
        self.assertFalse(self.queue.may_speak(GROUP))
        self.now = noon
        self.send()
        self.queue.finish(self.next()["id"], ok=False, error="主动消息失败, 无权限")
        self.assertFalse(self.queue.may_speak(GROUP))

    def test_an_article_is_only_prepared_for_somebody(self):
        self.assertEqual(self.queue.takers("article:blog-1", "井上 和", self.now), [])
        self.subscribe()
        self.assertEqual(self.queue.takers("article:blog-1", "井上 和", self.now), [GROUP])
        self.assertEqual(self.queue.takers("article:blog-1", "井上 和", self.now - qq_bot.STALE_SECONDS - 1), [])
        self.queue.enqueue("article:blog-1", "", self.now, text("ブログ"))
        self.assertEqual(self.queue.takers("article:blog-1", "井上 和", self.now), [])

    def test_a_chat_may_only_want_some_members(self):
        self.subscribe()
        self.subscribe(OTHER)
        self.queue.choose_members(OTHER, ["井上 和", "井上  和", ""])
        self.assertEqual(self.queue.chosen(), {OTHER: ["井上 和"]})
        self.assertEqual({chat["umo"]: chat["only"] for chat in self.queue.status()["chats"]}, {GROUP: [], OTHER: ["井上 和"]})
        self.send()  # of 山下 美月
        self.queue.enqueue("nogizaka:8:1", "井上和", self.now, text("こんにちは"))
        found = []
        while job := self.next():
            found.append((job["umo"], job["text"]))
            self.queue.finish(job["id"], ok=True)
        self.assertEqual(sorted(found), [(GROUP, "おはよう"), (GROUP, "こんにちは"), (OTHER, "こんにちは")])
        # Official news are of nobody, but may name somebody.
        self.assertEqual(self.queue.takers("article:news-1", "", self.now, "「CDTV」に井上和が出演"), [GROUP, OTHER])
        self.assertEqual(self.queue.takers("article:news-1", "", self.now, "新曲発売"), [GROUP])
        self.assertEqual(self.queue.takers("article:morning", "", self.now, everybody=True), [GROUP, OTHER])
        self.queue.choose_members(OTHER, [])
        self.assertEqual(self.queue.chosen(), {})
        with self.assertRaises(DownloadError):
            self.queue.choose_members("qqbot:GroupMessage:nobody", ["井上 和"])

    def test_the_queue_of_an_older_version_is_kept(self):
        with sqlite3.connect(self.queue.path.parent.mkdir(parents=True, exist_ok=True) or self.queue.path) as db:
            db.executescript(qq_bot.SCHEMA.replace(",\n    only_of TEXT NOT NULL DEFAULT ''", ""))
            db.execute("INSERT INTO chats (umo, label, platform, scene, state, created) VALUES (?, '群', 'qq_official', 'group', 'on', 1)", (GROUP,))
        db.close()
        self.assertEqual(self.queue.takers("nogizaka:7:1", "山下 美月", self.now), [GROUP])
        self.queue.choose_members(GROUP, ["井上 和"])
        self.assertEqual(self.queue.takers("nogizaka:7:1", "山下 美月", self.now), [])

    def test_failure_is_retried_later_without_holding_up_the_rest(self):
        self.subscribe()
        self.send("nogizaka:7:1")
        self.send("nogizaka:7:2")
        broken = self.next()
        self.queue.finish(broken["id"], ok=False, error="upload failed")
        self.assertNotEqual(self.next()["id"], broken["id"])
        for wait in qq_bot.RETRY_SECONDS:
            self.now += wait + 1
            job = self.next()
            self.assertEqual(job["id"], broken["id"])
            self.queue.finish(job["id"], ok=False, error="upload failed")
        self.now += 2 * HOUR
        self.assertIsNone(self.next())
        self.assertEqual(self.record()["status"], "failed")
        self.queue.retry(broken["id"])
        self.assertEqual(self.next()["id"], broken["id"])

    def test_missing_permission_holds_the_chat_and_explains_it(self):
        self.subscribe()
        self.subscribe(OTHER)
        self.send()
        self.queue.finish(self.next()["id"], ok=False, error="主动消息失败, 无权限")
        self.assertEqual(self.next()["umo"], OTHER)
        self.assertIsNone(self.next())
        chat = self.queue.chat(GROUP)
        self.assertIn("机器人主动在群聊内发言", chat["problem"])
        for _ in range(6):
            self.now += qq_bot.PERMISSION_RETRY_SECONDS + 1
            job = self.next()
            self.queue.finish(job["id"], ok=False, error="主动消息失败, 无权限")
        self.now += qq_bot.PERMISSION_RETRY_SECONDS + 1
        self.queue.finish(self.next()["id"], ok=True)
        self.assertEqual(self.queue.chat(GROUP)["problem"], "")

    def test_a_refused_private_chat_is_told_what_helps_there(self):
        self.subscribe(PRIVATE)
        self.send()
        first = self.next()["id"]
        for error, hint in (
            ("主动消息发送失败，无权限", "允许主动发送"),
            ("用户拒收消息", "允许主动发送"),
            ("40054013", "允许主动发送"),
            ("无好友关系", "加机器人为好友"),
        ):
            with self.subTest(error):
                self.queue.finish(first, ok=False, error=error)
                chat = self.queue.chat(PRIVATE)
                self.assertIn(hint, chat["problem"])
                self.assertNotIn("群", chat["problem"])
                self.now += qq_bot.PERMISSION_RETRY_SECONDS - 1
                self.assertIsNone(self.next())
                self.now += 2
                self.assertEqual(self.next()["id"], first)  # nothing is lost meanwhile
        # Whoever has changed it in QQ need not wait.
        self.queue.finish(first, ok=False, error="用户拒收消息")
        self.queue.change_chat(PRIVATE, "test")
        self.assertEqual((self.next()["id"], self.queue.chat(PRIVATE)["problem"]), (first, ""))

    def test_too_many_messages_are_no_question_of_permission(self):
        for umo in (GROUP, PRIVATE):
            for error in ("主动消息发送超过频控限制", "40034100 主动消息发送超过频控限制"):
                self.assertEqual(qq_bot.refusal(umo, error), "")

    def test_night_is_waited_out_by_official_robots_only(self):
        self.now = NOON + 14 * HOUR  # two in the morning
        self.subscribe()
        self.send()
        self.queue.finish(self.next()["id"], ok=False, error="主动消息失败")
        self.assertIn("6 点", self.queue.chat(GROUP)["problem"])
        self.now += 3 * HOUR
        self.assertIsNone(self.next())
        self.now += HOUR + 120
        self.assertIsNotNone(self.next())
        self.assertEqual(night_end(NOON), 0)

        self.now = NOON + 14 * HOUR
        self.subscribe(OTHER, "aiocqhttp")
        self.send("nogizaka:7:2")
        job = next(job for job in iter(self.next, None) if job["umo"] == OTHER)
        self.queue.finish(job["id"], ok=False, error="offline")
        self.assertEqual(self.queue.chat(OTHER)["hold_until"], 0)

    def test_nothing_is_sent_twice_when_the_outcome_is_unknown(self):
        self.subscribe()
        self.send()
        self.queue.finish(self.next()["id"], ok=False, uncertain=True, error="timeout")
        self.assertIsNone(self.next())
        self.assertEqual(self.record()["status"], "uncertain")
        self.send("nogizaka:7:2")
        job = self.next()
        self.assertIsNone(self.next(), "the plugin came back without a report")
        self.assertEqual(self.record()["status"], "uncertain")
        self.queue.finish(job["id"], ok=True)
        self.assertEqual(self.record()["status"], "sent")
        self.send("nogizaka:7:3")
        self.queue.give_back(self.next()["id"])
        self.assertIsNotNone(self.next())

    def test_old_messages_are_no_news(self):
        self.subscribe()
        self.send(age=25 * HOUR)
        self.assertEqual(self.queue.status()["records"], [])
        self.send()
        self.now += 25 * HOUR
        self.assertIsNone(self.next())
        self.assertEqual(self.record()["status"], "skipped")
        self.now += qq_bot.KEEP_SECONDS
        self.next()
        self.assertEqual(self.queue.status()["records"], [])

    def test_pausing_and_removing_a_chat(self):
        self.subscribe()
        self.send()
        self.queue.change_chat(GROUP, "off")
        self.assertIsNone(self.next())
        self.queue.change_chat(GROUP, "test")
        self.assertIn("测试成功", self.next()["text"])
        self.queue.change_chat(GROUP, "remove")
        self.assertIsNone(self.queue.chat(GROUP))
        for umo, action in ((GROUP, "on"), (GROUP, "nonsense")):
            with self.assertRaises(DownloadError):
                self.queue.change_chat(umo, action)

    def test_waiting_plugin_is_told_at_once(self):
        self.subscribe()
        found = []
        thread = threading.Thread(target=lambda: found.append(self.queue.next_job(20, PLUGIN)))
        thread.start()
        while not self.queue.waiting:
            time.sleep(0.01)
        self.assertTrue(self.queue.connected)
        self.send()
        thread.join(5)
        self.assertEqual(found[0]["text"], "おはよう")
        self.now += 2 * qq_bot.CONNECTED_SECONDS
        self.assertFalse(self.queue.connected)

    def test_messages_are_divided_the_way_qq_shows_them(self):
        photo = basics.message_parts("写真", Path("a.jpg"), "photo")
        self.assertEqual([(part["kind"], part["text"]) for part in photo], [("photo", "写真")])
        voice = basics.message_parts("声", Path("a.m4a"), "audio")
        self.assertEqual([(part["kind"], part["text"]) for part in voice], [("text", "声"), ("audio", "")])
        long = "\n".join(["あ" * 100] * 40)
        parts = basics.split_text(long)
        self.assertTrue(all(len(part) <= basics.TEXT_LIMIT for part in parts))
        self.assertEqual("\n".join(parts), long)
        self.assertEqual("".join(basics.split_text("あ" * 4000)), "あ" * 4000)
        self.assertEqual(basics.split_text("  "), [])


ABLE = {"version": "2.4.1", "robots": [{"id": "qqbot", "name": "qq_official", "files": 190_000_000}]}


class FileTests(QueueCase):
    """ZIP files take minutes, and everything else goes on in the meantime."""

    def setUp(self):
        super().setUp()
        self.subscribe(PRIVATE)
        self.zip = self.queue.path.parent / "all.zip"
        self.zip.write_bytes(b"zip")

    def post(self, count=1, message="pack:1:1"):
        parts = [{"kind": "file", "text": "", "path": str(self.zip)}] * count
        self.queue.enqueue(message, "山下 美月", self.now, parts, [PRIVATE])

    def test_only_a_plugin_that_can_send_files_gets_them(self):
        self.post()
        self.assertIsNone(self.next())
        self.assertEqual(self.next(ABLE)["path"], str(self.zip))
        self.assertEqual((self.queue.file_bytes(PRIVATE), self.queue.file_bytes("other:FriendMessage:1")), (190_000_000, None))
        self.next()
        self.assertEqual(self.queue.file_bytes(PRIVATE), 0)

    def test_messages_pass_it_and_there_is_one_at_a_time(self):
        self.post(2)
        first = self.next(ABLE)
        self.send()
        self.queue.received(first["id"], [first["id"]])
        words = self.next(ABLE)
        self.assertEqual(words["kind"], "text")
        self.queue.finish(words["id"], ok=True)
        self.queue.received(words["id"], [first["id"]])  # the last one is another, but the file is not lost
        self.assertIsNone(self.next(ABLE))
        self.assertEqual([row["status"] for row in self.queue.parcel("pack:1:")], ["sending", "waiting"])
        self.queue.finish(first["id"], ok=True)
        self.assertEqual(self.next(ABLE)["kind"], "file")
        self.assertEqual(self.queue.files_on_the_way(), [str(self.zip)])

    def test_a_plugin_that_was_stopped_in_the_middle(self):
        self.post()
        self.next(ABLE)
        self.queue.received(None, [])
        self.assertIsNone(self.next(ABLE))
        self.assertEqual(self.queue.parcel("pack:1:")[0]["status"], "uncertain")

    def test_a_file_that_never_arrived_there_is_given_again(self):
        self.post()
        job = self.next(ABLE)
        self.queue.received(job["id"] - 1, [])
        self.assertEqual(self.next(ABLE)["id"], job["id"])

    def test_it_is_not_tried_for_ever(self):
        self.post()
        job = self.next(ABLE)
        self.queue.finish(job["id"], ok=False, error="connection lost")
        self.assertIsNone(self.next(ABLE))
        self.now += qq_bot.RETRY_SECONDS[0]
        self.queue.finish(self.next(ABLE)["id"], ok=False, error="connection lost")
        self.assertEqual(self.record()["status"], "failed")
        self.assertEqual((self.record()["text"], self.record()["kind"]), ("all.zip", "file"))
        self.zip.unlink()
        with self.assertRaisesRegex(DownloadError, "重新打包"):
            self.queue.retry(job["id"])

    def test_no_more_files_today(self):
        self.post()
        self.queue.finish(self.next(ABLE)["id"], ok=False, error="QQ daily file upload quota has been reached (40093002)")
        self.assertEqual((self.record()["status"], self.record()["error"]), ("failed", "QQ 今天能发的文件额度已经用完，明天再发"))

    def test_only_private_chats(self):
        self.subscribe(GROUP)
        self.queue.request_chat("qqbot:FriendMessage:U2", "", "qq_official", "friend")
        self.assertEqual([chat["umo"] for chat in self.queue.private_chats()], [PRIVATE])


class ServiceCase(unittest.TestCase):
    """Requests as the plugin and the settings page make them."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        archive = self.root / "nogizaka" / "group-7"
        for name in ("metadata", "media"):
            (archive / name).mkdir(parents=True)
        self.group = {"id": 7, "name": "山下 美月"}
        self.message = {
            "id": 1,
            "type": "picture",
            "text": "%%%、写真",
            "translation_zh": "%%%，照片",
            "file": "https://example.com/a.jpg",
            "published_at": server.format_timestamp(datetime.now(tz=server.timezone.utc)),
        }
        (archive / "group.json").write_text(json.dumps(self.group), encoding="utf-8")
        (archive / "metadata" / "1.json").write_text(json.dumps(self.message), encoding="utf-8")
        (archive / "media" / "1_file.jpg").write_bytes(b"jpeg")
        library = server.MessageLibrary(self.root, self.root / "reader.json", None)
        self.notices = []
        for name, value in (
            ("QQ_BOT", qq_bot.QqBotQueue(self.root / "qq.sqlite3")),
            ("DOWNLOAD_ROOT", self.root),
            ("LIBRARY", library),
            ("LOCAL_CONFIG_PATH", self.root / "config.local.json"),
            ("DESKTOP_NOTICE", lambda *notice: self.notices.append(notice)),
        ):
            patcher = patch.object(server, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(server.ORGANIZER, "library", library)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.httpd = server.LocalHttpServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def request(self, method, path, body=None, status=200):
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=10)
        connection.request(method, path, json.dumps(body) if body is not None else None)
        response = connection.getresponse()
        data = response.read()
        connection.close()
        self.assertEqual(response.status, status, data)
        return data if path.endswith(".zip") or path.startswith(("/archive", "/qq-file")) else json.loads(data)

    def command(self, value):
        body = {"umo": GROUP, "text": value, "platform": "qq_official", "scene": "group", "name": "群"}
        return self.request("POST", "/api/qq/plugin/command", body)["parts"]


class ServiceTests(ServiceCase):
    def test_from_the_subscription_to_the_delivery(self):
        self.assertIn("还没有订阅。请先发送：/坂道 订阅", self.command("最新")[0]["text"])  # which every plugin knows
        self.assertIn("允许", self.command("订阅")[0]["text"])
        self.command("订阅")
        self.assertEqual(len(self.notices), 1)
        self.assertIn("等待允许", self.command("最新")[0]["text"])
        self.request("POST", "/api/qq", {"umo": GROUP, "action": "on"})
        self.assertIn("已经订阅", self.command("订阅")[0]["text"])

        server.queue_for_qq("nogizaka", self.group, self.message)
        job = self.request("POST", "/api/qq/plugin/next", {"wait": 0, "plugin": PLUGIN})["job"]
        self.assertEqual(job["kind"], "photo")
        self.assertIn("你，照片", job["text"])
        self.assertIn("あなた、写真", job["text"])
        self.assertEqual(self.request("GET", job["url"]), b"jpeg")
        self.request("POST", "/api/qq/plugin/result", {"id": job["id"], "ok": True})
        status = self.request("GET", "/api/qq")
        self.assertEqual(status["counts"], {"sent": 1})
        self.assertEqual(status["chats"][0]["label"], "群")

        newest = self.command("最新 山下美月")
        self.assertEqual([part["kind"] for part in newest], ["photo"])
        self.assertIn("山下 美月", self.command("最新 知らない")[0]["text"])
        self.assertIn("/坂道 最新", self.command("帮助")[0]["text"])  # that plugin does not know the new name
        self.request("POST", "/api/qq/plugin/next", {"wait": 0, "plugin": PLUGIN | {"version": "1.5.0"}})
        self.assertIn("/46 最新", self.command("帮助")[0]["text"])
        self.assertEqual(self.request("GET", "/api/qq")["command"], "/46")
        self.assertTrue(self.request("GET", "/api/qq")["old_plugin"])
        ours = qq_bot.version_of_plugin(server.RESOURCE_ROOT / "astrbot-plugin")
        self.request("POST", "/api/qq/plugin/next", {"wait": 0, "plugin": PLUGIN | {"version": ours}})
        self.assertFalse(self.request("GET", "/api/qq")["old_plugin"])

        self.request("POST", "/api/qq", {"send_media": False})
        newest = self.command("最新")
        self.assertEqual([part["kind"] for part in newest], ["text"])
        self.assertIn("照片可在程序里查看", newest[0]["text"])

    def test_a_record_that_does_not_exist_is_not_sent_again(self):
        for number in (12345, 10**30):  # the second one is larger than any number of the database
            self.assertIn("不存在", self.request("POST", "/api/qq", {"retry": number}, 400)["error"])

    def test_a_chat_says_whom_it_wants(self):
        self.command("订阅")
        self.assertIn("等待允许", self.command("只看 山下")[0]["text"])
        self.request("POST", "/api/qq", {"umo": GROUP, "action": "on"})
        self.assertIn("所有成员", self.command("只看")[0]["text"])
        self.assertIn("没有找到“ナナシ”，这次没有改", self.command("只看 井上 ナナシ")[0]["text"])
        self.assertEqual(server.QQ_BOT.chosen(), {})
        self.assertIn("只发 井上 和 的消息和博客", self.command("只看 井上")[0]["text"])
        self.assertIn("这里只收 井上 和 的消息", self.command("只看")[0]["text"])
        server.queue_for_qq("nogizaka", self.group, self.message)  # of somebody else
        self.assertEqual(server.QQ_BOT.status()["counts"], {})
        self.assertIn("山下 美月", self.command("最新")[0]["text"])  # who can still be asked for
        self.assertIn("所有成员", self.command("只看 全部")[0]["text"])
        self.assertEqual(server.QQ_BOT.chosen(), {})
        status = self.request("POST", "/api/qq", {"umo": GROUP, "only": ["山下 美月"]})
        self.assertEqual(status["chats"][0]["only"], ["山下 美月"])
        server.queue_for_qq("nogizaka", self.group, self.message)
        self.assertEqual(server.QQ_BOT.status()["counts"], {"waiting": 1})

    def test_the_dates_of_the_day_go_out_once_every_morning(self):
        self.command("订阅")
        self.request("POST", "/api/qq", {"umo": GROUP, "action": "on"})
        self.request("POST", "/api/qq", {"morning": "25"}, status=400)
        self.assertEqual(self.request("POST", "/api/qq", {"morning": "8"})["morning"], "8")
        asked, brings = [], [[]]
        eight = datetime.now(BEIJING).replace(hour=8, minute=0).timestamp()
        server.QQ_BOT.clock = lambda: eight
        dates = server.MorningDates()

        def morning(names):
            asked.append(names)
            return brings[0]

        with (
            patch.object(server.SCHEDULE, "refresh_soon", lambda service: False),
            patch.object(server.QQ_ANSWERS, "morning", morning),
        ):
            dates.look(eight - HOUR)
            self.assertEqual(asked, [])
            dates.look(eight)
            brings[0] = text("早上好！")
            dates.look(eight + 60)  # there was nothing a minute ago, which is not looked up all the time
            self.assertEqual(asked, [[]])
            server.QQ_BOT.choose_members(GROUP, ["井上 和"])
            dates.look(eight + 1900)
            dates.look(eight + 1960)
        self.assertEqual(asked, [[], ["井上 和"]])
        job = self.request("POST", "/api/qq/plugin/next", {"wait": 0, "plugin": PLUGIN})["job"]
        self.assertEqual(job["text"], "早上好！")
        self.assertRegex(job["article"], r"^morning:\d{4}-\d\d-\d\d$")

    def test_a_photo_that_is_not_kept_here_can_be_fetched_by_the_plugin(self):
        self.command("订阅")
        self.request("POST", "/api/qq", {"umo": GROUP, "action": "on"})
        (self.root / "nogizaka" / "group-7" / "media" / "1_file.jpg").unlink()
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(server.QQ_ANSWERS, "folder", Path(folder).resolve() / "qq-files"),
            patch.object(server.ORGANIZER, "media", return_value=(b"from the site", "image/jpeg")),
        ):
            part = self.command("今天 照片")[0]
            self.assertRegex(part["url"], r"^/qq-file/[0-9a-f]{32}\.jpg$")
            self.assertEqual(self.request("GET", part["url"]), b"from the site")
            self.request("GET", "/qq-file/" + "0" * 32 + ".jpg", status=404)

    def test_nothing_is_given_to_a_plugin_that_went_away(self):
        self.command("订阅")
        self.request("POST", "/api/qq", {"umo": GROUP, "action": "on"})
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port)
        connection.request("POST", "/api/qq/plugin/next", json.dumps({"wait": 20, "plugin": PLUGIN}))
        while not server.QQ_BOT.waiting:
            time.sleep(0.01)
        connection.close()
        server.queue_for_qq("nogizaka", self.group, self.message)
        while server.QQ_BOT.waiting:
            time.sleep(0.01)
        self.assertEqual(server.QQ_BOT.status()["counts"], {"waiting": 1})

    def test_status_names_a_site_that_needs_attention(self):
        watcher = type("Watcher", (), {})()
        watcher.status = lambda: {
            "running": True,
            "last_cycle_finished": "2026-12-23T04:00:00Z",
            "services": {"nogizaka": {"last_error": "需要重新登录"}, "hinatazaka": {"last_error": ""}},
        }
        with patch.object(server, "get_background_watcher", return_value=watcher):
            text = server.qq_status_text()
        self.assertIn("12-23 12:00", text)
        self.assertIn("乃木坂46", text)
        self.assertNotIn("日向坂46", text)

    def test_websites_cannot_use_it(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port)
        connection.request("POST", "/api/qq", "{}", {"Origin": "https://example.com"})
        self.assertEqual(connection.getresponse().status, 403)
        connection.close()

    def parcels(self, *umos):
        """A finished ZIP in the pack window, and chats it might go to."""
        desk = packs.PackDesk(self.root / "packs", lambda: None)
        parcels = qq_parcels.Parcels(self.root / "parcels", server.QQ_BOT)
        parcels.arrived = desk.was_saved
        for name, value in (("PACKS", desk), ("QQ_PARCELS", parcels)):
            patcher = patch.object(server, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for umo in umos:
            server.QQ_BOT.request_chat(umo, "我的 QQ" if "Friend" in umo else "群", "qq_official", "friend")
            server.QQ_BOT.change_chat(umo, "on")
        job = desk.begin("messages", "消息图片 2026-12", "山下 美月", by_member=False, by_month=False)
        for day in range(1, 5):
            desk.add_page(job["id"], member="山下 美月", day=f"2026-12-0{day}", part=1, parts=1, suffix=".png", data=bytes([day]) * 1000)
        return desk.finish(job["id"])

    def ask_next(self, plugin=ABLE, **more):
        return self.request("POST", "/api/qq/plugin/next", {"wait": 0, "plugin": plugin} | more)["job"]

    def until(self, state):
        end = time.monotonic() + 10
        while (sent := self.request("GET", "/api/pack")["qq"]["sent"])["state"] != state:
            self.assertLess(time.monotonic(), end, sent)
            time.sleep(0.01)
        return sent

    def test_a_zip_goes_to_a_private_chat(self):
        ready = self.parcels(GROUP, PRIVATE)
        self.ask_next()
        about = self.request("GET", "/api/pack")["qq"]
        self.assertEqual(about, {"chats": [{"umo": PRIVATE, "label": "我的 QQ", "problem": ""}], "sent": None})
        wish = {"action": "qq", "id": ready["id"], "umo": PRIVATE}
        self.request("POST", "/api/pack", wish | {"umo": GROUP}, 400)  # what the members write is paid for
        self.request("POST", "/api/pack", wish | {"id": "0"}, 400)
        self.assertIn(self.request("POST", "/api/pack", wish)["qq"]["sent"]["state"], {"cutting", "sending"})
        self.until("sending")
        self.request("POST", "/api/pack", wish, 400)  # it is on its way
        job = self.ask_next()
        self.assertEqual((job["kind"], job["name"], job["text"]), ("file", "山下 美月 消息图片 2026-12.zip", ""))
        self.assertRegex(job["url"], r"^/qq-file/[0-9a-f]{32}\.zip$")
        self.assertEqual(server.for_remote_plugin(job)["path"], "")
        self.request("POST", "/api/pack", {"action": "forget"})  # somebody makes another one in the meantime
        with zipfile.ZipFile(BytesIO(self.request("GET", job["url"]))) as archive:
            self.assertEqual(len(archive.namelist()), 4)
        self.request("POST", "/api/qq/plugin/result", {"id": job["id"], "ok": True})
        self.assertEqual(list((self.root / "parcels").iterdir()), [])

    def test_a_large_one_goes_in_pieces(self):
        ready = self.parcels(PRIVATE)
        small = ABLE | {"robots": [{"id": "qqbot", "name": "qq_official", "files": 2500}]}
        self.ask_next(small)
        self.request("POST", "/api/pack", {"action": "qq", "id": ready["id"], "umo": PRIVATE})
        self.assertEqual(self.until("sending")["total"], 2)
        names = []
        for left in (1, 0):
            job = self.ask_next(small)
            names.append(job["name"])
            self.assertLess(Path(job["path"]).stat().st_size, 2500)
            self.request("POST", "/api/qq/plugin/result", {"id": job["id"], "ok": True})
            self.assertEqual(self.request("GET", "/api/pack")["qq"]["sent"]["done"], 2 - left)
        self.assertEqual(names, [f"山下 美月 消息图片 2026-12 第{number}份，共2份.zip" for number in (1, 2)])
        status = self.request("GET", "/api/pack")
        self.assertEqual((status["qq"]["sent"]["state"], bool(status["ready"]["saved"])), ("sent", True))
        self.assertEqual(list((self.root / "parcels").iterdir()), [])

    def test_why_a_zip_cannot_go(self):
        ready = self.parcels()
        self.assertIsNone(self.request("GET", "/api/pack")["qq"])  # nobody uses QQ
        server.QQ_BOT.request_chat(PRIVATE, "我的 QQ", "qq_official", "friend")
        server.QQ_BOT.change_chat(PRIVATE, "on")

        def problem(plugin):
            if plugin:
                self.ask_next(plugin)
            return self.request("GET", "/api/pack")["qq"]["chats"][0]["problem"]

        self.assertIn("没有连上", problem(None))
        self.assertIn("插件是旧版", problem(PLUGIN))
        self.assertIn("不在线", problem(ABLE | {"robots": []}))
        self.assertIn("4.28", problem(ABLE | {"robots": [{"id": "qqbot", "name": "qq_official", "files": 100}]}))
        with patch.object(qq_parcels, "MOST_FILES", 0):
            self.assertIn("太大了", problem(ABLE))
            self.request("POST", "/api/pack", {"action": "qq", "id": ready["id"], "umo": PRIVATE}, 400)
        self.assertEqual(problem(ABLE), "")

    def test_a_zip_that_did_not_arrive(self):
        ready = self.parcels(PRIVATE)
        self.ask_next()
        self.request("POST", "/api/pack", {"action": "qq", "id": ready["id"], "umo": PRIVATE})
        self.until("sending")
        job = self.ask_next()
        self.request("POST", "/api/qq/plugin/result", {"id": job["id"], "ok": False, "error": "quota 40093002"})
        sent = self.until("failed")
        self.assertIn("额度已经用完", sent["words"])
        self.assertEqual(list((self.root / "parcels").iterdir()), [])
        self.assertFalse(self.request("GET", "/api/pack")["ready"]["saved"])
        self.request("POST", "/api/pack", {"action": "qq", "id": ready["id"], "umo": PRIVATE})  # once more
        self.until("sending")

    def test_no_room_to_cut_it(self):
        ready = self.parcels(PRIVATE)
        self.ask_next()
        with patch.object(qq_parcels, "cut", side_effect=OSError("full")), patch.object(server.QQ_BOT, "file_bytes", lambda umo: 1000):
            self.request("POST", "/api/pack", {"action": "qq", "id": ready["id"], "umo": PRIVATE})
            self.assertIn("写不进硬盘", self.until("failed")["words"])
        self.assertEqual(list((self.root / "parcels").iterdir()), [])

    def test_plugin_file_is_what_astrbot_expects(self):
        with zipfile.ZipFile(BytesIO(self.request("GET", "/api/qq/plugin.zip"))) as archive:
            names = set(archive.namelist())
            metadata = archive.read(f"{qq_bot.PLUGIN_NAME}/metadata.yaml").decode()
            code = archive.read(f"{qq_bot.PLUGIN_NAME}/main.py").decode()
        own = {name for name in names if "/answering/" not in name}  # the rest is in tests/test_qq_copy.py
        files = ("main.py", "link.py", "copies.py", "reading.py", "others.py", "metadata.yaml", "_conf_schema.json")
        self.assertEqual(own, {f"{qq_bot.PLUGIN_NAME}/{name}" for name in files})
        self.assertIn(f"name: {qq_bot.PLUGIN_NAME}", metadata.splitlines())
        version = code.split('VERSION = "')[1].split('"')[0]
        self.assertIn(f'version: "{version}"', metadata)


if __name__ == "__main__":
    unittest.main()
