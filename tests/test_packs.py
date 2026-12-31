import http.client
import io
import json
import re
import sys
import threading
import time
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

import blog_archive
import packs
import server
from answering import packing
from answering.feeds import BlogRssError
from history import History
from nogizaka_downloader import DownloadError
from packs import PackDesk, span_words
sys.path.insert(0, str(Path(__file__).parent))
import test_blog_archive
from test_articles import PICTURE, ArticleCase
from test_library import LibraryCase
from test_organizer import OrganizerCase

NAME = "五百城 茉央"


def until(condition, seconds=10):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.005)


class NameTests(ArticleCase):
    def test_a_period_in_a_few_words(self):
        for days, words in (
            (("", "9999"), "全部"), (("2026-12-01", "2026-12-31"), "2026-12"), (("2026-01-01", "2026-12-31"), "2026"),
            (("2026-12-05", "2026-12-05"), "2026-12-05"), (("2026-12-05", "2026-12-31"), "2026-12-05 至 2026-12-31"),
            (("2026-12-05", "9999"), "2026-12-05 至 现在"), (("", "2026-12-05"), "最早 至 2026-12-05"),
        ):
            with self.subTest(days=days):
                self.assertEqual(span_words(*days), words)


class DeskTests(ArticleCase):
    def setUp(self):
        super().setUp()
        self.desk = self.new_desk()

    def new_desk(self):
        desk = PackDesk(self.root / "packs", lambda: self.manager)
        self.addCleanup(desk.stop)
        return desk

    def files(self):
        return sorted(path.name for path in (self.root / "packs").glob("*"))

    def draw(self, desk, *days, title="消息图片 2026-12", member="佐倉 ひより", **more):
        job = desk.begin("messages", title, member, **({"by_member": False, "by_month": False} | more))
        for day in days:
            desk.add_page(job["id"], member=member, day=day, part=1, parts=1, suffix=".png", data=b"png")
        return job["id"]

    def names(self, desk):
        with zipfile.ZipFile(desk.file(desk.ready["id"])[0]) as archive:
            self.assertIsNone(archive.testzip())
            return archive.namelist()

    def test_a_finished_one_is_still_there_after_a_restart(self):
        number = self.draw(self.desk, "2026-12-01", "2026-12-03")
        ready = self.desk.finish(number, ["有 1 张没有取到"])
        self.assertEqual((ready["count"], ready["file"]), (2, "佐倉 ひより 消息图片 2026-12.zip"))
        self.assertEqual(self.names(self.desk), ["2026-12-01.png", "2026-12-03.png"])
        (self.root / "packs" / "old.part").write_bytes(b"left over")
        again = self.new_desk()
        self.assertEqual(again.status()["ready"], ready)
        self.assertEqual(self.files(), [f"{number}.zip", "ready.json"])
        again.was_saved(number)
        with patch.object(packs, "KEPT_AFTER_SAVING", -1):
            self.assertIsNone(again.status()["ready"])
        self.assertEqual(self.files(), [])
        with self.assertRaisesRegex(DownloadError, "已经不在"):
            again.file(number)

    def test_a_saved_one_goes_away_by_itself(self):
        with patch.object(packs, "KEPT_AFTER_SAVING", -0.9):
            ready = self.desk.finish(self.draw(self.desk, "2026-12-01"))
            self.desk.was_saved(ready["id"])
            until(lambda: not self.files())
        self.assertIsNone(self.desk.ready)

    def test_folders_follow_what_is_in_it(self):
        number = self.draw(self.desk, "2026-11-30", "2026-12-01", by_member=True, by_month=True)
        self.desk.add_page(number, member="A/B:C", day="2026-12-02", part=2, parts=3, suffix=".jpg", data=b"x")
        self.desk.finish(number)
        self.assertEqual(self.names(self.desk), [
            "佐倉 ひより/2026-11/2026-11-30.png", "佐倉 ひより/2026-12/2026-12-01.png", "A B C/2026-12/2026-12-02_02.jpg",
        ])

    def test_two_pictures_never_share_a_name(self):
        number = self.draw(self.desk)
        for name in ("a.jpg", "A.jpg", "a.jpg"):
            self.desk.add(number, name, b"x", "2026-12-01T00:00:00Z")
        self.desk.finish(number)
        self.assertEqual(self.names(self.desk), ["a.jpg", "A (2).jpg", "a (3).jpg"])

    def test_one_at_a_time_and_nothing_left_after_stopping(self):
        number = self.draw(self.desk, "2026-12-01")
        with self.assertRaisesRegex(DownloadError, "还在打包"):
            self.draw(self.desk)
        self.assertEqual(self.desk.cancel()["job"], None)
        self.assertEqual(self.files(), [])
        for use in (lambda: self.desk.step(number, done=1), lambda: self.desk.finish(number)):
            with self.assertRaisesRegex(DownloadError, "已经停止"):
                use()

    def test_a_page_that_is_gone_does_not_block_the_next(self):
        self.draw(self.desk, "2026-12-01")
        self.assertTrue(self.desk.status()["job"])
        with patch.object(packs, "SILENCE", -1):
            self.assertIsNone(self.desk.status()["job"])
        self.assertEqual(self.files(), [])
        self.draw(self.desk, "2026-12-01")

    def test_nothing_to_pack_and_a_full_disk(self):
        with self.assertRaisesRegex(DownloadError, "没有做出"):
            self.desk.finish(self.draw(self.desk))
        number = self.draw(self.desk)
        with patch.object(zipfile.ZipFile, "writestr", side_effect=OSError(28, "No space")), \
                self.assertRaisesRegex(DownloadError, "空间"):
            self.desk.add(number, "a.jpg", b"x", "")
        self.assertIsNone(self.desk.status()["job"])
        self.assertEqual(self.files(), [])


