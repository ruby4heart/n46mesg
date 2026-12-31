import io
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

from articles import ArticleManager, news_line
from answering.feeds import BlogRssError
from history import japan_day
from nogizaka_downloader import format_timestamp

from PIL import Image


def picture(width=1600, height=1200):
    buffer = io.BytesIO()
    Image.effect_noise((width, height), 60).convert("RGB").save(buffer, "JPEG", quality=95)
    return buffer.getvalue()


PICTURE = picture()


def article(number, *, member="久保史緒里", title="タイトル", text="本文です。", days=0.0, images=0, category=""):
    moment = format_timestamp(datetime.now(timezone.utc) - timedelta(days=days))
    return {
        "id": f"blog-{number}",
        "key": f"nogizaka46.com/detail/{number}",
        "sourceUrl": "https://rss.example.test/x",
        "link": f"https://www.nogizaka46.com/detail/{number}",
        "member": member,
        "title": f"{title}{number}",
        "published": moment,
        "publishedAt": moment,
        "category": category,
        "contentText": text,
        "contentTextMarked": text + "".join(f"\n\n[IMAGE_{index + 1}]" for index in range(images)),
        "images": [{"url": f"https://img.example.test/{number}/{index}.jpg"} for index in range(images)],
        "links": [],
    }


class FakeTranslator:
    broken = False

    def __init__(self, _settings):
        pass

    def translate_article(self, entry):
        if self.broken:
            raise BlogRssError("没有额度")
        return {"id": entry["id"], "member": entry["member"], "titleZh": "中文标题", "bodyZh": "中文正文"}


class FakeRenderer:
    def __init__(self, _root, _settings):
        pass

    portraits = []

    def render(self, _entry, _translation, _images, output, portrait=None):
        self.portraits.append(portrait)
        output.mkdir(parents=True, exist_ok=True)
        (output / "page-01.png").write_bytes(b"png")
        return [output / "page-01.png"]


def no_page(address):
    raise OSError("the official site is not asked here")


class ArticleCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.feeds = {}
        self.failing = set()
        self.section = {
            "enabled": True, "server": "https://rss.example.test", "translation": {"api_key": "secret"},
        }
        self.sent, self.announced, self.for_qq, self.notes, self.loaded = [], [], [], [], []
        self.manager = self.new_manager()
        self.addCleanup(setattr, FakeTranslator, "broken", False)

    def new_manager(self):
        manager = ArticleManager(
            root=self.root,
            config_provider=lambda: {"blog_rss": self.section},
            target_provider=lambda: ["@channel"],
            sender=lambda entry, pages, target: self.sent.append((entry["id"], [page.name for page in pages])) or 1,
            notification=self.notes.append,
            feed_fetcher=self.fetch,
            picture_fetcher=lambda url: self.loaded.append(url) or (PICTURE, "image/jpeg"),
            translator_factory=FakeTranslator,
            renderer_factory=FakeRenderer,
            page_fetcher=no_page,
        )
        manager.new_articles = lambda found: self.announced.append([item["entry_id"] for item in found])
        manager.article_ready = lambda item: self.for_qq.append(item["entry_id"])
        return manager

    def fetch(self, url, **_options):
        source = "/".join(url.split("/")[-2:]).replace("46/", ":")
        if source in self.failing:
            raise BlogRssError("暂时读不到官网")
        entries = self.feeds.get(source)
        return None if entries is None else {"entries": entries}

    def check(self):
        self.manager.check(self.manager.settings())

    def row(self, number):
        return self.manager.store.get(f"blog-{number}")


