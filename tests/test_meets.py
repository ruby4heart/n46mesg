import base64
import io
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from PIL import Image

from meets import Meets, cleaned, is_meeting, merged, short_event, split_talk, worth_telling
from nogizaka_downloader import DownloadError


def talk(text, member="井上 和", **values):
    return [(line["who"], line["text"]) for line in split_talk(text, member, **values)]


class EventTests(unittest.TestCase):
    def test_the_long_official_titles(self):
        for title, short in (
            ("18thシングル『イチャイチャ虫』発売記念 forTUNE meets オンラインミート＆グリート（個別トーク会）", "18th「イチャイチャ虫」オンラインミーグリ"),
            ("18thシングル「イチャイチャ虫」 発売記念リアルミート＆グリート（個別トーク会）京都パルスプラザ", "18th「イチャイチャ虫」リアルミーグリ 京都パルスプラザ"),
            ("全国ミート&グリート", "全国ミーグリ"),
            ("5th写真集 発売記念 お話し会", "お話し会"),
        ):
            self.assertTrue(is_meeting(title))
            self.assertEqual(short_event(title), short)
        self.assertFalse(is_meeting("43rdSGアンダーライブ リピート配信"))
        self.assertEqual(short_event("ひなくり2026"), "ひなくり2026")


class PastedTests(unittest.TestCase):
    def test_the_usual_way_to_write_it(self):
        self.assertEqual(talk("僕「こんにちは！」\n和「久しぶり〜」\n（可愛すぎる）\nスタッフ「お時間です」\n…\n和ちゃん「またね」"), [
            ("me", "こんにちは！"), ("member", "久しぶり〜"), ("thought", "可愛すぎる"),
            ("staff", "お時間です"), ("cut", ""), ("member", "またね"),
        ])

    def test_the_chinese_way(self):
        self.assertEqual(talk("我：你好\n井上和：你好呀\n今天也来啦\n工作人员：时间到了"), [
            ("me", "你好"), ("member", "你好呀\n今天也来啦"), ("staff", "时间到了"),
        ])

    def test_nicknames(self):
        self.assertEqual([who for who, _ in talk("トラ「やあ」\nなぎ「やっほー」\nトラ「元気？」")], ["me", "member", "me"])
        self.assertEqual([who for who, _ in talk("トラ「やあ」\n和「やっほー」\n運営さん「終わりです」")], ["me", "member", "staff"])

    def test_everything_in_one_line_and_over_several(self):
        self.assertEqual(talk("僕「やあ」和「はい！」"), [("me", "やあ"), ("member", "はい！")])
        self.assertEqual(talk("僕「やあ\n元気？」\n和「うん」（笑）"), [("me", "やあ\n元気？"), ("member", "うん（笑）")])

    def test_without_names_they_take_turns(self):
        self.assertEqual([who for who, _ in talk("こんにちは\nあ、久しぶり！\n元気？")], ["me", "member", "me"])
        self.assertEqual([who for who, _ in talk("久しぶり！\nうん", first="member")], ["member", "me"])

    def test_a_time_is_not_a_name(self):
        self.assertEqual(talk("我：几点？\n19:00 开始"), [("me", "几点？\n19:00 开始")])
        self.assertEqual(talk(""), [])


class MeetsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.now = datetime(2026, 12, 20, tzinfo=UTC)
        self.path = Path(directory.name) / "state" / "meets.json"
        self.pictures = Path(directory.name) / "downloads" / "meets"
        self.meets = Meets(self.path, self.pictures, lambda: self.now)

    def save(self, **values):
        return self.meets.save("nogizaka", {"member": "井上 和", "day": "2026-12-19", **values})

    def test_saved_changed_and_removed(self):
        first = self.save(tickets="3", part=2, lines=[
            {"who": "me", "text": " こんにちは ", "zh": "你好"}, {"who": "member", "text": " "}, {"who": "cut", "text": "x"}, {"who": "?", "text": "x"},
        ])
        self.assertEqual(first["lines"], [{"who": "me", "text": "こんにちは", "zh": "你好"}, {"who": "cut", "text": ""}])
        self.assertEqual((first["tickets"], first["part"], first["cost"]), (3, 2, 0))
        self.now += timedelta(minutes=1)
        again = self.save(id=first["id"], note="嬉しい")
        self.assertEqual((again["created"], again["note"]), (first["created"], "嬉しい"))
        self.assertGreater(again["changed"], first["changed"])
        self.assertEqual(len(Meets(self.path, self.pictures).list("nogizaka")), 1)
        self.assertEqual(self.meets.list("hinatazaka"), [])
        self.meets.remove(first["id"])
        self.assertEqual(self.meets.list("nogizaka"), [])
        self.assertEqual(self.save(**again)["created"], first["created"])  # taken back

    def test_the_latest_comes_first_and_what_is_coming(self):
        for day, part in (("2026-12-19", 1), ("2027-01-23", 2), ("2026-12-19", 3), ("2027-01-10", 0)):
            self.save(day=day, part=part)
        self.assertEqual([(meet["day"], meet["part"]) for meet in self.meets.list("nogizaka")],
                         [("2027-01-23", 2), ("2027-01-10", 0), ("2026-12-19", 3), ("2026-12-19", 1)])
        self.assertEqual([meet["day"] for meet in self.meets.coming("nogizaka", "2026-12-20", "2027-01-20")], ["2027-01-10"])

    def test_from_the_application_to_the_day(self):
        meet = self.save(day="2026-12-28", stage="won", pay_by="2026-12-24T23:00", time="11:00", paid=False, part=2)
        self.assertEqual((meet["stage"], meet["pay_by"], meet["time"]), ("won", "2026-12-24T23:00", "11:00"))
        self.assertNotIn("paid", meet)
        self.assertNotIn("result_at", meet)
        odd = self.save(day="2026-12-29", stage="maybe", pay_by="soon", time="25:00", paid="yes")
        self.assertFalse({"stage", "pay_by", "time", "paid"} & set(odd))
        self.save(day="2026-12-28", stage="lost", part=3)
        [first, second] = self.meets.coming("nogizaka", "2026-12-20", "2027-01-20")
        self.assertEqual((first["part"], first["pay_by"], second["day"]), (2, "2026-12-24T23:00", "2026-12-29"))

    def test_when_there_is_something_to_tell(self):
        def told(meet, moment):
            news = worth_telling(meet, datetime.fromisoformat(moment))
            return news and (news[0], news[2])

        meet = self.save(day="2026-12-28", stage="won", pay_by="2026-12-24T23:00", time="11:00", part=2)
        self.assertIsNone(told(meet, "2026-12-23T22:00"))
        self.assertEqual(told(meet, "2026-12-24T09:30"), (
            "pay:2026-12-24T23:00:day", "和井上 和见面的券，还有 13 小时截止付款（日本时间 23:00）"))
        self.assertEqual(told(meet, "2026-12-24T22:20"), (
            "pay:2026-12-24T23:00:last", "和井上 和见面的券，还有 40 分钟截止付款（日本时间 23:00）"))
        self.assertIsNone(told(meet, "2026-12-24T23:00"))
        self.assertIsNone(told(meet | {"paid": True}, "2026-12-24T09:30"))
        self.assertEqual(told(meet, "2026-12-27T10:00"), (
            "eve:2026-12-28", "明天和井上 和见面（第2部 11:00），可以先写好想说的话"))
        self.assertIn("再练一遍", told(meet | {"lines": [{"who": "me", "text": "こんにちは"}]}, "2026-12-27T10:00")[1])
        self.assertIsNone(told(meet, "2026-12-28T10:00"))
        applied = meet | {"stage": "applied", "result_at": "2026-12-20T18:00"}
        self.assertIsNone(told(applied, "2026-12-20T17:59"))
        self.assertEqual(told(applied, "2026-12-20T18:10")[0], "result:2026-12-20T18:00")
        self.assertIsNone(told(applied, "2026-12-27T18:10"))
        self.assertIsNone(told(meet | {"stage": "lost"}, "2026-12-27T10:00"))

    def test_what_to_say_gets_ready(self):
        meet = self.save(day="2026-12-28", lines=[
            {"who": "me", "text": "我从中国来"}, {"who": "me", "text": "髪型かわいい", "zh": "发型真可爱"},
            {"who": "me", "text": "またね", "kana": "またね"}, {"who": "thought", "text": "别紧张"},
        ])

        def ask(lines, name):
            self.assertEqual((lines, name), (["我从中国来", "髪型かわいい"], "井上 和"))
            # A line is written differently meanwhile.
            self.save(id=meet["id"], day="2026-12-28", lines=[*meet["lines"], {"who": "me", "text": "新しい"}])
            return [{"ja": "中国から来ました", "kana": "ちゅうごく から きました", "zh": "我是从中国来的"},
                    {"ja": "髪型、可愛い", "kana": "かみがた かわいい", "zh": "发型可爱"}]

        lines = self.meets.prepare(meet["id"], ask)["lines"]
        self.assertEqual(lines[0], {"who": "me", "text": "中国から来ました", "zh": "我从中国来", "kana": "ちゅうごく から きました"})
        # What was in Japanese already is never replaced.
        self.assertEqual(lines[1], {"who": "me", "text": "髪型かわいい", "zh": "发型真可爱", "kana": "かみがた かわいい"})
        self.assertEqual(lines[3:], [{"who": "thought", "text": "别紧张"}, {"who": "me", "text": "新しい"}])
        with self.assertRaisesRegex(DownloadError, "先写几句"):
            self.meets.prepare(self.save()["id"], ask)

    def test_what_cannot_be_saved(self):
        for values in ({"member": " "}, {"day": "12/19"}, {"id": "../x"}):
            with self.assertRaises(DownloadError):
                self.save(**values)
        self.assertEqual(cleaned({"member": "和", "day": "2026-12-19", "tickets": "x", "cost": -5})["tickets"], 1)

    def test_a_damaged_file_is_not_written_over(self):
        self.path.parent.mkdir()
        self.path.write_text("{", encoding="utf-8")
        with self.assertRaises(DownloadError):
            self.save()
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{")

    def test_only_what_is_missing_is_translated(self):
        meet = self.save(lines=[
            {"who": "me", "text": "こんにちは", "zh": "你好"}, {"who": "member", "text": "ありがとう"}, {"who": "thought", "text": "好开心"},
        ])
        asked = []

        def translate(lines):
            asked.extend(lines)
            # Something is written meanwhile.
            self.save(id=meet["id"], lines=[*meet["lines"], {"who": "me", "text": "またね"}])
            return ["谢谢"]

        done = self.meets.translate(meet["id"], translate)
        self.assertEqual(asked, ["ありがとう"])
        self.assertEqual([line.get("zh") for line in done["lines"]], ["你好", "谢谢", None, None])
        with self.assertRaises(DownloadError):
            self.meets.translate("0" * 12, translate)

    def test_pictures_of_ones_own(self):
        buffer = io.BytesIO()
        Image.new("RGB", (8, 10), "pink").save(buffer, "JPEG")
        address = "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()
        shown, other = self.meets.keep_picture(address), self.pictures / f"{'0' * 20}.jpg"
        self.assertEqual(self.meets.picture(shown).read_bytes(), buffer.getvalue())
        other.write_bytes(b"x")
        meet = self.save(photo=shown, lines=[{"who": "picture", "text": shown}, {"who": "picture", "text": "../x"}])
        self.assertEqual((meet["photo"], meet["lines"]), (shown, [{"who": "picture", "text": shown}]))
        self.now = datetime.now(UTC)
        self.meets.tidy()
        self.assertTrue(other.exists())  # could still be taken back
        self.now += timedelta(days=2)
        self.meets.tidy()
        self.assertEqual([path.stem for path in self.pictures.iterdir()], [shown])
        for wrong in ("", "data:image/jpeg;base64,AAAA", "data:image/jpeg;base64,?", "data:text/html;base64,AAAA"):
            with self.assertRaises(DownloadError):
                self.meets.keep_picture(wrong)
        with self.assertRaises(DownloadError):
            self.meets.picture("../../config")

    def test_the_later_change_counts(self):
        old, new = {"changed": "2026-01-01T00:00:00Z"}, {"changed": "2026-02-01T00:00:00Z"}
        self.assertEqual(merged({"a": old, "b": new}, {"a": new, "b": old, "c": old}), {"a": new, "b": new, "c": old})


if __name__ == "__main__":
    unittest.main()