class BlogPackTests(ArticleCase):
    page = test_blog_archive.CollectingTests.page

    def setUp(self):
        super().setUp()
        self.blogs = {"55396": list(range(100000, 100120))}
        self.asked, self.offline, self.gate = [], 0, None
        for module, name, value in ((blog_archive, "PAUSE_SECONDS", 0), (blog_archive, "PATIENCE", (0, 0)), (packing, "PATIENCE", 0)):
            context = patch.object(module, name, value)
            context.start()
            self.addCleanup(context.stop)
        self.manager.archive.fetcher = self.page
        self.desk = PackDesk(self.root / "packs", lambda: self.manager)
        self.addCleanup(self.desk.stop)

    def pack(self, first="", last="9999", names=(NAME,)):
        self.desk.order_blogs("nogizaka", list(names), first, last, who=names[0])
        until(lambda: not self.desk.status()["job"])
        return self.desk.status()

    def read(self):
        with zipfile.ZipFile(self.desk.file(self.desk.ready["id"])[0]) as archive:
            self.assertIsNone(archive.testzip())
            return {item.filename: (archive.read(item), item.date_time) for item in archive.infolist()}

    def test_every_photo_even_of_blogs_nobody_has_seen(self):
        ready = self.pack()["ready"]
        self.assertEqual((ready["count"], ready["notes"], ready["file"]), (120, [], "五百城 茉央 博客照片 全部.zip"))
        found = self.read()
        self.assertEqual(len(found), 120)
        data, moment = found["2023-02-21 その100001 &_01.jpg"]
        self.assertEqual((data, moment), (PICTURE, (2023, 2, 21, 18, 10, 50)))
        # Nothing of it takes room among the articles, or is told to anybody.
        self.assertEqual((self.announced, self.sent, self.for_qq), ([], [], []))
        self.assertEqual(list((self.root / "downloads").rglob("*.jpg")), [])
        self.assertFalse(self.manager.seen_pictures)

    def test_only_some_days_need_only_some_pages(self):
        ready = self.pack("2023-02-10", "2023-02-12")["ready"]
        days = {name[:10] for name in self.read()}
        self.assertEqual(days, {"2023-02-10", "2023-02-11", "2023-02-12"})
        self.assertEqual(ready["title"], "博客照片 2023-02-10 至 2023-02-12")
        self.assertEqual(len(self.asked), 1)

    def test_years_and_members_get_their_folders(self):
        page = test_blog_archive.nogizaka_page([1, 2], 2).replace("2023/02/03", "2022/12/31")
        self.manager.archive.fetcher = lambda address: (page.encode(), None)
        self.pack(names=(NAME, "久保 史緒里"))
        self.assertEqual(sorted(name.rpartition("/")[0] for name in self.read()), ["五百城 茉央/2022", "五百城 茉央/2023"])

    def test_the_site_does_not_answer(self):
        self.pack()
        self.offline = 9
        state = self.pack()
        self.assertEqual(state["ready"]["count"], 120)
        self.assertRegex(state["ready"]["notes"][0], "官网现在读不到.*可能少几篇")

    def test_some_photos_are_gone(self):
        lost = {"100003", "100007"}

        def fetch(url):
            self.loaded.append(url)
            if re.search(r"(\d+)\.jpg", url)[1] in lost:
                raise BlogRssError("没有这张图")
            return PICTURE, "image/jpeg"

        self.manager.picture_fetcher = fetch
        ready = self.pack()["ready"]
        self.assertEqual((ready["count"], ready["notes"]), (118, ["有 2 张没有取到"]))
        self.assertEqual(sum("100003" in url for url in self.loaded), 2, "tried once more")

    def test_it_gives_up_if_none_can_be_read(self):
        def fetch(url):
            self.loaded.append(url)
            raise BlogRssError("没有网络")

        self.manager.picture_fetcher = fetch
        state = self.pack()
        self.assertEqual((state["ready"], state["trouble"]), (None, "官网现在读不到照片，请过一会儿再试"))
        self.assertLess(len(self.loaded), 20)

    def test_a_small_picture_is_better_than_none(self):
        self.pack("2023-02-10", "2023-02-10")
        rows = self.manager.store.of_members("nogizaka:blog", [NAME], "2023-02-10", "2023-02-10")
        for row in rows:
            self.manager.keep(row["entry_id"])

        def fetch(_url):
            raise BlogRssError("没有网络")

        self.manager.picture_fetcher = fetch
        self.manager.release()
        ready = self.pack("2023-02-10", "2023-02-10")["ready"]
        self.assertEqual(ready["count"], len(rows))
        self.assertIn(f"有 {len(rows)} 张官网上已经没有原图", ready["notes"][0])

    def test_a_single_blog(self):
        self.pack("2023-02-10", "2023-02-10")
        self.asked.clear()
        row = self.manager.store.of_members("nogizaka:blog", [NAME])[0]
        self.desk.order_blogs("nogizaka", [], "", "", entry_id=row["entry_id"])
        until(lambda: not self.desk.status()["job"])
        ready = self.desk.status()["ready"]
        self.assertEqual((ready["count"], self.asked), (1, []))
        self.assertRegex(ready["file"], r"^五百城 茉央 2023-02-\d\d その\d+ &\.zip$")

    def test_a_closed_window_is_told(self):
        told = []
        self.desk.tell = told.append
        self.pack("2023-02-10", "2023-02-10")
        self.assertEqual(told, [], "somebody is looking")
        with patch.object(packs, "LOOKED_AT", -1):
            self.pack("2023-02-10", "2023-02-10")
            self.desk.thread.join(5)
        self.assertEqual([ready["title"] for ready in told], ["博客照片 2023-02-10"])

    def test_nothing_from_these_days(self):
        self.assertEqual(self.pack("2020-01-01", "2020-01-31")["trouble"], "这段时间没有博客")

    def test_stopping_in_the_middle(self):
        gate = threading.Event()
        self.addCleanup(gate.set)

        def fetch(url):
            self.loaded.append(url)
            gate.wait(5)
            return PICTURE, "image/jpeg"

        self.manager.picture_fetcher = fetch
        self.desk.order_blogs("nogizaka", [NAME], "", "9999", who=NAME)
        until(lambda: self.loaded)
        self.assertEqual(self.desk.cancel(), {"job": None, "ready": None, "trouble": ""})
        gate.set()
        self.desk.thread.join(5)
        self.assertLess(len(self.loaded), 10)
        self.assertEqual((self.desk.status()["trouble"], list((self.root / "packs").glob("*"))), ("", []))


