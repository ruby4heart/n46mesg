"""What the robot answers in QQ, from the messages, blogs and news on this computer."""

import json
import re
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import server
from answering import answers as qq_answers
from answering.answers import QqAnswers
from answering.official import OldBlogs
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


def on_the_site(*blogs, total=None):
    """The list of the official site: a day, a member and a title for each."""
    rows = [
        {
            "code": f"9{index}", "title": title, "name": name, "date": f"{day.replace('-', '/')} 20:00",
            "link": f"https://www.nogizaka46.com/s/n46/diary/detail/9{day.replace('-', '')}{index}?ima=0000",
            "text": f"<p>{title}の本文</p><img src='/images/{index}.jpg'>",
        }
        for index, (day, name, title) in enumerate(blogs)
    ]
    return f"({json.dumps({'count': str(total or len(rows)), 'data': rows})});"


def official_page(pages, address):
    """What the official site answers: one of the pages, or that it has nothing."""
    found = next((page for part, page in pages.items() if part in address), None)
    if isinstance(found, Exception):
        raise found
    return found or ('({"count": "0", "data": []});' if "nogizaka46" in address else "<html></html>")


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
        self.how = "sheet"
        self.pages, self.read = {}, []  # of the official blogs
        self.manager.old_blogs = OldBlogs(self.manager.old_blogs.keep, self.official, self.manager.member_number, pause=0)
        self.robot = QqAnswers(
            library=lambda: self.library, organizer=lambda: self.site, articles=lambda: self.manager,
            schedule=lambda: server.SCHEDULE, upcoming=server.upcoming, write=server.telegram_message_text,
            status=lambda: "正在接收", with_media=lambda: self.media, receiving=lambda: self.receiving,
            folder=self.root / "state" / "qq-files", goes_on=lambda umo: self.goes_on,
            photos=lambda: self.how, called=lambda: {"なぎぽん": ("井上 和",)},
        )

    def official(self, address):
        self.read.append(address)
        return official_page(self.pages, address)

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
        self.assertIn("照片可在程序里查看", self.text("昨天 照片"))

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
        self.missing, self.shown = set(), []
        picture = patch.object(self.manager, "picture", self.picture)
        picture.start()
        self.addCleanup(picture.stop)

    def picture(self, _, index, **size):
        self.shown.append(size)
        if index in self.missing:
            raise DownloadError("no connection")
        return photo(COLOURS[index], (30, 40)), "image/png"

    def tall(self, parts):
        """How many photos are on each picture."""
        from PIL import Image

        found = []
        for part in parts:
            if part["kind"] == "photo":
                with Image.open(part["path"]) as picture:
                    found.append(round((picture.height + GAP) / (40 + GAP)))
        return found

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
        self.assertTrue(last["text"].endswith("（6 张照片可在程序里查看）"))

    def test_one_member(self):
        self.assertIn("井上和", self.text("博客 井上 2篇"))
        self.assertNotIn("久保", self.text("博客 井上 2篇"))
        self.assertIn("没有找到叫“山田”的成员", self.text("博客 山田"))
        self.assertIn("雪", self.text("博客 井上 雪"))  # a word to look for behind the name
        self.assertIn("井上和", self.text("博客 雪"))
        self.assertEqual({self.text(ask) for ask in ("搜索 博客 雪", "博客 搜索 雪", "搜索 雪 博客")}, {self.text("博客 雪")})
        self.assertIn("井上和的博客里没有写到“圣诞”", self.text("博客 なぎぽん 圣诞"))
        self.assertIn("没有“久保史緒里”的博客", self.text("博客 久保 2001-01-01"))
        self.assertIn("井上和", self.text("井上"))  # no messages of this member, but blogs
        for name in ("井上 和", "いのうえ", "inoue", "なぎぽん", "和"):
            self.assertIn("井上和", self.text(f"博客 {name}").partition("】")[0], name)

    def test_photos_one_by_one(self):
        self.how = "each"
        whole = self.ask("博客 井上")
        self.assertEqual(self.kinds(whole), ["text"] * 2 + ["photo"] * 3)
        self.assertEqual([part["text"] for part in whole[2:4]], ["", ""])
        self.assertEqual(whole[-1]["text"], "还有 3 张照片，发送“/46 更多”接着看")
        self.assertEqual({call["original"] for call in self.shown}, {True})
        self.assertEqual(self.kinds(self.ask("更多")), ["photo"] * 3)
        self.assertIn("没有更多", self.text("更多"))
        self.goes_on = True
        whole = self.ask("博客 井上")
        self.assertEqual(self.kinds(whole), ["text"] * 2 + ["photo"] * 6)
        self.assertEqual([bool(part.get("after")) for part in whole], [False] * 5 + [True] * 3)
        self.assertEqual(self.kinds(self.robot.new_article("blog-3")), ["text"] * 2 + ["photo"] * 6)

    @unittest.skipUnless(WITH_PILLOW, "needs Pillow")
    def test_the_other_way_for_once(self):
        self.assertIn("先看一篇博客", self.text("原图"))
        self.how = "each"
        self.assertEqual(self.tall(self.ask("博客 井上 拼图")), [2, 2, 2])
        self.assertEqual(self.kinds(self.ask("原图")), ["photo"] * 5)
        self.assertEqual(self.kinds(self.ask("更多")), ["photo"])
        self.assertEqual(self.tall(self.ask("拼图")), [2, 1, 1, 1, 1])
        self.assertEqual({tuple(call) for call in self.shown}, {("reading",), ("original",)})

    def test_many_photos_offer_to_put_them_together(self):
        self.how = "each"
        article = self.manager.detail
        with patch.object(self.manager, "detail", lambda number: article(number) | {"pictures": 12}):
            self.missing = set(range(6, 12))
            self.assertIn("，或发送“/46 拼图”拼在一起看", self.ask("博客 井上")[-1]["text"])

    # -- blogs that are not here -------------------------------------------------

    def test_a_blog_of_years_ago(self):
        self.pages["ct="] = on_the_site(("2024-05-20", "井上 和", "五月の空"), ("2023-02-01", "井上 和", "はじめまして"))
        self.how = "each"
        found = self.ask("博客 井上 2024年5月")
        self.assertIn("五月の空の本文", found[0]["text"])
        self.assertEqual(self.kinds(found), ["text", "text", "photo"])
        self.assertEqual(found[1]["text"], "【译文】中文标题\n\n中文正文")
        self.assertEqual(self.manager.detail(self.robot._talk(GROUP)["last"])["day"], "2024-05-20")
        self.assertIn("はじめまして", self.text("博客 井上 最早"))
        self.assertIn("はじめまして", self.text("博客 和 搜索 はじめまして 2023年"))
        self.assertEqual(len(self.read), 1)  # everything of this member is here now
        self.assertEqual(self.announced, [["blog-3"]])  # nobody is told of old ones
        self.assertIn("本文", self.text("博客 井上 随机"))

    def test_a_day_nobody_was_named_for(self):
        self.pages["st=0"] = on_the_site(("2024-05-22", "井上 和", "後"), ("2024-05-20", "川﨑 桜", "前"), total=2)
        listed = self.text("博客 2024-05")
        self.assertIn("2 篇", listed)
        self.assertIn("5/22 井上 和 · 後".replace("5/22", "2024/5/22"), listed)
        self.assertTrue([address for address in self.read if "dy=202405" in address], self.read)

    def test_what_the_site_does_not_have(self):
        self.assertIn("白石麻衣的博客已经从官网撤下，只有已经存下的".replace("白石麻衣", "白石 麻衣"), self.text("博客 白石麻衣"))
        self.pages["ct="] = OSError("no connection")
        self.assertIn("官网现在读不到", self.text("博客 川崎樱 2024年"))
        self.assertIn("井上和", self.text("博客 井上"))  # and what is here is still sent

    def test_the_translation_comes_behind(self):
        self.pages["ct="] = on_the_site(("2024-05-20", "井上 和", "五月の空"))
        begun, go_on, translate = threading.Event(), threading.Event(), self.manager.translate

        def slowly(entry_id):
            begun.set()
            go_on.wait(10)
            translate(entry_id)

        with patch.object(self.manager, "translate", slowly):
            found = self.robot.answer(GROUP, "博客 井上 2024年5月", follows=True)
            self.assertEqual(self.kinds(found), ["text", "photo", "then"])
            self.assertTrue(begun.wait(5))
            self.assertNotIn("译文", found[0]["text"])
            go_on.set()
            self.assertEqual([part["text"] for part in self.robot.answer(GROUP, found[-1]["text"])], ["【译文】中文标题\n\n中文正文"])
        # Somebody who does not ask by himself is told how to.
        self.pages["ct="] = on_the_site(("2024-06-20", "川﨑 桜", "六月の空"))
        with patch.object(self.manager, "translate", lambda entry_id: time.sleep(0.3)), patch.object(qq_answers, "WAIT_SECONDS", 0.05):
            self.assertIn("过一会儿发送“/46 译文”", self.text("博客 川崎樱 2024年6月"))
            for thread in list(self.robot.translating.values()):
                thread.join(5)
        with patch.object(self.manager, "translate", side_effect=DownloadError("余额不足")):
            self.assertIn("没能翻译：余额不足", self.text("译文"))
        self.assertEqual(self.ask("译文")[0]["text"], "【译文】中文标题\n\n中文正文")

    def test_without_a_translation(self):
        self.pages["ct="] = on_the_site(("2024-05-20", "井上 和", "五月の空"))
        with patch.object(self.manager, "translates", lambda entry_id: False):
            self.assertNotIn("译文", self.text("博客 井上 2024年5月"))
            self.assertIn("没有译文", self.text("译文"))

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

    def test_what_the_day_brings_in_the_morning(self):
        self.assertEqual(self.robot.morning([]), [])
        self.announce_officially(time="00:01")
        whole = self.robot.morning([])
        self.assertEqual(self.kinds(whole), ["text"])
        self.assertRegex(whole[0]["text"], r"^早上好！今天 \d+月\d+日 周.（日本时间）\n\n(?s:.*)00:01 · TBS CDTV")
        self.assertEqual(self.robot.morning(["一ノ瀬 美空"]), [])  # who has nothing on that day
        with patch.object(qq_answers, "MORNING_LINES", 0):
            self.assertIn("还有 1 项，发送“/46 日程 今天”看全部", self.robot.morning([])[0]["text"])

    def test_who_is_meant_by_several_names(self):
        self.assertEqual(self.robot.whom("井上"), (["井上 和"], []))
        self.assertEqual(set(self.robot.whom("なぎぽん 川崎樱")[0]), {"井上 和", "川﨑 桜"})
        self.assertEqual(self.robot.whom("白石麻衣"), (["白石 麻衣"], []))  # nobody else is called that
        self.assertEqual(self.robot.whom("井上 ナナシ"), (["井上 和"], ["ナナシ"]))
        self.assertIn("井上 和", self.robot.whom("5期")[0])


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


