"""Blogs and news as the program itself offers them: to the pages, to QQ and as notifications."""

import base64
import io
import json
import sys
import threading
import unittest
from contextlib import ExitStack
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from PIL import Image

import blog_rss
import server
from fortune import FortuneMusic
from history import JAPAN
from letters import LetterBox
from library import MessageLibrary
from meets import Meets
from nogizaka_downloader import atomic_write_json, format_timestamp
from official_schedule import OfficialSchedule
from reminders import Reminders

sys.path.insert(0, str(Path(__file__).parent))
from test_articles import PICTURE, ArticleCase, FakeRenderer, article

NAMES = {"nogizaka": {5: "久保 史緒里", 7: "井上 和"}, "hinatazaka": {9: "小坂 菜緒"}}


def japanese(days):
    moment = datetime.now(JAPAN) + timedelta(days=days)
    return f"{moment.year}年{moment.month}月{moment.day}日", moment.strftime("%Y-%m-%d")


class SiteCase(ArticleCase):
    def setUp(self):
        super().setUp()
        self.reminders = Reminders(self.root / "state" / "reminders.json")
        self.library = MessageLibrary(self.root / "downloads", self.root / "state" / "reader.json", None)
        self.meets = Meets(self.root / "state" / "meets.json", self.root / "downloads" / "meets")
        self.notices = []
        context = ExitStack()
        self.addCleanup(context.close)
        for name, value in {
            "get_blog_manager": lambda: self.manager,
            "REMINDERS": self.reminders,
            "MEETS": self.meets,
            "LIBRARY": self.library,
            "DESKTOP_NOTICE": self.take_notice,
            "member_names": lambda service: NAMES[service],
            "DOWNLOAD_ROOT": self.root / "downloads",
            "SESSION": server.SessionState(),
            "SCHEDULE": OfficialSchedule(self.root / "state" / "schedule.json", self.no_connection),
            "FORTUNE": FortuneMusic(self.root / "state" / "fortune.json", fetcher=lambda address, **_: self.no_connection(address)),
        }.items():
            context.enter_context(patch.object(server, name, value))
        day, self.day = japanese(6)
        self.feeds["nogizaka:blog"] = [article(1, images=1), article(2, member="井上和", title="冬の朝", days=1)]
        self.feeds["nogizaka:news"] = [
            article(11, title="久保史緒里 出演", text=f"{day} 23:59まで受付", category="media"),
            article(12, title="グッズ", days=1, category="goods"),
        ]
        self.manager.check(self.manager.settings())

    def take_notice(self, text, title, place):
        self.notices.append((title, text))
        self.place = place

    def no_connection(self, address):
        raise OSError("offline")

    def announce_officially(self, **changes):
        """An entry on the schedule of the official site, today in Japan at 23:59."""
        today = f"{datetime.now(JAPAN):%Y-%m-%d}"
        item = {
            "id": "nogizaka:7", "kind": "tv", "day": today, "time": "23:59", "until": "", "where": "TBS",
            "title": "CDTV", "members": ["久保 史緒里"], "about": "", "links": [], "page": "https://www.nogizaka46.com/x",
        } | changes
        moment = format_timestamp(datetime.now(timezone.utc))
        known = [*server.SCHEDULE.items("nogizaka"), item]
        atomic_write_json(server.SCHEDULE.path, {"nogizaka": {"checked": moment, "tried": moment, "items": known}})
        server.SCHEDULE.release()
        return item


class FakePortraits:
    def __init__(self, folder):
        self.photo = folder / "photo.jpg"
        self.photo.write_bytes(PICTURE)
        self.asked = []

    def of(self, *post, search=False):
        self.asked.append((*post, search))
        return {"service": "nogizaka", "chosen": "a", "exact": True, "photos": []} if post[0] else None

    def file(self, service, photo_id):
        return self.photo if (service, photo_id) == ("nogizaka", "a") else None

    def picture_for(self, *post):
        self.asked.append(post)
        return self.photo

    def face(self, member, day):
        return self.photo if member else None

    def people(self, service):
        return [{"name": "井上 和", "kana": "いのうえ なぎ", "active": True}]


