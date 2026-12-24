import io
import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from email.message import Message
from pathlib import Path
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from PIL import Image

import portraits
from backup import read_in, write
from portraits import Portraits, key_of, old_site_name, read_list, same_picture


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
        self.copies = {}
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
        if url.startswith(portraits.COPIES):
            copies = self.copies.get(parse_qs(urlsplit(url).query)["url"][0], [])
            return json.dumps([["timestamp", "digest"], *copies] if copies else []).encode(), Message()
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

    def drawing(self, number, size=(200, 250)):
        """Pictures that are not alike, as solid colours nearly are."""
        image = Image.new("L", (12, 15))
        image.putdata([(number * 37 + index * (number + 3) * 11) % 256 for index in range(180)])
        buffer = io.BytesIO()
        image.resize(size, Image.Resampling.NEAREST).convert("RGB").save(buffer, "JPEG", quality=95)
        return buffer.getvalue()

    def trace(self, name="池田 瑛紗"):
        self.portraits.rest = 0
        state = self.portraits.trace(name)
        until = monotonic() + 10
        while state["state"] == "running" and monotonic() < until:
            sleep(0.01)
        return state

    def test_everything_the_archive_has_of_a_member(self):
        old, now = "img.nogizaka46.com/www/member/img/iketateresa_prof.jpg".replace("iketa", "ikeda"), f"{NOGIZAKA}{OLD[:3]}/{OLD[3:]}.jpg"
        self.site.pages[now] = (self.drawing(4, (790, 1000)), datetime(2026, 10, 25, 9, tzinfo=UTC), {})
        self.site.copies = {
            old: [["20120930031341", "AAA"], ["20130601000000", "AAA"], ["20150426150217", "BBB"], ["20210617155659", "CCC"]],
            now: [["20220301000000", "DDD"], ["20230101000000", "EEE"], ["20261101000000", "FFF"]],
        }
        for stamp, address, number, size, changed in (
            ("20120930031341", old, 1, (200, 250), "Tue, 01 May 2012 00:00:00 GMT"),
            ("20150426150217", old, 2, (200, 250), None),
            ("20210617155659", old, 3, (200, 250), "Mon, 01 Mar 2021 00:00:00 GMT"),
            ("20220301000000", now, 3, (790, 1000), None),  # the same one, larger, on the new site
            ("20230101000000", now, 5, (790, 1000), "Sat, 01 Jan 2011 00:00:00 GMT"),  # which cannot be
            ("20261101000000", now, 4, (790, 1000), None),  # the one of today
        ):
            when = datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
            self.site.put(portraits.ARCHIVE.format(when, address), self.drawing(number, size), **({"X_Archive_Orig_Last_Modified": changed} if changed else {}))
        self.assertEqual((self.ask()["traceable"], self.ask()["traced"], self.ask()["trace"]), (True, "", None))
        state = self.trace()
        self.assertEqual(state, {"state": "done", "done": 6, "total": 6, "found": 4})
        found = self.ask()
        self.assertEqual([photo["since"] for photo in found["photos"]], ["2012-05-01", "2015-04-27", "2021-03-01", "2022-03-01", "2026-10-25"])
        self.assertEqual(found["traced"], "2026-11-01")
        with Image.open(self.portraits.file("nogizaka", found["photos"][2]["id"])) as photo:
            self.assertEqual(photo.height, portraits.EDGE)  # the larger of the two copies
        for photo in found["photos"]:
            self.assertTrue(self.portraits.file("nogizaka", photo["id"]).is_file())
        self.assertEqual(self.ask(published="2013-01-01T00:00:00Z")["chosen"][-8:], "20120501")
        self.assertEqual(self.ask(published="2021-12-01T00:00:00Z")["chosen"][-8:], "20210301")
        # Once more only asks for what is new.
        asked = len(self.site.asked)
        self.assertEqual(self.trace()["found"], 0)
        self.assertLessEqual(len(self.site.asked) - asked, 3 + 2)

    def test_archive_that_is_out_of_reach_says_so(self):
        self.ask()
        self.site.offline = True
        state = self.trace()
        self.assertEqual(state["state"], "failed")
        self.assertIn("web.archive.org", state["trouble"])
        self.assertEqual(self.ask()["traced"], "")
        self.assertEqual(self.trace("谁也不是")["trouble"], "官网的名单里没有这位成员")

    def test_names_of_the_old_site(self):
        for kana, wanted in (
            ("さいとう あすか", "saitouasuka"), ("おおぞの ももこ", "oozonomomoko"), ("しんうち まい", "shinuchimai"),
            ("よしだ あやのクリスティー", "yoshidaayanochristie"), ("いとう じゅんな", "itoujunna"), ("せいみや レイ", "seimiyarei"),
            ("ほった まっちゃ", "hottamatcha".replace("tch", "cch")), ("", ""), ("乃木坂", ""),
        ):
            self.assertEqual(old_site_name(kana), wanted)

    def test_the_same_photo_in_another_size(self):
        self.assertTrue(same_picture(self.drawing(1), self.drawing(1, (790, 1000))))
        self.assertFalse(same_picture(self.drawing(1), self.drawing(2)))

    def test_people_who_left_before_are_known_by_name(self):
        self.portraits.known_names = {"佐佐木久美": "佐々木久美", "金村美玖": "金村美玖"}
        self.assertEqual(
            [(person["name"], person["active"]) for person in self.portraits.people("hinatazaka")],
            [("金村 美玖", True), ("佐々木久美", False)],
        )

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
