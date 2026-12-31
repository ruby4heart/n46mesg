#!/usr/bin/env python3
"""Local web server and background watcher for sakamichimsg."""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import mimetypes
import os
import re
import secrets
import select
import shutil
import socket
import sqlite3
import ssl
import sys
import threading
import time
import traceback
import webbrowser
import zipfile
from concurrent.futures import ThreadPoolExecutor
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse, urlsplit
from urllib.request import Request, getproxies, urlopen

import autostart
import backup
import fortune
import mending
import wording
from app_paths import DATA_ROOT, DEFAULT_PORT, RESOURCE_ROOT, program_folder, usual_root
from auto_backup import AutoBackup
from birthdays import next_birthdays
from browser_login import BrowserLoginError, find_browser, used_profile
from clipboard import Clipboard
from connections import open_url
from history import JAPAN, History, japan_day
from farewells import find_farewells
from letters import LetterBox
from library import MessageLibrary, message_kind
from nogizaka_downloader import (
    SERVICE_PROFILES,
    ApiClient,
    Archive,
    Config,
    DownloadError,
    atomic_write_json,
    download_page_media,
    format_timestamp,
    get_service_profile,
    is_withdrawn,
    load_json,
    parse_timestamp,
    read_timeline,
    readable_groups,
    token_expiry,
    validate_token,
    visible_groups,
)
from organizer import Organizer
from answering.answers import QqAnswers
from answering.basics import COMMAND, MORNINGS, fill_nickname, message_parts, morning_of, plain_name
from answering.names import look, titles_in
from answering.people import WRITTEN
from old_data import OldData, in_use
from official_schedule import OfficialSchedule, calendar_file, is_told
from message_site import follows, situation, site_path
from gate import SHORTEST, Gate, cookie_line
from meets import Meets, is_meeting, short_event, split_talk, worth_telling
from moving import Mover, left_behind, note
from packs import PackDesk, span_words
from photo_folder import PhotoFolder
from portraits import Portraits
import qq_menu
from qq_bot import PLUGIN_NAME, QqBotQueue, plugin_archive, version_of_plugin
from qq_copy import ADDRESS as COPY_ADDRESS, MODES as COPY_MODES, QqCopy
from nearby import PORTS as NEARBY_PORTS
from qq_link import NEARBY, QqLink, chosen_address, in_words, split_address
from qq_parcels import Parcels
from reminders import Reminders, due_text
from secure_store import DPAPI_SECRET_MARKER, TokenStoreError, TokenVault
from speech import LONGEST, SpeechKit
from virtual_screen import ScreenCapture, VirtualScreen
from answering.sites import (
    CATEGORY_NAMES,
    SERVICES as SITE_SERVICES,
    SOURCES,
    feed_address,
    kind_of,
    news_category,
    service_of,
    split_server,
)
from together import together
from wallpaper import Wallpaper
from watcher import about_member, BackgroundWatcher, TranslationClient, TranslationSettings, WatchSettings
from reporting import (
    DailyReportStore,
    ReportDeliveryUncertainError,
    public_report_settings,
    report_period_key,
)
from telegram_console import TelegramBotConsole, normalize_console_settings
from token_maintenance import (
    SERVICE_IDS as TOKEN_MAINTENANCE_SERVICE_IDS,
    TokenMaintenanceError,
    TokenMaintenanceManager,
    TokenMaintenanceSettings,
)
from answering.translating import model_now
from answering.template import (
    DEFAULT_TEMPLATE_SETTINGS,
    TelegramTemplateSettings,
    normalize_template_settings,
    message_text,
    render_telegram_template,
    template_context,
    template_payload,
)
from articles import ArticleManager, article_rows, news_line
from answering.feeds import BlogRssError, fetch_feed as fetch_blog_feed
from answering.words import members_wanted
from blog_rss import (
    BlogDeliveryUncertainError,
    BlogSettings,
    BlogTranslationSettings,
    HINATAZAKA_COLORS,
    HINATAZAKA_NAMES,
    roman_name,
    BlogTranslator,
    fetch_remote_image as fetch_blog_remote_image,
    public_providers as blog_public_providers,
)


ROOT = DATA_ROOT
APP_VERSION = "2.7.0"
MENDED = mending.mend(ROOT)  # before anything below opens its files
KEEPER = mending.Keeper(ROOT)
DOWNLOAD_ROOT = ROOT / "downloads"
LOCAL_CONFIG_PATH = ROOT / "config.local.json"
TOKEN_VAULT = TokenVault(ROOT / "state" / "message-tokens.dpapi.json")
MAX_BODY_SIZE = 1024 * 1024
LARGE_BODIES = {"/api/app/wallpaper": 32 * MAX_BODY_SIZE}  # a picture as large as the screen
MAX_IMPORT_MESSAGES = 2000
MAX_MEDIA_BUNDLE_MESSAGES = 2000
LIBRARY_MEDIA = re.compile(
    r"/api/library/media/(?P<service>[a-z]+)/(?P<group>\d+)/(?P<id>\d+)_(?P<key>file|thumbnail)\.\w+"
)
# mimetypes asks the Windows registry, where other programs change these.
DOOR = "/api/door/"
# What the page says about the computer it runs on, and says of a server instead.
HOSTED_WORDS = (
    ("这台电脑", "这台服务器"), ("电脑坏了", "服务器坏了"), ("从电脑里选", "选一张照片"), ("VPS 或别的电脑", "别的服务器"),
    ("桌面提醒", "提醒"), ("有新内容时提醒", "生日、日程和报名截止"), ("也会在自己成员的生日当天提醒", "发到你连接的 Telegram 或 QQ"),
    ("点右键", "点右键或长按"), ("外观、保存位置、备份", "外观、备份、网页密码"),
    ("在电脑上安装并打开 AstrBot（4.26 或更新的版本）。",
     "在这台服务器上安装并打开 AstrBot（4.26 或更新的版本）。用不用 Docker 都行，不用映射或放行端口，会自动找到它。"),
)
PAGE_CONTENT_TYPES = {
    ".html": "text/html",
    ".css": "text/css",
    ".js": "text/javascript",
    ".json": "application/json",
}
MAX_TELEGRAM_MESSAGES = 200
MEDIA_HOST_REFERERS = {
    "djznowbmqickg.cloudfront.net": "https://message.nogizaka46.com/",
    "d3ux740zhdvrpf.cloudfront.net": "https://message.hinatazaka46.com/",
}
TELEGRAM_API_BASE = "https://api.telegram.org"
TELEGRAM_TOKEN_PATTERN = re.compile(r"^\d{5,20}:[A-Za-z0-9_-]{20,}$")
TELEGRAM_CHAT_PATTERN = re.compile(r"^(?:-?\d{1,20}|@[A-Za-z][A-Za-z0-9_]{4,31})$")
TELEGRAM_TEXT_LIMIT = 4096
TELEGRAM_CAPTION_LIMIT = 1024
TELEGRAM_PHOTO_LIMIT = 10 * 1024 * 1024
TELEGRAM_FILE_LIMIT = 50 * 1024 * 1024
MAX_MANUAL_BLOG_PNG_BYTES = 45 * 1024 * 1024
MAX_MANUAL_BLOG_PAGES = 20
MANUAL_BLOG_UPLOAD_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
UTC = timezone.utc
JST = timezone(timedelta(hours=9))


class SessionState:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.token = ""
        self.service_id = "nogizaka"
        self.groups: list[dict[str, Any]] = []
        self.revision = 0
        self.accounts: dict[str, tuple[str, list[dict[str, Any]]]] = {}

    def connect(
        self,
        token: str,
        groups: list[dict[str, Any]],
        service_id: str = "nogizaka",
        *,
        background: bool = False,
    ) -> None:
        """Remember an account; a background renewal never changes the active site."""
        service = get_service_profile(service_id)
        with self.lock:
            self.accounts[service.service_id] = (token, groups)
            if background and self.token and self.service_id != service.service_id:
                return
            self.token = token
            self.service_id = service.service_id
            self.groups = groups
            self.revision += 1

    def members_read(self, service_id: str, groups: list[dict[str, Any]]) -> None:
        """The members of an account as they are now, for the subscriptions."""
        with self.lock:
            token, _ = self.accounts.get(service_id, ("", []))
            if token:
                self.accounts[service_id] = (token, groups)
                if self.service_id == service_id:
                    self.groups = groups

    def account(self, service_id: str) -> tuple[str, list[dict[str, Any]]]:
        with self.lock:
            token, groups = self.accounts.get(service_id, ("", []))
            return token, list(groups)

    def snapshot(self) -> tuple[str, str, list[dict[str, Any]]]:
        with self.lock:
            return self.token, self.service_id, list(self.groups)

    def status(self) -> dict[str, Any]:
        with self.lock:
            service = get_service_profile(self.service_id)
            return {
                "version": APP_VERSION,
                "connected": bool(self.token),
                "service_id": service.service_id,
                "service_name": service.name,
                "group_count": len(visible_groups(self.groups)),
                "session_revision": self.revision,
            }


@dataclass(frozen=True)
class TelegramDeliveryClaim:
    state: str
    lease_token: str = ""
    expires_at: float = 0.0


class TelegramDeliveryUncertainError(DownloadError):
    """Telegram may have accepted some or all content; never auto-resend blindly."""


