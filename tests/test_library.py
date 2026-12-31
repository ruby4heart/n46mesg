import base64
import io
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image

import library
import server
from history import History
from library import MessageLibrary
from nogizaka_downloader import Archive, DownloadError


def moment(**ago):
    return (datetime.now(timezone.utc) - timedelta(**ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


class LibraryCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / "downloads"
        self.downloaded = []
        self.library = MessageLibrary(
            self.root, Path(directory.name) / "state" / "reader.json", self.fetch
        )

    def fetch(self, url):
        self.downloaded.append(url)
        if "gone" in url:
            raise DownloadError("expired")
        return b"image", "image/jpeg"

    def archive(self, group_id=1, service="nogizaka", name="佐倉 ひより", thumbnail="https://x.test/a.jpg?sig=1"):
        archive = Archive(self.root / service / f"group-{group_id}", group_id)
        archive.save_group_info(
            {"id": group_id, "name": name, "thumbnail": thumbnail},
            [{"id": 7, "name": name, "thumbnail": thumbnail}],
        )
        return archive

    def save(self, archive, message_id, published_at, *, media="", **values):
        archive.save_message(
            {
                "id": message_id,
                "group_id": archive.group_id,
                "member_id": 7,
                "type": "text",
                "text": "おはよう",
                "published_at": published_at,
                "updated_at": published_at,
                **values,
            }
        )
        if media:
            archive.media_dir.mkdir(exist_ok=True)
            (archive.media_dir / f"{message_id}_file{media}").write_bytes(b"media")


class MessageLibraryTests(LibraryCase):
    def ids(self, **query):
        return [message["id"] for message in self.library.messages(**query)["messages"]]

    def test_pages_run_in_both_directions(self):
        archive = self.archive()
        for number in range(1, 11):
            self.save(archive, number, f"2026-05-{number:02}T00:00:00Z")
        group = {"service_id": "nogizaka", "group_id": 1, "limit": 4}
        newest = self.library.messages(**group)
        self.assertEqual([item["id"] for item in newest["messages"]], [7, 8, 9, 10])
        self.assertEqual((newest["has_older"], newest["has_newer"], newest["total"]), (True, False, 10))
        self.assertEqual(self.ids(**group, before=7), [3, 4, 5, 6])
        self.assertEqual(self.ids(**group, before=3), [1, 2])
        self.assertEqual(self.ids(**group, after=3), [4, 5, 6, 7])
        self.assertEqual(self.ids(**group, around=5), [3, 4, 5, 6])
        with self.assertRaisesRegex(DownloadError, "找不到这条消息"):
            self.library.messages(**group, before=99)

    def test_members_are_merged_filtered_and_searched(self):
        first, second = self.archive(1), self.archive(2)
        self.save(first, 10, "2026-05-01T00:00:00Z", text="おはよう", translation_zh="早上好")
        self.save(second, 11, "2026-05-02T00:00:00Z", type="picture", media=".jpg")
        self.save(first, 12, "2026-05-03T00:00:00Z", type="voice", media=".m4a")
        self.save(first, 13, "2026-05-04T00:00:00Z", type="video", media=".mp4", text="ライブ")
        self.assertEqual(self.ids(service_id="nogizaka"), [10, 11, 12, 13])
        self.assertEqual(self.ids(service_id="hinatazaka"), [])
        self.assertEqual(self.ids(kinds=["photo", "video"]), [11, 13])
        self.assertEqual(self.ids(kinds=["audio"]), [12])
        self.assertEqual(self.ids(text="早上"), [10])
        self.assertEqual(self.ids(text="ライブ"), [13])
        with self.assertRaises(DownloadError):
            self.library.messages(kinds=["secret"])
        photo = self.library.messages(kinds=["photo"])["messages"][0]
        self.assertEqual(photo["file_url"], "/archive/nogizaka/group-2/media/11_file.jpg")

    def test_favourites_of_all_members_or_one(self):
        for group in (1, 2):
            self.save(self.archive(group), group * 10, f"2026-05-0{group}T00:00:00Z", text="x")
        self.assertFalse(self.library.messages(service_id="nogizaka")["messages"][0]["favorite"])
        self.library.set_favorite("nogizaka", 1, 10, True)
        self.library.set_favorite("nogizaka", 2, 20, True)
        with self.assertRaisesRegex(DownloadError, "找不到"):
            self.library.set_favorite("nogizaka", 1, 99, True)
        found = self.library.favorite_messages("nogizaka")
        self.assertEqual([(item["id"], item["favorite"]) for item in found["messages"]], [(20, True), (10, True)])
        self.assertEqual(found["senders"]["2"]["7"]["name"], "佐倉 ひより")
        self.assertEqual([item["id"] for item in self.library.favorite_messages("nogizaka", 1)["messages"]], [10])
        self.assertEqual(self.library.favorite_messages("hinatazaka")["messages"], [])
        self.library.set_favorite("nogizaka", 1, 10, False)
        self.assertEqual([item["id"] for item in self.library.favorite_messages("nogizaka")["messages"]], [20])

    def test_this_day_in_earlier_years(self):
        archive = self.archive()
        self.save(archive, 1, "2024-05-25T15:00:00Z", text="midnight in Japan")
        self.save(archive, 2, "2025-05-26T10:00:00Z", text="a year ago")
        self.save(archive, 3, "2025-05-26T11:00:00Z", type="picture", media=".jpg")
        self.save(archive, 4, "2026-05-26T10:00:00Z", text="today")
        data = self.library.on_this_day("nogizaka", "2026-05-26")
        self.assertEqual(
            [(item["label"], [message["id"] for message in item["messages"]]) for item in data["moments"]],
            [("1 年前的今天", [2, 3]), ("2 年前的今天", [1])],
        )
        self.assertIn("1", data["senders"])
        best = self.library.on_this_day("nogizaka", "2026-05-26", limit=2)
        self.assertEqual(([item["id"] for item in best["messages"]], best["total"]), ([3, 1], 3))
        self.assertEqual(self.library.on_this_day("hinatazaka", "2026-05-26")["moments"], [])

    def test_a_year_in_review_shows_pictures_and_what_was_loved(self):
        archive = self.archive()
        for number in range(1, 13):
            self.save(archive, number, f"2025-{number:02}-15T03:00:00Z", type="picture", media=".jpg")
        self.save(archive, 13, "2024-12-31T14:59:00Z", type="picture", media=".jpg")
        self.library.set_favorite("nogizaka", 1, 5, True)
        review = self.library.review("nogizaka", 1, "2025")
        shown = [photo["id"] for photo in review["photos"]]
        self.assertEqual((review["total"], len(shown), review["favorites"]), (12, 9, 1))
        self.assertIn(5, shown)
        self.assertNotIn(13, shown)

    def test_footprint_of_a_member(self):
        archive = self.archive()
        self.save(archive, 1, "2024-05-25T15:00:00Z", text="はじめまして")
        self.save(archive, 2, "2025-05-26T10:00:00Z", text="とても とても長いメッセージ")
        self.save(self.archive(2), 3, "2025-05-26T10:00:00Z")
        one = self.library.footprint("nogizaka", 1)
        self.assertEqual((one["total"], one["first_message"]["id"], one["longest_message"]["id"]), (2, 1, 2))
        self.assertEqual(self.library.footprint("nogizaka", 1, "2024")["longest_message"]["id"], 1)
        everybody = self.library.footprint("nogizaka")
        self.assertEqual((everybody["total"], everybody["first_message"]), (3, None))
        self.assertEqual(self.library.footprint("nogizaka", 1, "1999")["total"], 0)

    def test_pinned_and_quiet_members(self):
        for group in (1, 2):
            self.save(self.archive(group), group, moment(hours=1))
        reader = self.library.reader
        reader.flag("pinned", "nogizaka:2", True)
        reader.flag("muted", "nogizaka:1", True)
        members = {item["group_id"]: (item["pinned"], item["muted"]) for item in self.library.overview({})["members"]}
        self.assertEqual(members, {1: (False, True), 2: (True, False)})
        now = datetime(2026, 5, 26, 12, 0)
        self.assertFalse(reader.may_notify("nogizaka:1", now))
        self.assertTrue(reader.may_notify("nogizaka:2", now))
        reader.flag("muted", "nogizaka:1", False)
        self.assertTrue(reader.may_notify("nogizaka:1", now))

    def test_the_first_day_with_a_member_can_be_chosen(self):
        self.save(self.archive(1), 1, "2026-05-25T15:30:00Z")
        reader = self.library.reader

        def member():
            [found] = self.library.overview({})["members"]
            return found["first_day"], found["chosen_day"]

        self.assertEqual(member(), ("2026-05-26", ""), "the day in Japan")
        reader.set_beginning("nogizaka:1", "2020-02-29")
        reader.set_beginning("nogizaka:2", "2021-01-01")
        self.assertEqual(member(), ("2026-05-26", "2020-02-29"))
        for wrong in ("2010-01-01", "9999-01-01", "gestern", "2021-02-30"):
            with self.assertRaises(DownloadError):
                reader.set_beginning("nogizaka:1", wrong)
        reader.set_beginning("nogizaka:1", "")
        self.assertEqual(reader.beginnings, {"nogizaka:2": "2021-01-01"})

    def test_quiet_hours_may_cross_midnight(self):
        reader = self.library.reader

        def quiet(start, end, enabled=True):
            reader.set_quiet_hours({"enabled": enabled, "from": start, "until": end})
            return [
                hour for hour in range(24)
                if not reader.may_notify("nogizaka:1", datetime(2026, 5, 26, hour, 0))
            ]

        self.assertEqual(quiet("22:30", "07:00"), [0, 1, 2, 3, 4, 5, 6, 23])
        self.assertEqual(quiet("09:00", "12:00"), [9, 10, 11])
        self.assertEqual(quiet("09:00", "09:00"), [])
        self.assertEqual(quiet("22:30", "07:00", enabled=False), [])
        with self.assertRaisesRegex(DownloadError, "勿扰时间无效"):
            reader.set_quiet_hours({"from": "25:00"})
        self.assertEqual(reader.quiet_hours["from"], "22:30")

    def test_unread_counts_recent_messages_until_opened(self):
        archive = self.archive()
        self.save(archive, 1, moment(days=90))
        self.save(archive, 2, moment(hours=2))
        self.save(archive, 3, moment(hours=1))
        member = self.library.overview({})["members"][0]
        self.assertEqual((member["count"], member["unread"], member["latest"]["id"]), (3, 2, 3))
        self.assertEqual(member["first_unread"], 2)
        self.library.mark_read("nogizaka", 1)
        member = self.library.overview({})["members"][0]
        self.assertEqual((member["unread"], member["first_unread"]), (0, 0))
        self.save(archive, 4, moment(minutes=1))
        os.utime(archive.metadata_dir, (2_000_000_000, 2_000_000_000))
        self.assertEqual(self.library.overview({})["members"][0]["unread"], 1)

    def test_subscribed_members_appear_before_their_first_message(self):
        self.archive(1)
        groups = [
            {"id": 1, "name": "佐倉 ひより", "subscription": {"state": "active"}},
            {"id": 2, "name": "藤代 みお", "subscription": {"state": "active"}},
            {"id": 3, "name": "水野 ことは", "subscription": None},
        ]
        overview = self.library.overview({"nogizaka": groups, "hinatazaka": []})
        self.assertEqual([item["group_id"] for item in overview["members"]], [1, 2])
        self.assertEqual(overview["connected"], ["nogizaka"])

    def test_messages_that_were_taken_back_are_not_shown_as_empty_ones(self):
        archive = self.archive()
        self.save(archive, 1, "2026-05-01T00:00:00Z")
        self.save(archive, 2, "2026-05-02T00:00:00Z", text="", state="canceled")
        self.save(archive, 3, "2026-05-03T00:00:00Z", text="", type="picture", media=".jpg")
        self.assertEqual(self.ids(service_id="nogizaka", group_id=1), [1, 3])
        self.assertEqual(self.library.extent("nogizaka", 1, "2026-05-02"), {"count": 1, "oldest": "2026-05-03"})

    def test_translation_is_kept_in_the_archive(self):
        archive = self.archive()
        self.save(archive, 1, moment(hours=1), text="おはよう")
        translated = self.library.translate("nogizaka", 1, 1, lambda text: f"译：{text}")
        self.assertEqual(translated, "译：おはよう")
        self.save(archive, 1, moment(hours=1), text="おはよう")  # the site sends it again
        saved = json.loads((archive.metadata_dir / "1.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["translation_zh"], "译：おはよう")
        self.save(archive, 1, moment(hours=1), text="こんばんは")  # edited, so outdated
        saved = json.loads((archive.metadata_dir / "1.json").read_text(encoding="utf-8"))
        self.assertNotIn("translation_zh", saved)

    def test_old_translations_are_shown_in_good_words(self):
        self.save(self.archive(), 1, moment(hours=1), text="アイドル", translation_zh="我是爱豆")
        self.assertEqual(self.library.find("nogizaka", 1, 1)[1]["translation_zh"], "我是偶像")
        self.assertEqual(self.library.messages(service_id="nogizaka", group_id=1, text="偶像")["messages"][0]["translation_zh"], "我是偶像")

    def test_a_corrected_translation_is_kept_wherever_the_message_is(self):
        archive = self.archive()
        self.save(archive, 1, moment(hours=1), text="おはよう")
        History(archive.root).add([
            {"id": 2, "type": "text", "text": "おやすみ", "published_at": "2024-05-01T00:00:00Z", "updated_at": "2024-05-01T00:00:00Z"}
        ])
        for number in (1, 2):
            self.library.translate("nogizaka", 1, number, lambda text: "机器写的")
            self.library.keep_translation("nogizaka", 1, number, "自己写的")
            _, message = self.library.find("nogizaka", 1, number)
            self.assertEqual(message["translation_zh"], "自己写的")
        with self.assertRaises(DownloadError):
            self.library.keep_translation("nogizaka", 1, 3, "没有这条")

    def test_two_changes_within_one_tick_of_the_clock(self):
        """Windows gives both the same time; the second one counts all the same."""
        archive = self.archive()
        self.save(archive, 1, moment(hours=1), text="おはよう")
        History(archive.root).add([
            {"id": 2, "type": "text", "text": "おやすみ", "published_at": "2024-05-01T00:00:00Z", "updated_at": "2024-05-01T00:00:00Z"}
        ])
        files = {1: archive.metadata_dir / "1.json", 2: next((archive.root / "history").iterdir())}
        for number, path in files.items():
            self.library.keep_translation("nogizaka", 1, number, "以前写的")
            tick = path.stat().st_mtime_ns
            for text in ("机器写的", "自己写的"):
                self.library.keep_translation("nogizaka", 1, number, text)
                os.utime(path, ns=(tick, tick))
                self.assertEqual(self.library.find("nogizaka", 1, number)[1]["translation_zh"], text)

    def test_what_has_not_changed_is_read_once(self):
        archive = self.archive()
        self.save(archive, 1, moment(hours=1))
        for path in (archive.metadata_dir / "1.json", archive.metadata_dir):
            os.utime(path, (1_700_000_000, 1_700_000_000))
        self.library.find("nogizaka", 1, 1)
        self.save(archive, 2, moment(hours=1))
        with patch("library.load_json", side_effect=library.load_json) as read:
            self.library.find("nogizaka", 1, 2)
        self.assertEqual([Path(call.args[0]).name for call in read.call_args_list if "metadata" in str(call.args[0])], ["2.json"])

    def test_profile_pictures_outlive_their_signed_address(self):
        archive = self.archive()
        path = self.library.avatar("nogizaka", 1)
        archive.save_group_info({"id": 1, "name": "x", "thumbnail": "https://x.test/a.jpg?sig=2"}, [])
        self.assertEqual(self.library.avatar("nogizaka", 1), path)
        self.assertEqual(len(self.downloaded), 1)
        archive.save_group_info({"id": 1, "name": "x", "thumbnail": "https://x.test/gone.jpg"}, [])
        self.assertEqual(self.library.avatar("nogizaka", 1), path)


class LaterTests(LibraryCase):
    def member(self):
        return self.library.overview({})["members"][0]

    def test_a_message_marked_for_later_stays_unread(self):
        archive = self.archive()
        for number, ago in ((11, 5), (12, 4), (13, 3)):
            self.save(archive, number, moment(hours=ago))
        self.library.mark_read("nogizaka", 1)
        self.library.set_later("nogizaka", 1, 12, True)
        found = self.member()
        self.assertEqual([found[name] for name in ("unread", "later", "first_unread", "first_later")], [1, 1, 12, 12])
        self.assertEqual([item["later"] for item in self.library.messages(service_id="nogizaka", group_id=1)["messages"]], [False, True, False])

        # New ones are counted once, and reading them leaves the mark alone.
        self.save(archive, 14, moment(minutes=5))
        self.save(archive, 15, moment(minutes=4))
        self.library.set_later("nogizaka", 1, 15, True)
        found = self.member()
        self.assertEqual([found[name] for name in ("unread", "later", "first_unread")], [3, 2, 12])
        self.library.mark_read("nogizaka", 1)
        self.assertEqual([self.member()[name] for name in ("unread", "later")], [2, 2])

        self.library.set_later("nogizaka", 1, 15, False)
        self.assertEqual(self.member()["unread"], 1)
        self.library.mark_read("nogizaka", 1, everything=True)
        self.assertEqual([self.member()[name] for name in ("unread", "later", "first_unread")], [0, 0, 0])

    def test_only_messages_that_are_here(self):
        self.save(self.archive(), 11, moment(hours=5))
        with self.assertRaises(DownloadError):
            self.library.set_later("nogizaka", 1, 99, True)


class BackdropTests(LibraryCase):
    def picture(self, colour="white"):
        data = io.BytesIO()
        Image.new("RGB", (30, 20), colour).save(data, "JPEG")
        return "data:image/jpeg;base64," + base64.b64encode(data.getvalue()).decode()

    def kept(self):
        return sorted(path.stem for path in (self.root / "backdrops").iterdir())

    def test_one_for_a_member_and_one_for_everybody(self):
        backdrops = self.library.backdrops
        self.assertIsNone(backdrops.of("nogizaka:1"))
        backdrops.choose("nogizaka:1", {"picture": self.picture(), "veil": 400, "bubbles": 5, "light": "x"})
        own = backdrops.of("nogizaka:1")
        self.assertEqual([own[name] for name in ("veil", "bubbles", "place", "light", "everybody")], [90, 40, 35, 50, False])
        self.assertTrue(backdrops.picture(own["picture"]).is_file())
        self.assertIsNone(backdrops.of("nogizaka:2"))

        backdrops.choose("nogizaka:2", {"picture": self.picture("black")}, everybody=True)
        self.assertTrue(backdrops.of("hinatazaka:9")["everybody"])
        self.assertEqual(backdrops.of("nogizaka:1"), own)
        self.assertEqual(len(self.kept()), 2)

        # Changed without choosing the picture again.
        backdrops.choose("nogizaka:1", own | {"veil": 60})
        self.assertEqual(backdrops.of("nogizaka:1"), own | {"veil": 60})

        # None for this member although there is one for everybody.
        backdrops.choose("nogizaka:1", {})
        self.assertIsNone(backdrops.of("nogizaka:1"))
        self.assertEqual(self.kept(), [backdrops.of("nogizaka:2")["picture"]])
        backdrops.choose("nogizaka:2", {}, everybody=True)
        self.assertIsNone(backdrops.of("hinatazaka:9"))
        self.assertEqual(self.kept(), [])

    def test_nothing_strange_is_kept(self):
        for picture in ("data:image/jpeg;base64,AAAA", "../reader", "0" * 20):
            with self.subTest(picture=picture), self.assertRaises(DownloadError):
                self.library.backdrops.choose("nogizaka:1", {"picture": picture})
        self.assertIsNone(self.library.backdrops.of("nogizaka:1"))


class LibraryEndpointTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.session = server.SessionState()
        for target, value in (
            ("SESSION", self.session),
            ("LIBRARY", self.library),
            ("DOWNLOAD_ROOT", self.root),
        ):
            patcher = patch.object(server, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def request(self, path, data=None, headers=None):
        request = Request(
            f"http://127.0.0.1:{self.httpd.server_port}{path}",
            data=None if data is None else json.dumps(data).encode("utf-8"),
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        with urlopen(request, timeout=5) as response:
            return response, response.read()

    def json(self, path, data=None):
        return json.loads(self.request(path, data)[1])

    def test_program_files_are_served_with_their_own_type(self):
        for path, kind in (
            ("/", "text/html"),
            ("/ui/app.css", "text/css"),
            ("/ui/app.js", "text/javascript"),
        ):
            with patch.object(server.mimetypes, "guess_type", return_value=("text/plain", None)):
                response, _ = self.request(path)
            self.assertEqual(response.headers.get_content_type(), kind)

    def test_a_voice_is_written_down_translated_and_found(self):
        archive = self.archive()
        self.save(archive, 1, moment(hours=1), type="voice", media=".m4a")
        self.save(archive, 2, moment(hours=2), type="voice", media=".m4a")
        lines = [{"start": 0.1, "end": 0.9, "text": "お弁当を食べました"}, {"start": 1.2, "end": 2.0, "text": "またね"}]

        def listen(sound, message=1):
            path = f"/api/library/listen?service=nogizaka&group=1&message={message}"
            request = Request(f"http://127.0.0.1:{self.httpd.server_port}{path}", sound, {"Content-Type": "audio/wav"})
            with urlopen(request, timeout=5) as response:
                return json.loads(response.read())["spoken"]

        with patch.object(server, "SPEECH", Mock(listen=Mock(return_value=lines))):
            self.assertEqual(listen(b"sound"), lines)
            with self.assertRaises(HTTPError) as unknown:
                listen(b"sound", message=99)
            unknown.exception.close()
        with patch.object(server, "SPEECH", Mock(listen=Mock(return_value=[]))):
            with self.assertRaises(HTTPError) as silent:
                listen(b"sound", message=2)
            self.assertIn("没有听到", json.loads(silent.exception.read())["error"])
        about = {"service_id": "nogizaka", "group_id": 1, "message_id": 1}
        translator = Mock(translate_lines=lambda texts: [f"译{len(text)}" for text in texts])
        with patch.object(server, "message_translator", return_value=translator):
            translated = self.json("/api/library/subtitles", about | {"action": "translate"})["spoken"]
        self.assertEqual([line["zh"] for line in translated], ["译9", "译3"])
        for text in ("%E5%BC%81%E5%BD%93", "%E8%AF%919"):
            found = self.json(f"/api/library/messages?service=nogizaka&q={text}")["messages"]
            self.assertEqual([(item["id"], item["spoken"]) for item in found], [(1, translated)])
        fresh = MessageLibrary(self.root, self.root / "x.json", self.fetch)
        self.assertEqual(fresh.messages(service_id="nogizaka", group_id=1)["messages"][-1]["spoken"], translated)
        self.assertEqual(self.json("/api/library/subtitles", about | {"action": "remove"})["spoken"], [])
        self.assertEqual(self.json("/api/library/messages?service=nogizaka")["messages"][-1]["spoken"], [])

    def test_the_recognition_is_fetched_only_when_asked(self):
        kit = Mock(status=Mock(return_value={"state": "loading"}))
        with patch.object(server, "SPEECH", kit):
            self.assertEqual(self.json("/api/speech"), {"state": "loading"})
            kit.install.assert_not_called()
            self.json("/api/speech", {"action": "install"})
            kit.install.assert_called_once_with()
            with self.assertRaises(HTTPError) as wrong:
                self.json("/api/speech", {"action": "status"})
            wrong.exception.close()

    def test_videos_can_be_read_in_parts(self):
        archive = self.archive()
        self.save(archive, 1, moment(hours=1), type="video", media=".mp4")
        path = "/archive/nogizaka/group-1/media/1_file.mp4"
        self.assertEqual(self.request(path)[1], b"media")
        for wanted, body, described in (
            ("bytes=1-2", b"ed", "bytes 1-2/5"),
            ("bytes=3-", b"ia", "bytes 3-4/5"),
            ("bytes=-2", b"ia", "bytes 3-4/5"),
        ):
            response, content = self.request(path, headers={"Range": wanted})
            self.assertEqual((response.status, content), (206, body))
            self.assertEqual(response.headers["Content-Range"], described)
        with self.assertRaises(HTTPError) as caught:
            self.request(path, headers={"Range": "bytes=9-"})
        self.assertEqual(caught.exception.code, 416)

    def test_reading_and_notification_switch(self):
        archive = self.archive()
        self.save(archive, 1, moment(hours=1), text="おはよう")
        page = self.json("/api/library/messages?service=nogizaka&group=1&q=%E3%81%8A")
        self.assertEqual(page["messages"][0]["text"], "おはよう")
        self.assertEqual(page["members"]["7"]["name"], "佐倉 ひより")
        self.json("/api/library/read", {"service_id": "nogizaka", "group_id": 1})
        self.json("/api/library/notifications", {"enabled": False})
        overview = self.json("/api/library")
        self.assertEqual(overview["members"][0]["unread"], 0)
        self.assertFalse(overview["notifications"])

    def test_reminders_can_be_changed_one_by_one(self):
        self.save(self.archive(), 1, moment(hours=1))
        quiet = {"enabled": True, "from": "22:00", "until": "07:30"}
        self.json("/api/library/notifications", {"quiet_hours": quiet})
        self.json("/api/library/member", {"service_id": "nogizaka", "group_id": 1, "pinned": True})
        overview = self.json("/api/library")
        self.assertEqual((overview["quiet_hours"], overview["notifications"]), (quiet, True))
        self.assertEqual([overview["members"][0][name] for name in ("pinned", "muted")], [True, False])
        with self.assertRaises(HTTPError) as caught:
            self.json("/api/library/notifications", {"quiet_hours": {"from": "soon"}})
        self.assertEqual(caught.exception.code, 400)

    def test_memories_through_the_service(self):
        self.save(self.archive(), 1, "2025-05-26T10:00:00Z", text="あの日")
        body = {"service_id": "nogizaka", "group_id": 1, "message_id": 1, "favorite": True}
        self.assertEqual(self.json("/api/library/favorite", body), {"favorite": True, "keeping": False})
        self.assertEqual(self.json("/api/library/favorites?service=nogizaka")["messages"][0]["text"], "あの日")
        past = self.json("/api/library/on-this-day?service=nogizaka&day=2026-05-26")
        self.assertEqual(past["moments"][0]["day"], "2025-05-26")
        self.assertEqual(self.json("/api/library/footprint?service=nogizaka&group=1")["total"], 1)
        year = self.json("/api/library/footprint?service=nogizaka&group=1")["years"][0]
        review = self.json(f"/api/library/review?service=nogizaka&group=1&year={year}")
        self.assertEqual((review["year"], review["total"]), (year, 1))
        self.assertEqual(review["latest_at_night"]["id"], self.json("/api/library/messages?service=nogizaka&group=1")["messages"][0]["id"])
        empty = self.json("/api/library/review?service=nogizaka&group=1&year=1999")
        self.assertEqual((empty["total"], empty["photos"], empty["latest_at_night"]), (0, [], None))
        self.json("/api/library/favorite", body | {"favorite": False})
        self.assertEqual(self.json("/api/library/favorites?service=nogizaka")["messages"], [])
        for path in ("on-this-day?service=nogizaka&day=x", "favorites?service=x", "footprint?service=x"):
            with self.assertRaises(HTTPError) as caught:
                self.json(f"/api/library/{path}")
            self.assertEqual(caught.exception.code, 400, path)

    def test_a_known_member_can_be_found_by_the_latin_name(self):
        self.save(self.archive(name="川﨑 桜"), 1, moment(hours=1))
        self.save(self.archive(2, name="佐倉 ひより"), 2, moment(hours=1))
        members = self.json("/api/library")["members"]
        self.assertEqual(sorted(item["roman"] for item in members), ["", "Kawasaki Sakura"])
        self.assertEqual(server.QQ_ANSWERS.answer("x", "最新 川崎")[0]["kind"], "text")

    def test_both_accounts_stay_available(self):
        self.session.connect("n", [], "nogizaka")
        self.session.connect("h", [], "hinatazaka", background=True)
        self.assertEqual(self.session.status()["service_id"], "nogizaka")
        status = self.json("/api/session/select", {"service_id": "hinatazaka"})
        self.assertTrue(status["selected"])
        self.assertEqual(self.session.snapshot()[0], "h")
        self.assertEqual(self.session.account("nogizaka")[0], "n")

    def test_selecting_a_site_without_account_keeps_the_active_one(self):
        self.session.connect("n", [], "nogizaka")
        with patch.object(server, "connect_saved_account", return_value=False):
            status = self.json("/api/session/select", {"service_id": "hinatazaka"})
        self.assertFalse(status["selected"])
        self.assertEqual(self.session.snapshot()[1], "nogizaka")

    def test_the_past_is_fetched_in_the_background(self):
        query = {"service_id": "nogizaka", "group_id": 1, "first": "2026-04-01", "photo": "small"}
        with patch.object(server.ORGANIZER, "order_history", return_value={"job": None}) as order:
            self.json("/api/library/history", query)
        order.assert_called_once_with({
            "service_id": "nogizaka", "group_id": 1, "first": "2026-04-01", "last": "9999",
            "ids": [], "photo": "small", "audio": False, "video": False,
        })

    def test_marking_for_later_and_a_backdrop(self):
        self.save(self.archive(), 11, moment(hours=5))
        place = {"service_id": "nogizaka", "group_id": 1}
        self.json("/api/library/later", {**place, "message_id": 11, "later": True})
        data = io.BytesIO()
        Image.new("RGB", (30, 20)).save(data, "JPEG")
        picture = "data:image/jpeg;base64," + base64.b64encode(data.getvalue()).decode()
        self.json("/api/library/backdrop", {**place, "picture": picture, "veil": 10})
        [member] = self.json("/api/library")["members"]
        self.assertEqual((member["later"], member["backdrop"]["veil"]), (1, 10))
        response, body = self.request(f"/api/library/backdrop?id={member['backdrop']['picture']}")
        self.assertEqual((response.headers["Content-Type"], body), ("image/jpeg", data.getvalue()))
        self.json("/api/library/read", {**place, "everything": True})
        self.assertEqual(self.json("/api/library")["members"][0]["later"], 0)


class ReceivingSwitchTests(unittest.TestCase):
    def test_messages_are_only_archived_until_more_is_configured(self):
        saved = {}
        with (
            patch.object(server, "load_local_config", return_value={}),
            patch.object(server, "write_local_config", side_effect=saved.update),
            patch.object(server, "configured_telegram_chat_ids", return_value=[]),
            patch.object(server, "get_background_watcher") as watcher,
        ):
            server.set_message_receiving(True)
        watcher.return_value.trigger.assert_called_once()
        self.assertTrue(saved["watch"]["enabled"])
        self.assertFalse(saved["watch"]["send_telegram"])
        self.assertFalse(saved["watch"]["translation"]["enabled"])

    def test_existing_settings_survive_switching_off_and_on(self):
        config = {
            "watch": {
                "enabled": True,
                "send_telegram": True,
                "translation": {"enabled": True, "require_translation": True, "api_key": "dpapi:x"},
            }
        }
        expected = json.loads(json.dumps(config))
        with (
            patch.object(server, "load_local_config", return_value=config),
            patch.object(server, "write_local_config"),
            patch.object(server, "configured_telegram_chat_ids", return_value=["1"]),
            patch.object(server, "get_background_watcher"),
        ):
            server.set_message_receiving(False)
            self.assertFalse(config["watch"]["enabled"])
            server.set_message_receiving(True)
        self.assertEqual(config, expected)


if __name__ == "__main__":
    unittest.main()
