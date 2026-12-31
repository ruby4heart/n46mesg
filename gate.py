"""The door to the page when the program runs on a server.

On a computer only that computer reaches the page, and nobody is asked for
anything.  On a server the page asks for a password.  Neither the password nor
the cookies of those who have entered are stored, only what they can be checked
with.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from typing import Any, Callable

from answering.basics import DownloadError


COOKIE = "sakamichimsg"
STAY_SECONDS = 90 * 24 * 60 * 60
MOST_VISITS = 30
LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"  # none that are taken for another one
SHORTEST = 8
FREE_TRIES = 5
LONGEST_PAUSE = 15 * 60
MOST_STRANGERS = 1000


def new_password() -> str:
    """ "k7mf-2xqa-9tdr" """
    return "-".join("".join(secrets.choice(LETTERS) for _ in range(4)) for _ in range(3))


def _stretched(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def _print_of(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class Gate:
    def __init__(self, path: Path, clock: Callable[[], float] = time.time, cookie: str = COOKIE) -> None:
        self.path = path
        self.cookie = cookie  # two programs on one server share the cookies, whatever their ports are
        self.clock = clock
        self.lock = threading.RLock()
        self.read_at = -1
        self.known: dict[str, Any] = {}
        self.failed: dict[str, tuple[int, float]] = {}  # from where → how often, and until when nobody is heard

    # -- what is kept ------------------------------------------------------

    def _load(self) -> dict[str, Any]:
        """Read again when it was changed, as another process sets a new password."""
        try:
            changed = self.path.stat().st_mtime_ns
            if changed != self.read_at:
                known = json.loads(self.path.read_text(encoding="utf-8"))
                self.known, self.read_at = known if isinstance(known, dict) else {}, changed
        except (OSError, ValueError):
            self.known, self.read_at = {}, -1
        return self.known

    def _keep(self, known: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fresh = self.path.with_suffix(".tmp")
        fresh.unlink(missing_ok=True)
        with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
            json.dump(known, file)
        fresh.replace(self.path)
        self.known, self.read_at = known, self.path.stat().st_mtime_ns

    @property
    def has_password(self) -> bool:
        with self.lock:
            return bool(self._load().get("password"))

    def set_password(self, password: str = "") -> str:
        """Another password, one that nobody guesses if none is given; everybody has to enter again."""
        password = password.strip() or new_password()
        if len(password) < SHORTEST:
            raise DownloadError(f"密码至少要 {SHORTEST} 位")
        salt = secrets.token_hex(16)
        with self.lock:
            self._keep({"salt": salt, "password": _stretched(password, salt), "visits": {}})
        return password

    # -- coming and going --------------------------------------------------

    def _token(self, cookies: str) -> str:
        try:
            found = SimpleCookie(cookies).get(self.cookie)
        except CookieError:
            return ""
        return found.value if found else ""

    def knows(self, cookies: str) -> bool:
        if not (token := self._token(cookies)):
            return False
        with self.lock:
            return self._load().get("visits", {}).get(_print_of(token), 0) > self.clock()

    def enter(self, password: str, where: str) -> str:
        """Gives a cookie for the right password."""
        now = self.clock()
        with self.lock:
            tries, until = self.failed.get(where, (0, 0.0))
            if until > now:
                minutes = int((until - now) // 60) + 1
                raise DownloadError(f"试错太多次了，请过 {minutes} 分钟再试")
            known = self._load()
            wanted = str(known.get("password") or "")
            # One at a time, so that guessing on many lines at once does not help.
            right = bool(wanted) and hmac.compare_digest(_stretched(password.strip(), known["salt"]), wanted)
            if not right:
                pause = 0 if tries + 1 < FREE_TRIES else min(30 * 2 ** (tries + 1 - FREE_TRIES), LONGEST_PAUSE)
                if len(self.failed) >= MOST_STRANGERS:
                    self.failed.pop(next(iter(self.failed)))
                self.failed[where] = (tries + 1, now + pause)
                raise DownloadError("密码不对")
            self.failed.pop(where, None)
            token = secrets.token_urlsafe(32)
            visits = {name: end for name, end in known.get("visits", {}).items() if end > now}
            visits = dict(sorted(visits.items(), key=lambda item: item[1])[-(MOST_VISITS - 1):])
            self._keep(known | {"visits": visits | {_print_of(token): now + STAY_SECONDS}})
        return token

    def leave(self, cookies: str) -> None:
        with self.lock:
            known = self._load()
            visits = dict(known.get("visits", {}))
            if visits.pop(_print_of(self._token(cookies)), None):
                self._keep(known | {"visits": visits})


def cookie_line(token: str, *, encrypted: bool, cookie: str = COOKIE) -> str:
    """No other site can use it and no script can read it; without a token it is taken back."""
    age = STAY_SECONDS if token else 0
    return f"{cookie}={token}; Path=/; Max-Age={age}; HttpOnly; SameSite=Strict{'; Secure' if encrypted else ''}"
