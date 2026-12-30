import ctypes
import io
import os
import struct
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import clipboard
from nogizaka_downloader import DownloadError


def photo(size=(60, 40), kind="JPEG"):
    buffer = io.BytesIO()
    Image.new("RGB", size, (200, 40, 90)).save(buffer, kind)
    return buffer.getvalue()


class ClipboardTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.board = clipboard.Clipboard(self.root / "clipboard")

    def copy(self, found, name):
        """What would be on the clipboard."""
        with patch.object(clipboard, "SUPPORTED", True), patch.object(clipboard, "_put") as put:
            self.name = self.board.copy(found, name)
        return put.call_args.args[0]

    def copied_file(self, formats):
        data = formats[clipboard.CF_HDROP]
        offset, _, _, _, wide = struct.unpack("<IiiII", data[:20])
        self.assertEqual((offset, wide), (20, 1))
        names = data[offset:].decode("utf-16-le")
        self.assertTrue(names.endswith("\0\0"))
        return Path(names.rstrip("\0"))

    def test_a_photo_is_there_as_a_file_and_as_a_picture(self):
        saved = self.root / "1_file.JPG"
        saved.write_bytes(photo())
        formats = self.copy(saved, "佐倉 ひより-2026-12-01-1")
        path = self.copied_file(formats)
        self.assertEqual((path.name, self.name), ("佐倉 ひより-2026-12-01-1.jpg",) * 2)
        self.assertEqual(path.read_bytes(), saved.read_bytes())
        header, width, height = struct.unpack("<Iii", formats[clipboard.CF_DIB][:12])
        self.assertEqual((header, width, height), (40, 60, 40))

    def test_what_was_only_looked_at_online_gets_a_file_too(self):
        path = self.copied_file(self.copy((photo(kind="PNG"), "image/png; charset=x"), "x"))
        self.assertEqual(path.name, "x.png")

    def test_a_video_is_only_a_file(self):
        film = self.root / "2_file.mp4"
        film.write_bytes(b"film")
        self.assertEqual(list(self.copy(film, "x")), [clipboard.CF_HDROP])
        self.assertTrue(film.exists())

    def test_a_broken_picture_can_still_be_copied_as_a_file(self):
        with patch("builtins.print"):
            self.assertEqual(list(self.copy((b"?", "image/jpeg"), "x")), [clipboard.CF_HDROP])

    def test_only_the_last_file_is_kept(self):
        for name in ("a", "b", "b"):
            path = self.copied_file(self.copy((photo(), "image/jpeg"), name))
        self.assertEqual(list((self.root / "clipboard").rglob("*.*")), [path])

    def test_two_at_once_do_not_take_the_file_from_each_other(self):
        found = []
        put = lambda formats: found.append(self.copied_file(formats).is_file())  # noqa: E731
        with patch.object(clipboard, "SUPPORTED", True), patch.object(clipboard, "_put", put):
            with ThreadPoolExecutor(8) as together:
                list(together.map(lambda number: self.board.copy((photo(), "image/jpeg"), str(number)), range(24)))
        self.assertEqual(found, [True] * 24)
        self.assertEqual(len(list((self.root / "clipboard").rglob("*.jpg"))), 1)

    def test_names_are_harmless(self):
        for wanted, expected in (
            ('a/b\\c:*?"<>|d', "a b c d"), ("..", "message"), ("", "message"), ("x" * 200, "x" * 80), ("名前. ", "名前"),
        ):
            self.assertEqual(clipboard.file_name(wanted, ".jpg"), expected + ".jpg")

    @unittest.skipIf(os.name == "nt", "for other systems")
    def test_other_systems_say_so(self):
        with self.assertRaisesRegex(DownloadError, "Windows"):
            self.board.copy((photo(), "image/jpeg"), "x")
        self.assertFalse((self.root / "clipboard").exists())

    @unittest.skipUnless(os.name == "nt", "needs the Windows clipboard")
    def test_windows_gives_back_what_was_copied(self):
        from PIL import ImageGrab

        self.board.copy((photo(), "image/jpeg"), "x")
        name = self.board.copy((photo(), "image/jpeg"), "佐倉 ひより")  # at once after another
        self.assertTrue(ctypes.WinDLL("user32").IsClipboardFormatAvailable(clipboard.CF_DIB))
        files = ImageGrab.grabclipboard()  # takes what comes first, which is the file
        self.assertEqual([Path(file).name for file in files], [name])
        self.assertTrue(Path(files[0]).is_file())
        with patch.object(clipboard, "file_list", return_value=b"x"), patch.object(clipboard, "CF_HDROP", 0x0200):
            self.board.copy((photo(), "image/jpeg"), "x")
        self.assertEqual(ImageGrab.grabclipboard().size, (60, 40))


if __name__ == "__main__":
    unittest.main()