class TelegramDeliveryLedger:
    """Persistent per-target delivery ledger with short-lived send claims."""

    CLAIM_TTL_SECONDS = 1800

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=30)
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS deliveries (
                service_id TEXT NOT NULL,
                group_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                chat_id TEXT NOT NULL,
                delivered_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'delivered',
                error TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (service_id, group_id, message_id, chat_id)
            )
            """
        )
        delivery_columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(deliveries)")
        }
        if "status" not in delivery_columns:
            connection.execute(
                "ALTER TABLE deliveries ADD COLUMN status TEXT NOT NULL DEFAULT 'delivered'"
            )
        if "error" not in delivery_columns:
            connection.execute(
                "ALTER TABLE deliveries ADD COLUMN error TEXT NOT NULL DEFAULT ''"
            )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS claims (
                service_id TEXT NOT NULL,
                group_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                chat_id TEXT NOT NULL,
                claimed_at REAL NOT NULL,
                lease_token TEXT NOT NULL,
                PRIMARY KEY (service_id, group_id, message_id, chat_id)
            )
            """
        )
        claim_columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(claims)")
        }
        if "lease_token" not in claim_columns:
            connection.execute(
                "ALTER TABLE claims ADD COLUMN lease_token TEXT NOT NULL DEFAULT ''"
            )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS ledger_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        return connection

    @staticmethod
    def _identity(
        service_id: str,
        group_id: int,
        message_id: int,
        chat_id: str,
    ) -> tuple[str, int, int, str]:
        service = get_service_profile(service_id).service_id
        group = int(group_id)
        message = int(message_id)
        target = normalize_telegram_chat_id(chat_id)
        if group <= 0 or message <= 0:
            raise DownloadError("Telegram 投递账本收到无效消息标识")
        return service, group, message, target

    def claim(
        self,
        service_id: str,
        group_id: int,
        message_id: int,
        chat_id: str,
    ) -> TelegramDeliveryClaim:
        identity = self._identity(service_id, group_id, message_id, chat_id)
        now = time.time()
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            delivered = connection.execute(
                """
                SELECT status FROM deliveries
                WHERE service_id = ? AND group_id = ? AND message_id = ? AND chat_id = ?
                """,
                identity,
            ).fetchone()
            if delivered:
                status = str(delivered[0])
                return TelegramDeliveryClaim(
                    "uncertain" if status == "uncertain" else "delivered"
                )
            connection.execute(
                "DELETE FROM claims WHERE claimed_at < ?",
                (now - self.CLAIM_TTL_SECONDS,),
            )
            existing_claim = connection.execute(
                """
                SELECT claimed_at FROM claims
                WHERE service_id = ? AND group_id = ? AND message_id = ? AND chat_id = ?
                """,
                identity,
            ).fetchone()
            if existing_claim:
                claimed_at = float(existing_claim[0])
                return TelegramDeliveryClaim(
                    "in_flight",
                    expires_at=claimed_at + self.CLAIM_TTL_SECONDS,
                )
            lease_token = secrets.token_urlsafe(24)
            try:
                connection.execute(
                    """
                    INSERT INTO claims
                    (service_id, group_id, message_id, chat_id, claimed_at, lease_token)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (*identity, now, lease_token),
                )
            except sqlite3.IntegrityError:
                return TelegramDeliveryClaim(
                    "in_flight",
                    expires_at=now + self.CLAIM_TTL_SECONDS,
                )
            return TelegramDeliveryClaim(
                "acquired",
                lease_token=lease_token,
                expires_at=now + self.CLAIM_TTL_SECONDS,
            )

    def mark_delivered(
        self,
        service_id: str,
        group_id: int,
        message_id: int,
        chat_id: str,
        lease_token: str,
    ) -> bool:
        identity = self._identity(service_id, group_id, message_id, chat_id)
        delivered_at = format_timestamp(datetime.now(tz=UTC))
        with self.lock, closing(self._connect()) as connection, connection:
            owned = connection.execute(
                """
                SELECT 1 FROM claims
                WHERE service_id = ? AND group_id = ? AND message_id = ? AND chat_id = ?
                  AND lease_token = ?
                """,
                (*identity, lease_token),
            ).fetchone()
            connection.execute(
                """
                INSERT INTO deliveries
                (service_id, group_id, message_id, chat_id, delivered_at, status, error)
                VALUES (?, ?, ?, ?, ?, 'delivered', '')
                ON CONFLICT(service_id, group_id, message_id, chat_id) DO UPDATE SET
                    delivered_at = excluded.delivered_at,
                    status = 'delivered',
                    error = ''
                """,
                (*identity, delivered_at),
            )
            connection.execute(
                """
                DELETE FROM claims
                WHERE service_id = ? AND group_id = ? AND message_id = ? AND chat_id = ?
                  AND lease_token = ?
                """,
                (*identity, lease_token),
            )
            return bool(owned)

    def record_uncertain(
        self,
        service_id: str,
        group_id: int,
        message_id: int,
        chat_id: str,
        lease_token: str,
        error: str,
    ) -> bool:
        identity = self._identity(service_id, group_id, message_id, chat_id)
        recorded_at = format_timestamp(datetime.now(tz=UTC))
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            owned = connection.execute(
                """
                SELECT 1 FROM claims
                WHERE service_id = ? AND group_id = ? AND message_id = ? AND chat_id = ?
                  AND lease_token = ?
                """,
                (*identity, lease_token),
            ).fetchone()
            if not owned:
                return False
            connection.execute(
                """
                INSERT INTO deliveries
                (service_id, group_id, message_id, chat_id, delivered_at, status, error)
                VALUES (?, ?, ?, ?, ?, 'uncertain', ?)
                ON CONFLICT(service_id, group_id, message_id, chat_id) DO UPDATE SET
                    delivered_at = excluded.delivered_at,
                    status = 'uncertain',
                    error = excluded.error
                """,
                (*identity, recorded_at, str(error)[:1000]),
            )
            connection.execute(
                """
                DELETE FROM claims
                WHERE service_id = ? AND group_id = ? AND message_id = ? AND chat_id = ?
                  AND lease_token = ?
                """,
                (*identity, lease_token),
            )
            return True

    def release(
        self,
        service_id: str,
        group_id: int,
        message_id: int,
        chat_id: str,
        lease_token: str,
    ) -> None:
        identity = self._identity(service_id, group_id, message_id, chat_id)
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute(
                """
                DELETE FROM claims
                WHERE service_id = ? AND group_id = ? AND message_id = ? AND chat_id = ?
                  AND lease_token = ?
                """,
                (*identity, lease_token),
            )

    def seed_from_watch_state(self, watch_state_path: Path, chat_ids: list[str]) -> int:
        """One-time migration of existing watcher delivery IDs to current targets."""
        with self.lock, closing(self._connect()) as connection, connection:
            migrated = connection.execute(
                "SELECT 1 FROM ledger_meta WHERE key = 'watch_state_seed_v1'"
            ).fetchone()
            if migrated:
                return 0
        if not watch_state_path.is_file() or not chat_ids:
            with self.lock, closing(self._connect()) as connection, connection:
                connection.execute(
                    "INSERT OR REPLACE INTO ledger_meta(key, value) VALUES ('watch_state_seed_v1', ?)",
                    (format_timestamp(datetime.now(tz=UTC)),),
                )
            return 0
        try:
            state = json.loads(watch_state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise DownloadError("无法迁移已有 Telegram 投递状态") from exc
        if not isinstance(state, dict):
            raise DownloadError("已有后台抓取状态格式无效")
        rows: list[tuple[str, int, int, str, str]] = []
        delivered_at = format_timestamp(datetime.now(tz=UTC))
        services = state.get("services", {})
        if isinstance(services, dict):
            for service_id, service in services.items():
                if service_id not in {"nogizaka", "hinatazaka"} or not isinstance(service, dict):
                    continue
                groups = service.get("groups", {})
                if not isinstance(groups, dict):
                    continue
                for group_id, group in groups.items():
                    if not isinstance(group, dict):
                        continue
                    try:
                        normalized_group_id = int(group_id)
                    except (TypeError, ValueError):
                        continue
                    for message_id in group.get("delivered_ids", []):
                        try:
                            normalized_message_id = int(message_id)
                        except (TypeError, ValueError):
                            continue
                        if normalized_group_id <= 0 or normalized_message_id <= 0:
                            continue
                        for chat_id in chat_ids:
                            rows.append(
                                (
                                    service_id,
                                    normalized_group_id,
                                    normalized_message_id,
                                    normalize_telegram_chat_id(chat_id),
                                    delivered_at,
                                )
                            )
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            migrated = connection.execute(
                "SELECT 1 FROM ledger_meta WHERE key = 'watch_state_seed_v1'"
            ).fetchone()
            if migrated:
                return 0
            before = connection.total_changes
            connection.executemany(
                """
                INSERT OR IGNORE INTO deliveries
                (service_id, group_id, message_id, chat_id, delivered_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                rows,
            )
            inserted = connection.total_changes - before
            connection.execute(
                "INSERT INTO ledger_meta(key, value) VALUES ('watch_state_seed_v1', ?)",
                (format_timestamp(datetime.now(tz=UTC)),),
            )
        return inserted

    def list(self, limit: int = 100) -> list[dict[str, Any]]:
        capped = max(1, min(int(limit), 500))
        with self.lock, closing(self._connect()) as connection:
            rows = connection.execute(
                """
                SELECT service_id, group_id, message_id, chat_id, delivered_at,
                       status, error
                FROM deliveries
                ORDER BY CASE status WHEN 'uncertain' THEN 0 ELSE 1 END,
                         delivered_at DESC, service_id, group_id, message_id DESC
                LIMIT ?
                """,
                (capped,),
            ).fetchall()
        return [
            {
                "service_id": str(row[0]),
                "group_id": int(row[1]),
                "message_id": int(row[2]),
                "chat_id": str(row[3]),
                "delivered_at": str(row[4]),
                "status": str(row[5]),
                "error": str(row[6]),
            }
            for row in rows
        ]

    def status(
        self,
        service_id: str,
        group_id: int,
        message_id: int,
        chat_id: str,
    ) -> str:
        identity = self._identity(service_id, group_id, message_id, chat_id)
        with self.lock, closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT status FROM deliveries
                WHERE service_id = ? AND group_id = ? AND message_id = ? AND chat_id = ?
                """,
                identity,
            ).fetchone()
        return str(row[0]) if row is not None else ""

    def assume_delivered(
        self,
        service_id: str,
        group_id: int,
        message_id: int,
        chat_id: str,
    ) -> bool:
        identity = self._identity(service_id, group_id, message_id, chat_id)
        with self.lock, closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                UPDATE deliveries
                SET status = 'delivered', error = '', delivered_at = ?
                WHERE service_id = ? AND group_id = ? AND message_id = ? AND chat_id = ?
                  AND status = 'uncertain'
                """,
                (format_timestamp(datetime.now(tz=UTC)), *identity),
            )
            return cursor.rowcount > 0

    def allow_uncertain_retry(
        self,
        service_id: str,
        group_id: int,
        message_id: int,
        chat_id: str,
    ) -> bool:
        identity = self._identity(service_id, group_id, message_id, chat_id)
        with self.lock, closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                DELETE FROM deliveries
                WHERE service_id = ? AND group_id = ? AND message_id = ? AND chat_id = ?
                  AND status = 'uncertain'
                """,
                identity,
            )
            return cursor.rowcount > 0

    def forget(
        self,
        service_id: str,
        group_id: int,
        message_id: int,
        chat_id: str,
    ) -> bool:
        identity = self._identity(service_id, group_id, message_id, chat_id)
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM claims WHERE claimed_at < ?",
                (time.time() - self.CLAIM_TTL_SECONDS,),
            )
            active_claim = connection.execute(
                """
                SELECT 1 FROM claims
                WHERE service_id = ? AND group_id = ? AND message_id = ? AND chat_id = ?
                """,
                identity,
            ).fetchone()
            if active_claim:
                raise DownloadError("该目标当前正在发送，暂时不能移除去重记录")
            cursor = connection.execute(
                """
                DELETE FROM deliveries
                WHERE service_id = ? AND group_id = ? AND message_id = ? AND chat_id = ?
                """,
                identity,
            )
            return cursor.rowcount > 0


SESSION = SessionState()
TELEGRAM_DELIVERY_LEDGER = TelegramDeliveryLedger(
    ROOT / "state" / "telegram-deliveries.sqlite3"
)
DAILY_REPORT_STORE = DailyReportStore(
    ROOT / "state" / "operational-stats.sqlite3"
)
WATCHER: BackgroundWatcher | None = None
WATCHER_LOCK = threading.RLock()
TELEGRAM_CONSOLE: TelegramBotConsole | None = None
TELEGRAM_CONSOLE_LOCK = threading.RLock()
TELEGRAM_GET_UPDATES_LOCK = threading.Lock()
TOKEN_MAINTENANCE: TokenMaintenanceManager | None = None
TOKEN_MAINTENANCE_LOCK = threading.RLock()
BLOG_MANAGER: ArticleManager | None = None
BLOG_MANAGER_LOCK = threading.RLock()
PORTRAITS = Portraits(ROOT)
SCHEDULE = OfficialSchedule(ROOT / "state" / "schedule.json")
SPEECH = SpeechKit(ROOT / "speech")
# Set by the desktop program so that a second launch can raise its window.
SHOW_WINDOW: Callable[[], None] | None = None
# Set by the desktop program: shows a message and its title beside the tray, and
# where the window is to go when the user clicks on it.
DESKTOP_NOTICE: Callable[[str, str, dict[str, Any] | None], None] | None = None
# On a server that somebody has rented, see hosted.py: who may come in, and the screen for the sign-in.
GATE: Gate | None = None
SCREEN: VirtualScreen | None = None
NEXT_PLACE: dict[str, Any] | None = None
REMINDERS = Reminders(ROOT / "state" / "reminders.json")
MEETS = Meets(ROOT / "state" / "meets.json", ROOT / "downloads" / "meets")
FORTUNE = fortune.FortuneMusic(ROOT / "state" / "fortune.json", lambda: sign_ups_in_news())
QQ_BOT = QqBotQueue(ROOT / "state" / "qq-bot.sqlite3")
QQ_COPY = QqCopy(
    ROOT / "state" / "qq-copy",
    library=lambda: LIBRARY,
    article_store=lambda: get_blog_manager().store.path,
    schedule=lambda: SCHEDULE,
    upcoming=lambda service, first, last: upcoming(service, first, last),
    settings=lambda: qq_copy_settings(),
    checked=lambda: str(WATCHER.status().get("last_cycle_finished") or "") if WATCHER else "",
    changed=lambda: QQ_BOT.nudge(),
)
QQ_LINK = QqLink(lambda action, body, still_there: answer_remote_plugin(action, body, still_there))
CONFIG_WRITE_LOCK = threading.RLock()


def normalize_token(value: str) -> str:
    token = value.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token:
        raise DownloadError("请填写 Bearer Token")
    validate_token(token)
    return token


def normalize_telegram_token(value: str) -> str:
    token = value.strip()
    if not TELEGRAM_TOKEN_PATTERN.fullmatch(token):
        raise DownloadError("Telegram Bot Token 格式无效")
    return token


def normalize_telegram_chat_id(value: str) -> str:
    chat_id = value.strip()
    if not TELEGRAM_CHAT_PATTERN.fullmatch(chat_id):
        raise DownloadError("Telegram Chat ID 格式无效，可填写数字 ID 或 @频道用户名")
    return chat_id.lower() if chat_id.startswith("@") else chat_id


def telegram_chat_values(value: Any) -> list[str]:
    """Flatten UI/config target formats into raw Telegram chat identifiers."""
    if value is None:
        return []
    if isinstance(value, dict):
        if value.get("enabled", True) is False:
            return []
        return telegram_chat_values(value.get("chat_id", ""))
    if isinstance(value, (list, tuple)):
        result: list[str] = []
        for item in value:
            result.extend(telegram_chat_values(item))
        return result
    if isinstance(value, str):
        return [
            item
            for item in re.split(r"[\s,;，；]+", value.strip())
            if item
        ]
    raise DownloadError("Telegram 目标必须是 Chat ID、频道用户名或目标数组")


def normalize_telegram_chat_ids(value: Any) -> list[str]:
    targets: list[str] = []
    seen: set[str] = set()
    for item in telegram_chat_values(value):
        chat_id = normalize_telegram_chat_id(item)
        if chat_id not in seen:
            seen.add(chat_id)
            targets.append(chat_id)
    if not targets:
        raise DownloadError("请至少填写一个 Telegram Chat ID 或 @频道用户名")
    return targets


def load_local_config() -> dict[str, Any]:
    if not LOCAL_CONFIG_PATH.is_file():
        return {}
    try:
        data = json.loads(LOCAL_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DownloadError("config.local.json 无法读取或格式无效") from exc
    if not isinstance(data, dict):
        raise DownloadError("config.local.json 必须是 JSON 对象")
    vault = TokenVault(LOCAL_CONFIG_PATH.parent / "state" / "translation-secrets.dpapi.json")
    for section_name, secret_name in (
        ("watch", "watch_translation"),
        ("blog_rss", "blog_translation"),
    ):
        section = data.get(section_name, {})
        if not isinstance(section, dict):
            continue
        translation = section.get("translation", {})
        if not isinstance(translation, dict):
            continue
        if str(translation.get("api_key", "")).strip() != DPAPI_SECRET_MARKER:
            continue
        try:
            translation["api_key"] = vault.load(secret_name)
        except TokenStoreError:
            # Another Windows user or computer cannot read it: as good as none, and no reason
            # for everything else to stand still.
            translation["api_key"] = ""
    feeds = data.get("blog_rss")
    if isinstance(feeds, dict) and feeds.get("server_key") == DPAPI_SECRET_MARKER:
        try:
            feeds["server_key"] = vault.load("rss_server_key")
        except TokenStoreError:
            feeds["server_key"] = ""
    return data


def local_telegram_config() -> dict[str, Any]:
    data = load_local_config().get("telegram", {})
    if not isinstance(data, dict):
        raise DownloadError("config.local.json 中的 telegram 必须是对象")
    return data


def normalize_watch_translation_config(
    provider: str,
    api_key: str,
    model: str,
) -> dict[str, Any]:
    normalized_provider = provider.strip().lower()
    if normalized_provider not in {"deepseek", "openai"}:
        raise DownloadError("后台翻译服务只能是 deepseek 或 openai")
    normalized_key = api_key.strip()
    if not normalized_key:
        raise DownloadError("请先填写 API Key")
    return {
        "enabled": True,
        "provider": normalized_provider,
        "api_key": normalized_key,
        "model": model_now(normalized_provider, model),
        "require_translation": True,
    }


def write_local_config(data: dict[str, Any]) -> None:
    safe_data = json.loads(json.dumps(data, ensure_ascii=False))
    vault = TokenVault(LOCAL_CONFIG_PATH.parent / "state" / "translation-secrets.dpapi.json")
    for section_name, secret_name in (
        ("watch", "watch_translation"),
        ("blog_rss", "blog_translation"),
    ):
        section = safe_data.get(section_name, {})
        if not isinstance(section, dict):
            continue
        translation = section.get("translation", {})
        if not isinstance(translation, dict):
            continue
        api_key = str(translation.get("api_key", "")).strip()
        if not api_key:
            continue
        if api_key != DPAPI_SECRET_MARKER:
            try:
                vault.save(secret_name, api_key)
            except TokenStoreError as exc:
                raise DownloadError(f"无法加密 {section_name} 翻译 API Key：{exc}") from exc
        translation["api_key"] = DPAPI_SECRET_MARKER
    feeds = safe_data.get("blog_rss")
    if isinstance(feeds, dict) and feeds.get("server_key") not in {None, "", DPAPI_SECRET_MARKER}:
        try:
            vault.save("rss_server_key", str(feeds["server_key"]))
        except TokenStoreError as exc:
            raise DownloadError(f"无法加密 RSS 服务器的访问密钥：{exc}") from exc
        feeds["server_key"] = DPAPI_SECRET_MARKER
    temporary = LOCAL_CONFIG_PATH.with_suffix(LOCAL_CONFIG_PATH.suffix + ".tmp")
    temporary.write_text(
        json.dumps(safe_data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(LOCAL_CONFIG_PATH)
    if TELEGRAM_CONSOLE is not None:
        TELEGRAM_CONSOLE.trigger_reconnect()


def migrate_translation_secrets() -> None:
    if not LOCAL_CONFIG_PATH.is_file():
        return
    raw = json.loads(LOCAL_CONFIG_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise DownloadError("config.local.json 必须是 JSON 对象")
    needs_migration = False
    for section_name in ("watch", "blog_rss"):
        section = raw.get(section_name, {})
        translation = section.get("translation", {}) if isinstance(section, dict) else {}
        key = str(translation.get("api_key", "")).strip() if isinstance(translation, dict) else ""
        if key and key != DPAPI_SECRET_MARKER:
            needs_migration = True
    if needs_migration:
        write_local_config(raw)


TRY_SENTENCE = "今日は「乃木坂工事中」の収録でした！お疲れさまでした〜"


def saved_translation_key(provider: str) -> str:
    """The key that is kept for this service, so that nobody has to enter it again."""
    data = load_local_config()
    for name in ("watch", "blog_rss"):
        section = data.get(name)
        saved = section.get("translation") if isinstance(section, dict) else None
        if isinstance(saved, dict) and str(saved.get("provider", "deepseek")).strip().lower() == provider:
            if key := str(saved.get("api_key", "")).strip():
                return key
    return ""


def change_translation(body: dict[str, Any]) -> dict[str, Any]:
    """Save the service that translates, after it has really translated something."""
    if body.get("remove") is True:
        return forget_translation() | {"sample": ""}
    provider = str(body.get("provider", "")).strip().lower()
    api_key = str(body.get("api_key", "")).strip() or saved_translation_key(provider)
    translation = normalize_watch_translation_config(provider, api_key, str(body.get("model", "")))
    sample = ""
    if body.get("try") is True:
        sample = TranslationClient(
            TranslationSettings(True, provider, api_key, translation["model"], True)
        ).translate(TRY_SENTENCE)
    status = save_watch_translation_config(
        provider, api_key, translation["model"], enabled=body.get("enabled") is not False
    )
    if WATCHER is not None:
        WATCHER.trigger()
    return status | {"original": TRY_SENTENCE, "sample": sample}


def forget_translation() -> dict[str, Any]:
    with CONFIG_WRITE_LOCK:
        data = load_local_config()
        watch = data.get("watch")
        if isinstance(watch, dict) and isinstance(watch.get("translation"), dict):
            watch["translation"].pop("api_key", None)
            watch["translation"].update({"enabled": False, "require_translation": False})
        blog = data.get("blog_rss")
        if isinstance(blog, dict):
            blog.pop("translation", None)
        write_local_config(data)
        vault = TokenVault(LOCAL_CONFIG_PATH.parent / "state" / "translation-secrets.dpapi.json")
        try:
            vault.remove("watch_translation")
            vault.remove("blog_translation")
        except TokenStoreError as exc:
            raise DownloadError(f"无法删除翻译 API Key：{exc}") from exc
    return get_background_watcher().status()


def save_watch_translation_config(
    provider: str,
    api_key: str,
    model: str,
    *,
    enabled: bool = True,
) -> dict[str, Any]:
    translation = normalize_watch_translation_config(provider, api_key, model)
    # Without translating there is nothing a message would have to wait for.
    translation.update({"enabled": enabled, "require_translation": enabled})
    with CONFIG_WRITE_LOCK:
        data = load_local_config()
        watch = data.setdefault("watch", {})
        if not isinstance(watch, dict):
            raise DownloadError("config.local.json 中的 watch 必须是对象")
        watch.setdefault("enabled", True)
        watch.setdefault("poll_interval_seconds", 120)
        watch.setdefault("initial_lookback_hours", 24)
        watch.setdefault("subscription_mode", "all_paid_active")
        watch.setdefault("download_media", True)
        watch.setdefault("send_telegram", bool(configured_telegram_chat_ids()))
        watch.setdefault(
            "services",
            {
                "nogizaka": {"enabled": True, "group_ids": []},
                "hinatazaka": {"enabled": True, "group_ids": []},
            },
        )
        watch["translation"] = translation
        write_local_config(data)
    return get_background_watcher().status()


def blog_rss_status() -> dict[str, Any]:
    try:
        return get_blog_manager().status()
    except BlogRssError as exc:
        raise DownloadError(str(exc)) from exc


def change_blog_config(change: Callable[[dict[str, Any]], None]) -> BlogSettings:
    """Change the section for blogs and news, unless the result makes no sense."""
    with CONFIG_WRITE_LOCK:
        data = load_local_config()
        section = data.setdefault("blog_rss", {})
        if not isinstance(section, dict):
            raise DownloadError("config.local.json 中的 blog_rss 必须是对象")
        change(section)
        settings = BlogSettings.load(data)
        write_local_config(data)
    return settings


def save_site_settings(body: dict[str, Any]) -> dict[str, Any]:
    """Everything the page sends along is changed, the rest stays as it is."""

    def change(section: dict[str, Any]) -> None:
        current = BlogSettings.load({"blog_rss": section})
        server, server_key = current.server, current.server_key
        if "server" in body:
            address, key = split_server(str(body["server"] or ""))
            # A key belongs to one server only.
            server_key = key or (server_key if address == server else "")
            server = address
        if isinstance(body.get("server_key"), str):
            server_key = body["server_key"].strip()
        extra = body.get("extra_urls", list(current.extra_urls))
        if isinstance(extra, str):
            extra = extra.splitlines()
        section.update(server=server, server_key=server_key, rss_urls=extra)
        sources = body.get("sources")
        sources = sources if isinstance(sources, dict) else {}
        section["sources"] = {
            source: flags | {
                name: value for name, value in (sources.get(source) or {}).items() if name in flags
            }
            for source, flags in current.sources.items()
        }
        for name in (
            "enabled", "subscribed_only", "pictures", "poll_interval_seconds",
            "render_png", "theme", "page_width", "page_height",
        ):
            if name in body:
                section[name] = body[name]

    return apply_blog_settings(change_blog_config(change))


def apply_blog_settings(settings: BlogSettings) -> dict[str, Any]:
    manager = get_blog_manager()
    if settings.enabled:
        manager.start()
        manager.trigger()
    else:
        manager.stop()
    return manager.status()


def blog_translation_config_status() -> dict[str, Any]:
    data = load_local_config()
    blog = data.get("blog_rss", {})
    blog = blog if isinstance(blog, dict) else {}
    watch = data.get("watch", {})
    watch = watch if isinstance(watch, dict) else {}
    blog_translation = blog.get("translation")
    watch_translation = watch.get("translation")
    source = ""
    if isinstance(blog_translation, dict) and str(blog_translation.get("api_key", "")).strip():
        source = "blog"
    elif isinstance(watch_translation, dict) and str(watch_translation.get("api_key", "")).strip():
        source = "watch"
    try:
        settings = BlogSettings.load(data).translation
    except BlogRssError as exc:
        raise DownloadError(str(exc)) from exc
    return {
        "configured": bool(settings.api_key),
        "provider": settings.provider,
        "model": settings.model,
        "source": source,
        "source_label": {
            "blog": "Blog 工作台专用 Key",
            "watch": "正在复用 Message 后台 Key",
        }.get(source, "尚未保存 Key"),
    }


def save_blog_translation_config(
    provider: str,
    api_key: str,
    model: str,
) -> dict[str, Any]:
    settings = manual_blog_translation_settings(provider, api_key, model)
    with CONFIG_WRITE_LOCK:
        data = load_local_config()
        blog = data.setdefault("blog_rss", {})
        if not isinstance(blog, dict):
            raise DownloadError("config.local.json 中的 blog_rss 必须是对象")
        blog["translation"] = {
            "enabled": True,
            "provider": settings.provider,
            "api_key": settings.api_key,
            "model": settings.model,
        }
        write_local_config(data)
    if BLOG_MANAGER is not None:
        BLOG_MANAGER.trigger()
    return blog_translation_config_status()


def delete_blog_translation_config() -> dict[str, Any]:
    with CONFIG_WRITE_LOCK:
        data = load_local_config()
        blog = data.get("blog_rss", {})
        if isinstance(blog, dict):
            blog.pop("translation", None)
        write_local_config(data)
        vault = TokenVault(LOCAL_CONFIG_PATH.parent / "state" / "translation-secrets.dpapi.json")
        try:
            vault.remove("blog_translation")
        except TokenStoreError as exc:
            raise DownloadError(f"无法删除 Blog 翻译 API Key：{exc}") from exc
    if BLOG_MANAGER is not None:
        BLOG_MANAGER.trigger()
    return blog_translation_config_status()


def set_blog_rss_enabled(enabled: bool) -> dict[str, Any]:
    return apply_blog_settings(change_blog_config(lambda section: section.update(enabled=bool(enabled))))


def manual_blog_translation_settings(
    provider: str,
    api_key: str,
    model: str,
) -> BlogTranslationSettings:
    normalized = provider.strip().lower() or "openai"
    providers = blog_public_providers()
    if normalized not in providers:
        raise DownloadError("Blog 翻译服务无效")
    key = api_key.strip()
    if not key:
        try:
            saved = BlogSettings.load(load_local_config()).translation
        except BlogRssError as exc:
            raise DownloadError(str(exc)) from exc
        if not saved.api_key:
            raise DownloadError(f"缺少 {providers[normalized]['label']} API Key，请先保存")
        if saved.provider != normalized:
            saved_label = providers.get(saved.provider, {}).get("label", saved.provider)
            raise DownloadError(
                f"当前保存的是 {saved_label} Key；请切换翻译服务或保存新的 Key"
            )
        key = saved.api_key
        selected_model = model.strip() or saved.model
    else:
        selected_model = model.strip() or providers[normalized]["defaultModel"]
    if not re.fullmatch(r"[A-Za-z0-9._:-]+", selected_model):
        raise DownloadError("Blog 翻译模型名称无效")
    return BlogTranslationSettings(True, normalized, key, selected_model)


def resolve_telegram_token(value: str = "") -> str:
    token = value.strip() or str(local_telegram_config().get("bot_token", "")).strip()
    return normalize_telegram_token(token)


def resolve_telegram_console_token() -> str:
    telegram = local_telegram_config()
    raw_console = telegram.get("bot_console", {})
    console = raw_console if isinstance(raw_console, dict) else {}
    dedicated = str(console.get("bot_token", "")).strip()
    return resolve_telegram_token(dedicated)


def configured_telegram_chat_ids(config: dict[str, Any] | None = None) -> list[str]:
    telegram = config if config is not None else local_telegram_config()
    if telegram_chat_values(telegram.get("targets")):
        return normalize_telegram_chat_ids(telegram["targets"])
    if telegram_chat_values(telegram.get("chat_ids")):
        return normalize_telegram_chat_ids(telegram["chat_ids"])
    if telegram_chat_values(telegram.get("chat_id")):
        return normalize_telegram_chat_ids(telegram["chat_id"])
    return []


def configured_token_expiry_warning_chat_ids(
    config: dict[str, Any] | None = None,
) -> list[str]:
    telegram = config if config is not None else local_telegram_config()
    warning_targets = telegram.get("token_expiry_warning_targets")
    if telegram_chat_values(warning_targets):
        return normalize_telegram_chat_ids(warning_targets)
    return configured_notification_chat_ids(telegram)


def configured_notification_chat_ids(
    config: dict[str, Any] | None = None,
) -> list[str]:
    telegram = config if config is not None else local_telegram_config()
    notification_targets = telegram.get("notification_targets")
    if telegram_chat_values(notification_targets):
        return normalize_telegram_chat_ids(notification_targets)
    return configured_telegram_chat_ids(telegram)


def configured_report_chat_ids(
    config: dict[str, Any] | None = None,
) -> list[str]:
    telegram = config if config is not None else local_telegram_config()
    report_targets = telegram.get("report_targets")
    if telegram_chat_values(report_targets):
        return normalize_telegram_chat_ids(report_targets)
    return configured_notification_chat_ids(telegram)


def resolve_telegram_chat_ids(value: Any = None) -> list[str]:
    if telegram_chat_values(value):
        return normalize_telegram_chat_ids(value)
    configured = configured_telegram_chat_ids()
    if not configured:
        raise DownloadError("请至少填写一个 Telegram Chat ID 或 @频道用户名")
    return configured


def resolve_telegram_chat_id(value: str = "") -> str:
    """Backward-compatible accessor for integrations that still expect one target."""
    return resolve_telegram_chat_ids(value)[0]


def telegram_config_status() -> dict[str, Any]:
    config = local_telegram_config()
    token = str(config.get("bot_token", "")).strip()
    chat_ids = configured_telegram_chat_ids(config)
    configured = False
    if token and chat_ids:
        normalize_telegram_token(token)
        configured = True
    return {
        "configured": configured,
        "chat_id": chat_ids[0] if configured else "",
        "chat_ids": chat_ids if configured else [],
        "target_count": len(chat_ids) if configured else 0,
        "protect_content": bool(config.get("protect_content", True)),
        "bot_name": str(config.get("bot_name", "")) if configured else "",
        "bot_username": str(config.get("bot_username", "")) if configured else "",
        "targets": telegram_target_names(config, chat_ids) if configured else [],
        "send": configured and WatchSettings.load(LOCAL_CONFIG_PATH).send_telegram,
    }


def telegram_target_names(config: dict[str, Any], chat_ids: list[str]) -> list[dict[str, str]]:
    saved = config.get("targets")
    names = {
        str(item.get("chat_id", "")): str(item.get("name") or "")
        for item in (saved if isinstance(saved, list) else []) if isinstance(item, dict)
    }
    return [{"chat_id": chat_id, "name": names.get(chat_id) or chat_id} for chat_id in chat_ids]


def connect_telegram(body: dict[str, Any]) -> dict[str, Any]:
    """Ask Telegram about the bot and its chats, and only then keep them."""
    token = resolve_telegram_token(str(body.get("bot_token", "")))
    found = test_telegram_bot(token, body.get("chat_ids", ""))
    with CONFIG_WRITE_LOCK:
        data = load_local_config()
        telegram = data.setdefault("telegram", {})
        watch = data.setdefault("watch", {})
        if not isinstance(telegram, dict) or not isinstance(watch, dict):
            raise DownloadError("config.local.json 中的 telegram 和 watch 必须是对象")
        telegram.update(
            bot_token=token,
            bot_name=str(found["bot_name"]),
            bot_username=str(found["bot_username"]),
            targets=[
                {"name": item["chat_name"], "chat_id": item["chat_id"], "enabled": True}
                for item in found["targets"]
            ],
        )
        telegram.setdefault("protect_content", True)
        telegram.pop("chat_id", None)
        telegram.pop("chat_ids", None)
        watch["send_telegram"] = True
        write_local_config(data)
    if WATCHER is not None:
        WATCHER.trigger()
    return telegram_config_status()


def change_telegram(body: dict[str, Any]) -> dict[str, Any]:
    with CONFIG_WRITE_LOCK:
        data = load_local_config()
        telegram = data.setdefault("telegram", {})
        watch = data.setdefault("watch", {})
        if not isinstance(telegram, dict) or not isinstance(watch, dict):
            raise DownloadError("config.local.json 中的 telegram 和 watch 必须是对象")
        if isinstance(body.get("protect_content"), bool):
            telegram["protect_content"] = body["protect_content"]
        if isinstance(body.get("send"), bool):
            watch["send_telegram"] = body["send"]
        if body.get("disconnect") is True:
            for name in ("bot_token", "bot_name", "bot_username", "targets", "chat_id", "chat_ids"):
                telegram.pop(name, None)
            watch["send_telegram"] = False
        write_local_config(data)
    return telegram_config_status()


def telegram_routing_status() -> dict[str, Any]:
    data = load_local_config()
    telegram = data.get("telegram", {})
    if not isinstance(telegram, dict):
        raise DownloadError("config.local.json 中的 telegram 必须是对象")
    token = str(telegram.get("bot_token", "")).strip()
    content_targets = configured_telegram_chat_ids(telegram)
    notification_targets = configured_notification_chat_ids(telegram)
    token_targets = configured_token_expiry_warning_chat_ids(telegram)
    report_targets = configured_report_chat_ids(telegram)
    report = public_report_settings(data)
    report["targets"] = report_targets
    try:
        report["status"] = get_background_watcher().daily_report_status()
    except (DownloadError, OSError, ValueError, sqlite3.Error):
        report["status"] = DAILY_REPORT_STORE.status()
    return {
        "bot_configured": bool(token),
        "content_targets": content_targets,
        "notification_targets": notification_targets,
        "token_expiry_warning_targets": token_targets,
        "report_targets": report_targets,
        "protect_content": bool(telegram.get("protect_content", True)),
        "daily_report": report,
    }


def save_telegram_routing(
    content_targets: Any,
    notification_targets: Any,
    token_expiry_warning_targets: Any,
    report_targets: Any,
    protect_content: bool,
    report_enabled: bool,
) -> dict[str, Any]:
    content = normalize_telegram_chat_ids(content_targets)
    # Nothing given: they go where the messages go.
    notifications, token_warnings, reports = (
        normalize_telegram_chat_ids(value) if telegram_chat_values(value) else []
        for value in (notification_targets, token_expiry_warning_targets, report_targets)
    )
    with CONFIG_WRITE_LOCK:
        data = load_local_config()
        telegram = data.setdefault("telegram", {})
        if not isinstance(telegram, dict):
            raise DownloadError("config.local.json 中的 telegram 必须是对象")
        telegram["targets"] = [
            target | {"enabled": True} for target in telegram_target_names(telegram, content)
        ]
        telegram["notification_targets"] = notifications
        telegram["token_expiry_warning_targets"] = token_warnings
        telegram["report_targets"] = reports
        telegram["protect_content"] = bool(protect_content)
        telegram.pop("chat_id", None)
        telegram.pop("chat_ids", None)
        watch = data.setdefault("watch", {})
        if not isinstance(watch, dict):
            raise DownloadError("config.local.json 中的 watch 必须是对象")
        watch["daily_report"] = {
            "enabled": bool(report_enabled),
            "hour": 12,
            "minute": 0,
            "timezone": "Asia/Shanghai",
            "window": "previous_24_hours",
        }
        write_local_config(data)
    if WATCHER is not None:
        WATCHER.trigger()
    return telegram_routing_status()


def configured_telegram_template(
    config: dict[str, Any] | None = None,
) -> TelegramTemplateSettings:
    telegram = config if config is not None else local_telegram_config()
    try:
        return normalize_template_settings(telegram.get("message_template", {}))
    except DownloadError as exc:
        print(f"Telegram 推送模板配置无效，已回退默认模板：{exc}")
        return DEFAULT_TEMPLATE_SETTINGS


def telegram_template_preview(
    settings_value: Any = None,
    preview_type: str = "text",
) -> dict[str, Any]:
    settings = (
        normalize_template_settings(settings_value)
        if isinstance(settings_value, dict)
        else configured_telegram_template()
    )
    selected_type = preview_type.strip().lower()
    if selected_type not in {"text", "photo", "video"}:
        raise DownloadError("模板预览类型只能是 text、photo 或 video")
    sample = {
        "id": 20260717,
        "type": selected_type,
        "published_at": "2026-07-17T03:30:00Z",
        "text": "今日は撮影でした。とても楽しかったです！",
        "translation_zh": "今天参加了拍摄，非常开心！",
    }
    context, media = template_context(sample, "示例成员", "nogizaka")
    return {
        "preview_type": selected_type,
        "rendered": render_telegram_template(settings, context, media=media),
    }


def telegram_template_status() -> dict[str, Any]:
    settings = configured_telegram_template()
    result = template_payload(settings)
    result["preview"] = telegram_template_preview(
        settings.public(), "text"
    )["rendered"]
    targets = configured_report_chat_ids()
    result["test_target"] = targets[0] if targets else ""
    return result


def save_telegram_template(settings_value: Any) -> dict[str, Any]:
    settings = normalize_template_settings(settings_value)
    with CONFIG_WRITE_LOCK:
        data = load_local_config()
        telegram = data.setdefault("telegram", {})
        if not isinstance(telegram, dict):
            raise DownloadError("config.local.json 中的 telegram 必须是对象")
        telegram["message_template"] = settings.public()
        write_local_config(data)
    return telegram_template_status()


def send_telegram_template_test(
    settings_value: Any,
    preview_type: str,
) -> dict[str, Any]:
    targets = configured_report_chat_ids()
    if not targets:
        raise DownloadError("请先配置每日报告或个人通知目标")
    preview = telegram_template_preview(settings_value, preview_type)
    target = targets[0]
    telegram = local_telegram_config()
    calls = send_telegram_text(
        resolve_telegram_token(),
        target,
        "【推送模板测试】\n\n" + preview["rendered"],
        bool(telegram.get("protect_content", True)),
    )
    return {
        "sent": True,
        "target": target,
        "preview_type": preview["preview_type"],
        "api_calls": calls,
    }


def migrate_telegram_delivery_ledger(chat_ids: list[str] | None = None) -> int:
    targets = chat_ids if chat_ids is not None else resolve_telegram_chat_ids()
    return TELEGRAM_DELIVERY_LEDGER.seed_from_watch_state(
        ROOT / "state" / "watch-state.json",
        targets,
    )


def enable_auto_subscribed_watch(
    provider: str,
    api_key: str,
    model: str,
    bot_token: str,
    chat_ids: Any,
    protect_content: bool,
) -> dict[str, Any]:
    """Persist and start the full paid-subscription -> translation -> TG pipeline."""
    translation = normalize_watch_translation_config(provider, api_key, model)
    token = resolve_telegram_token(bot_token)
    targets = resolve_telegram_chat_ids(chat_ids)
    with CONFIG_WRITE_LOCK:
        data = load_local_config()
        telegram = data.setdefault("telegram", {})
        if not isinstance(telegram, dict):
            raise DownloadError("config.local.json 中的 telegram 必须是对象")
        telegram["bot_token"] = token
        telegram["targets"] = [
            {"chat_id": chat_id, "enabled": True} for chat_id in targets
        ]
        telegram["protect_content"] = bool(protect_content)
        telegram.pop("chat_id", None)
        telegram.pop("chat_ids", None)

        watch = data.setdefault("watch", {})
        if not isinstance(watch, dict):
            raise DownloadError("config.local.json 中的 watch 必须是对象")
        try:
            poll_interval = int(watch.get("poll_interval_seconds", 120))
        except (TypeError, ValueError):
            poll_interval = 120
        if not 30 <= poll_interval <= 86400:
            poll_interval = 120
        try:
            lookback = int(watch.get("initial_lookback_hours", 24))
        except (TypeError, ValueError):
            lookback = 24
        if not 0 <= lookback <= 720:
            lookback = 24
        watch.update(
            {
                "enabled": True,
                "poll_interval_seconds": poll_interval,
                "initial_lookback_hours": lookback,
                "subscription_mode": "all_paid_active",
                "download_media": True,
                "send_telegram": True,
                "translation": translation,
                "services": {
                    "nogizaka": {"enabled": True, "group_ids": []},
                    "hinatazaka": {"enabled": True, "group_ids": []},
                },
            }
        )
        write_local_config(data)

    watcher = get_background_watcher()
    watcher.start()
    watcher.trigger()
    return watcher.status()


def set_message_receiving(enabled: bool) -> dict[str, Any]:
    """Turn the background download of new messages on or off.

    Telegram and translation keep their settings.  Where the user never
    configured them, messages are simply kept on this computer.
    """
    with CONFIG_WRITE_LOCK:
        data = load_local_config()
        watch = data.setdefault("watch", {})
        if not isinstance(watch, dict):
            raise DownloadError("config.local.json 中的 watch 必须是对象")
        translation = watch.setdefault("translation", {})
        if not isinstance(translation, dict):
            raise DownloadError("watch.translation 必须是对象")
        watch["enabled"] = enabled
        watch.setdefault("send_telegram", bool(configured_telegram_chat_ids()))
        if not str(translation.get("api_key", "")).strip():
            # Without a key every message would end up in the failure queue.
            translation.update({"enabled": False, "require_translation": False})
        write_local_config(data)
    watcher = get_background_watcher()
    if enabled:
        watcher.start()
        watcher.trigger()
    return watcher.status()


def telegram_multipart(
    fields: dict[str, Any],
    file_field: str,
    file_path: Path,
) -> tuple[bytes, str]:
    boundary = f"----n46msg{secrets.token_hex(12)}"
    body = bytearray()

    def append_line(value: str = "") -> None:
        body.extend(value.encode("utf-8"))
        body.extend(b"\r\n")

    for name, value in fields.items():
        append_line(f"--{boundary}")
        append_line(f'Content-Disposition: form-data; name="{name}"')
        append_line()
        if isinstance(value, bool):
            append_line("true" if value else "false")
        else:
            append_line(str(value))

    filename = file_path.name.replace('"', "_").replace("\r", "_").replace("\n", "_")
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    append_line(f"--{boundary}")
    append_line(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"'
    )
    append_line(f"Content-Type: {content_type}")
    append_line()
    body.extend(file_path.read_bytes())
    body.extend(b"\r\n")
    append_line(f"--{boundary}--")
    return bytes(body), boundary


def telegram_multipart_many(
    fields: dict[str, Any],
    files: list[tuple[str, Path]],
) -> tuple[bytes, str]:
    boundary = f"----n46msg{secrets.token_hex(12)}"
    body = bytearray()

    def append_line(value: str = "") -> None:
        body.extend(value.encode("utf-8"))
        body.extend(b"\r\n")

    for name, value in fields.items():
        append_line(f"--{boundary}")
        append_line(f'Content-Disposition: form-data; name="{name}"')
        append_line()
        if isinstance(value, bool):
            append_line("true" if value else "false")
        else:
            append_line(str(value))
    for field_name, file_path in files:
        filename = file_path.name.replace('"', "_").replace("\r", "_").replace("\n", "_")
        content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        append_line(f"--{boundary}")
        append_line(
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"'
        )
        append_line(f"Content-Type: {content_type}")
        append_line()
        body.extend(file_path.read_bytes())
        body.extend(b"\r\n")
    append_line(f"--{boundary}--")
    return bytes(body), boundary


def _telegram_api_request_unlocked(
    bot_token: str,
    method: str,
    fields: dict[str, Any] | None = None,
    file_field: str | None = None,
    file_path: Path | None = None,
    request_timeout: float = 90,
    file_fields: list[tuple[str, Path]] | None = None,
) -> Any:
    token = normalize_telegram_token(bot_token)
    payload = fields or {}
    headers = {"User-Agent": "Mozilla/5.0"}
    if file_fields:
        data, boundary = telegram_multipart_many(payload, file_fields)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    elif file_field and file_path:
        data, boundary = telegram_multipart(payload, file_field, file_path)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    else:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    request = Request(
        f"{TELEGRAM_API_BASE}/bot{token}/{method}",
        data=data,
        headers=headers,
        method="POST",
    )
    try:
        with urlopen(request, timeout=max(1.0, min(float(request_timeout), 120.0))) as response:
            result = json.loads(response.read())
    except HTTPError as exc:
        try:
            error_data = json.loads(exc.read())
            description = str(error_data.get("description", "")).strip()
        except (json.JSONDecodeError, AttributeError):
            description = ""
        if method.startswith("send") and exc.code >= 500:
            raise TelegramDeliveryUncertainError(
                f"Telegram API HTTP {exc.code}，远端是否已接收无法确认"
            ) from exc
        raise DownloadError(
            f"Telegram API：{description or f'HTTP {exc.code}'}"
        ) from exc
    except URLError as exc:
        error = f"无法连接 Telegram API：{exc.reason}"
        if method.startswith("send"):
            raise TelegramDeliveryUncertainError(
                error + "；远端是否已接收无法确认"
            ) from exc
        raise DownloadError(error) from exc
    except OSError as exc:
        error = f"Telegram API 连接中断：{exc}"
        if method.startswith("send"):
            raise TelegramDeliveryUncertainError(
                error + "；远端是否已接收无法确认"
            ) from exc
        raise DownloadError(error) from exc
    except json.JSONDecodeError as exc:
        if method.startswith("send"):
            raise TelegramDeliveryUncertainError(
                "Telegram API 返回无效 JSON，远端是否已接收无法确认"
            ) from exc
        raise DownloadError("Telegram API 返回了无效 JSON") from exc
    if not isinstance(result, dict) or not result.get("ok"):
        description = str(result.get("description", "未知错误")) if isinstance(result, dict) else "未知错误"
        try:
            error_code = int(result.get("error_code", 0)) if isinstance(result, dict) else 0
        except (TypeError, ValueError):
            error_code = 0
        if method.startswith("send") and error_code >= 500:
            raise TelegramDeliveryUncertainError(
                f"Telegram API：{description}；远端是否已接收无法确认"
            )
        raise DownloadError(f"Telegram API：{description}")
    return result.get("result")


def telegram_api_request(
    bot_token: str,
    method: str,
    fields: dict[str, Any] | None = None,
    file_field: str | None = None,
    file_path: Path | None = None,
    request_timeout: float = 90,
    file_fields: list[tuple[str, Path]] | None = None,
) -> Any:
    request = lambda: _telegram_api_request_unlocked(
        bot_token,
        method,
        fields,
        file_field,
        file_path,
        request_timeout,
        file_fields,
    )
    if method == "getUpdates":
        with TELEGRAM_GET_UPDATES_LOCK:
            return request()
    return request()


def test_telegram_bot(bot_token: str, chat_ids: Any) -> dict[str, Any]:
    token = resolve_telegram_token(bot_token)
    targets = resolve_telegram_chat_ids(chat_ids)
    bot = telegram_api_request(token, "getMe")
    if not isinstance(bot, dict):
        raise DownloadError("Telegram API 返回的机器人信息无效")
    tested_targets: list[dict[str, str]] = []
    for target in targets:
        chat = telegram_api_request(token, "getChat", {"chat_id": target})
        if not isinstance(chat, dict):
            raise DownloadError(f"Telegram API 返回了无效会话信息：{target}")
        tested_targets.append(
            {
                "chat_id": target,
                "chat_name": str(
                    chat.get("title")
                    or chat.get("username")
                    or chat.get("first_name")
                    or target
                ),
            }
        )
    return {
        "bot_name": bot.get("first_name", ""),
        "bot_username": bot.get("username", ""),
        "chat_name": tested_targets[0]["chat_name"],
        "targets": tested_targets,
        "target_count": len(tested_targets),
    }


def list_telegram_chats(bot_token: str) -> list[dict[str, Any]]:
    token = resolve_telegram_token(bot_token)
    if TELEGRAM_CONSOLE is not None and TELEGRAM_CONSOLE.status().get("running"):
        chats = {item["id"]: item for item in TELEGRAM_CONSOLE.recent_chats()}
        for chat_id in (
            configured_telegram_chat_ids()
            + configured_notification_chat_ids()
            + configured_report_chat_ids()
        ):
            if chat_id in chats:
                continue
            try:
                chat = telegram_api_request(token, "getChat", {"chat_id": chat_id})
            except DownloadError:
                continue
            if not isinstance(chat, dict):
                continue
            chats[chat_id] = {
                "id": chat_id,
                "name": str(
                    chat.get("title")
                    or chat.get("username")
                    or chat.get("first_name")
                    or chat_id
                ),
                "type": str(chat.get("type", "")),
            }
        return list(chats.values())
    updates = telegram_api_request(
        token,
        "getUpdates",
        {
            "limit": 100,
            "timeout": 0,
            "allowed_updates": ["message", "channel_post", "my_chat_member"],
        },
    )
    if not isinstance(updates, list):
        raise DownloadError("Telegram API 返回的最近会话列表无效")
    chats: dict[str, dict[str, Any]] = {}
    for update in updates:
        if not isinstance(update, dict):
            continue
        chat = None
        for key in ("message", "channel_post", "my_chat_member"):
            event = update.get(key)
            if isinstance(event, dict) and isinstance(event.get("chat"), dict):
                chat = event["chat"]
                break
        if not chat or chat.get("id") is None:
            continue
        chat_id = str(chat["id"])
        name = (
            chat.get("title")
            or chat.get("username")
            or " ".join(
                part
                for part in (chat.get("first_name"), chat.get("last_name"))
                if part
            )
            or chat_id
        )
        chats[chat_id] = {
            "id": chat_id,
            "name": name,
            "type": chat.get("type", ""),
        }
    return list(chats.values())


def split_telegram_text(value: str, limit: int = TELEGRAM_TEXT_LIMIT) -> list[str]:
    remaining = value.strip()
    chunks: list[str] = []
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break
        cut = remaining.rfind("\n", 0, limit + 1)
        if cut < limit // 2:
            cut = limit
        chunk = remaining[:cut].rstrip()
        if chunk:
            chunks.append(chunk)
        remaining = remaining[cut:].lstrip("\n")
    return chunks


def telegram_message_text(
    message: dict[str, Any],
    member_name: str,
    service_id: str = "nogizaka",
    template_settings: TelegramTemplateSettings | None = None,
) -> str:
    message = message | {"translation_zh": wording.RULES.proper(str(message.get("translation_zh") or ""))}
    return message_text(message, member_name, service_id, template_settings or configured_telegram_template())


def archive_roots(service_id: str, group_id: int) -> list[Path]:
    service = get_service_profile(service_id)
    roots = [
        (DOWNLOAD_ROOT / service.service_id / f"group-{group_id}").resolve()
    ]
    if service.service_id == "nogizaka":
        roots.append((DOWNLOAD_ROOT / f"group-{group_id}").resolve())
    for root in roots:
        root.relative_to(DOWNLOAD_ROOT.resolve())
    return roots


def archive_root(service_id: str, group_id: int) -> Path:
    return archive_roots(service_id, group_id)[0]


def telegram_delivery_records(limit: int = 100) -> dict[str, Any]:
    try:
        items = TELEGRAM_DELIVERY_LEDGER.list(limit)
    except sqlite3.Error as exc:
        raise DownloadError(f"无法读取 Telegram 投递账本：{exc}") from exc
    group_names: dict[tuple[str, int], str] = {}
    for item in items:
        key = (str(item["service_id"]), int(item["group_id"]))
        if key not in group_names:
            name = ""
            group_path = archive_root(*key) / "group.json"
            if group_path.is_file():
                try:
                    group_data = json.loads(group_path.read_text(encoding="utf-8"))
                    if isinstance(group_data, dict):
                        name = str(group_data.get("name", ""))
                except (OSError, json.JSONDecodeError):
                    pass
            group_names[key] = name
        item["member_name"] = group_names[key]
        item["service_name"] = get_service_profile(key[0]).name
    counts = {
        "delivered": sum(item.get("status") == "delivered" for item in items),
        "uncertain": sum(item.get("status") == "uncertain" for item in items),
    }
    return {"items": items, "count": len(items), "counts": counts}


def record_daily_report_event(
    metric: str,
    service_id: str,
    group_id: int,
    member_name: str,
    message: dict[str, Any],
) -> None:
    try:
        if metric == "message":
            DAILY_REPORT_STORE.record_message(
                service_id, group_id, member_name, message
            )
        elif metric == "duplicate":
            DAILY_REPORT_STORE.record_duplicate(
                service_id,
                group_id,
                member_name,
                int(message.get("id", 0)),
            )
        elif metric == "failed":
            DAILY_REPORT_STORE.record_failure(
                service_id,
                group_id,
                member_name,
                int(message.get("id", 0)),
            )
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"日报统计写入失败：{exc}")


def forget_telegram_delivery(
    service_id: str,
    group_id: int,
    message_id: int,
    chat_id: str,
) -> dict[str, Any]:
    try:
        removed = TELEGRAM_DELIVERY_LEDGER.forget(
            service_id,
            group_id,
            message_id,
            chat_id,
        )
    except sqlite3.Error as exc:
        raise DownloadError(f"无法更新 Telegram 投递账本：{exc}") from exc
    if not removed:
        raise DownloadError("找不到这条 Telegram 投递记录")
    return {"removed": True}


def assume_telegram_delivery(
    service_id: str,
    group_id: int,
    message_id: int,
    chat_id: str,
) -> dict[str, Any]:
    try:
        updated = TELEGRAM_DELIVERY_LEDGER.assume_delivered(
            service_id,
            group_id,
            message_id,
            chat_id,
        )
    except sqlite3.Error as exc:
        raise DownloadError(f"无法更新 Telegram 投递账本：{exc}") from exc
    if not updated:
        raise DownloadError("找不到状态不确定的 Telegram 投递记录")
    queue_resolved = False
    if WATCHER is not None:
        try:
            record = WATCHER.failures.get_identity(
                service_id,
                group_id,
                message_id,
            )
            if record and str(record.get("status", "")) == "uncertain":
                payload = json.loads(str(record.get("payload_json", "{}")))
                raw_targets = payload.get("telegram_targets", []) if isinstance(payload, dict) else []
                targets = normalize_telegram_chat_ids(raw_targets) if raw_targets else []
                if targets and all(
                    TELEGRAM_DELIVERY_LEDGER.status(
                        service_id,
                        group_id,
                        message_id,
                        target,
                    ) == "delivered"
                    for target in targets
                ):
                    WATCHER.dismiss_failure(int(record["id"]))
                    queue_resolved = True
        except (DownloadError, OSError, ValueError, KeyError, sqlite3.Error, json.JSONDecodeError):
            queue_resolved = False
    return {"assumed_delivered": True, "failure_queue_resolved": queue_resolved}


def prepare_uncertain_failure_retry(
    watcher: BackgroundWatcher,
    failure_id: int,
) -> int:
    record = watcher.failures.get(failure_id)
    if record is None:
        raise DownloadError("找不到这条失败记录")
    if str(record.get("status", "")) != "uncertain":
        return 0
    try:
        payload = json.loads(str(record.get("payload_json", "{}")))
    except json.JSONDecodeError as exc:
        raise DownloadError("失败记录中的消息数据损坏") from exc
    message = payload.get("message", {}) if isinstance(payload, dict) else {}
    targets = payload.get("telegram_targets", []) if isinstance(payload, dict) else []
    if not targets and isinstance(message, dict):
        targets = message.get("_telegram_retry_targets", [])
    if not isinstance(targets, list) or not targets:
        raise DownloadError("失败记录没有保存原始 Telegram 目标，不能安全地强制重试")
    cleared = 0
    for target in normalize_telegram_chat_ids(targets):
        try:
            cleared += int(
                TELEGRAM_DELIVERY_LEDGER.allow_uncertain_retry(
                    str(record["service_id"]),
                    int(record["group_id"]),
                    int(record["message_id"]),
                    target,
                )
            )
        except sqlite3.Error as exc:
            raise DownloadError(f"无法解除 Telegram 不确定投递锁定：{exc}") from exc
    return cleared


def suppress_uncertain_failure_delivery(
    watcher: BackgroundWatcher,
    failure_id: int,
) -> int:
    record = watcher.failures.get(failure_id)
    if record is None or str(record.get("status", "")) != "uncertain":
        return 0
    try:
        payload = json.loads(str(record.get("payload_json", "{}")))
    except json.JSONDecodeError as exc:
        raise DownloadError("失败记录中的消息数据损坏") from exc
    raw_targets = payload.get("telegram_targets", []) if isinstance(payload, dict) else []
    if not isinstance(raw_targets, list) or not raw_targets:
        raise DownloadError("失败记录没有保存原始 Telegram 目标，不能安全地忽略")
    suppressed = 0
    for target in normalize_telegram_chat_ids(raw_targets):
        try:
            TELEGRAM_DELIVERY_LEDGER.mark_delivered(
                str(record["service_id"]),
                int(record["group_id"]),
                int(record["message_id"]),
                target,
                "",
            )
        except sqlite3.Error as exc:
            raise DownloadError(f"无法保存 Telegram 去重状态：{exc}") from exc
        suppressed += 1
    return suppressed


def archived_media_directories(service_id: str, group_id: int) -> list[Path]:
    return [root / "media" for root in archive_roots(service_id, group_id)]


def telegram_media_path(
    group_id: int,
    message_id: int,
    service_id: str = "nogizaka",
) -> Path | None:
    for media_dir in archived_media_directories(service_id, group_id):
        if not media_dir.is_dir():
            continue
        candidates = sorted(media_dir.glob(f"{message_id}_file.*"))
        match = next(
            (
                path
                for path in candidates
                if path.is_file() and path.suffix != ".part" and path.stat().st_size
            ),
            None,
        )
        if match is not None:
            return match
    return None


def send_telegram_text(
    bot_token: str,
    chat_id: str,
    text: str,
    protect_content: bool,
) -> int:
    chunks = split_telegram_text(text)
    completed = 0
    for chunk in chunks:
        try:
            telegram_api_request(
                bot_token,
                "sendMessage",
                {
                    "chat_id": chat_id,
                    "text": chunk,
                    "protect_content": protect_content,
                },
            )
            completed += 1
        except TelegramDeliveryUncertainError:
            raise
        except DownloadError as exc:
            if completed:
                raise TelegramDeliveryUncertainError(
                    f"已发送 {completed}/{len(chunks)} 段文字，剩余部分失败：{exc}"
                ) from exc
            raise
    return len(chunks)


def send_telegram_message(
    bot_token: str,
    chat_id: str,
    group_id: int,
    member_name: str,
    message: dict[str, Any],
    protect_content: bool,
    service_id: str = "nogizaka",
) -> int:
    try:
        message_id = int(message.get("id", 0))
    except (TypeError, ValueError) as exc:
        raise DownloadError("消息 ID 无效") from exc
    if message_id <= 0:
        raise DownloadError("消息 ID 无效")
    message_type = str(message.get("type", "text")).lower()
    text = telegram_message_text(message, member_name, service_id)
    media_path = telegram_media_path(group_id, message_id, service_id)
    photo_types = {"photo", "image", "picture"}
    if message_type in photo_types | {"video"} and media_path is None:
        raise DownloadError("媒体尚未归档，请勾选保存原始媒体后重新抓取")
    if media_path is None:
        return send_telegram_text(bot_token, chat_id, text, protect_content)

    size = media_path.stat().st_size
    if size > TELEGRAM_FILE_LIMIT:
        raise DownloadError("媒体超过 Telegram Bot API 的 50 MB 上传限制")
    suffix = media_path.suffix.lower()
    photo_suffixes = {".jpg", ".jpeg", ".png", ".webp"}
    if (
        message_type in photo_types
        and size <= TELEGRAM_PHOTO_LIMIT
        and suffix in photo_suffixes
    ):
        method, file_field = "sendPhoto", "photo"
    elif message_type == "video" and suffix == ".mp4":
        method, file_field = "sendVideo", "video"
    else:
        method, file_field = "sendDocument", "document"

    calls = 0
    caption = text if len(text) <= TELEGRAM_CAPTION_LIMIT else ""
    if not caption:
        calls += send_telegram_text(bot_token, chat_id, text, protect_content)
    fields: dict[str, Any] = {
        "chat_id": chat_id,
        "protect_content": protect_content,
    }
    if caption:
        fields["caption"] = caption
    try:
        telegram_api_request(
            bot_token,
            method,
            fields,
            file_field=file_field,
            file_path=media_path,
        )
    except TelegramDeliveryUncertainError:
        raise
    except DownloadError as exc:
        if calls:
            raise TelegramDeliveryUncertainError(
                f"文字已发送，但媒体发送失败：{exc}"
            ) from exc
        raise
    return calls + 1


def watcher_failure_blocks_telegram(
    service_id: str,
    group_id: int,
    message_id: int,
    chat_id: str,
) -> bool:
    if WATCHER is None:
        return False
    try:
        active, targets = WATCHER.failures.telegram_uncertainty(
            service_id,
            group_id,
            message_id,
        )
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise DownloadError(f"无法检查后台失败队列：{exc}") from exc
    if not active:
        return False
    if not targets:
        return True
    normalized_targets = {normalize_telegram_chat_id(target) for target in targets}
    return normalize_telegram_chat_id(chat_id) in normalized_targets


def sync_telegram_messages(
    bot_token: str,
    chat_id: Any,
    group_id: int,
    member_name: str,
    messages: list[Any],
    protect_content: bool,
    service_id: str = "nogizaka",
) -> dict[str, Any]:
    token = resolve_telegram_token(bot_token)
    targets = resolve_telegram_chat_ids(chat_id)
    migrate_telegram_delivery_ledger(targets)
    if not messages:
        raise DownloadError("请至少选择一条消息同步到 Telegram")
    if len(messages) > MAX_TELEGRAM_MESSAGES:
        raise DownloadError(f"一次最多同步 {MAX_TELEGRAM_MESSAGES} 条消息")
    sent = 0
    deliveries = 0
    skipped = 0
    busy = 0
    uncertain = 0
    complete = 0
    api_calls = 0
    failures: list[dict[str, Any]] = []
    for item in messages:
        if not isinstance(item, dict):
            failures.append({"id": None, "error": "消息数据无效"})
            continue
        try:
            message_id = int(item.get("id", 0))
        except (TypeError, ValueError):
            message_id = 0
        if message_id <= 0:
            failures.append({"id": item.get("id"), "error": "消息 ID 无效"})
            continue
        item_failed = False
        item_deliveries = 0
        for target in targets:
            claim: TelegramDeliveryClaim | None = None
            remote_sent = False
            try:
                claim = TELEGRAM_DELIVERY_LEDGER.claim(
                    service_id,
                    group_id,
                    message_id,
                    target,
                )
                if claim.state == "delivered":
                    skipped += 1
                    record_daily_report_event(
                        "duplicate", service_id, group_id, member_name, item
                    )
                    continue
                if claim.state == "uncertain":
                    uncertain += 1
                    item_failed = True
                    failures.append(
                        {
                            "id": item.get("id"),
                            "chat_id": target,
                            "error": "该目标上次投递结果不确定，已禁止自动重发；请先在投递记录中人工确认",
                            "uncertain": True,
                        }
                    )
                    continue
                if claim.state == "in_flight":
                    busy += 1
                    item_failed = True
                    failures.append(
                        {
                            "id": item.get("id"),
                            "chat_id": target,
                            "error": "该目标正在由另一个任务发送，请稍后重试",
                        }
                    )
                    continue
                if watcher_failure_blocks_telegram(
                    service_id,
                    group_id,
                    message_id,
                    target,
                ):
                    TELEGRAM_DELIVERY_LEDGER.release(
                        service_id,
                        group_id,
                        message_id,
                        target,
                        claim.lease_token,
                    )
                    claim = None
                    uncertain += 1
                    item_failed = True
                    failures.append(
                        {
                            "id": item.get("id"),
                            "chat_id": target,
                            "error": "后台投递曾在发送中中断，远端接收状态不确定；请先在失败队列中人工确认",
                            "uncertain": True,
                        }
                    )
                    continue
                api_calls += send_telegram_message(
                    token,
                    target,
                    group_id,
                    member_name,
                    item,
                    protect_content,
                    service_id,
                )
                remote_sent = True
                TELEGRAM_DELIVERY_LEDGER.mark_delivered(
                    service_id,
                    group_id,
                    message_id,
                    target,
                    claim.lease_token,
                )
                deliveries += 1
                item_deliveries += 1
            except (DownloadError, OSError, ValueError, sqlite3.Error) as exc:
                is_uncertain = remote_sent or isinstance(
                    exc, TelegramDeliveryUncertainError
                )
                if is_uncertain:
                    uncertain += 1
                    if claim is not None and claim.state == "acquired":
                        try:
                            TELEGRAM_DELIVERY_LEDGER.record_uncertain(
                                service_id,
                                group_id,
                                message_id,
                                target,
                                claim.lease_token,
                                str(exc),
                            )
                        except (DownloadError, OSError, ValueError, sqlite3.Error):
                            pass
                elif claim is not None and claim.state == "acquired":
                    try:
                        TELEGRAM_DELIVERY_LEDGER.release(
                            service_id,
                            group_id,
                            message_id,
                            target,
                            claim.lease_token,
                        )
                    except (DownloadError, OSError, ValueError, sqlite3.Error):
                        pass
                item_failed = True
                failures.append(
                    {
                        "id": item.get("id"),
                        "chat_id": target,
                        "error": (
                            "远端接收状态不确定，已停止自动重发：" + str(exc)
                            if is_uncertain
                            else str(exc)
                        ),
                        "uncertain": is_uncertain,
                    }
                )
        if not item_failed:
            complete += 1
        if not item_failed and item_deliveries:
            sent += 1
            record_daily_report_event(
                "message", service_id, group_id, member_name, item
            )
        elif item_failed:
            record_daily_report_event(
                "failed", service_id, group_id, member_name, item
            )
    return {
        "sent_count": sent,
        "delivery_count": deliveries,
        "skipped_count": skipped,
        "busy_count": busy,
        "uncertain_count": uncertain,
        "complete_count": complete,
        "target_count": len(targets),
        "failed_count": len(failures),
        "api_calls": api_calls,
        "failures": failures,
    }


def watcher_delivery(
    service_id: str,
    group: dict[str, Any],
    message: dict[str, Any],
) -> None:
    telegram = local_telegram_config()
    token = resolve_telegram_token()
    saved_targets = message.get("_telegram_retry_targets")
    targets = (
        normalize_telegram_chat_ids(saved_targets)
        if isinstance(saved_targets, list) and saved_targets
        else resolve_telegram_chat_ids()
    )
    migrate_telegram_delivery_ledger(targets)
    try:
        message_id = int(message.get("id", 0))
    except (TypeError, ValueError) as exc:
        raise DownloadError("消息 ID 无效") from exc
    if message_id <= 0:
        raise DownloadError("消息 ID 无效")
    group_id = int(group["id"])
    failures: list[str] = []
    uncertain_failures: list[str] = []
    retry_targets: list[str] = []
    for chat_id in targets:
        claim: TelegramDeliveryClaim | None = None
        remote_sent = False
        try:
            claim = TELEGRAM_DELIVERY_LEDGER.claim(
                service_id,
                group_id,
                message_id,
                chat_id,
            )
            if claim.state == "delivered":
                continue
            if claim.state == "uncertain":
                retry_targets.append(chat_id)
                uncertain_failures.append(
                    f"{chat_id}: 上次投递结果不确定，需人工确认后才能重发"
                )
                continue
            if claim.state == "in_flight":
                retry_targets.append(chat_id)
                failures.append(f"{chat_id}: 该目标正在由另一个任务发送，请稍后重试")
                continue
            send_telegram_message(
                bot_token=token,
                chat_id=chat_id,
                group_id=group_id,
                member_name=str(group.get("name", "")),
                message=message,
                protect_content=bool(telegram.get("protect_content", True)),
                service_id=service_id,
            )
            remote_sent = True
            TELEGRAM_DELIVERY_LEDGER.mark_delivered(
                service_id,
                group_id,
                message_id,
                chat_id,
                claim.lease_token,
            )
        except (DownloadError, OSError, ValueError, sqlite3.Error) as exc:
            is_uncertain = remote_sent or isinstance(exc, TelegramDeliveryUncertainError)
            retry_targets.append(chat_id)
            if is_uncertain:
                if claim is not None and claim.state == "acquired":
                    try:
                        TELEGRAM_DELIVERY_LEDGER.record_uncertain(
                            service_id,
                            group_id,
                            message_id,
                            chat_id,
                            claim.lease_token,
                            str(exc),
                        )
                    except (DownloadError, OSError, ValueError, sqlite3.Error):
                        pass
                uncertain_failures.append(f"{chat_id}: {exc}")
            elif claim is not None and claim.state == "acquired":
                try:
                    TELEGRAM_DELIVERY_LEDGER.release(
                        service_id,
                        group_id,
                        message_id,
                        chat_id,
                        claim.lease_token,
                    )
                except (DownloadError, OSError, ValueError, sqlite3.Error):
                    pass
            if not is_uncertain:
                failures.append(f"{chat_id}: {exc}")
    if retry_targets:
        message["_telegram_retry_targets"] = list(dict.fromkeys(retry_targets))
    else:
        message.pop("_telegram_retry_targets", None)
    if uncertain_failures:
        details = uncertain_failures + failures
        raise TelegramDeliveryUncertainError(
            "Telegram 投递状态不确定，已停止自动重发：" + "；".join(details)
        )
    if failures:
        raise DownloadError("Telegram 多目标投递失败：" + "；".join(failures))


def send_watcher_notification(message: str, chat_ids: list[str]) -> None:
    telegram = local_telegram_config()
    token = resolve_telegram_token()
    failures: list[str] = []
    for chat_id in chat_ids:
        try:
            send_telegram_text(
                token,
                chat_id,
                message,
                bool(telegram.get("protect_content", True)),
            )
        except (DownloadError, OSError, ValueError) as exc:
            failures.append(f"{chat_id}: {exc}")
    if failures:
        raise DownloadError("Telegram 多目标通知失败：" + "；".join(failures))


def telegram_is_connected() -> bool:
    return bool(str(local_telegram_config().get("bot_token", "")).strip())


def watcher_notification(message: str) -> None:
    targets = configured_notification_chat_ids()
    if not targets:
        if not telegram_is_connected():
            return
        raise DownloadError("请至少填写一个后台通知的 Telegram 目标")
    send_watcher_notification(message, targets)


def watcher_token_expiry_warning_notification(message: str) -> None:
    targets = configured_token_expiry_warning_chat_ids()
    if not targets:
        if not telegram_is_connected():
            return
        raise DownloadError("请至少填写一个 Token 即将过期提醒的 Telegram 目标")
    send_watcher_notification(message, targets)


def watcher_daily_report_notification(message: str) -> None:
    targets = configured_report_chat_ids()
    if not targets:
        raise DownloadError("请至少填写一个每日报告的 Telegram 目标")
    telegram = local_telegram_config()
    token = resolve_telegram_token()
    completed = 0
    for chat_id in targets:
        try:
            send_telegram_text(
                token,
                chat_id,
                message,
                bool(telegram.get("protect_content", True)),
            )
            completed += 1
        except TelegramDeliveryUncertainError as exc:
            raise ReportDeliveryUncertainError(str(exc)) from exc
        except (DownloadError, OSError, ValueError) as exc:
            if completed:
                raise ReportDeliveryUncertainError(
                    f"已发送 {completed}/{len(targets)} 个日报目标，后续目标失败：{exc}"
                ) from exc
            raise


def article_heading(entry: dict[str, Any]) -> str:
    """Such as 【乃木坂46 Blog · 久保史緒里】 or 【日向坂46 新闻 · 媒体出演】."""
    source = str(entry.get("source") or "nogizaka:blog")
    group = SITE_SERVICES[service_of(source)]
    if kind_of(source) == "news":
        category = CATEGORY_NAMES[news_category(str(entry.get("title") or ""), str(entry.get("category") or ""))]
        return f"【{group} 新闻 · {category}】"
    translation = entry.get("translation", {})
    translation = translation if isinstance(translation, dict) else {}
    member = clean_blog_telegram_text(
        translation.get("member") or entry.get("member") or entry.get("feedTitle") or group
    )
    return f"【{group} Blog · {member}】"


def blog_telegram_caption(entry: dict[str, Any]) -> str:
    translation = entry.get("translation", {})
    translation = translation if isinstance(translation, dict) else {}
    title = str(translation.get("titleZh") or entry.get("title") or "Blog")
    return f"{article_heading(entry)}\n\n{title}"[:TELEGRAM_CAPTION_LIMIT]


def clean_blog_telegram_text(value: Any) -> str:
    text = str(value or "").replace("\r", "")
    text = re.sub(r"\[IMAGE_\d+\]", "", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def article_time(entry: dict[str, Any]) -> str:
    """In Japan; news only has a date."""
    published = str(entry.get("publishedAt") or "")
    if not published:
        return clean_blog_telegram_text(entry.get("published"))
    moment = parse_timestamp(published).astimezone(JAPAN)
    return f"{moment:%Y.%m.%d}" if f"{moment:%H%M}" == "0000" else f"{moment:%Y.%m.%d %H:%M}"


def blog_telegram_text(entry: dict[str, Any]) -> str:
    translation = entry.get("translation", {})
    translation = translation if isinstance(translation, dict) else {}
    original_title = clean_blog_telegram_text(entry.get("title"))
    translated_title = clean_blog_telegram_text(translation.get("titleZh")) or original_title or "Blog"
    translated_body = clean_blog_telegram_text(translation.get("bodyZh"))
    original_body = clean_blog_telegram_text(
        entry.get("contentText") or entry.get("summary") or entry.get("contentTextMarked")
    )
    published = article_time(entry)
    link = str(entry.get("link", "")).strip()

    parts = [article_heading(entry), translated_title]
    if original_title and original_title != translated_title:
        parts.append(f"原题：{original_title}")
    if published:
        parts.append(f"🕒 {published[:120]}")
    if translated_body:
        parts.append(f"中文翻译\n{translated_body}")
    if original_body:
        parts.append(f"────────────\n日文原文\n{original_body}" if translated_body else original_body)
    if link:
        parts.append(f"原文链接\n{link}")
    return "\n\n".join(part for part in parts if part)


def fits_telegram_photo(page: Path) -> bool:
    """Whether Telegram shows the picture; larger ones it only takes as a file."""
    if page.stat().st_size > TELEGRAM_PHOTO_LIMIT:
        return False
    with page.open("rb") as file:
        head = file.read(24)
    if not head.startswith(b"\x89PNG\r\n\x1a\n") or len(head) < 24:
        return True
    width, height = int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    return width + height <= 10000 and max(width, height) <= 20 * max(1, min(width, height))


def send_blog_telegram_entry(
    entry: dict[str, Any],
    pages: list[Path],
    chat_id: str,
) -> int:
    normalized_target = normalize_telegram_chat_id(chat_id)
    telegram = local_telegram_config()
    token = resolve_telegram_token()
    protect_content = bool(telegram.get("protect_content", True))
    for page in pages:
        if not page.is_file() or page.stat().st_size <= 0:
            raise DownloadError(f"Blog 排版图片不存在：{page.name}")
        if page.stat().st_size > TELEGRAM_FILE_LIMIT:
            raise DownloadError(f"Blog 排版图片超过 Telegram 50 MB 限制：{page.name}")
    kind = "photo" if all(map(fits_telegram_photo, pages)) else "document"  # one album has only one kind
    completed = 0
    caption = blog_telegram_caption(entry)
    try:
        completed += send_telegram_text(
            token,
            normalized_target,
            blog_telegram_text(entry),
            protect_content,
        )
        if not pages:
            return completed
        if len(pages) == 1:
            page = pages[0]
            as_document = kind == "document"
            method = "sendDocument" if as_document else "sendPhoto"
            field = "document" if as_document else "photo"
            try:
                telegram_api_request(
                    token,
                    method,
                    {
                        "chat_id": normalized_target,
                        "caption": caption,
                        "protect_content": protect_content,
                    },
                    file_field=field,
                    file_path=page,
                )
            except TelegramDeliveryUncertainError:
                raise
            except DownloadError:
                if as_document or not entry.get("_manual_upload"):
                    raise
                telegram_api_request(
                    token,
                    "sendDocument",
                    {
                        "chat_id": normalized_target,
                        "caption": caption,
                        "protect_content": protect_content,
                    },
                    file_field="document",
                    file_path=page,
                )
            return completed + 1
        for offset in range(0, len(pages), 10):
            chunk = pages[offset:offset + 10]
            media: list[dict[str, Any]] = []
            files: list[tuple[str, Path]] = []
            for index, page in enumerate(chunk):
                field_name = f"{kind}{index}"
                item: dict[str, Any] = {
                    "type": kind,
                    "media": f"attach://{field_name}",
                }
                if offset == 0 and index == 0:
                    item["caption"] = caption
                media.append(item)
                files.append((field_name, page))
            telegram_api_request(
                token,
                "sendMediaGroup",
                {
                    "chat_id": normalized_target,
                    "media": json.dumps(media, ensure_ascii=False),
                    "protect_content": protect_content,
                },
                file_fields=files,
            )
            completed += 1
    except TelegramDeliveryUncertainError as exc:
        raise BlogDeliveryUncertainError(str(exc)) from exc
    except DownloadError as exc:
        if completed:
            raise BlogDeliveryUncertainError(
                f"Blog 已完成 {completed} 次 Telegram 调用，后续发送失败：{exc}"
            ) from exc
        raise BlogRssError(str(exc)) from exc
    return completed


def manual_blog_upload_root() -> Path:
    return ROOT / "state" / "blog-manual-uploads"


def validate_manual_blog_batch_id(value: Any) -> str:
    batch_id = str(value or "").strip()
    if not MANUAL_BLOG_UPLOAD_PATTERN.fullmatch(batch_id):
        raise DownloadError("Blog PNG 上传批次无效")
    return batch_id


def cleanup_manual_blog_uploads(max_age_seconds: int = 86400) -> None:
    root = manual_blog_upload_root()
    if not root.is_dir():
        return
    cutoff = time.time() - max_age_seconds
    for path in root.iterdir():
        try:
            if path.is_dir() and path.stat().st_mtime < cutoff:
                shutil.rmtree(path)
        except OSError:
            continue


def send_manual_blog_entry(body: dict[str, Any]) -> dict[str, Any]:
    batch_id = validate_manual_blog_batch_id(body.get("batch_id"))
    try:
        page_count = int(body.get("page_count", 0))
    except (TypeError, ValueError) as exc:
        raise DownloadError("Blog PNG 页数无效") from exc
    if not 1 <= page_count <= MAX_MANUAL_BLOG_PAGES:
        raise DownloadError(f"Blog PNG 页数必须在 1 到 {MAX_MANUAL_BLOG_PAGES} 之间")
    batch = manual_blog_upload_root() / batch_id
    pages = [batch / f"page-{index:03d}.png" for index in range(1, page_count + 1)]
    if any(not page.is_file() for page in pages):
        raise DownloadError("Blog PNG 上传不完整，请重新生成后发送")

    translation = body.get("translation", {})
    translation = translation if isinstance(translation, dict) else {}
    entry = {
        "member": str(body.get("member", ""))[:200],
        "title": str(body.get("title", ""))[:1000],
        "published": str(body.get("published", ""))[:200],
        "link": str(body.get("link", ""))[:4000],
        "contentText": str(body.get("contentText", ""))[:100000],
        "translation": {
            "member": str(translation.get("member", ""))[:200],
            "titleZh": str(translation.get("titleZh", ""))[:1000],
            "bodyZh": str(translation.get("bodyZh", ""))[:100000],
        },
        "_manual_upload": True,
    }
    calls = 0
    completed_targets = 0
    try:
        targets = configured_telegram_chat_ids()
        if not targets:
            raise DownloadError("尚未配置 Blog Telegram 内容目标")
        for target in targets:
            try:
                calls += send_blog_telegram_entry(entry, pages, target)
                completed_targets += 1
            except BlogDeliveryUncertainError:
                raise
            except Exception as exc:
                if completed_targets:
                    raise BlogDeliveryUncertainError(
                        f"已发送 {completed_targets}/{len(targets)} 个目标，后续目标失败：{exc}"
                    ) from exc
                raise
        return {
            "sent": True,
            "targets": targets,
            "target_count": len(targets),
            "page_count": page_count,
            "api_calls": calls,
        }
    finally:
        shutil.rmtree(batch, ignore_errors=True)


def get_blog_manager() -> ArticleManager:
    global BLOG_MANAGER
    with BLOG_MANAGER_LOCK:
        if BLOG_MANAGER is None:
            BLOG_MANAGER = ArticleManager(
                root=ROOT,
                config_provider=load_local_config,
                target_provider=configured_telegram_chat_ids,
                sender=send_blog_telegram_entry,
                notification=watcher_notification,
                report_store=DAILY_REPORT_STORE,
                portraits=PORTRAITS, schedule=SCHEDULE,
            )
            BLOG_MANAGER.article_ready = queue_article_for_qq
            BLOG_MANAGER.helper = lambda: QQ_BOT.ask_model if QQ_BOT.has_model else None
        return BLOG_MANAGER


def get_background_watcher() -> BackgroundWatcher:
    global WATCHER
    with WATCHER_LOCK:
        if WATCHER is None:
            try:
                targets = configured_telegram_chat_ids()
                if targets:
                    migrate_telegram_delivery_ledger(targets)
            except (DownloadError, OSError, ValueError, sqlite3.Error) as exc:
                print(f"Telegram 投递账本迁移失败：{exc}")
            WATCHER = BackgroundWatcher(
                root=ROOT,
                token_vault=TOKEN_VAULT,
                delivery=watcher_delivery,
                notification=watcher_notification,
                delivery_targets=configured_telegram_chat_ids,
                token_expiry_notification=watcher_token_expiry_warning_notification,
                report_store=DAILY_REPORT_STORE,
                report_delivery=watcher_daily_report_notification,
                renews_itself=lambda service_id: get_token_maintenance().renews_itself(service_id),
                renew=renew_sign_in,
            )
            WATCHER.message_ready = queue_for_qq
            WATCHER.members_read = SESSION.members_read
        return WATCHER


def validate_automatic_message_token(service_id: str, token: str) -> dict[str, Any]:
    groups = connect_token(token, service_id, token_source="maintenance")
    expiry = token_expiry(token)
    return {
        "service_id": get_service_profile(service_id).service_id,
        "group_count": len(groups),
        "token_expires_at": format_timestamp(expiry) if expiry else "",
    }


def read_members_again(service_id: str) -> None:
    """After a window of the site is closed: somebody may have been subscribed to there."""
    token = SESSION.account(service_id)[0]
    if token:
        SESSION.members_read(service_id, ApiClient(make_config(token, 56, service_id=service_id)).groups())
        if WATCHER is not None:
            WATCHER.trigger()


def service_reachable(service_id: str) -> bool:
    """Whether the site answers at all; right after starting there may be no network."""
    address = urlparse(get_service_profile(service_id).origin)
    try:
        with socket.create_connection((address.hostname, address.port or 443), timeout=8):
            return True
    except OSError:
        # Behind a proxy only the proxy itself can be reached directly.
        return bool(getproxies().get("https"))


def get_token_maintenance() -> TokenMaintenanceManager:
    global TOKEN_MAINTENANCE
    with TOKEN_MAINTENANCE_LOCK:
        if TOKEN_MAINTENANCE is None:
            TOKEN_MAINTENANCE = TokenMaintenanceManager(
                root=ROOT,
                token_vault=TOKEN_VAULT,
                config_provider=load_local_config,
                validator=validate_automatic_message_token,
                notification=watcher_token_expiry_warning_notification,
                capture_factory=screen_capture if SCREEN else None,
                reachable=service_reachable,
                tell_here=lambda text: DESKTOP_NOTICE(text, "Message 登录", None) if DESKTOP_NOTICE else None,
                back_from_site=read_members_again,
            )
        return TOKEN_MAINTENANCE


def in_place(text: str) -> str:
    """The same words, on a server about the server."""
    for here, there in HOSTED_WORDS if GATE else ():
        text = text.replace(here, there)
    return text


def screen_capture(settings: TokenMaintenanceSettings) -> ScreenCapture:
    """The browser on a server, whose windows are shown in the page."""
    maintenance = get_token_maintenance()
    browser = find_browser(settings.browser_path, used_profile(maintenance.profiles))
    return ScreenCapture(browser, maintenance.profiles, maintenance.stop_event, SCREEN)


def screen_status() -> dict[str, Any]:
    if SCREEN is None:
        raise DownloadError("只有在服务器上运行时才有这个窗口")
    service_id, reason = get_token_maintenance().active or ("", "")
    width, height = SCREEN.size
    return {"open": SCREEN.is_open and not SCREEN.leaving, "service": service_id, "reason": reason, "width": width, "height": height}


def prepare_screen(body: dict[str, Any]) -> None:
    """The page knows how much room it has for the window that is about to open."""
    if SCREEN and isinstance(wanted := body.get("screen"), dict) and not SCREEN.is_open:
        SCREEN.wanted_size(wanted.get("width"), wanted.get("height"))


def use_screen(body: dict[str, Any]) -> dict[str, Any]:
    """What the user does in the window, or that nobody needs it any more."""
    status = screen_status()
    if body.get("leave") is True:
        SCREEN.leave()
        return status | {"open": False}
    SCREEN.act(body.get("events"))
    return status


def open_message_site(service_id: str, page: str = "", group_id: int = 0) -> dict[str, Any]:
    """A page of the site itself in a window of its own, with the account that is signed in here."""
    service, path = get_service_profile(service_id), site_path(page, group_id)
    try:
        return get_token_maintenance().request_visit(service.service_id, path)
    except BrowserLoginError as exc:
        if SCREEN:
            raise DownloadError(str(exc)) from exc
        print(f"无法用程序自己的账号打开官网：{exc}")
        webbrowser.open(service.origin + path)
        return token_maintenance_status()


def token_maintenance_status() -> dict[str, Any]:
    try:
        return get_token_maintenance().status()
    except TokenMaintenanceError as exc:
        raise DownloadError(str(exc)) from exc


def request_token_maintenance(service_id: str, *, visible_login: bool) -> dict[str, Any]:
    normalized = get_service_profile(service_id).service_id
    try:
        manager = get_token_maintenance()
        if visible_login:
            keep_signed_in(normalized)
            return manager.request_login(normalized)
        return manager.request_refresh(normalized)
    except TokenMaintenanceError as exc:
        raise DownloadError(str(exc)) from exc


def keep_signed_in(service_id: str) -> None:
    """Who signs in wants to stay signed in."""
    with CONFIG_WRITE_LOCK:
        data = load_local_config()
        section = data.get("token_maintenance")
        if not isinstance(section, dict):
            return  # it is on as long as nobody changed it
        services = section.get("services")
        own = services.get(service_id) if isinstance(services, dict) else None
        if isinstance(own, dict) and own.get("enabled") is False:
            own["enabled"] = True
            write_local_config(data)


def save_token_maintenance_config(
    *,
    enabled: bool,
    refresh_before_minutes: Any,
    services: Any,
) -> dict[str, Any]:
    try:
        refresh_before = int(refresh_before_minutes)
    except (TypeError, ValueError) as exc:
        raise DownloadError("Token 提前刷新分钟数必须是整数") from exc
    if not 5 <= refresh_before <= 60:
        raise DownloadError("Token 提前刷新时间必须在 5 到 60 分钟之间")
    if not isinstance(services, dict):
        raise DownloadError("Token 自动维护站点配置必须是对象")
    normalized_services: dict[str, dict[str, bool]] = {}
    for service_id in TOKEN_MAINTENANCE_SERVICE_IDS:
        value = services.get(service_id, True)
        if isinstance(value, dict):
            value = value.get("enabled", True)
        normalized_services[service_id] = {"enabled": bool(value)}
    with CONFIG_WRITE_LOCK:
        data = load_local_config()
        previous = data.get("token_maintenance", {})
        previous = previous if isinstance(previous, dict) else {}
        updated: dict[str, Any] = {
            "enabled": bool(enabled),
            "refresh_before_minutes": refresh_before,
            "services": normalized_services,
        }
        browser_path = str(previous.get("browser_path", "")).strip()
        if browser_path:
            updated["browser_path"] = browser_path
        data["token_maintenance"] = updated
        write_local_config(data)
    manager = get_token_maintenance()
    manager.trigger()
    return manager.status()


def toggle_token_maintenance(
    *,
    service_id: str = "",
    global_enabled: bool | None = None,
) -> dict[str, Any]:
    current = TokenMaintenanceSettings.load(load_local_config())
    services = {
        key: {"enabled": current.service_enabled(key)}
        for key in TOKEN_MAINTENANCE_SERVICE_IDS
    }
    enabled = current.enabled if global_enabled is None else bool(global_enabled)
    if service_id:
        normalized = get_service_profile(service_id).service_id
        services[normalized]["enabled"] = not current.service_enabled(normalized)
    elif global_enabled is None:
        enabled = not current.enabled
    return save_token_maintenance_config(
        enabled=enabled,
        refresh_before_minutes=current.refresh_before_minutes,
        services=services,
    )


def telegram_console_api_request(
    bot_token: str,
    method: str,
    fields: dict[str, Any],
    request_timeout: float,
) -> Any:
    return telegram_api_request(
        bot_token,
        method,
        fields,
        request_timeout=request_timeout,
    )


def telegram_console_action(action: str, payload: dict[str, Any]) -> Any:
    watcher = get_background_watcher()
    if action == "watch_status":
        return watcher.status()
    if action == "watch_start":
        watcher.start()
        return watcher.status()
    if action == "watch_stop":
        watcher.stop()
        return watcher.status()
    if action == "watch_run":
        watcher.start()
        watcher.trigger()
        return watcher.status()
    if action == "blog_status":
        return get_blog_manager().status()
    if action == "blog_start":
        return set_blog_rss_enabled(True)
    if action == "blog_stop":
        return set_blog_rss_enabled(False)
    if action == "blog_run":
        manager = get_blog_manager()
        manager.start()
        manager.trigger()
        return manager.status()
    if action == "token_maintenance_status":
        return token_maintenance_status()
    if action == "token_maintenance_refresh":
        return request_token_maintenance(
            str(payload.get("service_id", "")), visible_login=False
        )
    if action == "token_maintenance_login":
        return request_token_maintenance(
            str(payload.get("service_id", "")), visible_login=True
        )
    if action == "token_maintenance_toggle":
        return toggle_token_maintenance(service_id=str(payload.get("service_id", "")))
    if action == "token_maintenance_toggle_global":
        return toggle_token_maintenance()
    if action == "daily_summary":
        return DAILY_REPORT_STORE.summary(report_period_key(datetime.now(tz=UTC)))
    if action == "daily_send_due":
        return watcher.send_due_daily_report()
    if action == "failures":
        return watcher.list_failures(int(payload.get("limit", 100)))
    if action == "failure_get":
        failure_id = int(payload.get("id", 0))
        result = watcher.list_failures(500)
        item = next(
            (
                record
                for record in result.get("items", [])
                if int(record.get("id", 0)) == failure_id
            ),
            None,
        )
        if item is None:
            raise DownloadError("找不到这条失败记录")
        return item
    if action == "failure_retry":
        failure_id = int(payload.get("id", 0))
        record = watcher.failures.get(failure_id)
        if record is None:
            raise DownloadError("找不到这条失败记录")
        force = payload.get("force") is True
        if str(record.get("status", "")) == "uncertain":
            if not force:
                raise DownloadError("状态不明的记录必须确认后才能强制重发")
            prepare_uncertain_failure_retry(watcher, failure_id)
        return watcher.retry_failure(failure_id)
    if action == "failure_dismiss":
        failure_id = int(payload.get("id", 0))
        record = watcher.failures.get(failure_id)
        if record is None:
            raise DownloadError("找不到这条失败记录")
        if str(record.get("status", "")) == "uncertain":
            raise DownloadError("状态不明记录请使用“视为已发送”")
        return watcher.dismiss_failure(failure_id)
    if action == "failure_assume":
        failure_id = int(payload.get("id", 0))
        suppressed = suppress_uncertain_failure_delivery(watcher, failure_id)
        result = watcher.dismiss_failure(failure_id)
        result["telegram_targets_suppressed"] = suppressed
        return result
    if action == "routing_status":
        return telegram_routing_status()
    if action == "toggle_protect":
        with CONFIG_WRITE_LOCK:
            data = load_local_config()
            telegram = data.setdefault("telegram", {})
            if not isinstance(telegram, dict):
                raise DownloadError("config.local.json 中的 telegram 必须是对象")
            telegram["protect_content"] = not bool(telegram.get("protect_content", True))
            write_local_config(data)
        return telegram_routing_status()
    if action == "template_status":
        return telegram_template_status()
    if action == "template_toggle":
        field = str(payload.get("field", ""))
        allowed = {"enabled", "show_timestamp", "show_translation", "show_original"}
        if field not in allowed:
            raise DownloadError("不支持这个模板开关")
        settings = configured_telegram_template()
        updated = replace(settings, **{field: not bool(getattr(settings, field))})
        return save_telegram_template(updated.public())
    if action == "template_test":
        return send_telegram_template_test(
            configured_telegram_template().public(),
            "text",
        )
    if action == "system_status":
        failures = watcher.failures.stats()
        delivery_items = TELEGRAM_DELIVERY_LEDGER.list(500)
        return {
            "active_failures": int(failures.get("active", 0)),
            "delivery_records": len(delivery_items),
            "database_ok": True,
        }
    if action == "health_check":
        errors: list[str] = []
        for label, check in (
            ("配置", load_local_config),
            ("失败队列", watcher.failures.stats),
            ("投递账本", lambda: TELEGRAM_DELIVERY_LEDGER.list(1)),
            ("日报统计", DAILY_REPORT_STORE.status),
            ("Token 自动维护", token_maintenance_status),
            ("Blog RSS", lambda: get_blog_manager().status()),
        ):
            try:
                check()
            except (DownloadError, OSError, ValueError, sqlite3.Error) as exc:
                errors.append(f"{label}：{exc}")
        return {"ok": not errors, "errors": errors}
    raise DownloadError(f"未知 Bot 控制动作：{action}")


def get_telegram_console() -> TelegramBotConsole:
    global TELEGRAM_CONSOLE
    with TELEGRAM_CONSOLE_LOCK:
        if TELEGRAM_CONSOLE is None:
            TELEGRAM_CONSOLE = TelegramBotConsole(
                root=ROOT,
                config_provider=local_telegram_config,
                token_provider=resolve_telegram_console_token,
                api_request=telegram_console_api_request,
                action_handler=telegram_console_action,
                version=APP_VERSION,
            )
        return TELEGRAM_CONSOLE


def telegram_console_status() -> dict[str, Any]:
    telegram = local_telegram_config()
    raw_console = telegram.get("bot_console", {})
    console_config = raw_console if isinstance(raw_console, dict) else {}
    dedicated = bool(str(console_config.get("bot_token", "")).strip())
    if TELEGRAM_CONSOLE is not None:
        result = TELEGRAM_CONSOLE.status()
        result["dedicated_bot_configured"] = dedicated
        return result
    settings = normalize_console_settings(telegram)
    return {
        "running": False,
        "connected": False,
        "enabled": settings.enabled,
        "admin_chat_ids": list(settings.admin_chat_ids),
        "poll_timeout_seconds": settings.poll_timeout_seconds,
        "last_poll_at": "",
        "last_update_at": "",
        "last_error": "本地 Bot 控制线程尚未启动",
        "processed_updates": 0,
        "unauthorized_updates": 0,
        "bot_username": "",
        "started_at": "",
        "audit": {"count": 0, "last": None},
        "dedicated_bot_configured": dedicated,
    }


def save_telegram_console_bot(
    bot_token: str = "",
    *,
    clear: bool = False,
) -> dict[str, Any]:
    bot: dict[str, Any] = {}
    normalized = ""
    if not clear:
        normalized = normalize_telegram_token(bot_token.strip())
        result = telegram_api_request(normalized, "getMe", request_timeout=15)
        if not isinstance(result, dict):
            raise DownloadError("Telegram API 返回的控制 Bot 信息无效")
        bot = result
    with CONFIG_WRITE_LOCK:
        data = load_local_config()
        telegram = data.setdefault("telegram", {})
        if not isinstance(telegram, dict):
            raise DownloadError("config.local.json 中的 telegram 必须是对象")
        raw_console = telegram.setdefault("bot_console", {})
        if not isinstance(raw_console, dict):
            raise DownloadError("telegram.bot_console 必须是对象")
        if clear:
            raw_console.pop("bot_token", None)
        else:
            raw_console["bot_token"] = normalized
        write_local_config(data)
    status = telegram_console_status()
    status["saved"] = True
    status["bot_username"] = str(bot.get("username", status.get("bot_username", "")))
    return status


def connect_token(
    value: str,
    service_id: str = "nogizaka",
    *,
    token_source: str = "manual",
) -> list[dict[str, Any]]:
    token = normalize_token(value)
    service = get_service_profile(service_id)
    client = ApiClient(make_config(token, 56, service_id=service.service_id))
    groups = client.groups()
    try:
        TOKEN_VAULT.save(service.service_id, token)
    except TokenStoreError as exc:
        raise DownloadError(f"Token 加密保存失败：{exc}") from exc
    SESSION.connect(
        token, groups, service.service_id, background=token_source == "maintenance"
    )
    ORGANIZER.signed_in()
    if WATCHER is not None:
        WATCHER.trigger()
    if TOKEN_MAINTENANCE is not None and token_source != "maintenance":
        TOKEN_MAINTENANCE.observe_external_token(service.service_id, token)
    return visible_groups(groups)


def connect_saved_account(service_id: str) -> bool:
    """Reconnect with a still-valid saved token so a restart needs no login."""
    try:
        token = TOKEN_VAULT.load(service_id)
        if not token:
            return False
        validate_token(token)
        groups = ApiClient(make_config(token, 56, service_id=service_id)).groups()
    except (DownloadError, TokenStoreError, OSError) as exc:
        print(f"未能恢复 {service_id} 的已保存登录：{exc}")
        return False
    if not SESSION.account(service_id)[0]:
        SESSION.connect(token, groups, service_id, background=True)
        ORGANIZER.signed_in()
    return True


def restore_saved_session() -> None:
    for service_id in TOKEN_MAINTENANCE_SERVICE_IDS:
        connect_saved_account(service_id)


def select_session(service_id: str) -> dict[str, Any]:
    """Make one of the two sites the active one for imports and synchronization."""
    service_id = get_service_profile(service_id).service_id
    token, groups = SESSION.account(service_id)
    if not token and connect_saved_account(service_id):
        token, groups = SESSION.account(service_id)
    if token and SESSION.snapshot()[1] != service_id:
        SESSION.connect(token, groups, service_id)
    return SESSION.status() | {"selected": bool(token)}


def make_config(
    token: str,
    group_id: int,
    output: Path | None = None,
    service_id: str = "nogizaka",
) -> Config:
    service = get_service_profile(service_id)
    return Config(
        token=token,
        group_id=group_id,
        output=(output or archive_root(service.service_id, group_id)).resolve(),
        count=200,
        timeout=45.0,
        request_delay=0.35,
        retries=3,
        media_workers=6,
        download_media=True,
        clear_unread=False,
        save_raw=False,
        service_id=service.service_id,
    )


def public_group(group: dict[str, Any]) -> dict[str, Any]:
    subscription = group.get("subscription")
    return {
        "id": group.get("id"),
        "name": group.get("name"),
        "thumbnail": group.get("thumbnail", ""),
        "state": group.get("state"),
        "subscription": subscription if isinstance(subscription, dict) else None,
    }


def archive_url(path: Path) -> str:
    relative = path.resolve().relative_to(DOWNLOAD_ROOT.resolve())
    return "/archive/" + "/".join(quote(part) for part in relative.parts)


def existing_media(archive: Archive, message_id: int, key: str) -> Path | None:
    candidates = sorted(archive.media_dir.glob(f"{message_id}_{key}.*"))
    for candidate in candidates:
        if candidate.suffix != ".part" and candidate.is_file() and candidate.stat().st_size:
            return candidate
    return None


def proxy_url(url: str) -> str:
    return f"/api/media?url={quote(url, safe='')}"


def message_payload(message: dict[str, Any], archive: Archive) -> dict[str, Any]:
    message_id = int(message["id"])
    file_path = existing_media(archive, message_id, "file")
    thumbnail_path = existing_media(archive, message_id, "thumbnail")
    file_url = archive_url(file_path) if file_path else ""
    thumbnail_url = archive_url(thumbnail_path) if thumbnail_path else ""
    if not file_url and isinstance(message.get("file"), str):
        file_url = proxy_url(message["file"])
    if not thumbnail_url and isinstance(message.get("thumbnail"), str):
        thumbnail_url = proxy_url(message["thumbnail"])
    return {
        "id": message_id,
        "group_id": message.get("group_id"),
        "member_id": message.get("member_id"),
        "type": message.get("type"),
        "text": message.get("text", ""),
        "translation_zh": wording.RULES.proper(str(message.get("translation_zh") or "")),
        "published_at": message.get("published_at"),
        "updated_at": message.get("updated_at"),
        "is_silent": message.get("is_silent", False),
        "file_url": file_url,
        "thumbnail_url": thumbnail_url,
        "file_archived": file_path is not None,
        "thumbnail_archived": thumbnail_path is not None,
    }


def build_media_bundle(
    group_id: int,
    message_ids: list[Any],
    service_id: str = "nogizaka",
) -> tuple[bytes, int]:
    if group_id <= 0:
        raise DownloadError("成员分组 ID 无效")
    try:
        normalized_ids = sorted({int(message_id) for message_id in message_ids})
    except (TypeError, ValueError) as exc:
        raise DownloadError("媒体消息 ID 无效") from exc
    if not normalized_ids:
        raise DownloadError("请至少选择一条包含媒体的消息")
    if len(normalized_ids) > MAX_MEDIA_BUNDLE_MESSAGES:
        raise DownloadError(
            f"一次最多下载 {MAX_MEDIA_BUNDLE_MESSAGES} 条消息的媒体"
        )
    if any(message_id <= 0 for message_id in normalized_ids):
        raise DownloadError("媒体消息 ID 无效")

    media_directories = [
        directory
        for directory in archived_media_directories(service_id, group_id)
        if directory.is_dir()
    ]
    if not media_directories:
        raise DownloadError("找不到本地媒体归档，请勾选保存媒体后重新抓取")

    files: list[Path] = []
    for message_id in normalized_ids:
        for media_dir in media_directories:
            candidates = sorted(media_dir.glob(f"{message_id}_file.*"))
            match = next(
                (
                    candidate
                    for candidate in candidates
                    if candidate.is_file()
                    and candidate.suffix != ".part"
                    and candidate.stat().st_size
                ),
                None,
            )
            if match is not None:
                files.append(match)
                break
    if not files:
        raise DownloadError("选中的消息没有已归档的原始图片或视频")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, arcname=path.name)
    return buffer.getvalue(), len(files)


def fetch_messages(
    token: str,
    group: dict[str, Any],
    updated_from: str,
    until: str | None,
    max_messages: int,
    archive_media: bool,
    service_id: str = "nogizaka",
) -> dict[str, Any]:
    group_id = int(group["id"])
    output = archive_root(service_id, group_id)
    config = make_config(token, group_id, output, service_id)
    client = ApiClient(config)
    archive = Archive(config.output, group_id)
    members = client.members()
    archive.save_group_info(group, members)

    cursor = format_timestamp(parse_timestamp(updated_from))
    until_time = parse_timestamp(until) if until else None
    collected: list[dict[str, Any]] = []
    media_downloaded = 0
    media_failures: list[str] = []
    seen: set[Any] = set()

    def ask(position: str, count: int, *created: str) -> dict[str, Any]:
        if seen and config.request_delay:
            time.sleep(config.request_delay)
        return client.timeline(position, count, *created)

    for page in read_timeline(ask, cursor, config.count):
        selected: list[dict[str, Any]] = []
        later = 0
        for message in page.messages:
            published = message.get("published_at") or message.get("updated_at")
            if message.get("id") in seen or is_withdrawn(message) or not isinstance(published, str):
                continue
            seen.add(message.get("id"))
            if until_time and parse_timestamp(published) > until_time:
                later += 1
            else:
                selected.append(message)

        selected = selected[:max_messages - len(collected)]
        for message in selected:
            archive.save_message(message)
        collected.extend(selected)

        if archive_media and selected:
            downloaded, failures = download_page_media(
                client, archive, selected, config.media_workers
            )
            media_downloaded += downloaded
            media_failures.extend(failures)

        if (later and not selected) or len(collected) >= max_messages:
            break

    archive.export()
    member = members[0] if members else {}
    avatar = member.get("thumbnail") or group.get("thumbnail") or ""
    return {
        "group": public_group(group),
        "service_id": config.service_id,
        "member": member,
        "avatar_url": proxy_url(avatar) if isinstance(avatar, str) and avatar else "",
        "messages": [message_payload(message, archive) for message in collected],
        "archive_directory": str(archive.root),
        "media_downloaded": media_downloaded,
        "media_failures": media_failures,
        "truncated": len(collected) >= max_messages,
        "queried_at": format_timestamp(datetime.now(tz=UTC)),
    }


def fetch_message_media(url: str) -> tuple[bytes, str]:
    """Download from the media hosts of the two Message sites, and only those."""
    parsed = urlparse(url)
    referer = MEDIA_HOST_REFERERS.get(parsed.hostname or "")
    if parsed.scheme != "https" or not referer:
        raise DownloadError("不允许代理这个媒体地址")
    request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": referer})
    try:
        with open_url(request, timeout=45) as response:
            return response.read(), response.headers.get(
                "Content-Type", "application/octet-stream"
            )
    except HTTPError as exc:
        raise DownloadError(f"媒体地址已失效：HTTP {exc.code}") from exc


LIBRARY = MessageLibrary(DOWNLOAD_ROOT, ROOT / "state" / "reader.json", fetch_message_media)


def names_of_members() -> list[str]:
    return [name for service in SITE_SERVICES for name in LIBRARY.names(service).values()]


def announced_names() -> list[str]:
    """Programmes, songs and shows, from the official schedule and the headlines of the news."""
    found = []
    for service in SITE_SERVICES:
        for item in reversed(SCHEDULE.items(service)):
            # With a station in front of it, it is the name of a programme and nothing else.
            is_name = item["where"] and item["kind"] in {"tv", "radio", "web"} and len(item["title"]) >= 5
            found += [item["title"]] if is_name else titles_in(item["title"])
    for title in get_blog_manager().store.headlines():
        found += titles_in(title)
    return [name for name in dict.fromkeys(found) if not look(name.strip("「」")).usual]


wording.NAMES.sources += [names_of_members, announced_names]


def renew_sign_in(service_id: str) -> None:
    """The site has refused the token; the program can usually get a new one by itself."""
    try:
        if TOKEN_MAINTENANCE is not None:
            TOKEN_MAINTENANCE.request_refresh(service_id)
    except TokenMaintenanceError:
        pass  # the user has to sign in


ORGANIZER = Organizer(
    library=LIBRARY,
    state_path=ROOT / "state" / "organizer.json",
    preview_root=ROOT / "state" / "preview",
    token=lambda service_id: SESSION.account(service_id)[0],
    client=lambda token, service_id, group_id: ApiClient(
        make_config(token, group_id, None, service_id)
    ),
    roots=archive_roots,
    subscribed=lambda service_id: {
        group["id"] for group in readable_groups(SESSION.account(service_id)[1])
    },
    fetch=fetch_message_media,
    renew=renew_sign_in,
)


def letters_client(service_id: str, group_id: int) -> ApiClient | None:
    token = SESSION.account(service_id)[0]
    return ApiClient(make_config(token, group_id, None, service_id)) if token else None


LETTERS = LetterBox(archive_root, letters_client)


PACKS = PackDesk(ROOT / "state" / "packs", get_blog_manager)
WALLPAPER = Wallpaper(ROOT / "state" / "wallpaper")
CLIPBOARD = Clipboard(ROOT / "state" / "clipboard")


def release_reader() -> None:
    """Give back the memory that was only needed by a window."""
    LIBRARY.release()
    ORGANIZER.release()
    if BLOG_MANAGER is not None:
        BLOG_MANAGER.release()


def member_names(service_id: str) -> dict[int, str]:
    """The members the user follows; the account of a whole group is not one of them."""
    names = LIBRARY.names(service_id)
    for group in visible_groups(SESSION.account(service_id)[1]):
        if follows(group):
            names.setdefault(int(group["id"]), str(group.get("name") or ""))
    return {group: name for group, name in names.items() if "坂46" not in name and len(name) > 1}


def site_source(value: str) -> str:
    if value not in SOURCES:
        raise DownloadError("不支持的来源")
    return value


def site_articles(params: dict[str, list[str]]) -> dict[str, Any]:
    def value(name: str) -> str:
        return params.get(name, [""])[0]

    source = site_source(value("source"))
    return get_blog_manager().page(
        source,
        member=value("member"),
        category=value("category"),
        query=value("q"),
        favorite=value("favorite") == "1",
        unread=value("unread") == "1",
        only_named=value("mine") == "1",
        names=member_names(service_of(source)),
        before=value("before"),
        limit=int(value("limit") or 40),
    )


def older_articles(body: dict[str, Any]) -> dict[str, Any]:
    """The list goes on with what the official site has from before."""
    source = site_source(str(body.get("source") or ""))
    if kind_of(source) != "blog":
        raise DownloadError("只有博客可以往前读")
    if body.get("newest"):
        added = get_blog_manager().older.newest(service_of(source), str(body.get("member") or ""))
        return {"added": added}
    return get_blog_manager().go_back(
        source,
        member=str(body.get("member") or ""),
        only_named=bool(body.get("mine")),
        names=member_names(service_of(source)),
        before=str(body.get("before") or ""),
        limit=int(body.get("limit") or 40),
    )


def site_article(entry_id: str) -> dict[str, Any]:
    manager = get_blog_manager()
    service = service_of(manager.store.get(entry_id)["source"])
    reminders = [item for item in REMINDERS.list() if item["article"] == entry_id]
    return manager.detail(entry_id, member_names(service)) | {
        "reminders": reminders, "neighbours": manager.neighbours(entry_id)
    }


def site_overview(service_id: str) -> dict[str, Any]:
    """What the start page and the lists show around the articles."""
    service_id = get_service_profile(service_id).service_id
    manager, names = get_blog_manager(), member_names(service_id)
    today = japan_day(format_timestamp(datetime.now(timezone.utc)))
    until = f"{date.fromisoformat(today) + timedelta(days=14):%Y-%m-%d}"
    status = manager.runtime
    own = {source: status["sources"].get(source, {}) for source in SOURCES if service_of(source) == service_id}
    try:
        enabled = manager.settings().enabled
    except BlogRssError:
        enabled = False
    return {
        "enabled": enabled,
        "checking": status["cycle_running"],
        "sources": own,
        "unread": {source: count for source, count in manager.store.unread().items() if source in own},
        "authors": manager.authors(f"{service_id}:blog"),
        "blogs": manager.page(f"{service_id}:blog", limit=6, names=names)["articles"],
        "news": manager.page(f"{service_id}:news", limit=6, names=names)["articles"],
        "upcoming": upcoming(service_id, today, until)[:8],
        "meets": MEETS.coming(service_id, today, f"{date.fromisoformat(today) + timedelta(days=45):%Y-%m-%d}"),
        "reminders": [item for item in REMINDERS.list() if item["service"] == service_id],
        "farewells": [member for member in farewells_of(service_id) if not member["hidden"]],
    }


def farewells_of(service_id: str) -> list[dict[str, Any]]:
    """Which members the user follows are leaving, as far as the news say so."""
    groups = {name: group for group, name in member_names(service_id).items()}
    if not groups:
        return []
    found = find_farewells(get_blog_manager().store.goodbyes(service_id), groups, day_in_japan().isoformat())
    hidden = LIBRARY.reader.seen
    for member in found:
        member["group_id"] = groups[member["name"]]
        member["service"] = service_id
        # Shows itself once more when the site has said until when.
        member["hides"] = f"farewell-hidden:{service_id}:{member['group_id']}:{member['until']}"
        member["hidden"] = member["hides"] in hidden
    return found


def everything_of(service_id: str, group_id: int) -> dict[str, Any]:
    """What there is of a member, and what of it is on this computer."""
    service_id = get_service_profile(service_id).service_id
    name = member_names(service_id).get(group_id, "")
    if not name:
        raise DownloadError("没有这位成员")
    archive = get_blog_manager().archive
    state = History(next((root for root in archive_roots(service_id, group_id) if root.is_dir()),
                         archive_root(service_id, group_id))).state()
    files: dict[str, dict[str, int]] = {kind: {"total": 0, "original": 0, "any": 0} for kind in ("photo", "audio", "video")}
    for item in LIBRARY.media_between(service_id, group_id, "", "9999"):
        count = files[item["kind"]]
        count["total"] += 1
        count["original"] += item["original"]
        count["any"] += item["original"] or item["small"]
    stored = next(
        (author["count"] for author in get_blog_manager().authors(f"{service_id}:blog")
         if plain_name(author["name"]) == plain_name(name)), 0,
    )
    leaving = next((member for member in farewells_of(service_id) if member["group_id"] == group_id), None)
    return {
        "service": service_id, "group_id": group_id, "name": name, "leaving": leaving,
        "signed_in": bool(SESSION.account(service_id)[0]),
        "messages": {"have": LIBRARY.extent(service_id, group_id, "")["count"], "whole": bool(state.get("whole"))},
        "files": files,
        "letters": len(LETTERS.kept(service_id, group_id)),
        "blogs": (archive.of(service_id, name) or {}) | {"have": stored},
    }


def collect_everything(body: dict[str, Any]) -> dict[str, Any]:
    """Messages, files, letters and blogs of one member; both parts go on by themselves."""
    service_id = get_service_profile(str(body.get("service") or "")).service_id
    group_id, photo = int(body.get("group") or 0), "original" if body.get("photo") == "original" else "small"
    name = member_names(service_id).get(group_id, "")
    if not name:
        raise DownloadError("没有这位成员")
    problems = []
    for order in (
        lambda: ORGANIZER.order_history(media_order(
            {"service_id": service_id, "group_id": group_id, "photo": photo, "audio": True, "video": True}
        )),
        lambda: get_blog_manager().archive.order(service_id, [name], photo),
    ):
        try:
            order()
        except (DownloadError, BlogRssError) as exc:
            problems.append(str(exc))
    if len(problems) == 2:
        raise DownloadError("；".join(problems))
    return {"problems": problems}


def meets_of(service_id: str) -> dict[str, Any]:
    """The reports, and the events of the official schedule they may be about."""
    service_id = get_service_profile(service_id).service_id
    SCHEDULE.refresh_soon(service_id)
    checking = FORTUNE.refresh_soon()
    events: dict[str, list[str]] = {}
    for item in SCHEDULE.items(service_id):
        if item["kind"] in {"event", "other"} and is_meeting(item["title"]):
            names = events.setdefault(item["day"], [])
            if (name := short_event(item["title"])) not in names:
                names.append(name)
    signups = sign_ups_of(service_id)
    for event in signups:  # the shop knows the days months ahead of the schedule
        for day in event["days"]:
            events.setdefault(day, [event["title"]])
    MEETS.tidy()
    return {
        "meets": MEETS.list(service_id), "events": events, "signups": signups, "checking": checking,
        "tell": "signups" not in LIBRARY.reader.flagged("muted"),
    }


def sign_ups_in_news() -> dict[str, str]:
    """Events of the ticket shop that the official news link to, each with its group."""
    return {
        name: service for service, text in get_blog_manager().store.linking_to("fortunemusic.jp", 150)
        for name in fortune.pages_in(text)
    }


def sign_ups_of(service_id: str) -> list[dict[str, Any]]:
    """Events one can apply for, with the own members who take part."""
    own = list(member_names(service_id).values())
    return [event | {"own": fortune.takes_part(event, own)} for event in FORTUNE.events(service_id)]


def applied_rounds(service_id: str) -> set[tuple[str, str]]:
    return {(meet["signup"], meet.get("round", "")) for meet in MEETS.list(service_id) if meet.get("signup")}


def sign_up_dates(service_id: str, first_day: str, last_day: str) -> list[dict[str, Any]]:
    """When the rounds begin and end, like entries of the official schedule."""
    now = f"{datetime.now(JAPAN):%Y-%m-%dT%H:%M}"
    groups = {plain_name(name): group for group, name in member_names(service_id).items()}
    return [
        item | {"groups": [groups[plain_name(name)] for name in event["own"]]}
        for event in sign_ups_of(service_id) for item in fortune.as_schedule(event, now)
        if first_day <= item["day"] <= last_day
    ]


def change_meet(action: str, body: dict[str, Any]) -> dict[str, Any]:
    if action == "save":
        return {"meet": MEETS.save(get_service_profile(str(body.get("service") or "")).service_id, body)}
    if action == "picture":
        return {"id": MEETS.keep_picture(str(body.get("data") or ""))}
    if action == "remove":
        MEETS.remove(str(body.get("id") or ""))
        return {"ok": True}
    if action == "split":
        first = "member" if body.get("first") == "member" else "me"
        return {"lines": split_talk(str(body.get("text") or "")[:20_000], str(body.get("member") or ""), first)}
    translator = message_translator()
    if action == "prepare":
        return {"meet": MEETS.prepare(str(body.get("id") or ""), translator.lines_to_say)}
    return {"meet": MEETS.translate(str(body.get("id") or ""), lambda lines: translator.translate_lines(
        lines, "一位粉丝和日本偶像在见面会（ミーグリ）上的对话，按顺序分成了几行。"
    ))}


def official_schedule(service_id: str, first_day: str, last_day: str = "9999") -> list[dict[str, Any]]:
    """The schedule of the official site, each entry with the own members in it."""
    names = {group: plain_name(name) for group, name in member_names(service_id).items()}
    found = []
    for item in SCHEDULE.items(service_id, first_day, last_day):
        about = [plain_name(name) for name in item["members"]] or [plain_name(item["title"])]
        found.append(item | {"groups": [group for group, name in names.items() if any(name in text for text in about)]})
    found += sign_up_dates(service_id, first_day, last_day)
    return sorted(found, key=lambda item: (item["day"], bool(item["time"]), item["time"]))


def news_dates(service_id: str, first_day: str, official: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What only the news tell, above all until when something can be ordered."""
    rounds = {(item["day"], item["time"]) for item in official if "signup" in item}
    return [
        item for item in get_blog_manager().schedule(service_id, first_day, member_names(service_id))
        if not is_told(item, item["article"]["category"], official)
        and not ((item["day"], item["time"]) in rounds and is_meeting(item["article"]["title"]))
    ]


