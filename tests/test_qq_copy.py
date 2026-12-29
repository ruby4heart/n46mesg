"""The compressed copy on another machine: complete, small, and as good an answer as the program's own."""

import asyncio
import importlib
import importlib.util
import io
import json
import re
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import qq_bot
import qq_copy
import server
from answering import kept
from answering.answers import QqAnswers
from answering.basics import JAPAN, DownloadError, format_timestamp, parse_timestamp

sys.path.insert(0, str(Path(__file__).parent))
from test_articles import article
from test_qq_answers import ALONE, GROUP, Site, day, moment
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
        here, there = self.robots()
        for text in (
            "最新", "最新 山下", "最新 山下 3", "最新 50", "井上", "今天", "昨天", "昨天 山下", "今天 井上", "明天 井上", day(3)[5:],
            f"{year - 1}-12-31", f"{year}-01-01", f"{year - 2}-01-01到{year}-01-02", "照片", "照片 山下 5", "昨天 照片", "语音",
            "视频", "搜索 早上", "搜索 おはよう", "搜索 照片", "搜索 ねこ", "那年今天", "成员", "帮助", "", "最新 山田", "2-30", "你好呀",
            "博客", "博客 井上", "博客 井上 2篇", "第1篇", "博客 山田", "博客 昨天", "博客 搜索 雪", "第1篇", "更多", "新闻", "新闻 3篇", "第2篇", "新闻 本周",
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


class PluginTests(CopyCase):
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

    def setUp(self):
        super().setUp()
        self.program = Program(self.copy)
        self.folder = self.root / "vps" / "copy"
        self.there = self.start()

    def start(self):
        there = self.module.Copy(self.folder, self.program.fetch, self.heard)
        there.load()
        return there

    async def heard(self, report):
        self.reported = report

    def sync(self, there=None):
        there = there or self.there
        self.copy._update()

        async def run():
            there.retry_at = 0
            await there.heard({"stamp": self.copy.stamp, "checked": self.copy.until})
            if there.task:
                await asyncio.gather(there.task, return_exceptions=True)
            await there.heard({"stamp": self.copy.stamp, "checked": self.copy.until})

        asyncio.run(run())
        return there.report()

    def ask(self, text, umo=GROUP, there=None):
        return (there or self.there).answer(umo, text)

    def test_it_answers_alone(self):
        self.assertIsNone(self.ask("最新"))
        report = self.sync()
        self.assertTrue(report["ready"] and report["finished"])
        self.assertGreater(report["bytes"], 1000)
        self.assertEqual(self.reported, report)
        text = self.ask("昨天 山下")[0]["text"]
        self.assertIn("你，早上好", text)
        self.assertTrue(text.endswith("（电脑没连上，存到 12/29 13:05 北京时间）"), text)
        self.assertIn("照片、视频和语音可在电脑上的程序里查看", text)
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
        self.assertEqual([part["kind"] for part in parts], ["text", "photo", "photo"])
        self.assertEqual(Path(parts[1]["path"]).read_bytes(), b"picture")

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
        self.assertIn("照片可在电脑上的程序里查看", parts[1]["text"])  # number 7 is not on the computer either
        self.assertEqual([part["kind"] for part in self.ask("语音")], ["text", "audio"])
        self.assertIn("视频可在电脑上的程序里查看", self.ask("视频")[0]["text"])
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


class SettingTests(unittest.TestCase):
    def test_the_plugin_file_has_everything_it_needs(self):
        with zipfile.ZipFile(io.BytesIO(qq_bot.plugin_archive(server.RESOURCE_ROOT / "astrbot-plugin"))) as archive:
            names = {name.partition("/")[2] for name in archive.namelist()}
        self.assertLessEqual({"main.py", "copies.py", "link.py", "answering/__init__.py", "answering/kept.py", "answering/kanji.json"}, names)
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
                self.assertEqual(server.qq_status()["copy"], {"mode": "text", "outdated_plugin": False})
                queue.keep_setting("remote", "1")
                queue.keep_setting("address", "127.0.0.1:1")
                self.assertEqual(server.change_qq_settings({"copy": "all"})["copy"]["mode"], "all")
                self.assertEqual(server.qq_copy_settings()["mode"], "all")
                with self.assertRaises(DownloadError):
                    server.change_qq_settings({"copy": "everything"})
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
                self.assertEqual(server.qq_status()["copy"], {"mode": "all", "outdated_plugin": False, "ready": True, "bytes": 5})


# The tests of the base class run in their own module.
del SiteCase, CopyCase


if __name__ == "__main__":
    unittest.main()
