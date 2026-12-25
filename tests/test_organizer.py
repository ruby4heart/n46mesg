import http.client
import io
import json
import re
import shutil
import tempfile
import threading
import time
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

import organizer
import server
from history import History
from library import MessageLibrary
from nogizaka_downloader import Archive, DownloadError, format_timestamp, parse_timestamp


def picture(size=(2000, 1500), mode="RGB", kind="JPEG"):
    noise = Image.effect_noise(size, 60).convert(mode)
    buffer = io.BytesIO()
    noise.save(buffer, kind)
    return buffer.getvalue()


PHOTO = picture()


class Site:
    """Answers like the timeline of the site, with addresses that expire."""

    def __init__(self):
        self.messages = {1: [], 2: []}
        self.asked = []
        self.valid = 0  # addresses with a smaller number have expired
        self.failure = None
        self.gate = None
        self.limit = 1000  # messages the site gives at most
        self.left = set()  # members that are not there any more
        self.before = {}  # what was sent on the day before the subscription
        self.before_failure = "HTTP 404"
        self.lock = threading.Lock()

    def add(self, group_id, message_id, moment, kind="text", updated=""):
        self.messages[group_id].append({
            "id": message_id, "group_id": group_id, "member_id": 7, "type": kind,
            "text": f"message {message_id}", "published_at": moment, "updated_at": updated or moment,
        })
        self.messages[group_id].sort(key=lambda item: item["updated_at"])

    def client(self, token, service_id, group_id):
        def groups():
            if token == "expired":
                raise DownloadError("登录已失效：HTTP 401")
            return [{"id": number, "name": f"成员{number}", "organization_id": 1,
                     "state": "closed" if number in self.left else "open",
                     "subscription": {"state": "active", "start_at": "2024-01-01T00:00:00Z"}}
                    for number in self.messages]

        def past_messages():
            if group_id not in self.before:
                raise DownloadError(f"订阅前的消息请求失败：{self.before_failure}")
            return self.before[group_id]

        def timeline(cursor, count=3, created="2000"):
            with self.lock:
                self.asked.append((group_id, cursor))
                number = len(self.asked)
            if self.gate:
                self.gate.wait(5)
            if self.failure:
                self.failure(group_id, cursor)
            since = parse_timestamp(cursor)
            page = [dict(item) for item in self.messages[group_id]
                    if parse_timestamp(item["updated_at"]) >= since and item["published_at"] >= created]
            page = page[:min(count, self.limit)]
            for item in page:
                extension = {"picture": ".jpg", "voice": ".m4a", "video": ".mp4"}.get(item["type"])
                if extension:
                    item["file"] = f"https://x.test/{item['id']}{extension}?sig={number}"
                    if extension != ".m4a":
                        item["thumbnail"] = f"https://x.test/{item['id']}-still.jpg?sig={number}"
            return {"messages": page, "queried_at": "2024-07-01T00:00:00Z"}

        return SimpleNamespace(
            groups=groups, timeline=timeline, past_messages=past_messages, download=self.download, letters=lambda count: [],
            members=lambda: [{"id": 7, "name": f"成员{group_id}"}], config=SimpleNamespace(count=3),
        )

    def fetch(self, url):
        if int(url.rpartition("=")[2]) < self.valid:
            raise DownloadError("媒体地址已失效")
        return PHOTO, "image/jpeg"

    def download(self, url, stem):
        data, _ = self.fetch(url)
        path = stem.with_suffix(re.search(r"\.\w+(?=\?)", url)[0])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path


class OrganizerCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.site = Site()
        self.tokens = {"nogizaka": "token"}
        for name, value in (("PAGE_PAUSE_SECONDS", 0), ("PATIENCE", (0, 0)), ("SIGN_IN_SECONDS", 0.2)):
            changed = patch.object(organizer, name, value)
            changed.start()
            self.addCleanup(changed.stop)
        self.create()

    def create(self):
        self.library = MessageLibrary(
            self.base / "downloads", self.base / "reader.json", self.site.fetch
        )
        self.organizer = organizer.Organizer(
            library=self.library,
            state_path=self.base / "organizer.json",
            preview_root=self.base / "preview",
            token=lambda service: self.tokens.get(service, ""),
            client=self.site.client,
            roots=lambda service, group: [self.root(group, service)],
            subscribed=lambda service: {1, 2} if self.tokens.get(service) else set(),
            fetch=self.site.fetch,
        )
        self.addCleanup(self.organizer.stop)

    def root(self, group_id=1, service="nogizaka"):
        return self.base / "downloads" / service / f"group-{group_id}"

    def wait(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline, "took too long")
            time.sleep(0.01)

    def organize(self):
        before = self.organizer.last.get("messages")
        self.organizer.set_enabled(True)
        self.wait(lambda: self.organizer.last.get("messages") is not before and not self.organizer.job)
        return self.organizer.last["messages"]

    def order(self, **values):
        return {"service_id": "nogizaka", "group_id": 0, "first": "", "last": "9999",
                "photo": "", "audio": False, "video": False, **values}

    def cache(self, **values):
        before = self.organizer.last.get("media")
        self.organizer.order_media(self.order(**values))
        self.wait(lambda: self.organizer.last.get("media") is not before)
        return self.organizer.last["media"]