def upcoming(service_id: str, first_day: str, last_day: str) -> list[dict[str, Any]]:
    """The few dates worth knowing without looking: own members, concerts and deadlines."""
    now = f"{datetime.now(JAPAN):%Y-%m-%d %H:%M}"
    official = official_schedule(service_id, first_day, last_day)
    done = applied_rounds(service_id)
    chosen = [
        {"day": item["day"], "time": item["time"], "official": item}
        for item in official if (item["groups"] or item["kind"] in {"live", "event", "release"} or "signup" in item)
        and ("signup" not in item or (item["signup"]["event"], item["signup"]["round"]) not in done)
    ]
    chosen += [item for item in news_dates(service_id, first_day, official) if item["day"] <= last_day]
    coming = [item for item in chosen if not item["time"] or f"{item['day']} {item['time']}" >= now]
    return sorted(coming, key=lambda item: (item["day"], item["time"]))


def site_schedule(service_id: str) -> dict[str, Any]:
    service_id = get_service_profile(service_id).service_id
    today = japan_day(format_timestamp(datetime.now(timezone.utc)))
    checking = SCHEDULE.refresh_soon(service_id)
    official = official_schedule(service_id, f"{today[:7]}-01")
    return {
        "today": today,
        "official": official,
        "checking": checking,
        "checked": SCHEDULE.checked(service_id),
        "items": news_dates(service_id, today, official)[:300],
        "reminders": [item for item in REMINDERS.list() if item["service"] == service_id],
    }


