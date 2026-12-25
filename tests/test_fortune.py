import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import fortune
import server


NOW = datetime(2026, 12, 24, 6, 0, tzinfo=UTC)  # 15:00 in Japan


def listed(name, artist, rounds):
    rows = "".join(f'<dl class="listDl01"><dt>\n{title}\n</dt>\n<dd>{when}</dd></dl>' for title, when in rounds)
    return (
        f'<div class="artistBox"><div class="itemText"><a href="/{name}/"><p><em class="itemHdg">{artist}</em></p>'
        f"<p>【抽選応募】{artist} 43rdシングル</p>{rows}</a></div></div>"
    )


def round_box(name, when, days, result=True):
    marks = "\n".join(f'data-day{number}="{text}"' for number, text in enumerate(days, 1))
    said = "<li><b>抽選結果</b><br>12月25日（金）18:00 以降順次発表</li>" if result else ""
    return (
        f'<div class="tgl02 js_tgl"><button class="tglHook"><span>受付中</span><b>{name}</b> \n{when}</button>'
        f'<div class="areaProg" {marks}><ol>{said}</ol></div><ul class="listNoti"><li>注意</li></ul></div>'
    )


ROUND_10 = ("第10次受付", "2026年12月24日（木）14:00 ～ 2026年12月25日（金）14:00 まで")
ROUND_11 = ("第11次受付", "2027年1月7日（木）14:00 ～ 2027年1月8日（金）14:00 まで")
DAYS_10 = ["2026/12/24 14:00", "2026/12/25 14:00", "2026/12/25 17:55", "2026/12/27 23:30"]
DAYS_11 = ["2027/1/7 14:00", "2027/1/8 14:00", "2027/1/8 17:55", "2027/01/10 23:30"]


def event_page(*rounds, title="【抽選応募】乃木坂46 43rdシングル『てすと』発売記念 オンラインミート＆グリート（個別トーク会）"):
    return (
        f'<h1 class="hdg03">{title}</h1>【日程】<br>（１）2026年12月6日（日）<br>（２）2027年1月9日（土）<br>'
        "【時間】<br>＜第１部＞ 受付開始 9:45 / イベント開始 10：00 / 受付終了 11:15 （11時30分 終了予定）<br>"
        "＜第２部＞ 受付開始 11:45 / イベント開始 12：00 / 受付終了 13:15<br>"
        "【参加方法】<br>お買い求めください。 <span>【参加メンバー】</span><br>佐倉 ひより、月島 あおい<br>水野ことは（第1部のみ）<br>※変更あり<br>"
        f"注意事項（必ずお読みください）{''.join(rounds)}"
    )


class Shop:
    def __init__(self):
        self.pages = {
            fortune.LIST: listed("nogizaka_202612", "乃木坂46", [ROUND_10, ROUND_11]) + listed("ebichu", "私立恵比寿中学", [ROUND_10]),
            f"{fortune.SITE}nogizaka_202612/": event_page(round_box(*ROUND_10, DAYS_10), round_box(*ROUND_11, DAYS_11, result=False)),
        }
        self.asked = []

    def __call__(self, address, **_):
        self.asked.append(address.removeprefix(fortune.SITE).strip("/"))
        if address not in self.pages:
            raise HTTPError(address, 404, "Not Found", {}, None)
        return self.pages[address].encode(), None


class ReadingTests(unittest.TestCase):
    def test_the_list_names_the_rounds_of_both_groups_only(self):
        found = fortune.read_list(Shop().pages[fortune.LIST])
        self.assertEqual([(event["id"], event["service"], len(event["rounds"])) for event in found], [("nogizaka_202612", "nogizaka", 2)])
        self.assertEqual(found[0]["rounds"][0], {"name": "第10次", "start": "2026-12-24T14:00", "end": "2026-12-25T14:00"})

    def test_everything_about_an_event(self):
        event = fortune.read_event(Shop().pages[f"{fortune.SITE}nogizaka_202612/"])
        self.assertEqual((event["title"], event["sale"]), ("43rd「てすと」オンラインミーグリ", "drawn"))
        self.assertEqual(event["days"], ["2026-12-06", "2027-01-09"])
        self.assertEqual(event["parts"], {"1": "10:00", "2": "12:00"})
        self.assertEqual(event["members"], ["佐倉 ひより", "月島 あおい", "水野ことは"])
        first, second = event["rounds"]
        # What the page says counts, and the mark in the page where it says nothing.
        self.assertEqual((first["result"], first["pay_by"]), ("2026-12-25T18:00", "2026-12-27T23:30"))
        self.assertEqual((second["result"], second["pay_by"]), ("2027-01-08T17:55", "2027-01-10T23:30"))

    def test_first_come_and_other_ways_to_write_a_period(self):
        lines = fortune.lines_of("【先着/第3次受付】 <br>\n2026年12月30日（水）12：00～1月2日（土）23：00 まで<br>第4次 2027年1月9日(土)12:00 〜 1月9日(土)24:00")
        self.assertEqual(fortune._periods(lines), [
            {"name": "第3次", "start": "2026-12-30T12:00", "end": "2027-01-02T23:00"},
            {"name": "第4次", "start": "2027-01-09T12:00", "end": "2027-01-10T00:00"},
        ])
        page = event_page(round_box(*ROUND_10, DAYS_10[:2], result=False), title="日向坂46 【先着販売】サイン会")
        event = fortune.read_event(page)
        self.assertEqual((event["sale"], event["rounds"][0].get("result")), ("first", None))

    def test_another_page_is_no_event(self):
        for page in ("", "<h1 class='hdg03'>お知らせ</h1>", '<h1 class="hdg03">お知らせ</h1>'):
            with self.assertRaises(ValueError):
                fortune.read_event(page)

    def test_links_in_the_news(self):
        text = "「 forTUNE music( https://fortunemusic.jp/nogizaka_202612/ ) 」 https://fortunemusic.jp/ https://fortunemusic.jp/page/qa/ fortunemusic.jp/nogizaka_202612/#schedule"
        self.assertEqual(fortune.pages_in(text), ["nogizaka_202612"])


class ShopTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.now, self.shop, self.news = NOW, Shop(), {}
        self.path = Path(folder.name) / "state" / "fortune.json"
        self.music = fortune.FortuneMusic(self.path, lambda: self.news, self.shop, lambda: self.now, pause=0)

    def test_the_shop_is_asked_no_more_than_needed(self):
        self.assertTrue(self.music.refresh_soon())
        self.music.running.join()
        self.assertEqual(self.shop.asked, ["event_list", "nogizaka_202612"])
        self.now += timedelta(hours=5)
        self.assertFalse(self.music.refresh_soon())
        self.now += timedelta(hours=2)
        self.music.refresh()
        self.assertEqual(self.shop.asked[2:], ["event_list"])  # nothing new there
        self.shop.pages[fortune.LIST] = listed("nogizaka_202612", "乃木坂46", [ROUND_11, ("第12次受付", "2027年1月14日（木）14:00 ～ 2027年1月15日（金）14:00 まで")])
        self.music.refresh()
        self.assertEqual(self.shop.asked[3:], ["event_list", "nogizaka_202612"])

    def test_an_event_only_the_news_know(self):
        self.shop.pages[fortune.LIST] = ""
        self.news = {"nogizaka_202612": "nogizaka", "gone_long_ago": "nogizaka"}
        self.music.refresh()
        self.assertEqual([event["id"] for event in self.music.events("nogizaka")], ["nogizaka_202612"])
        self.assertEqual(self.music.events("hinatazaka"), [])
        self.now += timedelta(hours=13)
        self.shop.asked.clear()
        self.music.refresh()
        self.assertEqual(self.shop.asked, ["event_list", "nogizaka_202612"])  # the other one was never there

    def test_old_rounds_stay_known_and_what_is_over_goes(self):
        self.music.refresh()
        self.now += timedelta(days=3)
        self.shop.pages[f"{fortune.SITE}nogizaka_202612/"] = event_page(round_box(*ROUND_11, DAYS_11))
        self.music.refresh()
        event = self.music.events("nogizaka")[0]
        self.assertEqual([entry["name"] for entry in event["rounds"]], ["第10次", "第11次"])
        self.now += timedelta(days=30)
        self.shop.asked.clear()
        self.music.refresh()
        self.music.refresh()
        self.assertEqual(self.music.events("nogizaka"), [])

    def test_a_shop_that_does_not_answer_changes_nothing(self):
        self.music.refresh()
        before = self.music.events("nogizaka")
        self.now += timedelta(hours=13)
        del self.shop.pages[f"{fortune.SITE}nogizaka_202612/"]
        self.music.refresh()
        self.assertEqual(self.music.events("nogizaka"), before)
        self.shop.pages.clear()
        self.now += timedelta(hours=13)
        self.music.refresh_quietly()
        self.assertEqual(self.music.events("nogizaka"), before)
        self.path.write_text("{", encoding="utf-8")
        self.assertEqual(self.music.events("nogizaka"), [])


class TellingTests(unittest.TestCase):
    def setUp(self):
        self.event = fortune.read_event(Shop().pages[f"{fortune.SITE}nogizaka_202612/"]) | {
            "id": "nogizaka_202612", "service": "nogizaka", "page": "https://fortunemusic.jp/nogizaka_202612/",
        }

    def told(self, moment, done=()):
        return fortune.worth_telling(self.event, datetime.fromisoformat(moment), done)

    def test_once_when_it_begins_and_once_before_it_ends(self):
        self.assertEqual(self.told("2026-12-24T13:59"), [])
        (mark, title, words), = self.told("2026-12-24T14:00")
        self.assertTrue(mark.endswith(":open"))
        self.assertIn("第10次开始报名，日本时间 12月25日 14:00 截止。是抽选", words)
        self.assertEqual(self.told("2026-12-25T10:59")[0][0], mark)
        (mark, title, words), = self.told("2026-12-25T11:30")
        self.assertTrue(mark.endswith(":close"))
        self.assertIn("还有 2 小时截止", words)
        self.assertIn("还有 1 分钟截止", self.told("2026-12-25T13:59")[0][2])
        self.assertEqual(self.told("2026-12-25T14:00"), [])
        self.assertEqual(self.told("2026-12-25T11:30", ["第10次"]), [])

    def test_as_entries_of_the_schedule(self):
        found = fortune.as_schedule(self.event, "2026-12-24T15:00")
        self.assertEqual([(item["day"], item["time"], item["where"]) for item in found], [
            ("2026-12-25", "14:00", "第10次 报名截止"), ("2027-01-07", "14:00", "第11次 报名开始"), ("2027-01-08", "14:00", "第11次 报名截止"),
        ])
        self.assertEqual(len({item["id"] for item in found}), 3)


