import io
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import app_paths
import background
import desktop
import desktop_common
import main_window
import mending
import server


ROOT = Path(__file__).resolve().parents[1]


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
            },
            loaded=threading.Event(),
        )

    def __getattr__(self, name):
        return lambda *args: self.calls.append(name)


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


class MainWindowTests(unittest.TestCase):
    def setUp(self):
        self.webview = FakeWebview()
        self.app = main_window.MainWindow(self.webview, "http://127.0.0.1:5173/")
        self.window = self.app.window

    def test_closing_the_window_ends_it(self):
        self.assertEqual(self.window.events.closing.fire(), [True])
        self.assertEqual(self.window.calls, [])

    def test_unfinished_work_is_completed_in_the_background(self):
        api = self.window.options["js_api"]
        api.set_unfinished(True)
        self.assertEqual(self.window.events.closing.fire(), [False])
        self.app.show()
        api.set_unfinished(False)
        self.assertEqual(self.window.calls, ["hide", "show"])
        api.set_unfinished(True)
        self.assertEqual(self.window.events.closing.fire(), [False])
        api.set_unfinished(False)
        self.assertEqual(self.window.calls[2:], ["hide", "destroy"])
        self.assertEqual(self.window.events.closing.fire(), [True])

    def test_nothing_delays_quitting_or_shutting_down(self):
        self.app.set_unfinished(True)
        with patch.object(main_window, "windows_is_shutting_down", return_value=True):
            self.assertEqual(self.window.events.closing.fire(), [True])
        self.app.quit()
        self.assertEqual(self.window.events.closing.fire(), [True])

    def test_commands_come_from_the_background_program(self):
        for sent, calls in ((b"show\nquit\n", ["show", "destroy"]), (b"show\n", ["show", "destroy"])):
            self.window.calls.clear()
            with patch.object(main_window, "open", lambda *_, **__: io.BytesIO(sent), create=True):
                self.app._listen()
            self.assertEqual(self.window.calls, calls)

    def test_showing_does_not_undo_a_maximized_window(self):
        self.window.events.maximized.fire()
        self.app.show()
        self.assertEqual(self.window.calls, ["show"])
        self.window.events.minimized.fire()
        self.app.show()
        self.assertEqual(self.window.calls, ["show", "show", "restore"])

    def test_page_is_told_to_look_where_it_has_to_go(self):
        self.window.events.loaded.set()
        self.app.show()
        self.assertEqual(self.window.calls, ["show", "evaluate_js"])

    def test_page_draws_no_window_buttons_when_the_system_frame_stays(self):
        with patch.object(main_window.os, "name", "posix"):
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
            with patch.object(main_window, "DATA_ROOT", Path(directory)):
                for broken in ("", "[]", '{"bounds": [1, 2]}', '{"bounds": [1, 2, 3, "x"]}'):
                    path.write_text(broken, encoding="utf-8")
                    self.assertEqual(main_window.load_placement(), {})
                place = {"bounds": [10, 20, 1250, 840], "maximized": True}
                self.app.frame = SimpleNamespace(remember=lambda: place)
                self.window.events.closing.fire()
                app = main_window.MainWindow(self.webview, "http://127.0.0.1:5173/")
        self.assertEqual(app.placement, place)
        self.assertTrue(app.window.options["maximized"])

    def test_internet_explorer_fallback_is_refused(self):
        self.assertEqual(self.window.events.initialized.fire("mshtml"), [False])
        self.assertTrue(self.app.failed)
        self.assertEqual(self.window.events.initialized.fire("edgechromium"), [True])


class FakeWindowProcess:
    def __init__(self):
        self.calls = []
        self.is_open = False

    def show(self):
        self.calls.append("show")
        self.is_open = True

    def close(self):
        self.calls.append("close")
        self.is_open = False


