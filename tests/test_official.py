"""Looking up blogs of any time on the official sites, which are made up here."""

import re
import sys
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from answering import official
from answering.feeds import BlogRssError
from answering.official import OldBlogs
from history import JAPAN

sys.path.insert(0, str(Path(__file__).parent))
from test_blog_archive import hinatazaka_page
from test_qq_answers import on_the_site

NUMBERS = {("nogizaka", "井上 和"): "1", ("nogizaka", "川﨑 桜"): "2", ("nogizaka", "山下 美月"): "3", ("hinatazaka", "坂井 新奈"): "9"}


class Sites:
    """5 blogs a week for four years on one site, and 45 of one member on the other."""

    def __init__(self):
        start = date(2023, 1, 1)
        self.blogs = [
            (f"{start + timedelta(days=number * 7 // 5)}", "井上 和" if number % 2 else "川﨑 桜", f"その{number}") for number in range(1000)
        ][::-1]
        self.read, self.trouble = [], None

    def page(self, address):
        self.read.append(address)
        if self.trouble:
            raise self.trouble
        asked = {name: values[0] for name, values in parse_qs(urlsplit(address).query).items()}
        if "nogizaka46" in address:
            names = {number: name for (service, name), number in NUMBERS.items() if service == "nogizaka"}
            blogs = [blog for blog in self.blogs if "ct" not in asked or blog[1] == names[asked["ct"]]]
            start, size = int(asked["st"]), int(asked["rw"])
            page = on_the_site(*blogs[start:start + size])
            return re.sub(r'"count": "?\d+"?', f'"count": "{len(blogs)}"', page)
        if asked.get("dy", "").startswith("2020"):
            return "<html></html>"
        number = int(asked["page"])
        links = "".join(f'<a href="?ima=0000&amp;page={page}">{page}</a>' for page in range(3))
        return hinatazaka_page(range(100 + number * 20, 100 + min(number * 20 + 20, 45))) + links


class OldBlogTests(unittest.TestCase):
    def setUp(self):
        self.sites, self.kept = Sites(), []
        self.old = OldBlogs(
            lambda service, entries: self.kept.extend((service, entry["publishedAt"][:10], entry["title"]) for entry in entries),
            self.sites.page, lambda service, name: NUMBERS.get((service, name), ""), 0,
        )

    def days(self):
        """The days in Japan of what was found."""
        return {found[1] for found in self.kept}

    def test_all_of_a_member_at_once_and_not_again(self):
        self.assertEqual(self.old.look_up([("nogizaka", "井上 和")], "2023-02-01", "2023-02-28"), "")
        self.assertEqual(self.old.look_up([("nogizaka", "井上 和")]), "")
        self.assertEqual((len(self.kept), len(self.sites.read)), (500, 1))

    def test_a_month_of_everybody_is_found_with_a_few_questions(self):
        self.assertEqual(self.old.look_up([], "2024-03-01", "2024-03-31"), "")
        wanted = {title for day, _, title in self.sites.blogs if day.startswith("2024-03")}
        self.assertLessEqual(wanted, {title for _, _, title in self.kept})
        asked = [address for address in self.sites.read if "nogizaka46" in address]
        self.assertLess(len(asked), 12)
        before = len(self.sites.read)
        self.old.look_up([], "2024-03-01", "2024-03-31")
        self.assertEqual(len(self.sites.read), before)
        self.old.look_up([], "2024-04-01", "2024-04-02")  # places it knows by now
        self.assertLess(len([address for address in self.sites.read[before:] if "nogizaka46" in address]), len(asked))

    def test_every_day_there_was(self):
        for day in ("2023-01-01", "2023-01-02", "2024-02-29", self.sites.blogs[0][0]):
            with self.subTest(day=day):
                self.kept.clear()
                self.old.look_up([], day, day)
                wanted = {title for at, _, title in self.sites.blogs if at == day}
                self.assertTrue(wanted)
                self.assertLessEqual(wanted, {title for _, _, title in self.kept})

    def test_the_first_ones_of_the_other_site(self):
        member = [("hinatazaka", "坂井 新奈")]
        self.assertEqual(self.old.look_up(member, order="oldest"), "")
        self.assertEqual([parse_qs(urlsplit(address).query)["page"] for address in self.sites.read], [["0"], ["2"]])
        self.assertIn("その144", {title for *_, title in self.kept})
        self.old.look_up(member, count=5)
        self.assertEqual(len(self.sites.read), 3)  # one page has enough of them
        self.old.look_up(member, "2026-08-01", "2026-08-31")
        self.assertIn("dy=202608", self.sites.read[-1])
        self.assertEqual(len(self.sites.read), 6)

    def test_what_is_said_when_it_does_not_work(self):
        self.assertIn("撤下", self.old.look_up([("nogizaka", "山下 美月")]))
        with patch.object(self.old, "_page", return_value=([], 0, "")):  # somebody who is still there
            said = self.old.look_up([("nogizaka", "井上 和")])
        self.assertIn("这次没有给出井上 和的博客", said)
        self.sites.trouble = BlogRssError("连不上")
        self.assertIn("读不到", self.old.look_up([("nogizaka", "井上 和")]))
        self.sites.trouble = None
        self.assertEqual(self.old.look_up([("nogizaka", "井上 和")]), "")  # it is asked again
        self.assertIn("还没查完", self.old.look_up([], "2024-01-01", "2024-01-31", seconds=0))

    def test_the_time_in_japan(self):
        self.assertEqual(official._end("2024-02-29") - official._start("2024-02-29"), 86400)
        self.assertEqual(datetime.fromtimestamp(official._start("2024-02-29"), JAPAN).isoformat()[:19], "2024-02-29T00:00:00")
        self.assertEqual(official._months("2023-11-20", "2024-02-01"), ["202402", "202401", "202312", "202311"])


if __name__ == "__main__":
    unittest.main()