class ServerTests(unittest.TestCase):
    """How it reaches the pages and the notices."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        now = datetime.now(UTC)
        japan = (now + timedelta(hours=9)).replace(tzinfo=None, second=0, microsecond=0)
        write = lambda moment: moment.isoformat(timespec="minutes")
        self.end = japan + timedelta(hours=2)
        event = {
            "id": "e1", "service": "nogizaka", "page": "https://fortunemusic.jp/e1/", "read": server.format_timestamp(now), "title": "43rd「てすと」オンラインミーグリ",
            "sale": "drawn", "days": [f"{japan + timedelta(days=20):%Y-%m-%d}"], "parts": {"1": "10:00"}, "members": ["佐倉ひより"],
            "rounds": [{"name": "第10次", "start": write(japan - timedelta(hours=20)), "end": write(self.end), "result": write(self.end), "pay_by": write(japan + timedelta(days=2))}],
        }
        (root / "fortune.json").write_text(json.dumps({"checked": event["read"], "tried": event["read"], "events": {"e1": event}}), encoding="utf-8")
        self.notices = []
        self.names = {7: "佐倉 ひより"}
        for name, value in (
            ("FORTUNE", fortune.FortuneMusic(root / "fortune.json")),
            ("MEETS", server.Meets(root / "meets.json", root / "meets")),
            ("SCHEDULE", server.OfficialSchedule(root / "schedule.json")),
            ("LIBRARY", server.MessageLibrary(root, root / "reader.json", None)),
            ("DESKTOP_NOTICE", lambda *notice: self.notices.append(notice)),
            ("member_names", lambda service: self.names if service == "nogizaka" else {}),
        ):
            patcher = patch.object(server, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def apply(self):
        return server.MEETS.save("nogizaka", {"member": "佐倉 ひより", "day": f"{self.end:%Y-%m-%d}", "stage": "applied", "signup": "e1", "round": "第10次"})

    def test_a_notice_once_and_none_after_applying(self):
        server.tell_sign_ups("nogizaka")
        server.tell_sign_ups("nogizaka")
        self.assertEqual([(title, place) for _, title, place in self.notices], [("咪咕力报名快截止了", {"service": "nogizaka", "signups": True})])
        self.notices.clear()
        server.LIBRARY.reader._set(seen=[])
        server.LIBRARY.reader.flag("muted", "signups", True)
        server.tell_sign_ups("nogizaka")
        server.LIBRARY.reader.flag("muted", "signups", False)
        self.apply()
        server.tell_sign_ups("nogizaka")
        self.assertEqual(self.notices, [])

    def test_only_for_members_the_user_follows(self):
        for names in ({}, {8: "月島 あおい"}):
            self.names = names
            server.tell_sign_ups("nogizaka")
        self.assertEqual(self.notices, [])

    def test_in_the_schedule_but_not_twice_and_not_in_qq(self):
        day = f"{self.end:%Y-%m-%d}"
        item, = server.official_schedule("nogizaka", day, day)
        self.assertEqual((item["kind"], item["time"], item["groups"]), ("ticket", f"{self.end:%H:%M}", [7]))
        news = {"day": day, "time": item["time"], "deadline": True, "article": {"entry_id": "a", "category": "live", "title": "オンラインミート＆グリート 第10次応募受付", "title_zh": ""}}
        other = news | {"article": news["article"] | {"title": "グッズ受注"}}
        manager = unittest.mock.Mock(schedule=lambda *_: [news, other])
        with patch.object(server, "get_blog_manager", lambda: manager):
            self.assertEqual(server.news_dates("nogizaka", day, [item]), [other])
            self.assertIn("official", server.upcoming("nogizaka", day, day)[0])
            self.assertNotIn("ミーグリ", server.QQ_ANSWERS.answer("x", "日程")[0]["text"])
            self.apply()
            self.assertEqual(server.upcoming("nogizaka", day, day), [other])

    def test_the_round_is_kept_with_the_report(self):
        meet = self.apply()
        self.assertEqual((meet["signup"], meet["round"]), ("e1", "第10次"))
        self.assertNotIn("signup", server.MEETS.save("nogizaka", meet | {"signup": "../x"}))
        self.assertNotIn("signup", server.MEETS.save("nogizaka", meet | {"stage": ""}))


if __name__ == "__main__":
    unittest.main()
