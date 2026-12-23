import io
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
                for name in (
                    "initialized", "before_show", "closing", "minimized", "maximized", "restored",
                )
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
        self.notices.append((title, message))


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

    def test_quit_closes_the_window(self):
        self.app.tray = FakeTray()
        self.app.quit()
        self.assertEqual(self.window.events.closing.fire(), [True])
        self.assertEqual(self.window.calls, ["destroy"])

    def test_showing_does_not_undo_a_maximized_window(self):
        self.window.events.maximized.fire()
        self.app.show()
        self.assertEqual(self.window.calls, ["show"])
        self.window.events.minimized.fire()
        self.app.show()
        self.assertEqual(self.window.calls, ["show", "show", "restore"])

    def test_page_draws_no_window_buttons_when_the_system_frame_stays(self):
        with patch.object(desktop.os, "name", "posix"):
            self.window.events.before_show.fire()
        api = self.window.options["js_api"]
        self.assertIsNone(api.frame())
        self.window.events.maximized.fire()
        self.assertEqual(self.window.calls, [])
        self.app.frame = SimpleNamespace(maximized=True)
        self.assertEqual(api.frame(), {"maximized": True})

    def test_window_returns_to_where_it_was(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state" / "window.json"
            path.parent.mkdir()
            with patch.object(desktop, "DATA_ROOT", Path(directory)):
                for broken in ("", "[]", '{"bounds": [1, 2]}', '{"bounds": [1, 2, 3, "x"]}'):
                    path.write_text(broken, encoding="utf-8")
                    self.assertEqual(desktop.load_placement(), {})
                place = {"bounds": [10, 20, 1250, 840], "maximized": True}
                self.app.frame = SimpleNamespace(remember=lambda: place)
                self.window.events.closing.fire()
                app = desktop.DesktopApp(self.webview, "http://127.0.0.1:5173/", start_hidden=False)
        self.assertEqual(app.placement, place)
        self.assertTrue(app.window.options["maximized"])

    def test_new_messages_are_announced_unless_switched_off(self):
        self.app.tray = FakeTray()
        group = {"id": 1, "name": "佐倉 ひより"}
        photo = {"text": None}
        text = {"text": "%%%さん、おはよう", "translation_zh": "早上好，%%%"}
        reader = SimpleNamespace(notifications=True)
        with patch.object(server.LIBRARY, "reader", reader):
            self.app.announce("nogizaka", group, [photo])
            self.app.announce("nogizaka", group, [photo, text])
            reader.notifications = False
            self.app.announce("nogizaka", group, [text])
        self.assertEqual(
            self.app.tray.notices,
            [
                ("佐倉 ひより", "发来了照片、视频或语音"),
                ("佐倉 ひより", "2 条新消息：早上好，你"),
            ],
        )

    def test_failed_notification_does_not_reach_the_watcher(self):
        self.app.tray = FakeTray()
        self.app.tray.notify = lambda *args: 1 / 0
        with patch("builtins.print") as printed:
            self.app.announce("nogizaka", {"name": "x"}, [{"text": "a" * 500}])
        printed.assert_called_once()
        self.assertLess(len(desktop.notification_text([{"text": "a" * 500}])), 200)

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


class LogTests(unittest.TestCase):
    def test_packaged_program_logs_to_its_own_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            narrow = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
            with (
                patch.object(desktop, "DATA_ROOT", root),
                patch.object(desktop.sys, "stdout", narrow),
                patch.object(desktop.sys, "stderr", narrow),
            ):
                desktop.redirect_output()
                self.assertIs(desktop.sys.stdout, narrow)
                with patch.object(desktop.sys, "frozen", True, create=True):
                    desktop.redirect_output()
                print("已启动")
                desktop.sys.stdout.close()
            log = (root / "state" / "sakamichimsg.log").read_text(encoding="utf-8")
            self.assertEqual(log, "已启动\n")


class DataLocationTests(unittest.TestCase):
    def test_only_the_portable_program_keeps_data_beside_the_exe(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with (
                patch.dict(
                    "os.environ",
                    {"LOCALAPPDATA": str(root / "local"), "SAKAMICHIMSG_HOME": ""},
                ),
                patch.object(app_paths.sys, "frozen", True, create=True),
                patch.object(app_paths.sys, "executable", str(root / "sakamichimsg.exe")),
            ):
                self.assertEqual(app_paths.data_root(), root)
                with patch.object(app_paths, "_is_writable", return_value=False):
                    self.assertEqual(app_paths.data_root(), root / "local" / "sakamichimsg")
                (root / app_paths.UNINSTALLER).touch()
                self.assertEqual(app_paths.data_root(), root / "local" / "sakamichimsg")
                (root / "state").mkdir()
                self.assertEqual(app_paths.data_root(), root)


if __name__ == "__main__":
    unittest.main()