class CollectingTests(OrganizerCase):
    def fill(self, count=8):
        for number in range(1, count + 1):
            self.site.add(1, number, f"2024-05-{number:02}T01:00:00Z")
        self.site.add(2, 50, "2024-06-01T00:00:00Z", "picture")

    def test_reads_everything_once_and_then_only_what_is_new(self):
        self.fill()
        self.assertFalse(self.organizer.enabled)
        job = self.organize()
        self.assertEqual((job["state"], job["saved"], job["done"], job["total"]), ("done", 9, 2, 2))
        self.assertEqual(len(self.library.calendar("nogizaka")), 9)
        self.assertEqual(self.library.overview({})["members"][0]["name"], "成员2")
        asked = len(self.site.asked)
        self.site.add(1, 9, "2024-07-02T00:00:00Z")
        self.assertEqual(self.organize()["saved"], 1)
        # A day is read again, in case something appeared late, and never more.
        self.assertEqual(
            sorted(self.site.asked[asked:]),
            [(1, "2024-06-30T00:00:00Z"), (1, "2024-07-02T00:00:00Z"), (2, "2024-06-30T00:00:00Z")],
        )

    def test_goes_on_where_it_was_interrupted(self):
        self.fill()

        def fail(group_id, cursor):
            if group_id == 1 and cursor.startswith("2024-05-05"):
                raise DownloadError("网络错误")

        self.site.failure = fail
        job = self.organize()
        self.assertEqual(job["state"], "partly")
        self.assertEqual(job["problems"], ["成员1：网络错误"])
        self.assertTrue(self.organizer.unfinished)
        self.assertEqual(self.organizer.status()["finished_at"], "")
        self.assertEqual(len(self.library.calendar("nogizaka", 1)), 5)  # the rest was not lost
        self.organizer.stop()
        self.site.failure = None
        self.site.asked.clear()
        self.create()  # the program was started again
        self.assertEqual(self.organize()["state"], "done")
        self.assertTrue(dict(reversed(self.site.asked))[1].startswith("2024-05-04"))
        self.assertEqual(len(self.library.calendar("nogizaka", 1)), 8)

    def test_a_restart_does_not_ask_for_everything_right_away(self):
        self.fill()
        self.organize()
        self.organizer.stop()
        self.create()
        self.site.asked.clear()
        self.organizer.start()
        time.sleep(0.1)
        self.assertEqual(self.site.asked, [])
        self.assertGreater(self.organizer.next_run, time.monotonic() + 3600)

    def test_signing_in_continues_an_unfinished_run(self):
        self.fill()
        self.tokens["nogizaka"] = "expired"
        self.assertIn("401", self.organize()["problems"][0])
        self.tokens["nogizaka"] = "token"
        self.organizer.signed_in()
        self.wait(lambda: self.organizer.last["messages"]["state"] == "done")
        self.assertEqual(self.organizer.last["messages"]["saved"], 9)

    def test_without_an_account_it_says_so(self):
        self.tokens.clear()
        self.assertIn("请先登录", self.organize()["problems"][0])

    def test_messages_of_the_archive_are_not_stored_twice(self):
        self.fill()
        Archive(self.root(), 1).save_message(self.site.messages[1][0] | {"translation_zh": "译文"})
        self.assertEqual(self.organize()["saved"], 8)
        self.assertNotIn(1, [item["id"] for item in History(self.root()).read("2024-05")])
        self.assertEqual(self.library.day("nogizaka", "2024-05-01")["messages"][0]["translation_zh"], "译文")

    def test_switching_off_stops_the_run(self):
        self.fill()
        self.site.gate = threading.Event()
        self.organizer.set_enabled(True)
        self.wait(lambda: self.site.asked)
        self.organizer.set_enabled(False)
        self.site.gate.set()
        self.wait(lambda: self.organizer.last)
        self.assertEqual(self.organizer.last["messages"]["state"], "cancelled")
        self.assertLessEqual(len(self.site.asked), 2)  # the first page of each member

    def test_photos_somebody_asked_for_do_not_wait_for_the_whole_history(self):
        self.fill()
        self.organizer.look_up("nogizaka", "2024-06-01")
        self.site.asked.clear()
        self.site.gate = threading.Event()  # the site takes its time with every page
        self.organizer.set_enabled(True)
        self.wait(lambda: self.site.asked)
        self.assertEqual(self.organizer.status()["job"]["kind"], "messages")
        self.organizer.order_media(self.order(photo="small"))
        self.wait(lambda: self.organizer.last.get("media"))
        self.assertEqual(self.organizer.last["media"]["state"], "done")
        self.assertNotIn("messages", self.organizer.last)
        self.site.gate.set()
        self.wait(lambda: self.organizer.last.get("messages"))
        self.assertEqual(self.organizer.last["messages"]["saved"], 8)

    def catch_up(self, **values):
        before = self.organizer.last.get("history")
        self.organizer.order_history(self.order(group_id=1, **values))
        self.wait(lambda: self.organizer.last.get("history") is not before and not self.organizer.job)
        return self.organizer.last["history"]

    def test_the_past_of_one_member_comes_with_the_words_first(self):
        self.fill()
        self.site.add(1, 20, "2024-05-07T03:00:00Z", "picture")
        stages = []
        self.organizer.fetch = lambda url: (stages.append(dict(self.organizer.job)), self.site.fetch(url))[1]
        job = self.catch_up(first="2024-05-06", photo="small")
        self.assertEqual((job["state"], job["found"], job["done"], job["total"]), ("done", 4, 1, 1))
        self.assertGreater(job["saved"], 1000)
        self.assertEqual((stages[0]["stage"], stages[0]["found"], stages[0]["member"]), ("media", 4, "成员1"))
        self.assertEqual(sorted(self.library.calendar("nogizaka", 1)), ["2024-05-06", "2024-05-07", "2024-05-08"])
        self.assertTrue(self.organizer.day_is_complete("nogizaka", "2024-05-20", 1))
        self.assertFalse(self.organizer.day_is_complete("nogizaka", "2024-05-05", 1))
        self.assertEqual({group for group, _ in self.site.asked}, {1})
        self.assertEqual(self.catch_up(first="2024-05-06", photo="small")["total"], 0)

    def test_everything_of_one_member_is_read_from_the_first_message_each_time(self):
        self.fill()
        job = self.catch_up()
        self.assertEqual((job["found"], job["count"], job["oldest"]), (8, 8, "2024-05-01"))
        for month in (self.root() / "history").glob("*.gz"):
            month.unlink()  # whatever the reason why something is missing here
        self.assertEqual(self.catch_up()["found"], 8)
        self.assertEqual(self.catch_up()["found"], 0)

    def test_messages_the_site_has_touched_all_at_once_are_not_passed_over(self):
        for limit in (1000, 100):  # it gives longer pages, or it never does
            with self.subTest(limit=limit):
                self.site.limit = limit
                self.site.messages[1].clear()
                shutil.rmtree(self.root(), ignore_errors=True)
                for number in range(400):
                    moment = format_timestamp(parse_timestamp("2023-01-01T00:00:00Z") + timedelta(hours=number * 7))
                    self.site.add(1, number + 1, moment, updated="2024-02-01T00:00:00Z" if number < 350 else "")
                job = self.catch_up()
                self.assertEqual((job["state"], job["found"], job["problems"]), ("done", 400, []))

    def test_it_says_so_when_the_site_does_not_give_everything(self):
        for number in range(250):
            self.site.add(1, number + 1, "2023-01-01T00:00:00Z")
        self.site.add(1, 900, "2024-01-01T00:00:00Z")
        self.site.limit = 100
        job = self.catch_up()
        self.assertEqual((job["state"], job["found"]), ("partly", 101))
        self.assertIn("官网没有给全成员1", job["problems"][0])

    def test_the_site_may_give_fewer_than_it_was_asked_for(self):
        self.fill()
        self.site.limit = 2
        self.assertEqual(self.catch_up()["found"], 8)

    def test_what_was_sent_on_the_day_before_the_subscription(self):
        self.fill()
        self.site.before[1] = [{"id": 99, "type": "text", "text": "以前", "published_at": "2024-04-30T01:00:00Z",
                                "updated_at": "2024-04-30T01:00:00Z"}]
        job = self.catch_up(first="2024-05-06")
        self.assertEqual((job["found"], job["count"], job["oldest"]), (4, 3, "2024-05-06"))
        self.assertEqual(self.library.day("nogizaka", "2024-04-30")["messages"][0]["text"], "以前")

    def test_nothing_from_before_the_subscription_does_not_hinder_the_rest(self):
        self.fill()
        for failure, noted in (("HTTP 500", None), ("HTTP 404", "2024-01-01T00:00:00Z")):
            self.site.before_failure = failure
            job = self.catch_up()
            self.assertEqual((job["state"], job["count"]), ("done", 8))
            self.assertEqual(History(self.root()).state().get("subscribed"), noted)

    def test_a_message_that_was_taken_back_leaves_no_empty_one(self):
        self.fill()
        self.catch_up()
        first, second = self.site.messages[1][:2]
        second.update(state="canceled", updated_at="2024-06-20T00:00:00Z")
        self.site.add(1, 30, "2024-05-20T00:00:00Z")
        gone = next(item for item in self.site.messages[1] if item["id"] == 30)
        gone.update(state="canceled")
        for item in (second, gone):
            item.pop("text")
        self.assertEqual(self.catch_up()["found"], 0)
        # What was here before is still here; the one nobody has seen is not shown as an empty one.
        self.assertEqual(self.library.day("nogizaka", "2024-05-02")["messages"][0]["text"], "message 2")
        self.assertNotIn("2024-05-20", self.library.calendar("nogizaka", 1))

    def test_members_who_have_left_can_still_be_fetched(self):
        self.fill()
        self.site.left.add(1)
        self.assertEqual(self.catch_up()["found"], 8)

        def refuse(group_id, cursor):
            if group_id == 1:
                raise DownloadError("时间线无权访问（403）")

        self.site.failure = refuse
        self.assertEqual(self.organize()["problems"], [])

    def test_a_short_break_of_the_network_does_not_end_it(self):
        self.fill()
        states = []

        def fail(group_id, cursor):
            states.append(self.organizer.job.get("trouble"))
            if len(states) in (2, 3):
                raise DownloadError("时间线请求失败：timed out")

        self.site.failure = fail
        self.assertEqual(self.catch_up()["found"], 8)
        self.assertEqual(states[:5], [None, None, "network", "network", None])

    def test_an_expired_sign_in_renews_itself_in_between(self):
        self.fill()
        renewed = []

        def renew(service_id):
            renewed.append(service_id)
            self.tokens["nogizaka"] = "new"
            self.site.failure = None

        def fail(group_id, cursor):
            if cursor.startswith("2024-05-05"):
                raise DownloadError("认证失败（401）")

        self.organizer.renew, self.site.failure = renew, fail
        self.assertEqual(self.catch_up()["found"], 8)
        self.assertEqual(renewed, ["nogizaka"])

    def test_it_goes_on_after_the_program_was_closed(self):
        self.fill()
        self.site.gate = threading.Event()
        self.organizer.order_history(self.order(group_id=1, photo="small"))
        self.wait(lambda: self.site.asked)
        self.organizer.stopping.set()
        self.site.gate.set()
        self.organizer.stop()
        self.site.gate = None
        self.create()
        self.assertTrue(self.organizer.resumes)
        self.organizer.start()
        self.wait(lambda: self.organizer.last.get("history") and not self.organizer.job)
        self.assertEqual((self.organizer.last["history"]["state"], self.organizer.last["history"]["count"]), ("done", 8))
        self.assertFalse(self.organizer.resumes)

    def test_notes_of_earlier_versions_are_not_trusted(self):
        self.fill()
        history = History(self.root())
        history.add(self.site.messages[1][5:])
        state = {"cursor": "2024-07-01T00:00:00Z", "days": ["2024-05-02"]}
        (self.root() / "history" / "state.json").write_text(json.dumps(state), encoding="utf-8")
        self.assertFalse(history.covers("2024-05-02"))
        self.organizer._save_settings(finished_at=format_timestamp(organizer.datetime.now(tz=organizer.timezone.utc)))
        self.assertEqual(self.organizer._rest(), 0)
        self.assertEqual(self.organize()["saved"], 6)
        self.assertTrue(history.covers("2024-05-02"))
        self.assertGreater(self.organizer._rest(), 3600)

    def test_stopping_to_fetch_the_past_keeps_what_has_come(self):
        self.fill()
        self.site.failure = lambda group, cursor: self.organizer.cancel()
        job = self.catch_up()
        self.assertEqual((job["state"], job["saved"]), ("cancelled", 3))
        self.assertEqual(len(self.library.calendar("nogizaka", 1)), 3)

    def test_the_past_needs_a_subscription(self):
        with self.assertRaisesRegex(DownloadError, "没有订阅"):
            self.organizer.order_history(self.order(group_id=9))
        self.tokens.clear()
        with self.assertRaisesRegex(DownloadError, "请先登录"):
            self.organizer.order_history(self.order(group_id=1))


