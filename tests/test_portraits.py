import io
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError, URLError

from PIL import Image

import portraits
from backup import read_in, write
from portraits import Portraits, key_of, read_list


OLD, NEW = "0a1" + "b" * 29, "0a2" + "c" * 29
NOGIZAKA = "https://www.nogizaka46.com/images/46/"
HINATAZAKA = "https://cdn.hinatazaka46.com/images/14/"


def picture(colour="red"):
    buffer = io.BytesIO()
    Image.new("RGB", (790, 1000), colour).save(buffer, "JPEG")
    return buffer.getvalue()


def nogizaka_list(*members):
    rows = [
        {"code": "1", "cate": "5期生", "name": name, "kana": "いけだ てれさ", "graduation": gone, "img": f"{NOGIZAKA}{key[:3]}/{key[3:]}.jpg"}
        for name, key, gone in members
    ]
    return f"res({json.dumps({'count': len(rows), 'data': rows})});".encode()


def hinatazaka_list(*members):
    item = (
        '<li class="p-member__item" data-member="7"><img src="{0}{1}/{2}/800_800_102400.jpg">'
        '<div class="c-member__name">\n {3} </div>{4}</li>'
    )
    reading = '<div class="c-member__kana"> かなむら みく </div>'
    # The page has a second list, by generation and without the reading.
    return "".join(
        heading + "".join(item.format(HINATAZAKA, key[:3], key[3:], name, kana) for name, key in members)
        for heading, kana in (
            ('<h2 class="c-page-subtitle en"> ALL 50音順</h2>', reading),
            ('<h2 class="c-page-subtitle en"> 二期生 </h2>', ""),
            ('<h2 class="c-page-subtitle en"> A型 </h2>', ""),
        )
    ).encode()


class Site:
    """Answers like the two sites and the archive, and can be switched off."""

    def __init__(self):
        self.now = datetime(2026, 11, 1, 3, tzinfo=UTC)
        self.pages = {}
        self.asked = []
        self.offline = False

    def put(self, url, data, since=None, **headers):
        self.pages[url] = (data, since, headers)

    def photo(self, service, key, since, colour="red"):
        self.put(portraits.PICTURES[service].format(key[:3], key[3:]), picture(colour), since)

    def __call__(self, url, *, only_headers=False, timeout=30):
        self.asked.append(url)
        if self.offline:
            raise URLError("offline")
        found = next((page for address, page in self.pages.items() if url == address), None)
        if not found:
            raise HTTPError(url, 404, "not found", Message(), None)
        data, since, extra = found
        headers = Message()
        if since:
            headers["Last-Modified"] = f"{since:%a, %d %b %Y %H:%M:%S} GMT"
        for name, value in extra.items():
            headers[name.replace("_", "-")] = value
        return b"" if only_headers else data, headers


class PortraitTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.site = Site()
        self.portraits = Portraits(self.root, self.site, lambda: self.site.now)
        self.portraits.known = {}
        self.site.put(portraits.LISTS["nogizaka"], nogizaka_list(("池田 瑛紗", OLD, "NO")))
        self.site.photo("nogizaka", OLD, datetime(2026, 10, 25, 9, tzinfo=UTC))
        self.site.put(portraits.LISTS["hinatazaka"], hinatazaka_list(("金村 美玖", OLD)))
        self.site.photo("hinatazaka", OLD, datetime(2026, 9, 1, 1, tzinfo=UTC))

    def ask(self, member="池田 瑛紗", published="2026-10-30T10:00:00Z", **more):
        return self.portraits.of(member, published, **more)

    def test_post_after_the_last_change_has_the_photo_of_the_site(self):
        found = self.ask("池田瑛纱", "Fri, 30 Oct 2026 19:00:00 +0900")  # typed the Chinese way
        self.assertEqual(
            (found["service"], found["name"], found["kana"], found["exact"]),
            ("nogizaka", "池田 瑛紗", "いけだ てれさ", True),
        )
        self.assertEqual(found["photos"], [{"id": f"{OLD}-20261025", "since": "2026-10-25"}])
        with Image.open(self.portraits.file("nogizaka", found["chosen"])) as photo:
            self.assertEqual(photo.height, portraits.EDGE)

    def test_older_post_says_that_the_photo_is_not_from_then(self):
        found = self.ask(published="2025-05-01T00:00:00Z")
        self.assertEqual((found["exact"], found["chosen"]), (False, f"{OLD}-20261025"))

    def test_new_photo_at_the_same_address_is_noticed_and_the_old_one_stays(self):
        self.portraits.keep_all()
        before = self.portraits.file("nogizaka", f"{OLD}-20261025").read_bytes()
        self.site.photo("nogizaka", OLD, datetime(2026, 12, 20, tzinfo=UTC), "blue")
        self.site.now += timedelta(hours=2)
        self.portraits.keep_all()
        self.assertEqual(len(self.ask()["photos"]), 1)  # looks once a day
        self.site.now = datetime(2026, 12, 30, tzinfo=UTC)
        self.portraits.keep_all()
        self.assertEqual((self.ask()["chosen"], self.ask()["exact"]), (f"{OLD}-20261025", True))
        self.assertEqual(self.ask(published="2026-12-19T00:00:00Z")["chosen"], f"{OLD}-20261025")
        self.assertEqual(self.ask(published="2026-12-21T00:00:00Z")["chosen"], f"{OLD}-20261220")
        self.assertEqual(self.portraits.file("nogizaka", f"{OLD}-20261025").read_bytes(), before)
        self.assertNotEqual(self.portraits.file("nogizaka", f"{OLD}-20261220").read_bytes(), before)

    def test_new_address_of_the_other_site(self):
        self.portraits.keep_all()
        self.site.put(portraits.LISTS["hinatazaka"], hinatazaka_list(("金村 美玖", NEW)))
        self.site.photo("hinatazaka", NEW, datetime(2026, 11, 2, tzinfo=UTC), "blue")
        self.site.now += timedelta(hours=5)
        self.assertEqual(self.ask("金村美玖")["chosen"][:32], OLD)
        self.site.now += timedelta(days=2)
        # A post that is newer than the last look: the list is read again at once.
        found = self.ask("金村美玖", "2026-11-03T00:00:00Z")
        self.assertEqual((found["chosen"], found["exact"], found["kana"]), (f"{NEW}-20261102", True, "かなむら みく"))

    def test_gap_between_two_known_photos_is_not_hidden(self):
        self.portraits.known = {
            "金村美玖": [
                portraits.Photo(OLD, datetime(2022, 3, 31, tzinfo=UTC), datetime(2022, 5, 3, tzinfo=UTC)),
                portraits.Photo(NEW, datetime(2026, 5, 1, tzinfo=UTC), datetime(2026, 8, 22, tzinfo=UTC)),
            ],
        }
        for day, wanted, exact in (
            ("2019-01-01", OLD, False), ("2022-04-20", OLD, True), ("2022-07-01", OLD, False),
            ("2026-04-01", NEW, False), ("2026-08-30", NEW, True), ("2026-09-02", OLD, True),
        ):
            found = self.ask("金村 美玖", f"{day}T00:00:00Z")
            self.assertEqual((found["chosen"][:32], found["exact"]), (wanted, exact), day)

    def test_picture_of_the_old_days_is_fetched_when_it_is_wanted(self):
        self.site.photo("hinatazaka", NEW, None)
        self.assertTrue(self.portraits.file("hinatazaka", f"{NEW}-20220331").is_file())
        self.assertEqual(sum(NEW[3:] in url for url in self.site.asked), 1)
        self.portraits.file("hinatazaka", f"{NEW}-20220331")
        self.assertEqual(sum(NEW[3:] in url for url in self.site.asked), 1)
        # At this address of the other site there is another photo by now.
        self.assertIsNone(self.portraits.file("nogizaka", f"{OLD}-20220331"))
        for service, wrong in (("hinatazaka", "../../config"), ("other", f"{OLD}-20220331"), ("hinatazaka", "")):
            self.assertIsNone(self.portraits.file(service, wrong))

    def test_without_a_network_nothing_breaks_and_it_is_not_asked_again_at_once(self):
        self.site.offline = True
        self.assertIsNone(self.ask())
        asked = len(self.site.asked)
        self.assertIsNone(self.ask())
        self.portraits.keep_all()
        self.assertEqual(len(self.site.asked), asked)
        self.site.offline = False
        self.site.now += timedelta(hours=1)
        self.assertTrue(self.ask()["exact"])

    def test_group_post_has_no_photo(self):
        self.assertIsNone(self.ask("5期生", link="https://www.nogizaka46.com/s/n46/diary/detail/1"))
        # The link tells the site, although the other one knows the name.
        self.assertIsNone(self.ask("金村 美玖", link="https://www.nogizaka46.com/s/n46/diary/detail/1"))

    def test_archive_has_the_replaced_photo(self):
        when = datetime(2025, 5, 1, tzinfo=UTC)
        address = portraits.ARCHIVE.format(when, f"{NOGIZAKA}{OLD[:3]}/{OLD[3:]}.jpg")
        self.site.put(
            address, picture("blue"),
            Memento_Datetime="Sat, 03 May 2025 00:00:00 GMT", X_Archive_Orig_Last_Modified="Mon, 10 Mar 2025 00:00:00 GMT",
        )
        self.assertFalse(self.ask(published="2025-05-01T00:00:00Z")["exact"])
        self.assertFalse(any("archive" in url for url in self.site.asked))  # only if it is wanted
        found = self.ask(published="2025-05-01T00:00:00Z", search=True)
        self.assertEqual((found["chosen"], found["exact"]), (f"{OLD}-20250310", True))
        self.assertTrue(self.portraits.file("nogizaka", found["chosen"]).is_file())
        # In August it may have been another one; nobody has seen it then.
        self.assertFalse(self.ask(published="2025-08-01T00:00:00Z")["exact"])

    def test_archived_list_of_the_other_site(self):
        when = datetime(2023, 6, 1, tzinfo=UTC)
        self.site.put(
            portraits.ARCHIVE.format(when, portraits.LISTS["hinatazaka"]), hinatazaka_list(("金村 美玖", NEW)),
            Memento_Datetime="Thu, 01 Jun 2023 00:00:00 GMT",
        )
        self.site.photo("hinatazaka", NEW, datetime(2023, 4, 1, tzinfo=UTC), "blue")
        found = self.ask("金村 美玖", "2023-06-01T00:00:00Z", search=True)
        self.assertEqual((found["chosen"], found["exact"]), (f"{NEW}-20230601", True))
        self.assertTrue(self.portraits.file("hinatazaka", found["chosen"]).is_file())

    def test_archive_that_does_not_answer_is_left_alone_for_a_while(self):
        self.ask()
        self.site.offline = True
        for day in ("2025-05-01", "2025-05-02", "2025-05-01"):
            self.ask(published=f"{day}T00:00:00Z", search=True)
        self.assertEqual(sum("archive" in url for url in self.site.asked), 1)

    def test_backup_takes_the_photos_along(self):
        self.portraits.keep_all()
        (self.root / "state").mkdir()
        write(self.root, self.root / "backup.zip", originals=False, version="1")
        with tempfile.TemporaryDirectory() as directory:
            other = Path(directory)
            (other / "state").mkdir()
            self.site.photo("nogizaka", OLD, datetime(2026, 12, 20, tzinfo=UTC), "blue")
            self.site.now = datetime(2026, 12, 21, tzinfo=UTC)
            there = Portraits(other, self.site, lambda: self.site.now)
            there.keep_all()
            read_in(other, self.root / "backup.zip")
            self.assertEqual([photo["since"] for photo in there.of("池田 瑛紗", "")["photos"]], ["2026-10-25", "2026-12-20"])
            self.assertEqual(there.of("池田 瑛紗", "2026-10-28T00:00:00Z")["chosen"], f"{OLD}-20261025")
            self.assertTrue(there.file("nogizaka", f"{OLD}-20261025").is_file())

    def test_lists_of_both_sites(self):
        self.assertEqual(
            read_list("nogizaka", nogizaka_list(("池田 瑛紗", OLD, "NO"), ("清宮 レイ", NEW, "YES")).decode()),
            [{"name": "池田 瑛紗", "kana": "いけだ てれさ", "key": OLD, "active": True,
              "generation": "5期生", "profile": "https://www.nogizaka46.com/s/n46/artist/1"},
             {"name": "清宮 レイ", "kana": "いけだ てれさ", "key": NEW, "active": False,
              "generation": "5期生", "profile": "https://www.nogizaka46.com/s/n46/artist/1"}],
        )
        self.assertEqual(
            read_list("hinatazaka", hinatazaka_list(("金村 美玖", OLD)).decode()),
            [{"name": "金村 美玖", "kana": "かなむら みく", "key": OLD, "active": True,
              "generation": "2期生", "profile": "https://www.hinatazaka46.com/s/official/artist/7"}],
        )
        self.assertEqual(key_of("https://example.com/images/46/0a1/x.jpg"), "")

    def test_bundled_table_is_sound(self):
        known = Portraits(self.root, self.site).known
        self.assertGreater(len(known), 40)
        for name, photos in known.items():
            self.assertEqual(photos, sorted(photos, key=lambda photo: photo.since), name)
            self.assertEqual(len({photo.id for photo in photos}), len(photos), name)
            for photo in photos:
                self.assertRegex(photo.key, r"^[0-9a-f]{32}$")
                self.assertLessEqual(photo.since.date(), photo.seen.date())


if __name__ == "__main__":
    unittest.main()
