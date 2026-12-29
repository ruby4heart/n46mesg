"""Persistent background watcher for authorized Sakamichi Message accounts."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from nogizaka_downloader import (
    ApiClient,
    Archive,
    Config,
    DownloadError,
    download_page_media,
    format_timestamp,
    get_service_profile,
    is_withdrawn,
    message_sort_key,
    next_timestamp,
    parse_timestamp,
    read_timeline,
    token_expiry,
    visible_groups,
)
import wording
from answering.basics import SERVICES
from secure_store import DPAPI_SECRET_MARKER, TokenStoreError, TokenVault
from reporting import (
    DailyReportStore,
    ReportDeliveryUncertainError,
    format_daily_report,
    latest_completed_report_period,
    public_report_settings,
)


UTC = timezone.utc
CHINA_STANDARD_TIME = timezone(timedelta(hours=8))
DEFAULT_SERVICES = ("nogizaka", "hinatazaka")
PROFILE_INTERVAL_SECONDS = 6 * 60 * 60
CURSOR_STEP = timedelta(hours=1)
DeliveryCallback = Callable[[str, dict[str, Any], dict[str, Any]], None]
NotificationCallback = Callable[[str], None]


def cursor_is_stale(cursor: str, queried_at: str) -> bool:
    try:
        return parse_timestamp(queried_at) - parse_timestamp(cursor) >= CURSOR_STEP
    except (argparse.ArgumentTypeError, ValueError):
        return True


@dataclass(frozen=True)
class TranslationSettings:
    enabled: bool
    provider: str
    api_key: str
    model: str
    require_translation: bool


@dataclass(frozen=True)
class ServiceSettings:
    enabled: bool
    group_ids: tuple[int, ...]


@dataclass(frozen=True)
class WatchSettings:
    enabled: bool
    poll_interval_seconds: int
    initial_lookback_hours: int
    subscription_mode: str
    download_media: bool
    send_telegram: bool
    translation: TranslationSettings
    services: dict[str, ServiceSettings]

    @classmethod
    def load(cls, path: Path) -> "WatchSettings":
        data: dict[str, Any] = {}
        if path.is_file():
            try:
                decoded = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise DownloadError("config.local.json 无法读取或格式无效") from exc
            if not isinstance(decoded, dict):
                raise DownloadError("config.local.json 必须是 JSON 对象")
            data = decoded
        watch = data.get("watch", {})
        if not isinstance(watch, dict):
            raise DownloadError("config.local.json 中的 watch 必须是对象")
        # A missing or partially recovered config must never start the paid
        # subscription pipeline by itself.  The UI writes enabled=true when
        # the user explicitly enables background synchronization.
        watch_enabled = bool(watch.get("enabled", False))
        translation = watch.get("translation", {})
        if not isinstance(translation, dict):
            raise DownloadError("watch.translation 必须是对象")
        provider = str(translation.get("provider", "deepseek")).strip().lower()
        if provider not in {"deepseek", "openai"}:
            raise DownloadError("后台翻译服务只能是 deepseek 或 openai")
        default_model = "deepseek-v4-pro" if provider == "deepseek" else "gpt-5.4-mini"
        api_key = str(translation.get("api_key", "")).strip()
        if api_key == DPAPI_SECRET_MARKER:
            vault = TokenVault(path.parent / "state" / "translation-secrets.dpapi.json")
            try:
                api_key = vault.load("watch_translation")
            except TokenStoreError:
                api_key = ""
            if not api_key:  # messages without a translation are better than none
                translation = translation | {"enabled": False, "require_translation": False}
        service_data = watch.get("services", {})
        if not isinstance(service_data, dict):
            raise DownloadError("watch.services 必须是对象")
        services: dict[str, ServiceSettings] = {}
        for service_id in DEFAULT_SERVICES:
            raw = service_data.get(service_id, {})
            if not isinstance(raw, dict):
                raise DownloadError(f"watch.services.{service_id} 必须是对象")
            raw_group_ids = raw.get("group_ids", [])
            if not isinstance(raw_group_ids, list):
                raise DownloadError(f"{service_id}.group_ids 必须是数组")
            try:
                group_ids = tuple(sorted({int(value) for value in raw_group_ids}))
            except (TypeError, ValueError) as exc:
                raise DownloadError(f"{service_id}.group_ids 只能包含整数") from exc
            if any(value <= 0 for value in group_ids):
                raise DownloadError(f"{service_id}.group_ids 包含无效 ID")
            services[service_id] = ServiceSettings(
                enabled=bool(raw.get("enabled", True)),
                group_ids=group_ids,
            )
        poll_interval = int(watch.get("poll_interval_seconds", 120))
        if not 30 <= poll_interval <= 86400:
            raise DownloadError("poll_interval_seconds 必须在 30 到 86400 之间")
        lookback = int(watch.get("initial_lookback_hours", 24))
        if not 0 <= lookback <= 720:
            raise DownloadError("initial_lookback_hours 必须在 0 到 720 之间")
        subscription_mode = str(
            watch.get("subscription_mode", "all_paid_active")
        ).strip().lower()
        if subscription_mode not in {"all_paid_active", "all_active"}:
            raise DownloadError(
                "subscription_mode 只能是 all_paid_active 或 all_active"
            )
        return cls(
            enabled=watch_enabled,
            poll_interval_seconds=poll_interval,
            initial_lookback_hours=lookback,
            subscription_mode=subscription_mode,
            download_media=bool(watch.get("download_media", True)),
            send_telegram=bool(watch.get("send_telegram", True)),
            translation=TranslationSettings(
                enabled=bool(translation.get("enabled", watch_enabled)),
                provider=provider,
                api_key=api_key,
                model=str(translation.get("model", default_model)).strip() or default_model,
                require_translation=bool(translation.get("require_translation", True)),
            ),
            services=services,
        )

    def public(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "poll_interval_seconds": self.poll_interval_seconds,
            "initial_lookback_hours": self.initial_lookback_hours,
            "subscription_mode": self.subscription_mode,
            "download_media": self.download_media,
            "send_telegram": self.send_telegram,
            "translation": {
                "enabled": self.translation.enabled,
                "provider": self.translation.provider,
                "model": self.translation.model,
                "api_key_configured": bool(self.translation.api_key),
                "require_translation": self.translation.require_translation,
            },
            "services": {
                key: {
                    "enabled": value.enabled,
                    "group_ids": list(value.group_ids),
                }
                for key, value in self.services.items()
            },
        }


class WatchState:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()

    def _read(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"version": 1, "services": {}, "notices": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise DownloadError("后台抓取状态文件无法读取") from exc
        if not isinstance(data, dict) or data.get("version") != 1:
            raise DownloadError("后台抓取状态文件格式无效")
        data.setdefault("services", {})
        data.setdefault("notices", {})
        return data

    def _write(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.path)

    def group(self, service_id: str, group_id: int, initial_cursor: str) -> dict[str, Any]:
        with self.lock:
            data = self._read()
            services = data["services"]
            service = services.setdefault(service_id, {"groups": {}})
            groups = service.setdefault("groups", {})
            if str(group_id) not in groups:
                groups[str(group_id)] = {"cursor": initial_cursor, "delivered_ids": []}
                self._write(data)
            group = groups[str(group_id)]
            return {
                "cursor": str(group.get("cursor", initial_cursor)),
                "delivered_ids": [int(value) for value in group.get("delivered_ids", [])],
            }

    def mark_delivered(self, service_id: str, group_id: int, message_id: int) -> None:
        with self.lock:
            data = self._read()
            group = data["services"][service_id]["groups"][str(group_id)]
            delivered = [int(value) for value in group.get("delivered_ids", [])]
            if message_id not in delivered:
                delivered.append(message_id)
            group["delivered_ids"] = delivered[-2000:]
            self._write(data)

    def set_cursor(self, service_id: str, group_id: int, cursor: str) -> None:
        with self.lock:
            data = self._read()
            data["services"][service_id]["groups"][str(group_id)]["cursor"] = cursor
            self._write(data)

    def has_notice(self, key: str) -> bool:
        with self.lock:
            data = self._read()
            return bool(data["notices"].get(key))

    def mark_notice(self, key: str) -> None:
        with self.lock:
            data = self._read()
            data["notices"][key] = format_timestamp(datetime.now(tz=UTC))
            self._write(data)


class PipelineStageError(DownloadError):
    def __init__(
        self,
        stage: str,
        message: str,
        uncertain: bool = False,
        defer: bool = False,
    ) -> None:
        super().__init__(message)
        self.stage = stage
        self.uncertain = uncertain
        self.defer = defer


class FailureQueue:
    MAX_AUTO_ATTEMPTS = 3
    RETRY_DELAYS_SECONDS = (60, 300)

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS failures (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                service_id TEXT NOT NULL,
                group_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                member_name TEXT NOT NULL,
                stage TEXT NOT NULL,
                error TEXT NOT NULL,
                attempts INTEGER NOT NULL,
                status TEXT NOT NULL,
                next_retry_at REAL,
                first_failed_at TEXT NOT NULL,
                last_failed_at TEXT NOT NULL,
                resolved_at TEXT,
                lease_token TEXT NOT NULL DEFAULT '',
                lease_expires_at REAL,
                payload_json TEXT NOT NULL,
                UNIQUE (service_id, group_id, message_id)
            )
            """
        )
        columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(failures)")
        }
        if "lease_token" not in columns:
            connection.execute(
                "ALTER TABLE failures ADD COLUMN lease_token TEXT NOT NULL DEFAULT ''"
            )
        if "lease_expires_at" not in columns:
            connection.execute(
                "ALTER TABLE failures ADD COLUMN lease_expires_at REAL"
            )
        return connection

    @staticmethod
    def _timestamp(now: float | None = None) -> str:
        value = datetime.fromtimestamp(now if now is not None else time.time(), tz=UTC)
        return format_timestamp(value)

    @classmethod
    def _retry_state(cls, attempts: int, now: float) -> tuple[str, float | None]:
        if attempts >= cls.MAX_AUTO_ATTEMPTS:
            return "failed", None
        delay_index = min(attempts - 1, len(cls.RETRY_DELAYS_SECONDS) - 1)
        return "pending", now + cls.RETRY_DELAYS_SECONDS[delay_index]

    def record(
        self,
        service_id: str,
        group: dict[str, Any],
        message: dict[str, Any],
        stage: str,
        error: str,
        uncertain: bool = False,
        telegram_required: bool | None = None,
        download_media_required: bool | None = None,
        telegram_targets: list[str] | tuple[str, ...] | None = None,
        now: float | None = None,
    ) -> int:
        current = time.time() if now is None else float(now)
        group_id = int(group.get("id", 0))
        message_id = int(message.get("id", 0))
        if group_id <= 0 or message_id <= 0:
            raise DownloadError("失败队列收到无效消息标识")
        queued_message = dict(message)
        message_targets = queued_message.pop("_telegram_retry_targets", None)
        selected_targets = message_targets if isinstance(message_targets, list) else telegram_targets
        payload_data: dict[str, Any] = {
            "group": group,
            "message": queued_message,
            "telegram_targets": [
                str(item) for item in (selected_targets or []) if str(item).strip()
            ],
        }
        if telegram_required is not None:
            payload_data["telegram_required"] = bool(telegram_required)
        if download_media_required is not None:
            payload_data["download_media_required"] = bool(download_media_required)
        payload = json.dumps(
            payload_data,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        member_name = str(group.get("name", ""))
        timestamp = self._timestamp(current)
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT id, attempts, status FROM failures
                WHERE service_id = ? AND group_id = ? AND message_id = ?
                """,
                (service_id, group_id, message_id),
            ).fetchone()
            if row is None:
                attempts = 1
                status, next_retry = (
                    ("uncertain", None)
                    if uncertain
                    else self._retry_state(attempts, current)
                )
                cursor = connection.execute(
                    """
                    INSERT INTO failures
                    (service_id, group_id, message_id, member_name, stage, error,
                     attempts, status, next_retry_at, first_failed_at,
                     last_failed_at, resolved_at, payload_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
                    """,
                    (
                        service_id,
                        group_id,
                        message_id,
                        member_name,
                        stage,
                        error,
                        attempts,
                        status,
                        next_retry,
                        timestamp,
                        timestamp,
                        payload,
                    ),
                )
                return int(cursor.lastrowid)
            if row["status"] == "retrying":
                return int(row["id"])
            attempts = 1 if row["status"] in {"resolved", "dismissed"} else int(row["attempts"]) + 1
            status, next_retry = (
                ("uncertain", None)
                if uncertain
                else self._retry_state(attempts, current)
            )
            connection.execute(
                """
                UPDATE failures
                SET member_name = ?, stage = ?, error = ?, attempts = ?, status = ?,
                    next_retry_at = ?, last_failed_at = ?, resolved_at = NULL,
                    lease_token = '', lease_expires_at = NULL, payload_json = ?
                WHERE id = ?
                """,
                (
                    member_name,
                    stage,
                    error,
                    attempts,
                    status,
                    next_retry,
                    timestamp,
                    payload,
                    int(row["id"]),
                ),
            )
            return int(row["id"])

    def set_claim_stage(
        self,
        failure_id: int,
        lease_token: str,
        stage: str,
    ) -> bool:
        with self.lock, closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                UPDATE failures SET stage = ?
                WHERE id = ? AND status = 'retrying' AND lease_token = ?
                """,
                (stage, int(failure_id), lease_token),
            )
            return cursor.rowcount > 0

    def claim_due(
        self,
        limit: int = 20,
        now: float | None = None,
    ) -> list[dict[str, Any]]:
        current = time.time() if now is None else float(now)
        capped = max(1, min(int(limit), 100))
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                UPDATE failures
                SET status = CASE WHEN stage = 'telegram' THEN 'uncertain' ELSE 'pending' END,
                    next_retry_at = CASE WHEN stage = 'telegram' THEN NULL ELSE ? END,
                    lease_token = '', lease_expires_at = NULL,
                    error = CASE WHEN stage = 'telegram'
                        THEN error || '；上次发送进程中断，远端接收状态不确定'
                        ELSE error END
                WHERE status = 'retrying'
                  AND (lease_expires_at IS NULL OR lease_expires_at <= ?)
                """,
                (current, current),
            )
            rows = connection.execute(
                """
                SELECT * FROM failures
                WHERE status = 'pending' AND next_retry_at <= ?
                ORDER BY next_retry_at ASC, id ASC
                LIMIT ?
                """,
                (current, capped),
            ).fetchall()
            claimed_rows: list[dict[str, Any]] = []
            for row in rows:
                lease_token = hashlib.sha256(
                    f"{row['id']}:{current}:{time.perf_counter_ns()}".encode("utf-8")
                ).hexdigest()
                lease_expires_at = current + 600
                updated = connection.execute(
                    """
                    UPDATE failures
                    SET status = 'retrying', lease_token = ?, lease_expires_at = ?
                    WHERE id = ? AND status = 'pending'
                    """,
                    (lease_token, lease_expires_at, int(row["id"])),
                )
                if updated.rowcount:
                    claimed_rows.append(
                        dict(row)
                        | {
                            "status": "retrying",
                            "lease_token": lease_token,
                            "lease_expires_at": lease_expires_at,
                        }
                    )
        result: list[dict[str, Any]] = []
        for row in claimed_rows:
            try:
                payload = json.loads(str(row["payload_json"]))
            except json.JSONDecodeError:
                self.fail_claim(
                    int(row["id"]),
                    str(row["lease_token"]),
                    "queue",
                    "失败队列中的消息数据损坏",
                    now=current,
                )
                continue
            result.append({**row, "payload": payload})
        return result

    def fail_claim(
        self,
        failure_id: int,
        lease_token: str,
        stage: str,
        error: str,
        uncertain: bool = False,
        payload: dict[str, Any] | None = None,
        now: float | None = None,
    ) -> bool:
        current = time.time() if now is None else float(now)
        timestamp = self._timestamp(current)
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT attempts FROM failures
                WHERE id = ? AND status = 'retrying' AND lease_token = ?
                """,
                (int(failure_id), lease_token),
            ).fetchone()
            if row is None:
                return False
            attempts = int(row["attempts"]) + 1
            status, next_retry = (
                ("uncertain", None)
                if uncertain
                else self._retry_state(attempts, current)
            )
            payload_json = (
                json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                if payload is not None
                else None
            )
            connection.execute(
                """
                UPDATE failures
                SET stage = ?, error = ?, attempts = ?, status = ?,
                    next_retry_at = ?, last_failed_at = ?, lease_token = '',
                    lease_expires_at = NULL,
                    payload_json = COALESCE(?, payload_json)
                WHERE id = ? AND lease_token = ?
                """,
                (
                    stage,
                    error,
                    attempts,
                    status,
                    next_retry,
                    timestamp,
                    payload_json,
                    int(failure_id),
                    lease_token,
                ),
            )
            return True

    def resolve_claim(self, failure_id: int, lease_token: str) -> bool:
        with self.lock, closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                UPDATE failures
                SET status = 'resolved', next_retry_at = NULL, resolved_at = ?,
                    lease_token = '', lease_expires_at = NULL
                WHERE id = ? AND status = 'retrying' AND lease_token = ?
                """,
                (self._timestamp(), int(failure_id), lease_token),
            )
            return cursor.rowcount > 0

    def retry_now(self, failure_id: int) -> bool:
        with self.lock, closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                UPDATE failures
                SET status = 'pending', next_retry_at = 0, resolved_at = NULL
                WHERE id = ? AND status IN ('pending', 'failed', 'uncertain')
                """,
                (int(failure_id),),
            )
            return cursor.rowcount > 0

    def defer_claim(
        self,
        failure_id: int,
        lease_token: str,
        delay_seconds: int = 60,
    ) -> bool:
        with self.lock, closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                UPDATE failures
                SET status = 'pending', next_retry_at = ?, lease_token = '',
                    lease_expires_at = NULL
                WHERE id = ? AND status = 'retrying' AND lease_token = ?
                """,
                (time.time() + max(1, int(delay_seconds)), int(failure_id), lease_token),
            )
            return cursor.rowcount > 0

    def is_active_identity(
        self,
        service_id: str,
        group_id: int,
        message_id: int,
    ) -> bool:
        with self.lock, closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT 1 FROM failures
                WHERE service_id = ? AND group_id = ? AND message_id = ?
                  AND status IN ('pending', 'retrying', 'failed', 'uncertain')
                """,
                (service_id, int(group_id), int(message_id)),
            ).fetchone()
            return bool(row)

    def telegram_uncertainty(
        self,
        service_id: str,
        group_id: int,
        message_id: int,
    ) -> tuple[bool, tuple[str, ...]]:
        with self.lock, closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT payload_json FROM failures
                WHERE service_id = ? AND group_id = ? AND message_id = ?
                  AND stage = 'telegram' AND status = 'uncertain'
                """,
                (service_id, int(group_id), int(message_id)),
            ).fetchone()
        if row is None:
            return False, ()
        try:
            payload = json.loads(str(row["payload_json"]))
        except json.JSONDecodeError:
            return True, ()
        raw_targets = payload.get("telegram_targets", []) if isinstance(payload, dict) else []
        targets = (
            tuple(str(item) for item in raw_targets if str(item).strip())
            if isinstance(raw_targets, list)
            else ()
        )
        return True, targets

    def resolve(self, failure_id: int) -> None:
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute(
                """
                UPDATE failures
                SET status = 'resolved', next_retry_at = NULL, resolved_at = ?
                WHERE id = ?
                """,
                (self._timestamp(), int(failure_id)),
            )

    def resolve_identity(self, service_id: str, group_id: int, message_id: int) -> None:
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute(
                """
                UPDATE failures
                SET status = 'resolved', next_retry_at = NULL, resolved_at = ?
                WHERE service_id = ? AND group_id = ? AND message_id = ?
                  AND status IN ('pending', 'failed', 'uncertain')
                """,
                (self._timestamp(), service_id, int(group_id), int(message_id)),
            )

    def dismiss(self, failure_id: int) -> bool:
        with self.lock, closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                UPDATE failures
                SET status = 'dismissed', next_retry_at = NULL, resolved_at = ?
                WHERE id = ? AND status IN ('pending', 'failed', 'uncertain')
                """,
                (self._timestamp(), int(failure_id)),
            )
            return cursor.rowcount > 0

    def get(self, failure_id: int) -> dict[str, Any] | None:
        with self.lock, closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM failures WHERE id = ?",
                (int(failure_id),),
            ).fetchone()
        return dict(row) if row is not None else None

    def get_identity(
        self,
        service_id: str,
        group_id: int,
        message_id: int,
    ) -> dict[str, Any] | None:
        with self.lock, closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT * FROM failures
                WHERE service_id = ? AND group_id = ? AND message_id = ?
                """,
                (service_id, int(group_id), int(message_id)),
            ).fetchone()
        return dict(row) if row is not None else None

    def list(self, limit: int = 100) -> list[dict[str, Any]]:
        capped = max(1, min(int(limit), 500))
        with self.lock, closing(self._connect()) as connection:
            rows = connection.execute(
                """
                SELECT id, service_id, group_id, message_id, member_name, stage,
                       error, attempts, status, next_retry_at, first_failed_at,
                       last_failed_at, resolved_at, payload_json
                FROM failures
                ORDER BY CASE status
                    WHEN 'failed' THEN 0 WHEN 'pending' THEN 1
                    WHEN 'uncertain' THEN 0 WHEN 'retrying' THEN 1
                    WHEN 'resolved' THEN 2 ELSE 3 END,
                    last_failed_at DESC, id DESC
                LIMIT ?
                """,
                (capped,),
            ).fetchall()
        records: list[dict[str, Any]] = []
        for row in rows:
            try:
                payload = json.loads(str(row["payload_json"]))
            except json.JSONDecodeError:
                payload = {}
            message = payload.get("message", {}) if isinstance(payload, dict) else {}
            preview = str(message.get("text", "")).strip() if isinstance(message, dict) else ""
            records.append(
                {
                    key: row[key]
                    for key in (
                        "id",
                        "service_id",
                        "group_id",
                        "message_id",
                        "member_name",
                        "stage",
                        "error",
                        "attempts",
                        "status",
                        "first_failed_at",
                        "last_failed_at",
                        "resolved_at",
                    )
                }
                | {
                    "next_retry_at": (
                        self._timestamp(float(row["next_retry_at"]))
                        if row["next_retry_at"] is not None
                        else ""
                    ),
                    "message_preview": preview[:160],
                }
            )
        return records

    def stats(self) -> dict[str, int]:
        with self.lock, closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT status, COUNT(*) AS count FROM failures GROUP BY status"
            ).fetchall()
        counts = {str(row["status"]): int(row["count"]) for row in rows}
        return {
            "pending": counts.get("pending", 0),
            "failed": counts.get("failed", 0),
            "retrying": counts.get("retrying", 0),
            "uncertain": counts.get("uncertain", 0),
            "resolved": counts.get("resolved", 0),
            "dismissed": counts.get("dismissed", 0),
            "active": (
                counts.get("pending", 0)
                + counts.get("retrying", 0)
                + counts.get("failed", 0)
                + counts.get("uncertain", 0)
            ),
        }


def about_member(service_id: str, name: str) -> str:
    return f"（{SERVICES.get(service_id, '')}的{name}）" if name else ""


class TranslationClient:
    def __init__(self, settings: TranslationSettings) -> None:
        self.settings = settings

    def translate(self, text: str, who: str = "") -> str:
        """A message; it helps to know who wrote it."""
        original = text.strip()
        if not original or not self.settings.enabled:
            return ""
        if not self.settings.api_key:
            raise DownloadError("后台自动翻译已开启，但尚未配置翻译 API Key")
        prompt = (
            f"把下面这条日本偶像{who}发给粉丝的消息翻译成简体中文。" + wording.RULES.rules(original)
        )

        def ask(more: str) -> list[str]:
            answer = self._ask(prompt + more + "只返回 JSON：{\"translation_zh\":\"中文译文\"}\n\n" + original)
            translation = str(answer.get("translation_zh", "")).strip()
            if not translation:
                raise DownloadError("翻译 API 没有返回中文译文")
            return [translation]

        return wording.RULES.faithful(original, ask)[0]

    def compose_letter(self, text: str, name: str) -> dict[str, str]:
        """A letter in Japanese, and what it says for somebody who cannot read it."""
        answer = self._ask(
            f"下面是粉丝写给日本偶像{name}的中文信。翻译成自然的日语：用亲切而有礼貌的です・ます体，"
            "保留称呼、表情符号和换行，不要添加原文没有的内容。人名、团体名、歌名和节目名写成日文里的官方写法。"
            "再把日语译文逐句译回中文，让不懂日语的人可以核对意思。"
            + wording.BOOK.rule(text, into_japanese=True)
            + '只返回 JSON：{"letter_ja":"日语信","meaning_zh":"译回中文"}\n\n' + text
        )
        letter = {key: str(answer.get(key) or "").strip() for key in ("letter_ja", "meaning_zh")}
        if not letter["letter_ja"]:
            raise DownloadError("翻译 API 没有返回日语译文")
        return letter

    def translate_lines(self, lines: list[str], what: str = "") -> list[str]:
        """Subtitles or a conversation, so that every line keeps its own translation."""
        what = what or "一段日文偶像语音的听写，按顺序分成了几行。听写可能有同音错字，请按上下文理解。"
        text = "\n".join(lines)
        prompt = (
            f"下面是{what}翻译成简体中文。先看完全部再翻译，但每一行单独给出译文，行数和顺序必须和原来一样。"
            + wording.RULES.rules(text)
        )

        def ask(more: str) -> list[str]:
            result = self._ask(
                prompt + more + "只返回 JSON：{\"lines\":[\"第一行译文\",\"第二行译文\"]}\n\n"
                + json.dumps(lines, ensure_ascii=False)
            ).get("lines")
            if not isinstance(result, list) or len(result) != len(lines):
                raise DownloadError("翻译 API 返回的行数和字幕不一样，可以再试一次")
            return [str(line).strip() for line in result]

        return wording.RULES.faithful(text, ask)

    def lines_to_say(self, lines: list[str], name: str) -> list[dict[str, str]]:
        """What a fan wants to say to a member, in Japanese that can be read aloud."""
        result = self._ask(
            f"下面是一位粉丝准备在咪咕力（每张券约 10 秒的见面会）上亲口对日本偶像{name}说的话，按顺序分成了几行，"
            "有的是中文，有的是日文。每一行给出三项："
            "ja 是自然、亲切、简短、好说出口的日语，原文已经是日文的一个字都不要改；"
            "kana 是 ja 整句的读音，全部用平假名（外来语也用平假名），词和词之间用空格隔开，"
            "助词按实际发音写（は写成わ、へ写成え、を写成お），不要漏掉任何词；"
            "zh 是这一行的简体中文意思，说得自然，人名、歌名和节目名保留原文。"
            "行数和顺序必须和原来一样，不要补充解释。"
            + wording.BOOK.rule("\n".join(lines), into_japanese=True)
            + '只返回 JSON：{"lines":[{"ja":"…","kana":"…","zh":"…"}]}\n\n' + json.dumps(lines, ensure_ascii=False)
        ).get("lines")
        if not isinstance(result, list) or len(result) != len(lines) or not all(isinstance(line, dict) for line in result):
            raise DownloadError("翻译 API 返回的行数不一样，可以再试一次")
        ready = [{key: str(line.get(key) or "").strip() for key in ("ja", "kana", "zh")} for line in result]
        if not all(line["ja"] and line["kana"] for line in ready):
            raise DownloadError("翻译 API 没有返回日语和读音，可以再试一次")
        return ready

    def _ask(self, prompt: str) -> dict[str, Any]:
        return self._deepseek(prompt) if self.settings.provider == "deepseek" else self._openai(prompt)

    def _request(self, url: str, payload: dict[str, Any]) -> dict[str, Any]:
        request = Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.settings.api_key}",
                "Content-Type": "application/json",
                "User-Agent": "sakamichimsg/0.5",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=90) as response:
                decoded = json.loads(response.read())
        except HTTPError as exc:
            raise DownloadError(f"翻译 API 请求失败：HTTP {exc.code}") from exc
        except URLError as exc:
            raise DownloadError(f"无法连接翻译 API：{exc.reason}") from exc
        except json.JSONDecodeError as exc:
            raise DownloadError("翻译 API 返回了无效 JSON") from exc
        if not isinstance(decoded, dict):
            raise DownloadError("翻译 API 返回格式无效")
        return decoded

    @staticmethod
    def _json_object(value: str) -> dict[str, Any]:
        cleaned = value.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:].lstrip()
        try:
            decoded = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise DownloadError("翻译 API 返回的正文不是有效 JSON") from exc
        if not isinstance(decoded, dict):
            raise DownloadError("翻译 API 返回的正文格式无效")
        return decoded

    def _deepseek(self, prompt: str) -> dict[str, Any]:
        decoded = self._request(
            "https://api.deepseek.com/chat/completions",
            {
                "model": self.settings.model,
                "messages": [
                    {"role": "system", "content": "你是日文到简体中文的翻译助手，只输出 JSON。"},
                    {"role": "user", "content": prompt},
                ],
                "response_format": {"type": "json_object"},
                "stream": False,
            },
        )
        try:
            content = decoded["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise DownloadError("DeepSeek 返回格式无效") from exc
        return self._json_object(str(content))

    def _openai(self, prompt: str) -> dict[str, Any]:
        decoded = self._request(
            "https://api.openai.com/v1/responses",
            {
                "model": self.settings.model,
                "store": False,
                "input": [{"role": "user", "content": [{"type": "input_text", "text": prompt}]}],
                "text": {"format": {"type": "json_object"}},
            },
        )
        output_text = str(decoded.get("output_text", ""))
        if not output_text:
            for output in decoded.get("output", []):
                if not isinstance(output, dict):
                    continue
                for content in output.get("content", []):
                    if isinstance(content, dict) and content.get("type") == "output_text":
                        output_text += str(content.get("text", ""))
        return self._json_object(output_text)


class BackgroundWatcher:
    def __init__(
        self,
        root: Path,
        token_vault: TokenVault,
        delivery: DeliveryCallback,
        notification: NotificationCallback,
        client_factory: Callable[[Config], ApiClient] = ApiClient,
        translator_factory: Callable[[TranslationSettings], TranslationClient] = TranslationClient,
        delivery_targets: Callable[[], list[str]] | None = None,
        token_expiry_notification: NotificationCallback | None = None,
        report_store: DailyReportStore | None = None,
        report_delivery: NotificationCallback | None = None,
        renews_itself: Callable[[str], bool] = lambda service_id: False,
        renew: Callable[[str], None] = lambda service_id: None,
    ) -> None:
        self.root = root
        self.config_path = root / "config.local.json"
        self.token_vault = token_vault
        self.delivery = delivery
        self.notification = notification
        self.token_expiry_notification = token_expiry_notification or notification
        self.report_delivery = report_delivery or notification
        self.delivery_targets = delivery_targets or (lambda: [])
        self.renews_itself = renews_itself
        self.renew = renew
        self.refused: dict[str, str] = {}  # the token that a site no longer took before its time
        # Called once when a site cannot be read until the user signs in again.
        self.sign_in_needed: NotificationCallback | None = None
        # Called for each message that is complete, before it goes to Telegram.
        self.message_ready: DeliveryCallback | None = None
        # Set by the desktop program to announce messages as they arrive.
        self.new_messages: Callable[[str, dict[str, Any], list[dict[str, Any]]], None] | None = None
        self.client_factory = client_factory
        self.translator_factory = translator_factory
        self.state = WatchState(root / "state" / "watch-state.json")
        self.failures = FailureQueue(root / "state" / "watch-failures.sqlite3")
        self.report_store = report_store or DailyReportStore(
            root / "state" / "operational-stats.sqlite3"
        )
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self.run_lock = threading.Lock()
        self.status_lock = threading.RLock()
        self.thread: threading.Thread | None = None
        self.profiles_due: dict[tuple[str, int], float] = {}
        self.runtime: dict[str, Any] = {
            "running": False,
            "cycle_running": False,
            "last_cycle_started": "",
            "last_cycle_finished": "",
            "next_cycle": "",
            "messages_sent": 0,
            "services": {},
        }

    def start(self) -> None:
        with self.status_lock:
            if self.thread and self.thread.is_alive():
                return
            self.stop_event.clear()
            self.thread = threading.Thread(
                target=self._loop,
                name="sakamichimsg-watcher",
                daemon=True,
            )
            self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.wake_event.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=10)

    def trigger(self) -> None:
        self.wake_event.set()

    def list_failures(self, limit: int = 100) -> dict[str, Any]:
        return {
            "items": self.failures.list(limit),
            "counts": self.failures.stats(),
        }

    def retry_failure(self, failure_id: int) -> dict[str, Any]:
        if not self.failures.retry_now(failure_id):
            raise DownloadError("找不到可重试的失败记录，或该记录正在重试")
        self.start()
        self.trigger()
        return self.list_failures()

    def dismiss_failure(self, failure_id: int) -> dict[str, Any]:
        record = self.failures.get(failure_id)
        if record is None or not self.failures.dismiss(failure_id):
            raise DownloadError("找不到可忽略的失败记录，或该记录正在重试")
        try:
            settings = WatchSettings.load(self.config_path)
            initial = format_timestamp(
                datetime.now(tz=UTC) - timedelta(hours=settings.initial_lookback_hours)
            )
            service_id = str(record["service_id"])
            group_id = int(record["group_id"])
            message_id = int(record["message_id"])
            self.state.group(service_id, group_id, initial)
            self.state.mark_delivered(service_id, group_id, message_id)
        except (DownloadError, OSError, ValueError, KeyError, sqlite3.Error) as exc:
            raise DownloadError(f"失败记录已忽略，但保存跳过状态失败：{exc}") from exc
        return self.list_failures()

    def status(self) -> dict[str, Any]:
        with self.status_lock:
            result = json.loads(json.dumps(self.runtime, ensure_ascii=False))
        try:
            result["settings"] = WatchSettings.load(self.config_path).public()
        except DownloadError as exc:
            result["settings_error"] = str(exc)
        try:
            result["failure_queue"] = self.failures.stats()
        except (OSError, sqlite3.Error) as exc:
            result["failure_queue_error"] = str(exc)
        result["saved_token_services"] = self.token_vault.services()
        result["daily_report"] = self.daily_report_status()
        return result

    def daily_report_status(self) -> dict[str, Any]:
        try:
            raw_config = {}
            if self.config_path.is_file():
                decoded = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(decoded, dict):
                    raw_config = decoded
            settings = public_report_settings(raw_config)
        except (OSError, json.JSONDecodeError):
            settings = public_report_settings({})
        result = self.report_store.status()
        result.update(settings)
        return result

    def _record_report_metric(
        self,
        metric: str,
        service_id: str,
        group: dict[str, Any],
        message: dict[str, Any],
    ) -> None:
        try:
            group_id = int(group.get("id", 0))
            message_id = int(message.get("id", 0))
            member_name = str(group.get("name", ""))
            if metric == "message":
                self.report_store.record_message(
                    service_id, group_id, member_name, message
                )
            elif metric == "failed":
                self.report_store.record_failure(
                    service_id, group_id, member_name, message_id
                )
            elif metric == "duplicate":
                self.report_store.record_duplicate(
                    service_id, group_id, member_name, message_id
                )
        except (OSError, ValueError, sqlite3.Error) as exc:
            print(f"日报统计写入失败：{exc}")

    def _send_due_daily_report(self, *, manual: bool = False) -> None:
        try:
            raw_config = {}
            if self.config_path.is_file():
                decoded = json.loads(self.config_path.read_text(encoding="utf-8"))
                if isinstance(decoded, dict):
                    raw_config = decoded
            if not public_report_settings(raw_config)["enabled"]:
                return
            period_key = latest_completed_report_period()
            if not self.report_store.eligible(period_key):
                return
            claim = self.report_store.claim_report(period_key, manual=manual)
            if claim.state != "acquired":
                return
            with self.status_lock:
                runtime = json.loads(json.dumps(self.runtime, ensure_ascii=False))
            text = format_daily_report(self.report_store.summary(period_key), runtime)
            try:
                self.report_delivery(text)
            except ReportDeliveryUncertainError as exc:
                self.report_store.mark_uncertain(
                    period_key, claim.lease_token, str(exc)
                )
                print(f"每日报告发送结果不确定，已停止自动重发：{exc}")
            except Exception as exc:
                self.report_store.mark_failed(period_key, claim.lease_token, str(exc))
                print(f"每日报告发送失败，将按计划重试：{exc}")
            else:
                self.report_store.mark_sent(period_key, claim.lease_token)
        except (OSError, ValueError, sqlite3.Error, json.JSONDecodeError) as exc:
            print(f"每日报告调度失败：{exc}")

    def send_due_daily_report(self) -> dict[str, Any]:
        """Check and send a missed completed report without creating duplicates."""
        self._send_due_daily_report(manual=True)
        return self.daily_report_status()

    def _set_service_status(self, service_id: str, **values: Any) -> None:
        with self.status_lock:
            service = self.runtime["services"].setdefault(service_id, {})
            service.update(values)

    def _notify(
        self,
        message: str,
        notification: NotificationCallback | None = None,
    ) -> bool:
        try:
            (notification or self.notification)(message)
            return True
        except Exception as exc:
            print(f"后台提醒发送失败：{exc}")
            return False

    def _notify_once(
        self,
        key: str,
        message: str,
        notification: NotificationCallback | None = None,
    ) -> None:
        if self.state.has_notice(key):
            return
        if self._notify(message, notification):
            self.state.mark_notice(key)

    def _report_sign_in_needed(self, service_id: str, key: str, message: str) -> None:
        self._notify_once(key, message)
        if self.sign_in_needed is None or self.state.has_notice(f"{key}:here"):
            return
        self.state.mark_notice(f"{key}:here")
        try:
            self.sign_in_needed(f"{get_service_profile(service_id).name}的登录已失效，请打开程序重新登录。")
        except Exception as exc:
            print(f"登录提醒失败：{exc}")

    @staticmethod
    def _token_notice_id(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()[:16]

    @staticmethod
    def _notice_expiry(expiry: datetime) -> str:
        return expiry.astimezone(CHINA_STANDARD_TIME).strftime(
            "%Y-%m-%d %H:%M:%S（北京时间）"
        )

    def _notify_started(self, settings: WatchSettings) -> None:
        enabled_services = [
            service_id
            for service_id in DEFAULT_SERVICES
            if settings.services[service_id].enabled
        ]
        service_names = [get_service_profile(service_id).name for service_id in enabled_services]
        saved_services = set(self.token_vault.services())
        missing_names = [
            get_service_profile(service_id).name
            for service_id in enabled_services
            if service_id not in saved_services
        ]
        lines = [
            "sakamichimsg 后台持续抓取已启动。",
            f"监控站点：{'、'.join(service_names) if service_names else '无'}",
            (
                "成员范围：全部付费且有效的订阅"
                if settings.subscription_mode == "all_paid_active"
                else "成员范围：全部有效订阅"
            ),
            f"检查间隔：{settings.poll_interval_seconds} 秒",
            "Token 临近到期或失效时会再次通知。",
        ]
        if missing_names:
            lines.append(f"尚未保存 Token：{'、'.join(missing_names)}，对应站点将等待捕获。")
        self._notify("\n".join(lines))

    def _loop(self) -> None:
        with self.status_lock:
            self.runtime["running"] = True
        started_notice_attempted = False
        next_poll_at = 0.0
        try:
            while not self.stop_event.is_set():
                self._send_due_daily_report()
                interval = 120
                try:
                    settings = WatchSettings.load(self.config_path)
                    interval = settings.poll_interval_seconds
                    if settings.enabled and time.monotonic() >= next_poll_at:
                        if not started_notice_attempted:
                            started_notice_attempted = True
                            self._notify_started(settings)
                        self.run_once(settings)
                        next_poll_at = time.monotonic() + interval
                    elif not settings.enabled and time.monotonic() >= next_poll_at:
                        next_poll_at = time.monotonic() + interval
                except Exception as exc:
                    print(f"后台抓取周期失败：{exc}")
                    next_poll_at = time.monotonic() + interval
                remaining = max(0.0, next_poll_at - time.monotonic())
                if next_poll_at <= 0:
                    remaining = interval
                    next_poll_at = time.monotonic() + remaining
                next_cycle = datetime.now(tz=UTC) + timedelta(seconds=remaining)
                with self.status_lock:
                    self.runtime["next_cycle"] = format_timestamp(next_cycle)
                awakened = self.wake_event.wait(min(max(remaining, 0.25), 30.0))
                self.wake_event.clear()
                if awakened:
                    next_poll_at = 0.0
        finally:
            with self.status_lock:
                self.runtime["running"] = False
                self.runtime["cycle_running"] = False

    def run_once(self, settings: WatchSettings | None = None) -> None:
        if not self.run_lock.acquire(blocking=False):
            return
        try:
            selected_settings = settings or WatchSettings.load(self.config_path)
            started = format_timestamp(datetime.now(tz=UTC))
            with self.status_lock:
                self.runtime["cycle_running"] = True
                self.runtime["last_cycle_started"] = started
            self._retry_due_failures(selected_settings)
            for service_id in DEFAULT_SERVICES:
                service_settings = selected_settings.services[service_id]
                if not service_settings.enabled:
                    self._set_service_status(service_id, state="disabled", last_error="")
                    continue
                self._poll_service(service_id, service_settings, selected_settings)
        finally:
            finished = format_timestamp(datetime.now(tz=UTC))
            with self.status_lock:
                self.runtime["cycle_running"] = False
                self.runtime["last_cycle_finished"] = finished
            self.run_lock.release()

    def _config(self, token: str, service_id: str, group_id: int) -> Config:
        return Config(
            token=token,
            group_id=group_id,
            output=(self.root / "downloads" / service_id / f"group-{group_id}").resolve(),
            count=200,
            timeout=45.0,
            request_delay=0.35,
            retries=3,
            media_workers=2,
            download_media=True,
            clear_unread=False,
            save_raw=False,
            service_id=service_id,
        )

    @staticmethod
    def _subscribed(
        group: dict[str, Any],
        subscription_mode: str = "all_paid_active",
    ) -> bool:
        subscription = group.get("subscription")
        if not isinstance(subscription, dict) or subscription.get("state") != "active":
            return False
        if subscription_mode == "all_active":
            return True
        return str(subscription.get("type", "")).strip().lower() == "paid"

    def _poll_service(
        self,
        service_id: str,
        service_settings: ServiceSettings,
        settings: WatchSettings,
    ) -> None:
        profile = get_service_profile(service_id)
        try:
            token = self.token_vault.load(service_id)
        except TokenStoreError as exc:
            self._set_service_status(service_id, state="error", last_error=str(exc))
            return
        if not token:
            error = f"尚未保存 {profile.name} Message Token"
            self._set_service_status(service_id, state="waiting_token", last_error=error)
            return
        expiry = token_expiry(token)
        expiry_text = format_timestamp(expiry) if expiry else ""
        notice_id = self._token_notice_id(token)
        now = datetime.now(tz=UTC)
        if expiry and expiry <= now and self.renews_itself(service_id):
            self._set_service_status(
                service_id,
                state="renewing",
                token_expires_at=expiry_text,
                last_error="登录已到期，正在自动续期",
            )
            return
        if expiry and expiry <= now:
            error = f"{profile.name} 的登录已失效，请重新登录"
            self._set_service_status(
                service_id,
                state="token_expired",
                token_expires_at=expiry_text,
                last_error=error,
            )
            self._report_sign_in_needed(
                service_id,
                f"{service_id}:{notice_id}:expired",
                (
                    f"{profile.name} Message 需要重新登录一次，暂时收不到新消息。\n"
                    f"登录失效的时间：{self._notice_expiry(expiry)}\n"
                    f"请打开 sakamichimsg，在“设置 → 账号”里登录{profile.name}。已经收下的都还在，漏掉的会补上。"
                ),
            )
            return
        if expiry:
            remaining = expiry - now
            warning_minutes = 5
            if remaining <= timedelta(minutes=warning_minutes) and not self.renews_itself(service_id):
                self._notify_once(
                    f"{service_id}:{notice_id}:{warning_minutes}m",
                    (
                        f"{profile.name} Message 的登录快到期了，之后会收不到新消息。\n"
                        f"到期时间：{self._notice_expiry(expiry)}\n"
                        f"剩余时间：不足 {warning_minutes} 分钟\n"
                        f"请在“设置 → 账号”里打开“自动保持登录”，或者重新登录{profile.name}。"
                    ),
                    self.token_expiry_notification,
                )
        try:
            client = self.client_factory(self._config(token, service_id, 1))
            groups = visible_groups(client.groups())
            if service_settings.group_ids:
                wanted = set(service_settings.group_ids)
                selected = [group for group in groups if int(group["id"]) in wanted]
            else:
                selected = [
                    group
                    for group in groups
                    if self._subscribed(group, settings.subscription_mode)
                ]
            sent = 0
            for group in selected:
                sent += self._poll_group(token, service_id, group, settings)
            with self.status_lock:
                self.runtime["messages_sent"] += sent
            self._set_service_status(
                service_id,
                state="ok",
                token_expires_at=expiry_text,
                groups_discovered=len(groups),
                subscriptions_found=len(selected),
                groups_checked=len(selected),
                last_messages_sent=sent,
                last_error="",
                checked_at=format_timestamp(datetime.now(tz=UTC)),
            )
        except (DownloadError, OSError, ValueError) as exc:
            error = str(exc)
            state = "token_expired" if "401" in error or "Token 已过期" in error else "error"
            if state == "token_expired" and self.renews_itself(service_id) and self.refused.get(service_id) != notice_id:
                # The program can get another one, as when the account is also used elsewhere.
                self.refused[service_id] = notice_id
                state, error = "renewing", "官网要求重新确认登录，正在自动续期"
                self.renew(service_id)
            self._set_service_status(
                service_id,
                state=state,
                token_expires_at=expiry_text,
                last_error=error,
                checked_at=format_timestamp(datetime.now(tz=UTC)),
            )
            if state == "token_expired":
                self._report_sign_in_needed(
                    service_id,
                    f"{service_id}:{notice_id}:401",
                    (
                        f"{profile.name} Message 需要重新登录一次，暂时收不到新消息。\n"
                        f"请打开 sakamichimsg，在“设置 → 账号”里登录{profile.name}。已经收下的都还在，漏掉的会补上。"
                    ),
                )

    def _save_profiles(
        self,
        client: ApiClient,
        archive: Archive,
        service_id: str,
        group: dict[str, Any],
    ) -> None:
        """Keep name and picture of a member; they hardly ever change."""
        key = (service_id, int(group["id"]))
        if time.monotonic() < self.profiles_due.get(key, 0.0):
            return
        try:
            members = client.members()
        except DownloadError:
            if not (archive.root / "group.json").exists():
                archive.save_group_info(group, [])
            return
        archive.save_group_info(group, members)
        self.profiles_due[key] = time.monotonic() + PROFILE_INTERVAL_SECONDS

    def _poll_group(
        self,
        token: str,
        service_id: str,
        group: dict[str, Any],
        settings: WatchSettings,
    ) -> int:
        group_id = int(group["id"])
        config = self._config(token, service_id, group_id)
        client = self.client_factory(config)
        archive = Archive(config.output, group_id)
        self._save_profiles(client, archive, service_id, group)
        initial = format_timestamp(
            datetime.now(tz=UTC) - timedelta(hours=settings.initial_lookback_hours)
        )
        group_state = self.state.group(service_id, group_id, initial)
        cursor = group_state["cursor"]
        delivered = set(group_state["delivered_ids"])
        translator = self.translator_factory(settings.translation)
        received: list[dict[str, Any]] = []
        seen: set[int] = set()
        moved = False

        def ask(position: str, count: int, *created: str) -> dict[str, Any]:
            if moved and config.request_delay:
                time.sleep(config.request_delay)
            return client.timeline(position, count, *created)

        for page in read_timeline(ask, cursor, config.count):
            if not page.messages and not moved:
                # Asking again from the old position gives the same empty answer,
                # so moving it on now and then is enough.
                if page.queried_at and cursor_is_stale(cursor, page.queried_at):
                    self.state.set_cursor(service_id, group_id, page.queried_at)
                break
            archived = False
            for message in sorted(page.messages, key=message_sort_key):
                message_id = message.get("id")
                if not isinstance(message_id, int) or message_id in seen or is_withdrawn(message):
                    continue
                seen.add(message_id)
                if message_id in delivered:
                    self._record_report_metric(
                        "duplicate", service_id, group, message
                    )
                    continue
                if self.failures.is_active_identity(service_id, group_id, message_id):
                    continue
                archived = True
                try:
                    self._process_message(
                        service_id,
                        group,
                        message,
                        settings,
                        client,
                        archive,
                        translator,
                    )
                except PipelineStageError as exc:
                    self._record_report_metric("failed", service_id, group, message)
                    targets = message.get("_telegram_retry_targets")
                    if not isinstance(targets, list) and settings.send_telegram:
                        try:
                            targets = self.delivery_targets()
                        except Exception:
                            targets = []
                    self.failures.record(
                        service_id,
                        group,
                        message,
                        exc.stage,
                        str(exc),
                        uncertain=exc.uncertain,
                        telegram_required=settings.send_telegram,
                        download_media_required=settings.download_media,
                        telegram_targets=targets if isinstance(targets, list) else [],
                    )
                    continue
                self.failures.resolve_identity(service_id, group_id, message_id)
                self.state.mark_delivered(service_id, group_id, message_id)
                delivered.add(message_id)
                self._record_report_metric("message", service_id, group, message)
                received.append(message)
            if archived:
                archive.export()
            cursor, moved = page.position, True
            self.state.set_cursor(service_id, group_id, cursor)
        if moved:
            # Everything of this moment is here; without this it would come again each time.
            self.state.set_cursor(service_id, group_id, next_timestamp(cursor))
        if received and self.new_messages:
            self.new_messages(service_id, group, received)
        return len(received)

    def _process_message(
        self,
        service_id: str,
        group: dict[str, Any],
        message: dict[str, Any],
        settings: WatchSettings,
        client: ApiClient,
        archive: Archive,
        translator: TranslationClient,
        delivery_targets: list[str] | None = None,
        stage_callback: Callable[[str], None] | None = None,
    ) -> None:
        queued_targets = message.pop("_telegram_retry_targets", None)
        selected_targets = (
            list(delivery_targets)
            if delivery_targets is not None
            else list(queued_targets) if isinstance(queued_targets, list) else []
        )
        if stage_callback:
            stage_callback("archive")
        try:
            archive.save_message(message)
        except (DownloadError, OSError, ValueError) as exc:
            raise PipelineStageError("archive", f"本地归档失败：{exc}") from exc
        if settings.download_media:
            if stage_callback:
                stage_callback("media")
            try:
                _, failures = download_page_media(client, archive, [message], 1)
            except (DownloadError, OSError, ValueError, sqlite3.Error) as exc:
                raise PipelineStageError("media", f"媒体归档失败：{exc}") from exc
            if failures:
                raise PipelineStageError("media", f"媒体归档失败：{failures[0]}")
        original = str(message.get("text", "")).strip()
        existing_translation = str(message.get("translation_zh", "")).strip()
        if original and settings.translation.enabled and not existing_translation:
            if stage_callback:
                stage_callback("translation")
            try:
                translation = translator.translate(original, about_member(service_id, str(group.get("name") or "")))
            except (DownloadError, OSError, ValueError) as exc:
                raise PipelineStageError("translation", f"自动翻译失败：{exc}") from exc
            if translation:
                message["translation_zh"] = translation
                if stage_callback:
                    stage_callback("archive")
                try:
                    archive.save_message(message)
                except (DownloadError, OSError, ValueError) as exc:
                    raise PipelineStageError("archive", f"译文归档失败：{exc}") from exc
        if (
            original
            and settings.translation.require_translation
            and not str(message.get("translation_zh", "")).strip()
        ):
            raise PipelineStageError("translation", "消息尚未完成中文翻译")
        if self.message_ready:
            try:
                self.message_ready(service_id, group, message)
            except Exception as exc:
                print(f"无法把消息交给 QQ 机器人：{exc}")
        if settings.send_telegram:
            if stage_callback:
                stage_callback("telegram")
            if selected_targets:
                message["_telegram_retry_targets"] = selected_targets
            try:
                self.delivery(service_id, group, message)
            except (DownloadError, OSError, ValueError, sqlite3.Error) as exc:
                error = str(exc)
                raise PipelineStageError(
                    "telegram",
                    error,
                    uncertain="状态不确定" in error or "停止自动重发" in error,
                    defer="正在由另一个任务发送" in error or "请稍后重试" in error,
                ) from exc
            else:
                message.pop("_telegram_retry_targets", None)

    def _retry_due_failures(self, settings: WatchSettings) -> None:
        retried = 0
        for record in self.failures.claim_due(limit=20):
            failure_id = int(record["id"])
            lease_token = str(record["lease_token"])
            service_id = str(record["service_id"])
            payload = record.get("payload", {})
            group = payload.get("group") if isinstance(payload, dict) else None
            message = payload.get("message") if isinstance(payload, dict) else None

            def retry_payload() -> dict[str, Any] | None:
                if not isinstance(payload, dict):
                    return None
                updated = dict(payload)
                if isinstance(message, dict):
                    queued_message = dict(message)
                    failed_targets = queued_message.pop("_telegram_retry_targets", None)
                    updated["message"] = queued_message
                    if isinstance(failed_targets, list):
                        updated["telegram_targets"] = failed_targets
                return updated

            def fail_retry(stage: str, error: str, uncertain: bool = False) -> None:
                if not self.failures.fail_claim(
                    failure_id,
                    lease_token,
                    stage,
                    error,
                    uncertain=uncertain,
                    payload=retry_payload(),
                ):
                    return
                latest = self.failures.get(failure_id)
                if latest and latest.get("status") == "failed":
                    self._notify(
                        "后台消息自动重试已停止。\n"
                        f"站点：{get_service_profile(service_id).name}\n"
                        f"成员：{latest.get('member_name', '')}\n"
                        f"消息 ID：{latest.get('message_id', '')}\n"
                        f"失败阶段：{stage}\n"
                        "请在本地网页的失败队列中查看、重试或忽略。"
                    )

            try:
                service_settings = settings.services.get(service_id)
                if service_settings is None or not service_settings.enabled:
                    self.failures.defer_claim(failure_id, lease_token, 300)
                    continue
                try:
                    token = self.token_vault.load(service_id)
                except TokenStoreError:
                    self.failures.defer_claim(failure_id, lease_token, 300)
                    continue
                if not token:
                    self.failures.defer_claim(failure_id, lease_token, 300)
                    continue
                if not isinstance(payload, dict) or not isinstance(group, dict) or not isinstance(message, dict):
                    fail_retry("queue", "失败队列中的成员或消息数据无效")
                    continue
                try:
                    group_id = int(group.get("id", 0))
                    message_id = int(message.get("id", 0))
                except (TypeError, ValueError):
                    group_id = message_id = 0
                if group_id <= 0 or message_id <= 0:
                    fail_retry("queue", "失败队列中的消息标识无效")
                    continue
                telegram_required = bool(
                    payload.get(
                        "telegram_required",
                        record.get("stage") == "telegram" or settings.send_telegram,
                    )
                )
                download_media_required = bool(
                    payload.get("download_media_required", settings.download_media)
                )
                if telegram_required and not settings.send_telegram:
                    self.failures.defer_claim(failure_id, lease_token, 300)
                    continue
                raw_targets = payload.get("telegram_targets", [])
                telegram_targets = (
                    [str(item) for item in raw_targets if str(item).strip()]
                    if isinstance(raw_targets, list)
                    else []
                )
                retry_settings = replace(
                    settings,
                    send_telegram=telegram_required,
                    download_media=download_media_required,
                )
                config = self._config(token, service_id, group_id)
                client = self.client_factory(config)
                archive = Archive(config.output, group_id)
                self._save_profiles(client, archive, service_id, group)
                translator = self.translator_factory(retry_settings.translation)

                def update_stage(stage: str) -> None:
                    if not self.failures.set_claim_stage(failure_id, lease_token, stage):
                        raise PipelineStageError(
                            "queue",
                            "失败记录的重试租约已失效，已停止本次处理",
                            defer=True,
                        )

                self._process_message(
                    service_id,
                    group,
                    message,
                    retry_settings,
                    client,
                    archive,
                    translator,
                    delivery_targets=telegram_targets,
                    stage_callback=update_stage,
                )
                archive.export()
            except PipelineStageError as exc:
                if isinstance(group, dict) and isinstance(message, dict):
                    self._record_report_metric("failed", service_id, group, message)
                if exc.defer:
                    self.failures.defer_claim(failure_id, lease_token, 60)
                else:
                    fail_retry(exc.stage, str(exc), uncertain=exc.uncertain)
                continue
            except Exception as exc:
                fail_retry("processing", str(exc))
                continue
            initial = format_timestamp(
                datetime.now(tz=UTC) - timedelta(hours=settings.initial_lookback_hours)
            )
            self.state.group(service_id, group_id, initial)
            self.state.mark_delivered(service_id, group_id, message_id)
            self.failures.resolve_claim(failure_id, lease_token)
            self._record_report_metric("message", service_id, group, message)
            retried += 1
        if retried:
            with self.status_lock:
                self.runtime["messages_sent"] += retried
