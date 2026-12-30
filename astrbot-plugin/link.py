"""Lets the program come to this machine when AstrBot runs somewhere else.

The program sits behind the router of somebody's home and cannot be called.  So
it calls here, over an encrypted connection, and asks what there is to do; what
it is asked and what it answers are the same as between two programs on one
computer.  The secret came with the plugin file, and both sides have to know it.
"""

import asyncio
import datetime
import hashlib
import hmac
import json
import os
import secrets
import ssl
import time
from collections import deque
from pathlib import Path

from aiohttp import web

GONE_SECONDS = 45  # without a word from the program
LONGEST_WAIT = 30


class NotHere(ConnectionError):
    """The program is not connected."""


def proof(secret: str, who: str, *parts: str) -> str:
    return hmac.new(bytes.fromhex(secret), "|".join((who, *parts)).encode(), hashlib.sha256).hexdigest()


def own_certificate(path: Path) -> tuple[ssl.SSLContext, str]:
    """A certificate for this plugin alone, made once; and its fingerprint."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    try:
        context.load_cert_chain(path)
    except (OSError, ssl.SSLError):
        make_certificate(path)
        context.load_cert_chain(path)
    text = path.read_text("ascii")
    certificate = text[text.index("-----BEGIN CERTIFICATE-----"):]
    return context, hashlib.sha256(ssl.PEM_cert_to_DER_cert(certificate)).hexdigest()


def make_certificate(path: Path) -> None:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "sakamichimsg")])
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=2)).not_valid_after(now + datetime.timedelta(days=36500))
        .sign(key, hashes.SHA256())
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
        file.write(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ))
        file.write(certificate.public_bytes(serialization.Encoding.PEM))


def answer(values: dict, status: int = 200) -> web.Response:
    return web.Response(text=json.dumps(values, ensure_ascii=False), status=status, content_type="application/json")


class Link:
    def __init__(self, port: int, secret: str, folder: Path, ports: list[int] | None = None):
        self.port = port
        self.ports = ports or [port]  # on the same machine the program looks at all of them
        self.secret = secret
        self.folder = folder
        self.runner: web.AppRunner | None = None
        self.fingerprint = ""
        self.calls: deque[dict] = deque()  # not told to the program yet
        self.open: dict[str, tuple[asyncio.Future, str]] = {}
        self.visits = 0  # how often the program has asked what there is to do
        self.told: dict[str, int] = {}  # on which visit it was given a call
        self.taken: deque[str] = deque(maxlen=100)
        self.poll: asyncio.Future | None = None
        self.seen = float("-inf")
        self.session = ""

    async def start(self):
        if self.runner:
            return
        context, self.fingerprint = own_certificate(self.folder / "link.pem")
        app = web.Application(client_max_size=1 << 20)
        app.add_routes([
            web.post("/hello", self._hello), web.get("/calls", self._calls), web.post("/answer/{id}", self._answer),
        ])
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=2)
        await runner.setup()
        try:
            for port in self.ports:
                try:
                    await web.TCPSite(runner, None, port, ssl_context=context).start()
                    self.port = port
                    break
                except OSError:
                    if port == self.ports[-1]:
                        raise
        except BaseException:
            await runner.cleanup()
            raise
        self.runner = runner

    async def stop(self):
        if self.poll and not self.poll.done():
            self.poll.set_result(None)
        if self.runner:
            await self.runner.cleanup()
            self.runner = None

    @property
    def here(self) -> bool:
        """Whether the program is connected."""
        return bool(self.poll and not self.poll.done()) or time.monotonic() - self.seen < GONE_SECONDS

    async def call(self, action: str, body: dict, timeout: float, target: str = "", patience: float = 0) -> dict:
        """Ask the program; a file it sends is written to the target.

        A program that is there takes a call at once and comes back for the next
        one.  With some patience only so many seconds are waited for that: a
        computer that has fallen asleep did not say goodbye.
        """
        if not self.here:
            raise NotHere("电脑上的程序没有连接")
        call_id, waiting = secrets.token_hex(8), asyncio.get_running_loop().create_future()
        self.open[call_id] = (waiting, target)
        self.calls.append({"id": call_id, "action": action, "body": body})
        if self.poll and not self.poll.done():
            self.poll.set_result(None)
        try:
            if patience:
                await asyncio.wait([waiting], timeout=patience)
                if not waiting.done() and self.visits <= self.told.get(call_id, float("inf")):
                    self.calls = deque(call for call in self.calls if call["id"] != call_id)
                    self.seen = float("-inf")  # the next one need not wait, unless it has come back
                    raise NotHere("电脑上的程序没有回应")
            return await asyncio.wait_for(waiting, timeout)
        finally:
            del self.open[call_id]
            self.told.pop(call_id, None)

    # -- what the program does -----------------------------------------------

    async def _hello(self, request: web.Request) -> web.Response:
        """Shows that this is the plugin the program knows, without showing the secret."""
        try:
            nonce = str((await request.json())["nonce"])[:64]
        except (ValueError, KeyError, TypeError):
            return answer({"error": "?"}, 400)
        mine = secrets.token_hex(16)
        return answer({"nonce": mine, "proof": proof(self.secret, "astrbot", self.fingerprint, nonce, mine)})

    def _is_program(self, request: web.Request) -> bool:
        wanted = f"Bearer {proof(self.secret, 'program', self.fingerprint)}"
        return hmac.compare_digest(request.headers.get("Authorization", "").encode(), wanted.encode())

    async def _calls(self, request: web.Request) -> web.Response:
        """What there is to do, waiting for it if there is nothing yet."""
        if not self._is_program(request):
            return answer({"error": "密钥不对"}, 403)
        if self.poll and not self.poll.done():
            self.poll.set_result(None)  # an earlier connection that was lost
        self.seen, self.visits = time.monotonic(), self.visits + 1
        if (session := request.query.get("session", "")) != self.session:
            self.session = session
            self._forget_former()
        try:
            wait = min(max(float(request.query.get("wait", 0)), 0), LONGEST_WAIT)
        except ValueError:
            wait = 0
        if not self._waiting_call() and wait:
            self.poll = asyncio.get_running_loop().create_future()
            await asyncio.wait([self.poll], timeout=wait)
            if not self.poll.done():
                self.poll.set_result(None)
        gone = request.transport is None or request.transport.is_closing()
        if gone or not self._waiting_call():
            return answer({})
        call = self.calls.popleft()
        self.seen, self.told[call["id"]] = time.monotonic(), self.visits
        return answer(call)

    def _forget_former(self) -> None:
        """The program was started again and knows nothing of what it was asked before."""
        untold = {call["id"] for call in self.calls}
        for call_id, (waiting, _) in self.open.items():
            if call_id not in untold and not waiting.done():
                waiting.set_exception(NotHere("电脑上的程序刚刚重新连接，请再试一次"))

    def _waiting_call(self) -> bool:
        while self.calls and self.calls[0]["id"] not in self.open:
            self.calls.popleft()  # nobody waits for the answer any more
        return bool(self.calls)

    async def _answer(self, request: web.Request) -> web.Response:
        if not self._is_program(request):
            return answer({"error": "密钥不对"}, 403)
        call_id = request.match_info["id"]
        waiting, target = self.open.get(call_id, (None, ""))
        if waiting is None or waiting.done():
            # Perhaps the program did not hear that this had arrived.
            return answer({"taken": call_id in self.taken})
        if request.content_type == "application/octet-stream":
            if not target:
                return answer({"error": "?"}, 400)
            with open(target, "wb") as file:
                async for chunk in request.content.iter_chunked(1 << 16):
                    file.write(chunk)
            values = {}
        else:
            values = await request.json()
        self.seen = time.monotonic()
        if waiting.done() or call_id not in self.open:
            return answer({"taken": False})
        self.taken.append(call_id)
        waiting.set_result(values if isinstance(values, dict) else {})
        return answer({"taken": True})
