"""What the robot answers in QQ, from the messages, blogs and news on this computer."""

import json
import re
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import server
from answering import answers as qq_answers
from answering.answers import QqAnswers
from answering.sheets import GAP
from history import JAPAN
from nogizaka_downloader import DownloadError, format_timestamp

sys.path.insert(0, str(Path(__file__).parent))
from test_articles import article
from test_sheets import COLOURS, WITH_PILLOW, photo
from test_site_server import SiteCase

GROUP, ALONE = "qq:GroupMessage:1", "qq:FriendMessage:1"


def moment(days=0, clock="12:00"):
    """A time on a day in Japan, so many days ago."""
    day = datetime.now(JAPAN) - timedelta(days=days)
    hour, minute = clock.split(":")
    return format_timestamp(day.replace(hour=int(hour), minute=int(minute), second=0, microsecond=0))


def day(days=0):
    return f"{datetime.now(JAPAN) - timedelta(days=days):%Y-%m-%d}"


class Site:
    """The part of the organizer that is needed here."""

    def __init__(self):
        self.complete, self.asked, self.problems, self.missing = True, [], [], set()
        self.shown, self.slow = [], None

    def day_is_complete(self, service, day, group):
        return self.complete

    def look_up(self, service, day, group):
        self.asked.append((service, day, group))
        if self.slow:
            self.slow.wait(10)
        return {"problems": self.problems}

    def media(self, service, group, message, key):
        self.shown.append(message)
        if message in self.missing:
            raise DownloadError("已经找不到")
        return b"picture", "image/jpeg"


class AnswerCase(SiteCase):
    def setUp(self):
        super().setUp()
        self.site = Site()
        self.media = True
        self.receiving = True
        self.goes_on = False
        self.robot = QqAnswers(
            library=lambda: self.library, organizer=lambda: self.site, articles=lambda: self.manager,
            schedule=lambda: server.SCHEDULE, upcoming=server.upcoming, write=server.telegram_message_text,
            status=lambda: "正在接收", with_media=lambda: self.media, receiving=lambda: self.receiving,
            folder=self.root / "state" / "qq-files", goes_on=lambda umo: self.goes_on,
        )

    def save(self, group, number, published_at, text="", kind="text", name="山下 美月", zh=""):
        archive = self.root / "downloads" / "nogizaka" / f"group-{group}"
        (archive / "metadata").mkdir(parents=True, exist_ok=True)
        (archive / "group.json").write_text(json.dumps({"id": group, "name": name}), encoding="utf-8")
        message = {"id": number, "type": kind, "text": text, "translation_zh": zh, "published_at": published_at}
        if kind != "text":
            message["file"] = "https://example.com/a"
        (archive / "metadata" / f"{number}.json").write_text(json.dumps(message), encoding="utf-8")

    def ask(self, text, umo=GROUP):
        return self.robot.answer(umo, text)

    def text(self, text, umo=GROUP):
        return "\n".join(part["text"] for part in self.ask(text, umo))

    def kinds(self, parts):
        return [part["kind"] for part in parts]


