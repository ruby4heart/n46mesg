import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

import tray


class FakeIcon:
    def __init__(self, *args):
        self.events, self.notices = [], []

    def _on_notify(self, wparam, lparam):
        self.events.append(lparam)

    def _notify(self, message, title=None):
        self.notices.append((title, message))


class TrayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.picture = Path(folder.name) / "face.jpg"
        Image.new("RGB", (300, 200), (200, 40, 90)).save(self.picture)
        self.clicked = threading.Event()

    def test_only_a_click_on_the_notification_is_told(self):
        icon = tray.tray_class(SimpleNamespace(Icon=FakeIcon), self.clicked.set)()
        icon._on_notify(0, 0x0202)
        self.assertEqual((icon.events, self.clicked.is_set()), ([0x0202], False))
        icon._on_notify(0, tray.NOTICE_CLICKED)
        self.assertEqual((icon.events, self.clicked.is_set()), ([0x0202], True))

    def test_a_notification_does_not_depend_on_its_picture(self):
        icon = tray.tray_class(SimpleNamespace(Icon=FakeIcon), self.clicked.set)()
        icon._notify("a", "b")
        icon.face = self.picture.with_name("missing.jpg")
        with patch("builtins.print") as printed, patch.dict("sys.modules", {"pystray._util": SimpleNamespace(win32=None)}):
            icon._notify("c", "d")
        printed.assert_called_once()
        self.assertEqual(icon.notices, [("b", "a"), ("d", "c")])

    def test_a_face_is_round(self):
        target = self.picture.with_name("face.ico")
        tray.face_icon(self.picture, target)
        with Image.open(target) as icon:
            self.assertEqual(icon.info["sizes"], {(edge, edge) for edge in tray.FACE_SIZES})
            face = icon.convert("RGBA")
        self.assertEqual((face.getpixel((0, 0))[3], face.getpixel((32, 32))[3]), (0, 255))

    @unittest.skipUnless(os.name == "nt", "needs the Windows taskbar")
    def test_windows_shows_it_and_reports_the_click(self):
        import pystray
        from pystray._util import win32

        icon = tray.tray_class(pystray, self.clicked.set)("test", Image.open(self.picture), "test")
        ready, problems = threading.Event(), []

        def show(icon):
            try:
                icon.visible = True
                icon.face = self.picture
                icon.notify("早上好", "佐倉 ひより")
            except Exception as exc:
                problems.append(exc)
            ready.set()

        thread = threading.Thread(target=lambda: icon.run(show), daemon=True)
        thread.start()
        self.addCleanup(icon.stop)
        self.assertTrue(ready.wait(20))
        self.assertEqual(problems, [])
        self.assertTrue(icon._face_handle)
        win32.PostMessage(icon._hwnd, win32.WM_NOTIFY, 0, tray.NOTICE_CLICKED)
        self.assertTrue(self.clicked.wait(5))


if __name__ == "__main__":
    unittest.main()