class DayTests(OrganizerCase):
    def test_looks_up_one_day_in_japan(self):
        self.site.add(1, 1, "2024-05-01T14:59:00Z")
        self.site.add(1, 2, "2024-05-01T15:00:00Z")
        self.site.add(2, 3, "2024-05-02T14:59:59Z")
        self.site.add(2, 4, "2024-05-02T15:00:00Z")
        self.assertFalse(self.organizer.day_is_complete("nogizaka", "2024-05-02"))
        found = self.organizer.look_up("nogizaka", "2024-05-02")
        self.assertEqual(found, {"members": 2, "found": 2, "problems": []})
        self.assertEqual(self.library.calendar("nogizaka"), {"2024-05-02": 2, "2024-05-03": 1})
        day = self.library.day("nogizaka", "2024-05-02")
        self.assertEqual([item["id"] for item in day["messages"]], [2, 3])
        self.assertEqual(day["senders"]["2"]["7"]["name"], "成员2")
        self.assertTrue(self.organizer.day_is_complete("nogizaka", "2024-05-02"))
        self.assertFalse(self.organizer.day_is_complete("nogizaka", "2024-05-01"))

    def test_more_messages_than_fit_on_a_page(self):
        for number in range(1, 9):
            self.site.add(1, number, f"2024-05-02T0{number}:00:00Z")
        self.assertEqual(self.organizer.look_up("nogizaka", "2024-05-02", 1)["found"], 8)

    def test_a_day_is_only_complete_if_later_changes_were_read_as_well(self):
        self.site.add(1, 1, "2024-05-02T01:00:00Z")
        self.site.add(1, 2, "2024-05-02T02:00:00Z", updated="2024-06-20T00:00:00Z")
        for number in range(3, 7):
            self.site.add(1, number, f"2024-05-0{number}T00:00:00Z")
        self.assertEqual(self.organizer.look_up("nogizaka", "2024-05-02", 1)["found"], 2)
        self.assertTrue(self.organizer.day_is_complete("nogizaka", "2024-05-02", 1))
        shutil.rmtree(self.root())
        with patch.object(organizer, "PAGES_FURTHER", 0):
            self.assertEqual(self.organizer.look_up("nogizaka", "2024-05-02", 1)["found"], 1)
        self.assertFalse(self.organizer.day_is_complete("nogizaka", "2024-05-02", 1))

    def test_a_day_of_one_member_is_not_the_day_of_all(self):
        self.site.add(1, 1, "2024-05-02T00:00:00Z")
        self.site.add(2, 2, "2024-05-03T00:00:00Z")
        self.organizer.look_up("nogizaka", "2024-05-03", 2)
        self.organizer.look_up("nogizaka", "2024-05-02", 1)
        self.assertTrue(self.organizer.day_is_complete("nogizaka", "2024-05-02", 1))
        self.assertFalse(self.organizer.day_is_complete("nogizaka", "2024-05-02"))

    def test_problems_of_one_member_do_not_hide_the_others(self):
        self.site.add(1, 1, "2024-05-02T00:00:00Z")

        def fail(group_id, cursor):
            if group_id == 2:
                raise DownloadError("网络错误")

        self.site.failure = fail
        found = self.organizer.look_up("nogizaka", "2024-05-02")
        self.assertEqual((found["found"], found["problems"]), (1, ["成员2：网络错误"]))

    def test_what_cannot_be_looked_up(self):
        for day, group, words in (("2999-01-01", 0, "还没有到"), ("2024-05-02", 9, "没有订阅")):
            with self.assertRaisesRegex(DownloadError, words):
                self.organizer.look_up("nogizaka", day, group)
        self.tokens.clear()
        with self.assertRaisesRegex(DownloadError, "请先登录"):
            self.organizer.look_up("nogizaka", "2024-05-02")

    def test_today_is_never_complete(self):
        now = format_timestamp(organizer.datetime.now(tz=organizer.timezone.utc))
        self.site.add(1, 1, now)
        today = organizer.japan_day(now)
        self.organizer.look_up("nogizaka", today)
        self.assertFalse(self.organizer.day_is_complete("nogizaka", today))