class PeriodTests(LibraryCase):
    def test_what_a_period_holds(self):
        archive = self.archive()
        self.save(archive, 1, "2026-11-30T14:59:00Z", text="前の日")
        self.save(archive, 2, "2026-11-30T15:00:00Z", translation_zh="早上好")
        self.save(archive, 3, "2026-12-01T03:00:00Z", type="picture", text="", file="https://x.test/3.jpg", thumbnail="https://x.test/3s.jpg")
        self.save(archive, 4, "2026-12-03T03:00:00Z", type="picture", text="写真", file="https://x.test/4.jpg", media=".jpg")
        self.save(self.archive(2, name="水野 ことは"), 5, "2026-12-03T03:00:00Z")
        found = self.library.tally("nogizaka", 1, "2026-12-01", "2026-12-31")
        self.assertEqual(found, {
            "messages": 3, "untranslated": 1, "away": 1, "days": 2, "parts": [{"group": 1, "month": "2026-12", "days": 2}],
        })
        self.assertEqual(
            self.library.tally("nogizaka", 0, "", "9999")["parts"],
            [{"group": 1, "month": "2026-11", "days": 1}, {"group": 1, "month": "2026-12", "days": 2}, {"group": 2, "month": "2026-12", "days": 1}],
        )
        period = self.library.period("nogizaka", 1, "2026-12-01", "2026-12-31")
        self.assertEqual([(day["day"], [message["id"] for message in day["messages"]]) for day in period["days"]],
                         [("2026-12-01", [2, 3]), ("2026-12-03", [4])])
        self.assertEqual(period["senders"]["7"]["name"], "佐倉 ひより")
        self.assertEqual(self.library.period("nogizaka", 9, "", "9999"), {"days": [], "senders": {}})

    def test_several_translations_at_once(self):
        archive = self.archive()
        for number, text in ((1, "おはよう"), (2, "だめ"), (3, ""), (4, "おやすみ")):
            self.save(archive, number, f"2026-12-0{number}T03:00:00Z", text=text)

        def translator(text):
            if text == "だめ":
                raise DownloadError("没有额度")
            return f"译：{text}"

        found, trouble = self.library.translate_many("nogizaka", 1, [1, 2, 3, 99], translator)
        self.assertEqual((found, trouble), ({1: "译：おはよう"}, "没有额度"))
        messages = self.library.messages(service_id="nogizaka", group_id=1)["messages"]
        self.assertEqual([message["translation_zh"] for message in messages], ["译：おはよう", "", ""])


