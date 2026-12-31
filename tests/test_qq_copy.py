"""The compressed copy on another machine: complete, small, and as good an answer as the program's own."""

import asyncio
import bz2
import importlib
import importlib.util
import io
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import types
import unittest
import zipfile
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import qq_bot
import qq_copy
import server
from answering import basics, kept
from answering.answers import QqAnswers
from answering.official import read_nogizaka
from answering.feeds import stable_entry_id
from answering.basics import JAPAN, DownloadError, format_timestamp, parse_timestamp

sys.path.insert(0, str(Path(__file__).parent))
from test_articles import article
from test_qq_answers import ALONE, GROUP, Site, day, moment, official_page, on_the_site
from test_site_server import SiteCase

WITH_PILLOW = importlib.util.find_spec("PIL") is not None
NOTE = re.compile(r"\n*（电脑没连上[^）]*）")


def jpeg(colour=(200, 120, 160), size=(1600, 1200)):
    from PIL import Image

    buffer = io.BytesIO()
    Image.effect_noise(size, 40).convert("RGB").save(buffer, "JPEG", quality=92) if colour is None else Image.new(
        "RGB", size, colour
    ).save(buffer, "JPEG")
    return buffer.getvalue()


class CopyCase(SiteCase):
    """The program's part, with messages, blogs, news and dates."""

    def setUp(self):
        super().setUp()
        self.mode, self.chats, self.media = "text", [GROUP], True
        self.copy = self.new_copy()
        self.addCleanup(lambda: self.copy.thread and self.copy.thread.join(10))
        this_year = datetime.now(JAPAN).year
        for number, (published, text, kind, zh) in enumerate((
            (f"{this_year - 2}-03-05T01:00:00Z", "二年前", "text", ""),
            (f"{this_year - 1}-06-01T01:00:00Z", "%%%、写真だよ", "picture", "%%%，是照片哦"),
            (f"{this_year - 1}-12-31T14:59:59Z", "大晦日", "text", "除夕"),
            (f"{this_year - 1}-12-31T15:00:00Z", "元旦", "text", "新年"),
            (moment(3, "10:00"), "声", "voice", ""),
            (moment(1, "10:05"), "%%%、おはよう", "text", "%%%，早上好"),
            (moment(1, "23:59"), "クリスマス", "picture", ""),
            (moment(0, "00:01"), "今日も", "video", "今天也是"),
        ), 1):
            self.save(1, number, published, text, kind, zh=zh)
        self.save(2, 20, moment(1, "11:00"), "井上です", name="井上 和")
        self.feeds["nogizaka:blog"] += [article(3, member="井上和", title="雪", days=1, images=2)]
        self.manager.check(self.manager.settings())

    def new_copy(self):
        return qq_copy.QqCopy(
            self.root / "state" / "qq-copy", library=lambda: self.library, article_store=lambda: self.manager.store.path,
            schedule=lambda: server.SCHEDULE, upcoming=server.upcoming,
            settings=lambda: {
                "mode": self.mode, "chats": self.chats, "send_media": self.media,
                "template": server.DEFAULT_TEMPLATE_SETTINGS.public(),
            },
            checked=lambda: "2026-12-29T05:05:00+00:00", changed=lambda: None,
        )

    def save(self, group, number, published_at, text="", kind="text", name="山下 美月", zh=""):
        archive = self.root / "downloads" / "nogizaka" / f"group-{group}"
        (archive / "metadata").mkdir(parents=True, exist_ok=True)
        (archive / "group.json").write_text(json.dumps({"id": group, "name": name}), encoding="utf-8")
        message = {"id": number, "type": kind, "text": text, "translation_zh": zh, "published_at": published_at}
        if kind != "text":
            message["file"] = "https://example.com/a"
        (archive / "metadata" / f"{number}.json").write_text(json.dumps(message), encoding="utf-8")

    def keep(self, number, data, folder="media", group=1, end=".jpg"):
        place = self.root / "downloads" / "nogizaka" / f"group-{group}" / folder
        place.mkdir(exist_ok=True)
        (place / f"{number}{'_file' if folder == 'media' else ''}{end}").write_bytes(data)

    def pack(self):
        self.copy._update()
        return kept.Kept(self.copy.folder, self.copy.stamp, lambda url: (b"picture", "image/png"))


class SameAnswerTests(CopyCase):
    def robots(self):
        state, folder = self.pack(), self.root / "state"
        self.site = Site()
        settings = {
            "write": server.telegram_message_text, "status": lambda: "", "with_media": lambda: self.media,
            "receiving": lambda: True, "available": lambda item: item["type"] != "video",
        }
        return QqAnswers(
            library=lambda: self.library, organizer=lambda: self.site, articles=lambda: self.manager,
            schedule=lambda: server.SCHEDULE, upcoming=server.upcoming, folder=folder / "one", **settings,
        ), QqAnswers(
            library=lambda: state, organizer=lambda: self.site, articles=lambda: kept.KeptArticles(state),
            schedule=lambda: state, upcoming=state.upcoming, folder=folder / "two", **settings,
        )

    def test_the_answers_are_the_same(self):
        year = datetime.now(JAPAN).year
        self.announce_officially(time="00:01")
        shown = patch.object(self.manager, "picture", lambda *_, **__: (b"picture", "image/png"))
        shown.start()
        self.addCleanup(shown.stop)
        # What is not there yet is looked up and translated by each side in its own way.
        self.manager.old_blogs.look_up = lambda *_, **__: ""
        self.manager.translates = lambda entry_id: False
        here, there = self.robots()
        for text in (
            "最新", "最新 山下", "最新 山下 3", "最新 50", "井上", "今天", "昨天", "昨天 山下", "今天 井上", "明天 井上", day(3)[5:],
            f"{year - 1}-12-31", f"{year}-01-01", f"{year - 2}-01-01到{year}-01-02", "照片", "照片 山下 5", "昨天 照片", "语音",
            "视频", "搜索 早上", "搜索 おはよう", "搜索 照片", "搜索 ねこ", "那年今天", "成员", "帮助", "", "最新 山田", "2-30", "你好呀",
            "博客", "博客 井上", "博客 井上 2篇", "第1篇", "博客 山田", "博客 昨天", "博客 搜索 雪", "博客 井上 雪", "博客 井上 圣诞", "搜索 博客 雪", "第1篇", "更多", "拼图", "原图", "译文", "博客 最早", "博客 なぎちゃん", "博客 5期 昨天", "最新 最早 山下", "新闻", "新闻 3篇", "第2篇", "新闻 本周",
            "日程", "日程 今天", "日程 明天", f"日程 {self.day}", "日程 今天 山田", "更多",
        ):
            for umo in (GROUP, ALONE):
                with self.subTest(text=text, umo=umo):
                    one, two = here.answer(umo, text), there.answer(umo, text)
                    self.assertEqual([(part["kind"], part["text"]) for part in two], [(part["kind"], part["text"]) for part in one])

    def test_news_of_one_day_keep_their_order(self):
        """The official sites say on which day, but not at what time."""
        for number, service in enumerate(("hinatazaka", "nogizaka", "hinatazaka", "nogizaka", "hinatazaka"), 51):
            self.feeds.setdefault(f"{service}:news", []).append(
                article(number, title="お知らせ") | {"publishedAt": "2026-01-05T15:00:00Z"}
            )
            self.manager.check(self.manager.settings())
        here, there = self.robots()
        for text in ("新闻 2026-01-06", "第2篇", "新闻 2026-01-06 3篇", "第3篇", "新闻 搜索 お知らせ"):
            with self.subTest(text=text):
                one, two = here.answer(GROUP, text), there.answer(GROUP, text)
                self.assertEqual([part["text"] for part in two], [part["text"] for part in one])
                self.assertIn("お知らせ", one[0]["text"])

    def test_a_day_in_other_years(self):
        now = datetime.now(JAPAN)
        if (now.month, now.day) == (2, 29):
            self.skipTest("this day is in no other year")
        for back in (1, 3):
            self.save(1, 100 + back, format_timestamp(now.replace(year=now.year - back, hour=9)), f"{back}年前だよ")
        here, there = self.robots()
        self.assertIn("3年前だよ", there.answer(GROUP, "那年今天")[0]["text"])
        self.assertEqual(there.answer(GROUP, "那年今天")[0], here.answer(GROUP, "那年今天")[0])


