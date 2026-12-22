"""Persistent per-member statistics and reliable noon Telegram reports."""

from __future__ import annotations

import secrets
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from pathlib import Path
from typing import Any


CHINA_STANDARD_TIME = timezone(timedelta(hours=8))
REPORT_HOUR = 12
REPORT_MINUTE = 0
REPORT_TIMEZONE_NAME = "Asia/Shanghai"
REPORT_METRICS = ("text", "photo", "video", "failed", "duplicate")
REPORT_LEASE_SECONDS = 300
REPORT_RETRY_DELAYS = (60, 300, 1800, 7200)


@dataclass(frozen=True)
class DailyReportClaim:
    state: str
    lease_token: str = ""
    attempts: int = 0


class ReportDeliveryUncertainError(RuntimeError):
    """The report may be remote already, so automatic retry is unsafe."""


def _as_utc(value: datetime | None = None) -> datetime:
    selected = value or datetime.now(tz=timezone.utc)
    if selected.tzinfo is None:
        return selected.replace(tzinfo=timezone.utc)
    return selected.astimezone(timezone.utc)


def report_period_key(value: datetime | None = None) -> str:
    """Return the noon deadline that owns an event at *value*."""
    local = _as_utc(value).astimezone(CHINA_STANDARD_TIME)
    deadline = local.date()
    if (local.hour, local.minute, local.second, local.microsecond) >= (
        REPORT_HOUR,
        REPORT_MINUTE,
        0,
        0,
    ):
        deadline += timedelta(days=1)
    return deadline.isoformat()


def latest_completed_report_period(value: datetime | None = None) -> str:
    local = _as_utc(value).astimezone(CHINA_STANDARD_TIME)
    deadline = local.date()
    if (local.hour, local.minute, local.second, local.microsecond) < (
        REPORT_HOUR,
        REPORT_MINUTE,
        0,
        0,
    ):
        deadline -= timedelta(days=1)
    return deadline.isoformat()


def report_period_bounds(period_key: str) -> tuple[datetime, datetime]:
    try:
        deadline_day = date.fromisoformat(period_key)
    except ValueError as exc:
        raise ValueError("日报周期日期无效") from exc
    end = datetime.combine(
        deadline_day,
        datetime_time(REPORT_HOUR, REPORT_MINUTE),
        tzinfo=CHINA_STANDARD_TIME,
    )
    return end - timedelta(days=1), end


def next_report_at(value: datetime | None = None) -> datetime:
    local = _as_utc(value).astimezone(CHINA_STANDARD_TIME)
    candidate = datetime.combine(
        local.date(),
        datetime_time(REPORT_HOUR, REPORT_MINUTE),
        tzinfo=CHINA_STANDARD_TIME,
    )
    if local >= candidate:
        candidate += timedelta(days=1)
    return candidate


