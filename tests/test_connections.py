import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import Request

import connections


class Server(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    opened = 0
    hang_up = False  # closes the connection without telling

    def setup(self):
        super().setup()
        Server.opened += 1

    def log_message(self, *_):
        pass

    def do_GET(self):
        body = f"{self.path} {self.headers['X-Name']}".encode()
        status = int(self.path[1:4]) if self.path[1:4].isdigit() else 200
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/moved")
        self.send_header("Content-Length", str(len(body) + (5 if self.path == "/short" else 0)))
        self.end_headers()
        self.wfile.write(body)
        if self.path == "/short" or Server.hang_up:
            self.close_connection = True


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        Server.opened, Server.hang_up = 0, False
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.lines = connections.Lines()
        self.addCleanup(lambda: [line.close() for lines in self.lines.idle.values() for _, line in lines])
        direct = patch.object(connections, "getproxies", return_value={})
        direct.start()
        self.addCleanup(direct.stop)

    def get(self, path, size=None):
        request = Request(f"http://127.0.0.1:{self.server.server_port}{path}", headers={"X-Name": "a"})
        with self.lines.open(request, timeout=5) as answer:
            data = b""
            while size and (part := answer.read(size)):
                data += part
            return data or answer.read()

    def test_several_requests_share_a_connection(self):
        self.assertEqual(self.get("/one?x=1"), b"/one?x=1 a")
        self.assertEqual(self.get("/two", 3), b"/two a")
        with self.assertRaises(HTTPError) as caught:
            self.get("/404")
        self.assertEqual((caught.exception.code, caught.exception.read()), (404, b"/404 a"))
        self.assertEqual(self.get("/three"), b"/three a")
        self.assertEqual(Server.opened, 1)

    def test_a_connection_that_was_closed_meanwhile_is_replaced(self):
        Server.hang_up = True
        self.assertEqual([self.get("/one"), self.get("/two")], [b"/one a", b"/two a"])
        self.assertEqual(Server.opened, 2)

    def test_an_old_connection_is_not_trusted(self):
        self.get("/one")
        with patch.object(connections, "IDLE_SECONDS", 0):
            self.get("/two")
        self.assertEqual(Server.opened, 2)

    def test_moved_addresses_are_followed(self):
        self.assertTrue(self.get("/302").startswith(b"/moved"))

    def test_an_answer_that_ends_too_early_is_an_error(self):
        for size in (None, 4):
            with self.subTest(size=size), self.assertRaises(URLError):
                self.get("/short", size)

    def test_nobody_answers(self):
        self.server.shutdown()
        self.server.server_close()
        with self.assertRaises(URLError):
            self.get("/one")

    def test_the_proxy_of_windows_is_used(self):
        with patch.object(connections, "getproxies", return_value={"https": "http://me:p%40ss@10.0.0.1:7890"}):
            self.assertEqual(self.lines._proxy("https", "example.com"), "me:p%40ss@10.0.0.1:7890")
        line = self.lines._connect(("https", "example.com", "me:p%40ss@10.0.0.1:7890"), 5)
        self.assertEqual((line.host, line.port, line._tunnel_host), ("10.0.0.1", 7890, "example.com"))
        self.assertEqual(line._tunnel_headers["Proxy-Authorization"], "Basic bWU6cEBzcw==")


if __name__ == "__main__":
    unittest.main()
