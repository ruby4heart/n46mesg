"""Messages for QQ chats, handed to the plugin that runs inside AstrBot.

AstrBot keeps the connection to QQ.  Its plugin (astrbot-plugin/) asks this
program for the next thing to send and reports what became of it, so there is
nothing to sign in to here.  What still has to be sent is kept on disk: neither
AstrBot nor this program needs to be running when the other one starts.
"""

from __future__ import annotations

import io
import itertools
import json
import re
import secrets
import sqlite3
import threading
import time
import zipfile
from contextlib import closing
from pathlib import Path
from typing import Any, Callable

from answering.answers import ask_again
from answering.basics import COMMAND, DownloadError, is_private, night_end
from answering.packing import why_not_sent
from answering.people import concerns
from qq_menu import OLD_COMMAND


PLUGIN_NAME = "astrbot_plugin_sakamichimsg"
MAX_PENDING_CHATS = 30
MOST_CHOSEN = 100
# A message this old is no news any more, for example after a week's holiday.
STALE_SECONDS = 24 * 60 * 60
KEEP_SECONDS = 30 * 24 * 60 * 60
RETRY_SECONDS = (60, 300, 1800, 7200)
FILE_TRIES = 2  # each one sends the whole of it
PERMISSION_RETRY_SECONDS = 30 * 60
CONNECTED_SECONDS = 60
MAX_WAIT_SECONDS = 25
MENU_VERSION = (1, 2)  # of the plugin, which passes on questions to a robot since then
COPY_VERSION = (1, 3)  # which answers by itself while this computer is off
FEED_VERSION = (1, 4)  # and also reads the blogs and the news then
TRANSLATION_VERSION = (1, 5)  # and has them translated
MISSING = 1000  # the part that says what is missing
PASSED_ON = -1  # in place of the parts of a message, if the plugin was the one to send it
ROBOT_SECONDS = 25
MODEL_SECONDS = 200  # to translate a part of an article

# AstrBot passes on the words of QQ, mostly without the number.
NO_PERMISSION = re.compile(r"40034105|40034035|主动消息.*无权限|无权限.*主动消息")
REFUSED_BY_USER = re.compile(r"40054013|拒收")
NO_FRIEND = re.compile(r"40054004|无好友关系")
GROUP_HINT = (
    "QQ 不允许机器人主动发言。请群主在手机 QQ 的群机器人设置里打开"
    "“机器人主动在群聊内发言”，程序每半小时会自动重试"
)
PRIVATE_HINT = (
    "QQ 没有让机器人主动发私信。请在收消息的 QQ 上打开这个机器人的“允许主动发送”，"
    "程序每半小时会自动重试"
)
FRIEND_HINT = (
    "机器人和这个 QQ 还不是好友。请在收消息的 QQ 上加机器人为好友，程序每半小时会自动重试"
)
NIGHT_HINT = "QQ 官方机器人在 0 点到 6 点之间不能主动发消息，6 点后自动补发"

SCHEMA = """
CREATE TABLE IF NOT EXISTS chats (
    umo TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    platform TEXT NOT NULL,
    scene TEXT NOT NULL,
    state TEXT NOT NULL,
    problem TEXT NOT NULL DEFAULT '',
    hold_until REAL NOT NULL DEFAULT 0,
    created REAL NOT NULL,
    only_of TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    umo TEXT NOT NULL,
    message TEXT NOT NULL,
    part INTEGER NOT NULL,
    member TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    path TEXT NOT NULL,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_try REAL NOT NULL DEFAULT 0,
    error TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL,
    updated REAL NOT NULL,
    UNIQUE (umo, message, part)
);
CREATE INDEX IF NOT EXISTS jobs_by_status ON jobs (status, id);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def refusal(umo: str, error: str) -> str:
    """What to do about a message that QQ does not let through, or nothing."""
    if is_private(umo):
        if NO_FRIEND.search(error):
            return FRIEND_HINT
        return PRIVATE_HINT if NO_PERMISSION.search(error) or REFUSED_BY_USER.search(error) else ""
    return GROUP_HINT if NO_PERMISSION.search(error) else ""


def version_of_plugin(directory: Path) -> str:
    """Of the plugin that comes with this program."""
    found = re.search(r"^version:\s*[\"']?v?([\d.]+)", (directory / "metadata.yaml").read_text(encoding="utf-8"), re.MULTILINE)
    return found[1] if found else ""


def plugin_archive(directory: Path, link: dict[str, Any] | None = None) -> bytes:
    """The plugin as the zip file that AstrBot installs.

    For another machine it says where to wait for this program, see qq_link.py.
    There it also answers alone, and needs what this program answers with.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(directory.iterdir()):
            if path.is_file():
                archive.write(path, f"{PLUGIN_NAME}/{path.name}")
        for kind in ("*.py", "*.json"):
            for path in sorted((directory.parent / "answering").glob(kind)):
                archive.write(path, f"{PLUGIN_NAME}/answering/{path.name}")
        archive.write(directory.parent / "ui" / "kanji.json", f"{PLUGIN_NAME}/answering/kanji.json")
        if link:
            archive.writestr(f"{PLUGIN_NAME}/link.json", json.dumps(link))
    return buffer.getvalue()


