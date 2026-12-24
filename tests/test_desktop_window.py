"""Opens the real window with WebView2, which only a Windows desktop can show.

The window needs the main thread of its own process, so the test starts this
file as a program of its own.
"""

import ctypes
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from ctypes import wintypes
from pathlib import Path


PLACE = (20, 15, 1000, 675)  # has to fit the small screen of a build server


def can_show_window():
    return os.name == "nt" and not hasattr(ctypes.WinDLL("ntdll"), "wine_get_version")


@unittest.skipUnless(can_show_window(), "needs WebView2")
class DesktopWindowTests(unittest.TestCase):
    def test_window_behaves_like_a_program(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
            environment = {**os.environ, "SAKAMICHIMSG_HOME": home, "PYTHONUTF8": "1"}
            for part in ("first", "again"):
                result = subprocess.run(
                    [sys.executable, __file__, part],
                    env=environment, capture_output=True, encoding="utf-8", timeout=120,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("无法", result.stdout)


def wait(condition, what):
    end = time.monotonic() + 40
    while not (value := condition()):
        if time.monotonic() > end:
            raise AssertionError(f"timed out: {what}")
        time.sleep(0.1)
    return value


def check(app, part, home):
    run = app.window.evaluate_js
    app.window.events.loaded.wait(40)
    wait(lambda: run("document.querySelector('#splash.done') !== null"), "the page")
    wait(lambda: run("document.body.classList.contains('framed')"), "the window buttons")
    handle = wintypes.HWND(app.frame.handle)
    user32 = ctypes.WinDLL("user32")

    def place():
        window = wintypes.RECT()
        user32.GetWindowRect(handle, ctypes.byref(window))
        return window.left, window.top, window.right, window.bottom

    if part == "again":
        wait(lambda: place() == PLACE, f"the remembered place instead of {place()}")
        return

    # The first start fits the screen, however small it is.
    window, screen = app.frame._window_and_screen()
    assert window.left >= screen.left and window.top >= screen.top, place()
    assert window.right <= screen.right and window.bottom <= screen.bottom, place()

    # A file is saved without the browser's own bubble, and the page says so.
    run("saveFile('/assets/icon/sakamichimsg.ico', '图标.ico')")
    wait(lambda: app.saved_file, "the download")
    assert app.saved_file.read_bytes()[:4] == b"\0\0\1\0", "wrong file"
    wait(lambda: "图标.ico" in run("document.querySelector('#toasts').textContent"), "the notice")

    # With a folder for photos nobody is asked.
    straight = home / "Photos" / "照片.png"
    straight.parent.mkdir()
    run("post('/api/photo-folder', { folder: %s, ask: false }).then(() => {"
        " saveFile(URL.createObjectURL(new Blob(['picture'])), '照片.png'); })" % json.dumps(str(straight.parent)))
    wait(lambda: app.saved_file.name == straight.name, "the photo in its folder")
    assert app.saved_file.samefile(straight), app.saved_file
    assert straight.read_bytes() == b"picture", "wrong photo"

    # The next start shows the ground of the opening picture before the page is there.
    run("document.body.dataset.world = 'hinatazaka'; tellGround();")
    wait(lambda: app.ground == "#d9f0fb", "the colour of the window")

    # Pasting from the program's own menu must not raise a permission question.
    user32.SetForegroundWindow(handle)
    run("navigator.clipboard.readText().then((text) => { window.pasted = 'read'; },"
        " (error) => { window.pasted = error.name + error.message; })")
    answer = wait(lambda: run("window.pasted"), "the clipboard")
    assert answer == "read" or "focus" in answer.lower(), answer

    left, top, right, bottom = PLACE
    user32.SetWindowPos(handle, None, left, top, right - left, bottom - top, 0x14)
    wait(lambda: place() == PLACE, f"the move, still at {place()}")


def main(part):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import webview

    import main_window
    import server

    home = Path(os.environ["SAKAMICHIMSG_HOME"])
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    service = server.LocalService(port=port)
    service.start(watch=False)
    app = main_window.MainWindow(webview, service.url)
    problems = []

    def run_check():
        try:
            answer_save_dialog(home)
            check(app, part, home)
        except BaseException as exc:
            problems.append(f"{type(exc).__name__}: {exc}")
        finally:
            app.quit()

    app._listen = run_check
    app.run()
    service.stop()
    print("\n".join(problems))
    if part == "first" and not problems:
        saved = json.loads((home / "state" / "window.json").read_text(encoding="utf-8"))
        assert saved["maximized"] is False and saved["ground"] == "#d9f0fb", saved
    return 1 if problems else 0


def answer_save_dialog(home):
    """Stand in for the person who would choose a place in the save dialog."""
    from webview.platforms import edgechromium

    forms = edgechromium.WinForms

    class SaveFileDialog:
        def ShowDialog(self, _owner):
            self.FileName = str(home / self.FileName)
            return forms.DialogResult.OK

    class Forms:
        def __getattr__(self, name):
            return SaveFileDialog if name == "SaveFileDialog" else getattr(forms, name)

    edgechromium.WinForms = Forms()


if __name__ == "__main__":
    # Leave at once: a hanging thread must not hide the result.
    code = main(sys.argv[1])
    sys.stdout.flush()
    os._exit(code)
