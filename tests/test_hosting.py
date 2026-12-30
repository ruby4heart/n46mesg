"""The program on a rented server: the password, the window for signing in, the search for AstrBot."""

import http.client
import json
import os
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import hosted
import nearby
import qq_link
import secure_store
import server
import virtual_screen
from gate import Gate, cookie_line
from nogizaka_downloader import DownloadError

ROOT = Path(server.RESOURCE_ROOT)


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


class Folder(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)


class GateTests(Folder):
    def setUp(self):
        super().setUp()
        self.clock = Clock()
        self.gate = Gate(self.folder / "door.json", self.clock)

    def test_only_the_password_opens_it(self):
        with self.assertRaises(DownloadError):
            self.gate.enter("", "a")  # nobody has set one yet
        password = self.gate.set_password()
        self.assertRegex(password, r"^[a-z2-9]{4}-[a-z2-9]{4}-[a-z2-9]{4}$")
        cookie = f"other=1; sakamichimsg={self.gate.enter(password, 'a')}"
        self.assertTrue(self.gate.knows(cookie))
        for wrong in ("", "sakamichimsg=", "sakamichimsg=x", cookie + "x"):
            self.assertFalse(self.gate.knows(wrong))
        kept = (self.folder / "door.json").read_text("utf-8")
        self.assertNotIn(password, kept)
        self.assertNotIn(cookie.partition("sakamichimsg=")[2], kept)

    def test_visits_end(self):
        password = self.gate.set_password("long enough")
        first, second = (f"sakamichimsg={self.gate.enter(password, 'a')}" for _ in range(2))
        self.gate.leave(first)
        self.assertEqual((self.gate.knows(first), self.gate.knows(second)), (False, True))
        # From another process, as "sakamichi password" does it.
        Gate(self.folder / "door.json", self.clock).set_password("another one")
        os.utime(self.folder / "door.json", ns=(1, 1))
        self.assertFalse(self.gate.knows(second))
        third = f"sakamichimsg={self.gate.enter('another one', 'a')}"
        self.clock.now += 91 * 24 * 60 * 60
        self.assertFalse(self.gate.knows(third))

    def test_guessing_takes_longer_and_longer(self):
        self.gate.set_password("long enough")
        for _ in range(5):
            with self.assertRaisesRegex(DownloadError, "密码不对"):
                self.gate.enter("wrong", "a")
        with self.assertRaisesRegex(DownloadError, "1 分钟"):
            self.gate.enter("long enough", "a")
        self.assertTrue(self.gate.enter("long enough", "b"))  # somebody else
        self.clock.now += 31
        with self.assertRaisesRegex(DownloadError, "密码不对"):
            self.gate.enter("wrong", "a")
        self.clock.now += 31
        with self.assertRaisesRegex(DownloadError, "太多次"):
            self.gate.enter("long enough", "a")
        self.clock.now += 30
        self.assertTrue(self.gate.enter("long enough", "a"))

    def test_the_cookie_stays_with_this_page(self):
        self.assertIn("HttpOnly", cookie_line("x", encrypted=False))
        self.assertIn("SameSite=Strict", cookie_line("x", encrypted=False))
        self.assertNotIn("Secure", cookie_line("x", encrypted=False))
        self.assertIn("Secure", cookie_line("x", encrypted=True))


