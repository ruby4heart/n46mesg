import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import server
from blog_rss import member_look
from library import MessageLibrary, blog_entry_detail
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

    def test_unread_counts_recent_messages_until_opened(self):
        archive = self.archive()
        self.save(archive, 1, moment(days=90))
        self.save(archive, 2, moment(hours=2))
        self.save(archive, 3, moment(hours=1))
        member = self.library.overview({})["members"][0]
        self.assertEqual((member["count"], member["unread"], member["latest"]["id"]), (3, 2, 3))
        self.library.mark_read("nogizaka", 1)
        self.assertEqual(self.library.overview({})["members"][0]["unread"], 0)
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

    def test_profile_pictures_outlive_their_signed_address(self):
        archive = self.archive()
        path = self.library.avatar("nogizaka", 1)
        archive.save_group_info({"id": 1, "name": "x", "thumbnail": "https://x.test/a.jpg?sig=2"}, [])
        self.assertEqual(self.library.avatar("nogizaka", 1), path)
        self.assertEqual(len(self.downloaded), 1)
        archive.save_group_info({"id": 1, "name": "x", "thumbnail": "https://x.test/gone.jpg"}, [])
        self.assertEqual(self.library.avatar("nogizaka", 1), path)

    def test_blog_entry_stays_inside_the_archive(self):
        directory = self.root / "blog" / "2026-05-01" / "x" / "1"
        (directory / "media").mkdir(parents=True)
        (directory / "media" / "01.jpg").write_bytes(b"x")
        (directory / "entry.json").write_text(
            json.dumps({"contentTextMarked": "a[IMAGE_1]b"}), encoding="utf-8"
        )
        blog = self.root / "blog"
        detail = blog_entry_detail({"archive_directory": str(directory)}, blog)
        self.assertEqual(detail["body"], "a[IMAGE_1]b")
        self.assertEqual(detail["images"], {"1": "/blog-archive/2026-05-01/x/1/media/01.jpg"})
        self.assertEqual(member_look("小川 彩"), {"roman": "Ogawa Aya", "colors": ["#b447c8", "#ffffff"]})
        self.assertEqual(member_look("矢田 萌華")["colors"], ["#7f2aa5", "#7f2aa5"])
        outside = blog_entry_detail({"archive_directory": str(self.root)}, blog)
        self.assertEqual((outside["body"], outside["images"]), ("", {}))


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

    def test_history_continues_where_the_page_ended(self):
        group = {"id": 1, "organization_id": 1, "name": "佐倉 ひより", "state": "open"}
        self.session.connect("n", [group], "nogizaka")
        result = {
            "messages": [{"updated_at": "2026-05-02T00:00:00Z"}, {"updated_at": "2026-05-01T00:00:00Z"}],
            "media_failures": [],
            "truncated": True,
        }
        query = {"service_id": "nogizaka", "group_id": 1, "updated_from": "2026-04-01T00:00:00Z"}
        with patch.object(server, "fetch_messages", return_value=result):
            page = self.json("/api/library/history", query)
            self.assertEqual(page["count"], 2)
            self.assertEqual(page["next_from"], "2026-05-02T00:00:00.000001Z")
            result["truncated"] = False
            self.assertEqual(self.json("/api/library/history", query)["next_from"], "")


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