class PhotoCase(OrganizerCase):
    def setUp(self):
        super().setUp()
        for number, kind in ((1, "picture"), (2, "picture"), (3, "voice"), (4, "video")):
            self.site.add(1, number, f"2024-05-{number:02}T01:00:00Z", kind)
        self.organize()

    def message(self, number):
        return self.library.day("nogizaka", f"2024-05-{number:02}")["messages"][0]


class MediaTests(PhotoCase):
    def files(self):
        return sorted(
            path.relative_to(self.root()).as_posix() for directory in ("small", "media")
            for path in (self.root() / directory).glob("*")
        )

    def test_nothing_is_kept_unless_somebody_asks_for_it(self):
        self.assertEqual(self.files(), [])
        message = self.message(1)
        self.assertEqual((message["type"], message["cached"]), ("photo", ""))
        self.assertEqual(message["file_url"], "/api/library/media/nogizaka/1/1_file.jpg")
        self.assertEqual(self.organizer.media("nogizaka", 1, 1, "file"), (PHOTO, "image/jpeg"))
        self.assertEqual(self.files(), [])

    def test_an_expired_address_is_replaced(self):
        self.organizer.media("nogizaka", 1, 1, "file")
        self.organizer.release()
        self.site.valid = len(self.site.asked) + 1
        self.assertEqual(self.organizer.media("nogizaka", 1, 2, "file")[0], PHOTO)
        asked = len(self.site.asked)
        self.organizer.media("nogizaka", 1, 2, "thumbnail")  # the same answer had this one
        self.assertEqual(len(self.site.asked), asked)

    def test_a_file_is_found_although_its_message_was_changed_in_the_meantime(self):
        for number in range(10, 20):
            self.site.add(1, number, f"2024-05-{number:02}T01:00:00Z")
        self.site.messages[1][0]["updated_at"] = "2024-06-20T00:00:00Z"
        self.site.messages[1].sort(key=lambda item: item["updated_at"])
        self.organizer.release()
        self.assertEqual(self.organizer.media("nogizaka", 1, 1, "file")[0], PHOTO)

    def test_a_photo_from_before_the_subscription(self):
        self.site.before[1] = [{
            "id": 99, "type": "picture", "text": "以前", "published_at": "2024-04-30T01:00:00Z",
            "updated_at": "2024-04-30T01:00:00Z", "file": "https://x.test/99.jpg?sig=1000",
        }]
        self.organizer.order_history(self.order(group_id=1))
        self.wait(lambda: self.organizer.last.get("history"))
        self.organizer.release()
        self.assertEqual(self.organizer.media("nogizaka", 1, 99, "file")[0], PHOTO)

    def test_a_file_that_is_gone_is_not_searched_for_again_and_again(self):
        gone = self.site.messages[1][:2]
        del self.site.messages[1][:2]
        self.organizer.release()
        for item in gone:
            with self.assertRaisesRegex(DownloadError, "已经找不到"):
                self.organizer.media("nogizaka", 1, item["id"], "file")
        asked = len(self.site.asked)
        with self.assertRaisesRegex(DownloadError, "已经找不到"):
            self.organizer.media("nogizaka", 1, 2, "file")
        self.assertEqual(len(self.site.asked), asked)

    def test_files_that_fail_once_are_tried_again(self):
        fetch, failed = self.site.fetch, set()

        def unsteady(url):
            name = url.partition("?")[0]
            if name not in failed:
                failed.add(name)
                raise DownloadError("timed out")
            return fetch(url)

        self.organizer.fetch = unsteady
        job = self.cache(photo="small")
        self.assertEqual((job["state"], job["done"], job["total"]), ("done", 2, 2))

    def test_recordings_are_played_from_a_file_that_goes_away(self):
        path = self.organizer.media("nogizaka", 1, 4, "file")
        self.assertEqual((path.parent, path.suffix), (self.base / "preview", ".mp4"))
        self.assertEqual(self.organizer.media("nogizaka", 1, 4, "file"), path)
        self.organizer.release()
        self.assertFalse(path.exists())

    def test_small_copies_and_then_originals(self):
        plan = self.organizer.media_plan(self.order())
        self.assertEqual(plan, {"missing": {"photo": 2, "audio": 1, "video": 1}, "small_missing": 2})
        job = self.cache(photo="small", last="2024-05-01")
        self.assertEqual((job["state"], job["done"]), ("done", 1))
        self.assertEqual(self.files(), ["small/1.jpg"])
        self.assertLess(job["saved"], len(PHOTO) / 2)
        with Image.open(self.root() / "small" / "1.jpg") as small:
            self.assertEqual(small.size, (1280, 960))
        message = self.message(1)
        self.assertEqual((message["cached"], message["file_url"]), ("small", "/archive/nogizaka/group-1/small/1.jpg"))
        self.assertEqual(message["original_url"], "/api/library/media/nogizaka/1/1_file.jpg")
        self.assertEqual(self.organizer.media("nogizaka", 1, 1, "file", original=True)[0], PHOTO)
        self.assertEqual(self.organizer.media_plan(self.order())["small_missing"], 1)

        self.cache(photo="original", audio=True, video=True)
        self.assertEqual(self.files(), ["media/1_file.jpg", "media/2_file.jpg", "media/3_file.m4a",
                                        "media/4_file.mp4", "media/4_thumbnail.jpg"])
        self.assertEqual(self.message(1)["cached"], "original")
        with self.assertRaisesRegex(DownloadError, "已经缓存好了"):
            self.organizer.order_media(self.order(photo="small"))

    def test_only_the_chosen_messages(self):
        self.cache(photo="small", ids=[2])
        self.assertEqual(self.files(), ["small/2.jpg"])

    def test_clearing_never_touches_originals(self):
        self.cache(photo="original", ids=[1])
        self.cache(photo="small")
        self.assertGreater(self.organizer.storage("nogizaka")["small"], 0)
        self.assertGreater(self.organizer.clear_small("nogizaka"), 0)
        self.assertEqual(self.files(), ["media/1_file.jpg"])
        self.assertEqual(self.organizer.storage("nogizaka")["small"], 0)

    def test_clearing_keeps_the_photos_of_favourites(self):
        self.cache(photo="small")
        self.library.set_favorite("nogizaka", 1, 1, True)
        storage = self.organizer.storage("nogizaka")
        self.assertTrue(0 < storage["small_kept"] < storage["small"])
        self.assertEqual(self.organizer.clear_small("nogizaka"), storage["small"] - storage["small_kept"])
        self.assertEqual(self.files(), ["small/1.jpg"])

    def test_failures_are_reported(self):
        self.site.valid = 10**6
        job = self.cache(photo="small")
        self.assertEqual(job["state"], "partly")
        self.assertIn("2 个文件没有存好", job["problems"][0])
        self.assertEqual(self.files(), [])

    def test_cancelling_keeps_what_is_there(self):
        started, go = threading.Event(), threading.Event()

        def slow(url):
            started.set()
            go.wait(5)
            return PHOTO, "image/jpeg"

        for number in range(10, 40):
            self.site.add(1, number, f"2024-06-{number - 9:02}T01:00:00Z", "picture")
        self.site.messages[1][-1]["updated_at"] = "2024-07-03T00:00:00Z"
        History(self.root()).save_state(cursor="2024-05-01T00:00:00Z")
        self.organize()
        self.organizer.fetch = slow
        self.organizer.order_media(self.order(photo="small"))
        started.wait(5)
        self.organizer.cancel()
        go.set()
        self.wait(lambda: self.organizer.last.get("media"))
        self.assertEqual(self.organizer.last["media"]["state"], "cancelled")
        self.assertLessEqual(len(self.files()), organizer.FILES_AT_ONCE)  # those that were on their way
        self.assertEqual(self.organize()["state"], "done")  # only the photos were cancelled

    def test_signed_out(self):
        self.cache(photo="small", ids=[1])
        self.organizer.release()
        self.tokens.clear()
        self.assertEqual(self.organizer.media("nogizaka", 1, 1, "file").name, "1.jpg")
        self.assertEqual(self.organizer.media("nogizaka", 1, 1, "file", original=True).name, "1.jpg")
        with self.assertRaisesRegex(DownloadError, "没有缓存"):
            self.organizer.media("nogizaka", 1, 2, "file")


