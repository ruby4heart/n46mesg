import ctypes
import os
import threading
import unittest
from ctypes import wintypes


@unittest.skipUnless(os.name == "nt", "the frame only exists on Windows")
class WindowFrameTests(unittest.TestCase):
    """Uses a real window, because WinForms and Windows both adjust its size."""

    def setUp(self):
        import clr

        clr.AddReference("System.Windows.Forms")
        clr.AddReference("System.Drawing")
        import System.Windows.Forms as WinForms
        from System.Drawing import Size
        from System.Threading import ApartmentState, Thread, ThreadStart

        from window_frame import remove_title_bar

        self.user32 = ctypes.WinDLL("user32")
        shown = threading.Event()

        def show():
            form = WinForms.Form()
            form.Size = Size(900, 600)
            self.frame = remove_title_bar(form)
            form.Shown += lambda sender, event: shown.set()
            WinForms.Application.Run(form)

        self.thread = Thread(ThreadStart(show))
        self.thread.SetApartmentState(ApartmentState.STA)
        self.thread.Start()
        self.assertTrue(shown.wait(20))
        self.handle = wintypes.HWND(self.frame.handle)

    def tearDown(self):
        self.frame.close()
        self.assertTrue(self.thread.Join(5000))

    def measure(self):
        """Window size, and the distance of the page from the window's top edge."""
        window, origin = wintypes.RECT(), wintypes.POINT()
        self.user32.GetWindowRect(self.handle, ctypes.byref(window))
        self.user32.ClientToScreen(self.handle, ctypes.byref(origin))
        return window.right - window.left, window.bottom - window.top, origin.y - window.top

    def wait(self, condition):
        done = threading.Event()
        for _ in range(100):
            if condition():
                done.wait(0.2)  # let the messages that follow arrive
                return
            done.wait(0.05)
        self.fail("the window did not change")

    def test_page_reaches_the_top_and_the_size_survives_every_state(self):
        self.assertEqual(self.measure(), (900, 600, 0))
        for _ in range(2):
            self.frame.toggle_maximize()
            self.wait(lambda: self.frame.maximized)
            # The page starts at the screen's edge, not above it.
            origin = wintypes.POINT()
            self.user32.ClientToScreen(self.handle, ctypes.byref(origin))
            self.assertGreaterEqual(origin.y, 0)
            self.frame.toggle_maximize()
            self.wait(lambda: not self.frame.maximized)
            self.assertEqual(self.measure(), (900, 600, 0))
        self.frame.minimize()
        self.wait(lambda: self.user32.IsIconic(self.handle))
        self.user32.ShowWindow(self.handle, 9)
        self.wait(lambda: not self.user32.IsIconic(self.handle))
        self.assertEqual(self.measure(), (900, 600, 0))

    def test_place_is_remembered_from_every_state(self):
        for toggle in (None, self.frame.toggle_maximize, self.frame.minimize):
            if toggle:
                toggle()
                self.wait(lambda: self.frame.maximized or self.user32.IsIconic(self.handle))
            saved = self.frame.remember()
            left, top, right, bottom = saved["bounds"]
            self.assertEqual((right - left, bottom - top), (900, 600))
            # Minimizing a maximized window does not make it a normal one.
            self.assertEqual(saved["maximized"], toggle is not None)

    def test_placing_the_window_does_not_show_it(self):
        self.user32.ShowWindow(self.handle, 0)
        self.wait(lambda: not self.user32.IsWindowVisible(self.handle))
        self.frame.place([60, 50, 1060, 750])
        self.assertFalse(self.user32.IsWindowVisible(self.handle))
        self.assertEqual(self.frame.remember(), {"bounds": [60, 50, 1060, 750], "maximized": False})
        self.assertEqual(self.measure(), (1000, 700, 0))

    def test_window_is_never_larger_than_its_screen(self):
        _, screen = self.frame._window_and_screen()
        self.frame.place([40, 30, 9040, 7030])
        window, _ = self.frame._window_and_screen()
        edges = [(r.left, r.top, r.right, r.bottom) for r in (window, screen)]
        self.assertEqual(edges[0], edges[1])

        self.frame.place([10, 10, 710, 510])
        self.frame.center()
        window, _ = self.frame._window_and_screen()
        self.assertEqual(self.measure(), (700, 500, 0))
        self.assertLessEqual(
            abs((window.left + window.right) - (screen.left + screen.right)), 1)
        self.assertLessEqual(
            abs((window.top + window.bottom) - (screen.top + screen.bottom)), 1)

    def test_late_move_request_is_ignored(self):
        before = self.measure()
        self.frame.start_move()
        self.frame.start_move(resize=True)
        threading.Event().wait(0.3)
        self.assertEqual(self.measure(), before)


if __name__ == "__main__":
    unittest.main()