class PagesTests(SiteCase):
    def setUp(self):
        super().setUp()
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.address = f"http://127.0.0.1:{httpd.server_port}"

    def ask(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        with urlopen(Request(self.address + path, data, {"Content-Type": "application/json"}), timeout=5) as response:
            return json.loads(response.read())

    def test_an_article_for_the_page_with_long_pictures(self):
        found = self.ask("/api/blog/article?id=blog-1")
        self.assertEqual((found["id"], found["title"], found["feedTitle"]), ("blog-1", "タイトル1", "乃木坂46 博客"))
        self.assertEqual([picture["proxyUrl"] for picture in found["images"]], ["/api/site/picture?id=blog-1&n=1"])
        self.assertIsNone(found["translation"])
        self.manager.translate("blog-1")
        translation = self.ask("/api/blog/article?id=blog-1")["translation"]
        self.assertEqual(translation["titleZh"], "中文标题")
        self.assertTrue(translation["member"])
        with self.assertRaises(HTTPError) as news:
            self.ask("/api/blog/article?id=blog-11")
        self.assertIn("只有博客", json.loads(news.exception.read())["error"])

    def test_a_report_from_the_first_word_to_the_translation(self):
        soon = (datetime.now(server.JAPAN) + timedelta(days=3)).date().isoformat()
        with patch.object(server.SCHEDULE, "items", lambda service: [
            {"kind": "event", "day": soon, "title": "42ndシングル『X』発売記念 オンラインミート＆グリート"},
            {"kind": "event", "day": soon, "title": "写真展"},
        ]):
            found = self.ask("/api/meets?service=nogizaka")
            self.assertEqual((found["meets"], found["signups"], found["tell"]), ([], [], True))
            self.assertEqual(found["events"], {soon: ["42nd「X」オンラインミーグリ"]})
        lines = self.ask("/api/meets/split", {"text": "僕「やあ」\n和「はい！」", "member": "井上 和"})["lines"]
        self.assertEqual([line["who"] for line in lines], ["me", "member"])
        meet = self.ask("/api/meets/save", {"service": "nogizaka", "member": "井上 和", "day": soon, "lines": lines})["meet"]
        overview = self.ask("/api/site/overview?service=nogizaka")
        self.assertEqual([item["id"] for item in overview["meets"]], [meet["id"]])
        told = []

        class Translator:
            def translate_lines(self, lines, what):
                told.append(what)
                return ["嗨", "在！"]

        with patch.object(server, "message_translator", Translator):
            done = self.ask("/api/meets/translate", {"id": meet["id"]})["meet"]
        self.assertEqual([line["zh"] for line in done["lines"]], ["嗨", "在！"])
        self.assertIn("粉丝", told[0])
        buffer = io.BytesIO()
        Image.new("RGB", (4, 5)).save(buffer, "JPEG")
        photo = self.ask("/api/meets/picture", {"data": "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()})["id"]
        with urlopen(f"{self.address}/api/meets/picture?id={photo}", timeout=5) as response:
            self.assertEqual((response.headers["Content-Type"], response.read()), ("image/jpeg", buffer.getvalue()))
        self.ask("/api/meets/remove", {"id": meet["id"]})
        self.assertEqual(self.ask("/api/meets?service=nogizaka")["meets"], [])

    def test_the_official_photo_of_that_time(self):
        portraits = FakePortraits(self.root)
        with patch.object(server, "PORTRAITS", portraits):
            query = f"member={quote('井上 和')}&published=2025-05-01T00%3A00%3A00Z&link=https%3A%2F%2Fx"
            self.assertTrue(self.ask(f"/api/blog/portraits?{query}")["found"]["exact"])
            self.ask(f"/api/blog/portraits?{query}&search=1")
            self.assertIsNone(self.ask("/api/blog/portraits")["found"])
            with urlopen(f"{self.address}/api/blog/portrait?service=nogizaka&id=a", timeout=5) as response:
                self.assertEqual((response.headers["Content-Type"], response.read()), ("image/jpeg", PICTURE))
            with self.assertRaises(HTTPError):
                urlopen(f"{self.address}/api/blog/portrait?service=nogizaka&id=b", timeout=5)
            with urlopen(f"{self.address}/api/blog/portrait?member={quote('井上 和')}&day=2025-05-01", timeout=5) as response:
                self.assertEqual(response.read(), PICTURE)
            self.assertEqual(self.ask("/api/meets/people?service=nogizaka")["people"][0]["name"], "井上 和")
        self.assertEqual(portraits.asked[:2], [
            ("井上 和", "2025-05-01T00:00:00Z", "https://x", False), ("井上 和", "2025-05-01T00:00:00Z", "https://x", True),
        ])

    def test_long_pictures_in_the_official_style_get_the_photo(self):
        self.manager.portraits = portraits = FakePortraits(self.root)
        self.section |= {"render_png": True, "theme": "official"}
        FakeRenderer.portraits.clear()
        self.feeds["nogizaka:blog"].insert(0, article(3))
        self.check()
        self.assertEqual(FakeRenderer.portraits, [portraits.photo])
        self.section["theme"] = "sakura"
        self.feeds["nogizaka:blog"].insert(0, article(4))
        self.check()
        self.assertEqual(FakeRenderer.portraits, [portraits.photo, None])
        self.assertEqual(len(portraits.asked), 1)

    def test_the_list_and_an_article(self):
        page = self.ask("/api/site/articles?source=nogizaka:blog")
        self.assertEqual([item["entry_id"] for item in page["articles"]], ["blog-1", "blog-2"])
        self.assertEqual(self.ask("/api/site/articles?source=nogizaka:blog&q=" + quote("冬の"))["articles"][0]["entry_id"], "blog-2")
        found = self.ask("/api/site/change", {"id": "blog-11", "unread": False, "favorite": False})
        self.assertFalse(found["unread"])
        self.assertEqual(found["members"], [5])
        self.assertEqual(found["dates"][0]["day"], self.day)
        self.assertIsNone(found["neighbours"]["newer"])
        self.assertEqual(found["neighbours"]["older"]["entry_id"], "blog-12")

    def test_unknown_things_are_refused(self):
        for path in ("/api/site/articles?source=other:blog", "/api/site/article?id=none", "/api/site/picture?id=blog-1&n=9"):
            with self.subTest(path), self.assertRaises(HTTPError) as caught:
                self.ask(path)
            self.assertIn(caught.exception.code, {400, 404, 502})
            caught.exception.close()

    def test_a_picture_and_its_small_copy(self):
        with urlopen(self.address + "/api/site/picture?id=blog-1&n=1", timeout=5) as response:
            self.assertEqual(response.headers["Content-Type"], "image/jpeg")
            self.assertEqual(response.read(), PICTURE)
        with urlopen(self.address + "/api/site/thumb?id=blog-1", timeout=5) as response:
            self.assertLess(len(response.read()), len(PICTURE) / 10)
        self.ask("/api/site/change", {"id": "blog-1", "keep": "small"})
        with urlopen(self.address + "/api/site/picture?id=blog-1&n=1", timeout=5) as response:
            self.assertLess(len(response.read()), len(PICTURE))
        with urlopen(self.address + "/api/site/picture?id=blog-1&n=1&original=1", timeout=5) as response:
            self.assertEqual(response.read(), PICTURE)

    def test_the_former_photos_are_asked_for_by_name(self):
        with patch.object(server, "PORTRAITS", SimpleNamespace(trace=lambda name: {"member": name})):
            answer = self.ask("/api/blog/portraits/trace", {"member": "井上 和"})
        self.assertEqual(answer["trace"], {"member": "井上 和"})

    def test_letters_of_a_member(self):
        root = self.root / "downloads" / "nogizaka" / "group-7"
        root.mkdir(parents=True)
        atomic_write_json(root / "letters.json", {"letters": [{"id": 3, "text": "こんにちは", "sent_at": "2026-01-02T03:04:05Z"}]})
        with patch.object(server, "LETTERS", LetterBox(server.archive_root, None)):
            [letter] = self.ask("/api/library/letters?service=nogizaka&group=7")["letters"]
            self.assertEqual((letter["text"], letter["picture"]), ("こんにちは", False))
            with self.assertRaises(HTTPError):
                self.ask("/api/library/letter?service=nogizaka&group=7&id=3")

    def test_blogs_are_collected_on_demand(self):
        asked = []
        with patch.object(self.manager.archive, "order", lambda *order: asked.append(order)), \
                patch.object(self.manager.archive, "cancel", lambda: asked.append("stop")):
            self.ask("/api/site/collect", {"service": "nogizaka", "names": ["井上 和"], "pictures": "small"})
            self.ask("/api/site/collect", {"stop": True})
        self.assertEqual(asked, [("nogizaka", ["井上 和"], "small"), "stop"])
        self.assertEqual(self.ask("/api/site/collecting")["waiting"], 0)

    def test_a_member_who_is_leaving(self):
        day, last = japanese(9)
        self.feeds["nogizaka:news"].insert(0, article(
            13, title="久保史緒里のブログクローズに関しまして", text=f"{day}の正午を目処に作業を行い、クローズさせていただきます。",
        ))
        self.manager.check(self.manager.settings())
        [member] = self.ask("/api/site/overview?service=nogizaka")["farewells"]
        self.assertEqual((member["name"], member["group_id"], member["until"]), ("久保 史緒里", 5, last))
        self.assertEqual(member["dates"]["blog"]["time"], "12:00")
        self.assertEqual(self.ask("/api/site/overview?service=hinatazaka")["farewells"], [])
        self.ask("/api/site/farewell", {"hides": member["hides"]})
        self.assertEqual(self.ask("/api/site/overview?service=nogizaka")["farewells"], [])
        with self.assertRaises(HTTPError):
            self.ask("/api/site/farewell", {"hides": "something else"})
        # What there is of the member still says so.
        everything = self.ask("/api/library/everything?service=nogizaka&group=5")
        self.assertEqual(everything["leaving"]["until"], last)
        self.assertEqual(everything["blogs"]["have"], 1)
        self.assertEqual(everything["messages"], {"have": 0, "whole": False})
        self.assertFalse(everything["signed_in"])
        with self.assertRaises(HTTPError):
            self.ask("/api/library/everything?service=nogizaka&group=99")

    def test_everything_of_a_member_is_collected_in_one_go(self):
        blogs, history = [], []

        def not_signed_in(order):
            raise server.DownloadError("请先登录")

        with patch.object(self.manager.archive, "order", lambda *order: blogs.append(order)), \
                patch.object(server.ORGANIZER, "order_history", history.append):
            self.assertEqual(self.ask("/api/library/everything", {"service": "nogizaka", "group": 7, "photo": "original"}), {"problems": []})
            with patch.object(server.ORGANIZER, "order_history", not_signed_in):
                self.assertEqual(self.ask("/api/library/everything", {"service": "nogizaka", "group": 7})["problems"], ["请先登录"])
        self.assertEqual(blogs, [("nogizaka", ["井上 和"], "original"), ("nogizaka", ["井上 和"], "small")])
        [order] = history
        self.assertEqual((order["photo"], order["audio"], order["video"], order["first"]), ("original", True, True, ""))

    def test_the_overview_and_the_schedule(self):
        overview = self.ask("/api/site/overview?service=nogizaka")
        self.assertEqual(len(overview["blogs"]), 2)
        self.assertEqual(overview["upcoming"][0]["day"], self.day)
        self.assertEqual(self.ask("/api/site/schedule?service=hinatazaka")["items"], [])

    def test_the_official_schedule_beside_the_dates_from_the_news(self):
        item = self.announce_officially()
        other = self.announce_officially(id="nogizaka:8", title="別の番組", members=["山下 瑞月"], time="")
        self.announce_officially(id="nogizaka:9", kind="live", title="ライブ", members=[], time="", day=self.day)
        found = self.ask("/api/site/schedule?service=nogizaka")
        self.assertEqual({entry["id"]: entry["groups"] for entry in found["official"]}, {
            "nogizaka:7": [5], "nogizaka:8": [], "nogizaka:9": [],
        })
        self.assertFalse(found["checking"])
        self.assertEqual([entry["article"]["entry_id"] for entry in found["items"]], ["blog-11"])
        coming = self.ask("/api/site/overview?service=nogizaka")["upcoming"]
        self.assertEqual([entry.get("official", {}).get("id") for entry in coming], ["nogizaka:7", "nogizaka:9", None])
        reminders = self.ask("/api/site/reminder", {
            "id": item["id"], "day": item["day"], "time": "23:59", "at": f"{item['day']}T14:59:00Z",
        })["reminders"]
        self.assertEqual(reminders[0]["title"], "TBS CDTV")
        self.assertEqual(self.ask("/api/site/schedule?service=nogizaka")["reminders"], reminders)
        self.assertEqual(other["time"], "")

    def test_the_schedule_as_a_calendar(self):
        with self.assertRaises(HTTPError) as empty:
            self.ask("/api/site/schedule.ics?service=nogizaka")
        self.assertIn("还没有", json.loads(empty.exception.read())["error"])
        self.announce_officially()
        self.announce_officially(id="nogizaka:8", title="別の番組", members=["山下 瑞月"])
        for query, count in (("", 2), ("&mine=1", 1)):
            with urlopen(self.address + f"/api/site/schedule.ics?service=nogizaka{query}", timeout=5) as response:
                self.assertIn("text/calendar", response.headers["Content-Type"])
                self.assertEqual(response.read().decode().count("BEGIN:VEVENT"), count)

    def test_a_reminder_can_be_set_and_taken_back(self):
        at = (datetime.now(timezone.utc) + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        wanted = {"id": "blog-11", "day": self.day, "time": "23:59", "text": "受付", "at": at}
        reminders = self.ask("/api/site/reminder", wanted)["reminders"]
        self.assertEqual(len(reminders), 1)
        self.assertEqual(self.ask("/api/site/article?id=blog-11")["reminders"], reminders)
        self.assertEqual(self.ask("/api/site/reminder", {"remove": reminders[0]["id"]})["reminders"], [])
        with self.assertRaises(HTTPError) as caught:
            self.ask("/api/site/reminder", wanted | {"day": "2026-99-99"})
        caught.exception.close()

    def test_a_server_is_tried_before_it_is_saved(self):
        def fetch(url, *_args, **_options):
            if "/news" in url:
                raise blog_rss.BlogRssError("RSS 服务器上没有这个地址")
            return {"feed": {}, "entries": [article(1)]}

        with patch.object(server, "fetch_blog_feed", side_effect=fetch):
            results = self.ask("/api/site/try-server", {"server": "http://192.168.1.5:1200"})["results"]
        self.assertEqual([not item["error"] for item in results], [True, True, False, False])


class NoticeTests(SiteCase):
    def announce(self, *ids):
        server.announce_articles([self.manager.detail(f"blog-{number}") for number in ids])

    def test_one_notification_for_everything_new(self):
        self.announce(1, 2, 11)
        self.assertEqual(len(self.notices), 1)
        self.assertEqual(self.place, {"service": "nogizaka", "kind": "news"})
        self.announce(1)
        self.assertIn("久保史緒里", " ".join(self.notices[1]))
        self.assertEqual(self.place, {"service": "nogizaka", "kind": "blog", "article": "blog-1", "group": 5})

    def test_a_silent_member_is_silent_here_too(self):
        self.library.reader.flag("muted", "nogizaka:5", True)
        self.announce(1)
        self.assertEqual(self.notices, [])
        self.announce(11)  # news are not the member's own words
        self.assertEqual(len(self.notices), 1)

    def test_only_what_concerns_the_subscribed_members(self):
        settings = replace(self.manager.settings(), subscribed_only=True)
        with patch.object(self.manager, "settings", return_value=settings):
            self.announce(12)
            self.assertEqual(self.notices, [])
            self.announce(11)
            self.assertEqual(len(self.notices), 1)

    def test_a_reminder_says_when_it_is(self):
        self.assertTrue(server.show_reminder(
            {"id": "x", "service": "nogizaka", "title": "抽选", "text": "受付", "day": self.day, "time": "23:59", "at": 0}
        ))
        self.assertEqual(self.place, {"service": "nogizaka", "day": self.day, "entry": "x"})
        self.assertIn("23:59", self.notices[0][1])


class QqCommandTests(SiteCase):
    def answer(self, command, argument=""):
        function = {"博客": server.newest_blog_for_qq, "新闻": server.newest_news_for_qq}[command]
        return "\n".join(part["text"] for part in function(argument))

    def test_the_newest_blog(self):
        self.assertIn("タイトル1", self.answer("博客"))
        self.assertIn("冬の朝2", self.answer("博客", "井上"))
        self.assertIn("没有", self.answer("博客", "山田"))

    def test_the_latest_news(self):
        self.assertIn("グッズ12", self.answer("新闻"))
        self.assertNotIn("グッズ12", self.answer("新闻", "久保"))

    def test_the_schedule(self):
        answer = "\n".join(part["text"] for part in server.schedule_for_qq())
        self.assertIn("23:59 截止 · 久保史緒里 出演11", answer)

    def test_the_schedule_of_one_member(self):
        self.announce_officially()
        self.announce_officially(id="nogizaka:8", title="別の番組", members=["山下 瑞月"])
        both = "\n".join(part["text"] for part in server.schedule_for_qq())
        self.assertIn("23:59 · TBS CDTV（久保 史緒里）", both)
        self.assertNotIn("別の番組", both)
        one = "\n".join(part["text"] for part in server.schedule_for_qq("山下"))
        self.assertIn("TBS 別の番組", one)
        self.assertNotIn("CDTV", one)
        self.assertIn("没有找到", server.schedule_for_qq("山田")[0]["text"])

    def test_robots_must_not_send_links(self):
        found = self.manager.detail("blog-1") | {"body": "詳細 https://example.test/a をご覧ください"}
        self.assertNotIn("http", server.article_parts(found, media=False)[0]["text"])


class NetworkTroubleTests(unittest.TestCase):
    def test_the_reason_is_told_in_words(self):
        self.assertIn("没有程序", blog_rss.network_trouble(URLError(ConnectionRefusedError(111, "refused"))))
        self.assertIn("很久", blog_rss.network_trouble(TimeoutError()))
        self.assertIn("断开", blog_rss.network_trouble(ConnectionResetError()))


if __name__ == "__main__":
    unittest.main()
