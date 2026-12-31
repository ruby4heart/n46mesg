import json
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import blog_archive
from answering.official import read_hinatazaka, read_nogizaka
from answering.feeds import BlogRssError
sys.path.insert(0, str(Path(__file__).parent))
from test_articles import ArticleCase, article


def nogizaka_page(numbers, count):
    return "res(" + json.dumps({"count": count, "data": [{
        "code": str(number), "title": f"その{number} &amp;", "date": f"2023/02/{number % 27 + 1:02} 18:10:51",
        "text": f'<p>本文{number}<br/><img src="/files/46/{number}.jpg"/><br/>おわり</p>', "name": "五百城 茉央",
        "link": f"https://www.nogizaka46.com/s/n46/diary/detail/{number}?ima=1234",
    } for number in numbers]}) + ");"


def hinatazaka_page(numbers):
    return '<div class="p-blog-group">' + "".join(f"""
      <div class="p-blog-article"><div class="p-blog-article__head">
        <div class="c-blog-article__title"> その<b>{number}</b> </div>
        <div class="p-blog-article__info"><div class="c-blog-article__date"> 2026.8.12 21:{number % 60:02} </div>
        <div class="c-blog-article__name"> 坂井 新奈 </div></div></div>
        <div class="c-blog-article__text"><div>こんにちは{number}</div><p><img src="https://cdn.hinatazaka46.com/{number}.jpg"></p></div>
        <div class="p-button__blog_detail"><a class="x" href="/s/official/diary/detail/{number}?ima=0000&amp;cd=member">個別ページ</a></div>
      </div>""" for number in numbers) + "</div>"


class ReadingTests(ArticleCase):
    def test_a_page_of_each_site(self):
        entries, count = read_nogizaka(nogizaka_page([100001, 100002], 111), "https://www.nogizaka46.com/s/n46/api")
        self.assertEqual(count, 111)
        first = entries[0]
        self.assertEqual((first["title"], first["member"]), ("その100001 &", "五百城 茉央"))
        self.assertEqual(first["link"], "https://www.nogizaka46.com/s/n46/diary/detail/100001")
        self.assertEqual(first["key"], "nogizaka46.com/s/n46/diary/detail/100001")
        self.assertEqual(first["publishedAt"][:16], "2023-02-21T09:10")
        self.assertEqual(first["images"][0]["url"], "https://www.nogizaka46.com/files/46/100001.jpg")
        self.assertEqual(first["contentTextMarked"], "本文100001\n\n[IMAGE_1]\n\nおわり")

        entries, _ = read_hinatazaka(hinatazaka_page([72264, 72265]), "https://www.hinatazaka46.com/s/official/diary")
        self.assertEqual([entry["key"] for entry in entries], [f"hinatazaka46.com/s/official/diary/detail/{n}" for n in (72264, 72265)])
        self.assertEqual((entries[1]["title"], entries[1]["member"]), ("その72265", "坂井 新奈"))
        self.assertEqual(entries[1]["publishedAt"][:16], "2026-08-12T12:25")
        self.assertEqual(entries[1]["contentText"], "こんにちは72265")
        self.assertEqual(len(entries[1]["images"]), 1)
        with self.assertRaises(BlogRssError):
            read_nogizaka("<html>busy</html>", "x")