class MessageTests(AnswerCase):
    def setUp(self):
        super().setUp()
        self.save(1, 1, moment(1, "10:05"), "%%%、おはよう", zh="%%%，早上好")
        self.save(1, 2, moment(1, "23:59"), "クリスマス", "picture")
        self.save(1, 3, moment(0, "00:01"), "今日も")
        self.save(2, 4, moment(1, "11:00"), "井上です", name="井上 和")

    def test_the_newest(self):
        self.assertIn("今日も", self.text("最新"))
        self.assertIn("井上です", self.text("最新 井上"))
        self.assertIn("井上です", self.text("井上"))
        two = self.ask("最新 山下 2")
        self.assertEqual(self.kinds(two), ["text", "photo"])
        self.assertIn("山下 美月 · 最新 2 条", two[0]["text"])
        self.assertLess(two[0]["text"].index("クリスマス"), two[0]["text"].index("今日も"))

    def test_a_day_is_one_text_with_its_pictures(self):
        parts = self.ask("昨天 山下")
        self.assertEqual(self.kinds(parts), ["text", "photo"])
        first = parts[0]["text"]
        self.assertIn("山下 美月 · 昨天（", first)
        self.assertIn("10:05\nあなた、おはよう\n译：你，早上好", first)
        self.assertIn("23:59 ［照片 1］\nクリスマス", first)
        self.assertNotIn("今日も", first)
        self.assertEqual(parts[1]["text"], "照片 1 · 23:59")
        self.assertEqual(Path(parts[1]["path"]).read_bytes(), b"picture")

    def test_everybody_of_a_day_is_named(self):
        text = self.text(day(1)[5:])
        self.assertIn("3 条", text)
        self.assertIn("11:00 井上 和", text)
        self.assertIn("10:05 山下 美月", text)

    def test_only_one_kind(self):
        self.assertEqual(self.kinds(self.ask("照片")), ["photo"])
        self.assertIn("没有找到语音", self.text("昨天的语音").replace("山下 美月的", ""))
        self.media = False
        self.assertIn("照片可在电脑上的程序里查看", self.text("昨天 照片"))

    def test_nothing_was_sent(self):
        self.assertIn("没有找到井上 和的消息", self.text("今天 井上"))
        self.assertIn("还没有到", self.text("明天 井上"))
        self.assertIn("可以查询：", self.text("最新 山田"))
        self.assertIn("没有看懂", self.text("你好呀"))
        self.assertIn("没有“2-30”", self.text("2-30"))

    def test_searching(self):
        self.assertIn("おはよう", self.text("搜索 早上"))
        self.assertIn("没有找到写着“ねこ”的消息", self.text("搜索 ねこ"))
        self.assertIn("没有找到", self.text("搜索 早上 今天"))

    def test_a_long_day_comes_in_pieces(self):
        for number in range(20, 27):
            self.save(1, number, moment(3, f"10:{number}"), f"写真{number}", "picture")
        first = self.ask(day(3)[5:])
        self.assertEqual(self.kinds(first), ["text"] + ["photo"] * 4)
        self.assertIn("还有 3 张照片，发送", first[-1]["text"])
        self.assertEqual(len(self.site.shown), 4)  # the others only when they are asked for
        rest = self.ask("更多")
        self.assertEqual([part["text"].partition(" · ")[0] for part in rest], ["照片 5", "照片 6", "照片 7"])
        self.assertIn("没有更多", self.text("更多"))
        self.assertEqual(len(self.ask(day(3)[5:], ALONE)), 4)
        self.assertIn("没有更多", self.text("更多"))  # every chat has its own

    def test_the_hint_does_not_get_lost_behind_a_video(self):
        for number in range(20, 26):
            self.save(1, number, moment(3, f"10:{number}"), "", "video")
        parts = self.ask(day(3)[5:])
        self.assertEqual(self.kinds(parts), ["text", "video", "video", "video", "text"])
        self.assertIn("还有 3 段视频", parts[-1]["text"])

    def test_a_picture_that_is_gone_leaves_its_text(self):
        self.site.missing.add(2)
        part = self.ask("最新 照片")[0]
        self.assertEqual((part["kind"], part["path"]), ("text", ""))
        self.assertIn("クリスマス", part["text"])
        self.assertIn("没有取到", part["text"])

    def test_the_site_is_asked_once_for_a_day_that_is_not_complete(self):
        self.ask("昨天 山下")
        self.assertEqual(self.site.asked, [])
        self.site.complete = False
        self.ask("昨天 山下")
        self.ask("昨天 山下 照片")
        self.assertEqual(self.site.asked, [("nogizaka", day(1), 1)])
        self.ask("今天 山下")
        self.assertEqual(len(self.site.asked), 1)  # comes by itself
        self.receiving = False
        self.ask("今天 山下")
        self.assertEqual(self.site.asked[-1], ("nogizaka", day(), 1))

    def test_what_could_not_be_checked_is_said(self):
        self.site.complete, self.site.problems = False, ["断开"]
        self.assertIn("没能向官网核对", self.text("昨天 山下"))
        self.site.problems, self.site.slow = [], threading.Event()
        self.addCleanup(self.site.slow.set)
        with patch.object(qq_answers, "SITE_SECONDS", 0.05):
            text = self.text("昨天 山下")
        self.assertIn("还在向官网查", text)
        self.assertIn("おはよう", text)

    def test_old_files_go_away(self):
        self.ask("最新 照片")
        old = next(self.robot.folder.iterdir())
        with patch.object(time, "time", return_value=time.time() + 2 * qq_answers.KEEP_SECONDS):
            self.ask("最新 照片")
        self.assertFalse(old.exists())

    def test_small_answers(self):
        self.assertIn("乃木坂46：", self.text("成员"))
        self.assertIn("正在接收", self.text("状态"))
        self.assertIn("/46 博客", self.text("帮助"))
        self.assertIn("/46 最新 ", self.text(""))
        self.assertIn("往年的今天", self.text("那年今天"))
        now = datetime.now(JAPAN)
        if (now.month, now.day) != (2, 29):
            self.save(1, 50, format_timestamp(now.replace(year=now.year - 1, hour=9)), "一年前")
            self.assertIn("一年前", self.text("那年今天"))