class MissingTests(OrganizerCase):
    def missing(self, first, last="9999"):
        return self.organizer.missing_since("nogizaka", 1, first, last)

    def test_from_when_on_something_may_be_missing(self):
        for number in range(1, 5):
            self.site.add(1, number, f"2024-05-{number:02}T01:00:00Z")
        self.assertEqual(self.missing(""), "")
        self.assertEqual(self.missing("2024-05-01", "2024-05-31"), "2024-05-01")
        self.organize()  # up to the first of July
        self.assertIsNone(self.missing("2024-05-01", "2024-05-31"))
        self.assertEqual(self.missing(""), "2024-07-01")
        self.assertIsNone(self.missing("9998-01-01"))
        History(self.root()).add_days(["2024-07-01", "2024-07-02"])
        self.assertIsNone(self.missing("2024-07-01", "2024-07-02"))
        self.assertEqual(self.missing("2024-07-01", "2024-07-31"), "2024-07-03")
        self.tokens.clear()
        self.assertIsNone(self.missing(""))


class PackEndpointTests(LibraryCase):
    def setUp(self):
        super().setUp()
        archive = self.archive()
        self.save(archive, 1, "2026-11-30T03:00:00Z")
        self.save(archive, 2, "2026-12-01T03:00:00Z")
        self.desk = PackDesk(self.root.parent / "packs", lambda: None)
        for name, value in (("SESSION", server.SessionState()), ("LIBRARY", self.library), ("PACKS", self.desk)):
            context = patch.object(server, name, value)
            context.start()
            self.addCleanup(context.stop)
        self.httpd = server.LocalHttpServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def ask(self, path, body=None, kind="application/json"):
        with closing(http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=10)) as connection:
            data = json.dumps(body).encode() if isinstance(body, dict) else body
            connection.request("GET" if body is None else "POST", path, data, {"Content-Type": kind} if data else {})
            response = connection.getresponse()
            return response.status, response.read(), response.headers

    def json(self, path, body=None):
        status, data, _ = self.ask(path, body)
        return status, json.loads(data)

    def test_from_the_plan_to_the_file(self):
        wish = {"service": "nogizaka", "group": 1, "first": "2026-11-01", "last": ""}
        status, plan = self.json(f"/api/pack/plan?{urlencode({'kind': 'messages'} | wish)}")
        self.assertEqual((status, plan["messages"], plan["days"], plan["months"]), (200, 2, 2, ["2026-12", "2026-11"]))
        self.assertEqual((plan["missing"], plan["signed_in"]), ([], False))
        _, job = self.json("/api/pack", {"action": "begin", "kind": "messages"} | wish)
        self.assertEqual((job["who"], job["total"], [part["month"] for part in job["parts"]]), ("佐倉 ひより", 2, ["2026-11", "2026-12"]))
        _, found = self.json(f"/api/pack/messages?{urlencode(wish | {'last': '2026-11-30'})}")
        self.assertEqual([day["day"] for day in found["days"]], ["2026-11-30"])
        picture = f"/api/pack/picture?{urlencode({'id': job['id'], 'member': '佐倉 ひより', 'day': '2026-12-01', 'part': 1, 'parts': 1})}"
        self.assertEqual(self.ask(picture, b"png", "image/png")[0], 200)
        self.assertEqual(self.ask(picture, b"text", "text/html")[0], 400)
        self.assertEqual(self.ask(picture.replace("2026-12-01", "..%2F..%2Fx"), b"png", "image/png")[0], 400)
        _, ready = self.json("/api/pack", {"action": "finish", "id": job["id"], "notes": ["有 1 张没有取到"]})
        status, data, headers = self.ask(f"/api/pack/file?id={ready['id']}&asks=1")
        self.assertIn("filename*=UTF-8''%E4%BD%90", headers["Content-Disposition"])
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertEqual(archive.namelist(), ["2026-12/2026-12-01.png"])
        self.assertFalse(self.json("/api/pack")[1]["ready"]["saved"], "the user may have said no")
        self.assertTrue(self.json("/api/pack", {"action": "saved", "id": ready["id"]})[1]["ready"]["saved"])
        self.assertIsNone(self.json("/api/pack", {"action": "forget"})[1]["ready"])
        self.assertEqual(self.ask(f"/api/pack/file?id={ready['id']}")[0], 400)

    def test_wishes_that_make_no_sense(self):
        for wish, words in (
            ({"first": "2026"}, "日期无效"), ({"first": "2026-12-02", "last": "2026-12-01"}, "前面"),
            ({"first": "2020-01-01", "last": "2020-01-31"}, "没有消息"), ({"group": 99}, "没有消息"),
        ):
            with self.subTest(wish=wish):
                status, answer = self.json("/api/pack", {"action": "begin", "kind": "messages", "service": "nogizaka", "group": 1} | wish)
                self.assertEqual(status, 400)
                self.assertIn(words, answer["error"])
        self.assertEqual(self.json("/api/pack", {"action": "dance"})[0], 400)