class CollectingTests(ArticleCase):
    def setUp(self):
        super().setUp()
        self.blogs = {"55396": list(range(100000, 100120)), "41": list(range(70000, 70045))}
        self.asked, self.offline, self.gate = [], 0, None
        for name, value in (("PAUSE_SECONDS", 0), ("PATIENCE", (0, 0))):
            context = patch.object(blog_archive, name, value)
            context.start()
            self.addCleanup(context.stop)
        self.archive = self.manager.archive
        self.archive.fetcher = self.page
        self.addCleanup(self.archive.stop)

    def page(self, address):
        self.asked.append(address)
        if self.gate:
            self.gate.wait(5)
        if self.offline:
            self.offline -= 1
            raise OSError("offline")
        query = {name: values[0] for name, values in parse_qs(urlsplit(address).query).items()}
        numbers = sorted(self.blogs.get(query["ct"], []), reverse=True)
        if "rw" in query:
            start, size = int(query["st"]), int(query["rw"])
            return nogizaka_page(numbers[start:start + size], len(numbers)).encode(), Message()
        page = int(query["page"])
        return hinatazaka_page(numbers[page * 20:page * 20 + 20]).encode(), Message()

    def wait(self, seconds=8):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            status = self.archive.status()
            if not status["job"] and not status["waiting"]:
                return
            time.sleep(0.01)

    def test_every_blog_of_two_members(self):
        self.archive.order("nogizaka", ["五百城 茉央"], "")
        self.archive.order("hinatazaka", ["坂井新奈"], "")
        self.wait()
        kept = self.archive.of("nogizaka", "五百城茉央")
        self.assertEqual((kept["total"], kept["added"], kept["oldest"], kept["trouble"]), (120, 120, "2023-02-01", ""))
        self.assertEqual(self.archive.of("hinatazaka", "坂井 新奈")["total"], 45)
        self.assertEqual(self.manager.store.authors("nogizaka:blog"), [("五百城 茉央", 120)])
        # Nothing of it is announced, sent or unread.
        self.assertEqual((self.announced, self.sent, self.for_qq, self.loaded), ([], [], [], []))
        self.assertEqual(self.manager.store.unread()["nogizaka:blog"], 0)
        self.archive.order("nogizaka", ["五百城 茉央"], "")
        self.wait()
        self.assertEqual(self.archive.of("nogizaka", "五百城茉央")["added"], 0)

    def test_what_the_feed_brought_stays_as_it_is(self):
        known = article(5) | {"key": "nogizaka46.com/s/n46/diary/detail/100119", "member": "五百城茉央"}
        self.manager.store.discover([known], "nogizaka:blog")
        self.archive.order("nogizaka", ["五百城茉央"], "")
        self.wait()
        self.assertEqual(self.archive.of("nogizaka", "五百城茉央")["added"], 119)
        self.assertEqual(self.manager.detail("blog-5")["title"], known["title"])

    def test_the_pictures_come_after_the_words(self):
        self.blogs["55396"] = [100001, 100002]
        self.archive.order("nogizaka", ["五百城茉央"], "small")
        self.wait()
        self.assertEqual(len(self.loaded), 2)
        self.assertEqual(self.archive.of("nogizaka", "五百城茉央")["pictures_missing"], 0)
        for order, loaded in (("small", 2), ("original", 4), ("original", 4), ("small", 4)):
            self.archive.order("nogizaka", ["五百城茉央"], order)
            self.wait()
            self.assertEqual(len(self.loaded), loaded, order)

    def test_a_picture_that_is_gone_is_told(self):
        self.blogs["55396"] = [100001, 100002]

        def fetch(url):
            if "100001" in url:
                raise BlogRssError("404")
            return article and (b"x", "image/png")

        self.manager.picture_fetcher = fetch
        self.archive.order("nogizaka", ["五百城茉央"], "original")
        self.wait()
        self.assertEqual(self.archive.of("nogizaka", "五百城茉央")["failed"], 1)

    def test_a_short_break_of_the_network(self):
        self.offline = 2
        self.archive.order("nogizaka", ["五百城茉央"], "")
        self.wait()
        self.assertEqual(self.archive.of("nogizaka", "五百城茉央")["total"], 120)
        self.offline = 3
        self.archive.order("nogizaka", ["五百城茉央"], "")
        self.wait()
        kept = self.archive.of("nogizaka", "五百城茉央")
        self.assertIn("读不到", kept["trouble"])
        self.assertEqual(kept["total"], 120)  # what is known from before

    def test_a_blog_that_is_closed(self):
        self.blogs["55396"] = []
        self.archive.order("nogizaka", ["五百城茉央"], "small")
        self.wait()
        self.assertIn("已经没有五百城茉央的博客", self.archive.of("nogizaka", "五百城茉央")["trouble"])
        with self.assertRaisesRegex(BlogRssError, "编号"):
            self.archive.order("nogizaka", ["谁也不是"], "")

    def test_stopping_and_going_on_after_a_new_start(self):
        self.gate = threading.Event()
        self.archive.order("nogizaka", ["五百城茉央", "井上和"], "")
        while not self.asked:
            time.sleep(0.01)
        self.assertEqual(self.archive.status()["waiting"], 1)
        self.archive.stopping.set()  # the program is closed in between
        self.gate.set()
        self.archive.thread.join(5)
        later = blog_archive.BlogArchive(self.manager, self.archive.path, self.page)
        self.addCleanup(later.stop)
        later.go_on()
        self.archive = later
        self.wait()
        self.assertEqual(later.of("nogizaka", "五百城茉央")["total"], 120)
        self.gate.clear()
        later.order("nogizaka", ["五百城茉央", "井上和"], "")
        later.cancel()
        self.gate.set()
        self.wait()
        self.assertEqual(later.status()["waiting"], 0)
        self.assertIsNone(later.status()["job"])