class CheckTests(ArticleCase):
    def test_old_articles_can_be_read_and_only_new_ones_are_announced(self):
        self.feeds["nogizaka:blog"] = [article(2, days=1), article(1, days=30)]
        self.check()
        self.assertEqual((self.sent, self.announced), ([], []))
        found = self.manager.page("nogizaka:blog")["articles"]
        self.assertEqual([(item["title"], item["unread"]) for item in found], [("タイトル2", True), ("タイトル1", False)])

        self.feeds["nogizaka:blog"].insert(0, article(3, images=2))
        self.check()
        self.check()
        self.assertEqual(self.announced, [["blog-3"]])
        self.assertEqual(self.sent, [("blog-3", ["01.jpg", "02.jpg"])])
        self.assertEqual(self.manager.detail("blog-3")["title_zh"], "中文标题")
        self.assertEqual(self.manager.store.stats(), {"baseline": 2, "sent": 1, "total": 3, "active": 0})

    def test_another_server_does_not_bring_everything_again(self):
        self.feeds["nogizaka:blog"] = [article(1)]
        self.check()
        self.section["server"] = "https://other.example.test"
        self.feeds["nogizaka:blog"] = [article(1) | {"id": "blog-other"}]
        self.check()
        self.assertEqual(self.manager.store.stats()["total"], 1)
        self.assertEqual(self.announced, [])

    def test_an_old_article_that_turns_up_late_is_not_news(self):
        self.feeds["nogizaka:blog"] = [article(1)]
        self.check()
        self.feeds["nogizaka:blog"] = [article(2, days=20), article(1)]
        self.check()
        self.assertEqual(self.announced, [])
        self.assertEqual(self.row(2)["status"], "baseline")

    def test_one_source_that_fails_does_not_stop_the_others(self):
        self.failing = {"nogizaka:blog"}
        self.feeds["hinatazaka:news"] = [article(1)]
        self.check()
        status = self.manager.status()
        self.assertIn("读不到", status["sources"]["nogizaka:blog"]["error"])
        self.assertEqual(status["sources"]["hinatazaka:news"]["error"], "")
        self.assertEqual(len(self.manager.page("hinatazaka:news")["articles"]), 1)

    def test_it_is_announced_although_the_translation_failed(self):
        self.feeds["nogizaka:blog"] = []
        self.check()
        FakeTranslator.broken = True
        self.section["sources"] = {"nogizaka:blog": {"qq": True}}
        self.feeds["nogizaka:blog"] = [article(1)]
        self.check()
        self.assertEqual((self.announced, self.for_qq, self.sent), ([["blog-1"]], ["blog-1"], []))
        self.assertEqual((self.row(1)["status"], self.row(1)["last_error"]), ("failed", "没有额度"))
        FakeTranslator.broken = False
        self.manager.store.retry("blog-1")
        self.check()
        self.assertEqual((len(self.announced), len(self.for_qq)), (1, 1))
        self.assertEqual(self.sent, [("blog-1", [])])

    def test_no_translation_is_needed(self):
        self.section["translation"] = {}
        self.section["sources"] = {"nogizaka:blog": {"notify": False}}
        self.feeds["nogizaka:blog"] = []
        self.check()
        self.feeds["nogizaka:blog"] = [article(1)]
        self.check()
        self.assertEqual((self.row(1)["status"], self.announced), ("sent", []))

    def test_a_better_text_replaces_a_worse_one(self):
        self.feeds["nogizaka:news"] = [article(1, text="")]
        self.check()
        self.feeds["nogizaka:news"] = [article(1, text="全文 12月25日")]
        self.check()
        self.feeds["nogizaka:news"] = [article(1, text="")]
        self.check()
        self.assertEqual(self.manager.detail("blog-1")["body"], "全文 12月25日")

    def test_empty_lines_that_become_known_change_nothing_else(self):
        self.feeds["nogizaka:blog"] = [article(1, text="一\u00a0二")]
        self.check()
        self.manager.translate("blog-1")
        self.assertEqual([row["gap"] for row in self.manager.detail("blog-1")["rows"]], [0])
        blocks = [{"type": "text", "text": "一", "gap": 0}, {"type": "text", "text": "二", "gap": 4}]
        self.feeds["nogizaka:blog"] = [article(1, text="一\n\n二") | {"contentBlocks": blocks}]
        self.check()
        found = self.manager.detail("blog-1")
        self.assertEqual([row["gap"] for row in found["rows"]], [0, 4])
        self.assertEqual((found["outdated"], found["title_zh"]), (False, "中文标题"))

    def test_a_changed_article_can_be_translated_again(self):
        self.feeds["nogizaka:blog"] = [article(1)]
        self.check()
        self.manager.translate("blog-1")
        self.assertFalse(self.manager.detail("blog-1")["outdated"])
        self.feeds["nogizaka:blog"] = [article(1, text="書き直しました")]
        self.check()
        self.assertTrue(self.manager.detail("blog-1")["outdated"])
        self.manager.translate("blog-1")
        self.assertFalse(self.manager.detail("blog-1")["outdated"])

    def test_old_translations_are_shown_in_good_words(self):
        self.feeds["nogizaka:blog"] = [article(1)]
        self.check()
        self.manager.store.set_translation("blog-1", {"titleZh": "爱豆", "bodyZh": "站在C位的爱豆"})
        shown = self.manager.detail("blog-1")
        self.assertEqual((shown["title_zh"], shown["translation"]), ("偶像", "站在C位的偶像"))

    def test_a_translation_is_only_replaced_when_that_is_wanted(self):
        self.feeds["nogizaka:blog"] = [article(1)]
        self.check()
        self.manager.translate("blog-1")
        translate = Mock(side_effect=[BlogRssError("no answer"), {"titleZh": "新", "bodyZh": "新的"}])
        self.manager.translator_factory = lambda settings: Mock(translate_article=translate)
        self.manager.translate("blog-1")
        translate.assert_not_called()
        with self.assertRaises(BlogRssError):
            self.manager.translate("blog-1", again=True)
        self.assertEqual(self.manager.detail("blog-1")["title_zh"], "中文标题")  # the old one is still there
        self.manager.translate("blog-1", again=True)
        self.assertEqual(self.manager.detail("blog-1")["title_zh"], "新")


