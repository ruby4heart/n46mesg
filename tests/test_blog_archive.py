import json
import sys
import threading
import time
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