def spread_page(numbers, count):
    """Of everybody: the higher the number, the later it was written, one in each hour."""
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return "res(" + json.dumps({"count": count, "data": [{
        "code": str(number), "title": f"その{number}", "text": f"<p>本文{number}</p>",
        "date": f"{start + timedelta(hours=number + 9):%Y/%m/%d %H:%M:%S}",
        "name": "井上 和" if number % 7 else "五百城 茉央", "link": f"https://www.nogizaka46.com/s/n46/diary/detail/{number}",
    } for number in numbers]}) + ");"


class OlderTests(ArticleCase):
    """A list that is scrolled down goes on with the official site."""

    def setUp(self):
        super().setUp()
        self.asked, self.offline = [], False
        self.written = list(range(400, 0, -1))
        for name in ("PAUSE_SECONDS", "SILENT_SECONDS"):
            context = patch.object(blog_archive, name, 0)
            context.start()
            self.addCleanup(context.stop)
        self.manager.older.fetcher = self.page

    def page(self, address):
        self.asked.append(address)
        if self.offline:
            raise OSError("offline")
        query = {name: values[0] for name, values in parse_qs(urlsplit(address).query, keep_blank_values=True).items()}
        numbers = [number for number in self.written if not query["ct"] or (number % 7 == 0) == (query["ct"] == "55396")]
        start, size = int(query["st"]), int(query["rw"])
        return spread_page(numbers[start:start + size], len(numbers)).encode(), Message()

    def feed(self, *numbers):
        self.feeds["nogizaka:blog"] = read_nogizaka(spread_page(numbers, 0), "x")[0]
        self.manager.answers.clear()
        self.check()

    def scroll(self, **shown):
        """Everything that somebody sees who scrolls to the end."""
        source = "nogizaka:blog"
        found = self.manager.page(source, **shown)
        numbers, rounds = [], 0
        while rounds < 100:
            rounds += 1
            if found.get("again"):
                numbers, found = [], self.manager.page(source, **shown)
                continue
            numbers += [int(item["title"][2:]) for item in found["articles"]]
            if found["next"]:
                found = self.manager.page(source, before=found["next"], **shown)
            elif found["older"]:
                found = self.manager.go_back(source, before=found["last"], **shown)
            else:
                return numbers
        raise AssertionError("no end")

    def test_down_to_the_first_blog(self):
        self.feed(*range(400, 380, -1))
        self.assertEqual(self.scroll(), self.written)
        self.assertTrue(self.manager.page("nogizaka:blog", limit=1, before="2026-01-01T01:30:00Z")["whole"])
        self.assertLessEqual(len(self.asked), 10)
        self.asked.clear()
        self.assertEqual(self.scroll(), self.written)
        self.assertEqual(self.asked, [])  # everything is here now
        self.assertEqual((self.announced, self.sent), ([], []))

    def test_only_one_member(self):
        self.feed(*range(400, 380, -1))
        own = [number for number in self.written if not number % 7]
        self.assertEqual(self.scroll(member="五百城茉央"), own)
        self.assertEqual(self.scroll(), self.written)  # and what the others wrote is not missing

    def test_only_those_the_user_follows(self):
        self.feed(*range(400, 380, -1))
        self.assertEqual(self.scroll(only_named=True, names={1: "五百城茉央"}), [number for number in self.written if not number % 7])
        self.assertFalse(self.manager.page("nogizaka:blog", only_named=True, names={})["older"])

    def test_without_any_feed(self):
        self.assertEqual(self.scroll(), self.written)

    def test_what_is_here_from_a_version_that_did_not_count(self):
        entries = read_nogizaka(spread_page([400, 399, 300, 299, 20], 0), "x")[0]
        self.manager.store.discover(reversed(entries), "nogizaka:blog")
        self.assertEqual(self.scroll(), self.written)

    def test_blogs_of_days_without_the_program(self):
        self.written = list(range(200, 0, -1))
        self.feed(*range(200, 180, -1))
        with patch("time.time", return_value=datetime(2026, 1, 9, 9, tzinfo=timezone.utc).timestamp()):
            self.feed(*range(200, 180, -1))
        self.manager.store.cover("nogizaka:blog", "", "2026-01-08T00:00:00Z", "2026-01-09T09:00:00Z")
        with self.manager.store._connect() as db, db:
            db.execute("UPDATE blog_metadata SET value=? WHERE key='covered:nogizaka:blog'",
                       ('[["2026-01-08T13:00:00Z", "2026-01-09T09:00:00Z"]]',))
        self.written = list(range(400, 0, -1))
        self.feed(*range(400, 380, -1))
        self.assertEqual(len(self.manager.store.covered("nogizaka:blog")), 1)
        self.assertGreaterEqual(self.manager.store.count("nogizaka:blog", "", "2026-01-08"), 200)
        self.assertLessEqual(len(self.asked), 5)

    def test_what_was_written_a_moment_ago(self):
        self.written = list(range(300, 0, -1))
        self.feed(*range(300, 280, -1))
        self.assertEqual(self.manager.older.newest("nogizaka"), 0)
        self.written = list(range(302, 0, -1))
        self.assertEqual(self.manager.older.newest("nogizaka"), 2)
        self.assertEqual(self.manager.older.newest("nogizaka"), 0)
        self.assertEqual(self.scroll(), self.written)  # and nothing between is missing

    def test_the_newest_without_the_official_site(self):
        self.offline = True
        with self.assertRaises(BlogRssError):
            self.manager.older.newest("nogizaka")

    def test_the_site_takes_a_blog_away(self):
        self.feed(*range(400, 380, -1))
        self.written = [number for number in self.written if number not in range(390, 398)]
        self.assertEqual(self.scroll(), list(range(400, 0, -1)))

    def test_without_the_network_what_is_here_is_shown(self):
        entries = read_nogizaka(spread_page([50, 49, 20], 0), "x")[0]
        self.manager.store.discover(reversed(entries), "nogizaka:blog")
        self.feed(400, 399)
        self.offline = True
        first = self.manager.page("nogizaka:blog")
        self.assertEqual(([item["title"] for item in first["articles"]], first["older"]), (["その400", "その399"], True))
        more = self.manager.go_back("nogizaka:blog", before=first["last"])
        self.assertEqual([item["title"] for item in more["articles"]], ["その50", "その49", "その20"])
        self.assertIn("读不到", more["trouble"])
        self.offline = False
        self.assertEqual(self.scroll(), self.written)

    def test_a_search_only_looks_here(self):
        self.feed(*range(400, 380, -1))
        for shown in ({"query": "本文"}, {"favorite": True}, {"unread": True}):
            self.assertFalse(self.manager.page("nogizaka:blog", **shown)["older"])
        self.assertFalse(self.manager.page("nogizaka:news")["older"])

    def test_who_has_been_collected_is_complete(self):
        self.manager.archive.fetcher = self.page
        self.addCleanup(self.manager.archive.stop)
        self.manager.archive.order("nogizaka", ["五百城茉央"], "")
        until = time.monotonic() + 8
        while self.manager.archive.status()["job"] or self.manager.archive.status()["waiting"]:
            self.assertLess(time.monotonic(), until)
            time.sleep(0.01)
        self.asked.clear()
        self.assertEqual(len(self.scroll(member="五百城 茉央")), 57)
        self.assertEqual(self.asked, [])