class EditingTests(ArticleCase):
    TEXT = "こんにちは\n\n今日は雨です\n寒いね\n\n[IMAGE_1]\n\nまたね"

    def setUp(self):
        super().setUp()
        self.feeds["nogizaka:blog"] = [article(1, text=self.TEXT) | {"images": [{"url": "https://img.example.test/1/0.jpg"}]}]
        self.check()
        self.manager.store.set_translation("blog-1", {
            "titleZh": "标题", "bodyZh": "大家好\n\n今天下雨\n好冷\n\n[IMAGE_1]\n\n下次见", "of": self.shown()["version"],
        })

    def shown(self):
        return self.manager.detail("blog-1")

    def edit(self, lines, title="标题"):
        self.manager.edit("blog-1", {"lines": lines, "title": title, "of": self.shown()["version"]})
        return self.shown()

    def test_line_by_line(self):
        self.assertEqual(self.shown()["rows"], [
            {"ja": "こんにちは", "zh": "大家好", "gap": 0},
            {"ja": "今日は雨です", "zh": "今天下雨", "gap": 1}, {"ja": "寒いね", "zh": "好冷", "gap": 0},
            {"photo": 1, "gap": 1}, {"ja": "またね", "zh": "下次见", "gap": 1},
        ])
        self.assertEqual(self.manager.for_studio("blog-1")["rows"], self.shown()["rows"])

    def test_the_words_of_the_user_are_used_everywhere(self):
        found = self.edit(["大家好呀", "今天下雨呢", "", "下次见\n\n拜拜～"], " 新 标题 ")
        self.assertEqual(found["translation"], "大家好呀\n\n今天下雨呢\n\n[IMAGE_1]\n\n下次见\n拜拜～")
        self.assertEqual((found["title_zh"], found["edited"], found["outdated"]), ("新 标题", True, False))
        self.assertEqual([row.get("zh") for row in found["rows"]], ["大家好呀", "今天下雨呢", "", None, "下次见\n拜拜～"])
        self.assertEqual(self.manager.for_studio("blog-1")["translation"]["titleZh"], "新 标题")
        self.assertEqual(len(self.manager.page("nogizaka:blog", query="拜拜")["articles"]), 1)
        self.manager.translate("blog-1")  # is there already
        self.assertEqual(self.shown()["title_zh"], "新 标题")

    def test_words_of_the_user_are_not_corrected(self):
        self.assertEqual(self.edit(["大家好", "爱豆站在C位", "好冷", "下次见"])["rows"][1]["zh"], "爱豆站在C位")

    def test_the_automatic_translation_can_come_back(self):
        before = self.shown()
        self.edit(["一", "二", "三", "四"])
        self.assertTrue(self.edit(["一", "二", "三", "五"])["had_translation"])
        self.manager.edit("blog-1", None)
        self.assertEqual(self.shown(), before)

    def test_nothing_was_changed(self):
        before = self.shown()
        self.assertEqual(self.edit([row["zh"] for row in before["rows"] if "zh" in row]), before)

    def test_without_a_translation_it_can_be_written_by_hand(self):
        self.manager.store.set_translation("blog-1", {})
        self.assertEqual([row.get("zh") for row in self.shown()["rows"]], ["", "", "", None, ""])
        found = self.edit(["", "今天下雨", "", ""], "")
        self.assertEqual((found["translation"], found["had_translation"]), ("今天下雨\n\n[IMAGE_1]", False))
        self.manager.edit("blog-1", None)
        self.assertEqual((self.shown()["translation"], self.shown()["edited"]), ("", False))

    def test_an_article_that_was_changed_in_the_meantime(self):
        old = self.shown()["version"]
        self.edit(["一", "二", "三", "四"])
        self.feeds["nogizaka:blog"] = [article(1, text=self.TEXT + "\n追記です")]
        self.check()
        with self.assertRaisesRegex(BlogRssError, "重新打开"):
            self.manager.edit("blog-1", {"lines": ["", "", "", ""], "title": "", "of": old})
        found = self.shown()
        self.assertEqual([row["zh"] for row in found["rows"] if "zh" in row], ["一", "二", "三", "四", ""])
        self.assertTrue(found["outdated"])


