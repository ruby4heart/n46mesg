"""Drives a real Edge or Chrome against a small imitation of the Message site."""

import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import nogizaka_downloader
from browser_login import (
    BrowserCaptureTimeout,
    BrowserLoginError,
    BrowserTokenCapture,
    BrowserUnavailableError,
    SignedOutError,
    browser_name,
    find_browser,
    used_profile,
)


try:
    BROWSER = find_browser()
except BrowserUnavailableError:
    BROWSER = None
HAS_DISPLAY = os.name == "nt" or bool(os.environ.get("DISPLAY"))

# Behaves like the program of the real site: it keeps using its token until the
# last ten seconds or until the API answers 401, is given another one for a
# cookie that changes every time, and signs out only when that is refused (400).
PAGE = """<!doctype html><title>Message</title><script>
const api = "API/v2", kept = () => JSON.parse(localStorage.getItem("TOKEN_KEY"));
const call = (path, token) => fetch(api + path, token ? {headers: {authorization: "Bearer " + token}} : {});
async function renew() {
  const answer = await fetch(api + "/update_token", {method: "POST", credentials: "include", body: '{"refresh_token":null}'});
  if (answer.status === 400) { localStorage.removeItem("TOKEN_KEY"); return false; }
  if (!answer.ok) throw new Error("later");
  const {access_token, expires_in} = await answer.json();
  localStorage.setItem("TOKEN_KEY", JSON.stringify({token: access_token, until: Date.now() + expires_in * 1000}));
  return true;
}
async function start() {
  if (kept()) {
    if (kept().until - Date.now() < 10000) await renew().catch(() => null);
    if (kept() && (await call("/account", kept().token)).status === 401) {
      if (await renew().catch(() => null)) await call("/account", kept().token);
    }
  }
  call("/app_configs");
}
start();
</script>"""
LOGIN_PAGE = """<!doctype html><title>Login</title><script>
fetch("API/v2/signin", {method: "POST", credentials: "include"}).then((r) => r.json()).then(({access_token, expires_in}) => {
  localStorage.setItem("TOKEN_KEY", JSON.stringify({token: access_token, until: Date.now() + expires_in * 1000}));
  window.close();
});
</script>"""
# Stays until two windows have been open.
VISIT_PAGE = PAGE.replace("start();\n</script>", """fetch("/seen", {method: "POST"});
setInterval(async () => { if (Number(await (await fetch("/seen")).text()) > 1) window.close(); }, 300);
</script>""")


