"""The program and the plugin on another machine, over a real encrypted connection.

The plugin's side needs what AstrBot brings along (aiohttp and cryptography);
without them only the program's own part is tested.
"""

import asyncio
import importlib.util
import io
import json
import os
import socket
import struct
import tempfile
import threading
import time
import unittest
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import qq_bot
import qq_link
import server
from answering import basics
from nogizaka_downloader import DownloadError


HERE = Path(__file__).resolve().parent.parent / "astrbot-plugin"
SECRET = "5a" * 32
GROUP = "qqbot:GroupMessage:G1"
PLUGIN = {"version": "1.1.1", "robots": [{"id": "qqbot", "name": "qq_official"}]}
WITH_ASTRBOT = all(importlib.util.find_spec(name) for name in ("aiohttp", "cryptography"))


def until(check, what, seconds=15):
    end = time.monotonic() + seconds
    while not (found := check()):
        if time.monotonic() > end:
            raise AssertionError(f"waited in vain: {what}")
        time.sleep(0.02)
    return found


class AddressTests(unittest.TestCase):
    def test_what_people_type(self):
        for text, place in (
            ("1.2.3.4", ("1.2.3.4", 6190)), (" bot.example.com：7000 ", ("bot.example.com", 7000)),
            ("http://1.2.3.4:6185/#/plugins", ("1.2.3.4", 6185)), ("[2001:db8::1]:7000", ("2001:db8::1", 7000)), ("localhost", ("localhost", 6190)),
        ):
            self.assertEqual(qq_link.split_address(text), place)
            self.assertEqual(qq_link.split_address(qq_link.in_words(*place)), place)
        for text in ("", "server", "1.2.3.4:port", "1.2.3.4:70000", "http://"):
            with self.assertRaises(DownloadError):
                qq_link.split_address(text)

    def test_the_port_of_the_page_of_astrbot_is_refused(self):
        for text in ("1.2.3.4:6185", "http://bot.example.com:6185/#/extension"):
            with self.assertRaisesRegex(DownloadError, "网页的端口"):
                qq_link.chosen_address(text)
        self.assertEqual(qq_link.chosen_address("1.2.3.4"), ("1.2.3.4", 6190))
        self.assertEqual(qq_link.split_address("1.2.3.4:6185"), ("1.2.3.4", 6185))  # saved by 1.17.0

    def test_the_file_for_another_machine_carries_the_secret(self):
        def files(link):
            with zipfile.ZipFile(io.BytesIO(qq_bot.plugin_archive(HERE, link))) as archive:
                return {name.rpartition("/")[2]: archive.read(name) for name in archive.namelist()}

        self.assertNotIn("link.json", files(None))
        self.assertEqual(json.loads(files({"port": 6190, "secret": SECRET})["link.json"]), {"port": 6190, "secret": SECRET})
        self.assertIn("link.py", files(None))

    def test_what_went_wrong_in_words(self):
        for exc, words in (
            (ConnectionRefusedError(), "没有在 7000 端口上等待"), (TimeoutError(), "放行 TCP 7000 端口"),
            (ValueError(), "别的程序"), (qq_link.Refused(qq_link.OTHER_PLUGIN), "重新保存"), (OSError(), "断了"),
        ):
            self.assertIn(words, qq_link.problem_with(exc, 7000))

    def told_about(self, handle):
        """What the user reads when this answers at the port."""
        waiting = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(waiting.close)

        def serve():
            while True:
                try:
                    line, _ = waiting.accept()
                    with line:
                        handle(line)
                except OSError:
                    if waiting.fileno() < 0:
                        return

        threading.Thread(target=serve, daemon=True).start()
        port = waiting.getsockname()[1]
        with self.assertRaises(qq_link.Stranger) as caught:
            qq_link.Line("127.0.0.1", port, SECRET)
        return qq_link.problem_with(caught.exception, port).replace(str(port), "PORT")

    def test_a_port_that_leads_to_a_page(self):
        def page(line):
            line.recv(4096)
            line.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")

        def page_that_hangs_up(line):
            if line.recv(4096).startswith(b"GET /"):
                line.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")

        for handle in (page, page_that_hangs_up):
            told = self.told_about(handle)
            self.assertIn("通到了一个网页", told)
            self.assertIn("不能写 PORT:6185", told)
        self.assertIn("只写 IP", qq_link.problem_with(qq_link.Stranger(ValueError(), True), 6185))

    def test_a_port_with_nobody_behind_it(self):
        """Docker takes the connection and ends it when nothing listens inside."""
        def reset(line):
            line.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii" if os.name != "nt" else "hh", 1, 0))

        for handle in (lambda line: None, lambda line: line.recv(4096), reset):
            told = self.told_about(handle)
            self.assertIn("一连上就断开", told)
            self.assertIn("PORT:PORT", told)

    def test_a_port_with_something_else(self):
        def ssh(line):
            line.sendall(b"SSH-2.0-OpenSSH_9.6\r\n")
            line.recv(4096)

        self.assertIn("别的程序", self.told_about(ssh))


