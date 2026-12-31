"""ZIP files that are cut into pieces, and those somebody in QQ asks for."""

import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from answering import packing
from answering.basics import DownloadError
from answering.packing import BlogPacks, Stopped, Volumes, cut, gather, span_words, why_not_sent

MOMENT = (2026, 12, 24, 20, 0, 0)


def row(number, pictures=2, member="井上 和", day="2026-12-01"):
    return {"entry_id": f"b{number}", "member_name": member, "title": f"夜{number}", "pictures": pictures,
            "published_at": f"{day}T03:00:00Z", "day": day}


class FolderCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def names(self, path):
        with zipfile.ZipFile(path) as archive:
            self.assertIsNone(archive.testzip())
            return archive.namelist()


class VolumeTests(FolderCase):
    def test_one_file_if_everything_fits(self):
        volumes = Volumes(self.root / "new", "井上 和 博客照片 2026-12", 1000, 3)
        volumes.add("a.jpg", b"1" * 100, MOMENT)
        volumes.add("A.jpg", b"2" * 100, MOMENT)
        files = volumes.close()
        self.assertEqual([path.name for path in files], ["井上 和 博客照片 2026-12.zip"])
        self.assertEqual(self.names(files[0]), ["a.jpg", "A (2).jpg"])

    def test_none_is_larger_than_it_may_be(self):
        source = self.root / "all.zip"
        with zipfile.ZipFile(source, "w") as archive:
            for number in range(40):
                archive.writestr(zipfile.ZipInfo(f"2026-12/成员{number:02}_01.jpg", MOMENT), bytes([number]) * (900 + 40 * number))
        files = cut(source, self.root / "parts", "名字:2026", 10_000, 10)
        self.assertGreater(len(files), 5)
        self.assertEqual(files[1].name, f"名字 2026 第2份，共{len(files)}份.zip")
        self.assertLessEqual(max(path.stat().st_size for path in files), 10_000)
        self.assertEqual([name for path in files for name in self.names(path)], self.names(source))  # all of it, in its order
        with zipfile.ZipFile(files[0]) as archive:
            self.assertEqual(archive.infolist()[0].date_time, MOMENT)
        with self.assertRaisesRegex(DownloadError, "太大了，2 个"):
            cut(source, self.root / "few", "名字", 10_000, 2)

    def test_a_single_large_picture_is_not_lost(self):
        volumes = Volumes(self.root, "x", 500, 3)
        for size in (100, 2000, 100):
            volumes.add("a.jpg", b"1" * size, MOMENT)
        self.assertEqual(len(volumes.close()), 3)

    def test_periods(self):
        for days, words in ((("", ""), "全部"), (("2026-11-01", "2026-11-30"), "2026-11"), (("2024-02-01", "2024-02-29"), "2024-02"),
                            (("2026-11-01", "2026-11-29"), "2026-11-01 至 2026-11-29")):
            self.assertEqual(span_words(*days), words)

    def test_what_is_said_when_qq_takes_no_more(self):
        self.assertIn("额度已经用完", why_not_sent("QQ daily file upload quota has been reached (40093002)"))
        self.assertEqual(why_not_sent("timeout"), "timeout")


class GatherTests(unittest.TestCase):
    def test_what_fails_is_tried_once_more(self):
        tried, kept, counts = [], [], []

        def fetch(item):
            tried.append(item)
            if item == 3 or item == 2 and tried.count(2) == 1:
                raise OSError("gone")
            return item * 10

        missed = gather([1, 2, 3], fetch, lambda item, found: kept.append(found), lambda seconds: None, counts.append)
        self.assertEqual((missed, sorted(kept), sorted(tried)), ([3], [10, 20], [1, 2, 2, 3, 3]))
        self.assertIn(0, counts)

    def test_it_gives_up_if_nothing_works(self):
        tried = []

        def fetch(item):
            tried.append(item)
            raise DownloadError("no")

        with self.assertRaisesRegex(DownloadError, "现在读不到照片"):
            gather(list(range(200)), fetch, lambda *found: None, lambda seconds: None)
        self.assertLess(len(tried), 20)

    def test_a_full_disk_ends_it(self):
        def keep(item, found):
            raise DownloadError("写不进硬盘")

        with self.assertRaisesRegex(DownloadError, "写不进硬盘"):
            gather([1, 2, 3], lambda item: item, keep, lambda seconds: None)