class PageTests(Folder):
    """The page over HTTP and, from outside, over HTTPS."""

    def setUp(self):
        super().setUp()
        gate = Gate(self.folder / "door.json")
        self.password = gate.set_password()
        self.screen = virtual_screen.VirtualScreen()
        for name, value in (("GATE", gate), ("SCREEN", self.screen)):
            change = patch.object(server, name, value)
            change.start()
            self.addCleanup(change.stop)
        self.inside = self.serve(server.LocalHttpServer(("127.0.0.1", 0), server.Handler))

    def serve(self, httpd):
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return httpd.server_port

    def ask(self, method, path, body=None, encrypted=None, **headers):
        if encrypted:
            context = ssl.create_default_context()
            context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
            line = http.client.HTTPSConnection("127.0.0.1", encrypted, timeout=10, context=context)
        else:
            line = http.client.HTTPConnection("127.0.0.1", self.inside, timeout=10)
        with closing(line):
            data = None if body is None else json.dumps(body)
            line.request(method, path, data, {"Content-Type": "application/json", **headers})
            answer = line.getresponse()
            return answer.status, answer.read().decode("utf-8", "replace"), answer.headers

    def cookie(self, **where):
        status, _, headers = self.ask("POST", "/api/door/enter", {"password": self.password}, **where)
        self.assertEqual(status, 200)
        return headers["Set-Cookie"].partition(";")[0]

    def test_nothing_without_the_password(self):
        status, page, _ = self.ask("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn('type="password"', page)
        self.assertNotIn("data-hosted", page)
        for method, path in (("GET", "/index.html"), ("GET", "/ui/app.js"), ("GET", "/api/status"), ("GET", "/api/screen/picture"),
                             ("GET", "/nowhere"), ("POST", "/api/watch/start"), ("POST", "/api/backup/restore"),
                             ("POST", "/api/door/leave"), ("POST", "/api/door/password")):
            self.assertEqual(self.ask(method, path, {} if method == "POST" else None)[0], 401, path)
        status, said, headers = self.ask("POST", "/api/door/enter", {"password": "wrong"})
        self.assertEqual((status, json.loads(said)["error"], headers["Set-Cookie"]), (400, "密码不对", None))

    def test_the_page_speaks_of_the_server(self):
        cookie = self.cookie()
        page = self.ask("GET", "/", Cookie=cookie)[1]
        self.assertIn("<html data-hosted", page)
        self.assertIn("自动保存到这台服务器", page)
        script = self.ask("GET", "/ui/guide.js", Cookie=cookie)[1]
        self.assertIn("都留在这台服务器上", script)
        self.assertNotIn("这台电脑", page + script)
        self.assertEqual(server.in_place("这台电脑的空间不够"), "这台服务器的空间不够")
        with patch.object(server, "GATE", None):
            self.assertEqual(server.in_place("这台电脑的空间不够"), "这台电脑的空间不够")

    def test_other_sites_cannot_use_it(self):
        cookie = self.cookie()
        for origin, status in (("https://evil.example", 403), (f"http://127.0.0.1:{self.inside}", 200)):
            self.assertEqual(self.ask("POST", "/api/door/leave", {}, Cookie=cookie, Origin=origin)[0], status)
        self.assertEqual(self.ask("GET", "/api/screen", Cookie=cookie)[0], 401)  # it has left

    def test_another_password(self):
        cookie = self.cookie()
        change = {"old": self.password, "password": "short"}
        self.assertEqual(self.ask("POST", "/api/door/password", change, Cookie=cookie)[0], 400)
        self.assertEqual(self.ask("POST", "/api/door/password", {"old": "x", "password": "long enough"}, Cookie=cookie)[0], 400)
        status, _, headers = self.ask("POST", "/api/door/password", change | {"password": "long enough"}, Cookie=cookie)
        self.assertEqual(status, 200)
        self.assertEqual(self.ask("GET", "/api/screen", Cookie=cookie)[0], 401)
        self.assertEqual(self.ask("GET", "/api/screen", Cookie=headers["Set-Cookie"].partition(";")[0])[0], 200)

    def test_from_outside_it_is_encrypted(self):
        path = self.folder / "page.pem"
        door = hosted.OpenDoor(("127.0.0.1", 0), hosted.own_certificate(path))
        port = self.serve(door)
        if os.name != "nt":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with closing(socket.create_connection(("127.0.0.1", port))):  # says nothing, and keeps nobody waiting
            status, _, headers = self.ask("POST", "/api/door/enter", {"password": self.password}, encrypted=port,
                                          Origin=f"https://127.0.0.1:{port}")
            self.assertEqual(status, 200)
            self.assertIn("Secure", headers["Set-Cookie"])
        before = path.read_bytes()
        hosted.own_certificate(path)
        self.assertEqual(path.read_bytes(), before)

    def test_the_window(self):
        cookie = self.cookie()
        state = json.loads(self.ask("GET", "/api/screen", Cookie=cookie)[1])
        self.assertEqual((state["open"], state["service"]), (False, ""))
        self.assertEqual(self.ask("GET", "/api/screen/picture", Cookie=cookie)[0], 410)
        with patch.object(server, "request_token_maintenance", return_value={"running": True}) as started:
            asked = {"service_id": "nogizaka", "screen": {"width": 390, "height": 700}}
            self.assertEqual(self.ask("POST", "/api/token-maintenance/login", asked, Cookie=cookie)[0], 202)
        started.assert_called_once()
        self.assertEqual(self.screen.size, (390, 700))
        done = []
        with patch.object(self.screen, "act", done.append):
            self.ask("POST", "/api/screen", {"events": [{"type": "key", "key": "Tab"}]}, Cookie=cookie)
        self.assertEqual(done, [[{"type": "key", "key": "Tab"}]])
        self.ask("POST", "/api/screen", {"leave": True}, Cookie=cookie)
        self.assertTrue(self.screen.is_left)


class NoticeTests(unittest.TestCase):
    """Nobody sits in front of a server."""

    def told(self, telegram, chats, *notice):
        sent, queued = [], []
        with patch.object(server, "telegram_is_connected", return_value=telegram), \
                patch.object(server, "watcher_token_expiry_warning_notification", sent.append), \
                patch.object(server.QQ_BOT, "allowed", return_value=chats), \
                patch.object(server.QQ_BOT, "enqueue", lambda *what: queued.append((what[3][0]["text"], what[4]))):
            hosted.tell(*notice)
        return sent, queued

    def test_telegram_first_then_qq(self):
        group, alone = "bot:GroupMessage:G", "bot:FriendMessage:U"
        notice = ("记得说一声生日快乐！", "生日快乐", {"service": "nogizaka", "group": 1})
        text = "【生日快乐】\n记得说一声生日快乐！"
        self.assertEqual(self.told(True, [group], *notice), ([text], []))
        self.assertEqual(self.told(False, [group, alone], *notice), ([], [(text, [alone])]))
        self.assertEqual(self.told(False, [group], *notice), ([], [(text, [group])]))
        self.assertEqual(self.told(False, [], *notice), ([], []))

    def test_articles_are_passed_on_by_themselves(self):
        self.assertEqual(self.told(True, [], "x", "新博客", {"service": "nogizaka", "kind": "blog"}), ([], []))

    def test_what_goes_wrong_stays_here(self):
        with patch.object(server, "telegram_is_connected", side_effect=DownloadError("x")), patch("builtins.print"):
            hosted.tell("x")


ROUTES = """Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT
eth0\t00000000\t010200C0\t0003\t0\t0\t0\t00000000\t0\t0\t0
docker0\t000011AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0
br-2a8acc64dd6c\t000012AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0
eth0\t000200C0\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0
"""
NEIGHBOURS = """IP address       HW type     Flags       HW address            Mask     Device
192.0.2.1        0x1         0x2         02:42:c0:00:02:01     *        eth0
172.18.0.77      0x1         0x2         02:42:ac:12:00:4d     *        br-2a8acc64dd6c
172.17.0.9       0x1         0x0         00:00:00:00:00:00     *        docker0
"""


class NearbyTests(Folder):
    def test_only_containers_of_this_server_are_asked(self):
        for name, text in (("route", ROUTES), ("arp", NEIGHBOURS)):
            (self.folder / name).write_text(text, encoding="ascii")
        addresses = nearby.possible_addresses(self.folder)
        self.assertEqual(addresses[:3], ["127.0.0.1", "172.18.0.77", "172.17.0.1"])
        self.assertEqual({address.rpartition(".")[0] for address in addresses[1:]}, {"172.17.0", "172.18.0"})
        self.assertEqual(nearby.possible_addresses(self.folder / "nowhere"), ["127.0.0.1"])

    def test_the_one_that_is_the_plugin(self):
        with socket.create_server(("127.0.0.1", 0)) as other, socket.create_server(("127.0.0.1", 0)) as ours:
            ports = [other.getsockname()[1], ours.getsockname()[1]]
            asked = []

            def is_plugin(address, port):
                asked.append(port)
                return port == ports[1]

            self.assertEqual(nearby.find(is_plugin, ["127.0.0.1"], ports), ("127.0.0.1", ports[1]))
            self.assertEqual(asked, ports)
        self.assertIsNone(nearby.find(lambda *_: True, ["127.0.0.1"], ports))

    def test_the_link_searches_and_searches_again_when_it_has_moved(self):
        link, found, lines = qq_link.QqLink(lambda *_: {}), [("172.18.0.2", 6190)], []

        class Line:
            def __init__(self, host, port, secret):
                if (host, port) != found[0]:
                    raise ConnectionRefusedError
                lines.append((host, port))

        with patch.object(qq_link, "Line", Line), patch.object(qq_link.nearby, "find", lambda is_plugin: found[0] if found[0] else None):
            link._reach((qq_link.NEARBY, 6190, "00"))
            found[0] = ("172.18.0.5", 6191)
            link._reach((qq_link.NEARBY, 6190, "00"))
            self.assertEqual(link.near, ("172.18.0.5", 6191))
            found[0] = None
            with self.assertRaises(qq_link.NotFound) as nothing:
                link._reach((qq_link.NEARBY, 6190, "00"))
        self.assertIn("插件", qq_link.problem_with(nothing.exception, 6190))

    def test_on_a_server_astrbot_is_looked_for_until_another_place_is_given(self):
        settings = {"remote": "", "address": "1.2.3.4:6199", "copy": "all"}
        with patch.object(server.QQ_BOT, "setting", lambda name, usual="": settings.get(name, usual)):
            self.assertFalse(server.astrbot_is_near())
            with patch.object(server, "GATE", object()):
                self.assertEqual(server.qq_place()[:2], (qq_link.NEARBY, 6190))
                self.assertEqual(server.qq_copy_mode(), "off")
                settings["remote"] = "1"
                self.assertEqual(server.qq_place()[:2], ("1.2.3.4", 6199))
                self.assertEqual(server.qq_copy_mode(), "all")


class SecretTests(Folder):
    @unittest.skipIf(os.name == "nt", "there Windows keeps them")
    def test_secrets_open_only_with_the_key_beside_them(self):
        locked = secure_store.lock_up(b"token", self.folder)
        self.assertNotIn(b"token", locked)
        self.assertEqual(secure_store.unlock(locked, self.folder), b"token")
        self.assertEqual((self.folder / "secret.key").stat().st_mode & 0o777, 0o600)
        with tempfile.TemporaryDirectory() as elsewhere, self.assertRaises(secure_store.TokenStoreError):
            secure_store.unlock(locked, Path(elsewhere))


class ScreenTests(Folder):
    def test_only_what_a_hand_can_do(self):
        screen, done = virtual_screen.VirtualScreen(), []
        with patch.object(virtual_screen.VirtualScreen, "is_open", True), \
                patch.object(screen, "_tool", lambda *what, text="": done.append((*what, text) if text else what)):
            screen.act([
                {"type": "down", "x": 10.4, "y": -5}, {"type": "up", "x": 5000, "y": 20, "button": 2},
                {"type": "text", "text": "Pa$$ é"}, {"type": "key", "key": "Enter"}, {"type": "key", "key": "v", "control": True},
                {"type": "key", "key": "a", "control": True}, {"type": "key", "key": "F12"}, {"type": "down", "x": "?"},
                {"type": "wheel", "x": 1, "y": 1, "up": True}, "nonsense", {"type": "exec", "x": 1, "y": 1},
            ])
        self.assertEqual(done, [
            ("mousemove", "10", "0", "mousedown", "1"), ("mousemove", "1079", "20", "mouseup", "3"),
            ("type", "--delay", "12", "--file", "-", "Pa$$ é"), ("key", "Return"), ("key", "ctrl+a"),
            ("mousemove", "1", "1", "click", "4"),
        ])

    def test_it_closes_when_nobody_looks(self):
        clock = Clock()
        screen = virtual_screen.VirtualScreen(clock)
        screen.looked = clock.now
        self.assertFalse(screen.is_left)
        clock.now += virtual_screen.NOBODY_LOOKS + 1
        self.assertTrue(screen.is_left)

    def test_the_window_is_closed_like_a_user_does_it(self):
        """A browser that is ended has not written down the cookies of the sign-in."""
        screen = virtual_screen.VirtualScreen()
        capture = virtual_screen.ScreenCapture(Path("browser"), self.folder, threading.Event(), screen)

        class Window:
            left, killed = 2, False

            def poll(self):
                return None if self.left else 0

            def wait(self, timeout):
                if self.left:
                    raise subprocess.TimeoutExpired("browser", timeout)

            def kill(self):
                self.killed, self.left = True, 0

        capture.window = window = Window()

        def close_front():
            window.left -= 1

        with patch.object(screen, "close_front", close_front):
            capture._close_window()
        self.assertFalse(window.killed)
        capture.window = window = Window()
        with patch.object(screen, "close_front", lambda: None), patch.object(virtual_screen, "CLOSING_SECONDS", 0.01):
            capture._close_window()
        self.assertTrue(window.killed)

    @unittest.skipUnless(shutil.which("Xvfb") and shutil.which("xdotool"), "needs a screen in memory")
    def test_a_real_one(self):
        screen = virtual_screen.VirtualScreen()
        screen.wanted_size(400, 300)
        environment = screen.open()
        self.addCleanup(screen.close)
        self.assertEqual(environment["DISPLAY"], screen.display)
        name, picture = screen.picture()
        self.assertTrue(picture.startswith(b"\xff\xd8"))
        began = time.monotonic()
        self.assertIsNone(screen.picture(name, wait=0.3))
        self.assertGreater(time.monotonic() - began, 0.25)
        screen.close()
        self.assertFalse(screen.is_open)


class InstallerTests(unittest.TestCase):
    def test_the_command_in_the_program_is_the_one_in_the_guide(self):
        guide = (ROOT / "hosting" / "README.md").read_text("utf-8")
        script = (ROOT / "ui" / "hosted.js").read_text("utf-8")
        line = script.partition('INSTALL_LINE = "')[2].partition('"')[0]
        self.assertIn(line, guide)
        self.assertIn(line.split()[2], (ROOT / "hosting" / "install.sh").read_text("utf-8"))

    @unittest.skipUnless(shutil.which("bash") and os.name != "nt", "needs bash")
    def test_the_scripts_can_be_read(self):
        for name in ("install.sh", "manage.sh", "start.sh"):
            path = ROOT / "hosting" / name
            self.assertNotIn(b"\r", path.read_bytes(), name)
            self.assertEqual(subprocess.run(["bash", "-n", path], capture_output=True).returncode, 0, name)
            if name != "start.sh":
                self.assertTrue(os.access(path, os.X_OK), name)


if __name__ == "__main__":
    unittest.main()