class BackgroundAppTests(unittest.TestCase):
    def setUp(self):
        self.app = background.BackgroundApp("http://127.0.0.1:5173/")
        self.app.window = FakeWindowProcess()

    def test_new_messages_are_announced_unless_switched_off(self):
        self.app.tray = FakeTray()
        group = {"id": 1, "name": "佐倉 ひより"}
        photo = {"text": None}
        text = {"text": "%%%さん、おはよう", "translation_zh": "早上好，%%%"}
        reader = SimpleNamespace(may_notify=lambda key, now: key == "nogizaka:1")
        with patch.object(server.LIBRARY, "reader", reader):
            self.app.announce("nogizaka", group, [photo])
            self.app.announce("nogizaka", group, [photo, text])
            self.app.announce("hinatazaka", group, [text])
        self.assertEqual(
            self.app.tray.notices,
            [
                ("佐倉 ひより", "发来了照片、视频或语音"),
                ("佐倉 ひより", "2 条新消息：早上好，你"),
            ],
        )

    def test_click_on_a_notification_leads_to_what_it_is_about(self):
        self.app.tray = FakeTray()
        reader = SimpleNamespace(may_notify=lambda key, now: True)
        library = SimpleNamespace(reader=reader, avatar=lambda service, group: Path(f"{service}-{group}.jpg"))
        with (
            patch.object(server, "LIBRARY", library),
            patch.object(server, "NEXT_PLACE", None),
            patch.object(background.time, "monotonic", side_effect=[100.0, 160.0, 163.0, 200.0, 201.0]),
        ):
            messages = [{"id": 7, "text": "a"}, {"id": 8, "text": "b"}]
            self.app.announce("nogizaka", {"id": 1, "name": "x"}, messages)
            self.assertEqual(self.app.tray.face, Path("nogizaka-1.jpg"))
            self.app.follow_notice()
            self.assertEqual(server.next_place(), {"service": "nogizaka", "group": 1, "message": 7})
            self.assertEqual(self.app.window.calls, ["show"])
            # Two at once: nobody knows which of them is on the screen.
            self.app.announce("nogizaka", {"id": 1, "name": "x"}, messages)
            self.app.announce("nogizaka", {"id": 2, "name": "y"}, messages)
            self.app.follow_notice()
            self.assertEqual(server.next_place(), {"page": "home"})
            self.app.ask_to_sign_in("z")
            self.assertIsNone(self.app.tray.face)
            self.app.follow_notice()
            self.assertEqual(server.next_place(), {"page": "settings", "tab": "account"})

    def test_failed_notification_does_not_reach_the_watcher(self):
        self.app.tray = FakeTray()
        self.app.tray.notify = lambda *args: 1 / 0
        with patch("builtins.print") as printed:
            self.app.announce("nogizaka", {"name": "x"}, [{"text": "a" * 500}])
        printed.assert_called_once()
        self.assertLess(len(background.notification_text([{"text": "a" * 500}])), 200)

    def test_tray_stays_when_the_window_is_closed(self):
        self.app.tray = FakeTray()
        first = iter((True, False))
        library = SimpleNamespace(
            release=lambda: None, reader=SimpleNamespace(first=lambda event: next(first))
        )
        with patch.object(server, "LIBRARY", library):
            self.app._on_window_closed(0)
            self.app._on_window_closed(0)
            self.assertFalse(self.app.stopped.is_set())
            self.assertEqual(len(self.app.tray.notices), 1)
            # Nothing could bring the window back without a tray icon.
            self.app.tray = None
            self.app._on_window_closed(0)
        self.assertTrue(self.app.stopped.is_set())

    def run_with_tray(self, icon, start_hidden=True):
        module = SimpleNamespace(
            Icon=icon,
            Menu=type("Menu", (), {"SEPARATOR": None, "__init__": lambda self, *args: None}),
            MenuItem=lambda *args, **options: None,
        )
        # The thread imports it, so it has to stay in place for the whole test.
        modules = patch.dict("sys.modules", {"pystray": module})
        modules.start()
        self.addCleanup(modules.stop)
        thread = threading.Thread(
            target=self.app.run, kwargs={"start_hidden": start_hidden}, daemon=True
        )
        thread.start()
        return thread

    def test_starting_with_windows_shows_only_the_tray_icon(self):
        shown = threading.Event()
        ended = threading.Event()

        class Icon(FakeTray):
            attempts = 0

            def __init__(self, *args):
                super().__init__()

            @property
            def visible(self):
                return shown.is_set()

            @visible.setter
            def visible(self, value):
                # The taskbar is not there yet right after signing in.
                Icon.attempts += 1
                if Icon.attempts < 3:
                    raise OSError("no taskbar")
                shown.set()

            def run(self, setup):
                setup(self)
                ended.wait(5)

            def stop(self):
                ended.set()

        with patch.object(self.app.stopped, "wait", side_effect=lambda *_: self.app.stopped.is_set()):
            thread = self.run_with_tray(Icon)
            self.assertTrue(shown.wait(5))
            self.assertEqual(self.app.window.calls, [])
            self.app.quit()
            thread.join(5)
        self.assertEqual(self.app.window.calls, ["close"])

    def test_missing_tray_shows_the_window(self):
        class Icon(FakeTray):
            def __init__(self, *args):
                raise OSError("no tray")

        thread = self.run_with_tray(Icon)
        for _ in range(100):
            if self.app.window.calls:
                break
            time.sleep(0.02)
        self.assertEqual(self.app.window.calls, ["show"])
        self.app.quit()
        thread.join(5)
        self.assertFalse(thread.is_alive())


