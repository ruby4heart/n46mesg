import json
import tempfile
import threading
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from official_schedule import (
    OfficialSchedule, calendar_file, is_told, read_hinatazaka, real_time, split_title,
)


NOW = datetime(2026, 12, 10, 3, 0, tzinfo=UTC)
MEMBERS = {"data": [{"code": "101", "name": "池田 瑛紗"}, {"code": "102", "name": "井上 和"}]}


def entry(code, day, title, cate="tv", start="", until="", codes=("101",), text=""):
    return {
        "code": code, "date": day, "title": title, "cate": cate, "start_time": start, "end_time": until,
        "arti_code": [list(codes)], "text": text, "link": f"https://www.nogizaka46.com/s/n46/media/detail/{code}?ima=1",
    }


def month_page(items):
    rows = "".join(
        f'<li class="p-schedule__item"><a href="/s/official/media/detail/{code}?ima=0000">'
        f'<div class="c-schedule__category cat">{kind}</div><div class="c-schedule__time--list">{time}</div>'
        f'<p class="c-schedule__text">{title}</p></a></li>'
        for code, kind, time, title in items
    )
    return f'<div class="p-schedule__list-group"><div class="c-schedule__date--list">\n<span>24</span></div><ul>{rows}</ul></div>'


class ReadingTests(unittest.TestCase):
    def test_after_midnight_is_the_next_day(self):
        self.assertEqual(real_time("2026-12-31", "24:15"), ("2027-01-01", "00:15"))
        self.assertEqual(real_time("2026-12-24", "9:05～"), ("2026-12-24", "09:05"))
        self.assertEqual(real_time("2026-12-24", "未定"), ("2026-12-24", ""))

    def test_the_station_the_programme_and_no_members_twice(self):
        self.assertEqual(
            split_title("TOKYO MX「小峠英二のなんて美だ！」池田瑛紗", ["池田 瑛紗"]), ("TOKYO MX", "小峠英二のなんて美だ！")
        )
        for title in ("「猫舌SHOWROOM」に井上和 他が出演決定", "42ndシングル 発売"):
            self.assertEqual(split_title(title, ["池田 瑛紗"]), ("", title))

    def test_the_month_of_hinatazaka(self):
        found = read_hinatazaka(month_page([
            ("a1", "テレビ", "25:00～25:30", "テレビ東京「日向坂で会いましょう」"), ("b1", "誕生日", "", "誕生日"),
        ]), "202612")
        self.assertEqual([(item["id"], item["day"], item["kind"], item["from"], item["until"]) for item in found],
                         [("a1", "2026-12-24", "tv", "25:00", "25:30")])

    def test_what_the_news_say_as_well(self):
        date = {"day": "2026-12-24", "time": "", "deadline": False}
        official = [{"day": "2026-12-24", "time": "20:00", "kind": "tv"}]
        self.assertTrue(is_told(date, "media", official))
        self.assertFalse(is_told(date, "live", official))
        self.assertFalse(is_told(date | {"deadline": True}, "media", official))
        self.assertFalse(is_told(date | {"time": "21:00"}, "media", official))


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "schedule.json"
        self.now = NOW
        self.asked = []
        self.pages = {
            "schedule?dy=202612": f"res({json.dumps({'data': [
                entry('1', '2026/12/24', 'TBS「CDTV」池田瑛紗', start='25:00', until='25:55', text='<p>池田瑛紗が出演</p><a href="/x">番組サイト</a>'),
                entry('2', '2026/12/24', '誕生日', cate='birthday'), entry('3', '2026/12/20', 'アンダーライブ', cate='live', codes=()),
            ]})});",
            "schedule?dy=202701": f"res({json.dumps({'data': []})});",
            "schedule?dy=202702": f"res({json.dumps({'data': []})});",
            "member": f"res({json.dumps(MEMBERS)});",
            "dy=202612": month_page([("a1", "テレビ", "25:00～25:30", "テレビ東京「日向坂で会いましょう」")]),
            "media/list": "",
            "detail/a1": '<div class="c-article__tag"><a href="#">正源司 陽子</a></div>'
                         '<div class="p-article__text"><p>スタジオ</p></div> <div class="p-pager">',
        }
        self.schedule = OfficialSchedule(self.path, self.read, lambda: self.now)

    def read(self, address):
        self.asked.append(address)
        page = next((text for part, text in self.pages.items() if part in address), None)
        if page is None:
            raise OSError("offline")
        return page.encode(), "text/html"

    def test_nogizaka(self):
        self.schedule.refresh("nogizaka")
        live, show = self.schedule.items("nogizaka")
        self.assertEqual((live["day"], live["kind"], live["time"], live["title"]), ("2026-12-20", "live", "", "アンダーライブ"))
        self.assertEqual((show["day"], show["time"], show["until"]), ("2026-12-25", "01:00", "01:55"))
        self.assertEqual((show["where"], show["title"], show["members"]), ("TBS", "CDTV", ["池田 瑛紗"]))
        self.assertEqual(show["page"], "https://www.nogizaka46.com/s/n46/media/detail/1")
        self.assertEqual(show["links"], ["https://www.nogizaka46.com/x"])
        self.assertNotIn("番組サイト", show["about"])
        self.assertEqual(self.schedule.find("nogizaka:1")["title"], "CDTV")
        self.assertIsNone(self.schedule.find("news-1"))
        self.schedule.release()
        self.assertEqual(len(self.schedule.items("nogizaka", "2026-12-25", "2026-12-25")), 1)

    def test_the_page_of_an_entry_is_read_once(self):
        self.schedule.refresh("hinatazaka")
        self.assertEqual(self.schedule.items("hinatazaka")[0]["members"], ["正源司 陽子"])
        self.schedule.refresh("hinatazaka")
        self.assertEqual(sum("detail/" in address for address in self.asked), 1)

    def test_nothing_is_lost_without_a_connection(self):
        self.schedule.refresh("nogizaka")
        self.pages.clear()
        self.now += timedelta(hours=7)
        self.schedule.refresh_quietly("nogizaka")
        self.assertEqual(len(self.schedule.items("nogizaka")), 2)
        self.assertFalse(self.schedule.refresh_soon("nogizaka"))  # not again at once
        self.now += timedelta(minutes=16)
        self.assertTrue(self.schedule.refresh_soon("nogizaka"))
        self.schedule.running["nogizaka"].join()

    def test_it_is_read_a_few_times_a_day_and_only_once_at_a_time(self):
        gate = threading.Event()
        read = self.schedule.fetch
        self.schedule.fetch = lambda address: (gate.wait(5), read(address))[1]
        self.assertTrue(self.schedule.refresh_soon("nogizaka"))
        self.assertTrue(self.schedule.refresh_soon("nogizaka"))
        gate.set()
        self.schedule.running["nogizaka"].join()
        self.assertEqual(sum("dy=202612" in address for address in self.asked), 1)
        self.assertFalse(self.schedule.refresh_soon("nogizaka"))
        self.assertTrue(self.schedule.checked("nogizaka"))

    def test_the_page_knows_that_the_background_is_reading(self):
        gate, begun = threading.Event(), threading.Event()
        read = self.schedule.fetch
        self.schedule.fetch = lambda address: (begun.set(), gate.wait(5), read(address))[2]
        background = threading.Thread(target=self.schedule.keep_all)
        background.start()
        self.assertTrue(begun.wait(5))
        self.assertTrue(self.schedule.refresh_soon("nogizaka"))
        gate.set()
        background.join()
        self.assertTrue(all(self.schedule.checked(service) for service in ("nogizaka", "hinatazaka")))

    def test_the_calendar_file(self):
        self.schedule.refresh("nogizaka")
        items = self.schedule.items("nogizaka")
        items[0]["title"] = "とても長い題名" * 12 + "; おわり"
        text = calendar_file("乃木坂46", items, NOW)
        self.assertTrue(all(len(line.encode()) <= 75 for line in text.split("\r\n")))
        whole = text.replace("\r\n ", "")
        self.assertIn("\\; おわり", whole)
        self.assertIn("DTSTART;VALUE=DATE:20261220\r\nDTEND;VALUE=DATE:20261221", whole)
        self.assertIn("DTSTART:20261224T160000Z\r\nDTEND:20261224T165500Z", whole)
        self.assertIn("SUMMARY:CDTV · 池田 瑛紗", whole)


if __name__ == "__main__":
    unittest.main()