class PackPageTests(ArticleCase):
    script = (Path(server.__file__).parent / "ui" / "pack.js").read_text(encoding="utf-8")

    def body(self, name):
        return re.search(rf"function {name}\(.*?\n}}\n", self.script, re.DOTALL)[0]

    def test_a_closed_window_stays_until_the_pictures_are_drawn(self):
        body = self.body("packMessages")
        self.assertLess(body.index("work.running += 1"), body.index("fetchMissing"))
        self.assertIn("work.running -= 1", body[body.index("finally"):])

    def test_a_window_out_of_sight_asks_nothing(self):
        body = self.body("packIsReady")
        self.assertLess(body.index("shell() && document.hidden"), body.index("savePack()"))

    def test_only_the_own_work_is_stopped(self):
        """What another window packs goes on if this one cannot begin."""
        self.assertIn('if (run.id) void post("/api/pack", { action: "cancel" })', self.body("packMessages"))
        self.assertIn("if (!run || run.id)", self.body("stopPack"))
        begun = self.body("packMessages").split('action: "begin"')[1]
        self.assertLess(begun.index('if (run.stopped) return void post("/api/pack", { action: "cancel" })'), begun.index("setInterval"))

    def test_no_picture_is_too_large_for_a_telephone(self):
        self.assertIn("height > TALLEST", self.body("drawPackDay"))
        self.assertIn("Math.sqrt(MOST_DOTS / (width * tall))", self.body("drawPackDay"))