class FakeSite:
    def __init__(self):
        self.sessions_issued = self.windows = 0
        self.valid_session = ""
        self.login_mode = self.visit_mode = False
        self.renewal_status = 200
        self.session_seconds = 30 * 86400
        self.asked = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, body, content_type="application/json", status=200, cookie=""):
                data = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Access-Control-Allow-Origin", self.headers.get("Origin", "*"))
                self.send_header("Access-Control-Allow-Credentials", "true")
                self.send_header("Access-Control-Allow-Headers", "authorization")
                if cookie:
                    self.send_header(
                        "Set-Cookie", f"session={cookie}; Max-Age={site.session_seconds}; HttpOnly; Path=/v2"
                    )
                self.end_headers()
                self.wfile.write(data)

            def do_OPTIONS(self):
                self.reply("")

            def do_GET(self):
                if self.path == "/":
                    page = LOGIN_PAGE if site.login_mode else VISIT_PAGE if site.visit_mode else PAGE
                    self.reply(page.replace("API", site.api_origin), "text/html")
                elif self.path == "/seen":
                    self.reply(str(site.windows))
                else:
                    site.asked.append((self.path, self.headers.get("Authorization", "")))
                    self.reply("[]")

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0) or 0))
                if self.path == "/seen":
                    site.windows += 1
                    return self.reply("{}")
                if self.path == "/v2/signin":
                    return self.reply(site.answer(), cookie=site.valid_session)
                site.asked.append((self.path, ""))
                if site.renewal_status != 200:
                    return self.reply("{}", status=site.renewal_status)
                if site.valid_session and f"session={site.valid_session}" in self.headers.get("Cookie", ""):
                    return self.reply(site.answer(), cookie=site.valid_session)
                self.reply("{}", status=400)

        self.servers = [ThreadingHTTPServer(("127.0.0.1", 0), Handler) for _ in range(2)]
        for httpd in self.servers:
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.origin, self.api_origin = (
            f"http://127.0.0.1:{httpd.server_port}" for httpd in self.servers
        )

    def answer(self):
        self.sessions_issued += 1
        self.valid_session = f"s{self.sessions_issued}"
        return json.dumps({"access_token": f"token-{self.sessions_issued}", "expires_in": 3600})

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
        self.assertTrue(login.endswith("--app=https://message.nogizaka46.com/"))
        visit = capture.visit_arguments("hinatazaka", "/organization/1/talk/timeline/7")
        self.assertIn("--app=https://message.hinatazaka46.com/organization/1/talk/timeline/7", visit)
        self.assertEqual([part for part in visit if "window-size" in part], ["--window-size=520,860"])
        self.assertFalse(any("remote-debugging" in part or "headless" in part for part in visit))
        for forbidden in ("remote-debugging", "headless", "user-agent", "automation"):
            self.assertNotIn(forbidden, login)
        self.assertIn("--remote-debugging-address=127.0.0.1", capture.capture_arguments())
        self.assertEqual(capture.profile_directory, Path("/profiles/edge"))

    def test_the_browser_that_holds_the_sign_in_is_kept(self):
        with tempfile.TemporaryDirectory() as name:
            programs, profiles = Path(name) / "programs", Path(name) / "profiles"
            for path in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
                (programs / path).parent.mkdir(parents=True)
                (programs / path).touch()
            with patch.dict(os.environ, {"PROGRAMFILES": str(programs)}, clear=True), patch(
                "browser_login.shutil.which", return_value=None
            ):
                self.assertEqual(browser_name(find_browser("", used_profile(profiles))), "Google Chrome")
                (profiles / "edge").mkdir(parents=True)
                (profiles / "edge" / "Local State").touch()
                self.assertEqual(browser_name(find_browser("", used_profile(profiles))), "Microsoft Edge")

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

    def sign_in(self):
        self.site.login_mode = True
        self.capture.login("nogizaka")
        self.site.login_mode = False

    @patch("browser_login.SIGNED_OUT_SECONDS", 1.0)
    def test_signed_out_page_is_told_from_a_page_that_does_not_work(self):
        with self.assertRaises(SignedOutError):
            self.capture.capture("nogizaka", timeout=20)
        self.assertIsNone(self.capture.process)
        self.site.close()
        with self.assertRaises(BrowserCaptureTimeout):
            self.capture.capture("nogizaka", timeout=2)

    def test_stopping_the_program_ends_a_capture_promptly(self):
        threading.Timer(3, self.stop_event.set).start()
        with self.assertRaisesRegex(BrowserLoginError, "正在退出"):
            self.capture.capture("nogizaka", timeout=60)

    @unittest.skipUnless(HAS_DISPLAY, "needs a desktop session")
    def test_one_login_keeps_renewing_long_before_the_token_runs_out(self):
        self.sign_in()
        self.assertEqual(self.capture.capture("nogizaka", timeout=30), "token-1")
        # By itself the site would go on with the token it has.
        self.assertEqual(self.capture.capture("nogizaka", timeout=30), "token-1")
        for worn, renewed in (("token-1", "token-2"), ("token-2", "token-3")):
            self.assertEqual(self.capture.capture("nogizaka", timeout=30, worn=worn), renewed)
            self.assertNotIn(("/v2/account", f"Bearer {worn}"), self.site.asked[-3:])
        days = (self.capture.session_until - datetime.now(tz=timezone.utc)).days
        self.assertIn(days, (29, 30))
        self.assertEqual(self.capture.capture("nogizaka", timeout=30), "token-3", "stored in the page as well")

    @unittest.skipUnless(HAS_DISPLAY, "needs a desktop session")
    def test_only_a_refusal_by_the_site_ends_a_sign_in(self):
        self.sign_in()
        self.site.renewal_status = 503
        with self.assertRaisesRegex(BrowserLoginError, "503") as raised:
            self.capture.capture("nogizaka", timeout=30, worn="token-1")
        self.assertNotIsInstance(raised.exception, SignedOutError)
        self.site.renewal_status = 200
        self.assertEqual(self.capture.capture("nogizaka", timeout=30, worn="token-1"), "token-2")
        self.site.valid_session = "ended by the site"
        with self.assertRaises(SignedOutError):
            self.capture.capture("nogizaka", timeout=30, worn="token-2")

    @unittest.skipUnless(HAS_DISPLAY, "needs a desktop session")
    def test_a_hidden_browser_left_behind_is_closed_first(self):
        self.sign_in()
        left = subprocess.Popen(self.capture.capture_arguments(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(left.kill)
        port_file = self.capture.profile_directory / "DevToolsActivePort"
        until = time.monotonic() + 20
        while not (port_file.is_file() and len(port_file.read_text().split()) == 2) and time.monotonic() < until:
            time.sleep(0.1)
        self.assertEqual(self.capture.capture("nogizaka", timeout=30), "token-1")
        self.assertIsNotNone(left.wait(5))

    @unittest.skipUnless(HAS_DISPLAY, "needs a desktop session")
    def test_visits_share_one_browser_and_leave_the_session_usable(self):
        self.sign_in()
        self.site.visit_mode = True
        second = BrowserTokenCapture(BROWSER, self.capture.profile_directory.parent, self.stop_event)
        began = time.monotonic()
        opened = []

        def meanwhile():
            if self.site.windows == 1 and not opened:
                opened.append(second.open_another("nogizaka", "/"))
            self.assertLess(time.monotonic() - began, 40)

        self.capture.visit("nogizaka", "/", meanwhile=meanwhile)
        self.site.visit_mode = False
        self.assertEqual(self.site.windows, 2)
        self.assertEqual(self.capture.capture("nogizaka", timeout=30, worn="token-1"), "token-2")


if __name__ == "__main__":
    unittest.main()
