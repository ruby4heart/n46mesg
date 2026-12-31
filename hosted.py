"""sakamichimsg on a server that runs day and night, without a window and without Windows.

    python hosted.py run        the program; hosting/start.sh calls it
    python hosted.py password   another password for the page

It receives and passes on the same as on a computer.  What differs is all here
and in the four modules it uses: the page asks for a password (gate.py), the
sign-in opens on a screen in memory that is shown in the page
(virtual_screen.py), an AstrBot on the same server is found without an address
(nearby.py), and reminders go to Telegram or QQ, as nobody sits in front of it.
"""

from __future__ import annotations

import argparse
import os
import signal
import ssl
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import server
from answering.basics import is_private
from app_paths import DATA_ROOT
from gate import Gate
from nogizaka_downloader import DownloadError
from virtual_screen import VirtualScreen


PORT = 5246  # another one than on a computer, so that both can be open there side by side
OPEN_PORT = 5247
SLOWEST = 60  # a visitor from outside who sends nothing for this long is not waited for
# Messages and articles are passed on already, where the user has chosen that; a finished ZIP waits on the page.
PASSED_ON = {"kind", "article", "pack"}


def own_certificate(path: Path) -> ssl.SSLContext:
    """Made here once.  A browser warns of it, as nobody vouches for it, but what is sent is encrypted."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    try:
        context.load_cert_chain(path)
    except (OSError, ssl.SSLError):
        _make_certificate(path)
        context.load_cert_chain(path)
    return context


def _make_certificate(path: Path) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "sakamichimsg")])
    now = datetime.now(timezone.utc)
    certificate = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=2)).not_valid_after(now + timedelta(days=3650))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("sakamichimsg")]), critical=False)
        .sign(key, hashes.SHA256())
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        file.write(certificate.public_bytes(serialization.Encoding.PEM))


class OpenDoor(server.LocalHttpServer):
    """The same page for everybody who knows the address, but only encrypted."""

    def __init__(self, address: tuple[str, int], context: ssl.SSLContext) -> None:
        self.context = context
        super().__init__(address, server.Handler)

    def get_request(self) -> tuple[Any, Any]:
        line, where = self.socket.accept()
        line.settimeout(SLOWEST)
        # The greeting is left to the thread of this visitor, or one could keep all others waiting.
        return self.context.wrap_socket(line, server_side=True, do_handshake_on_connect=False), where

    def handle_error(self, request: Any, client_address: Any) -> None:
        if not isinstance(sys.exception(), (ssl.SSLError, TimeoutError)):
            super().handle_error(request, client_address)


def tell(text: str, title: str = "", place: dict[str, Any] | None = None) -> None:
    """What would be a notification on a computer; the work of the caller goes on whatever happens."""
    if place and PASSED_ON & place.keys():
        return
    words = f"【{title}】\n{text}" if title else text
    try:
        if server.telegram_is_connected():
            server.watcher_token_expiry_warning_notification(words)
        else:
            tell_in_qq(words)
    except (DownloadError, OSError, ValueError) as exc:
        print(f"没能把提醒发出去：{exc}")


def tell_in_qq(words: str) -> None:
    """To the user alone where that is possible."""
    chats = server.QQ_BOT.allowed()
    alone = [chat for chat in chats if is_private(chat)]
    if chats:
        server.QQ_BOT.enqueue(f"notice:{time.time_ns()}", "", time.time(), [{"kind": "text", "text": words}], alone or chats)


def tell_to_sign_in(words: str) -> None:
    """Telegram has been told of it by the watcher itself."""
    if not server.telegram_is_connected():
        tell_in_qq(words.replace("打开程序", "打开服务器上的网页"))


def run() -> int:
    port = int(os.environ.get("SAKAMICHIMSG_PORT") or PORT)
    server.GATE = Gate(DATA_ROOT / "state" / "door.json")
    server.SCREEN = VirtualScreen()
    if not server.GATE.has_password:
        print("还没有密码。用这一句生成一个：python hosted.py password")
    service, outside = server.LocalService(port=port), None
    try:
        service.start(watch=True)
        if os.environ.get("SAKAMICHIMSG_OPEN") == "1":
            outside = OpenDoor(("0.0.0.0", port + 1), own_certificate(DATA_ROOT / "state" / "page.pem"))
            threading.Thread(target=outside.serve_forever, name="open-door", daemon=True).start()
            print(f"也可以从外面打开：https://服务器的IP:{port + 1}/")
    except (server.ServiceStartError, OSError) as exc:
        print(exc)
        service.stop()
        return 2
    server.DESKTOP_NOTICE = tell
    server.get_background_watcher().sign_in_needed = tell_to_sign_in
    server.get_blog_manager().new_articles = server.announce_articles
    ended = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: ended.set())
    while service.thread and service.thread.is_alive() and not ended.wait(1):
        pass
    print("正在停止…")
    server.DESKTOP_NOTICE = None
    server.SCREEN.leave()
    if outside:
        outside.shutdown()
        outside.server_close()
    service.stop()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="在服务器上 24 小时运行 sakamichimsg")
    parser.add_argument("what", nargs="?", default="run", choices=("run", "password"))
    if parser.parse_args().what == "password":
        print(Gate(DATA_ROOT / "state" / "door.json").set_password())
        return 0
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