class Articles:
    def __init__(self):
        self.missing, self.hold, self.asked = set(), None, 0

    def picture(self, entry_id, index, original):
        self.asked += 1
        if self.hold:
            self.hold.wait(10)
        if (entry_id, index) in self.missing:
            raise DownloadError("no")
        return b"picture" * 100, "image/jpeg; charset=binary"


class BlogPackTests(FolderCase):
    def setUp(self):
        super().setUp()
        self.articles, self.released = Articles(), 0
        self.packs = BlogPacks(self.root / "packs", lambda: self.articles, self.release)
        quick = patch.object(packing, "PATIENCE", 0)
        quick.start()
        self.addCleanup(quick.stop)

    def release(self):
        self.released += 1

    def order(self, *rows, note="", most=10**6, umo="a"):
        return self.packs.order(umo, "井上 和 博客照片 2026-12", most, lambda: (list(rows), note))

    def made(self, *rows, **more):
        pack = self.order(*rows, **more)
        self.assertTrue(pack.done.wait(10))
        return pack

    def folders(self):
        return sorted(path.name for path in self.packs.folder.iterdir())

    def test_everything_in_one_file(self):
        pack = self.made(row(1), row(2, day="2026-12-09"), row(3, pictures=0))
        self.assertEqual((pack.trouble, pack.articles, pack.pictures, pack.notes), ("", 2, 4, []))
        self.assertEqual(sorted(self.names(pack.files[0])), [
            "2026-12-01 夜1_01.jpg", "2026-12-01 夜1_02.jpg", "2026-12-09 夜2_01.jpg", "2026-12-09 夜2_02.jpg",
        ])
        self.assertEqual(self.released, 1)
        self.assertIs(self.packs.of("a", pack.number), pack)
        self.assertIsNone(self.packs.of("b", pack.number))  # somebody else's
        self.packs.forget(pack.number)
        self.assertEqual(self.folders(), [])

    def test_several_members_and_years_have_folders(self):
        pack = self.made(row(1, 1), row(2, 1, "五百城 茉央", "2025-03-02"))
        self.assertEqual(sorted(self.names(pack.files[0])), ["五百城 茉央/2025/2025-03-02 夜2_01.jpg", "井上 和/2026/2026-12-01 夜1_01.jpg"])

    def test_what_is_missing_is_told(self):
        self.articles.missing = {("b1", 1)}
        pack = self.made(row(1), note="官网没有查完")
        self.assertEqual((pack.pictures, pack.notes), (1, ["官网没有查完", "有 1 张没有取到"]))

    def test_nothing_or_far_too_much(self):
        self.assertEqual(self.made(note="官网现在读不到").trouble, "没有打包成：没有找到井上 和 博客照片 2026-12（官网现在读不到）。")
        self.assertIn("一共有 900 张照片，一次最多 800 张", self.made(row(1, 900)).trouble)
        self.assertEqual(self.articles.asked, 0)
        with patch.object(packing.shutil, "disk_usage", lambda path: type("Disk", (), {"free": 5})):
            self.assertIn("空间不到 1 GB", self.made(row(1)).trouble)
        self.assertIn("的文件也装不下", self.made(row(1, 20), most=1000).trouble)
        self.assertEqual(self.folders(), [])

    def test_one_at_a_time_and_it_can_be_stopped(self):
        self.articles.hold = threading.Event()
        pack = self.order(row(1, 30))
        with self.assertRaisesRegex(DownloadError, "正在打包另一份"):
            self.order(row(2), umo="b")
        self.assertFalse(self.packs.stop("b"))
        self.assertTrue(self.packs.stop("a"))
        self.articles.hold.set()
        self.assertTrue(pack.done.wait(10))
        self.assertIn("已经停下来了", pack.trouble)
        self.assertLess(self.articles.asked, 10)
        self.assertFalse(self.packs.stop("a"))
        self.assertEqual(self.folders(), [])
        self.assertEqual(self.made(row(2)).trouble, "")

    def test_what_is_left_from_before_goes_away(self):
        (self.packs.folder / "old").mkdir(parents=True)
        (self.packs.folder / "old" / "1.part").write_bytes(b"1")
        pack = self.made(row(1))
        self.assertEqual(self.folders(), [pack.number])

    def test_something_unexpected_does_not_leave_anybody_waiting(self):
        with patch("builtins.print"):
            pack = self.packs.order("a", "x", 1000, lambda: 1 / 0)
            self.assertTrue(pack.done.wait(10))
        self.assertEqual(pack.trouble, "没有打包成：ZeroDivisionError。")


if __name__ == "__main__":
    unittest.main()