class QueueTests(unittest.TestCase):
    def test_what_never_arrived_is_sent_again(self):
        with tempfile.TemporaryDirectory() as folder:
            queue = qq_bot.QqBotQueue(Path(folder) / "qq.sqlite3")
            queue.request_chat(GROUP, "", "qq_official", "group")
            queue.change_chat(GROUP, "on")
            queue.enqueue("m1", "佐倉", time.time(), basics.message_parts("一", None, "text"))
            first = queue.next_job(0, PLUGIN)
            queue.received(None)  # the plugin has just been started and may have had it
            self.assertEqual(queue.status()["records"][0]["status"], "sending")
            queue.received(first["id"])
            self.assertEqual(queue.status()["records"][0]["status"], "sending")
            queue.received(first["id"] - 1)
            self.assertEqual(queue.next_job(0, PLUGIN)["id"], first["id"])

    def test_the_secret_stays_the_same(self):
        with tempfile.TemporaryDirectory() as folder:
            queue = qq_bot.QqBotQueue(Path(folder) / "qq.sqlite3")
            self.assertEqual(queue.setting("remote", "0"), "0")
            self.assertFalse(queue.path.exists())  # only looking leaves nothing behind
            self.assertEqual((len(queue.secret), queue.secret), (64, qq_bot.QqBotQueue(queue.path).secret))


class Server:
    """The plugin's side in a loop of its own, the way AstrBot runs it."""

    def __init__(self, folder, secret=SECRET, port=0):
        spec = importlib.util.spec_from_file_location("plugin_link", HERE / "link.py")
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.link = self.module.Link(port, secret, folder)
        self.do(self.link.start())
        # Asked for any port, Windows gives IPv6 another one than IPv4.
        self.port = next(port for host, port, *_ in self.link.runner.addresses if ":" not in host)

    def do(self, work, seconds=20):
        return asyncio.run_coroutine_threadsafe(work, self.loop).result(seconds)

    def later(self, work):
        return asyncio.run_coroutine_threadsafe(work, self.loop)

    def stop(self):
        self.do(self.link.stop())
        self.do(asyncio.sleep(0.05))  # the connections say goodbye
        self.loop.call_soon_threadsafe(self.loop.stop)
        until(lambda: not self.loop.is_running(), "the loop to end")
        self.loop.close()


