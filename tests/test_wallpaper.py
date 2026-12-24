import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import wallpaper
from nogizaka_downloader import DownloadError


def photo(size, top="red", rest="blue"):
    image = Image.new("RGB", size, rest)
    image.paste(top, (0, 0, size[0], size[1] // 2))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


class ComposeTests(unittest.TestCase):
    def compose(self, size, screen=(1920, 1080)):
        result = Image.open(io.BytesIO(wallpaper.compose(photo(size), screen)))
        self.assertEqual((result.size, result.format), (screen, "JPEG"))
        return result

    def test_a_wide_photo_fills_the_screen(self):
        result = self.compose((1600, 1200))
        for corner in ((3, 3), (1916, 3)):
            self.assertGreater(result.getpixel(corner)[0], 240)
        self.assertGreater(result.getpixel((960, 1076))[2], 240)

    def test_an_upright_photo_is_shown_whole(self):
        result = self.compose((900, 1200))
        self.assertGreater(result.getpixel((960, 4))[0], 240)
        self.assertGreater(result.getpixel((960, 1076))[2], 240)
        # The rest is a darker, soft enlargement of the photo itself.
        side = result.getpixel((60, 60))
        self.assertTrue(100 < side[0] < 220 and side[2] < 60, side)

    def test_an_upright_screen(self):
        result = self.compose((900, 1200), (1080, 1920))
        self.assertGreater(result.getpixel((3, 100))[0], 240)
        self.assertGreater(result.getpixel((1076, 1900))[2], 240)


class WallpaperTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name) / "wallpaper"
        self.own = Path(directory.name) / "holiday.jpg"
        self.own.write_bytes(b"own picture")
        self.desktop = {"path": str(self.own), "WallpaperStyle": "6", "TileWallpaper": "0"}

    def pretend(self):
        def change(path, style):
            self.desktop = {"path": path, **{name: style[name] for name in wallpaper.FILL}}

        for name, value in (
            ("SUPPORTED", True), ("screen_size", lambda: (640, 360)),
            ("_read_desktop", lambda: dict(self.desktop)), ("_change_desktop", change),
        ):
            patcher = patch.object(wallpaper, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        return wallpaper.Wallpaper(self.directory)

    def test_the_way_back_leads_to_the_users_own_picture(self):
        before = dict(self.desktop)
        paper = self.pretend()
        self.assertEqual(paper.status(), {"supported": True, "can_restore": False, "screen": (640, 360)})
        first = paper.show(photo((400, 300)))
        path = self.desktop["path"]
        self.assertTrue(first["can_restore"] and Path(path).is_file())
        paper.show(photo((300, 400)))
        self.assertNotEqual(self.desktop["path"], path)  # Windows ignores the same name
        self.assertEqual(len(list(self.directory.glob("*.jpg"))), 1)
        self.assertFalse(paper.restore()["can_restore"])
        self.assertEqual(self.desktop, before)
        self.assertEqual(list(self.directory.glob("*.jpg")), [])

    def test_a_plain_colour_comes_back(self):
        self.desktop["path"] = ""
        paper = self.pretend()
        paper.show(photo((400, 300)))
        paper.restore()
        self.assertEqual(self.desktop["path"], "")

    def test_a_picture_that_is_gone_is_not_put_back(self):
        paper = self.pretend()
        with self.assertRaisesRegex(DownloadError, "没有可以换回"):
            paper.restore()
        paper.show(photo((400, 300)))
        self.own.unlink()
        with self.assertRaisesRegex(DownloadError, "已经不在了"):
            paper.restore()
        self.assertTrue(Path(self.desktop["path"]).is_file())

    def test_other_systems_say_so(self):
        with patch.object(wallpaper, "SUPPORTED", False):
            paper = wallpaper.Wallpaper(self.directory)
            self.assertFalse(paper.status()["supported"])
            with self.assertRaisesRegex(DownloadError, "只有 Windows"):
                paper.show(b"")

    @unittest.skipUnless(
        os.name == "nt" and os.environ.get("CI"), "changes the desktop of the person at this computer"
    )
    def test_the_real_desktop(self):
        before = wallpaper._read_desktop()
        self.assertGreater(min(wallpaper.screen_size()), 300)
        paper = wallpaper.Wallpaper(self.directory)
        paper.show(photo((400, 300)))
        now = wallpaper._read_desktop()
        self.assertEqual((Path(now["path"]).parent, now["WallpaperStyle"]), (self.directory, "10"))
        paper.restore()
        self.assertEqual(wallpaper._read_desktop(), before)


if __name__ == "__main__":
    unittest.main()