class PackingTests(CopyCase):
    def files(self):
        return {path.name for path in self.copy.folder.glob("*.bz2")}

    def blocks(self, state, group=1):
        return next(member["blocks"] for member in state.contents["members"] if member["group"] == group)

    def test_years_that_are_over_are_one_block(self):
        year = datetime.now(JAPAN).year
        blocks = self.blocks(self.pack())
        self.assertLessEqual({f"{year - 2}", f"{year - 1}", f"{year}-01", day()[:7]}, set(blocks))
        self.assertNotIn(f"{year - 1}-06", blocks)

    def test_only_what_changed_is_made_again(self):
        before = self.pack()
        files = self.files()
        self.assertEqual(self.pack().name, before.name)
        self.assertEqual(self.files(), files)
        self.save(1, 9, moment(0, "00:02"), "もう一つ")
        after = self.pack()
        old, new = self.blocks(before), self.blocks(after)
        self.assertEqual({name for name in new if new[name] != old.get(name)}, {day()[:7]})
        self.assertEqual(self.blocks(before, 2), self.blocks(after, 2))
        # The month before the change, its successor, and the two lists.
        self.assertLessEqual(len(self.files() - files), 3)
        self.assertLessEqual(before.blocks(), {name[:-4] for name in self.files()})  # may be on its way right now
        self.save(1, 10, moment(0, "00:03"), "三つ")
        self.pack()
        self.assertNotIn(f"{before.name}.bz2", self.files())

    def test_nothing_is_read_twice_without_a_reason(self):
        self.pack()
        with patch.object(qq_copy, "SETTLE_NS", 0):
            self.pack()
            with patch.object(self.copy, "_member", side_effect=AssertionError("read again")):
                with patch.object(self.copy, "_articles_of", side_effect=AssertionError("read again")):
                    self.pack()

    def test_what_version_1_20_packed_is_packed_again_once(self):
        first = self.pack().contents["articles"]
        path = self.copy.folder / "state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        del state["packed_as"]
        path.write_text(json.dumps(state), encoding="utf-8")
        with patch.object(self.copy, "_articles_of", wraps=self.copy._articles_of) as packed:
            self.assertEqual(self.pack().contents["articles"], first)
            self.assertGreater(packed.call_count, 0)
            packed.reset_mock()
            self.pack()
            self.assertEqual(packed.call_count, 0)

    def test_a_translation_and_a_favourite_arrive(self):
        self.pack()
        self.save(1, 3, f"{datetime.now(JAPAN).year - 1}-12-31T14:59:59Z", "大晦日", zh="年三十")
        self.library.favorites.set("nogizaka:1:3", True)
        state = self.pack()
        block = state.read(self.blocks(state)[f"{datetime.now(JAPAN).year - 1}"])
        found = {item["id"]: item for item in kept.unpack_messages(block)}
        self.assertEqual((found[3]["translation_zh"], found[3]["favorite"], found[2]["favorite"]), ("年三十", True, False))

    def test_blocks_that_were_deleted_or_damaged(self):
        state = self.pack()
        lost = self.blocks(state)[day()[:7]]
        state.path(lost).unlink()
        self.assertTrue(self.pack().path(lost).is_file())
        data = state.path(lost).read_bytes()
        for wrong in (data[:-9], b"", b"<html>", data[:40] + bytes([data[40] ^ 1]) + data[41:]):
            with self.assertRaises(ValueError):
                kept.unpacked(wrong, lost)
        with self.assertRaises(ValueError):
            kept.unpacked(data, state.name)
        (self.copy.folder / "state.json").write_text("{", encoding="utf-8")
        self.assertEqual(self.pack().name, state.name)

    def test_what_the_user_has_to_do_with_the_ticket_shop_stays_here(self):
        secret = {"day": day(-1), "time": "", "official": {"id": "x", "signup": {}, "title": "私の応募"}}
        with patch.object(self.copy, "upcoming", lambda *_: [secret]):
            state = self.pack()
        self.assertNotIn("私の応募", json.dumps(state.read(state.contents["dates"]), ensure_ascii=False))

    def test_only_files_of_messages_can_be_fetched(self):
        self.keep(2, b"small", "small")
        self.keep(5, b"voice", end=".m4a")
        self.mode = "all"
        state = self.pack()
        self.assertEqual(self.copy.file(f"/qq-copy/{state.name}").read_bytes()[:3], b"BZh")
        self.assertEqual(self.copy.file("/qq-copy/nogizaka/1/2").read_bytes(), b"small")
        self.assertEqual(self.copy.file("/qq-copy/nogizaka/1/5").read_bytes(), b"voice")
        for url in (
            "/qq-copy/nogizaka/1/7", "/qq-copy/nogizaka/9/2", "/qq-copy/../qq-bot.sqlite3", "/qq-copy/state.json",
            "/qq-copy/" + "0" * 32, "/qq-copy/keyaki/1/2", "/qq-copy/nogizaka/1/2/../../x",
        ):
            with self.subTest(url), self.assertRaises(DownloadError):
                self.copy.file(url)
        self.mode = "text"
        with self.assertRaises(DownloadError):
            self.copy.file("/qq-copy/nogizaka/1/2")

    @unittest.skipUnless(WITH_PILLOW, "needs Pillow")
    def test_a_photo_is_made_smaller_on_the_way(self):
        original = jpeg(None)
        self.keep(2, original)
        self.mode = "all"
        self.pack()
        self.assertLess(len(self.copy.file("/qq-copy/nogizaka/1/2")), len(original) / 2)

    def test_the_program_says_what_is_new(self):
        done = threading.Event()
        self.copy.changed = done.set
        self.assertIsNone(self.copy.news())
        self.assertTrue(done.wait(20))
        news = self.copy.news()
        self.assertEqual(news, {"stamp": self.copy.stamp, "checked": "2026-12-29T05:05:00+00:00"})
        self.copy.thread.join(20)
        self.mode = "off"
        self.assertEqual(self.copy.news(), {"stamp": ""})
        self.assertFalse(self.copy.folder.exists())

    def test_it_is_small(self):
        """Texts that do not repeat, as members write them: letters are drawn by how often they occur."""
        import random

        rng = random.Random(46)
        letters = "のいてしなたにとるかをがすでっんまはきらもこうれさくりだあけそどせめおえみよつやわちゃろびひ今日見楽気会思時間笑好写真撮影歌衣装最近食早寝仕事電車空雪冬春夏"
        weights = [1 / (place + 4) for place in range(len(letters))]
        rows, at = [], parse_timestamp("2025-01-01T00:00:00Z")
        for number in range(1500):
            at += timedelta(seconds=rng.randrange(60, 30_000))
            words = "".join(rng.choices(letters, weights, k=rng.randrange(10, 120)))
            rows.append({"id": 5 * number, "published_at": format_timestamp(at), "type": "text", "text": words, "translation_zh": words[::-1], "favorite": False, "said": ""})
        raw = sum(len(json.dumps(row, ensure_ascii=False).encode()) for row in rows)
        block = kept.as_bytes(kept.pack_messages(rows))
        self.assertLess(len(kept.packed(block)), raw / 3)
        self.assertEqual([row["text"] for row in kept.unpack_messages(json.loads(block))], [row["text"] for row in rows])