class DailyReportStore:
    """SQLite-backed idempotent counters and report delivery state."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    def _ensure_schema(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    period_key TEXT NOT NULL,
                    service_id TEXT NOT NULL,
                    group_id INTEGER NOT NULL,
                    member_name TEXT NOT NULL,
                    message_id INTEGER NOT NULL,
                    metric TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    PRIMARY KEY
                        (period_key, service_id, group_id, message_id, metric)
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS events_period_member
                ON events (period_key, service_id, group_id)
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS report_runs (
                    period_key TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    lease_token TEXT NOT NULL DEFAULT '',
                    lease_expires_at REAL,
                    next_retry_at REAL,
                    last_attempt_at REAL,
                    sent_at REAL,
                    error TEXT NOT NULL DEFAULT ''
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "INSERT OR IGNORE INTO metadata (key, value) VALUES ('created_at', ?)",
                (str(time.time()),),
            )

    @staticmethod
    def _message_metric(message: dict[str, Any]) -> str:
        message_type = str(message.get("type", "text")).strip().lower()
        if message_type in {"photo", "image", "picture"}:
            return "photo"
        if message_type == "video":
            return "video"
        return "text"

    def record_message(
        self,
        service_id: str,
        group_id: int,
        member_name: str,
        message: dict[str, Any],
        *,
        created_at: datetime | None = None,
    ) -> bool:
        return self.record_metric(
            service_id,
            group_id,
            member_name,
            int(message.get("id", 0)),
            self._message_metric(message),
            created_at=created_at,
        )

    def record_failure(
        self,
        service_id: str,
        group_id: int,
        member_name: str,
        message_id: int,
        *,
        created_at: datetime | None = None,
    ) -> bool:
        return self.record_metric(
            service_id,
            group_id,
            member_name,
            message_id,
            "failed",
            created_at=created_at,
        )

    def record_duplicate(
        self,
        service_id: str,
        group_id: int,
        member_name: str,
        message_id: int,
        *,
        created_at: datetime | None = None,
    ) -> bool:
        return self.record_metric(
            service_id,
            group_id,
            member_name,
            message_id,
            "duplicate",
            created_at=created_at,
        )

    def record_metric(
        self,
        service_id: str,
        group_id: int,
        member_name: str,
        message_id: int,
        metric: str,
        *,
        created_at: datetime | None = None,
    ) -> bool:
        if metric not in REPORT_METRICS:
            raise ValueError("日报统计类型无效")
        if not service_id.strip() or int(group_id) <= 0 or int(message_id) <= 0:
            return False
        timestamp = _as_utc(created_at).timestamp()
        period = report_period_key(created_at)
        with self.lock, closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO events
                    (period_key, service_id, group_id, member_name,
                     message_id, metric, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    period,
                    service_id.strip(),
                    int(group_id),
                    member_name.strip() or f"成员 {group_id}",
                    int(message_id),
                    metric,
                    timestamp,
                ),
            )
            return cursor.rowcount > 0

    def summary(self, period_key: str) -> dict[str, Any]:
        report_period_bounds(period_key)
        with self.lock, closing(self._connect()) as connection:
            rows = connection.execute(
                """
                SELECT service_id, group_id, MAX(member_name) AS member_name,
                       SUM(CASE WHEN metric = 'text' THEN 1 ELSE 0 END) AS text,
                       SUM(CASE WHEN metric = 'photo' THEN 1 ELSE 0 END) AS photo,
                       SUM(CASE WHEN metric = 'video' THEN 1 ELSE 0 END) AS video,
                       SUM(CASE WHEN metric = 'failed' THEN 1 ELSE 0 END) AS failed,
                       SUM(CASE WHEN metric = 'duplicate' THEN 1 ELSE 0 END) AS duplicate
                FROM events
                WHERE period_key = ?
                GROUP BY service_id, group_id
                ORDER BY service_id, member_name, group_id
                """,
                (period_key,),
            ).fetchall()
        members: list[dict[str, Any]] = []
        totals = {metric: 0 for metric in REPORT_METRICS}
        for row in rows:
            item = {
                "service_id": str(row["service_id"]),
                "group_id": int(row["group_id"]),
                "member_name": str(row["member_name"]),
            }
            for metric in REPORT_METRICS:
                item[metric] = int(row[metric] or 0)
                totals[metric] += item[metric]
            item["sent"] = item["text"] + item["photo"] + item["video"]
            members.append(item)
        totals["sent"] = totals["text"] + totals["photo"] + totals["video"]
        return {
            "period_key": period_key,
            "members": members,
            "totals": totals,
        }

    def _created_at(self, connection: sqlite3.Connection) -> float:
        row = connection.execute(
            "SELECT value FROM metadata WHERE key = 'created_at'"
        ).fetchone()
        return float(row[0]) if row else time.time()

    def eligible(self, period_key: str) -> bool:
        _, end = report_period_bounds(period_key)
        with self.lock, closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT 1 FROM events WHERE period_key = ? LIMIT 1",
                (period_key,),
            ).fetchone()
            if row:
                return True
            return end.astimezone(timezone.utc).timestamp() >= self._created_at(connection)

    def claim_report(
        self,
        period_key: str,
        *,
        now: float | None = None,
        manual: bool = False,
    ) -> DailyReportClaim:
        report_period_bounds(period_key)
        selected_now = time.time() if now is None else float(now)
        with self.lock, closing(self._connect()) as connection, connection:
            row = connection.execute(
                "SELECT * FROM report_runs WHERE period_key = ?",
                (period_key,),
            ).fetchone()
            if row:
                status = str(row["status"])
                attempts = int(row["attempts"])
                if status == "sent":
                    return DailyReportClaim("sent", attempts=attempts)
                if status == "uncertain":
                    return DailyReportClaim("uncertain", attempts=attempts)
                if status == "failed" and not manual:
                    return DailyReportClaim("failed", attempts=attempts)
                if status == "sending":
                    expires = float(row["lease_expires_at"] or 0)
                    if expires > selected_now:
                        return DailyReportClaim("in_flight", attempts=attempts)
                    connection.execute(
                        """
                        UPDATE report_runs
                        SET status = 'uncertain', lease_token = '',
                            lease_expires_at = NULL, next_retry_at = NULL,
                            error = ?
                        WHERE period_key = ? AND status = 'sending'
                        """,
                        ("上次日报发送在确认前中断，已停止自动重发以避免重复", period_key),
                    )
                    return DailyReportClaim("uncertain", attempts=attempts)
                next_retry = row["next_retry_at"]
                if next_retry is not None and float(next_retry) > selected_now:
                    return DailyReportClaim("waiting", attempts=attempts)
            attempts = int(row["attempts"]) + 1 if row else 1
            lease_token = secrets.token_hex(16)
            connection.execute(
                """
                INSERT INTO report_runs
                    (period_key, status, attempts, lease_token, lease_expires_at,
                     next_retry_at, last_attempt_at, sent_at, error)
                VALUES (?, 'sending', ?, ?, ?, NULL, ?, NULL, '')
                ON CONFLICT(period_key) DO UPDATE SET
                    status = 'sending', attempts = excluded.attempts,
                    lease_token = excluded.lease_token,
                    lease_expires_at = excluded.lease_expires_at,
                    next_retry_at = NULL, last_attempt_at = excluded.last_attempt_at,
                    error = ''
                """,
                (
                    period_key,
                    attempts,
                    lease_token,
                    selected_now + REPORT_LEASE_SECONDS,
                    selected_now,
                ),
            )
            return DailyReportClaim("acquired", lease_token, attempts)

    def mark_sent(
        self,
        period_key: str,
        lease_token: str,
        *,
        now: float | None = None,
    ) -> bool:
        selected_now = time.time() if now is None else float(now)
        with self.lock, closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                UPDATE report_runs
                SET status = 'sent', lease_token = '', lease_expires_at = NULL,
                    next_retry_at = NULL, sent_at = ?, error = ''
                WHERE period_key = ? AND status = 'sending' AND lease_token = ?
                """,
                (selected_now, period_key, lease_token),
            )
            return cursor.rowcount > 0

    def mark_failed(
        self,
        period_key: str,
        lease_token: str,
        error: str,
        *,
        now: float | None = None,
    ) -> bool:
        selected_now = time.time() if now is None else float(now)
        with self.lock, closing(self._connect()) as connection, connection:
            row = connection.execute(
                """
                SELECT attempts FROM report_runs
                WHERE period_key = ? AND status = 'sending' AND lease_token = ?
                """,
                (period_key, lease_token),
            ).fetchone()
            if not row:
                return False
            attempts = int(row["attempts"])
            if attempts <= len(REPORT_RETRY_DELAYS):
                status = "retrying"
                next_retry = selected_now + REPORT_RETRY_DELAYS[attempts - 1]
            else:
                status = "failed"
                next_retry = None
            cursor = connection.execute(
                """
                UPDATE report_runs
                SET status = ?, lease_token = '', lease_expires_at = NULL,
                    next_retry_at = ?, error = ?
                WHERE period_key = ? AND status = 'sending' AND lease_token = ?
                """,
                (status, next_retry, error[:1000], period_key, lease_token),
            )
            return cursor.rowcount > 0

    def mark_uncertain(
        self,
        period_key: str,
        lease_token: str,
        error: str,
    ) -> bool:
        with self.lock, closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                """
                UPDATE report_runs
                SET status = 'uncertain', lease_token = '', lease_expires_at = NULL,
                    next_retry_at = NULL, error = ?
                WHERE period_key = ? AND status = 'sending' AND lease_token = ?
                """,
                (error[:1000], period_key, lease_token),
            )
            return cursor.rowcount > 0

    @staticmethod
    def _public_run(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None

        def display_timestamp(value: Any) -> str:
            if value is None:
                return ""
            return datetime.fromtimestamp(
                float(value), tz=timezone.utc
            ).astimezone(CHINA_STANDARD_TIME).isoformat(timespec="seconds")

        return {
            "period_key": str(row["period_key"]),
            "status": str(row["status"]),
            "attempts": int(row["attempts"]),
            "next_retry_at": display_timestamp(row["next_retry_at"]),
            "last_attempt_at": display_timestamp(row["last_attempt_at"]),
            "sent_at": display_timestamp(row["sent_at"]),
            "error": str(row["error"] or ""),
        }

    def latest_run(self) -> dict[str, Any] | None:
        with self.lock, closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT * FROM report_runs
                ORDER BY period_key DESC LIMIT 1
                """
            ).fetchone()
        return self._public_run(row)

    def status(self, *, now: datetime | None = None) -> dict[str, Any]:
        selected = _as_utc(now)
        pending_period = latest_completed_report_period(selected)
        run = self.latest_run()
        summary = self.summary(report_period_key(selected))
        return {
            "timezone": REPORT_TIMEZONE_NAME,
            "report_time": f"{REPORT_HOUR:02d}:{REPORT_MINUTE:02d}",
            "window": "previous_24_hours",
            "next_report_at": next_report_at(selected).isoformat(timespec="seconds"),
            "latest_completed_period": pending_period,
            "last_run": run,
            "current_period_totals": summary["totals"],
        }


def format_daily_report(
    summary: dict[str, Any],
    runtime: dict[str, Any] | None = None,
) -> str:
    period_key = str(summary.get("period_key", ""))
    start, end = report_period_bounds(period_key)
    service_labels = {
        "nogizaka": "乃木坂46",
        "hinatazaka": "日向坂46",
        "blog": "乃木坂46 Blog",
    }
    lines = [
        "📊 sakamichimsg 每日运行报告",
        (
            f"统计时段：{start:%Y-%m-%d %H:%M} 至 "
            f"{end:%Y-%m-%d %H:%M}（北京时间）"
        ),
        "",
    ]
    members = summary.get("members", [])
    if not members:
        lines.extend(["本时段没有抓取或投递记录。", ""])
    for item in members:
        service_name = service_labels.get(
            str(item.get("service_id", "")), str(item.get("service_id", ""))
        )
        lines.extend(
            [
                f"【{service_name} · {item.get('member_name', '')}】",
                f"文字：{int(item.get('text', 0))}",
                f"图片：{int(item.get('photo', 0))}",
                f"视频：{int(item.get('video', 0))}",
                f"成功：{int(item.get('sent', 0))}",
                f"失败：{int(item.get('failed', 0))}",
                f"跳过重复：{int(item.get('duplicate', 0))}",
                "",
            ]
        )
    totals = summary.get("totals", {})
    lines.extend(
        [
            "【总计】",
            (
                f"文字 {int(totals.get('text', 0))} · "
                f"图片 {int(totals.get('photo', 0))} · "
                f"视频 {int(totals.get('video', 0))}"
            ),
            (
                f"成功 {int(totals.get('sent', 0))} · "
                f"失败 {int(totals.get('failed', 0))} · "
                f"跳过重复 {int(totals.get('duplicate', 0))}"
            ),
        ]
    )
    if isinstance(runtime, dict):
        lines.extend(
            [
                "",
                f"后台状态：{'运行中' if runtime.get('running') else '已停止'}",
                f"最后检查完成：{runtime.get('last_cycle_finished') or '—'}",
            ]
        )
    return "\n".join(lines).strip()


def public_report_settings(config: dict[str, Any]) -> dict[str, Any]:
    watch = config.get("watch", {})
    if not isinstance(watch, dict):
        watch = {}
    report = watch.get("daily_report", {})
    if not isinstance(report, dict):
        report = {}
    return {
        # Do not schedule a report from an empty/recovered config.  The
        # routing panel persists an explicit true value when enabled.
        "enabled": bool(report.get("enabled", False)),
        "time": f"{REPORT_HOUR:02d}:{REPORT_MINUTE:02d}",
        "timezone": REPORT_TIMEZONE_NAME,
        "window": "previous_24_hours",
    }