class OrganizerEndpointTests(PhotoCase):
    """The same photos as the page asks for them."""

    def setUp(self):
        super().setUp()
        for name, value in (
            ("ORGANIZER", self.organizer), ("LIBRARY", self.library),
            ("DOWNLOAD_ROOT", self.base / "downloads"),
        ):
            patcher = patch.object(server, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.httpd = server.LocalHttpServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def request(self, path, body=None, status=200, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=10)
        self.addCleanup(connection.close)
        data = json.dumps(body) if body is not None else None
        connection.request("GET" if body is None else "POST", path, data, headers)
        response = connection.getresponse()
        content = response.read()
        self.assertEqual(response.status, status, content[:300])
        return response, content

    def json(self, path, body=None, status=200):
        return json.loads(self.request(path, body, status)[1])

    def test_days_through_the_service(self):
        days = self.json("/api/library/calendar?service=nogizaka&group=1")["days"]
        self.assertEqual(sorted(days), [f"2024-05-0{number}" for number in range(1, 5)])
        day = self.json("/api/library/day?service=nogizaka&day=2024-05-01")
        self.assertEqual((len(day["messages"]), day["complete"]), (1, True))
        self.json("/api/library/day?service=nogizaka&day=yesterday", status=400)
        self.json("/api/library/look-up", {"service_id": "nogizaka", "day": "x"}, status=400)
        self.site.add(2, 60, "2024-05-20T00:00:00Z")
        found = self.json("/api/library/look-up", {"service_id": "nogizaka", "day": "2024-05-20"})
        self.assertEqual(found, {"members": 2, "found": 1, "problems": []})

    def test_media_through_the_service(self):
        response, content = self.request("/api/library/media/nogizaka/1/1_file.jpg")
        self.assertEqual(content, PHOTO)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        _, content = self.request("/api/library/media/nogizaka/1/4_file.mp4", status=206, Range="bytes=0-9")
        self.assertEqual(content, PHOTO[:10])

    def test_keeping_and_clearing_through_the_service(self):
        order = {"service_id": "nogizaka", "first": "2024-05-01", "last": "2024-05-01", "photo": "small"}
        self.assertEqual(self.json("/api/organizer/media/plan", order)["small_missing"], 1)
        self.json("/api/organizer/media", order, status=202)
        self.wait(lambda: self.json("/api/organizer")["last"].get("media"))
        small = self.message(1)
        self.assertLess(len(self.request(small["file_url"])[1]), len(PHOTO))
        self.assertEqual(self.request(small["original_url"] + "?original=1")[1], PHOTO)
        size = self.json("/api/organizer/storage?service=nogizaka")["small"]
        self.assertEqual(self.json("/api/organizer/clear", {"service_id": "nogizaka"}), {"freed": size})
        self.json("/api/organizer/media", order | {"photo": "huge"}, status=400)
        self.assertFalse(self.json("/api/organizer", {"enabled": False})["enabled"])

    def test_the_photo_of_a_favourite_stays_on_this_computer(self):
        session = server.SessionState()
        session.connect("token", [], "nogizaka")
        body = {"service_id": "nogizaka", "group_id": 1, "message_id": 1, "favorite": True}
        with patch.object(server, "SESSION", session):
            self.assertEqual(self.json("/api/library/favorite", body), {"favorite": True, "keeping": True})
            self.wait(lambda: self.message(1)["cached"] == "small")
            self.assertFalse(self.json("/api/library/favorite", body)["keeping"])

    def test_a_wallpaper_is_made_from_the_original(self):
        self.cache(photo="small", ids=[1])
        shown = []
        paper = SimpleNamespace(show=lambda data: shown.append(data) or {"supported": True}, restore=dict)
        body = {"service_id": "nogizaka", "group_id": 1, "message_id": 1}
        with patch.object(server, "WALLPAPER", paper):
            self.assertTrue(self.json("/api/app/wallpaper", body)["supported"])
            self.assertEqual(self.json("/api/app/wallpaper", {"restore": True}), {})
        self.assertEqual(shown, [PHOTO])

    def test_the_original_is_copied_although_only_the_small_one_is_kept(self):
        self.cache(photo="small", ids=[1])
        copied = []
        board = SimpleNamespace(copy=lambda found, name: copied.append((found[0], name)) or "x.jpg")
        body = {"service_id": "nogizaka", "group_id": 1, "message_id": 1, "name": "成员1-2026-12-01-1"}
        with patch.object(server, "CLIPBOARD", board):
            self.assertEqual(self.json("/api/app/copy", body), {"name": "x.jpg"})
        self.assertEqual(copied, [(PHOTO, "成员1-2026-12-01-1")])

    def test_the_window_learns_only_once_where_to_go(self):
        with patch.object(server, "NEXT_PLACE", {"page": "home"}):
            self.assertEqual(self.json("/api/app/place"), {"place": {"page": "home"}})
            self.assertEqual(self.json("/api/app/place"), {"place": None})

    def test_the_newest_message_for_qq_may_be_a_compact_one(self):
        with patch.object(server, "QQ_BOT", SimpleNamespace(send_media=True)):
            parts = server.QQ_ANSWERS.answer("x", "最新 成员1")
        self.assertEqual([part["kind"] for part in parts], ["text", "video"])
        self.assertIn("message 4", parts[0]["text"])
        self.assertTrue(Path(parts[1]["path"]).is_file())  # it was not on this computer


class ShrinkTests(unittest.TestCase):
    def test_result_is_a_smaller_jpeg(self):
        for data in (PHOTO, picture((900, 700), "RGBA", "PNG"), picture((900, 700), "L", "PNG")):
            small = organizer.shrink(data)
            self.assertLess(len(small), len(data))
            with Image.open(io.BytesIO(small)) as image:
                self.assertEqual((image.format, image.mode), ("JPEG", "RGB"))
                self.assertLessEqual(max(image.size), 1280)

    def test_a_photo_that_is_small_already_stays_as_it_is(self):
        buffer = io.BytesIO()
        Image.effect_noise((300, 200), 60).convert("RGB").save(buffer, "JPEG", quality=30)
        self.assertEqual(organizer.shrink(buffer.getvalue()), buffer.getvalue())

    def test_turned_like_the_camera_was_held(self):
        exif = Image.Exif()
        exif[0x0112] = 6
        buffer = io.BytesIO()
        Image.effect_noise((2000, 1000), 60).convert("RGB").save(buffer, "JPEG", exif=exif)
        with Image.open(io.BytesIO(organizer.shrink(buffer.getvalue()))) as image:
            self.assertEqual(image.size, (640, 1280))


if __name__ == "__main__":
    unittest.main()