def schedule_file(service_id: str, only_mine: bool) -> bytes:
    """The coming dates for the calendar of a phone."""
    service_id = get_service_profile(service_id).service_id
    today = japan_day(format_timestamp(datetime.now(timezone.utc)))
    items = [
        item for item in official_schedule(service_id, today)
        if not only_mine or item["groups"] or item["kind"] == "live"
    ]
    if not items:
        raise DownloadError("还没有可以导出的日程")
    return calendar_file(SITE_SERVICES[service_id], items, datetime.now(timezone.utc)).encode("utf-8")


def articles_of_day(service_id: str, day: str, group_id: int = 0) -> list[dict[str, Any]]:
    """What the sites published on a day; for one member only the own blogs."""
    articles = get_blog_manager().on_days(service_id, [day])[day]
    if group_id:
        name = plain_name(LIBRARY.names(service_id).get(group_id, ""))
        articles = [item for item in articles if item["kind"] == "blog" and plain_name(item["member_name"]) == name]
    return articles


def blogs_of_past_years(service_id: str, day: str) -> list[dict[str, Any]]:
    this_year = int(day[:4])
    # 29 February exists in some years only.
    days = [other for year in range(2011, this_year) if is_day(other := f"{year}{day[4:]}")]
    found = get_blog_manager().on_days(service_id, days)
    return [
        item | {"years": this_year - int(other[:4])}
        for other in sorted(days, reverse=True) for item in found[other] if item["kind"] == "blog"
    ]


