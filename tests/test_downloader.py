import argparse
import csv
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

import nogizaka_downloader as nd


class TimestampTests(unittest.TestCase):
    def test_parse_and_format_timestamp(self):
        parsed = nd.parse_timestamp("2026-06-13T06:30:30Z")
        self.assertEqual(parsed.tzinfo, timezone.utc)
        self.assertEqual(nd.format_timestamp(parsed), "2026-06-13T06:30:30Z")

    def test_next_timestamp(self):
        self.assertEqual(
            nd.next_timestamp("2026-06-13T06:30:30Z"),
            "2026-06-13T06:30:30.000001Z",
        )

    def test_bounded_integer(self):
        parser = nd.bounded_int(1, 200)
        self.assertEqual(parser("200"), 200)
        with self.assertRaises(argparse.ArgumentTypeError):
            parser("201")


class MediaTests(unittest.TestCase):
    def test_candidates_only_include_known_media_fields(self):
        message = {
            "file": "https://example.test/a.mp4?signature=x",
            "thumbnail": "https://example.test/a.jpg",
            "profile": "https://example.test/profile.jpg",
        }
        self.assertEqual(
            nd.media_candidates(message),
            [
                ("file", "https://example.test/a.mp4?signature=x"),
                ("thumbnail", "https://example.test/a.jpg"),
            ],
        )

    def test_extension_comes_from_url_path(self):
        self.assertEqual(
            nd.safe_extension("https://example.test/video.MP4?Expires=1"), ".mp4"
        )


class GroupTests(unittest.TestCase):
    def setUp(self):
        self.groups = [
            {
                "id": 56,
                "organization_id": 1,
                "state": "open",
                "name": "中西 アルノ",
                "priority": 10,
                "subscription": {"type": "paid", "state": "active"},
            },
            {
                "id": 46,
                "organization_id": 1,
                "state": "open",
                "name": "五百城 茉央",
                "priority": 20,
            },
            {
                "id": 71,
                "organization_id": 0,
                "state": "closed",
                "name": "",
                "priority": 0,
            },
        ]

    def test_resolve_name_ignores_spaces(self):
        selected = nd.resolve_group(self.groups, "中西アルノ")
        self.assertEqual(selected["id"], 56)

    def test_visible_groups_filters_and_sorts(self):
        visible = nd.visible_groups(self.groups)
        self.assertEqual([group["id"] for group in visible], [46, 56])

    def test_subscription_label(self):
        self.assertEqual(nd.subscription_label(self.groups[0]), "paid/active")
        self.assertEqual(nd.subscription_label(self.groups[1]), "-")


class ArchiveTests(unittest.TestCase):
    def test_archive_upserts_and_exports(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = nd.Archive(Path(directory), 56)
            archive.save_message(
                {
                    "id": 2,
                    "group_id": 56,
                    "member_id": 56,
                    "type": "text",
                    "text": "two",
                    "published_at": "2026-06-13T06:31:02Z",
                    "updated_at": "2026-06-13T06:31:02Z",
                }
            )
            archive.save_message(
                {
                    "id": 1,
                    "group_id": 56,
                    "member_id": 56,
                    "type": "text",
                    "text": "one",
                    "published_at": "2026-06-13T06:30:30Z",
                    "updated_at": "2026-06-13T06:30:30Z",
                }
            )
            self.assertEqual(archive.export(), 2)
            exported = json.loads(
                (Path(directory) / "messages.json").read_text(encoding="utf-8")
            )
            self.assertEqual([item["id"] for item in exported], [1, 2])

    def test_export_names_finished_downloads(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = nd.Archive(Path(directory), 56)
            for message_id in (1, 11):
                archive.save_message({"id": message_id, "group_id": 56, "text": ""})
            media = Path(directory) / "media"
            media.mkdir(exist_ok=True)
            for name in ("11_file.jpg", "11_file.jpg.part", "11_thumbnail.png", "1_file.mp4.part"):
                (media / name).write_bytes(b"x")
            archive.export()
            with (Path(directory) / "messages.csv").open(encoding="utf-8-sig", newline="") as file:
                rows = {row["id"]: row for row in csv.DictReader(file)}
        self.assertEqual(rows["11"]["file_local"], str(Path("media") / "11_file.jpg"))
        self.assertEqual(rows["11"]["thumbnail_local"], str(Path("media") / "11_thumbnail.png"))
        self.assertEqual(rows["1"]["file_local"], "")

    def test_unchanged_file_is_not_written_again(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            nd.atomic_write_json(path, {"名前": 1})
            os.utime(path, (1, 1))
            nd.atomic_write_json(path, {"名前": 1})
            self.assertEqual(path.stat().st_mtime, 1)
            nd.atomic_write_json(path, {"名前": 2})
            self.assertEqual(nd.load_json(path), {"名前": 2})
            self.assertGreater(path.stat().st_mtime, 1)

    def test_first_run_requires_start(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = nd.Archive(Path(directory), 56)
            with self.assertRaises(nd.DownloadError):
                archive.initial_cursor(None)
            start = datetime(2026, 1, 1, tzinfo=timezone.utc)
            self.assertEqual(archive.initial_cursor(start), "2026-01-01T00:00:00Z")

    def test_save_group_and_members(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = nd.Archive(root, 56)
            archive.save_group_info({"id": 56, "name": "中西 アルノ"}, [{"id": 56}])
            self.assertEqual(
                json.loads((root / "group.json").read_text(encoding="utf-8"))["id"],
                56,
            )
            self.assertEqual(
                json.loads((root / "members.json").read_text(encoding="utf-8"))[0][
                    "id"
                ],
                56,
            )


if __name__ == "__main__":
    unittest.main()