class PackTests(AnswerCase):
    """All photos of some blogs as a ZIP file, for which the plugin comes back."""

    def setUp(self):
        super().setUp()
        picture = patch.object(self.manager, "picture", lambda entry_id, index, original: (b"photo" * 50, "image/jpeg"))
        picture.start()
        self.addCleanup(picture.stop)
        self.pages["ct="] = on_the_site(("2024-05-20", "井上 和", "五月の空"), ("2024-05-03", "井上 和", "緑"), ("2023-02-01", "井上 和", "冬"))

    def pack(self, text, umo=ALONE, files=10**6):
        """The answers from the first one to the file."""
        first = self.robot.answer(umo, text, follows=True, files=files)
        self.assertEqual(self.kinds(first), ["text", "wait"], first)
        parts = [first[1]]
        while parts and parts[0]["kind"] == "wait":
            parts = self.robot.answer(umo, f"打包 #{parts[0]['text']}")
        return first[0]["text"], first[1]["text"], parts

    def names(self, part):
        with zipfile.ZipFile(part["path"]) as archive:
            return sorted(archive.namelist())

    def test_the_blogs_of_a_month(self):
        said, number, parts = self.pack("打包 小和 2024年5月")
        self.assertIn("正在打包：井上 和 博客照片 2024-05\n做好就发到这里", said)
        self.assertIn("/46 打包 停止", said)
        self.assertEqual(self.kinds(parts), ["text", "file"])
        self.assertEqual(parts[0]["text"], "打包好了：2 篇博客，2 张照片，不到 1 MB。")
        self.assertEqual(Path(parts[1]["path"]).name, "井上 和 博客照片 2024-05.zip")
        self.assertEqual(self.names(parts[1]), ["2024-05-03 緑_01.jpg", "2024-05-20 五月の空_01.jpg"])
        self.assertEqual(self.robot.answer(ALONE, f"打包 #{number} 收到"), [])
        self.assertFalse(Path(parts[1]["path"]).exists())
        self.assertIn("中断了", self.text(f"打包 #{number}", ALONE))

    def test_only_who_asked_gets_it(self):
        _, number, _ = self.pack("打包 小和 2024年5月")
        self.assertIn("中断了", self.text(f"打包 #{number}", GROUP))

    def test_without_a_time_it_is_the_last_month(self):
        self.pages["ct="] = on_the_site((day(3), "井上 和", "近い"), (day(60), "井上 和", "遠い"))
        said, _, parts = self.pack("打包 井上")
        self.assertIn("没有写时间，先打包最近 30 天的", said)
        self.assertEqual(self.names(parts[1]), [f"{day(3)} 近い_01.jpg"])
        _, _, parts = self.pack("打包 井上 全部")
        self.assertEqual(Path(parts[1]["path"]).name, "井上 和 博客照片 全部.zip")
        self.assertEqual(len(self.names(parts[1])), 2)
        said, _, parts = self.pack("打包 井上 最早")
        self.assertIn("最早 1 篇", said)
        self.assertEqual(self.names(parts[1]), [f"{day(60)} 遠い_01.jpg"])

    def test_the_blog_that_was_just_read(self):
        self.assertIn("要打包谁的博客照片", self.text_of("打包"))
        self.ask("博客 井上 2024-05-20", ALONE)
        said, _, parts = self.pack("打包")
        self.assertIn("井上 和 2024-05-20 五月の空", said)
        self.assertEqual(self.names(parts[1]), ["2024-05-20 五月の空_01.jpg"])
        self.ask("博客 井上 2024年5月", ALONE)
        self.assertEqual(self.names(self.pack("打包 第2篇")[2][1]), ["2024-05-03 緑_01.jpg"])
        self.assertIn("先发送", self.text_of("打包 第9篇"))

    def text_of(self, text, files=10**6):
        parts = self.robot.answer(ALONE, text, follows=True, files=files)
        self.assertEqual(self.kinds(parts), ["text"])
        return parts[0]["text"]

    def test_what_cannot_be_packed(self):
        self.assertIn("要先更新 AstrBot 里的插件", self.text_of("打包 井上 5月", files=0))
        self.assertIn("没有找到叫“谁也不是”的成员", self.text_of("打包 谁也不是 5月"))
        self.assertIn("没有找到叫“圣诞”的成员", self.text_of("打包 井上 圣诞"))
        self.assertIn("还没有到", self.text_of("打包 井上 明天"))
        self.assertIn("这样太多了", self.text_of("打包 5期 2025年"))
        self.assertIn("这样太多了", self.text_of("打包 2025年"))
        self.assertIn("“批量打包”", self.text_of("打包 消息 井上 12月"))
        self.assertIn("现在没有在打包", self.text_of("打包 停止"))
        _, _, parts = self.pack("打包 井上 2019年5月")
        self.assertIn("没有找到井上 和 博客照片 2019-05", parts[0]["text"])

    def test_everybody_on_a_day(self):
        self.pages = {"st=0": on_the_site(("2024-05-22", "井上 和", "後"), ("2024-05-20", "川﨑 桜", "前"), total=2)}
        said, _, parts = self.pack("打包 所有成员 2024年5月")
        self.assertIn("全部成员 博客照片 2024-05", said)
        self.assertEqual(self.names(parts[1]), ["井上 和/2024-05-22 後_01.jpg", "川﨑 桜/2024-05-20 前_01.jpg"])

    def test_several_files_leave_no_room_for_words(self):
        _, _, parts = self.pack("打包 井上 全部", files=700)
        self.assertEqual(self.kinds(parts), ["file"] * 3)  # with the first answer these are the four that QQ takes
        self.assertEqual(Path(parts[0]["path"]).name, "井上 和 博客照片 全部 第1份，共3份.zip")
        _, _, parts = self.pack("打包 井上 全部", GROUP, files=700)
        self.assertEqual(self.kinds(parts), ["text"] + ["file"] * 3)
        self.assertIn("分成 3 个文件", parts[0]["text"])
        self.assertIn("不到 1 MB", parts[0]["text"])

    def test_the_site_cannot_be_read(self):
        self.pages["ct="] = OSError("no connection")
        _, _, parts = self.pack("打包 井上 全部")  # what is here already
        self.assertIn("（官网现在读不到，只有已经存下的）", parts[0]["text"])

    def test_it_takes_a_while(self):
        hold = threading.Event()
        with patch.object(self.manager, "picture", lambda *at, **how: hold.wait(10) and (b"1", "image/jpeg")), \
                patch.object(qq_answers, "PACK_WAIT_SECONDS", 0.01):
            _, wait = self.robot.answer(ALONE, "打包 井上 2024年5月", files=10**6)
            self.assertEqual(self.robot.answer(ALONE, f"打包 #{wait['text']}"), [wait])
            self.assertIn("正在打包另一份", self.robot.answer(GROUP, "打包 井上 2023年", files=9)[0]["text"])
            self.assertEqual(self.text_of("打包 停止"), "好的，不打包了。")
            hold.set()
            parts = [wait]
            while parts[0]["kind"] == "wait":
                parts = self.robot.answer(ALONE, f"打包 #{wait['text']}")
            self.assertIn("已经停下来了", parts[0]["text"])


# The tests of the base classes run in their own modules.
del SiteCase, AnswerCase