def is_day(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def change_article(body: dict[str, Any]) -> dict[str, Any]:
    entry_id, manager = str(body.get("id") or ""), get_blog_manager()
    manager.store.get(entry_id)
    if isinstance(body.get("unread"), bool):
        manager.store.mark_unread(entry_id) if body["unread"] else manager.store.mark_read(entry_id)
    if isinstance(body.get("favorite"), bool):
        manager.store.set_favorite(entry_id, body["favorite"])
        if body["favorite"]:
            # The site may take an article down one day.
            threading.Thread(target=keep_quietly, args=(entry_id,), daemon=True).start()
    if words := body.get("words"):
        manager.edit(entry_id, words if isinstance(words, dict) else None)
    if body.get("keep") in {"small", "original"}:
        manager.keep(entry_id, original=body["keep"] == "original")
    return site_article(entry_id)


def keep_quietly(entry_id: str) -> None:
    try:
        get_blog_manager().keep(entry_id)
    except (BlogRssError, OSError) as exc:
        print(f"收藏的文章没有完整保存：{exc}")


def change_reminder(body: dict[str, Any]) -> dict[str, Any]:
    if body.get("remove"):
        REMINDERS.remove(str(body["remove"]))
        return {"reminders": REMINDERS.list()}
    wanted = str(body.get("id") or "")
    if item := SCHEDULE.find(wanted, str(body.get("day") or "")) or FORTUNE.find(wanted):
        title = " ".join(part for part in (item["where"], item["title"]) if part)
        article = {"entry_id": wanted, "service": wanted.partition(":")[0], "title": title, "title_zh": ""}
    else:
        article = get_blog_manager().detail(wanted)
    day, clock_time = str(body.get("day") or ""), str(body.get("time") or "")
    if not is_day(day) or (clock_time and not re.fullmatch(r"\d\d:\d\d", clock_time)):
        raise DownloadError("日期无效")
    REMINDERS.add(article, day, clock_time, str(body.get("text") or ""), str(body.get("at") or ""))
    return {"reminders": REMINDERS.list()}


def show_reminder(reminder: dict[str, Any]) -> bool:
    if DESKTOP_NOTICE is None:
        return False
    text = reminder["text"] or reminder["title"]
    place = {"service": reminder.get("service", ""), "day": reminder["day"], "entry": reminder["id"]}
    DESKTOP_NOTICE(f"{due_text(reminder)}\n{text[:150]}", f"提醒：{reminder['title'][:40]}", place)
    return True


def announce_articles(articles: list[dict[str, Any]]) -> None:
    """One notification for everything that one look at the sites has brought."""
    settings = get_blog_manager().settings()
    now = datetime.now()
    wanted = []
    authors = set()
    for article in articles:
        service = article["service"]
        names = {group: plain_name(name) for group, name in member_names(service).items()}
        about = plain_name(article["member_name"] if article["kind"] == "blog" else article["title"] + article["body"])
        groups = [group for group, name in names.items() if name in about]
        if settings.subscribed_only and not groups:
            continue
        # Who does not want to hear of a member's messages means the blogs as well.
        author = groups[0] if groups and article["kind"] == "blog" else 0
        if LIBRARY.reader.may_notify(f"{service}:{author}", now):
            wanted.append(article)
            authors.add(author)
    if wanted and DESKTOP_NOTICE:
        title, text = news_line(wanted)
        newest = wanted[-1]
        place = {"service": newest["service"], "kind": newest["kind"]}
        if len(wanted) == 1:
            place["article"] = newest["entry_id"]
        if len(authors) == 1:
            place["group"] = authors.pop()
        DESKTOP_NOTICE(text, title, place)


def try_rss_server(body: dict[str, Any]) -> dict[str, Any]:
    """Whether a server knows all four sources, before it is saved."""
    server, server_key = split_server(str(body.get("server") or ""))
    saved = get_blog_manager().settings()
    server_key = server_key or str(body.get("server_key") or "").strip()
    if not server_key and server == saved.server:
        server_key = saved.server_key

    def attempt(source: str) -> dict[str, Any]:
        started = time.monotonic()
        try:
            feed = fetch_blog_feed(feed_address(server, server_key, source), own_server=True) or {}
        except BlogRssError as exc:
            return {"source": source, "error": str(exc)}
        entries = feed.get("entries") or []
        return {
            "source": source,
            "error": "" if entries else "没有内容",
            "count": len(entries),
            "newest": entries[0]["title"] if entries else "",
            "seconds": round(time.monotonic() - started, 1),
        }

    with ThreadPoolExecutor(len(SOURCES)) as pool:
        return {"server": server, "results": list(pool.map(attempt, SOURCES))}


def query_day(params: dict[str, list[str]]) -> tuple[str, str, int]:
    day = params.get("day", [""])[0]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise DownloadError("日期无效")
    return params.get("service", [""])[0], day, int(params.get("group", ["0"])[0])


PACK_DAY = re.compile(r"\d{4}-\d{2}-\d{2}|")
PACK_PICTURES = {"image/png": ".png", "image/jpeg": ".jpg"}
MAX_PACK_PICTURE = 60 << 20


def pack_wish(values: dict[str, Any]) -> tuple[str, int, str, str]:
    """Of whom and of which days, from the page.  Without a group it is every member."""
    first, last = str(values.get("first") or ""), str(values.get("last") or "")
    if not PACK_DAY.fullmatch(first) or not PACK_DAY.fullmatch(last):
        raise DownloadError("日期无效")
    if last and last < first:
        raise DownloadError("开始的日期要在结束的日期前面")
    service = get_service_profile(str(values.get("service") or "")).service_id
    return service, int(values.get("group") or 0), first, last or "9999"


def pack_members(service_id: str, group_id: int) -> dict[int, str]:
    """Also the account of a whole group, if it is chosen itself."""
    if not group_id:
        return member_names(service_id)
    name = member_names(service_id).get(group_id) or LIBRARY.names(service_id).get(group_id)
    return {group_id: name} if name else {}


def pack_plan(params: dict[str, list[str]]) -> dict[str, Any]:
    """What would go into the file, before anything is made."""
    values = {name: found[0] for name, found in params.items()}
    service_id, group_id, first, last = pack_wish(values)
    if values.get("kind") == "blogs":
        names = [values["name"]] if values.get("name") else list(pack_members(service_id, group_id).values())
        manager = get_blog_manager()
        known = [(japan_day(row["published_at"]), row) for row in manager.store.of_members(f"{service_id}:blog", names)]
        rows = [row for day, row in known if first <= day <= last]
        return {
            "articles": len(rows), "pictures": sum(len(manager.pictures_of(row)) for row in rows),
            "months": sorted({day[:7] for day, _ in known if day}, reverse=True),
        }
    missing = [
        {"group": group, "first": day} for group in pack_members(service_id, group_id)
        if (day := ORGANIZER.missing_since(service_id, group, first, last)) is not None
    ]
    return LIBRARY.tally(service_id, group_id, first, last) | {
        "missing": missing, "signed_in": bool(SESSION.account(service_id)[0]),
        "months": sorted({day[:7] for day in LIBRARY.calendar(service_id, group_id)}, reverse=True),
        "translates": bool(WatchSettings.load(LOCAL_CONFIG_PATH).translation.api_key),
    }


def begin_pack(body: dict[str, Any]) -> dict[str, Any]:
    service_id, group_id, first, last = pack_wish(body)
    names = pack_members(service_id, group_id)
    who = names[group_id] if group_id in names else f"{SITE_SERVICES[service_id]}全部成员"
    if body.get("kind") == "blogs":
        if entry_id := str(body.get("entry") or ""):
            return PACKS.order_blogs(service_id, [], "", "", entry_id=entry_id)
        if name := str(body.get("name") or "")[:80]:
            names, who = {0: name}, name
        if not names:
            raise DownloadError("还没有成员")
        return PACKS.order_blogs(service_id, list(names.values()), first, last, who=who)
    parts = LIBRARY.tally(service_id, group_id, first, last)["parts"]
    parts = [part | {"name": names[part["group"]]} for part in parts if part["group"] in names]
    if not parts:
        raise DownloadError("这段时间在电脑上没有消息")
    return PACKS.begin(
        "messages", f"消息图片 {span_words(first, last)}", who, total=sum(part["days"] for part in parts),
        by_member=len({part["group"] for part in parts}) > 1, by_month=len({part["month"] for part in parts}) > 1,
    ) | {"parts": parts}


def tell_packed(ready: dict[str, Any]) -> None:
    if DESKTOP_NOTICE:
        DESKTOP_NOTICE(f"{ready['who']} {ready['title']}，{ready['count']} 张图片。点这里保存", "打包好了", {"pack": True})


PACKS.tell = tell_packed
QQ_PARCELS = Parcels(ROOT / "state" / "qq-parcels", QQ_BOT)
QQ_PARCELS.arrived = PACKS.was_saved


def pack_status() -> dict[str, Any]:
    """With what QQ has to do with the finished one."""
    status = PACKS.status()
    ready = status["ready"]
    return status | {"qq": QQ_PARCELS.about(ready["id"], ready["size"]) if ready else None}


def pack_to_qq(number: str, umo: str) -> dict[str, Any]:
    path, name = PACKS.file(number)
    ready = PACKS.ready or {}
    QQ_PARCELS.send(number, path, str(ready.get("who") or ""), name.removesuffix(".zip"), umo)
    return pack_status()


def change_pack(body: dict[str, Any]) -> dict[str, Any]:
    action, number = str(body.get("action") or ""), str(body.get("id") or "")
    if action == "begin":
        return begin_pack(body)
    if action == "step":
        PACKS.step(number, done=int(body.get("done") or 0), words=str(body.get("words") or "")[:80])
        return {"ok": True}
    if action == "finish":
        ready = PACKS.finish(number, [str(note)[:300] for note in list(body.get("notes") or [])[:10]])
        if body.get("unseen") is True:
            PACKS.tell(ready)
        return ready
    if action == "cancel":
        PACKS.cancel()
        return pack_status()
    if action == "forget":
        PACKS.forget()
        return pack_status()
    if action == "saved":
        PACKS.was_saved(number)
        return pack_status()
    if action == "qq":
        return pack_to_qq(number, str(body.get("umo") or ""))
    raise DownloadError("请求无效")


def library_day(params: dict[str, list[str]]) -> dict[str, Any]:
    service_id, day, group_id = query_day(params)
    return LIBRARY.day(service_id, day, group_id) | {
        "complete": ORGANIZER.day_is_complete(service_id, day, group_id),
        "articles": articles_of_day(service_id, day, group_id),
    }


def media_order(values: dict[str, Any]) -> dict[str, Any]:
    """Which files to keep, from the page."""
    ids = values.get("ids") or []
    if not isinstance(ids, list):
        raise DownloadError("消息 ID 必须是数组")
    return {
        "service_id": get_service_profile(str(values.get("service_id", ""))).service_id,
        "group_id": int(values.get("group_id") or 0),
        "first": str(values.get("first") or ""),
        "last": str(values.get("last") or "9999"),
        "ids": [int(value) for value in ids],
        "photo": str(values.get("photo") or ""),
        "audio": values.get("audio") is True,
        "video": values.get("video") is True,
    }


def library_overview() -> dict[str, Any]:
    overview = LIBRARY.overview(
        {service: readable_groups(SESSION.account(service)[1]) for service in SERVICE_PROFILES}
    )
    for member in overview["members"]:
        # Lets the page find a member by typing the name in Latin letters.
        member["roman"] = roman_name(member["name"])
        member["together"] = together_with(member)
        member |= subscription_of(member["service_id"], member["group_id"])
    overview["birthdays"] = {service: birthdays_of(service) for service in SERVICE_PROFILES}
    return overview


def subscription_of(service_id: str, group_id: int) -> dict[str, Any]:
    """Whether the account has this member (None: not known), and what is up with the subscription."""
    group = next((item for item in visible_groups(SESSION.account(service_id)[1]) if item["id"] == group_id), None)
    if group is None:
        return {"subscribed": None, "subscription": None}
    found = situation(group, day_in_japan(), lambda moment: japan_day(format_timestamp(moment)))
    if found:
        # A payment that fails has no last day; it is worth telling again another month.
        found["mark"] = f"{service_id}:{group_id}:{found['kind']}:{found['until'] or day_in_japan().strftime('%Y-%m')}"
        found["hides"] = f"subscription-hidden:{found['mark']}"
        found["hidden"] = found["hides"] in LIBRARY.reader.seen
    return {"subscribed": follows(group) and (found or {}).get("kind") != "over", "subscription": found}


def together_with(member: dict[str, Any]) -> dict[str, Any] | None:
    """How long it has been, from the day the user chose or else the first message on."""
    since = member["chosen_day"] or member["first_day"]
    return together(since, day_in_japan()) if since and "坂46" not in member["name"] else None


def day_in_japan() -> date:
    return date.fromisoformat(japan_day(format_timestamp(datetime.now(timezone.utc))))


def birthdays_of(service_id: str) -> list[dict[str, Any]]:
    return next_birthdays(service_id, day_in_japan(), member_names(service_id))


def tell_farewell(member: dict[str, Any]) -> None:
    """Once when it is announced, once when the site says until when, and once shortly before."""
    today, until = day_in_japan(), member["until"]
    key = f"{member['service']}:{member['group_id']}"
    if DESKTOP_NOTICE is None or not LIBRARY.reader.may_notify(key, datetime.now()):
        return
    left = (date.fromisoformat(until) - today).days if until else None
    if left is not None and left <= 3:
        event, words = "soon", f"{member['name']}的博客{'今天' if not left else f'还有 {left} 天'}关闭，看看都收齐了没有"
    elif today - date.fromisoformat(member["told"]) > timedelta(days=14):
        return  # the user has not just missed it
    elif until:
        event, words = "closes", f"{member['name']}的博客 {int(until[5:7])}月{int(until[8:])}日关闭，可以先全部收下来"
    else:
        event, words = "announced", f"{member['name']}公布了毕业，消息和博客可以先收齐"
    if LIBRARY.reader.first(f"farewell:{key}:{event}:{until}"):
        DESKTOP_NOTICE(words, "毕业", {"service": member["service"], "group": member["group_id"]})


def tell_subscription(service: str, group_id: int, name: str) -> None:
    """Once when a payment is missing, and once when a subscription is over in a few days."""
    found = subscription_of(service, group_id)["subscription"]
    key = f"{service}:{group_id}"
    if DESKTOP_NOTICE is None or not found or not found["urgent"] or found["hidden"]:
        return
    if not LIBRARY.reader.may_notify(key, datetime.now()):
        return
    left = found["left"]
    words = {
        "unpaid": f"{name}的订阅扣款没有成功，一直没付成的话会收不到新消息",
        "held": f"{name}的订阅因为扣款没有成功停了，现在收不到新消息",
        "ends": f"{name}的订阅{'今天' if not left else f'还有 {left} 天'}结束，以前的消息可以先收齐",
        "trial": f"{name}的试用{'今天' if not left else f'还有 {left} 天'}结束",
    }[found["kind"]]
    if LIBRARY.reader.first(f"subscription:{found['mark']}"):
        DESKTOP_NOTICE(words, "订阅", {"service": service, "group": group_id})


def tell_meets(service: str) -> None:
    """What to pay, what to look up and whom to see tomorrow."""
    now = datetime.now(JAPAN).replace(tzinfo=None)
    for meet in MEETS.list(service):
        news = worth_telling(meet, now)
        # The nights are quiet; what is still true in the morning is told then.
        if news and LIBRARY.reader.may_notify("meets", datetime.now()) and LIBRARY.reader.first(f"meet:{meet['id']}:{news[0]}"):
            DESKTOP_NOTICE(news[2], news[1], {"service": service, "meet": meet["id"]})


def tell_sign_ups(service: str) -> None:
    """That a round has begun, and shortly before it ends, unless the user has applied."""
    names, done = member_names(service), applied_rounds(service)
    if not names:
        return
    for event in sign_ups_of(service):
        if event["members"] and not event["own"]:
            continue  # nobody the user follows
        rounds = {name for signup, name in done if signup == event["id"]}
        for mark, title, words in fortune.worth_telling(event, FORTUNE.japan, rounds):
            if LIBRARY.reader.may_notify("signups", datetime.now()) and LIBRARY.reader.first(f"signup:{mark}"):
                DESKTOP_NOTICE(words, title, {"service": service, "signups": True})


class BirthdayNotice:
    """Tells the user on the day; looks at the calendar a few times an hour.

    The days worth a word with a member are told the same way.
    """

    FIRST_LOOK, NEXT_LOOK = 90.0, 1200.0

    def __init__(self) -> None:
        self.stopping = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        self.stopping.clear()
        self.thread = threading.Thread(target=self._run, name="sakamichimsg-birthdays", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stopping.set()

    def _run(self) -> None:
        wait = self.FIRST_LOOK
        while not self.stopping.wait(wait):
            wait = self.NEXT_LOOK
            try:
                self.look()
            except (DownloadError, OSError, ValueError) as exc:
                print(f"无法检查成员的生日和纪念日：{exc}")

    @staticmethod
    def look() -> None:
        if DESKTOP_NOTICE is None:
            return
        for service in SERVICE_PROFILES:
            for item in birthdays_of(service):
                if item["in_days"] > 1 or not item["group_id"]:
                    continue
                if not LIBRARY.reader.may_notify(f"{service}:{item['group_id']}", datetime.now()):
                    continue
                place = {"service": service, "group": item["group_id"]}
                mark = f"{item['day']}:{service}:{item['group_id']}"
                if item["in_days"]:  # so that there is time to write a letter
                    if LIBRARY.reader.first(f"birthday-eve:{mark}"):
                        DESKTOP_NOTICE(f"明天是{item['name']}的生日，想写信的话可以先准备", "明天生日", place)
                elif LIBRARY.reader.first(f"birthday:{mark}"):
                    DESKTOP_NOTICE(f"今天是{item['name']}的生日，记得说一声生日快乐！", "生日快乐", place)
            for item in farewells_of(service):
                tell_farewell(item)
            for group_id, name in member_names(service).items():
                tell_subscription(service, group_id, name)
            tell_meets(service)
            tell_sign_ups(service)
        FORTUNE.refresh_soon()
        for member in LIBRARY.overview({})["members"]:
            whole = together_with(member)
            key = f"{member['service_id']}:{member['group_id']}"
            if not whole or whole["next"]["in_days"] or not LIBRARY.reader.may_notify(key, datetime.now()):
                continue
            if LIBRARY.reader.first(f"together:{whole['next']['day']}:{key}"):
                place = {"service": member["service_id"], "group": member["group_id"]}
                DESKTOP_NOTICE(f"今天是和{member['name']}一起的{whole['next']['words']}", "纪念日", place)


BIRTHDAYS = BirthdayNotice()
BACKUP_LOCK = threading.Lock()


@contextmanager
def lists_held() -> Iterator[None]:
    """Nothing else changes what the user has read, marked and noted."""
    with LIBRARY.reader.lock, LIBRARY.favorites.lock, REMINDERS.lock, MEETS.lock, CONFIG_WRITE_LOCK:
        yield
        LIBRARY.favorites.forget()


OLD_DATA = OldData(ROOT, program_folder(), lists_held)
OLD_DATA.former = lambda: [usual_root(), *(Path(place) for place in (note().get("former"),) if place)]
OLD_DATA.copies = lambda: [Path(copy["folder"]) for copy in left_behind()]
MOVER = Mover(ROOT)
PHOTO_FOLDER = PhotoFolder(ROOT / "state", DOWNLOAD_ROOT)
AUTO_BACKUP = AutoBackup(ROOT, APP_VERSION)
AUTO_BACKUP.writing = BACKUP_LOCK
AUTO_BACKUP.hold = lambda: MOVER.is_busy or OLD_DATA.is_busy


def tell_backup_trouble(text: str) -> bool:
    if DESKTOP_NOTICE is None or not LIBRARY.reader.may_notify("", datetime.now()):
        return False
    DESKTOP_NOTICE(text, "自动备份", {"page": "settings", "tab": "app"})
    return True


AUTO_BACKUP.tell = tell_backup_trouble


def change_data_folder(action: str, folder: str) -> dict[str, Any]:
    """What the settings do with the place where everything is kept."""
    if action == "look":
        return MOVER.look_at(folder)
    if action == "move":
        if OLD_DATA.is_busy:
            raise DownloadError("正在带以前的数据过来，等它做完再换位置")
        if AUTO_BACKUP.at_work.locked():
            raise DownloadError("正在自动备份，等它存完再换位置")
        MOVER.begin(folder)
    elif action == "stop":
        MOVER.give_up()
    elif action == "clear":
        MOVER.clear_left()
    elif action == "seen":
        MOVER.seen()
    else:
        raise DownloadError("不认识的操作")
    return MOVER.status()


def backup_config(there: dict[str, Any]) -> list[str]:
    """Take over the settings of a backup; gives back what has to be connected again."""
    with CONFIG_WRITE_LOCK:
        here = load_local_config()
        merged = backup.merged_config(here, there)
        BlogSettings.load(merged)
        write_local_config(merged)
    missing = []
    for label, *path in (
        ("翻译", "watch", "translation", "api_key"), ("Telegram", "telegram", "bot_token"),
    ):
        section: Any = there
        for step in path[:-1]:
            section = section.get(step) if isinstance(section, dict) else None
        own: Any = merged
        for step in path[:-1]:
            own = own.get(step) if isinstance(own, dict) else None
        if section and not (own or {}).get(path[-1]):
            missing.append(label)
    return missing


def restore_backup(source: Path) -> dict[str, Any]:
    get_blog_manager()  # makes sure that its tables exist
    try:
        with LIBRARY.reader.lock, LIBRARY.favorites.lock, REMINDERS.lock, MEETS.lock:
            result = backup.read_in(ROOT, source)
            LIBRARY.favorites.forget()
        result["again"] = backup_config(result.pop("config"))
    except (OSError, ValueError, sqlite3.Error, zipfile.BadZipFile) as exc:
        raise DownloadError(f"无法读取这个备份：{exc}") from exc
    release_reader()
    wording.ONLINE.load()
    REMINDERS.start()
    if get_blog_manager().settings().enabled:
        get_blog_manager().start()
    return result


def restore_auto_backup(folder: str) -> dict[str, Any]:
    if MOVER.is_busy or OLD_DATA.is_busy:
        raise DownloadError("正在搬数据，等它做完再恢复")
    with BACKUP_LOCK:
        return AUTO_BACKUP.bring_back(folder, restore_backup)


def set_library_favorite(body: dict[str, Any]) -> dict[str, Any]:
    """Mark a message, and keep its photo even if the subscription ends one day."""
    service_id, group_id = str(body.get("service_id", "")), int(body.get("group_id", 0))
    message_id, marked = int(body.get("message_id", 0)), body.get("favorite") is True
    LIBRARY.set_favorite(service_id, group_id, message_id, marked)
    keeping = False
    if marked and SESSION.account(service_id)[0]:
        order = media_order(
            {"service_id": service_id, "group_id": group_id, "photo": "small", "ids": [message_id]}
        )
        try:
            ORGANIZER.order_media(order)
            keeping = True
        except DownloadError:
            pass  # it is here already, or has no photo
    return {"favorite": marked, "keeping": keeping}


def next_place() -> dict[str, Any] | None:
    """Where the window is to go after a click on a notification; told only once."""
    global NEXT_PLACE
    place, NEXT_PLACE = NEXT_PLACE, None
    return place


def chosen_media(body: dict[str, Any]) -> Path | tuple[bytes, str]:
    """The original file of a message or of an article."""
    if body.get("article"):
        return get_blog_manager().picture(str(body["article"]), int(body.get("number", 1)) - 1, original=True)
    return ORGANIZER.media(
        str(body.get("service_id", "")),
        int(body.get("group_id", 0)),
        int(body.get("message_id", 0)),
        "file",
        original=True,
    )


def drawn_picture(url: Any) -> bytes:
    """What the page drew, as it hands it over."""
    kind, _, letters = str(url).partition(",")
    if kind != "data:image/jpeg;base64":
        raise DownloadError("这不是一张可以用的图片")
    try:
        return base64.b64decode(letters, validate=True)
    except ValueError as exc:
        raise DownloadError("这张图片没有传完整，请再试一次") from exc


def photo_for_wallpaper(body: dict[str, Any]) -> bytes:
    found = chosen_media(body)
    return found.read_bytes() if isinstance(found, Path) else found[0]


def qq_parts(
    service_id: str, group: dict[str, Any], message: dict[str, Any], *, media: bool
) -> list[dict[str, str]]:
    """A message the way it appears in QQ."""
    message = message | {
        "text": fill_nickname(str(message.get("text") or ""), translated=False),
        "translation_zh": fill_nickname(str(message.get("translation_zh") or ""), translated=True),
    }
    path = telegram_media_path(int(group["id"]), int(message["id"]), service_id)
    kind = message_kind(message, path.name if path else str(message.get("file") or ""))
    text = telegram_message_text(message, str(group.get("name") or ""), service_id)
    if kind != "text" and not (media and path):
        name = {"photo": "照片", "video": "视频", "audio": "语音"}[kind]
        text += f"\n（{name}可在程序里查看）"
    return message_parts(text, path if media else None, kind)


def queue_for_qq(service_id: str, group: dict[str, Any], message: dict[str, Any]) -> None:
    """Called by the watcher for every message that is complete."""
    if not QQ_BOT.has_chats():
        return
    QQ_BOT.enqueue(
        f"{service_id}:{group['id']}:{message['id']}",
        str(group.get("name") or ""),
        parse_timestamp(str(message.get("published_at") or "")).timestamp(),
        qq_parts(service_id, group, message, media=QQ_BOT.send_media),
    )


def queue_article_for_qq(article: dict[str, Any]) -> None:
    if not QQ_BOT.has_chats():
        return
    published = parse_timestamp(article["published_at"]).timestamp()
    if article["kind"] == "news":
        published += 24 * 60 * 60  # there is only a date, so it may be the end of that day
    message = f"article:{article['entry_id']}"
    text = f"{article['title']}\n{article['body']}" if article["kind"] == "news" else ""
    if takers := QQ_BOT.takers(message, article["member_name"], published, text):  # before any photo is fetched
        parts = with_known_command(QQ_ANSWERS.new_article(article["entry_id"]))
        QQ_BOT.enqueue(message, article["member_name"], published, parts, takers)


def qq_status_text() -> str:
    status = get_background_watcher().status()
    lines = ["接收新消息：" + ("运行中" if status.get("running") else "已停止")]
    checked = str(status.get("last_cycle_finished") or "")
    if checked:
        local = parse_timestamp(checked).astimezone(timezone(timedelta(hours=8)))
        lines.append(f"上次检查：{local:%m-%d %H:%M}（北京时间）")
    for service_id, service in (status.get("services") or {}).items():
        if service.get("last_error"):
            lines.append(f"{get_service_profile(service_id).name}：{service['last_error']}")
    return "\n".join(lines)




QQ_ANSWERS = QqAnswers(
    library=lambda: LIBRARY,
    organizer=lambda: ORGANIZER,
    articles=lambda: get_blog_manager(),  # looked up each time, like the others
    schedule=lambda: SCHEDULE,
    upcoming=upcoming,
    write=telegram_message_text,
    status=qq_status_text,
    with_media=lambda: QQ_BOT.send_media,
    receiving=lambda: WATCHER is not None and bool(WATCHER.status().get("running")),
    folder=ROOT / "state" / "qq-files",
    goes_on=lambda umo: QQ_BOT.may_speak(umo),
    photos=lambda: QQ_BOT.setting("photos", "each"),
    called=lambda: wording.BOOK.glossary().nicknames,
)


def qq_command(body: dict[str, Any]) -> list[dict[str, str]]:
    """Answer to a command that somebody sent to the robot."""
    return with_known_command(answer_qq_command(body))


def with_known_command(parts: list[dict[str, str]]) -> list[dict[str, str]]:
    """With the name the command has in the plugin that is there."""
    name = QQ_BOT.command if QQ_BOT.plugin.get("version") else qq_menu.OLD_COMMAND  # which every plugin knows
    return [part | {"text": part["text"].replace(f"{COMMAND} ", f"{name} ")} if part.get("text") else part for part in parts]


def answer_qq_command(body: dict[str, Any]) -> list[dict[str, Any]]:
    umo = str(body.get("umo") or "")
    command, _, argument = str(body.get("text") or "").strip().partition(" ")
    argument = argument.strip()
    if command == "订阅":
        state, is_new = QQ_BOT.request_chat(
            umo,
            argument or str(body.get("name") or ""),
            str(body.get("platform") or ""),
            str(body.get("scene") or ""),
        )
        if is_new and DESKTOP_NOTICE:
            place = {"page": "settings", "tab": "forward"}
            DESKTOP_NOTICE("有 QQ 会话想接收新消息，请到“设置 → 转发 → QQ”里允许。", "QQ 机器人", place)
        answer = {
            "pending": "已收到。请打开程序，到“设置 → 转发 → QQ”里允许，之后新消息会发到这里。",
            "on": "这里已经订阅，新消息会自动发过来。",
            "off": "推送已在程序里暂停，请到“设置 → 转发 → QQ”里重新打开。",
        }[state]
        return message_parts(answer, None, "text")
    chat = QQ_BOT.chat(umo)
    if chat is None:
        return message_parts(f"这里还没有订阅。请先发送：{COMMAND} 订阅", None, "text")
    if chat["state"] == "pending":
        return message_parts("还在等待允许，请到程序的“设置 → 转发 → QQ”里确认。", None, "text")
    if chat["state"] == "off":
        return message_parts("这里的推送已在程序里暂停。", None, "text")
    if (wanted := members_wanted(str(body.get("text") or ""))) is not None:
        return message_parts(choose_members(umo, wanted), None, "text")
    return QQ_ANSWERS.answer(
        umo, str(body.get("text") or ""), follows=body.get("follows") is True, files=int(body.get("files") or 0),
    )


def choose_members(umo: str, typed: str) -> str:
    """What a chat hears after "/46 只看 ..."; without a name only how things are."""
    everybody = "这里会收到所有成员的新消息和博客。"
    if typed in {"全部", "所有", "所有人", "全员", "都看"}:
        QQ_BOT.choose_members(umo, [])
        return f"好的，{everybody}"
    if not typed:
        names = QQ_BOT.chosen().get(umo)
        now = f"这里只收 {'、'.join(names)} 的消息和博客。" if names else everybody
        return f"{now}\n要改的话，发送“{COMMAND} 只看”加上名字，可以写几位；“{COMMAND} 只看 全部”改回来。"
    names, unknown = QQ_ANSWERS.whom(typed)
    if unknown or not names:
        return f"没有找到“{'、'.join(unknown) or typed}”，这次没有改。名字之间请用空格隔开。"
    QQ_BOT.choose_members(umo, names)
    said = "、".join(names[:12]) + (f" 等 {len(names)} 位" if len(names) > 12 else "")
    return (
        f"以后这里只发 {said} 的消息和博客，还有提到名字的新闻。\n"
        f"查询不受影响，别的成员照样可以查。发送“{COMMAND} 只看 全部”改回来。"
    )


class MorningDates:
    """Sends what the day brings to the chats in QQ, once every morning."""

    FIRST_LOOK, NEXT_LOOK = 75.0, 60.0
    AGAIN = 30 * 60.0  # if there was nothing yet

    def __init__(self) -> None:
        self.stopping = threading.Event()
        self.nothing: dict[str, float] = {}

    def start(self) -> None:
        self.stopping.clear()
        threading.Thread(target=self._run, name="sakamichimsg-morning", daemon=True).start()

    def stop(self) -> None:
        self.stopping.set()

    def _run(self) -> None:
        wait = self.FIRST_LOOK
        while not self.stopping.wait(wait):
            wait = self.NEXT_LOOK
            try:
                self.look(time.time())
            except (DownloadError, OSError, ValueError) as exc:
                print(f"没能发今天的日程：{exc}")

    def look(self, now: float) -> None:
        name = morning_of(QQ_BOT.setting("morning"), now)
        waiting = QQ_BOT.takers(f"article:{name}", "", now, everybody=True) if name else []
        waiting = [umo for umo in waiting if self.nothing.get(umo, 0.0) <= now]
        if not waiting:
            return
        if any([SCHEDULE.refresh_soon(service) for service in SERVICE_PROFILES]):
            return  # it is being read just now
        chosen = QQ_BOT.chosen()
        for umo in waiting:
            if parts := QQ_ANSWERS.morning(chosen.get(umo, [])):
                QQ_BOT.enqueue(f"article:{name}", "日程", now, with_known_command(parts), [umo])
            else:
                self.nothing[umo] = now + self.AGAIN


MORNING_DATES = MorningDates()


OFFERED: dict[str, Path] = {}  # the files the plugin on another machine may ask for, and no others
MOST_OFFERED = 500


def offer(url: str, path: Path) -> str:
    OFFERED.pop(url, None)
    OFFERED[url] = path
    while len(OFFERED) > MOST_OFFERED:
        OFFERED.pop(next(iter(OFFERED)), None)
    return url


def for_qq_plugin(part: dict[str, Any]) -> dict[str, Any]:
    """Add an address, for an AstrBot that cannot open the file itself (Docker)."""
    if not part.get("path"):
        return part | {"url": ""}
    path = Path(part["path"]).resolve()
    if part["kind"] == "file":  # it keeps its own name, which anybody could guess
        return part | {"name": path.name, "url": offer(f"/qq-file/{secrets.token_hex(16)}{path.suffix}", path)}
    if path.is_relative_to(DOWNLOAD_ROOT.resolve()):
        relative = path.relative_to(DOWNLOAD_ROOT.resolve())
        return part | {"url": "/archive/" + "/".join(quote(item) for item in relative.parts)}
    # Only fetched for this answer; its name cannot be guessed.
    return part | {"url": offer(f"/qq-file/{quote(path.name)}", path)}


def handle_qq_plugin(action: str, body: dict[str, Any]) -> dict[str, Any]:
    if action == "result" and int(body.get("id") or 0) < 0:
        QQ_BOT.answered(int(body["id"]), body)
        return {"ok": True}
    if action == "result":
        QQ_BOT.finish(
            int(body.get("id") or 0),
            ok=body.get("ok") is True,
            uncertain=body.get("uncertain") is True,
            error=str(body.get("error") or ""),
        )
        QQ_PARCELS.tidy()
        return {"ok": True}
    if action == "command":
        return {"parts": [for_qq_plugin(part) for part in qq_command(body)]}
    raise DownloadError("不支持的操作")


def change_online_words(body: dict[str, Any]) -> dict[str, Any]:
    """Which server the newest words come from; it is asked at once, and what is wrong with it is in the answer."""
    online, fresh = wording.ONLINE, False
    if "on" in body or "address" in body:
        online.choose(on=body["on"] is True if "on" in body else None, address=body.get("address"))
    try:
        fresh = online.check()
    except DownloadError:
        pass
    return wording.BOOK.listing() | {"fresh": fresh}


def qq_word_server() -> dict[str, Any]:
    """The plugin asks the same server itself, so that it knows the newest words while this computer is off."""
    online = wording.ONLINE
    return {"on": online.on, "address": "" if is_this_computer(online.address) else online.address}


def for_remote_plugin(part: dict[str, Any]) -> dict[str, Any]:
    """Where a file lies on this computer is nobody's business there."""
    offered = for_qq_plugin(part)
    if part.get("path"):
        offer(offered["url"], Path(part["path"]))
    return offered | {"path": ""}


def qq_copy_settings() -> dict[str, Any]:
    """What a plugin has to know to answer alone; only for chats the user has allowed."""
    return {
        "mode": qq_copy_mode(), "chats": QQ_BOT.allowed(), "send_media": QQ_BOT.send_media,
        "photos": QQ_BOT.setting("photos", "each"),
        "template": configured_telegram_template().public(),
    }


def qq_feeds() -> dict[str, Any]:
    """What a plugin has to know to read blogs and news while this computer is off.

    The addresses have the access key of the RSS server in them.  They only go to
    the user's own AstrBot, over the encrypted connection, and are not kept with
    the copy on this computer.
    """
    # Also for a plugin that has a key of its own, and to know who is meant by a nickname.
    words = {
        "names": wording.NAMES.all(), "glossary": wording.BOOK.saved(),
        "chats": QQ_BOT.scenes(), "only": QQ_BOT.chosen(), "morning": QQ_BOT.setting("morning"), "lists": qq_word_server(),
    }
    try:
        manager = get_blog_manager()
        settings = manager.settings()
    except (BlogRssError, DownloadError):
        return words
    words["translate"] = [name for name in SOURCES if settings.sources[name]["translate"]]
    feeds = [[source, url] for source, url in settings.feeds() if not is_this_computer(url)] if settings.enabled else []
    return words | qq_translation(settings) | ({
        "feeds": feeds, "every": settings.poll_interval_seconds,
        # All of a source that was never read here would seem to be new.
        "forward": [name for name in SOURCES if settings.sources[name]["qq"] and manager.store.last_checked(name)],
    } if feeds else {})


def news_of_feeds(known: str) -> dict[str, Any]:
    """There are keys in it, so it only goes over when it is not what the plugin has already."""
    plan = qq_feeds()
    mark = hashlib.sha256(json.dumps(plan, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    return {"plan": mark} | ({} if known == mark else {"feeds": plan})


def qq_translation(settings: BlogSettings) -> dict[str, Any]:
    """With what a plugin may translate there, only if the user has switched it on."""
    service = settings.translation
    if QQ_BOT.setting("translate") != "1" or not QQ_BOT.translates or not service.api_key:
        return {}
    return {
        "translation": {
            "provider": service.provider, "api_key": service.api_key, "model": service.model,
            # The words alone are for plugins before 2.0.
            "words": wording.BOOK.words(), "names": wording.NAMES.all(), "glossary": wording.BOOK.saved(),
        },
    }


def feeds_stay_here() -> bool:
    """Whether no other machine can read the feeds, because the RSS server runs on this one."""
    try:
        settings = get_blog_manager().settings()
    except (BlogRssError, DownloadError):
        return False
    return settings.enabled and bool(settings.feeds()) and not qq_feeds().get("feeds")


def is_this_computer(url: str) -> bool:
    """Whether an address leads nowhere else, so that another machine would only find itself."""
    host = urlsplit(url).hostname or ""
    return host == "localhost" or host == "::1" or host.startswith("127.")


def answer_remote_plugin(
    action: str, body: dict[str, Any], still_there: Callable[[], bool]
) -> dict[str, Any] | Path | bytes:
    """The same questions as from this computer, see _send_qq_job() and handle_qq_plugin()."""
    if action == "next":
        report = (body.get("plugin") or {}).get("copy")
        if report and (news := QQ_COPY.news()) and news["stamp"] != report.get("heard"):
            body = body | {"wait": 0}
        job = next_qq_job(body, still_there)
        if news := QQ_COPY.news() if report else None:
            if news["stamp"] and QQ_BOT.reads_feeds:
                news = news | news_of_feeds((report.get("feeds") or {}).get("plan") or "")
        return {"job": for_remote_plugin(job) if job else None} | ({"copy": news} if news else {})
    if action == "untaken":
        QQ_BOT.give_back(int(body["id"]))
        return {}
    if action == "copied":
        QQ_BOT.plugin["copy"] = body
        return {}
    if action == "file" and str(body.get("url") or "").startswith(COPY_ADDRESS):
        return QQ_COPY.file(str(body["url"]))
    if action == "file":
        path = OFFERED.get(str(body.get("url") or ""))
        if path is None or not path.is_file():
            raise DownloadError("这个文件已经不在电脑上了")
        return path
    if action == "command":
        return {"parts": [for_remote_plugin(part) for part in qq_command(body)]}
    return handle_qq_plugin(action, body)


def next_qq_job(body: dict[str, Any], still_there: Callable[[], bool]) -> dict[str, Any] | None:
    QQ_BOT.received(body.get("got"), body.get("busy"))
    QQ_BOT.passed_on(body.get("passed_on"))
    if translations := body.get("translations"):
        get_blog_manager().take_translations(translations)
    plugin = body.get("plugin")
    return QQ_BOT.next_job(float(body.get("wait") or 0), plugin if isinstance(plugin, dict) else {}, still_there)


def astrbot_is_near() -> bool:
    """On a server the program looks for an AstrBot beside it, which may be in a container; see nearby.py."""
    return GATE is not None and QQ_BOT.setting("remote") != "1"


def qq_copy_mode() -> str:
    """What the plugin keeps for the time without this program, which on the same server there is not."""
    return "off" if astrbot_is_near() else QQ_BOT.setting("copy", "text")


def qq_place() -> tuple[str, int, str] | None:
    """Where AstrBot is, unless it is on this computer."""
    if astrbot_is_near():
        return NEARBY, NEARBY_PORTS[0], QQ_BOT.secret
    address = QQ_BOT.setting("address")
    return (*split_address(address), QQ_BOT.secret) if QQ_BOT.setting("remote") == "1" and address else None


def qq_status() -> dict[str, Any]:
    status = QQ_BOT.status()
    remote = QQ_BOT.setting("remote") == "1"
    if remote or astrbot_is_near():
        status["connected"] = status["connected"] and QQ_LINK.connected
    return status | {
        "remote": remote, "near": astrbot_is_near(), "address": QQ_BOT.setting("address"), "reached": QQ_LINK.connected, "link_problem": QQ_LINK.problem,
        "menu": qq_menu_status(status), "command": QQ_BOT.command,
        "translate": QQ_BOT.setting("translate") == "1", "translates": QQ_BOT.translates, "model": QQ_BOT.has_model,
        "old_plugin": bool(status["connected"]) and QQ_BOT.is_older_than(version_of_plugin(RESOURCE_ROOT / "astrbot-plugin")),
        "photos": QQ_BOT.setting("photos", "each"), "morning": QQ_BOT.setting("morning"),
        "copy": {"mode": qq_copy_mode(), "outdated_plugin": bool(status["connected"]) and not QQ_BOT.keeps_copies}
        | {"feeds_stay_here": remote and feeds_stay_here()} | (status["plugin"].get("copy") or {}),
    }


def qq_menu_members() -> dict[str, list[str]]:
    """Whom the menu names: pinned members first, then the subscribed ones, by group."""
    pinned, chosen = LIBRARY.reader.flagged("pinned"), {}
    for service, group in SITE_SERVICES.items():
        followed = {item["id"] for item in readable_groups(SESSION.account(service)[1])}
        names = member_names(service)
        order = sorted(names, key=lambda number: (f"{service}:{number}" not in pinned, number not in followed, number))
        chosen[group] = [names[number] for number in order]
    return chosen


def qq_menu_robots(status: dict[str, Any]) -> list[str]:
    """The official robots that are signed in and talk to a chat the user has allowed."""
    allowed = {chat["umo"].partition(":")[0] for chat in status["chats"] if chat["state"] != "pending"}
    robots = status["plugin"].get("robots") or [] if status["connected"] else []
    return [robot["id"] for robot in robots if robot["id"] in allowed and str(robot.get("name")).startswith("qq_official")]


def qq_menu_status(status: dict[str, Any]) -> dict[str, Any]:
    """Whether the menu can be put up in QQ, and whether the one that is there is still right."""
    if not (robots := qq_menu_robots(status)):
        return {"state": ""}
    wanted = qq_menu.named(qq_menu.buttons(qq_menu_members()), QQ_BOT.command)
    known = json.loads(QQ_BOT.setting("menu") or "{}")
    prints = [known.get(robot) for robot in robots]
    state = "none" if not all(prints) else "set" if set(prints) == {qq_menu.fingerprint(wanted, QQ_BOT.command)} else "old"
    return {"state": state, "outdated_plugin": not QQ_BOT.knows_menus, "buttons": wanted}


def change_qq_menu(put_up: bool) -> dict[str, Any]:
    status = QQ_BOT.status()
    if not (robots := qq_menu_robots(status)):
        raise DownloadError("没有在线的 QQ 官方机器人")
    if not QQ_BOT.knows_menus:
        raise DownloadError("AstrBot 里的插件是旧版，请先重新保存、安装一次插件文件")
    wanted, others = qq_menu.named(qq_menu.buttons(qq_menu_members()), QQ_BOT.command), 0
    for robot in robots:
        ask = partial(QQ_BOT.ask_robot, robot)
        others += qq_menu.put_up(ask, wanted, QQ_BOT.command) if put_up else qq_menu.take_down(ask)
        known = json.loads(QQ_BOT.setting("menu") or "{}")
        known.pop(robot, None)
        if put_up:
            known[robot] = qq_menu.fingerprint(wanted, QQ_BOT.command)
        QQ_BOT.keep_setting("menu", json.dumps(known))
    return qq_status() | {"others": others}


def saved_qq_plugin() -> bytes:
    place = qq_place()
    if place is None and QQ_BOT.setting("remote") == "1":
        raise DownloadError("先填服务器的地址，再保存插件文件")
    link = {"port": place[1], "secret": place[2]} if place else None
    if link and astrbot_is_near():
        link["ports"] = list(NEARBY_PORTS)
    return plugin_archive(RESOURCE_ROOT / "astrbot-plugin", link)


def change_qq_settings(body: dict[str, Any]) -> dict[str, Any]:
    if "address" in body:
        address = str(body["address"] or "").strip()
        QQ_BOT.keep_setting("address", in_words(*chosen_address(address)) if address else "")
    if "remote" in body:
        QQ_BOT.keep_setting("remote", "1" if body["remote"] is True else "0")
    if "address" in body or "remote" in body:
        QQ_LINK.use(qq_place())
    if "address" in body or "remote" in body or body.get("again") is True:
        QQ_LINK.try_now()
    if "send_media" in body:
        QQ_BOT.set_send_media(body["send_media"] is True)
    if "copy" in body:
        if body["copy"] not in COPY_MODES:
            raise DownloadError("不支持的操作")
        QQ_BOT.keep_setting("copy", body["copy"])
    if "photos" in body:
        if body["photos"] not in {"each", "sheet"}:
            raise DownloadError("不支持的操作")
        QQ_BOT.keep_setting("photos", body["photos"])
    if "morning" in body:
        if body["morning"] not in MORNINGS:
            raise DownloadError("不支持的操作")
        QQ_BOT.keep_setting("morning", body["morning"])
    if "translate" in body:
        QQ_BOT.keep_setting("translate", "1" if body["translate"] is True else "0")
    if "menu" in body:
        return change_qq_menu(body["menu"] is True)
    if "only" in body:
        QQ_BOT.choose_members(str(body.get("umo") or ""), [str(name) for name in body["only"] or []])
    elif "umo" in body:
        QQ_BOT.change_chat(str(body["umo"]), str(body.get("action") or ""))
    if "retry" in body:
        QQ_BOT.retry(min(int(body["retry"]), 2**63 - 1))  # the largest number of a row
    if qq_place():  # the copy there has to follow
        QQ_COPY.soon()
        QQ_BOT.nudge()
    return qq_status()


def lost_key() -> bool:
    """True if the key for translations is there, but not to be read on this computer."""
    try:
        section = load_json(LOCAL_CONFIG_PATH)["watch"]["translation"]
        if section.get("api_key") != DPAPI_SECRET_MARKER:
            return False
        return not TokenVault(ROOT / "state" / "translation-secrets.dpapi.json").load("watch_translation")
    except TokenStoreError:
        return True
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def version_news(seen: bool = False) -> dict[str, Any]:
    """From which version the program was updated; the page tells it once, with the state of the logins."""
    path = ROOT / "state" / "version.json"
    try:
        known = load_json(path)
        known = known if isinstance(known, dict) else {}
    except (OSError, ValueError):
        # Up to 1.15.0 nothing was noted down, but there is something to be seen of it.
        known = {"version": "1.15.0"} if in_use(ROOT) else {"version": APP_VERSION}
    if known.get("version") != APP_VERSION:
        known = {"version": APP_VERSION, "before": known.get("before") or known.get("version", "")}
    if seen:
        known.pop("before", None)
        MENDED.clear()
    atomic_write_json(path, known)
    return {
        "version": APP_VERSION, "before": str(known.get("before", "")),
        "mended": list(MENDED), "lost_key": lost_key(),
    }


def startup_status() -> dict[str, bool]:
    return {"supported": autostart.supported(), "enabled": autostart.is_enabled()}


def library_messages(params: dict[str, list[str]]) -> dict[str, Any]:
    def value(name: str, default: str = "") -> str:
        return params.get(name, [default])[0]

    return LIBRARY.messages(
        service_id=value("service"),
        group_id=int(value("group", "0")),
        kinds=[kind for kind in value("kind").split(",") if kind],
        text=value("q"),
        before=int(value("before", "0")),
        after=int(value("after", "0")),
        around=int(value("around", "0")),
        since=value("since"),
        limit=int(value("limit", "40")),
    )


def message_translator() -> TranslationClient:
    settings = WatchSettings.load(LOCAL_CONFIG_PATH).translation
    if not settings.api_key:
        raise DownloadError("还没有保存翻译 API Key，请先到“设置 → 翻译”填写")
    return TranslationClient(replace(settings, enabled=True))


def translate_letter(body: dict[str, Any]) -> dict[str, str]:
    text = str(body.get("text") or "").strip()
    if not text:
        raise DownloadError("请先写几句想说的话")
    if len(text) > 2000:
        raise DownloadError("一次最多翻译 2000 个字")
    return message_translator().compose_letter(text, str(body.get("name") or "")[:40])


def translate_library_message(service_id: str, group_id: int, message_id: int) -> str:
    who = about_member(service_id, LIBRARY.names(service_id).get(group_id, ""))
    translator = message_translator()
    return LIBRARY.translate(service_id, group_id, message_id, lambda text: translator.translate(text, who))


def translate_library_messages(body: dict[str, Any]) -> dict[str, Any]:
    """Several messages of one member at once."""
    service_id, group_id = str(body.get("service_id", "")), int(body.get("group_id", 0))
    who = about_member(service_id, LIBRARY.names(service_id).get(group_id, ""))
    translator = message_translator()
    ids = [int(value) for value in list(body.get("ids") or [])[:40]]
    found, trouble = LIBRARY.translate_many(service_id, group_id, ids, lambda text: translator.translate(text, who))
    return {"translations": found, "trouble": trouble}


def correct_translation(body: dict[str, Any]) -> str:
    """What the user wrote is kept in place of what the service said."""
    text = str(body.get("text") or "").strip()
    if not text:
        raise DownloadError("译文还是空的")
    if len(text) > 20_000:
        raise DownloadError("译文太长了")
    return LIBRARY.keep_translation(
        str(body.get("service_id", "")), int(body.get("group_id", 0)), int(body.get("message_id", 0)), text
    )


def listen_to_message(service_id: str, group_id: int, message_id: int, sound: bytes) -> list[dict[str, Any]]:
    """Write down what is said in a voice message or a video."""
    LIBRARY.find(service_id, group_id, message_id)
    lines = SPEECH.listen(sound)
    if not lines:
        raise DownloadError("没有听到说话的声音")
    LIBRARY.set_spoken(service_id, group_id, message_id, lines)
    return lines


def change_subtitles(service_id: str, group_id: int, message_id: int, action: str) -> list[dict[str, Any]]:
    """Translate the subtitles of a message, or remove them."""
    if action not in {"translate", "remove"}:
        raise DownloadError("请求无效")
    archive, message = LIBRARY.find(service_id, group_id, message_id)
    lines = [] if action == "remove" else list(archive.spoken.get(str(message["id"]), []))
    if lines:
        translated = message_translator().translate_lines([line["text"] for line in lines])
        lines = [line | {"zh": text} for line, text in zip(lines, translated)]
    LIBRARY.set_spoken(service_id, group_id, message_id, lines)
    return lines


def change_speech_kit(action: str) -> dict[str, Any]:
    """Fetch the recognition, stop fetching it, or remove it again."""
    actions = {"install": SPEECH.install, "cancel": SPEECH.cancel, "remove": SPEECH.remove}
    if action not in actions:
        raise DownloadError("请求无效")
    actions[action]()
    return SPEECH.status()


def safe_archive_path(raw_path: str) -> Path:
    relative = Path(unquote(raw_path.lstrip("/")))
    candidate = (DOWNLOAD_ROOT / relative).resolve()
    candidate.relative_to(DOWNLOAD_ROOT.resolve())
    if not candidate.is_file():
        raise FileNotFoundError(candidate)
    return candidate


def static_file_path(url_path: str) -> Path:
    """Map a URL to a bundled web file, never to user data or source code."""
    relative = unquote(url_path).lstrip("/")
    candidate = (RESOURCE_ROOT / relative).resolve()
    if not any(
        candidate.is_relative_to(RESOURCE_ROOT / directory)
        for directory in ("assets", "blog-studio", "ui")
    ):
        raise FileNotFoundError(candidate)
    return candidate


class Handler(BaseHTTPRequestHandler):
    server_version = f"sakamichimsg-local/{APP_VERSION}"

    logged: set[str] = set()

    begun = False
    new_cookie = ""

    def send_response(self, *args: Any) -> None:
        self.begun = True
        super().send_response(*args)

    def _answer(self, answer: Callable[[], None]) -> None:
        """Whatever goes wrong, the page is told so instead of getting no answer at all."""
        self.begun = False
        try:
            answer()
        except ConnectionError:
            raise  # nobody is listening any more
        except Exception as exc:
            print(f"处理 {self.path.split('?', 1)[0]} 时出错：\n{traceback.format_exc()}")
            if self.begun:
                self.close_connection = True
            else:
                self._error(HTTPStatus.INTERNAL_SERVER_ERROR, f"这一步没有做成（{str(exc)[:200] or type(exc).__name__}），可以再试一次")

    def do_GET(self) -> None:
        self._answer(self._get)

    def do_POST(self) -> None:
        self._answer(self._post)

    def log_request(self, code: Any = "-", size: Any = "-") -> None:
        """The window asks for the same things all the time; note each only once."""
        request = f"{self.command} {self.path.split('?', 1)[0]}"
        if int(code) < 400:
            if request in self.logged or not self.path.startswith("/api/"):
                return
            self.logged.add(request)
        print(f"{datetime.now():%m-%d %H:%M:%S} {request} {int(code)}")

    def log_message(self, format_string: str, *args: Any) -> None:
        print(f"{datetime.now():%m-%d %H:%M:%S} {format_string % args}")

    def _host_allowed(self) -> bool:
        if GATE:  # there the password decides
            return True
        host = self.headers.get("Host", "").split(":", 1)[0].strip("[]").lower()
        return host in {"127.0.0.1", "localhost", "::1"}

    def _origin_allowed(self) -> bool:
        """Refuse requests that some other website makes the browser send."""
        origin = self.headers.get("Origin", "").strip()
        host = self.headers.get("Host", "")
        return not origin or origin == f"http://{host}" or bool(GATE) and origin == f"https://{host}"

    def _may_enter(self) -> bool:
        """On a server everything but the door itself is only for those who know the password."""
        if GATE is None or GATE.knows(self.headers.get("Cookie", "")):
            return True
        if self.command == "GET" and urlparse(self.path).path == "/":
            self._send_file(RESOURCE_ROOT / "ui" / "enter.html")
        else:
            self._json(HTTPStatus.UNAUTHORIZED, {"error": "请先输入密码", "door": True})
        return False

    def _at_the_door(self, action: str, body: dict[str, Any]) -> None:
        """Coming in, going out, and another password."""
        if GATE is None:
            raise DownloadError("只有在服务器上运行时才有密码")
        cookies, token = self.headers.get("Cookie", ""), ""
        if action == "enter":
            token = GATE.enter(str(body.get("password") or ""), self.client_address[0])
        elif not GATE.knows(cookies):
            self._error(HTTPStatus.UNAUTHORIZED, "请先输入密码")
            return
        elif action == "leave":
            GATE.leave(cookies)
        elif action == "password":
            wanted = str(body.get("password") or "").strip()
            if len(wanted) < SHORTEST:
                raise DownloadError(f"新密码至少要 {SHORTEST} 位")
            GATE.enter(str(body.get("old") or ""), self.client_address[0])
            token = GATE.enter(GATE.set_password(wanted), self.client_address[0])
        else:
            raise DownloadError("请求无效")
        self.new_cookie = cookie_line(token, encrypted=isinstance(self.connection, ssl.SSLSocket))
        self._json(HTTPStatus.OK, {"inside": bool(token)})

    def _send_page(self, path: Path) -> None:
        """A part of the page, which on a server speaks of the server instead of this computer."""
        if GATE is None or path.suffix not in {".html", ".js"}:
            self._send_file(path)
            return
        text = path.read_text(encoding="utf-8")
        if path.parent == RESOURCE_ROOT:
            text = text.replace("<html ", "<html data-hosted ", 1)
        self._send_bytes(in_place(text).encode("utf-8"), f"{PAGE_CONTENT_TYPES[path.suffix]}; charset=utf-8")

    def _send_bytes(self, data: bytes, content_type: str, **headers: str) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(data)

    def _send_screen(self, seen: str) -> None:
        """A picture of the window, or that nothing has changed there."""
        if SCREEN is None or not SCREEN.is_open:
            self._error(HTTPStatus.GONE, "窗口已经关上了")
        elif picture := SCREEN.picture(seen):
            self._send_bytes(picture[1], "image/jpeg", X_Picture=picture[0])
        else:
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()

    def _json(self, status: int, data: Any) -> None:
        encoded = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        if self.new_cookie:
            self.send_header("Set-Cookie", self.new_cookie)
            self.new_cookie = ""
        self.end_headers()
        self.wfile.write(encoded)

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"error": in_place(message)})

    def _read_json(self) -> dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise DownloadError("请求长度无效") from exc
        if length <= 0 or length > LARGE_BODIES.get(urlparse(self.path).path, MAX_BODY_SIZE):
            raise DownloadError("请求体为空或过大")
        try:
            data = json.loads(self.rfile.read(length))
        except json.JSONDecodeError as exc:
            raise DownloadError("请求不是有效 JSON") from exc
        if not isinstance(data, dict):
            raise DownloadError("请求 JSON 必须是对象")
        return data

    def _get(self) -> None:
        if not self._host_allowed():
            self._error(HTTPStatus.FORBIDDEN, "只允许从本机访问")
            return
        if not self._may_enter():
            return
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/":
                self._send_page(RESOURCE_ROOT / "index.html")
            elif parsed.path == "/api/screen":
                self._json(HTTPStatus.OK, screen_status())
            elif parsed.path == "/api/screen/picture":
                self._send_screen(parse_qs(parsed.query).get("seen", [""])[0])
            elif parsed.path == "/api/status":
                self._json(HTTPStatus.OK, SESSION.status())
            elif parsed.path == "/api/library":
                self._json(HTTPStatus.OK, library_overview())
            elif parsed.path in {"/api/library/letters", "/api/library/letter"}:
                params = parse_qs(parsed.query)
                service_id = get_service_profile(params.get("service", [""])[0]).service_id
                group_id = int(params.get("group", ["0"])[0])
                if parsed.path == "/api/library/letter":
                    self._send_file(LETTERS.file(service_id, group_id, int(params.get("id", ["0"])[0])), max_age=86400)
                    return
                ask = LETTERS.look if params.get("fresh") else LETTERS.kept
                self._json(HTTPStatus.OK, {"letters": ask(service_id, group_id)})
            elif parsed.path == "/api/library/messages":
                self._json(HTTPStatus.OK, library_messages(parse_qs(parsed.query)))
            elif parsed.path == "/api/library/calendar":
                params = parse_qs(parsed.query)
                days = LIBRARY.calendar(
                    params.get("service", [""])[0], int(params.get("group", ["0"])[0])
                )
                self._json(HTTPStatus.OK, {"days": days})
            elif parsed.path == "/api/library/day":
                self._json(HTTPStatus.OK, library_day(parse_qs(parsed.query)))
            elif parsed.path == "/api/pack":
                self._json(HTTPStatus.OK, pack_status())
            elif parsed.path == "/api/pack/plan":
                self._json(HTTPStatus.OK, pack_plan(parse_qs(parsed.query)))
            elif parsed.path == "/api/pack/messages":
                params = parse_qs(parsed.query)
                self._json(HTTPStatus.OK, LIBRARY.period(*pack_wish({name: found[0] for name, found in params.items()})))
            elif parsed.path == "/api/pack/file":
                params = parse_qs(parsed.query)
                self._send_pack(params.get("id", [""])[0], asks="asks" in params)
            elif parsed.path == "/api/library/favorites":
                params = parse_qs(parsed.query)
                self._json(
                    HTTPStatus.OK,
                    LIBRARY.favorite_messages(
                        params.get("service", [""])[0], int(params.get("group", ["0"])[0])
                    ),
                )
            elif parsed.path == "/api/library/on-this-day":
                service_id, day, _ = query_day(parse_qs(parsed.query))
                limit = int(parse_qs(parsed.query).get("limit", ["0"])[0])
                found = LIBRARY.on_this_day(service_id, day, limit)
                found["blogs"] = blogs_of_past_years(service_id, day)
                self._json(HTTPStatus.OK, found)
            elif parsed.path == "/api/library/footprint":
                params = parse_qs(parsed.query)
                self._json(
                    HTTPStatus.OK,
                    LIBRARY.footprint(
                        params.get("service", [""])[0],
                        int(params.get("group", ["0"])[0]),
                        params.get("year", [""])[0],
                    ),
                )
            elif parsed.path == "/api/library/review":
                wanted = {name: values[0] for name, values in parse_qs(parsed.query).items()}
                self._json(HTTPStatus.OK, LIBRARY.review(
                    wanted.get("service", ""), int(wanted.get("group", "0")), wanted.get("year", ""),
                ))
            elif match := LIBRARY_MEDIA.fullmatch(parsed.path):
                self._send_library_media(match, original="original" in parse_qs(parsed.query))
            elif parsed.path == "/api/organizer":
                self._json(HTTPStatus.OK, ORGANIZER.status())
            elif parsed.path == "/api/organizer/storage":
                service_id = parse_qs(parsed.query).get("service", [""])[0]
                self._json(HTTPStatus.OK, ORGANIZER.storage(service_id))
            elif parsed.path == "/api/qq":
                self._json(HTTPStatus.OK, qq_status())
            elif parsed.path == "/api/qq/plugin.zip":
                self._send_attachment(
                    saved_qq_plugin(),
                    f"{PLUGIN_NAME}.zip",
                    "application/zip",
                    1,
                )
            elif parsed.path == "/api/app/startup":
                self._json(HTTPStatus.OK, startup_status())
            elif parsed.path == "/api/app/updated":
                self._json(HTTPStatus.OK, version_news())
            elif parsed.path == "/api/old-data":
                self._json(HTTPStatus.OK, OLD_DATA.status())
            elif parsed.path == "/api/wording":
                self._json(HTTPStatus.OK, wording.BOOK.listing())
            elif parsed.path == "/api/known-as":
                self._json(HTTPStatus.OK, {"members": wording.BOOK.known_as(), "written": WRITTEN})
            elif parsed.path == "/api/photo-folder":
                measure = bool(parse_qs(parsed.query).get("measure"))
                self._json(HTTPStatus.OK, PHOTO_FOLDER.status(measure=measure))
            elif parsed.path == "/api/data-folder":
                if parse_qs(parsed.query).get("measure"):
                    MOVER.measure()
                self._json(HTTPStatus.OK, MOVER.status())
            elif parsed.path == "/api/backup":
                self._json(HTTPStatus.OK, backup.size(ROOT))
            elif parsed.path == "/api/backup/auto":
                self._json(HTTPStatus.OK, AUTO_BACKUP.status())
            elif parsed.path == "/api/backup/file":
                self._send_backup(parse_qs(parsed.query))
            elif parsed.path == "/api/app/wallpaper":
                self._json(HTTPStatus.OK, WALLPAPER.status())
            elif parsed.path == "/api/app/place":
                self._json(HTTPStatus.OK, {"place": next_place()})
            elif parsed.path == "/api/library/avatar":
                params = parse_qs(parsed.query)
                self._send_file(
                    LIBRARY.avatar(
                        params.get("service", [""])[0],
                        int(params.get("group", ["0"])[0]),
                        int(params.get("member", ["0"])[0]),
                    ),
                    max_age=3600,
                )
            elif parsed.path == "/api/watch/status":
                self._json(HTTPStatus.OK, get_background_watcher().status())
            elif parsed.path == "/api/blog/status":
                self._json(HTTPStatus.OK, blog_rss_status())
            elif parsed.path == "/api/site/articles":
                self._json(HTTPStatus.OK, site_articles(parse_qs(parsed.query)))
            elif parsed.path == "/api/site/article":
                self._json(HTTPStatus.OK, site_article(parse_qs(parsed.query).get("id", [""])[0]))
            elif parsed.path == "/api/site/overview":
                self._json(HTTPStatus.OK, site_overview(parse_qs(parsed.query).get("service", [""])[0]))
            elif parsed.path == "/api/site/schedule":
                self._json(HTTPStatus.OK, site_schedule(parse_qs(parsed.query).get("service", [""])[0]))
            elif parsed.path == "/api/site/schedule.ics":
                query = parse_qs(parsed.query)
                data = schedule_file(query.get("service", [""])[0], bool(query.get("mine")))
                self._send_attachment(data, "schedule.ics", "text/calendar; charset=utf-8", 1)
            elif parsed.path == "/api/library/everything":
                params = parse_qs(parsed.query)
                self._json(HTTPStatus.OK, everything_of(params.get("service", [""])[0], int(params.get("group", ["0"])[0])))
            elif parsed.path == "/api/site/collecting":
                self._json(HTTPStatus.OK, get_blog_manager().archive.status())
            elif parsed.path == "/api/site/picture":
                params = parse_qs(parsed.query)
                found = get_blog_manager().picture(
                    params.get("id", [""])[0], int(params.get("n", ["1"])[0]) - 1,
                    original="original" in params, reading="reading" in params,
                )
                if isinstance(found, Path):
                    self._send_file(found, max_age=3600)
                else:
                    self._send_media(*found, "private, max-age=3600")
            elif parsed.path == "/api/site/thumb":
                thumb = get_blog_manager().thumb(parse_qs(parsed.query).get("id", [""])[0])
                self._send_file(thumb, max_age=86400)
            elif parsed.path == "/api/speech":
                self._json(HTTPStatus.OK, SPEECH.status())
            elif parsed.path == "/api/blog/health":
                credentials = blog_translation_config_status()
                self._json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "defaultModel": "gpt-5.4-mini",
                        "defaultProvider": "openai",
                        "defaultFeed": feed_address(BlogSettings.load(load_local_config()).server, "", "nogizaka:blog"),
                        "providers": blog_public_providers(),
                        "hinatazaka": {"names": HINATAZAKA_NAMES, "colors": HINATAZAKA_COLORS},
                        "hasServerKey": credentials["configured"],
                        "credentials": credentials,
                    },
                )
            elif parsed.path == "/api/blog/credentials":
                self._json(HTTPStatus.OK, blog_translation_config_status())
            elif parsed.path == "/api/blog/article":
                self._json(HTTPStatus.OK, get_blog_manager().for_studio(parse_qs(parsed.query).get("id", [""])[0]))
            elif parsed.path == "/api/meets":
                self._json(HTTPStatus.OK, meets_of(parse_qs(parsed.query).get("service", [""])[0]))
            elif parsed.path == "/api/meets/picture":
                self._send_file(MEETS.picture(parse_qs(parsed.query).get("id", [""])[0]), max_age=31536000)
            elif parsed.path == "/api/library/backdrop":
                self._send_file(LIBRARY.backdrops.picture(parse_qs(parsed.query).get("id", [""])[0]), max_age=31536000)
            elif parsed.path == "/api/meets/people":
                service = get_service_profile(parse_qs(parsed.query).get("service", [""])[0]).service_id
                self._json(HTTPStatus.OK, {"people": PORTRAITS.people(service)})
            elif parsed.path == "/api/blog/portraits":
                wanted = {name: values[0] for name, values in parse_qs(parsed.query).items()}
                self._json(HTTPStatus.OK, {"found": PORTRAITS.of(
                    wanted.get("member", ""), wanted.get("published", ""), wanted.get("link", ""),
                    search="search" in wanted,
                )})
            elif parsed.path == "/api/blog/portrait":
                params = parse_qs(parsed.query)
                if "member" in params:  # the one of that day
                    portrait = PORTRAITS.face(params["member"][0], params.get("day", [""])[0])
                else:
                    portrait = PORTRAITS.file(params.get("service", [""])[0], params.get("id", [""])[0])
                if not portrait:
                    raise DownloadError("这张公式照现在取不到，请检查网络后再试")
                self._send_file(portrait, max_age=86400)
            elif parsed.path == "/api/blog/proxy-image":
                params = parse_qs(parsed.query)
                self._proxy_blog_image(params.get("url", [""])[0])
            elif parsed.path == "/api/blog/manual-download":
                self._handle_blog_manual_download(parsed)
            elif parsed.path in {"/blog-studio", "/blog-studio/"}:
                self._send_file(RESOURCE_ROOT / "blog-studio" / "index.html")
            elif parsed.path.startswith("/blog-archive/"):
                relative = parsed.path.removeprefix("/blog-archive/")
                self._send_file(safe_archive_path("blog/" + relative))
            elif parsed.path == "/api/token-maintenance/status":
                self._json(HTTPStatus.OK, token_maintenance_status())
            elif parsed.path == "/api/watch/failures":
                params = parse_qs(parsed.query)
                try:
                    limit = int(params.get("limit", ["100"])[0])
                except ValueError as exc:
                    raise DownloadError("limit 必须是整数") from exc
                self._json(HTTPStatus.OK, get_background_watcher().list_failures(limit))
            elif parsed.path == "/api/telegram/config":
                self._json(HTTPStatus.OK, telegram_config_status())
            elif parsed.path == "/api/telegram/routing":
                self._json(HTTPStatus.OK, telegram_routing_status())
            elif parsed.path == "/api/telegram/template":
                self._json(HTTPStatus.OK, telegram_template_status())
            elif parsed.path == "/api/telegram/console":
                self._json(HTTPStatus.OK, telegram_console_status())
            elif parsed.path == "/api/reports/daily/status":
                self._json(
                    HTTPStatus.OK,
                    get_background_watcher().daily_report_status(),
                )
            elif parsed.path == "/api/telegram/deliveries":
                params = parse_qs(parsed.query)
                try:
                    limit = int(params.get("limit", ["100"])[0])
                except ValueError as exc:
                    raise DownloadError("limit 必须是整数") from exc
                self._json(HTTPStatus.OK, telegram_delivery_records(limit))
            elif parsed.path == "/api/groups":
                token, service_id, groups = SESSION.snapshot()
                if not token:
                    self._error(HTTPStatus.UNAUTHORIZED, "请先连接 Message 账号")
                    return
                self._json(
                    HTTPStatus.OK,
                    {
                        "service_id": service_id,
                        "groups": [public_group(group) for group in visible_groups(groups)],
                    },
                )
            elif parsed.path == "/api/media":
                params = parse_qs(parsed.query)
                url = params.get("url", [""])[0]
                self._proxy_media(url)
            elif parsed.path.startswith("/qq-file/") and parsed.path in OFFERED:
                self._send_file(OFFERED[parsed.path])
            elif parsed.path.startswith("/archive/"):
                self._send_file(safe_archive_path(parsed.path.removeprefix("/archive/")))
            else:
                self._send_page(static_file_path(parsed.path))
        except (FileNotFoundError, ValueError):
            self._error(HTTPStatus.NOT_FOUND, "文件不存在")
        except (DownloadError, TokenMaintenanceError, BlogRssError) as exc:
            self._error(HTTPStatus.BAD_REQUEST, str(exc))

    def _post(self) -> None:
        if not self._host_allowed():
            self._error(HTTPStatus.FORBIDDEN, "只允许从本机访问")
            return
        if not self._origin_allowed():
            self._error(HTTPStatus.FORBIDDEN, "不允许其他网站调用本机接口")
            return
        parsed = urlparse(self.path)
        if parsed.path.startswith(DOOR):
            try:
                self._at_the_door(parsed.path.removeprefix(DOOR), self._read_json())
            except (DownloadError, OSError, ValueError) as exc:
                self._error(HTTPStatus.BAD_REQUEST, str(exc))
            return
        if not self._may_enter():
            return
        if parsed.path == "/api/backup/restore":
            try:
                self._json(HTTPStatus.OK, self._receive_backup())
            except (DownloadError, OSError, ValueError) as exc:
                self._error(HTTPStatus.BAD_REQUEST, str(exc))
            return
        if parsed.path == "/api/pack/picture":
            try:
                self._receive_pack_picture(parse_qs(parsed.query))
                self._json(HTTPStatus.OK, {"ok": True})
            except (DownloadError, OSError, ValueError) as exc:
                self._error(HTTPStatus.BAD_REQUEST, str(exc))
            return
        if parsed.path == "/api/library/listen":
            try:
                self._json(HTTPStatus.OK, {"spoken": self._receive_sound(parsed)})
            except (DownloadError, OSError, ValueError) as exc:
                self._error(HTTPStatus.BAD_REQUEST, str(exc))
            return
        if parsed.path == "/api/blog/manual-upload":
            try:
                self._handle_blog_manual_upload(parsed)
            except (DownloadError, OSError, ValueError) as exc:
                self._error(HTTPStatus.BAD_REQUEST, str(exc))
            return
        try:
            body = self._read_json()
            if parsed.path == "/api/connect":
                service_id = str(body.get("service_id", "nogizaka"))
                groups = connect_token(str(body.get("token", "")), service_id)
                self._json(
                    HTTPStatus.OK,
                    {
                        "service_id": get_service_profile(service_id).service_id,
                        "groups": [public_group(group) for group in groups],
                    },
                )
            elif parsed.path == "/api/session/select":
                self._json(HTTPStatus.OK, select_session(str(body.get("service_id", ""))))
            elif parsed.path == "/api/pack":
                self._json(HTTPStatus.OK, change_pack(body))
            elif parsed.path == "/api/library/read":
                LIBRARY.mark_read(
                    str(body.get("service_id", "")), int(body.get("group_id", 0)),
                    everything=body.get("everything") is True,
                )
                self._json(HTTPStatus.OK, {"ok": True})
            elif parsed.path == "/api/library/later":
                LIBRARY.set_later(
                    str(body.get("service_id", "")), int(body.get("group_id", 0)),
                    int(body.get("message_id", 0)), body.get("later") is True,
                )
                self._json(HTTPStatus.OK, {"ok": True})
            elif parsed.path == "/api/library/backdrop":
                service = get_service_profile(str(body.get("service_id", "")))
                LIBRARY.backdrops.choose(
                    f"{service.service_id}:{int(body.get('group_id', 0))}", body,
                    everybody=body.get("everybody") is True,
                )
                self._json(HTTPStatus.OK, {"ok": True})
            elif parsed.path == "/api/letter/translate":
                self._json(HTTPStatus.OK, translate_letter(body))
            elif parsed.path == "/api/library/translate":
                translation = translate_library_message(
                    str(body.get("service_id", "")),
                    int(body.get("group_id", 0)),
                    int(body.get("message_id", 0)),
                )
                self._json(HTTPStatus.OK, {"translation_zh": translation})
            elif parsed.path == "/api/library/translate-many":
                self._json(HTTPStatus.OK, translate_library_messages(body))
            elif parsed.path == "/api/library/translation":
                self._json(HTTPStatus.OK, {"translation_zh": correct_translation(body)})
            elif parsed.path == "/api/wording":
                self._json(HTTPStatus.OK, wording.BOOK.change(body))
            elif parsed.path == "/api/wording/online":
                self._json(HTTPStatus.OK, change_online_words(body))
            elif parsed.path == "/api/library/subtitles":
                lines = change_subtitles(
                    str(body.get("service_id", "")), int(body.get("group_id", 0)),
                    int(body.get("message_id", 0)), str(body.get("action", "")),
                )
                self._json(HTTPStatus.OK, {"spoken": lines})
            elif parsed.path == "/api/speech":
                self._json(HTTPStatus.OK, change_speech_kit(str(body.get("action", ""))))
            elif parsed.path == "/api/library/look-up":
                self._json(
                    HTTPStatus.OK,
                    ORGANIZER.look_up(
                        str(body.get("service_id", "")),
                        str(body.get("day", "")),
                        int(body.get("group_id") or 0),
                    ),
                )
            elif parsed.path == "/api/organizer":
                if isinstance(body.get("enabled"), bool):
                    ORGANIZER.set_enabled(body["enabled"])
                if body.get("cancel") is True:
                    ORGANIZER.cancel()
                self._json(HTTPStatus.OK, ORGANIZER.status())
            elif parsed.path == "/api/organizer/media/plan":
                self._json(HTTPStatus.OK, ORGANIZER.media_plan(media_order(body)))
            elif parsed.path == "/api/organizer/media":
                self._json(HTTPStatus.ACCEPTED, ORGANIZER.order_media(media_order(body)))
            elif parsed.path == "/api/organizer/clear":
                freed = ORGANIZER.clear_small(
                    str(body.get("service_id", "")), int(body.get("group_id") or 0)
                )
                self._json(HTTPStatus.OK, {"freed": freed})
            elif parsed.path == "/api/library/history":
                self._json(HTTPStatus.ACCEPTED, ORGANIZER.order_history(media_order(body)))
            elif parsed.path == "/api/library/notifications":
                if isinstance(body.get("enabled"), bool):
                    LIBRARY.reader.set_notifications(body["enabled"])
                if isinstance(body.get("quiet_hours"), dict):
                    LIBRARY.reader.set_quiet_hours(body["quiet_hours"])
                self._json(
                    HTTPStatus.OK,
                    {
                        "notifications": LIBRARY.reader.notifications,
                        "quiet_hours": LIBRARY.reader.quiet_hours,
                    },
                )
            elif parsed.path == "/api/library/member":
                service = get_service_profile(str(body.get("service_id", "")))
                key = f"{service.service_id}:{int(body.get('group_id', 0))}"
                for name in ("pinned", "muted"):
                    if isinstance(body.get(name), bool):
                        LIBRARY.reader.flag(name, key, body[name])
                if isinstance(body.get("since"), str):
                    LIBRARY.reader.set_beginning(key, body["since"])
                self._json(HTTPStatus.OK, {"ok": True})
            elif parsed.path == "/api/library/favorite":
                self._json(HTTPStatus.OK, set_library_favorite(body))
            elif parsed.path == "/api/watch/receive":
                self._json(HTTPStatus.OK, set_message_receiving(body.get("enabled") is True))
            elif parsed.path == "/api/watch/start":
                watcher = get_background_watcher()
                watcher.start()
                self._json(HTTPStatus.OK, watcher.status())
            elif parsed.path == "/api/watch/run-once":
                watcher = get_background_watcher()
                if watcher.thread and watcher.thread.is_alive():
                    watcher.trigger()
                else:
                    watcher.start()
                self._json(HTTPStatus.OK, watcher.status())
            elif parsed.path == "/api/site/settings":
                self._json(HTTPStatus.OK, save_site_settings(body))
            elif parsed.path == "/api/site/try-server":
                self._json(HTTPStatus.OK, try_rss_server(body))
            elif parsed.path == "/api/site/change":
                self._json(HTTPStatus.OK, change_article(body))
            elif parsed.path == "/api/site/older":
                self._json(HTTPStatus.OK, older_articles(body))
            elif parsed.path == "/api/site/translate":
                entry_id = str(body.get("id") or "")
                get_blog_manager().translate(entry_id, again=body.get("again") is True)
                self._json(HTTPStatus.OK, site_article(entry_id))
            elif parsed.path == "/api/blog/portraits/trace":
                self._json(HTTPStatus.OK, {"trace": PORTRAITS.trace(str(body.get("member") or ""))})
            elif parsed.path == "/api/library/everything":
                self._json(HTTPStatus.ACCEPTED, collect_everything(body))
            elif parsed.path == "/api/site/farewell":
                hides = str(body.get("hides") or "")
                if not hides.startswith(("farewell-hidden:", "subscription-hidden:")):
                    raise DownloadError("没有这条提醒")
                LIBRARY.reader.first(hides)
                self._json(HTTPStatus.OK, {"ok": True})
            elif parsed.path == "/api/site/collect":
                archive = get_blog_manager().archive
                if body.get("stop"):
                    self._json(HTTPStatus.OK, archive.cancel())
                    return
                service = service_of(site_source(f"{body.get('service')}:blog"))
                names = [str(name) for name in body.get("names") or []]
                self._json(HTTPStatus.OK, archive.order(service, names, str(body.get("pictures") or "")))
            elif parsed.path == "/api/site/read-all":
                get_blog_manager().store.mark_read(source=site_source(str(body.get("source") or "")))
                self._json(HTTPStatus.OK, {"ok": True})
            elif parsed.path == "/api/meets/signups":
                LIBRARY.reader.flag("muted", "signups", body.get("tell") is not True)
                self._json(HTTPStatus.OK, {"ok": True})
            elif parsed.path in {f"/api/meets/{action}" for action in ("save", "remove", "split", "translate", "prepare", "picture")}:
                self._json(HTTPStatus.OK, change_meet(parsed.path.rpartition("/")[2], body))
            elif parsed.path == "/api/site/reminder":
                self._json(HTTPStatus.OK, change_reminder(body))
            elif parsed.path == "/api/blog/start":
                self._json(HTTPStatus.OK, set_blog_rss_enabled(True))
            elif parsed.path == "/api/blog/stop":
                self._json(HTTPStatus.OK, set_blog_rss_enabled(False))
            elif parsed.path == "/api/blog/run-once":
                manager = get_blog_manager()
                manager.start()
                manager.trigger()
                self._json(HTTPStatus.ACCEPTED, manager.status())
            elif parsed.path == "/api/blog/credentials":
                self._json(
                    HTTPStatus.OK,
                    save_blog_translation_config(
                        provider=str(body.get("provider", "")),
                        api_key=str(body.get("api_key", "")),
                        model=str(body.get("model", "")),
                    ),
                )
            elif parsed.path == "/api/blog/credentials/delete":
                self._json(HTTPStatus.OK, delete_blog_translation_config())
            elif parsed.path == "/api/blog/manual-send":
                self._json(HTTPStatus.OK, send_manual_blog_entry(body))
            elif parsed.path == "/api/blog/retry":
                entry_id = str(body.get("entry_id", "")).strip()
                if not entry_id:
                    raise DownloadError("Blog 记录 ID 不能为空")
                self._json(
                    HTTPStatus.OK,
                    get_blog_manager().retry(
                        entry_id,
                        force_uncertain=body.get("force_uncertain") is True,
                    ),
                )
            elif parsed.path == "/api/blog/fetch-rss":
                try:
                    limit = int(body.get("limit", 3))
                except (TypeError, ValueError) as exc:
                    raise DownloadError("Blog RSS limit 必须是整数") from exc
                try:
                    url = str(body.get("url", "")).strip()
                    own = BlogSettings.load(load_local_config())
                    if own.server_key and "?" not in url and url.startswith(f"{own.server.rstrip('/')}/"):
                        url += f"?{urlencode({'key': own.server_key})}"
                    feed = fetch_blog_feed(url, max(1, min(limit, 30)), own_server=True)
                    feed["entries"] = [entry | {"rows": article_rows(entry)} for entry in feed["entries"]]
                    self._json(HTTPStatus.OK, feed)
                except BlogRssError as exc:
                    raise DownloadError(str(exc)) from exc
            elif parsed.path == "/api/blog/translate":
                entries = body.get("entries", [])
                if not isinstance(entries, list) or not entries:
                    raise DownloadError("没有可翻译的博客条目")
                provider = str(body.get("provider") or self.headers.get("X-AI-Provider", "openai"))
                api_key = str(
                    self.headers.get("X-Provider-Api-Key", "")
                    or self.headers.get("X-OpenAI-Api-Key", "")
                )
                settings = manual_blog_translation_settings(
                    provider,
                    api_key,
                    str(body.get("model", "")),
                )
                entries = [entry for entry in entries if isinstance(entry, dict)]
                try:
                    posts = BlogTranslator(settings).translate_entries(
                        entries,
                        str(body.get("targetLanguage", "简体中文")),
                        str(body.get("toneStyle", "自然、亲切、忠实")),
                    )
                except BlogRssError as exc:
                    raise DownloadError(str(exc)) from exc
                known = {str(entry.get("id")): entry for entry in entries}
                posts = [post | {"rows": article_rows(known.get(str(post.get("id"))) or {}, post)} for post in posts]
                self._json(
                    HTTPStatus.OK,
                    {"provider": settings.provider, "model": settings.model, "posts": posts},
                )
            elif parsed.path == "/api/watch/translation":
                self._json(HTTPStatus.OK, change_translation(body))
            elif parsed.path == "/api/token-maintenance/config":
                self._json(
                    HTTPStatus.OK,
                    save_token_maintenance_config(
                        enabled=body.get("enabled") is True,
                        refresh_before_minutes=body.get("refresh_before_minutes", 15),
                        services=body.get("services", {}),
                    ),
                )
            elif parsed.path == "/api/token-maintenance/refresh":
                self._json(
                    HTTPStatus.ACCEPTED,
                    request_token_maintenance(
                        str(body.get("service_id", "")), visible_login=False
                    ),
                )
            elif parsed.path == "/api/screen":
                self._json(HTTPStatus.OK, use_screen(body))
            elif parsed.path == "/api/token-maintenance/login":
                prepare_screen(body)
                self._json(
                    HTTPStatus.ACCEPTED,
                    request_token_maintenance(
                        str(body.get("service_id", "")), visible_login=True
                    ),
                )
            elif parsed.path == "/api/message-site":
                prepare_screen(body)
                self._json(HTTPStatus.ACCEPTED, open_message_site(
                    str(body.get("service_id", "")), str(body.get("page") or ""), int(body.get("group_id") or 0)
                ))
            elif parsed.path == "/api/telegram/routing":
                result = save_telegram_routing(
                    content_targets=body.get("content_targets", []),
                    notification_targets=body.get("notification_targets", []),
                    token_expiry_warning_targets=body.get(
                        "token_expiry_warning_targets",
                        body.get("notification_targets", []),
                    ),
                    report_targets=body.get(
                        "report_targets", body.get("notification_targets", [])
                    ),
                    protect_content=bool(body.get("protect_content", True)),
                    report_enabled=bool(body.get("report_enabled", True)),
                )
                self._json(HTTPStatus.OK, result)
            elif parsed.path == "/api/telegram/template":
                self._json(
                    HTTPStatus.OK,
                    save_telegram_template(body.get("settings", body)),
                )
            elif parsed.path == "/api/telegram/template/preview":
                self._json(
                    HTTPStatus.OK,
                    telegram_template_preview(
                        body.get("settings", {}),
                        str(body.get("preview_type", "text")),
                    ),
                )
            elif parsed.path == "/api/telegram/template/test":
                self._json(
                    HTTPStatus.OK,
                    send_telegram_template_test(
                        body.get("settings", {}),
                        str(body.get("preview_type", "text")),
                    ),
                )
            elif parsed.path == "/api/telegram/console/config":
                self._json(
                    HTTPStatus.OK,
                    save_telegram_console_bot(
                        str(body.get("bot_token", "")),
                        clear=body.get("clear") is True,
                    ),
                )
            elif parsed.path == "/api/reports/daily/send-due":
                self._json(
                    HTTPStatus.OK,
                    get_background_watcher().send_due_daily_report(),
                )
            elif parsed.path == "/api/watch/enable-auto-subscribed":
                result = enable_auto_subscribed_watch(
                    provider=str(body.get("provider", "")),
                    api_key=str(body.get("api_key", "")),
                    model=str(body.get("model", "")),
                    bot_token=str(body.get("bot_token", "")),
                    chat_ids=body.get("chat_ids", body.get("chat_id", "")),
                    protect_content=bool(body.get("protect_content", True)),
                )
                self._json(HTTPStatus.OK, result)
            elif parsed.path == "/api/watch/stop":
                watcher = get_background_watcher()
                watcher.stop()
                self._json(HTTPStatus.OK, watcher.status())
            elif parsed.path == "/api/watch/failures/retry":
                failure_id = int(body.get("id", 0))
                if failure_id <= 0:
                    raise DownloadError("失败记录 ID 无效")
                watcher = get_background_watcher()
                record = watcher.failures.get(failure_id)
                if record is None:
                    raise DownloadError("找不到这条失败记录")
                force = body.get("force") is True
                if str(record.get("status", "")) == "uncertain" and not force:
                    raise DownloadError(
                        "该记录的远端接收状态不确定；确认可能重复后才能强制重试"
                    )
                cleared = prepare_uncertain_failure_retry(watcher, failure_id) if force else 0
                result = watcher.retry_failure(failure_id)
                result["uncertain_records_cleared"] = cleared
                self._json(
                    HTTPStatus.OK,
                    result,
                )
            elif parsed.path == "/api/watch/failures/dismiss":
                failure_id = int(body.get("id", 0))
                if failure_id <= 0:
                    raise DownloadError("失败记录 ID 无效")
                watcher = get_background_watcher()
                suppressed = suppress_uncertain_failure_delivery(watcher, failure_id)
                result = watcher.dismiss_failure(failure_id)
                result["telegram_targets_suppressed"] = suppressed
                self._json(
                    HTTPStatus.OK,
                    result,
                )
            elif parsed.path == "/api/telegram/deliveries/forget":
                self._json(
                    HTTPStatus.OK,
                    forget_telegram_delivery(
                        service_id=str(body.get("service_id", "")),
                        group_id=int(body.get("group_id", 0)),
                        message_id=int(body.get("message_id", 0)),
                        chat_id=str(body.get("chat_id", "")),
                    ),
                )
            elif parsed.path == "/api/telegram/deliveries/assume":
                self._json(
                    HTTPStatus.OK,
                    assume_telegram_delivery(
                        service_id=str(body.get("service_id", "")),
                        group_id=int(body.get("group_id", 0)),
                        message_id=int(body.get("message_id", 0)),
                        chat_id=str(body.get("chat_id", "")),
                    ),
                )
            elif parsed.path == "/api/telegram/test":
                result = test_telegram_bot(
                    str(body.get("bot_token", "")),
                    body.get("chat_ids", body.get("chat_id", "")),
                )
                self._json(HTTPStatus.OK, result)
            elif parsed.path == "/api/telegram/connect":
                self._json(HTTPStatus.OK, connect_telegram(body))
            elif parsed.path == "/api/telegram/settings":
                self._json(HTTPStatus.OK, change_telegram(body))
            elif parsed.path == "/api/telegram/chats":
                chats = list_telegram_chats(str(body.get("bot_token", "")))
                self._json(HTTPStatus.OK, {"chats": chats})
            elif parsed.path == "/api/telegram/sync":
                token, service_id, groups = SESSION.snapshot()
                if not token:
                    self._error(HTTPStatus.UNAUTHORIZED, "请先连接 Message 账号")
                    return
                group_id = int(body.get("group_id", 0))
                group = next(
                    (item for item in visible_groups(groups) if item.get("id") == group_id),
                    None,
                )
                if group is None:
                    raise DownloadError("找不到这个成员分组")
                messages = body.get("messages", [])
                if not isinstance(messages, list):
                    raise DownloadError("Telegram 消息必须是数组")
                result = sync_telegram_messages(
                    bot_token=str(body.get("bot_token", "")),
                    chat_id=body.get("chat_ids", body.get("chat_id", "")),
                    group_id=group_id,
                    member_name=str(group.get("name", "")),
                    messages=messages,
                    protect_content=bool(
                        body.get(
                            "protect_content",
                            local_telegram_config().get("protect_content", True),
                        )
                    ),
                    service_id=service_id,
                )
                self._json(HTTPStatus.OK, result)
            elif parsed.path == "/api/qq":
                self._json(HTTPStatus.OK, change_qq_settings(body))
            elif parsed.path == "/api/qq/plugin/next":
                self._send_qq_job(body)
            elif parsed.path.startswith("/api/qq/plugin/"):
                action = parsed.path.removeprefix("/api/qq/plugin/")
                self._json(HTTPStatus.OK, handle_qq_plugin(action, body))
            elif parsed.path == "/api/app/updated":
                self._json(HTTPStatus.OK, version_news(seen=True))
            elif parsed.path == "/api/app/startup":
                autostart.set_enabled(body.get("enabled") is True)
                self._json(HTTPStatus.OK, startup_status())
            elif parsed.path == "/api/app/wallpaper":
                if body.get("restore") is True:
                    self._json(HTTPStatus.OK, WALLPAPER.restore())
                else:
                    data = drawn_picture(body["picture"]) if body.get("picture") else photo_for_wallpaper(body)
                    self._json(HTTPStatus.OK, WALLPAPER.show(data))
            elif parsed.path == "/api/app/copy":
                name = CLIPBOARD.copy(chosen_media(body), str(body.get("name") or ""))
                self._json(HTTPStatus.OK, {"name": name})
            elif parsed.path == "/api/old-data/search":
                if folder := str(body.get("folder") or ""):
                    OLD_DATA.choose(Path(folder))
                else:
                    OLD_DATA.search(thorough=True)
                self._json(HTTPStatus.OK, OLD_DATA.status())
            elif parsed.path == "/api/photo-folder":
                self._json(HTTPStatus.OK, PHOTO_FOLDER.change(body))
            elif parsed.path == "/api/backup/auto":
                self._json(HTTPStatus.OK, AUTO_BACKUP.change(body))
            elif parsed.path == "/api/backup/auto/look":
                self._json(HTTPStatus.OK, AUTO_BACKUP.consider(str(body.get("folder") or "")))
            elif parsed.path == "/api/backup/look":
                self._json(HTTPStatus.OK, AUTO_BACKUP.look_at(str(body.get("folder") or "")))
            elif parsed.path == "/api/backup/restore-folder":
                self._json(HTTPStatus.OK, restore_auto_backup(str(body.get("folder") or "")))
            elif parsed.path.startswith("/api/data-folder/"):
                action = parsed.path.removeprefix("/api/data-folder/")
                self._json(HTTPStatus.OK, change_data_folder(action, str(body.get("folder") or "")))
            elif parsed.path == "/api/old-data/bring":
                if MOVER.is_busy:
                    raise DownloadError("正在搬到新的保存位置，等它做完再带过来")
                get_blog_manager()  # makes sure that its tables exist
                OLD_DATA.bring([str(place) for place in body.get("places") or []])
                self._json(HTTPStatus.OK, OLD_DATA.status())
            elif parsed.path == "/api/old-data/leave":
                OLD_DATA.leave()
                self._json(HTTPStatus.OK, OLD_DATA.status())
            elif parsed.path == "/api/app/show":
                if SHOW_WINDOW is None:
                    self._error(HTTPStatus.CONFLICT, "当前没有桌面窗口")
                    return
                SHOW_WINDOW()
                self._json(HTTPStatus.OK, {"shown": True})
            elif parsed.path == "/api/media-bundle":
                token, service_id, groups = SESSION.snapshot()
                if not token:
                    self._error(HTTPStatus.UNAUTHORIZED, "请先连接 Message 账号")
                    return
                group_id = int(body.get("group_id", 0))
                group = next(
                    (item for item in visible_groups(groups) if item.get("id") == group_id),
                    None,
                )
                if group is None:
                    raise DownloadError("找不到这个成员分组")
                message_ids = body.get("message_ids", [])
                if not isinstance(message_ids, list):
                    raise DownloadError("媒体消息 ID 必须是数组")
                data, file_count = build_media_bundle(
                    group_id,
                    message_ids,
                    service_id,
                )
                self._send_attachment(
                    data,
                    f"{service_id}-group-{group_id}-media.zip",
                    "application/zip",
                    file_count,
                )
            elif parsed.path == "/api/messages":
                token, service_id, groups = SESSION.snapshot()
                if not token:
                    self._error(HTTPStatus.UNAUTHORIZED, "请先连接 Message 账号")
                    return
                group_id = int(body.get("group_id", 0))
                group = next(
                    (item for item in visible_groups(groups) if item.get("id") == group_id),
                    None,
                )
                if group is None:
                    raise DownloadError("找不到这个成员分组")
                updated_from = str(body.get("updated_from", "")).strip()
                if not updated_from:
                    raise DownloadError("请选择抓取起始时间")
                until = str(body.get("until", "")).strip() or None
                max_messages = int(body.get("max_messages", 10))
                if not 1 <= max_messages <= MAX_IMPORT_MESSAGES:
                    raise DownloadError(
                        f"最大消息数必须在 1 到 {MAX_IMPORT_MESSAGES} 之间"
                    )
                result = fetch_messages(
                    token=token,
                    group=group,
                    updated_from=updated_from,
                    until=until,
                    max_messages=max_messages,
                    archive_media=bool(body.get("archive_media", True)),
                    service_id=service_id,
                )
                self._json(HTTPStatus.OK, result)
            else:
                self._error(HTTPStatus.NOT_FOUND, "接口不存在")
        except (
            DownloadError,
            TokenMaintenanceError,
            BlogRssError,
            ValueError,
            OSError,
            json.JSONDecodeError,
        ) as exc:
            self._error(HTTPStatus.BAD_REQUEST, str(exc))
        except HTTPError as exc:
            self._error(exc.code, f"上游请求失败：HTTP {exc.code}")
        except URLError as exc:
            self._error(HTTPStatus.BAD_GATEWAY, f"无法连接 Message API：{exc.reason}")

    def _send_file(self, path: Path, *, max_age: int = 0) -> None:
        if not path.is_file():
            raise FileNotFoundError(path)
        content_type = (
            PAGE_CONTENT_TYPES.get(path.suffix.lower())
            or mimetypes.guess_type(path.name)[0]
            or "application/octet-stream"
        )
        if content_type.startswith("text/") or content_type == "application/json":
            content_type += "; charset=utf-8"
        size = path.stat().st_size
        start, end = 0, size - 1
        # Players ask for parts of a video to jump to a position in it.
        requested = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "").strip())
        partial = bool(size and requested and (requested[1] or requested[2]))
        if partial:
            if requested[1]:
                start = int(requested[1])
                end = min(int(requested[2]), end) if requested[2] else end
            else:
                start = max(0, size - int(requested[2]))
            if start > end:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        self.send_response(HTTPStatus.PARTIAL_CONTENT if partial else HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if path.suffix.lower() in {".ttf", ".otf", ".ttc", ".woff", ".woff2"}:
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        elif max_age:
            self.send_header("Cache-Control", f"private, max-age={max_age}")
        else:
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        remaining = end - start + 1
        with path.open("rb") as handle:
            handle.seek(start)
            while remaining:
                chunk = handle.read(min(remaining, 256 * 1024))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except ConnectionError:
                    # A player stops reading as soon as it has enough.
                    self.close_connection = True
                    return
                remaining -= len(chunk)

    def _receive_sound(self, parsed: Any) -> list[dict[str, Any]]:
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= LONGEST:
            self.close_connection = True
            raise DownloadError("太长了，最多听写 20 分钟")
        sound = self.rfile.read(length)
        wanted = {name: values[0] for name, values in parse_qs(parsed.query).items()}
        return listen_to_message(
            wanted.get("service", ""), int(wanted.get("group", "0")), int(wanted.get("message", "0")), sound
        )

    def _handle_blog_manual_upload(self, parsed: Any) -> None:
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "image/png":
            raise DownloadError("Blog 手动上传只接受 PNG 图片")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise DownloadError("Blog PNG 请求长度无效") from exc
        if not 1 <= length <= MAX_MANUAL_BLOG_PNG_BYTES:
            raise DownloadError("Blog PNG 为空或超过 45 MB 限制")
        params = parse_qs(parsed.query)
        batch_id = validate_manual_blog_batch_id(params.get("batch_id", [""])[0])
        try:
            index = int(params.get("index", ["0"])[0])
            total = int(params.get("total", ["0"])[0])
        except (TypeError, ValueError) as exc:
            raise DownloadError("Blog PNG 页码无效") from exc
        if not 1 <= total <= MAX_MANUAL_BLOG_PAGES or not 1 <= index <= total:
            raise DownloadError("Blog PNG 页码超出允许范围")
        payload = self.rfile.read(length)
        if len(payload) != length or not payload.startswith(b"\x89PNG\r\n\x1a\n"):
            raise DownloadError("Blog PNG 文件无效或上传不完整")
        cleanup_manual_blog_uploads()
        batch = manual_blog_upload_root() / batch_id
        batch.mkdir(parents=True, exist_ok=True)
        destination = batch / f"page-{index:03d}.png"
        temporary = destination.with_suffix(".png.tmp")
        temporary.write_bytes(payload)
        temporary.replace(destination)
        self._json(
            HTTPStatus.OK,
            {
                "uploaded": True,
                "batch_id": batch_id,
                "index": index,
                "total": total,
                "bytes": length,
            },
        )

    def _handle_blog_manual_download(self, parsed: Any) -> None:
        params = parse_qs(parsed.query)
        batch_id = validate_manual_blog_batch_id(params.get("batch_id", [""])[0])
        try:
            index = int(params.get("index", ["0"])[0])
        except (TypeError, ValueError) as exc:
            raise DownloadError("Blog PNG 页码无效") from exc
        if not 1 <= index <= MAX_MANUAL_BLOG_PAGES:
            raise DownloadError("Blog PNG 页码超出允许范围")
        page = manual_blog_upload_root() / batch_id / f"page-{index:03d}.png"
        if not page.is_file():
            raise DownloadError("Blog PNG 下载文件不存在，请重新生成")
        data = page.read_bytes()
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise DownloadError("Blog PNG 下载文件无效")

        raw_filename = str(params.get("filename", ["nogizaka-blog.png"])[0]).strip()
        safe_stem = re.sub(
            r'[\x00-\x1f\x7f"\\/:*?<>|]+',
            "",
            Path(raw_filename).stem,
        ).strip(" .")[:120]
        filename = f"{safe_stem or 'nogizaka-blog'}.png"
        encoded_filename = quote(filename, safe="")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(data)))
        self.send_header(
            "Content-Disposition",
            f"attachment; filename=\"nogizaka-blog.png\"; filename*=UTF-8''{encoded_filename}",
        )
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _still_connected(self) -> bool:
        """Whether the other side is still waiting for the answer."""
        try:
            if not select.select([self.connection], [], [], 0)[0]:
                return True
            return bool(self.connection.recv(1, socket.MSG_PEEK))
        except OSError:
            return False

    def _send_qq_job(self, body: dict[str, Any]) -> None:
        job = next_qq_job(body, self._still_connected)
        try:
            self._json(HTTPStatus.OK, {"job": for_qq_plugin(job) if job else None})
        except OSError:
            if job:
                QQ_BOT.give_back(job["id"])
            raise

    def _send_attachment(
        self,
        data: bytes,
        filename: str,
        content_type: str,
        file_count: int,
    ) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("X-Media-File-Count", str(file_count))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_backup(self, params: dict[str, list[str]]) -> None:
        path = ROOT / "state" / "backup.tmp"
        with BACKUP_LOCK:
            try:
                backup.write(
                    ROOT, path, originals="originals" in params, version=APP_VERSION,
                    nickname=params.get("nickname", [""])[0],
                )
                name = f"sakamichimsg-backup-{datetime.now():%Y%m%d}.zip"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Length", str(path.stat().st_size))
                self.send_header("Content-Disposition", f'attachment; filename="{name}"')
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                with path.open("rb") as source:
                    shutil.copyfileobj(source, self.wfile, 1 << 20)
            finally:
                path.unlink(missing_ok=True)

    def _receive_pack_picture(self, params: dict[str, list[str]]) -> None:
        """One drawn day, or a part of it if there was a lot to say."""
        def value(name: str) -> str:
            return params.get(name, [""])[0]

        suffix = PACK_PICTURES.get(self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower())
        length = int(self.headers.get("Content-Length") or 0)
        if not suffix or not 0 < length <= MAX_PACK_PICTURE or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value("day")):
            raise DownloadError("图片无效")
        data = self.rfile.read(length)
        if len(data) != length:
            raise DownloadError("图片没有完整传来")
        PACKS.add_page(
            value("id"), member=value("member"), day=value("day"), part=int(value("part") or 1),
            parts=int(value("parts") or 1), suffix=suffix, data=data,
        )

    def _send_pack(self, number: str, *, asks: bool) -> None:
        """If the user is still asked where to put it, the page tells when it is there."""
        path, name = PACKS.file(number)
        with path.open("rb") as source:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(path.stat().st_size))
            self.send_header("Content-Disposition", f"attachment; filename=\"sakamichimsg.zip\"; filename*=UTF-8''{quote(name)}")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            shutil.copyfileobj(source, self.wfile, 1 << 20)
        if not asks:
            PACKS.was_saved(number)

    def _receive_backup(self) -> dict[str, Any]:
        remaining = int(self.headers.get("Content-Length") or 0)
        if remaining <= 0:
            raise DownloadError("没有收到备份文件")
        path = ROOT / "state" / "restore.tmp"
        path.parent.mkdir(parents=True, exist_ok=True)
        with BACKUP_LOCK:
            try:
                with path.open("wb") as target:
                    while remaining:
                        part = self.rfile.read(min(remaining, 1 << 20))
                        if not part:
                            raise DownloadError("备份文件没有完整传来")
                        target.write(part)
                        remaining -= len(part)
                return restore_backup(path)
            finally:
                path.unlink(missing_ok=True)

    def _proxy_media(self, url: str) -> None:
        self._send_media(*fetch_message_media(url), "private, max-age=300")

    def _send_library_media(self, match: re.Match[str], *, original: bool) -> None:
        found = ORGANIZER.media(
            match["service"], int(match["group"]), int(match["id"]), match["key"], original=original
        )
        if isinstance(found, Path):
            self._send_file(found)
        else:
            # Not for the cache of the web view, which would fill the disk unasked.
            self._send_media(*found, "no-store")

    def _send_media(self, data: bytes, content_type: str, caching: str) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", caching)
        self.end_headers()
        self.wfile.write(data)

    def _proxy_blog_image(self, url: str) -> None:
        try:
            data, content_type = fetch_blog_remote_image(url)
        except BlogRssError as exc:
            raise DownloadError(str(exc)) from exc
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=86400")
        self.end_headers()
        self.wfile.write(data)