class QqBotQueue:
    """Chats that asked for messages, and what is still to be sent to them."""

    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self.clock = clock
        self.busy: set[int] = set()  # files that are still being sent, while there is more to do
        self.changed = threading.Condition(threading.RLock())
        self.seen = 0.0
        self.waiting = 0
        self.plugin: dict[str, Any] = {}
        self.errands: dict[int, dict[str, Any]] = {}  # questions to a robot, numbered below zero
        self.numbers = itertools.count(-1, -1)
        self.ready = False
        self.nudged = False

    def _connect(self) -> closing[sqlite3.Connection]:
        if not self.ready:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path)) as connection, connection:
                connection.executescript(SCHEMA)
                if "only_of" not in {row[1] for row in connection.execute("PRAGMA table_info(chats)")}:  # up to 1.22.0
                    connection.execute("ALTER TABLE chats ADD COLUMN only_of TEXT NOT NULL DEFAULT ''")
            self.ready = True
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        return closing(connection)

    # -- settings ----------------------------------------------------------

    def setting(self, name: str, usual: str = "") -> str:
        if not self.path.exists():
            return usual
        with self.changed, self._connect() as db:
            row = db.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
        return usual if row is None else row["value"]

    def keep_setting(self, name: str, value: str) -> None:
        with self.changed, self._connect() as db, db:
            db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (name, value))

    @property
    def send_media(self) -> bool:
        return self.setting("send_media", "1") == "1"

    def set_send_media(self, enabled: bool) -> None:
        self.keep_setting("send_media", "1" if enabled else "0")

    @property
    def secret(self) -> str:
        """Known to this program and to the plugin file it saves for another machine."""
        with self.changed:
            if not self.setting("secret"):
                self.keep_setting("secret", secrets.token_hex(32))
            return self.setting("secret")

    # -- chats -------------------------------------------------------------

    @staticmethod
    def _names(only_of: str) -> list[str]:
        return only_of.split("\n") if only_of else []

    def choose_members(self, umo: str, names: list[str]) -> None:
        """Only what is of these members goes to a chat from now on; everything if there are none."""
        names = list(dict.fromkeys(" ".join(name.split()) for name in names if name.strip()))[:MOST_CHOSEN]
        with self.changed, self._connect() as db, db:
            if not db.execute("UPDATE chats SET only_of = ? WHERE umo = ?", ("\n".join(names), umo)).rowcount:
                raise DownloadError("找不到这个 QQ 会话")

    def chosen(self) -> dict[str, list[str]]:
        """The members of every chat that has a choice."""
        if not self.path.exists():
            return {}
        with self.changed, self._connect() as db:
            rows = db.execute("SELECT umo, only_of FROM chats WHERE state = 'on' AND only_of != '' ORDER BY umo").fetchall()
        return {row["umo"]: self._names(row["only_of"]) for row in rows}

    def chat(self, umo: str) -> dict[str, Any] | None:
        with self.changed, self._connect() as db:
            row = db.execute("SELECT * FROM chats WHERE umo = ?", (umo,)).fetchone()
        return dict(row) if row else None

    def may_speak(self, umo: str) -> bool:
        """Whether the robot can say something to a chat that is no answer, as far as is known."""
        chat, now = self.chat(umo), self.clock()
        if chat is None or chat["state"] == "pending" or chat["problem"]:
            return False
        return not (str(chat["platform"]).startswith("qq_official") and night_end(now))

    def request_chat(self, umo: str, label: str, platform: str, scene: str) -> tuple[str, bool]:
        """A chat asks for messages; returns its state and whether it is new."""
        if umo.count(":") < 2 or len(umo) > 300:
            raise DownloadError("会话标识无效")
        label = " ".join(label.split())[:40]
        with self.changed, self._connect() as db, db:
            row = db.execute("SELECT * FROM chats WHERE umo = ?", (umo,)).fetchone()
            if row:
                db.execute(
                    "UPDATE chats SET label = ?, platform = ?, scene = ? WHERE umo = ?",
                    (label or row["label"], platform, scene or row["scene"], umo),
                )
                return row["state"], False
            pending = db.execute("SELECT COUNT(*) FROM chats WHERE state = 'pending'").fetchone()[0]
            if pending >= MAX_PENDING_CHATS:
                raise DownloadError("等待允许的会话太多了，请先在程序里处理")
            kind = "QQ 私聊" if is_private(umo) else "QQ 群"
            db.execute(
                "INSERT INTO chats (umo, label, platform, scene, state, created)"
                " VALUES (?, ?, ?, ?, 'pending', ?)",
                (umo, label or f"{kind} {umo[-6:]}", platform, scene, self.clock()),
            )
            return "pending", True

    def change_chat(self, umo: str, action: str) -> None:
        with self.changed, self._connect() as db, db:
            if not db.execute("SELECT 1 FROM chats WHERE umo = ?", (umo,)).fetchone():
                raise DownloadError("找不到这个 QQ 会话")
            if action == "remove":
                db.execute("DELETE FROM chats WHERE umo = ?", (umo,))
                db.execute("DELETE FROM jobs WHERE umo = ? AND status = 'waiting'", (umo,))
            elif action in {"on", "off"}:
                db.execute(
                    "UPDATE chats SET state = ?, problem = '', hold_until = 0 WHERE umo = ?",
                    (action, umo),
                )
                if action == "off":
                    self._skip(db, "umo = ?", (umo,), "已暂停推送")
            elif action == "test":
                self._insert(
                    db,
                    umo,
                    f"test:{self.clock()}",
                    "测试消息",
                    [{"kind": "text", "text": "测试成功，以后的新消息会发到这里。", "path": ""}],
                )
                db.execute("UPDATE chats SET problem = '', hold_until = 0 WHERE umo = ?", (umo,))
            else:
                raise DownloadError("不支持的操作")
            self.changed.notify_all()

    # -- queue -------------------------------------------------------------

    def allowed(self) -> list[str]:
        """The chats that are switched on."""
        if not self.path.exists():
            return []
        with self.changed, self._connect() as db:
            return [row["umo"] for row in db.execute("SELECT umo FROM chats WHERE state = 'on' ORDER BY umo")]

    def scenes(self) -> dict[str, str]:
        """The same chats, each with what the plugin has to know to speak there first."""
        if not self.path.exists():
            return {}
        with self.changed, self._connect() as db:
            return dict(db.execute("SELECT umo, scene FROM chats WHERE state = 'on' ORDER BY umo").fetchall())

    def private_chats(self) -> list[dict[str, Any]]:
        """Those that may get something which is meant for the user alone."""
        if not self.path.exists():
            return []
        with self.changed, self._connect() as db:
            rows = db.execute("SELECT umo, label FROM chats WHERE state = 'on' ORDER BY created").fetchall()
        return [dict(row) for row in rows if is_private(row["umo"])]

    def file_bytes(self, umo: str) -> int | None:
        """How large a file may be for this chat: 0 for an older plugin, None if its robot is not there."""
        robot = next((robot for robot in self.plugin.get("robots") or [] if str(robot.get("id")) == umo.partition(":")[0]), None)
        return None if robot is None else int(robot.get("files") or 0)

    def parcel(self, message: str) -> list[dict[str, Any]]:
        """The files of the last message whose name begins like this, and how far each of them is."""
        if not self.path.exists():
            return []
        with self.changed, self._connect() as db:
            rows = db.execute(
                "SELECT jobs.status, jobs.error, COALESCE(chats.label, '') AS label, COALESCE(chats.problem, '') AS problem"
                " FROM jobs LEFT JOIN chats USING (umo) WHERE message ="
                " (SELECT message FROM jobs WHERE substr(message, 1, ?) = ? ORDER BY id DESC LIMIT 1) ORDER BY part",
                (len(message), message),
            ).fetchall()
        return [dict(row) for row in rows]

    def files_on_the_way(self) -> list[str]:
        if not self.path.exists():
            return []
        with self.changed, self._connect() as db:
            return [row["path"] for row in db.execute(
                "SELECT path FROM jobs WHERE kind = 'file' AND status IN ('waiting', 'sending')"
            )]

    def has_chats(self) -> bool:
        if not self.path.exists():
            return False
        with self.changed, self._connect() as db:
            return bool(db.execute("SELECT 1 FROM chats WHERE state = 'on'").fetchone())

    def _insert(
        self, db: sqlite3.Connection, umo: str, message: str, member: str, parts: list[dict[str, str]]
    ) -> None:
        now = self.clock()
        if db.execute("SELECT 1 FROM jobs WHERE umo = ? AND message = ? AND part = ?", (umo, message, PASSED_ON)).fetchone():
            return
        db.executemany(
            "INSERT OR IGNORE INTO jobs"
            " (umo, message, part, member, kind, text, path, status, created, updated)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 'waiting', ?, ?)",
            [
                (umo, message, index, member, part["kind"], part["text"], part["path"], now, now)
                for index, part in enumerate(parts)
            ],
        )

    def takers(
        self, message: str, member: str, published: float, text: str = "", *, everybody: bool = False
    ) -> list[str]:
        """The chats that would get it and do not have it yet.  In the text of news a chosen member may be named."""
        if published < self.clock() - STALE_SECONDS:
            return []
        with self.changed, self._connect() as db:
            rows = db.execute(
                "SELECT umo, only_of FROM chats WHERE state = 'on'"
                " AND NOT EXISTS (SELECT 1 FROM jobs WHERE jobs.umo = chats.umo AND message = ?)", (message,)
            ).fetchall()
        return [row["umo"] for row in rows if everybody or concerns(self._names(row["only_of"]), member, text)]

    def enqueue(self, message: str, member: str, published: float, parts: list[dict[str, str]], umos: list[str] | None = None) -> None:
        """Send a message to these chats, or to every one that wants it, once."""
        chats = self.takers(message, member, published) if umos is None else umos
        if not parts or not chats:
            return
        with self.changed, self._connect() as db, db:
            for umo in chats:
                self._insert(db, umo, message, member, parts)
            self.changed.notify_all()

    def passed_on(self, items: Any) -> None:
        """The plugin has sent these articles by itself while this computer was off."""
        if not isinstance(items, list) or not items:
            return
        with self.changed, self._connect() as db, db:
            for item in items:
                umo, message = str(item["umo"]), f"article:{item['article']}"
                if not db.execute("SELECT 1 FROM chats WHERE umo = ?", (umo,)).fetchone():
                    continue
                db.execute(
                    "DELETE FROM jobs WHERE umo = ? AND message = ? AND status IN ('waiting', 'failed')", (umo, message)
                )
                db.execute(
                    "INSERT OR IGNORE INTO jobs (umo, message, part, member, kind, text, path, status, created, updated)"
                    " VALUES (?, ?, ?, ?, 'text', ?, '', 'sent', ?, ?)",
                    (umo, message, PASSED_ON, str(item["member"]), str(item["title"]), self.clock(), float(item["at"])),
                )

    def _skip(self, db: sqlite3.Connection, where: str, values: tuple[Any, ...], why: str) -> None:
        db.execute(
            f"UPDATE jobs SET status = 'skipped', error = ?, updated = ?"
            f" WHERE status = 'waiting' AND {where}",
            (why, self.clock(), *values),
        )

    def _recover(self, db: sqlite3.Connection) -> None:
        now = self.clock()
        # The plugin reports each job before it asks for the next one, or says that it is still
        # busy.  If not, it was stopped while sending, and the message may have arrived.
        for row in db.execute("SELECT id FROM jobs WHERE status = 'sending'").fetchall():
            if row["id"] not in self.busy:
                db.execute(
                    "UPDATE jobs SET status = 'uncertain', error = ?, updated = ? WHERE id = ?",
                    ("发送途中 AstrBot 停止了，不确定是否已经发出", now, row["id"]),
                )
        stale = now - STALE_SECONDS
        old = "SELECT 1 FROM jobs WHERE status = 'waiting' AND created < ?"
        if db.execute(old, (stale,)).fetchone():
            self._skip(db, "created < ?", (stale,), "超过一天没能发出")
        if db.execute("SELECT 1 FROM jobs WHERE created < ?", (now - KEEP_SECONDS,)).fetchone():
            db.execute("DELETE FROM jobs WHERE created < ?", (now - KEEP_SECONDS,))

    def _claim(self, robots: list[str]) -> dict[str, Any] | None:
        now = self.clock()
        with self._connect() as db, db:
            self._recover(db)
            row = db.execute(
                "SELECT jobs.*, chats.scene FROM jobs JOIN chats USING (umo)"
                " WHERE jobs.status = 'waiting' AND jobs.next_try <= ?"
                " AND chats.state != 'pending' AND chats.hold_until <= ?"
                f" AND substr(umo, 1, instr(umo, ':') - 1) IN ({', '.join('?' * len(robots))})"
                # A long text stays in order, also when a part of it has to be sent again.
                " AND (jobs.part = ? OR NOT EXISTS (SELECT 1 FROM jobs AS before WHERE before.umo = jobs.umo"
                " AND before.message = jobs.message AND before.part BETWEEN 0 AND jobs.part - 1"
                " AND before.kind = 'text' AND before.status = 'waiting'))"
                # A file takes minutes, so there is only one at a time, and other things pass it.
                " AND (jobs.kind != 'file' OR ? AND NOT EXISTS"
                " (SELECT 1 FROM jobs AS other WHERE other.kind = 'file' AND other.status = 'sending'))"
                " ORDER BY jobs.id LIMIT 1",
                (now, now, *robots, MISSING, any(robot.get("files") for robot in self.plugin.get("robots") or [])),
            ).fetchone()
            if row is None:
                return None
            db.execute(
                "UPDATE jobs SET status = 'sending', updated = ? WHERE id = ?", (now, row["id"])
            )
            kind, _, name = row["message"].partition(":")
            return {key: row[key] for key in ("id", "umo", "scene", "kind", "text", "path")} | (
                {"article": name} if kind == "article" else {}
            )

    def next_job(
        self, wait: float, plugin: dict[str, Any], still_there: Callable[[], bool] = lambda: True
    ) -> dict[str, Any] | None:
        """The next thing to send, waiting for one if there is none yet.

        Only for robots that are signed in, so that starting up costs no attempt.
        A plugin that has gone away while waiting must not be given anything.
        """
        robots = [str(robot.get("id")) for robot in plugin.get("robots") or []]
        deadline = time.monotonic() + min(max(wait, 0), MAX_WAIT_SECONDS)
        with self.changed:
            self.plugin = plugin
            self.waiting += 1
            try:
                while True:
                    if not still_there():
                        return None
                    job = self._errand(robots) or self._claim(robots)
                    remaining = deadline - time.monotonic()
                    if job or remaining <= 0 or self.nudged:
                        self.nudged = False
                        return job
                    self.changed.wait(remaining)
            finally:
                self.waiting -= 1
                self.seen = self.clock()

    def nudge(self) -> None:
        """Have the plugin ask again at once, because it is told more than jobs."""
        with self.changed:
            self.nudged = True
            self.changed.notify_all()

    # -- the robot itself --------------------------------------------------

    def _is_at_least(self, version: tuple[int, ...]) -> bool:
        numbers = re.findall(r"\d+", str(self.plugin.get("version") or ""))
        return tuple(map(int, numbers)) >= version

    def is_older_than(self, version: str) -> bool:
        """Whether the plugin that is connected has to be installed again to know everything."""
        return bool(self.plugin.get("version")) and not self._is_at_least(tuple(map(int, version.split("."))))

    @property
    def knows_menus(self) -> bool:
        """Whether the plugin is new enough to pass on questions to a robot."""
        return self._is_at_least(MENU_VERSION)

    @property
    def keeps_copies(self) -> bool:
        return self._is_at_least(COPY_VERSION)

    @property
    def reads_feeds(self) -> bool:
        return self._is_at_least(FEED_VERSION)

    @property
    def translates(self) -> bool:
        return self._is_at_least(TRANSLATION_VERSION)

    @property
    def command(self) -> str:
        """The name a command has there; the older plugins only know the older one."""
        return COMMAND if self.translates or not self.plugin.get("version") else OLD_COMMAND

    def ask_robot(self, robot: str, method: str, route: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        """Have the plugin ask QQ something about a robot, and wait for the answer."""
        errand = {"kind": "robot", "robot": robot, "method": method, "route": route, "body": body}
        return self._ask(errand, ROBOT_SECONDS, "机器人没有回应，请确认它在线，稍后再试")

    @property
    def has_model(self) -> bool:
        """Whether a service for translations is set in the plugin, which this program may ask as well."""
        return self.connected and self.plugin.get("model") is True

    def ask_model(self, system: str, user: str) -> str:
        """Have the plugin ask the service that is set there; its key stays where it is."""
        errand = {"kind": "model", "system": system, "user": user}
        return str(self._ask(errand, MODEL_SECONDS, "AstrBot 没有回应，请稍后再试").get("text") or "")

    def _ask(self, errand: dict[str, Any], seconds: float, silence: str) -> dict[str, Any]:
        number = next(self.numbers)
        errand, deadline = errand | {"id": number}, time.monotonic() + seconds
        with self.changed:
            self.errands[number] = {"job": errand, "given": False}
            self.changed.notify_all()
            try:
                while "result" not in self.errands[number]:
                    if (remaining := deadline - time.monotonic()) <= 0:
                        raise DownloadError(silence)
                    self.changed.wait(remaining)
                result = self.errands[number]["result"]
            finally:
                del self.errands[number]
        if not result.get("ok"):
            raise DownloadError(" ".join(str(result.get("error") or "没有成功").split())[:300])
        return result["answer"] if isinstance(result.get("answer"), dict) else {}

    def _errand(self, robots: list[str]) -> dict[str, Any] | None:
        for errand in self.errands.values():
            job = errand["job"]
            able = self.plugin.get("model") if job["kind"] == "model" else job["robot"] in robots and self.knows_menus
            if not errand["given"] and able:
                errand["given"] = True
                return job
        return None

    def answered(self, number: int, result: dict[str, Any]) -> None:
        with self.changed:
            self.seen = self.clock()
            if number in self.errands:
                self.errands[number]["result"] = result
                self.changed.notify_all()

    def received(self, last: Any, busy: Any = None) -> None:
        """The plugin names the last job it got, and the files it is still sending.

        Whatever else is on the way never arrived there.
        """
        with self.changed, self._connect() as db, db:
            self.busy = {number for number in busy or [] if isinstance(number, int)}
            if not isinstance(last, int):
                return  # it has been started since and cannot know
            for row in db.execute("SELECT id FROM jobs WHERE status = 'sending' AND id != ?", (last,)).fetchall():
                if row["id"] not in self.busy:
                    db.execute("UPDATE jobs SET status = 'waiting' WHERE id = ?", (row["id"],))

    def give_back(self, job_id: int) -> None:
        """The job never reached the plugin."""
        if job_id in self.errands:
            self.errands[job_id]["given"] = False
            return
        with self.changed, self._connect() as db, db:
            db.execute(
                "UPDATE jobs SET status = 'waiting' WHERE id = ? AND status = 'sending'", (job_id,)
            )

    def finish(self, job_id: int, *, ok: bool, uncertain: bool = False, error: str = "") -> None:
        """What became of a job that next_job() handed out."""
        now = self.clock()
        error = " ".join(error.split())[:300]
        with self.changed, self._connect() as db, db:
            self.seen = now
            job = db.execute(
                "SELECT jobs.*, chats.platform FROM jobs LEFT JOIN chats USING (umo)"
                " WHERE id = ? AND status IN ('sending', 'uncertain')",
                (job_id,),
            ).fetchone()
            if job is None:
                return
            status, next_try, attempts, hold, problem = "waiting", 0.0, job["attempts"], 0.0, error
            official = str(job["platform"] or "").startswith("qq_official")
            if ok:
                status, error, problem = "sent", "", ""
            elif uncertain:
                status, problem = "uncertain", ""
            elif hint := refusal(job["umo"], error):
                hold, problem = now + PERMISSION_RETRY_SECONDS, hint
            elif official and night_end(now):
                hold, problem = night_end(now), NIGHT_HINT
            else:
                attempts += 1
                if job["kind"] == "file" and (attempts >= FILE_TRIES or why_not_sent(error) != error):
                    status, error, problem = "failed", why_not_sent(error), ""
                elif attempts > len(RETRY_SECONDS):
                    status = "failed"
                else:
                    next_try = now + RETRY_SECONDS[attempts - 1]
            db.execute(
                "UPDATE jobs SET status = ?, next_try = ?, attempts = ?, error = ?, updated = ?"
                " WHERE id = ?",
                (status, next_try, attempts, error, now, job_id),
            )
            db.execute(
                "UPDATE chats SET problem = ?, hold_until = ? WHERE umo = ?",
                (problem, hold, job["umo"]),
            )
            if job["kind"] == "file":
                self.changed.notify_all()  # the next one has been waiting for this
            unsure = status == "uncertain" and job["kind"] != "text"  # it is not sent again, as it may have arrived
            if 0 < job["part"] < MISSING and job["message"].startswith("article:") and (
                unsure or status == "waiting" and attempts == 2
            ):
                self._tell_what_is_missing(db, job, unsure)

    def _tell_what_is_missing(self, db: sqlite3.Connection, job: sqlite3.Row, unsure: bool) -> None:
        """A part of an article did not go out twice, or perhaps not: the chat should know that there is more."""
        what, again = f"上面这篇{'博客' if job['member'] else '新闻'}", ask_again(job["member"])
        text = f"{what}可能没有发全，{again}可以再看" if unsure else f"{what}没有发全，稍后会自动再试。也可以{again}再看"
        now = self.clock()
        db.execute(
            "INSERT OR IGNORE INTO jobs (umo, message, part, member, kind, text, path, status, created, updated)"
            " VALUES (?, ?, ?, ?, 'text', ?, '', 'waiting', ?, ?)",
            (job["umo"], job["message"], MISSING, job["member"], text.replace(COMMAND, self.command), now, now),
        )

    def retry(self, job_id: int) -> None:
        """Send something again because the user asked for it."""
        now = self.clock()
        with self.changed, self._connect() as db, db:
            job = db.execute(
                "SELECT umo, kind, path FROM jobs WHERE id = ? AND status != 'sending'", (job_id,)
            ).fetchone()
            if job is None:
                raise DownloadError("这条记录不存在，或者正在发送")
            if job["kind"] == "file" and not Path(job["path"]).is_file():
                raise DownloadError("这个 ZIP 已经不在了，请重新打包再发")
            if not db.execute("SELECT 1 FROM chats WHERE umo = ?", (job["umo"],)).fetchone():
                raise DownloadError("这个 QQ 会话已经移除")
            db.execute(
                "UPDATE jobs SET status = 'waiting', next_try = 0, attempts = 0, error = '',"
                " created = ?, updated = ? WHERE id = ?",
                (now, now, job_id),
            )
            db.execute("UPDATE chats SET problem = '', hold_until = 0 WHERE umo = ?", (job["umo"],))
            self.changed.notify_all()

    # -- for the settings page ---------------------------------------------

    @property
    def connected(self) -> bool:
        return self.waiting > 0 or self.clock() - self.seen < CONNECTED_SECONDS

    def status(self, limit: int = 60) -> dict[str, Any]:
        with self.changed, self._connect() as db:
            chats = [dict(row) for row in db.execute("SELECT * FROM chats ORDER BY created")]
            for chat in chats:
                chat["only"] = self._names(chat.pop("only_of"))
            records = [
                dict(row)
                for row in db.execute(
                    "SELECT id, umo, member, kind, text, path, status, error, attempts, updated"
                    " FROM jobs ORDER BY updated DESC, id DESC LIMIT ?",
                    (limit,),
                )
            ]
            counts = dict(db.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall())
        labels = {chat["umo"]: chat["label"] for chat in chats}
        for record in records:
            record["label"] = labels.get(record["umo"], "已移除的会话")
            path = record.pop("path")
            record["text"] = (Path(path).name if record["kind"] == "file" else record["text"])[:80]
        return {
            "connected": self.connected,
            "plugin": self.plugin if self.connected else {},
            "send_media": self.send_media,
            "chats": chats,
            "records": records,
            "counts": counts,
        }