class Program:
    """What the plugin's fetch() reaches; it can be cut off and counts what was asked."""

    def __init__(self, copy):
        self.copy, self.asked, self.away = copy, [], lambda url: False

    async def fetch(self, url, path, seconds):
        self.asked.append(url)
        if self.away(url):
            raise ConnectionError("gone")
        try:
            found = self.copy.file(url)
        except DownloadError as exc:
            raise RuntimeError(str(exc)) from exc
        Path(path).write_bytes(found if isinstance(found, bytes) else found.read_bytes())


class PluginCase(CopyCase):
    """The plugin's part, taken from the plugin file as AstrBot unpacks it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.place = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls.place.cleanup)
        with zipfile.ZipFile(io.BytesIO(qq_bot.plugin_archive(server.RESOURCE_ROOT / "astrbot-plugin"))) as archive:
            archive.extractall(cls.place.name)
        package = types.ModuleType("plugin_in_astrbot")  # without main.py, which needs all of AstrBot
        package.__path__ = [str(Path(cls.place.name) / qq_bot.PLUGIN_NAME)]
        import logging

        api = types.ModuleType("astrbot.api")
        api.logger = logging.getLogger("astrbot-test")
        api.logger.addHandler(logging.NullHandler())
        api.logger.propagate = False
        with patch.dict(sys.modules, {"astrbot": types.ModuleType("astrbot"), "astrbot.api": api, "plugin_in_astrbot": package}):
            cls.module = importlib.import_module("plugin_in_astrbot.copies")
            cls.reading = importlib.import_module("plugin_in_astrbot.reading")

    def setUp(self):
        super().setUp()
        self.program = Program(self.copy)
        self.folder = self.root / "vps" / "copy"
        self.plan = None  # what an older program does not say
        self.pages, self.looked = {}, []  # of the official blogs
        self.there = self.start()

    def start(self):
        there = self.module.Copy(self.folder, self.program.fetch, self.heard)
        there.others.sites.read = lambda address: self.looked.append(address) or official_page(self.pages, address)
        there.others.sites.pause = 0
        there.load()
        return there

    async def heard(self, report):
        self.reported = report

    def sync(self, there=None):
        there = there or self.there
        self.copy._update()

        async def run():
            there.retry_at = 0
            news = {"stamp": self.copy.stamp, "checked": self.copy.until} | ({"feeds": self.plan} if self.plan else {})
            await there.heard(news)
            if there.task:
                await asyncio.gather(there.task, return_exceptions=True)
            await there.heard(news)

        asyncio.run(run())
        return there.report()

    def ask(self, text, umo=GROUP, there=None):
        return (there or self.there).answer(umo, text)


class PluginTests(PluginCase):
    def test_it_answers_alone(self):
        self.assertIsNone(self.ask("最新"))
        report = self.sync()
        self.assertTrue(report["ready"] and report["finished"])
        self.assertGreater(report["bytes"], 1000)
        self.assertEqual(self.reported, report)
        text = self.ask("昨天 山下")[0]["text"]
        self.assertIn("你，早上好", text)
        self.assertTrue(text.endswith("（电脑没连上，存到 12/29 13:05 北京时间）"), text)
        self.assertIn("照片、视频和语音可在程序里查看", text)
        again = self.start()  # AstrBot was restarted while the program is away
        self.assertEqual(self.ask("昨天 山下", there=again)[0]["text"], text)
        self.assertIn("消息 9 条", self.ask("状态")[0]["text"])

    def test_a_program_that_packs_differently(self):
        self.sync()
        before = self.ask("最新")
        with patch.object(kept, "FORMAT", kept.FORMAT + 1):
            report = self.sync()
            self.assertIn("重新保存、安装", report["problem"])
            self.assertFalse(report["finished"])
            self.assertEqual(self.ask("最新"), before)  # what it had is still good
            with patch.object(self.module.kept, "FORMAT", kept.FORMAT):  # the newer plugin
                there = self.start()
                self.assertIsNone(self.ask("最新", there=there))
                self.assertTrue(self.sync(there)["finished"])
                self.assertEqual(self.ask("最新", there=there), before)

    def test_only_chats_that_are_allowed_get_an_answer(self):
        self.sync()
        self.assertIsNone(self.ask("最新", ALONE))
        self.assertIsNone(self.ask("订阅"))
        self.chats = [ALONE]
        self.sync()
        self.assertIsNone(self.ask("最新"))
        self.assertIsNotNone(self.ask("最新", ALONE))

    def test_only_what_is_new_is_fetched(self):
        self.sync()
        self.program.asked.clear()
        self.sync()
        self.assertEqual(self.program.asked, [])
        self.save(1, 9, moment(0, "00:02"), "もう一つ")
        self.sync()
        self.assertLessEqual(len(self.program.asked), 3)
        self.assertIn("もう一つ", self.ask("最新")[0]["text"])

    def test_a_connection_that_breaks_off(self):
        self.program.away = lambda url: len(self.program.asked) > 4
        self.assertFalse(self.sync()["ready"])
        self.assertIsNone(self.ask("最新"))
        here = {f"/qq-copy/{path.stem}" for path in self.there.blocks.glob("*.bz2")}
        self.assertTrue(here)
        self.program.asked.clear()
        self.program.away = lambda url: False
        self.assertTrue(self.sync()["finished"])
        self.assertFalse(here & set(self.program.asked))  # nothing twice
        self.save(1, 9, moment(0, "00:02"), "もう一つ")
        self.program.away = lambda url: True
        self.sync()
        self.assertIn("今日も", self.ask("最新")[0]["text"])  # the former state is still good

    def test_something_damaged_on_the_way_is_not_used(self):
        fetch = self.program.fetch

        async def cut(url, path, seconds):
            await fetch(url, path, seconds)
            data = Path(path).read_bytes()
            Path(path).write_bytes(data[:-5])

        self.there.fetch = cut
        report = self.sync()
        self.assertFalse(report["ready"])
        self.assertIn("没有传完整", report["problem"])
        self.there.fetch = fetch
        self.assertEqual((self.sync()["ready"], self.there.problem), (True, ""))

    def test_switched_off_nothing_stays(self):
        self.sync()
        asyncio.run(self.there.heard({"stamp": ""}))
        self.assertFalse(self.folder.exists())
        self.assertIsNone(self.ask("最新"))
        self.assertEqual((self.there.report()["ready"], self.there.report()["bytes"]), (False, 0))

    def test_an_older_program_changes_nothing(self):
        self.sync()
        asyncio.run(self.there.heard(None))
        self.assertIsNotNone(self.ask("最新"))

    def test_pictures_of_a_blog_come_from_the_site(self):
        self.sync()
        with patch.object(self.there.kept, "see", lambda url: (b"picture", "image/png")):
            parts = self.ask("博客 井上")
        self.assertEqual([part["kind"] for part in parts], ["text", "text", "photo", "photo"])
        self.assertEqual(Path(parts[2]["path"]).read_bytes(), b"picture")

    @unittest.skipUnless(WITH_PILLOW, "needs Pillow")
    def test_photos_and_voice_messages(self):
        from PIL import Image

        original = jpeg(None)
        self.keep(2, original)
        self.keep(5, b"not really a voice", end=".m4a")
        self.keep(8, b"video", end=".mp4")
        self.mode = "all"
        report = self.sync()
        self.assertEqual((report["files"], report["left"], report["finished"]), (2, 0, True))
        photo = next((self.folder / "media" / "nogizaka-1").glob("2.*"))
        self.assertLess(photo.stat().st_size, len(original) / 4)
        parts = self.ask("照片 山下 5")
        with Image.open(parts[0]["path"]) as picture:
            self.assertEqual((picture.format, max(picture.size)), ("JPEG", 1080))
        self.assertIn("照片可在程序里查看", parts[1]["text"])  # number 7 is not on the computer either
        self.assertEqual([part["kind"] for part in self.ask("语音")], ["text", "audio"])
        self.assertIn("视频可在程序里查看", self.ask("视频")[0]["text"])
        self.program.asked.clear()
        self.save(1, 9, moment(0, "00:02"), "もう一つ")
        self.sync()
        self.assertFalse([url for url in self.program.asked if "/nogizaka/" in url])
        self.mode = "text"
        self.assertEqual(self.sync()["files"], 0)
        self.assertEqual(self.ask("照片")[0]["kind"], "text")

    @unittest.skipUnless(WITH_PILLOW, "needs Pillow")
    def test_the_newest_photos_stay_when_there_is_no_more_place(self):
        for number in range(30, 36):
            self.save(1, number, moment(40 - number, "09:00"), "", "picture")
            self.keep(number, jpeg(None, (600, 400)))
        self.mode = "all"
        self.sync()
        folder = self.folder / "media" / "nogizaka-1"
        sizes = {int(path.stem): path.stat().st_size for path in folder.iterdir()}
        self.assertEqual(set(sizes), set(range(30, 36)))
        with patch.object(self.module, "MOST_BYTES", sizes[35] + sizes[34] + 10):
            self.save(1, 9, moment(0, "00:02"), "もう一つ")
            report = self.sync()
        self.assertEqual({int(path.stem) for path in folder.iterdir()}, {34, 35})
        self.assertTrue(report["full"] and report["finished"])
        with patch.object(self.module.shutil, "disk_usage", return_value=types.SimpleNamespace(free=1 << 20)):
            report = self.sync(self.start())
        self.assertIn("硬盘", report["problem"])
        self.assertTrue(report["ready"])

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_a_voice_message_becomes_small(self):
        import subprocess

        source = self.root / "voice.m4a"
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "anoisesrc=d=5:c=pink", "-c:a", "aac", "-b:a", "128k", str(source)],
            check=True, capture_output=True,
        )
        size = source.stat().st_size
        shrunk = asyncio.run(self.module.shrink_voice(source))
        self.assertEqual(shrunk.suffix, ".ogg")
        self.assertLess(shrunk.stat().st_size, size / 3)


class FeedTests(PluginCase):
    """The plugin reads blogs and news itself while the program is away."""

    def setUp(self):
        super().setUp()
        sources = ("nogizaka:blog", "nogizaka:news")
        self.plan = {
            "feeds": [[source, f"https://rss.example.test/{source}?key=geheim"] for source in sources],
            "every": 300, "forward": list(sources), "chats": {GROUP: "group"},
        }
        self.trouble, self.times = None, 0
        shown = patch.object(self.reading, "fetch_feed", self.answer_feed)
        shown.start()
        self.addCleanup(shown.stop)
        self.sync()

    def answer_feed(self, url, *, own_server, seen):
        self.assertTrue(own_server)
        self.times += 1
        if self.trouble:
            raise self.trouble
        entries = self.feeds[url.partition("test/")[2].partition("?")[0]]
        if seen.get("digest") == repr(entries):
            return None
        seen["digest"] = repr(entries)
        return {"entries": entries}

    def publish(self, *entries, source="nogizaka:blog"):
        self.feeds[source] = [*entries, *self.feeds[source]]

    def read(self, there=None):
        async def run():
            reader = (there or self.there).reader
            reader.tried = float("-inf")
            reader.look(alone=True)
            await reader.task
            await asyncio.gather((there or self.there).telling, return_exceptions=True)

        asyncio.run(run())

    def next(self, there=None, ready=lambda umo: True):
        return (there or self.there).reader.next(ready)

    def test_the_newest_words_come_from_the_same_server(self):
        reader, asked = self.there.reader, threading.Event()
        lists = self.reading.OnlineWords.check.__globals__["lists"]
        self.addCleanup(lists.use, None)
        glossary, people = lists.files()
        answer = {"format": 1, "version": 5, "glossary": glossary, "people": people, "changes": {"words": {"別の": {"zh": "别的", "kind": "term"}}}}
        with patch.object(reader.words, "_ask", side_effect=lambda address, etag: (answer, '"5"')) as ask, patch.object(reader.words, "changed", lambda: lists.now().version and asked.set()):
            reader.heard(self.plan | {"lists": {"on": True, "address": "http://words.example.test:5248"}}, "a")
            self.assertTrue(asked.wait(5))
            self.assertEqual(ask.call_args.args, ("http://words.example.test:5248", ""))
            self.assertEqual(self.reading.glossary_of({}).entries["別の"].zh, "别的")
            reader.heard(self.plan | {"lists": {"on": True, "address": "http://words.example.test:5248"}}, "b")
            lists.use(None)
            self.assertEqual(self.start().reader.words.status()["version"], 5)  # after a restart as well
            reader.heard(self.plan | {"lists": {"on": False, "address": "http://words.example.test:5248"}}, "c")
            self.assertEqual(lists.now().version, 0)
            reader.heard(self.plan | {"lists": {"on": True, "address": "what is this"}}, "d")  # is only written down
        asyncio.run(reader.forget())
        self.assertFalse(reader.words.path.exists())

    def test_a_question_gets_what_the_program_has_not_seen(self):
        self.assertIn("タイトル1", self.ask("博客")[0]["text"])
        self.publish(article(21, title="夜明け", member="井上和", images=1), article(20, title="夕焼け", days=0.01))
        self.publish(article(31, title="新曲", category="release"), source="nogizaka:news")
        self.read()
        with patch.object(self.there.kept, "see", lambda url: (b"picture", "image/png")):
            whole = self.ask("博客")
        self.assertIn("夜明け21\n\n本文です。", whole[0]["text"])
        self.assertRegex(whole[0]["text"], r"（电脑没连上，\d+/\d+ \d\d:\d\d 北京时间 从 RSS 读取）$")
        self.assertEqual(Path(whole[1]["path"]).read_bytes(), b"picture")
        listed = self.ask("博客 最新 4 篇")[0]["text"]
        self.assertRegex(listed, r"(?s)1\. .*夜明け21.*2\. .*タイトル1.*3\. .*夕焼け20.*4\. ")
        third = self.ask("第 3 篇")[0]["text"]
        self.assertIn("夕焼け20", third)
        self.assertIn("从 RSS 读取", third)
        self.assertIn("新曲31", self.ask("新闻")[0]["text"])
        self.assertIn("新曲31", self.ask("新闻 新曲")[0]["text"])
        self.assertIn("夜明け21", self.ask("博客 井上")[0]["text"])
        self.assertIn("（电脑没连上，存到", self.ask("昨天 山下")[0]["text"])  # messages only come from the program
        self.assertIn("博客和新闻由服务器自己读，有新的会照常转发", self.ask("状态")[0]["text"])
        again = self.start()  # AstrBot was restarted
        self.assertIn("夜明け21", self.ask("博客", there=again)[0]["text"])

    def test_nothing_is_there_twice_once_the_program_has_it_too(self):
        self.publish(article(21, title="夜明け"))
        self.read()
        before = self.ask("博客 最新 5 篇")[0]["text"]
        self.assertIn("4 篇", before)
        self.assertIn("1. ", before.partition("夜明け21")[0])
        self.manager.check(self.manager.settings())
        self.sync()
        self.assertEqual(self.there.reader.newer("nogizaka:blog"), [])
        for _ in range(2):
            after = self.ask("博客 最新 5 篇")[0]["text"]
            self.assertIn("4 篇", after)
            self.assertIn("1. ", after.partition("中文标题")[0])  # with the translation of the program
            self.read()

    def test_an_article_the_program_knows_by_another_name(self):
        with closing(sqlite3.connect(self.manager.store.path)) as db, db:
            db.execute("UPDATE blog_entries SET entry_id = 'old', article_key = 'nogizaka46.com/7', title = '夜' WHERE entry_id = 'blog-1'")
        self.sync()
        self.feeds["nogizaka:blog"] = []
        self.publish(article(1, title="夜明け") | {"id": stable_entry_id("nogizaka46.com/7")})
        self.read()
        self.assertEqual(self.there.reader.newer("nogizaka:blog"), [])
        self.assertIsNone(self.next())

    def test_new_articles_go_to_the_chats_once(self):
        self.read()
        self.assertIsNone(self.next())  # the program has seen all of it
        self.publish(article(23, title="三"), article(22, title="二", days=0.1), article(21, title="一昨日", days=2))
        self.publish(article(31, title="新曲", category="release"), source="nogizaka:news")
        self.plan["chats"] = {GROUP: "group", ALONE: "friend"}
        self.sync()
        self.read()
        self.assertIsNone(self.next(ready=lambda umo: False))  # at night, or without a robot
        self.assertEqual(self.next(ready=lambda umo: umo == ALONE), (ALONE, "friend", "blog-22"))
        gone = []
        while found := self.next():
            gone.append(found)
            self.there.reader.mark(found[0], found[2], told=False)
        self.assertEqual(sorted(gone), sorted(
            (umo, scene, f"blog-{number}") for number in (22, 23, 31) for umo, scene in self.plan["chats"].items()
        ))
        self.assertEqual(gone[0][2], "blog-22")  # the earliest first
        again = self.start()
        self.read(again)
        self.assertIsNone(self.next(again))
        self.assertEqual(len(again.reader.untold()), 6)

    def test_only_what_is_to_be_passed_on(self):
        self.publish(article(23, title="三"))
        self.publish(article(31, title="新曲"), source="nogizaka:news")
        self.plan["forward"] = ["nogizaka:news"]
        self.sync()
        self.read()
        self.assertEqual(self.next()[2], "blog-31")
        self.plan["chats"] = {}
        self.sync()
        self.assertIsNone(self.next())

    def test_a_chat_that_only_wants_some_members(self):
        self.publish(article(23, title="三", member="井上和"), article(22, title="二", member="山下美月"))
        self.publish(article(31, title="山下美月 写真集"), article(32, title="新曲"), source="nogizaka:news")
        self.plan |= {"chats": {GROUP: "group", ALONE: "friend"}, "only": {ALONE: ["山下 美月"]}}
        self.sync()
        self.read()
        gone = set()
        while found := self.next():
            gone.add((found[0], found[2]))
            self.there.reader.mark(found[0], found[2], told=False)
        self.assertEqual({article for umo, article in gone if umo == GROUP}, {"blog-22", "blog-23", "blog-31", "blog-32"})
        self.assertEqual({article for umo, article in gone if umo == ALONE}, {"blog-22", "blog-31"})
        self.assertIn("电脑没连上，现在改不了", self.ask("只看 山下")[0]["text"])

    def test_the_dates_of_the_day_in_the_morning(self):
        eight = datetime.now(basics.BEIJING).replace(hour=8, minute=5)
        reader, name = self.there.reader, f"morning:{eight:%Y-%m-%d}"
        self.plan["morning"] = "8"
        self.sync()

        def at(moment):
            with patch.object(self.reading.time, "time", moment.timestamp):
                return reader.next_morning(lambda umo: True)

        self.assertIsNone(at(eight.replace(hour=7)))
        self.assertIsNone(at(eight.replace(hour=12)))
        self.assertEqual(at(eight), (GROUP, "group", name))
        reader.mark(GROUP, name, told=False)
        self.assertIsNone(at(eight))
        self.assertEqual(
            [(item["article"], item["member"], item["title"]) for item in reader.untold()], [(name, "日程", "今天的日程")]
        )
        self.assertEqual(self.there.morning(GROUP), [])  # there is nothing on this day
        self.announce_officially(time="00:01")
        with patch.object(qq_copy, "DATES_SECONDS", 0):
            self.sync()
        self.assertIn("CDTV", self.there.morning(GROUP)[0]["text"])

    def test_what_did_not_arrive_is_tried_again_later(self):
        self.publish(article(23, title="三"))
        self.read()
        reader, clock = self.there.reader, [1000.0]
        with patch.object(self.reading.time, "monotonic", lambda: clock[0]):
            for _ in range(3):
                self.assertEqual(self.next()[2], "blog-23")
                reader.mark(GROUP, "blog-23", told=False)
                reader.failed(GROUP, "blog-23")
                self.assertIsNone(self.next())
                self.assertEqual(reader.untold(), [])  # the program may still send it
                clock[0] += 601
            self.assertIsNone(self.next())

    def test_what_goes_to_a_chat(self):
        self.publish(article(23, title="三", text="あ" * 1600, images=2))
        self.read()
        with patch.object(self.there.kept, "see", lambda url: (b"picture", "image/png")):
            text, more, photo, second = self.there.new_article("blog-23")
        self.assertIn("【乃木坂46 Blog · 久保史緒里】\n三23\n\nあああ", text["text"])
        self.assertTrue(text["text"].endswith("あ\n（原文 1/2）"), text["text"][-60:])
        self.assertEqual((text["text"] + more["text"]).count("あ"), 1600)  # all of it
        for one in (photo, second):
            self.assertEqual((one["kind"], one["text"], Path(one["path"]).read_bytes()), ("photo", "", b"picture"))
        self.assertEqual(self.there.what_is_missing("blog-23"), "上面这篇博客没有发全，发送“/46 博客 久保史緒里”可以再看。")
        with patch.object(self.there.kept, "see", self.no_connection):
            *_, last = self.there.new_article("blog-23")  # better without the pictures than not at all
        self.assertEqual(last["text"], f"{more['text']}\n\n（这篇有 2 张照片，2 张没有取到。发送“/46 博客 久保史緒里”再看）")

    def test_the_program_does_not_send_it_again(self):
        queue = qq_bot.QqBotQueue(self.root / "qq.sqlite3")
        robots = [{"id": "qq", "name": "qq_official"}]
        for chat in (GROUP, ALONE):
            queue.request_chat(chat, "", "qq_official", "group")
            queue.change_chat(chat, "on")
        self.publish(article(23, title="三"), article(22, title="二"))
        self.read()
        self.there.reader.mark(GROUP, "blog-22", told=False)
        self.there.reader.mark(GROUP, "blog-23", told=False)
        with patch.object(server, "QQ_BOT", queue), patch.object(server, "QQ_COPY", self.copy):
            self.manager.article_ready = server.queue_article_for_qq
            self.section["sources"] = {"nogizaka:blog": {"receive": True, "qq": True}}
            self.manager.store.discover([article(22, title="二")], "nogizaka:blog", time.time())
            self.manager.check(self.manager.settings())  # one is in the queue before the plugin comes, one after
            passed_on = self.there.reader.untold()
            self.assertEqual([item["title"] for item in passed_on], ["二22", "三23"])
            ask = lambda **body: server.answer_remote_plugin(
                "next", {"plugin": {"version": "1.5.0", "robots": robots, "copy": self.there.report()}, **body}, lambda: True
            )["job"]
            sent = []
            job = ask(passed_on=passed_on)
            while job:
                sent.append((job["umo"], job["article"]))
                queue.finish(job["id"], ok=True)
                job = ask(passed_on=passed_on)  # it may say so more than once
            self.assertEqual(sorted(sent), [(ALONE, "blog-22")] * 2 + [(ALONE, "blog-23")] * 2)  # with the translation
            records = [record for record in queue.status()["records"] if record["umo"] == GROUP]
            self.assertEqual({(record["status"], record["text"]) for record in records}, {("sent", "二22"), ("sent", "三23")})
            queue.enqueue("article:blog-23", "久保史緒里", time.time(), [{"kind": "text", "text": "三", "path": ""}])
            self.assertIsNone(ask())
        self.there.reader.told(passed_on)
        self.assertEqual(self.there.reader.untold(), [])
        self.assertIsNone(self.next())

    def test_what_the_program_has_sent_is_not_sent_from_here(self):
        """It was switched off before the copy had the article."""
        self.publish(article(23, title="三"))
        self.there.reader.mark(GROUP, "blog-23", told=True)
        self.read()
        self.assertIsNone(self.next())
        self.assertEqual(self.there.reader.untold(), [])

    def test_a_server_that_cannot_be_reached(self):
        self.publish(article(23, title="三"))
        self.read()
        self.trouble = self.reading.BlogRssError("连不上 RSS 服务器")
        with self.assertLogs("astrbot-test", "WARNING") as log:
            self.read()
            self.read()
        self.assertEqual(len(log.output), 1)
        self.assertEqual((self.reported["feeds"]["reads"], self.reported["feeds"]["problem"]), (True, "连不上 RSS 服务器"))
        self.assertIn("三23", self.ask("博客")[0]["text"])  # what it had is still good
        self.assertIn("现在读不到 RSS", self.ask("状态")[0]["text"])
        self.trouble = None
        self.read()
        self.assertEqual(self.there.report()["feeds"]["problem"], "")

    def test_nothing_seems_new_before_it_was_compared(self):
        """The feeds hold what the program has sent long ago."""
        reader, known, gone = self.there.reader, self.there.reader.known, []

        def slowly(*values):
            gone.append(self.next())
            return known(*values)

        self.plan["forward"].remove("nogizaka:news")
        self.sync()
        with patch.object(reader, "known", slowly):
            self.read()
        self.assertEqual(gone, [None, None])

    def test_a_copy_that_cannot_be_read(self):
        self.publish(article(23, title="三"))
        with patch.object(self.there.reader, "known", side_effect=ValueError("damaged")), self.assertLogs("astrbot-test", "WARNING"):
            self.read()
        self.assertIn("damaged", self.reported["feeds"]["problem"])
        self.assertIsNone(self.next())
        self.read()  # the feed has not changed since, and still nothing is lost
        self.assertEqual(self.reported["feeds"]["problem"], "")
        self.assertEqual(self.next()[2], "blog-23")
        self.assertIsNone(self.next(ready=lambda umo: False))

    def test_how_often_the_feeds_are_read(self):
        reader, clock = self.there.reader, [10_000.0]

        def look(alone, after):
            clock[0] += after
            self.times = 0

            async def run():
                await reader.fresh(5) if alone is None else reader.look(alone=alone)
                if reader.task:
                    await reader.task

            reader.task = None
            asyncio.run(run())
            return self.times

        with patch.object(self.reading.time, "monotonic", lambda: clock[0]):
            self.assertEqual(look(False, 0), 2)  # at once, so that the program can say whether it works
            self.assertEqual(look(False, 1000), 0)  # the program does it now
            self.assertEqual(look(True, 0), 2)
            self.assertEqual(look(True, 299), 0)
            self.assertEqual(look(None, 0), 2)  # somebody has asked
            self.assertEqual(look(None, 59), 0)
            self.trouble = self.reading.BlogRssError("连不上 RSS 服务器")
            self.assertEqual(look(True, 300), 2)
            self.assertEqual(look(False, 599), 0)
            self.trouble = None
            self.assertEqual(look(False, 1), 2)
            self.assertEqual(look(False, 3599), 0)
            self.assertEqual(look(False, 1), 2)

    def test_a_slow_server_does_not_hold_up_an_answer(self):
        self.trouble = None
        go = threading.Event()
        self.addCleanup(go.set)
        with patch.object(self.reading, "fetch_feed", lambda *_, **__: go.wait(10) and None):
            async def run():
                started = time.monotonic()
                self.there.reader.tried = float("-inf")
                await self.there.reader.fresh(0.1)
                self.assertLess(time.monotonic() - started, 2)
                go.set()
                await self.there.reader.task

            asyncio.run(run())

    # -- blogs that are neither in the copy nor in the feeds -------------------

    def test_a_blog_of_years_ago_while_the_program_is_away(self):
        self.pages["ct="] = on_the_site(
            ("2024-05-20", "井上 和", "五月の空"), ("2023-02-01", "井上 和", "はじめまして"),
        )
        with patch.object(self.there.kept, "see", lambda url: (b"picture", "image/png")):
            found = self.ask("博客 井上 2024年5月")
        self.assertIn("五月の空の本文", found[0]["text"])
        self.assertTrue(found[0]["text"].endswith("（电脑没连上）"), found[0]["text"])
        self.assertEqual([part["kind"] for part in found], ["text", "photo"])  # nobody translates here
        self.assertIn("没有译文", self.ask("译文")[0]["text"])
        self.assertIn("はじめまして", self.ask("博客 なぎちゃん 最早")[0]["text"])
        self.assertEqual(len(self.looked), 1)
        self.assertIsNone(self.next())  # it is no news
        self.there = self.start()
        self.pages["ct="] = OSError("no connection")
        self.assertIn("五月の空の本文", self.ask("博客 井上 2024年5月")[0]["text"])  # it is kept
        self.assertIn("官网现在读不到", self.ask("博客 井上 2022年")[0]["text"])

    def test_photos_of_a_month_in_a_zip_file(self):
        self.pages["ct="] = on_the_site(("2024-05-20", "井上 和", "五月の空"), ("2024-05-03", "井上 和", "緑"), ("2023-02-01", "井上 和", "冬"))
        self.there._measure()
        size = self.there.report()["bytes"]
        with patch.object(self.there.kept, "see", lambda url: (b"picture", "image/png")):
            said, wait = self.there.answer(GROUP, "打包 井上 2024年5月", 10**6)
            parts = [wait]
            while parts[0]["kind"] == "wait":
                parts = self.there.answer(GROUP, f"打包 #{wait['text']}")
        self.assertTrue(said["text"].startswith("正在打包：井上 和 博客照片 2024-05\n"), said["text"])
        self.assertNotIn("电脑没连上", said["text"] + parts[0]["text"])
        self.assertEqual(parts[0]["text"], "打包好了：2 篇博客，2 张照片，不到 1 MB。")
        path = Path(parts[1]["path"])
        with zipfile.ZipFile(path) as archive:
            self.assertEqual(sorted(archive.namelist()), ["2024-05-03 緑_01.png", "2024-05-20 五月の空_01.png"])
        self.there._measure()
        self.assertEqual(self.there.report()["bytes"], size)  # it is no part of the copy
        self.start()  # AstrBot was restarted, and nobody comes for it any more
        self.assertFalse(path.exists())
        self.assertEqual(self.there.answer(GROUP, f"打包 #{wait['text']} 收到"), [])

    def test_what_the_copy_has_is_not_kept_twice(self):
        self.pages["ct="] = on_the_site(("2024-05-20", "井上 和", "五月の空"))
        self.ask("博客 井上 2024年5月")
        self.assertEqual(len(self.there.others.rows("nogizaka:blog")), 1)
        entries, _ = read_nogizaka(self.pages["ct="], "https://www.nogizaka46.com/")
        self.manager.store.discover(entries, "nogizaka:blog", only_new=True)
        self.sync()
        self.ask("博客 井上 2024年5月 2篇")
        self.there.others.sites.done = {}
        self.assertIn("五月の空の本文", self.ask("博客 井上 2024年5月")[0]["text"])
        self.assertEqual(self.there.others.rows("nogizaka:blog"), [])
        self.mode = "off"
        asyncio.run(self.there.heard({"stamp": ""}))
        self.assertFalse(self.there.others.path.exists())

    def test_the_key_of_the_plugin_itself(self):
        self.with_translation(())
        self.plan = {name: value for name, value in self.plan.items() if name != "translation"} | {
            "names": ["井上 和"], "glossary": {"own": [{"ja": "夜明け", "zh": "破晓", "kind": "term"}], "hidden": []},
        }
        self.there.reader.own = lambda: {
            "provider": "deepseek", "api_key": "sk-own", "model": "deepseek-flash", "base_url": "https://api.deepseek.com",
        }
        self.sync()
        self.publish(article(23, title="夜明け", member="井上 和"))
        self.read()
        self.assertEqual(self.there.reader.report()["own"], True)
        self.assertIsNone(self.next())  # it waits for its translation
        self.translate()
        self.assertEqual(self.asked[0][:2], ("blog-23", "sk-own"))
        self.assertIn("「夜明け」→「破晓」", self.asked[0][2])
        # An old blog is translated because somebody wants to read it, and only once.
        self.pages["ct="] = on_the_site(("2024-05-20", "川﨑 桜", "五月の空"))
        self.media = False
        self.sync()
        found = self.ask("博客 川崎樱 2024年5月")
        self.assertEqual([part["kind"] for part in found], ["text", "text", "then"])
        answer = self.ask(found[-1]["text"])
        self.assertTrue(answer[0]["text"].startswith("【译文】译五月の空\n\n译文 "), answer)
        self.assertNotIn("电脑没连上", answer[0]["text"])
        for thread in self.there.answers.translating.values():
            thread.join(10)  # until it is written down
        self.there = self.start()
        self.assertIn("译文 ", self.ask("博客 川崎樱 2024年5月")[1]["text"])
        self.assertEqual(len(self.asked), 2)

    # -- translating there ---------------------------------------------------

    def with_translation(self, sources=("nogizaka:blog",)):
        """What the user has switched on; the service answers here."""
        self.plan = self.plan | {"translate": list(sources), "translation": {
            "provider": "deepseek", "api_key": "sk-geheim", "model": "m", "words": {"夜明け": "破晓"}, "names": ["井上 和"],
        }}
        self.asked, self.service = [], None

        def translate(translator, entry):
            self.asked.append((entry["id"], translator.settings.api_key, translator.wording.rules(entry["title"])))
            if self.service:
                raise self.service
            return {"titleZh": f"译{entry['title']}", "bodyZh": f"译文 {entry['id']}"}

        self.enterContext(patch.object(self.reading.ArticleTranslator, "translate_article", translate))
        self.sync()

    def translate(self):
        async def run():
            reader = self.there.reader
            reader.translate()
            if reader.working:
                await reader.working
            if self.there.telling:
                await asyncio.gather(self.there.telling, return_exceptions=True)

        asyncio.run(run())

    def test_an_article_is_translated_before_it_goes_out(self):
        self.with_translation()
        self.publish(article(23, title="夜明け", member="井上 和"))
        self.publish(article(31, title="新曲", category="release"), source="nogizaka:news")
        self.read()
        self.assertEqual(self.next()[2], "blog-31")  # nobody wanted to have the news translated
        self.there.reader.mark(GROUP, "blog-31", told=False)
        self.assertIsNone(self.next())
        self.translate()
        self.assertEqual([(entry, key) for entry, key, _ in self.asked], [("blog-23", "sk-geheim")])
        self.assertIn("「夜明け」→「破晓」", self.asked[0][2])
        self.assertEqual(self.next()[2], "blog-23")
        text, translation = self.there.new_article("blog-23")
        self.assertTrue(text["text"].endswith("夜明け23\n\n本文です。"), text)
        self.assertEqual(translation["text"], "【译文】译夜明け23\n\n译文 blog-23")
        self.assertIn("译夜明け23", self.ask("博客 最新 4 篇")[0]["text"])
        self.there = self.start()
        self.read()
        self.translate()
        self.assertEqual(len(self.asked), 1)  # it is kept, also when AstrBot was restarted

    def test_a_service_that_fails_does_not_hold_anything_up_for_long(self):
        self.with_translation()
        self.publish(article(23, title="夜"))
        self.read()
        self.service = self.reading.BlogRssError("翻译 API 请求失败：HTTP 402")
        with self.assertLogs("astrbot-test", "WARNING") as log:
            for number in range(5):
                self.assertEqual(bool(self.next()), number >= 3)
                self.there.reader.failures = {name: (count, 0.0) for name, (count, _) in self.there.reader.failures.items()}
                self.translate()
        self.assertEqual((len(self.asked), len(log.output)), (3, 1))
        self.assertNotIn("sk-geheim", repr(log.output))
        self.assertEqual(self.reported["feeds"]["untranslated"], "翻译 API 请求失败：HTTP 402")
        self.assertIn("本文です。", self.there.new_article("blog-23")[0]["text"])

    def test_it_is_not_asked_again_too_soon(self):
        self.with_translation()
        self.publish(article(23, title="夜"))
        self.read()
        self.service = self.reading.BlogRssError("连不上")
        with self.assertLogs("astrbot-test", "WARNING"):
            self.translate()
            self.translate()
        self.assertEqual(len(self.asked), 1)

    def test_the_program_gets_the_translations(self):
        self.with_translation()
        self.publish(article(24, title="朝"), article(23, title="夜"))
        self.read()
        self.translate()
        given = sorted(self.there.reader.translations(), key=lambda item: item["article"], reverse=True)
        self.assertEqual([item["article"] for item in given], ["blog-24", "blog-23"])
        given[1] = given[1] | {"of": "another text"}
        translated = []
        factory = self.manager.translator_factory
        self.manager.translator_factory = lambda settings: types.SimpleNamespace(
            translate_article=lambda entry: translated.append(entry["id"]) or factory(settings).translate_article(entry)
        )
        with patch.object(server, "QQ_BOT", qq_bot.QqBotQueue(self.root / "qq.sqlite3")), patch.object(server, "QQ_COPY", self.copy):
            body = {"wait": 0, "plugin": {"version": "1.5.0", "robots": []}, "translations": given}
            server.answer_remote_plugin("next", body, lambda: True)
        self.manager.check(self.manager.settings())
        self.assertEqual(translated, ["blog-23"])  # only what was changed meanwhile
        self.assertEqual(self.manager.detail("blog-24")["translation"], "译文 blog-24")
        self.assertFalse(self.manager.detail("blog-24")["outdated"])
        self.there.reader.told([], given)
        self.assertEqual(self.there.reader.translations(), [])

    def test_without_the_switch_the_key_is_gone(self):
        self.with_translation()
        path = self.folder.with_name("feeds.json")
        self.assertIn("sk-geheim", path.read_text(encoding="utf-8"))
        self.assertNotIn("sk-geheim", repr(self.there.report()))
        self.assertTrue(self.there.report()["feeds"]["translates"])
        self.plan = {name: value for name, value in self.plan.items() if not name.startswith("translat")}
        self.sync()
        self.assertNotIn("sk-geheim", path.read_text(encoding="utf-8"))
        self.assertFalse(self.there.report()["feeds"]["translates"])

    def test_the_key_only_leaves_the_computer_when_it_is_wanted(self):
        queue = qq_bot.QqBotQueue(self.root / "qq.sqlite3")
        self.section.update(server="https://rss.example.test", translation={"provider": "deepseek", "model": "m", "api_key": "sk-geheim"})
        self.section["sources"] = {"nogizaka:blog": {"receive": True, "translate": True}}

        def ask(version, plan=""):
            plugin = {"version": version, "robots": [], "copy": {"heard": self.copy.stamp, "feeds": {"plan": plan}}}
            return server.answer_remote_plugin("next", {"plugin": plugin}, lambda: True)["copy"]

        with patch.object(server, "QQ_BOT", queue), patch.object(server, "QQ_COPY", self.copy):
            self.assertNotIn("sk-geheim", repr(ask("1.5.0")))
            queue.keep_setting("translate", "1")
            self.assertNotIn("sk-geheim", repr(ask("1.4.0")))  # which would not know what to do with it
            told = ask("1.5.0")
            self.assertEqual(told["feeds"]["translation"]["api_key"], "sk-geheim")
            self.assertEqual(told["feeds"]["translate"], ["nogizaka:blog", "hinatazaka:blog"])
            again = ask("1.5.0", told["plan"])
            self.assertEqual((again["plan"], "feeds" in again), (told["plan"], False))  # it has that already
            asyncio.run(self.there.heard(told))
            asyncio.run(self.there.heard(again))
            self.assertEqual(self.there.reader.plan["translation"]["api_key"], "sk-geheim")
            self.assertEqual(self.there.report()["feeds"]["plan"], told["plan"])
            queue.keep_setting("translate", "0")
            self.assertNotIn("sk-geheim", repr(ask("1.5.0", told["plan"])["feeds"]))

    def test_the_address_is_only_kept_where_nobody_else_reads_it(self):
        self.read()
        path = self.folder.with_name("feeds.json")
        self.assertIn("geheim", path.read_text(encoding="utf-8"))
        if os.name == "posix":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("geheim", repr(self.there.report()) + repr(self.there.kept.contents))
        self.mode = "off"
        asyncio.run(self.there.heard({"stamp": ""}))
        self.assertFalse(path.exists())
        self.assertFalse(self.there.report()["feeds"]["reads"])

    def test_what_the_program_tells(self):
        queue = qq_bot.QqBotQueue(self.root / "qq.sqlite3")
        queue.request_chat(GROUP, "", "qq_official", "group")
        queue.change_chat(GROUP, "on")
        config = self.section
        config.update(server="https://rss.example.test", server_key="geheim", poll_interval_seconds=600)
        config["sources"] = {name: {"receive": True, "qq": name.endswith("blog")} for name in ("nogizaka:blog", "nogizaka:news")} | {
            "hinatazaka:news": {"receive": False}, "hinatazaka:blog": {"receive": True, "qq": True},
        }

        def ask(version):
            plugin = {"version": version, "robots": [], "copy": {"heard": self.copy.stamp}}
            return server.answer_remote_plugin("next", {"plugin": plugin}, lambda: True)["copy"].get("feeds")

        with patch.object(server, "QQ_BOT", queue), patch.object(server, "QQ_COPY", self.copy):
            self.assertIsNone(ask("1.3.0"))
            self.manager.store.set_checked("hinatazaka:blog", 0)
            told = ask("1.4.0")
            self.assertIn("井上 和", told.pop("names"))
            self.assertEqual(told.pop("glossary"), {"own": [], "hidden": [], "names": {}})
            self.assertEqual(told.pop("lists"), {"on": True, "address": ""})
            self.assertEqual(told, {
                "translate": ["nogizaka:blog", "hinatazaka:blog"],
                "feeds": [
                    ["nogizaka:blog", "https://rss.example.test/nogizaka46/blog?key=geheim"],
                    ["hinatazaka:blog", "https://rss.example.test/hinatazaka46/blog?key=geheim"],
                    ["nogizaka:news", "https://rss.example.test/nogizaka46/news?key=geheim"],
                ],
                "every": 600, "chats": {GROUP: "group"}, "only": {}, "morning": "", "forward": ["nogizaka:blog"],  # the other was never read
            })
            for path in self.copy.folder.glob("*.bz2"):
                self.assertNotIn(b"geheim", bz2.decompress(path.read_bytes()))
            config["server"] = "http://127.0.0.1:1200"
            self.assertNotIn("feeds", ask("1.4.0"))
            self.assertTrue(server.feeds_stay_here())
            config["server"] = "http://192.168.1.5:1200"  # may be reached with a VPN
            self.assertEqual(len(ask("1.4.0")["feeds"]), 3)
            config["enabled"] = False
            self.assertNotIn("feeds", ask("1.4.0"))
            self.assertFalse(server.feeds_stay_here())


class SettingTests(unittest.TestCase):
    def test_the_plugin_file_has_everything_it_needs(self):
        with zipfile.ZipFile(io.BytesIO(qq_bot.plugin_archive(server.RESOURCE_ROOT / "astrbot-plugin"))) as archive:
            names = {name.partition("/")[2] for name in archive.namelist()}
        self.assertLessEqual({"main.py", "copies.py", "link.py", "reading.py", "others.py", "answering/official.py", "answering/people.py", "answering/people.json", "answering/glossary.py", "answering/glossary.json", "answering/feeds.py", "answering/translating.py", "answering/names.py", "answering/sites.py", "answering/__init__.py", "answering/kept.py", "answering/kanji.json"}, names)
        for path in (server.RESOURCE_ROOT / "answering").glob("*.py"):
            for line in path.read_text(encoding="utf-8").splitlines():
                if match := re.match(r"(?:from|import) ([\w.]+)", line):
                    module = match[1].partition(".")[0]
                    self.assertTrue(match[1].startswith(".") or module in sys.stdlib_module_names, f"{path.name}: {line}")

    def test_the_choice_is_kept_and_told(self):
        with tempfile.TemporaryDirectory() as folder:
            queue = qq_bot.QqBotQueue(Path(folder) / "qq.sqlite3")
            link = types.SimpleNamespace(connected=True, problem="")
            with patch.object(server, "QQ_BOT", queue), patch.object(server, "QQ_LINK", link):
                self.assertEqual(server.qq_status()["copy"], {"mode": "text", "outdated_plugin": False, "feeds_stay_here": False})
                queue.keep_setting("remote", "1")
                queue.keep_setting("address", "127.0.0.1:1")
                self.assertEqual(server.change_qq_settings({"copy": "all"})["copy"]["mode"], "all")
                self.assertEqual(server.qq_copy_settings()["mode"], "all")
                with self.assertRaises(DownloadError):
                    server.change_qq_settings({"copy": "everything"})
                self.assertEqual(server.qq_status()["photos"], "each")
                self.assertEqual(server.change_qq_settings({"photos": "sheet"})["photos"], "sheet")
                self.assertEqual(server.qq_copy_settings()["photos"], "sheet")
                with self.assertRaises(DownloadError):
                    server.change_qq_settings({"photos": "all"})
                robots = [{"id": "qqbot", "name": "qq_official"}]
                self.assertIsNone(queue.next_job(20, {"version": "1.2.0", "robots": robots}))  # at once: it has to hear the news
                self.assertTrue(server.qq_status()["copy"]["outdated_plugin"])
                with patch.object(server, "QQ_COPY", types.SimpleNamespace(news=lambda: {"stamp": "new", "checked": ""})):
                    ask = lambda **report: server.answer_remote_plugin(
                        "next", {"wait": 20, "plugin": {"version": "1.3.0", "robots": robots, **report}}, lambda: True
                    )
                    started = time.monotonic()
                    self.assertEqual(ask(copy={"heard": "old"}), {"job": None, "copy": {"stamp": "new", "checked": ""}})
                    self.assertLess(time.monotonic() - started, 5)  # it is told at once
                    queue.nudge()
                    self.assertEqual(ask(), {"job": None})  # an older one is told nothing
                queue.next_job(0, {"version": "1.3.0", "robots": robots, "copy": {"ready": True, "bytes": 5}})
                self.assertEqual(server.qq_status()["copy"], {
                    "mode": "all", "outdated_plugin": False, "feeds_stay_here": False, "ready": True, "bytes": 5,
                })


# The tests of the base class run in their own module.
del SiteCase, CopyCase, PluginCase


if __name__ == "__main__":
    unittest.main()