class PictureTests(ArticleCase):
    def setUp(self):
        super().setUp()
        self.feeds["nogizaka:blog"] = [article(1, images=2)]
        self.check()

    def test_pictures_are_only_loaded_to_be_looked_at(self):
        self.assertEqual(self.loaded, [])
        detail = self.manager.detail("blog-1")
        self.assertEqual(detail["images"]["2"], "/api/site/picture?id=blog-1&n=2&reading=1")
        self.assertEqual(self.manager.picture("blog-1", 1), (PICTURE, "image/jpeg"))
        self.manager.picture("blog-1", 1)
        self.assertEqual(self.loaded, ["https://img.example.test/1/1.jpg"])
        with self.assertRaises(BlogRssError):
            self.manager.picture("blog-1", 2)

    def test_a_picture_that_was_read_stays_on_this_computer(self):
        self.feeds["nogizaka:blog"] = [article(1, days=9, images=2)]
        self.check()
        self.assertIsInstance(self.manager.picture("blog-1", 1, reading=True), tuple)
        self.manager.release()
        self.assertEqual(self.manager.picture("blog-1", 1, reading=True).name, "02.jpg")
        self.assertEqual((len(self.loaded), self.manager.detail("blog-1")["kept"]), (1, 1))
        self.section["pictures"] = "online"
        self.manager.picture("blog-1", 0, reading=True)
        self.assertEqual(self.manager.detail("blog-1")["kept"], 1)

    def test_the_list_and_the_article_share_a_download(self):
        self.feeds["nogizaka:blog"] = [article(1, days=9, images=1)]
        self.check()
        asked, answer = threading.Event(), threading.Event()

        def slow(url):
            self.loaded.append(url)
            asked.set()
            answer.wait(5)
            return PICTURE, "image/jpeg"

        self.manager.picture_fetcher = slow
        with ThreadPoolExecutor(2) as pool:
            thumb = pool.submit(self.manager.thumb, "blog-1")
            self.assertTrue(asked.wait(5))
            photo = pool.submit(self.manager.picture, "blog-1", 0)
            answer.set()
            self.assertEqual((photo.result(5)[0], thumb.result(5).is_file()), (PICTURE, True))
        self.assertEqual(len(self.loaded), 1)

    def test_small_pictures_can_be_replaced_by_the_originals(self):
        self.manager.keep("blog-1")
        detail = self.manager.detail("blog-1")
        self.assertRegex(detail["images"]["1"], r"^/blog-archive/\d{4}-\d\d-\d\d/.+/blog-1/media/01\.jpg$")
        small = self.manager.picture("blog-1", 0)
        self.assertLess(small.stat().st_size, len(PICTURE) / 2)
        self.manager.keep("blog-1", original=True)
        self.assertEqual(self.manager.picture("blog-1", 0).read_bytes(), PICTURE)
        self.assertEqual(len(list(small.parent.iterdir())), 2)

    def test_the_picture_of_the_list_is_small(self):
        path = self.manager.thumb("blog-1")
        self.assertLess(path.stat().st_size, 60_000)
        self.assertEqual(self.manager.thumb("blog-1"), path)
        self.assertEqual(len(self.loaded), 1)
        with self.assertRaisesRegex(BlogRssError, "找不到"):
            self.manager.thumb("a" * 300)  # longer than the name of a file can be


