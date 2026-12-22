import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import app_paths
import desktop
import server


class FakeEvent:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def fire(self, *args):
        return [handler(*args) for handler in self.handlers]


class FakeWindow:
    def __init__(self, title, url, **options):
        self.title = title
        self.url = url
        self.options = options
        self.calls = []
        self.events = SimpleNamespace(
            **{
                name: FakeEvent()
                for name in ("initialized", "closing", "closed", "minimized", "maximized", "restored")
            }
        )

    def __getattr__(self, name):
        return lambda: self.calls.append(name)


class FakeWebview:
    def __init__(self):
        self.settings = {}
        self.windows = []

    def create_window(self, title, url, **options):
        window = FakeWindow(title, url, **options)
        self.windows.append(window)
        return window


class FakeTray:
    HAS_NOTIFICATION = True

    def __init__(self):
        self.notices = []

    def notify(self, message, title):
        self.notices.append(message)


class DesktopAppTests(unittest.TestCase):
    def setUp(self):
        self.webview = FakeWebview()
        self.app = desktop.DesktopApp(self.webview, "http://127.0.0.1:5173/", start_hidden=False)
        self.window = self.app.window

    def test_closing_the_window_keeps_running_in_the_tray(self):
        self.app.tray = FakeTray()
        for _ in range(2):
            self.assertEqual(self.window.events.closing.fire(), [False])
        self.assertEqual(self.window.calls, ["hide", "hide"])
        self.assertEqual(len(self.app.tray.notices), 1)

    def test_closing_the_window_quits_when_nothing_could_bring_it_back(self):
        self.assertEqual(self.window.events.closing.fire(), [True])
        self.app.tray = FakeTray()
        with patch.object(desktop, "windows_is_shutting_down", return_value=True):
            self.assertEqual(self.window.events.closing.fire(), [True])
        self.assertEqual(self.window.calls, [])

    def test_quit_closes_every_window(self):
        self.app.tray = FakeTray()
        self.app.open_blog_studio()
        self.app.quit()
        self.assertEqual(self.window.events.closing.fire(), [True])
        self.assertEqual([window.calls for window in self.webview.windows], [["destroy"]] * 2)

    def test_showing_does_not_undo_a_maximized_window(self):
        self.window.events.maximized.fire()
        self.app.show()
        self.assertEqual(self.window.calls, ["show"])
        self.window.events.minimized.fire()
        self.app.show()
        self.assertEqual(self.window.calls, ["show", "show", "restore"])

    def test_blog_studio_opens_once_and_gets_no_program_api(self):
        self.app.open_blog_studio()
        studio = self.app.studio
        self.app.open_blog_studio()
        self.assertEqual(len(self.webview.windows), 2)
        self.assertEqual(studio.url, "http://127.0.0.1:5173/blog-studio/")
        self.assertNotIn("js_api", studio.options)
        studio.events.closed.fire()
        self.app.open_blog_studio()
        self.assertEqual(len(self.webview.windows), 3)

    def test_tray_can_never_keep_the_process_alive(self):
        started = threading.Event()
        daemon = []

        class Icon(FakeTray):
            def __init__(self, *args):
                super().__init__()

            def run(self):
                daemon.append(threading.current_thread().daemon)
                started.set()

        module = SimpleNamespace(
            Icon=Icon,
            Menu=type("Menu", (), {"SEPARATOR": None, "__init__": lambda self, *args: None}),
            MenuItem=lambda *args, **options: None,
        )
        with patch.dict("sys.modules", {"pystray": module}):
            self.app._start_tray()
        self.assertTrue(started.wait(2))
        self.assertEqual(daemon, [True])

    def test_missing_tray_shows_a_hidden_window(self):
        with patch.dict("sys.modules", {"pystray": None}):
            self.app._start_tray()
        self.assertIsNone(self.app.tray)
        self.assertEqual(self.window.calls, ["show"])

    def test_internet_explorer_fallback_is_refused(self):
        self.assertEqual(self.window.events.initialized.fire("mshtml"), [False])
        self.assertTrue(self.app.failed)
        self.assertEqual(self.window.events.initialized.fire("edgechromium"), [True])

    def test_old_startup_shortcut_arguments_are_still_accepted(self):
        args = desktop.build_parser().parse_args(
            ["--host", "127.0.0.1", "--port", "5173", "--watch"]
        )
        self.assertTrue(args.watch)


class SingleInstanceTests(unittest.TestCase):
    def test_second_launch_talks_to_the_first(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{httpd.server_port}/"
        shown = threading.Event()
        try:
            self.assertFalse(desktop.show_running_instance(url))
            with patch.object(server, "SHOW_WINDOW", shown.set):
                self.assertTrue(desktop.show_running_instance(url))
        finally:
            httpd.shutdown()
            httpd.server_close()
        self.assertTrue(shown.is_set())
        self.assertFalse(desktop.show_running_instance(url))

    def test_occupied_port_is_reported(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        try:
            with (
                patch.object(server, "migrate_translation_secrets"),
                self.assertRaisesRegex(server.ServiceStartError, "已被占用"),
            ):
                server.LocalService(port=httpd.server_port).start(watch=False)
        finally:
            httpd.server_close()


class DataLocationTests(unittest.TestCase):
    def test_packaged_program_keeps_data_beside_the_exe_when_it_can(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with (
                patch.dict("os.environ", {"LOCALAPPDATA": str(root / "local")}),
                patch.object(app_paths.sys, "frozen", True, create=True),
                patch.object(app_paths.sys, "executable", str(root / "sakamichimsg.exe")),
            ):
                self.assertEqual(app_paths.data_root(), root)
                with patch.object(app_paths, "_is_writable", return_value=False):
                    self.assertEqual(app_paths.data_root(), root / "local" / "sakamichimsg")


if __name__ == "__main__":
    unittest.main()