class ArticleTests(AnswerCase):
    def setUp(self):
        super().setUp()
        self.feeds["nogizaka:blog"] += [article(3, member="井上和", title="雪", days=1, images=6)]
        self.manager.check(self.manager.settings())
        self.missing = set()
        picture = patch.object(self.manager, "picture", self.picture)
        picture.start()
        self.addCleanup(picture.stop)

    def picture(self, _, index, **__):
        if index in self.missing:
            raise DownloadError("no connection")
        return photo(COLOURS[index], (30, 40)), "image/png"

    def tall(self, parts):
        """How many photos are on each picture."""
        from PIL import Image

        return [round((Image.open(part["path"]).height + GAP) / (40 + GAP)) for part in parts if part["kind"] == "photo"]

    def days_of(self, *numbers):
        return [self.manager.detail(f"blog-{number}")["day"] for number in numbers]

    def test_blogs_of_a_day_and_the_one_that_is_chosen(self):
        other = self.days_of(2)[0]
        listed = self.ask(f"博客 {other}")
        self.assertEqual(self.kinds(listed), ["text"])
        self.assertIn("2 篇", listed[0]["text"])
        self.assertIn("冬の朝2", listed[0]["text"])
        number = re.search(r"^(\d)\. \d\d:\d\d .*中文标题", listed[0]["text"], re.MULTILINE)[1]
        chosen = self.ask(f"第{number}篇")
        self.assertIn("🕒 ", chosen[0]["text"])
        self.assertIn("本文です。", chosen[0]["text"])
        self.assertEqual(chosen[1]["text"], "【译文】中文标题\n\n中文正文")
        self.assertIn("没有更多", self.text("更多"))
        self.assertIn("先发送", self.text("第9篇"))

    @unittest.skipUnless(WITH_PILLOW, "needs Pillow")
    def test_all_photos_come_at_once(self):
        found = self.ask("博客 井上")
        self.assertEqual(self.kinds(found), ["text"] * 2 + ["photo"] * 3)
        self.assertEqual(self.tall(found), [2, 2, 2])
        self.assertEqual([part["text"] for part in found[2:]], ["6 张照片，按顺序拼成 3 张图", "", ""])
        self.assertNotIn("更多", found[0]["text"])
        self.assertIn("没有更多", self.text("更多"))
        self.assertEqual(self.tall(self.ask("博客 井上", ALONE)), [3, 3])  # one reply less

    @unittest.skipUnless(WITH_PILLOW, "needs Pillow")
    def test_a_photo_that_is_missing_is_told_and_comes_later(self):
        self.missing = {1, 5}
        found = self.ask("博客 井上")
        self.assertEqual(self.tall(found), [1, 2, 1])
        self.assertEqual(found[2]["text"], "6 张照片，按顺序拼成 3 张图")
        self.assertEqual(found[-1]["text"], "有 2 张照片没有取到，发送“/46 更多”再试一次")
        self.missing = {5}
        found = self.ask("更多")
        self.assertEqual((self.kinds(found), self.tall(found)), (["photo", "text"], [1]))
        self.assertIn("有 1 张照片没有取到", found[-1]["text"])
        self.missing = set()
        self.assertEqual(self.kinds(self.ask("更多")), ["photo"])
        self.assertIn("没有更多", self.text("更多"))

    @unittest.skipUnless(WITH_PILLOW, "needs Pillow")
    def test_a_long_text_comes_first(self):
        whole = self.manager.detail
        long = lambda number: whole(number) | {"body": "あ" * 2000, "translation": "啊" * 5800}
        with patch.object(self.manager, "detail", long):
            first, second = self.ask("博客 井上"), self.ask("更多")
        self.assertEqual(self.kinds(first), ["text"] * 5)
        self.assertTrue(first[0]["text"].endswith("あ\n（原文 1/2）"))
        self.assertTrue(first[2]["text"].startswith("【译文】中文标题\n\n啊"))
        self.assertTrue(first[-1]["text"].endswith("啊\n（译文 3/4）\n\n还有后面的文字和 6 张照片，发送“/46 更多”接着看"), first[-1]["text"][-60:])
        self.assertEqual((self.kinds(second), self.tall(second)), (["text"] + ["photo"] * 4, [2, 2, 1, 1]))
        self.assertTrue(second[0]["text"].endswith("（译文 4/4）"))

    @unittest.skipUnless(WITH_PILLOW, "needs Pillow")
    def test_a_robot_that_may_go_on_does(self):
        whole, self.goes_on = self.manager.detail, True
        long = lambda number: whole(number) | {"body": "あ" * 2000, "translation": "啊" * 5800}
        with patch.object(self.manager, "detail", long):
            found = self.ask("博客 井上")
        self.assertEqual(self.kinds(found), ["text"] * 6 + ["photo"] * 4)
        self.assertEqual([bool(part.get("after")) for part in found], [False] * 5 + [True] * 5)
        self.assertEqual(self.tall(found), [2, 2, 1, 1])
        self.assertTrue(found[4]["text"].endswith("还有后面的文字和 6 张照片，会接着发。没有收全时，发送“/46 更多”"), found[4]["text"][-60:])
        again = self.ask("更多")  # in case QQ did not let it through
        self.assertEqual((self.kinds(again), self.tall(again)), (["text"] + ["photo"] * 4, [2, 2, 1, 1]))
        self.assertFalse([part for part in again if "after" in part])
        # What fits into the replies stays there.
        found = self.ask("博客 井上")
        self.assertEqual((len(found), [part for part in found if "after" in part]), (5, []))
        self.assertNotIn("更多", "".join(part["text"] for part in found))

    @unittest.skipUnless(WITH_PILLOW, "needs Pillow")
    def test_a_new_article_has_all_photos(self):
        found = self.robot.new_article("blog-3")
        self.assertEqual((self.kinds(found), self.tall(found)), (["text"] * 2 + ["photo"] * 4, [2, 2, 1, 1]))
        self.assertIn("本文です。", found[0]["text"])
        self.assertEqual(found[1]["text"], "【译文】中文标题\n\n中文正文")
        self.assertNotIn("没有取到", "".join(part["text"] for part in found))
        self.assertEqual({Path(part["path"]).parent.name for part in found[2:]}, {"qq-files-new"})
        self.missing = {0}
        found = self.robot.new_article("blog-3")
        self.assertEqual(self.tall(found), [1, 2, 1, 1])
        self.assertTrue(found[-1]["text"].endswith("（这篇有 6 张照片，1 张没有取到。发送“/46 博客 井上和”再看）"), found[-1]["text"])
        self.media = False
        _, last = self.robot.new_article("blog-3")
        self.assertTrue(last["text"].endswith("（6 张照片可在电脑上的程序里查看）"))

    def test_one_member(self):
        self.assertIn("井上和", self.text("博客 井上 2篇"))
        self.assertNotIn("久保", self.text("博客 井上 2篇"))
        self.assertIn("没有“山田”的博客", self.text("博客 山田"))
        self.assertIn("没有“久保”的博客", self.text("博客 久保 2001-01-01"))
        self.assertIn("井上和", self.text("井上"))  # no messages of this member, but blogs

    def test_without_pictures(self):
        self.media = False
        parts = self.ask("博客 井上")
        self.assertEqual(set(self.kinds(parts)), {"text"})

    def test_news(self):
        self.assertIn("1. ", self.text("新闻"))
        self.assertIn("グッズ12", self.text(f"新闻 {self.days_of(12)[0]}"))
        self.assertIn("没有新闻", self.text("新闻 2001-01-01"))

    def test_the_schedule_of_a_day(self):
        self.announce_officially(time="00:01")
        self.assertIn("00:01 · TBS CDTV", self.text("日程 今天"))
        self.assertNotIn("CDTV", self.text("日程 明天"))
        self.assertIn("23:59 截止", self.text(f"日程 {self.day}"))
        self.assertIn("没有找到“山田”的日程", self.text("日程 今天 山田"))


class FileTests(unittest.TestCase):
    """Files that are not in the folder of the messages."""

    def test_only_files_of_an_answer_can_be_fetched(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(server, "OFFERED", {}):
            path = Path(folder).resolve() / "0123.jpg"
            path.write_bytes(b"picture")
            part = server.for_qq_plugin({"kind": "photo", "text": "", "path": str(path)})
            self.assertEqual(part["url"], "/qq-file/0123.jpg")
            self.assertEqual(server.OFFERED, {"/qq-file/0123.jpg": path})
            self.assertEqual(server.for_remote_plugin(part)["path"], "")
            with patch.object(server, "MOST_OFFERED", 1):
                server.offer("/qq-file/other.jpg", path)
            self.assertEqual(list(server.OFFERED), ["/qq-file/other.jpg"])


# The tests of the base classes run in their own modules.
del SiteCase, AnswerCase


if __name__ == "__main__":
    unittest.main()