class ReadingTests(ArticleCase):
    def setUp(self):
        super().setUp()
        self.section["translation"] = {}
        self.feeds["nogizaka:blog"] = [
            article(number, member=("久保 史緒里", "遠藤さくら")[number % 2], days=number) for number in range(1, 8)
        ]
        in_ten_days = datetime.now(timezone.utc) + timedelta(days=10)
        self.day = japan_day(format_timestamp(in_ten_days))
        year, month, day = self.day.split("-")
        self.feeds["nogizaka:news"] = [
            article(11, title="【テレビ】出演", text="久保史緒里が出演します。"),
            article(12, title="グッズ", text=f"受付 {year}年{int(month)}月{int(day)}日 18:00まで"),
        ]
        self.check()
        self.names = {5: "久保 史緒里", 6: "岩本蓮加"}

    def numbers(self, source="nogizaka:blog", **options):
        found = self.manager.page(source, names=self.names, **options)["articles"]
        return [int(item["entry_id"].partition("-")[2]) for item in found]

    def test_the_list_continues_where_it_ended(self):
        first = self.manager.page("nogizaka:blog", limit=3)
        second = self.manager.page("nogizaka:blog", limit=3, before=first["next"])
        third = self.manager.page("nogizaka:blog", limit=3, before=second["next"])
        found = [item["entry_id"] for page in (first, second, third) for item in page["articles"]]
        self.assertEqual(found, [f"blog-{number}" for number in range(1, 8)])
        self.assertEqual(third["next"], "")

    def test_filters(self):
        self.assertEqual(self.numbers(member="遠藤さくら"), [1, 3, 5, 7])
        self.assertEqual(self.numbers(query="远藤 タイトル3"), [])
        self.assertEqual(self.numbers(query="远藤"), [1, 3, 5, 7])
        self.assertEqual(self.numbers(query="タイトル3"), [3])
        self.assertEqual(self.numbers(only_named=True), [2, 4, 6])
        self.assertEqual(self.numbers("nogizaka:news", only_named=True), [11])
        self.assertEqual(self.numbers("nogizaka:news", category="goods"), [12])
        self.assertEqual(self.numbers(unread=True), [1])
        self.manager.store.set_favorite("blog-4", True)
        self.manager.store.mark_read(source="nogizaka:blog")
        self.assertEqual((self.numbers(favorite=True), self.numbers(unread=True)), ([4], []))
        self.assertEqual(self.manager.store.unread()["nogizaka:news"], 2)
        members = {
            item["entry_id"]: item["members"] for item in self.manager.page("nogizaka:news", names=self.names)["articles"]
        }
        self.assertEqual(members, {"blog-11": [5], "blog-12": []})

    def test_the_articles_before_and_after(self):
        def titles(number):
            found = self.manager.neighbours(f"blog-{number}")
            return [found[name] and found[name]["entry_id"] for name in ("newer", "older")]

        self.assertEqual(titles(3), ["blog-1", "blog-5"])
        self.assertEqual(titles(1), [None, "blog-3"])
        self.assertEqual(titles(7), ["blog-5", None])

    def test_dates_in_the_news(self):
        found = self.manager.schedule("nogizaka", japan_day(format_timestamp(datetime.now(timezone.utc))), self.names)
        self.assertEqual(
            [(item["day"], item["time"], item["deadline"], item["article"]["entry_id"]) for item in found],
            [(self.day, "18:00", True, "blog-12")],
        )

    def test_articles_of_a_day(self):
        day = self.manager.detail("blog-3")["day"]
        self.assertEqual([item["entry_id"] for item in self.manager.on_days("nogizaka", [day])[day]], ["blog-3"])

    def test_the_text_of_a_notification(self):
        details = [self.manager.detail(f"blog-{number}") for number in (2, 1, 11)]
        self.assertEqual(news_line(details[:1]), ("久保 史緒里 更新了博客", "タイトル2"))
        self.assertEqual(news_line(details[2:]), ("乃木坂46 新闻", "【テレビ】出演11"))
        title, text = news_line(details)
        self.assertEqual(title, "2 篇新博客、1 条新闻")
        self.assertEqual(text.splitlines()[1], "遠藤さくら：タイトル1")