@unittest.skipUnless(WITH_ASTRBOT, "aiohttp and cryptography come with AstrBot")
class LinkTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.server = Server(self.folder)
        self.addCleanup(lambda: self.server.stop())
        self.asked = []
        self.answers = {}
        self.link = qq_link.QqLink(self.answer)
        self.addCleanup(self.link.stop)
        patcher = patch.object(qq_link, "PAUSES", (0.05, 0.1, 0.2))
        patcher.start()
        self.addCleanup(patcher.stop)

    def answer(self, action, body, still_there):
        self.asked.append((action, body))
        found = self.answers.get(action, {"ok": True})
        if isinstance(found, Exception):
            raise found
        return found(body, still_there) if callable(found) else found

    def connect(self, secret=SECRET):
        self.link.start(("127.0.0.1", self.server.port, secret))

    def test_questions_answers_and_files(self):
        self.connect()
        until(lambda: self.link.connected, "connected")
        self.assertEqual(self.server.do(self.server.link.call("command", {"text": "最新 ひより"}, 5)), {"ok": True})
        self.assertEqual(self.asked, [("command", {"text": "最新 ひより"})])
        big = self.folder / "video.mp4"
        big.write_bytes(bytes(range(256)) * 12_000)
        self.answers["file"] = big
        self.server.do(self.server.link.call("file", {}, 10, str(self.folder / "there.mp4")))
        self.assertEqual((self.folder / "there.mp4").read_bytes(), big.read_bytes())
        self.answers["file"] = self.folder / "gone.jpg"
        self.assertIn("不在", self.server.do(self.server.link.call("file", {}, 10, str(self.folder / "x")))["error"])
        self.answers["command"] = DownloadError("没有这位成员")
        self.assertEqual(self.server.do(self.server.link.call("command", {}, 5)), {"error": "没有这位成员"})
        self.answers["command"] = RuntimeError(r"C:\Users\somebody")
        self.assertNotIn("Users", self.server.do(self.server.link.call("command", {}, 5))["error"])

    def test_several_questions_at_once(self):
        self.answers["next"] = lambda body, still_there: time.sleep(0.6) or {"job": None}
        self.connect()
        until(lambda: self.link.connected, "connected")
        waiting = self.server.later(self.server.link.call("next", {}, 5))
        started = time.monotonic()
        self.server.do(self.server.link.call("command", {}, 5))
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertEqual(waiting.result(5), {"job": None})

    def test_a_plugin_with_another_secret_is_told_nothing(self):
        self.connect("a5" * 32)
        until(lambda: self.link.problem, "a problem")
        self.assertIn("重新保存", self.link.problem)
        self.assertFalse(self.server.link.here)
        self.assertEqual(self.asked, [])

    def test_somebody_in_between_is_noticed(self):
        """It passes on what the real plugin says, but has another certificate."""
        with tempfile.TemporaryDirectory() as other:
            between = Server(Path(other))
            self.addCleanup(between.stop)
            between.link.fingerprint = self.server.link.fingerprint
            self.link.start(("127.0.0.1", between.port, SECRET))
            until(lambda: self.link.problem, "a problem")
            self.assertFalse(self.link.connected)

    def test_nobody_gets_in_without_the_secret(self):
        import http.client
        import ssl

        context = ssl._create_unverified_context()
        for method, path in (("GET", "/calls"), ("POST", "/answer/1")):
            for value in ("", "Bearer x", f"Bearer {self.server.module.proof(SECRET, 'program', 'other')}"):
                line = http.client.HTTPSConnection("127.0.0.1", self.server.port, context=context, timeout=5)
                line.request(method, path, headers={"Authorization": value})
                self.assertEqual(line.getresponse().status, 403)
                line.close()

    def test_another_program_at_that_port(self):
        import http.server

        other = http.server.HTTPServer(("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
        threading.Thread(target=other.serve_forever, daemon=True).start()
        self.addCleanup(other.server_close)
        self.addCleanup(other.shutdown)
        self.link.start(("127.0.0.1", other.server_port, SECRET))
        with patch.object(http.server.SimpleHTTPRequestHandler, "log_message", lambda *_: None):
            until(lambda: self.link.problem, "a problem")
        self.assertIn("通到了一个网页", self.link.problem)

    def test_a_plugin_that_was_started_again(self):
        self.connect()
        until(lambda: self.link.connected, "connected")
        port, certificate = self.server.port, self.server.link.fingerprint
        self.server.stop()
        until(lambda: not self.link.connected, "gone")
        self.assertIn("没有在", self.link.problem)
        self.server = Server(self.folder, port=port)
        self.assertEqual(self.server.link.fingerprint, certificate)
        until(lambda: self.link.connected, "connected again")
        self.assertEqual(self.server.do(self.server.link.call("command", {}, 5)), {"ok": True})

    def test_a_program_that_was_started_again(self):
        """The plugin does not wait for an answer that cannot come any more."""
        self.answers["next"] = lambda body, still_there: until(lambda: not still_there(), "the end") and {"job": None}
        self.connect()
        until(lambda: self.link.connected, "connected")
        waiting = self.server.later(self.server.link.call("next", {}, 30))
        until(lambda: self.asked, "asked")
        self.link.stop()
        until(lambda: not (self.link.thread and self.link.thread.is_alive()), "stopped", 5)
        self.connect()
        with self.assertRaises(ConnectionError):
            waiting.result(5)

    def test_an_answer_whose_receipt_was_lost_counts_once(self):
        self.connect()
        until(lambda: self.link.connected, "connected")
        ask, lost = qq_link.Line.ask, []

        def flaky(line, method, path, body=None):
            found = ask(line, method, path, body)
            if path.startswith("/answer") and not lost:
                lost.append(found)
                raise ConnectionResetError
            return found

        self.answers["next"] = {"job": {"id": 7}}
        with patch.object(qq_link.Line, "ask", flaky):
            self.assertEqual(self.server.do(self.server.link.call("next", {}, 5)), {"job": {"id": 7}})
            time.sleep(0.5)
        self.assertEqual([action for action, _ in self.asked], ["next"])  # and no "untaken"

    def test_a_job_that_comes_too_late_goes_back(self):
        self.answers["next"] = lambda body, still_there: time.sleep(0.5) or {"job": {"id": 7}}
        self.connect()
        until(lambda: self.link.connected, "connected")
        with self.assertRaises(TimeoutError):
            self.server.do(self.server.link.call("next", {}, 0.2))
        until(lambda: ("untaken", {"id": 7}) in self.asked, "given back")

    def test_a_program_that_has_just_gone_is_not_waited_for(self):
        self.connect()
        until(lambda: self.link.connected, "connected")
        self.answers["command"] = lambda body, still_there: time.sleep(0.8) or {"ok": True}
        self.assertEqual(self.server.do(self.server.link.call("command", {}, 10, patience=0.5)), {"ok": True})  # slow, but there
        self.link.stop()
        until(lambda: not (self.link.thread and self.link.thread.is_alive()), "stopped", 5)
        self.assertTrue(self.server.link.here)  # it may come back in a moment
        started = time.monotonic()
        with self.assertRaises(ConnectionError):
            self.server.do(self.server.link.call("command", {}, 10, patience=0.5))
        self.assertLess(time.monotonic() - started, 5)

    def test_a_computer_that_fell_asleep_is_not_waited_for(self):
        """It took the question, as far as can be seen here, and never comes back."""
        with closing(qq_link.Line("127.0.0.1", self.server.port, SECRET)) as line:
            asked = []
            thread = threading.Thread(target=lambda: asked.append(line.ask("GET", "/calls?wait=10&session=1")))
            thread.start()
            until(lambda: self.server.link.poll, "a connection")
            started = time.monotonic()
            with self.assertRaises(ConnectionError):
                self.server.do(self.server.link.call("command", {}, 10, patience=0.5))
            self.assertLess(time.monotonic() - started, 5)
            thread.join(5)
            self.assertEqual(asked[0][1]["action"], "command")
        self.assertFalse(self.server.link.here)  # so the next question need not wait at all

    def test_bytes_arrive_as_a_file(self):
        self.answers["file"] = b"\x00small photo" * 1000
        self.connect()
        until(lambda: self.link.connected, "connected")
        self.server.do(self.server.link.call("file", {}, 10, str(self.folder / "photo.jpg")))
        self.assertEqual((self.folder / "photo.jpg").read_bytes(), self.answers["file"])

    def test_without_the_program(self):
        with self.assertRaises(ConnectionError):
            self.server.do(self.server.link.call("command", {}, 5))
        self.connect()
        until(lambda: self.server.link.here, "here")
        self.link.stop()
        until(lambda: not (self.link.thread and self.link.thread.is_alive()), "stopped", 5)


@unittest.skipUnless(WITH_ASTRBOT, "aiohttp and cryptography come with AstrBot")
class WholeWayTests(unittest.TestCase):
    """From a message to the plugin on the other machine, with the program's own code."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        archive = self.root / "nogizaka" / "group-7"
        (archive / "media").mkdir(parents=True)
        (archive / "metadata").mkdir()
        self.group = {"id": 7, "name": "佐倉 ひより"}
        now = server.format_timestamp(datetime.now(tz=timezone.utc))
        self.message = {"id": 1, "type": "picture", "text": "写真", "file": "https://example.com/a.jpg", "published_at": now, "updated_at": now}
        (archive / "group.json").write_text(json.dumps(self.group), encoding="utf-8")
        (archive / "metadata" / "1.json").write_text(json.dumps(self.message), encoding="utf-8")
        (archive / "media" / "1_file.jpg").write_bytes(b"jpeg")
        (self.root / "private.txt").write_text("private")
        self.link = qq_link.QqLink(lambda *values: server.answer_remote_plugin(*values))
        for name, value in (
            ("QQ_BOT", qq_bot.QqBotQueue(self.root / "qq.sqlite3")), ("QQ_LINK", self.link), ("DOWNLOAD_ROOT", self.root),
            ("LIBRARY", server.MessageLibrary(self.root, self.root / "reader.json", None)), ("LOCAL_CONFIG_PATH", self.root / "config.local.json"),
            ("DESKTOP_NOTICE", None), ("OFFERED", {}),
        ):
            patcher = patch.object(server, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.link.stop)

    def test_trying_again_does_not_wait_for_the_end_of_the_pause(self):
        with socket.create_server(("127.0.0.1", 0)) as free:
            port = free.getsockname()[1]
        with patch.object(qq_link, "PAUSES", (60,)):
            server.change_qq_settings({"remote": True, "address": f"127.0.0.1:{port}"})
            wait, resting = self.link.wake.wait, threading.Event()
            with patch.object(self.link.wake, "wait", lambda seconds: (self.link.wake.is_set() or resting.set(), wait(seconds))):
                self.link.try_now()
                self.assertTrue(resting.wait(20))  # Windows takes its time to refuse a connection
            there = Server(self.root / "astrbot", server.QQ_BOT.secret, port)
            self.addCleanup(there.stop)
            time.sleep(0.3)
            self.assertFalse(self.link.connected)
            self.assertFalse(server.change_qq_settings({"send_media": True})["reached"])
            server.change_qq_settings({"again": True})
            until(lambda: self.link.connected, "connected", 5)
            self.assertEqual(server.qq_status()["link_problem"], "")

    def test_from_the_settings_to_the_delivery(self):
        with self.assertRaises(DownloadError):
            server.change_qq_settings({"remote": True}) and server.saved_qq_plugin()
        self.there = Server(self.root / "astrbot", server.QQ_BOT.secret)
        self.addCleanup(self.there.stop)
        status = server.change_qq_settings({"address": f"127.0.0.1:{self.there.port}"})
        self.assertEqual((status["remote"], status["connected"]), (True, False))
        with zipfile.ZipFile(io.BytesIO(server.saved_qq_plugin())) as archive:
            self.assertEqual(json.loads(archive.read(f"{qq_bot.PLUGIN_NAME}/link.json")), {"port": self.there.port, "secret": server.QQ_BOT.secret})
        until(lambda: self.link.connected, "connected")
        call = lambda action, body, target="": self.there.do(self.there.link.call(action, body, 10, target))
        words = {"umo": GROUP, "platform": "qq_official", "scene": "group", "name": "群"}
        self.assertIn("允许", call("command", words | {"text": "订阅"})["parts"][0]["text"])
        server.change_qq_settings({"umo": GROUP, "action": "on"})
        server.queue_for_qq("nogizaka", self.group, self.message)
        job = call("next", {"wait": 5, "plugin": PLUGIN, "got": None})["job"]
        self.assertEqual((job["kind"], job["path"], job["url"]), ("photo", "", "/archive/nogizaka/group-7/media/1_file.jpg"))
        call("file", {"url": job["url"]}, str(self.root / "arrived.jpg"))
        self.assertEqual((self.root / "arrived.jpg").read_bytes(), b"jpeg")
        self.assertIn("error", call("file", {"url": "/archive/private.txt"}, str(self.root / "no")))
        call("result", {"id": job["id"], "ok": True})
        self.assertEqual(server.qq_status()["records"][0]["status"], "sent")
        self.assertTrue(server.qq_status()["connected"])
        server.change_qq_settings({"remote": False})
        until(lambda: not (self.link.thread and self.link.thread.is_alive()), "the connection closed", 5)
        self.assertFalse(self.link.connected)


if __name__ == "__main__":
    unittest.main()