class WindowProcessTests(unittest.TestCase):
    """Runs a small program in place of the real window."""

    PROGRAM = (
        "import sys\n"
        "for line in sys.stdin:\n"
        "    open(sys.argv[1], 'a').write(line)\n"
        "    if line == 'quit\\n': break\n"
        "open(sys.argv[1], 'a').write('closed')\n"
    )

    def test_one_window_is_reused_and_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            notes = Path(directory) / "notes"
            codes = []
            closed = threading.Event()
            window = background.WindowProcess(
                "http://127.0.0.1:5173/", lambda code: (codes.append(code), closed.set())
            )
            command = [sys.executable, "-c", self.PROGRAM, str(notes)]
            with patch.object(window, "command", lambda: command):
                window.show()
                first = window.process
                window.show()
                self.assertIs(window.process, first)
                window.close()
                self.assertTrue(closed.wait(10))
                self.assertEqual(notes.read_text(), "show\nquit\nclosed")
                self.assertFalse(window.is_open)
                window.show()
                self.assertIsNot(window.process, first)
                window.close()
            self.assertEqual(codes[0], 0)

    # What pywebview does with a window that somebody closes at once.
    WEBVIEW = """
import os, threading, time, types

class Event(list):
    def __iadd__(self, handler):
        self.append(handler)
        return self

class Events:
    def __getattr__(self, name):
        event = self.__dict__[name] = Event()
        return event

settings = {}
window = types.SimpleNamespace(events=Events(), show=lambda: None)

def create_window(*args, **options):
    return window

def start(func, **options):
    threading.Thread(target=func).start()
    assert all(handler() for handler in window.events.closing)
    with open(os.environ["NOTES"], "a") as notes:
        notes.write("closed\\n")
    time.sleep(0.5)
"""

    def test_closed_window_leaves_no_process_and_can_be_opened_right_away(self):
        with tempfile.TemporaryDirectory() as directory:
            notes = Path(directory) / "notes"
            (Path(directory) / "webview.py").write_text(self.WEBVIEW, encoding="utf-8")
            environment = {
                "PYTHONPATH": directory, "NOTES": str(notes), "SAKAMICHIMSG_HOME": directory
            }
            codes = []
            ended = threading.Event()
            window = background.WindowProcess(
                "http://127.0.0.1:5173/", lambda code: (codes.append(code), ended.set())
            )

            def closed(times):
                end = time.monotonic() + 20
                while not notes.exists() or notes.read_text().count("closed") < times:
                    self.assertLess(time.monotonic(), end)
                    time.sleep(0.01)

            with patch.dict("os.environ", environment):
                window.show()
                first = window.process
                closed(1)
                window.show()  # it is still there, but only for a moment
                self.assertIs(window.process, first)
                closed(2)
                self.assertTrue(ended.wait(10), "the process of the closed window stays")
            self.assertIsNot(window.process, first)
            self.assertEqual(codes, [0])

    def test_window_uses_the_same_program(self):
        window = background.WindowProcess("http://x/", print)
        self.assertEqual(window.command()[-2:], ["--window", "http://x/"])
        self.assertTrue(window.command()[1].endswith("desktop.py"))
        with patch.object(sys, "frozen", True, create=True):
            self.assertEqual(window.command(), [sys.executable, "--window", "http://x/"])