class OldDatabaseTests(ArticleCase):
    def test_records_of_earlier_versions_are_adopted(self):
        path = self.root / "state" / "blog-rss.sqlite3"
        path.unlink()
        for suffix in ("-wal", "-shm"):
            path.with_name(path.name + suffix).unlink(missing_ok=True)
        old = article(1, days=40)
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(OLD_TABLES)
            db.execute(
                "INSERT INTO blog_entries VALUES ('blog-old', 'https://rss.example.test/nogizaka46/blog', '久保史緒里',"
                " 'タイトル1', ?, ?, ?, '{\"titleZh\": \"旧的\"}', '[]', '', 'sent', 1, NULL, '', 1, 1, 1)",
                (old["link"], old["published"], json.dumps(old)),
            )
            db.execute("INSERT INTO blog_metadata VALUES ('feed_initialized', '1')")
        self.manager = self.new_manager()
        self.assertGreater(self.manager.store.last_checked("nogizaka:blog"), time.time() - 60)
        # The same article comes again, with the key that the site gives it.
        self.feeds["nogizaka:blog"] = [old, article(2)]
        self.manager.store._change("blog-old", article_key="nogizaka46.com/detail/1")
        self.check()
        found = self.manager.page("nogizaka:blog")["articles"]
        self.assertEqual([item["entry_id"] for item in found], ["blog-2", "blog-old"])
        self.assertEqual((found[1]["unread"], found[1]["title_zh"]), (False, "旧的"))
        self.assertEqual(self.announced, [["blog-2"]])


OLD_TABLES = """
CREATE TABLE blog_entries (
    entry_id TEXT PRIMARY KEY, feed_url TEXT NOT NULL, member_name TEXT NOT NULL, title TEXT NOT NULL,
    link TEXT NOT NULL, published TEXT NOT NULL, entry_json TEXT NOT NULL,
    translation_json TEXT NOT NULL DEFAULT '{}', page_paths_json TEXT NOT NULL DEFAULT '[]',
    archive_directory TEXT NOT NULL DEFAULT '', status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
    next_retry_at REAL, last_error TEXT NOT NULL DEFAULT '', first_seen_at REAL NOT NULL,
    last_seen_at REAL NOT NULL, sent_at REAL
);
CREATE TABLE blog_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


if __name__ == "__main__":
    unittest.main()