class LocalHttpServer(ThreadingHTTPServer):
    # On Windows this option would let a second copy share the port unnoticed.
    allow_reuse_address = os.name != "nt"

    def handle_error(self, request: Any, client_address: Any) -> None:
        # A window that is closed does not wait for its last answers.
        if not isinstance(sys.exception(), ConnectionError):
            super().handle_error(request, client_address)


class ServiceStartError(RuntimeError):
    pass


class LocalService:
    """The local HTTP service together with every background worker."""

    def __init__(self, host: str = "127.0.0.1", port: int = DEFAULT_PORT) -> None:
        self.host = host
        self.port = port
        self.url = f"http://{host}:{port}/"
        self.httpd: LocalHttpServer | None = None
        self.thread: threading.Thread | None = None

    def start(self, *, watch: bool) -> None:
        try:
            migrate_translation_secrets()
        except (DownloadError, OSError, ValueError) as exc:
            raise ServiceStartError(f"无法读取 {LOCAL_CONFIG_PATH}：{exc}") from exc
        try:
            self.httpd = LocalHttpServer((self.host, self.port), Handler)
        except OSError as exc:
            if getattr(exc, "winerror", None) == 10048 or exc.errno in {48, 98, 10048}:
                raise ServiceStartError(
                    f"端口 {self.port} 已被占用。\n"
                    f"如果旧版 sakamichimsg 仍在后台运行，请先退出它；当前地址：{self.url}"
                ) from exc
            raise ServiceStartError(f"无法启动本地服务：{exc}") from exc
        wording.ONLINE.load()
        wording.ONLINE.start()
        console = get_telegram_console()
        console.management_url = self.url
        console.start()
        get_token_maintenance().start()
        REMINDERS.show = show_reminder
        REMINDERS.start()
        BIRTHDAYS.start()
        MORNING_DATES.start()
        PHOTO_FOLDER.start()
        AUTO_BACKUP.start()
        ORGANIZER.release()  # what a crash may have left behind
        KEEPER.start()
        QQ_ANSWERS.packs.tidy()
        QQ_PARCELS.tidy()
        QQ_LINK.start(qq_place())
        if watch:
            get_background_watcher().start()
            get_blog_manager().start()
            if ORGANIZER.enabled or ORGANIZER.resumes:
                ORGANIZER.start()
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, name="sakamichimsg-http", daemon=True
        )
        self.thread.start()
        threading.Thread(target=restore_saved_session, daemon=True).start()
        print(f"sakamichimsg 已启动：{self.url}")

    def stop(self) -> None:
        if self.httpd is None:
            return
        self.httpd.shutdown()
        self.httpd.server_close()
        get_telegram_console().stop()
        wording.ONLINE.stop()
        get_token_maintenance().stop()
        get_blog_manager().stop()
        REMINDERS.stop()
        BIRTHDAYS.stop()
        MORNING_DATES.stop()
        PHOTO_FOLDER.stop()
        PACKS.stop()
        AUTO_BACKUP.stop()
        QQ_LINK.stop()
        get_background_watcher().stop()
        ORGANIZER.stop()
        KEEPER.stop()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="不带桌面窗口启动 sakamichimsg 本地服务（桌面程序请运行 desktop.py）"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--open", action="store_true", help="启动后打开浏览器")
    parser.add_argument("--watch", action="store_true", help="启动持续抓取后台线程")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    service = LocalService(args.host, args.port)
    try:
        service.start(watch=args.watch)
    except ServiceStartError as exc:
        print(exc)
        return 2
    print("Message Token 加密保存在本机。按 Ctrl+C 停止。")
    if args.open:
        webbrowser.open(service.url)
    try:
        while service.thread.is_alive():
            service.thread.join(1)
    except KeyboardInterrupt:
        print("\n正在停止...")
    finally:
        service.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
