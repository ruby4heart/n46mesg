"""Drives a real Edge or Chrome against a small imitation of the Message site."""

import json
import os
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import nogizaka_downloader
from browser_login import (
    BrowserCaptureTimeout,
    BrowserLoginError,
    BrowserTokenCapture,
    BrowserUnavailableError,
    find_browser,
)


try:
    BROWSER = find_browser()
except BrowserUnavailableError:
    BROWSER = None
HAS_DISPLAY = os.name == "nt" or bool(os.environ.get("DISPLAY"))

# Signed out, the page makes no API request.  Signed in, it trades the session
# cookie for a new one plus a token, as sites with rotating sessions do.
PAGE = """<!doctype html><title>Message</title><script>
fetch("/session", {method: "POST"}).then((r) => r.json()).then(({token}) => {
  if (token) fetch("API/v2/groups", {headers: {authorization: "Bearer " + token}});
});
</script>"""
LOGIN_PAGE = """<!doctype html><title>Login</title><script>
fetch("/login", {method: "POST"}).then(() => window.close());
</script>"""
# Renews the session like the site does, and stays until two windows have been open.
VISIT_PAGE = """<!doctype html><title>Message</title><script>
fetch("/session", {method: "POST"}).then(() => setInterval(async () => {
  if (Number(await (await fetch("/sessions")).text()) > 2) window.close();
}, 300));
</script>"""


class FakeSite:
    def __init__(self):
        self.sessions_issued = 0
        self.valid_session = ""
        self.login_mode = self.visit_mode = False
        self.make_token = lambda: f"token-{self.sessions_issued}"
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, body, content_type="application/json", cookie=""):
                data = body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "authorization")
                if cookie:
                    self.send_header(
                        "Set-Cookie", f"session={cookie}; Max-Age=86400; HttpOnly; Path=/"
                    )
                self.end_headers()
                self.wfile.write(data)

            def do_OPTIONS(self):
                self.reply("")

            def do_GET(self):
                if self.path == "/":
                    page = LOGIN_PAGE if site.login_mode else VISIT_PAGE if site.visit_mode else PAGE
                    self.reply(page.replace("API", site.api_origin), "text/html")
                elif self.path == "/sessions":
                    self.reply(str(site.sessions_issued))
                else:
                    self.reply("[]")

            def do_POST(self):
                if self.path == "/login":
                    self.reply("{}", cookie=site.issue())
                elif site.valid_session and (
                    f"session={site.valid_session}" in self.headers.get("Cookie", "")
                ):
                    cookie = site.issue()
                    self.reply(json.dumps({"token": site.make_token()}), cookie=cookie)
                else:
                    self.reply('{"token": ""}')

        self.servers = [ThreadingHTTPServer(("127.0.0.1", 0), Handler) for _ in range(2)]
        for httpd in self.servers:
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.origin, self.api_origin = (
            f"http://127.0.0.1:{httpd.server_port}" for httpd in self.servers
        )

    def issue(self):
        self.sessions_issued += 1
        self.valid_session = f"s{self.sessions_issued}"
        return self.valid_session

    def close(self):
        for httpd in self.servers:
            httpd.shutdown()
            httpd.server_close()


class BrowserArgumentTests(unittest.TestCase):
    def test_login_window_is_a_plain_browser_and_only_capture_is_automated(self):
        capture = BrowserTokenCapture(
            Path("/opt/microsoft/msedge"), Path("/profiles"), threading.Event()
        )
        login = " ".join(capture.login_arguments("nogizaka"))
        self.assertIn("--app=https://message.nogizaka46.com/", login)
        for forbidden in ("remote-debugging", "headless", "user-agent", "automation"):
            self.assertNotIn(forbidden, login)
        self.assertIn("--remote-debugging-address=127.0.0.1", capture.capture_arguments())
        self.assertEqual(capture.profile_directory, Path("/profiles/edge"))

    def test_configured_browser_must_exist_or_falls_back(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("browser_login.shutil.which", return_value=None),
            self.assertRaisesRegex(BrowserUnavailableError, "browser_path"),
        ):
            find_browser("/missing/browser")


@unittest.skipUnless(BROWSER, "needs Edge or Chrome")
class BrowserCaptureTests(unittest.TestCase):
    def setUp(self):
        self.site = FakeSite()
        self.addCleanup(self.site.close)
        directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        profile = replace(
            nogizaka_downloader.SERVICE_PROFILES["nogizaka"],
            origin=self.site.origin,
            api_base=self.site.api_origin + "/v2",
        )
        patcher = patch.dict(nogizaka_downloader.SERVICE_PROFILES, {"nogizaka": profile})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.stop_event = threading.Event()
        self.capture = BrowserTokenCapture(BROWSER, Path(directory.name), self.stop_event)

    def test_signed_out_page_reports_a_missing_login(self):
        with self.assertRaises(BrowserCaptureTimeout):
            self.capture.capture("nogizaka", timeout=4)
        self.assertIsNone(self.capture.process)

    def test_stopping_the_program_ends_a_capture_promptly(self):
        threading.Timer(3, self.stop_event.set).start()
        with self.assertRaisesRegex(BrowserLoginError, "正在退出"):
            self.capture.capture("nogizaka", timeout=60)

    @unittest.skipUnless(HAS_DISPLAY, "needs a desktop session")
    def test_one_login_keeps_renewing_a_rotating_session(self):
        self.site.login_mode = True
        self.capture.login("nogizaka", timeout=60)
        self.assertEqual(self.site.sessions_issued, 1)
        self.site.login_mode = False
        for expected in ("token-2", "token-3", "token-4"):
            self.assertEqual(self.capture.capture("nogizaka", timeout=30), expected)

    @unittest.skipUnless(HAS_DISPLAY, "needs a desktop session")
    def test_visits_share_one_browser_and_leave_the_session_usable(self):
        self.site.login_mode = True
        self.capture.login("nogizaka", timeout=60)
        self.site.login_mode, self.site.visit_mode = False, True
        second = BrowserTokenCapture(BROWSER, self.capture.profile_directory.parent, self.stop_event)
        began = time.monotonic()
        opened = []

        def meanwhile():
            if self.site.sessions_issued == 2 and not opened:
                opened.append(second.open_another("nogizaka"))
            self.assertLess(time.monotonic() - began, 40)

        self.capture.visit("nogizaka", meanwhile=meanwhile)
        self.site.visit_mode = False
        self.assertEqual(self.site.sessions_issued, 3)
        self.assertEqual(self.capture.capture("nogizaka", timeout=30), "token-4")


if __name__ == "__main__":
    unittest.main()