class StartTests(unittest.TestCase):
    def test_window_does_not_load_the_service_nor_the_service_the_window(self):
        for module, other in (("main_window", "server"), ("background", "webview")):
            code = f"import sys, {module}; sys.exit({other!r} in sys.modules)"
            result = subprocess.run([sys.executable, "-c", code], cwd=ROOT)
            self.assertEqual(result.returncode, 0, module)

    def test_old_startup_shortcut_arguments_are_still_accepted(self):
        args = desktop.build_parser().parse_args(
            ["--host", "127.0.0.1", "--port", "5173", "--watch"]
        )
        self.assertTrue(args.watch)


    def test_files_are_repaired_only_when_no_other_copy_uses_them(self):
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            port = other.getsockname()[1]
            self.assertTrue(desktop_common.port_taken(port))
            narrow = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
            with (
                patch.object(desktop.sys, "argv", ["desktop.py", "--port", str(port)]),
                patch.object(desktop.sys, "stdout", narrow),
                patch.object(desktop_common, "redirect_output") as redirect,
                patch.object(mending, "alone", True),
                patch("data_ready.go_on", side_effect=lambda *_, **__: print("没有搬成") or True),
                patch.object(background, "run", return_value=0) as run,
            ):
                self.assertEqual(desktop.main(), 0)
                self.assertFalse(mending.alone)
            redirect.assert_called_once_with()
            run.assert_called_once_with(port, start_hidden=False)


class SingleInstanceTests(unittest.TestCase):
    def test_second_launch_talks_to_the_first(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{httpd.server_port}/"
        shown = threading.Event()
        try:
            self.assertFalse(background.show_running_copy(url))
            with patch.object(server, "SHOW_WINDOW", shown.set):
                self.assertEqual(background.running_version(url), server.APP_VERSION)
                self.assertFalse(shown.is_set())
                self.assertTrue(background.show_running_copy(url))
        finally:
            httpd.shutdown()
            httpd.server_close()
        self.assertTrue(shown.is_set())
        self.assertIsNone(background.running_version(url))
        self.assertFalse(background.show_running_copy(url))

    def test_versions_are_compared_by_their_numbers(self):
        self.assertTrue(background.is_older("1.9.0", "1.10.0"))
        self.assertTrue(background.is_older("", "1.0.0"))
        self.assertFalse(background.is_older("1.11.1", "1.11.1"))
        self.assertFalse(background.is_older("1.12.0", "1.11.1"))

    def start(self, versions, *, retry=True, start_hidden=False):
        """Start the program while copies of these versions answer, one after the other."""
        with (
            patch.object(background, "running_version", side_effect=versions),
            patch.object(background, "show_running_copy", return_value=True) as show,
            patch.object(background, "ask_to_retry", return_value=retry) as ask,
            patch.object(background, "redirect_output"),
            patch.object(background, "give_way"),
            patch.object(background.autostart, "repair") as repair,
            patch.object(background, "show_error"),
            patch.object(
                server.LocalService, "start", side_effect=server.ServiceStartError("stop here")
            ) as start,
        ):
            background.run(None, start_hidden=start_hidden)
        return SimpleNamespace(show=show, ask=ask, repair=repair, start=start)

    def test_older_version_has_to_be_quit_first(self):
        calls = self.start(["1.10.0", "1.10.0", None])
        self.assertEqual(calls.ask.call_count, 2)
        self.assertIn("1.10.0", calls.ask.call_args.args[0])
        calls.show.assert_not_called()
        calls.start.assert_called_once()
        # Otherwise the older one would be back after the next sign-in.
        calls.repair.assert_called_once_with(take_over=True)

    def test_older_version_may_stay(self):
        calls = self.start(["1.10.0"], retry=False)
        calls.show.assert_not_called()
        calls.start.assert_not_called()
        calls.repair.assert_not_called()

    def test_same_or_newer_version_shows_its_window(self):
        for version in (server.APP_VERSION, "99.0"):
            calls = self.start([version])
            calls.show.assert_called_once()
            calls.ask.assert_not_called()
            calls.start.assert_not_called()

    def test_nothing_is_asked_when_windows_starts(self):
        calls = self.start(["1.10.0"], start_hidden=True)
        calls.ask.assert_not_called()
        calls.start.assert_not_called()

    def test_first_start_leaves_other_copies_alone(self):
        calls = self.start([None])
        calls.start.assert_called_once()
        calls.repair.assert_called_once_with(take_over=False)

    def test_quitting_the_older_version_is_said_to_lose_nothing(self):
        self.assertIn("新版会自己找到", background.older_copy_text("1.10.0"))

    def test_another_copy_takes_over_after_old_data_was_brought(self):
        with patch.object(background, "WindowProcess") as window:
            app = background.BackgroundApp("http://127.0.0.1:1/")
            for is_open, wanted in ((True, []), (False, ["--minimized"])):
                window.return_value.is_open = is_open
                app.start_again()
                self.assertEqual(app.again, wanted)
            self.assertTrue(app.stopped.is_set())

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
                patch.object(desktop_common, "DATA_ROOT", root),
                patch.object(desktop_common.sys, "stdout", narrow),
                patch.object(desktop_common.sys, "stderr", narrow),
            ):
                desktop_common.redirect_output()
                self.assertIs(desktop_common.sys.stdout, narrow)
                with patch.object(desktop_common.sys, "frozen", True, create=True):
                    desktop_common.redirect_output()
                    log = desktop_common.sys.stdout
                    desktop_common.redirect_output()  # the background process asks once more
                    self.assertIs(desktop_common.sys.stdout, log)
                print("已启动")
                desktop_common.sys.stdout.close()
            log = (root / "state" / "sakamichimsg.log").read_text(encoding="utf-8")
            self.assertEqual(log, "已启动\n")


class DataLocationTests(unittest.TestCase):
    def test_every_copy_uses_the_same_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            with (
                patch.dict("os.environ", {"LOCALAPPDATA": str(root / "local"), "SAKAMICHIMSG_HOME": ""}),
                patch.object(app_paths.sys, "frozen", True, create=True),
            ):
                for folder in ("1.12.1", "1.13.0"):
                    (root / folder / "state").mkdir(parents=True)
                    with patch.object(app_paths.sys, "executable", str(root / folder / "sakamichimsg.exe")):
                        self.assertEqual(app_paths.data_root(), root / "local" / "sakamichimsg")
                        self.assertEqual(app_paths.program_folder(), root / folder)
                with patch.dict("os.environ", {"SAKAMICHIMSG_HOME": str(root / "chosen")}):
                    self.assertEqual(app_paths.data_root(), root / "chosen")


if __name__ == "__main__":
    unittest.main()
