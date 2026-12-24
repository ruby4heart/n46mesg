#!/usr/bin/env python3
"""Download authorized Sakamichi Message timeline content for personal backup."""

from __future__ import annotations

import argparse
import base64
import csv
import gzip
import json
import mimetypes
import os
import random
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Generator, Iterable, Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request

from connections import open_url


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36"
)
MEDIA_KEYS = ("file", "thumbnail")
BEGINNING = "2000-01-01T00:00:00Z"  # before either site had messages
SMALLEST_LIMIT = 100  # shorter answers are surely not cut off
LONGEST_PAGE = 12_800
UTC = timezone.utc


@dataclass(frozen=True)
class ServiceProfile:
    service_id: str
    name: str
    api_base: str
    app_id: str
    origin: str
    token_environment: str


SERVICE_PROFILES = {
    "nogizaka": ServiceProfile(
        service_id="nogizaka",
        name="乃木坂46",
        api_base="https://api.message.nogizaka46.com/v2",
        app_id="jp.co.sonymusic.communication.nogizaka 2.5",
        origin="https://message.nogizaka46.com",
        token_environment="NOGIZAKA_TOKEN",
    ),
    "hinatazaka": ServiceProfile(
        service_id="hinatazaka",
        name="日向坂46",
        api_base="https://api.message.hinatazaka46.com/v2",
        app_id="jp.co.sonymusic.communication.keyakizaka 2.5",
        origin="https://message.hinatazaka46.com",
        token_environment="HINATAZAKA_TOKEN",
    ),
}


def get_service_profile(service_id: str) -> ServiceProfile:
    normalized = str(service_id or "").strip().lower()
    try:
        return SERVICE_PROFILES[normalized]
    except KeyError as exc:
        raise DownloadError(f"不支持的 Message 站点：{service_id}") from exc


class DownloadError(RuntimeError):
    pass


def parse_timestamp(value: str) -> datetime:
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"无效时间 {value!r}，示例：2026-01-01T00:00:00Z"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def format_timestamp(value: datetime) -> str:
    value = value.astimezone(UTC)
    if value.microsecond:
        return value.isoformat(timespec="microseconds").replace("+00:00", "Z")
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def next_timestamp(value: str) -> str:
    return format_timestamp(parse_timestamp(value) + timedelta(microseconds=1))


def token_expiry(token: str) -> datetime | None:
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
        return datetime.fromtimestamp(int(payload["exp"]), tz=UTC)
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None


def validate_token(token: str) -> None:
    expiry = token_expiry(token)
    if expiry and expiry <= datetime.now(tz=UTC):
        raise DownloadError(
            f"Token 已于 {format_timestamp(expiry)} 过期，请从浏览器重新获取"
        )


def atomic_write_json(path: Path, data: Any) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    try:
        if path.read_text(encoding="utf-8") == text:
            return  # the background repeats most of its writes unchanged
    except (OSError, UnicodeDecodeError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as file:
        file.write(text)
        file.flush()
        os.fsync(file.fileno())  # or a power cut leaves a file full of nothing
    for attempt in range(10):
        try:
            temporary.replace(path)
            return
        except PermissionError:  # Windows, while a virus scanner looks at it
            if attempt == 9:
                raise
            time.sleep(0.05)


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def safe_extension(url: str, content_type: str | None = None) -> str:
    suffix = Path(urlparse(url).path).suffix.lower()
    if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
        return suffix
    if content_type:
        guessed = mimetypes.guess_extension(content_type.split(";", 1)[0].strip())
        if guessed:
            return guessed
    return ".bin"


def media_candidates(message: dict[str, Any]) -> list[tuple[str, str]]:
    candidates: list[tuple[str, str]] = []
    for key in MEDIA_KEYS:
        value = message.get(key)
        if isinstance(value, str) and value.startswith(("https://", "http://")):
            candidates.append((key, value))
    return candidates


def bounded_int(minimum: int, maximum: int):
    def parse(value: str) -> int:
        try:
            parsed = int(value)
        except ValueError as exc:
            raise argparse.ArgumentTypeError("必须是整数") from exc
        if not minimum <= parsed <= maximum:
            raise argparse.ArgumentTypeError(f"必须在 {minimum} 到 {maximum} 之间")
        return parsed

    return parse


def message_sort_key(message: dict[str, Any]) -> tuple[str, int]:
    return str(message.get("published_at") or message.get("updated_at") or ""), int(
        message.get("id", 0)
    )


def normalize_name(value: str) -> str:
    return "".join(value.split()).casefold()


def is_withdrawn(message: dict[str, Any]) -> bool:
    """A message that was taken back comes once more, without its words and files."""
    return message.get("state") == "canceled"


@dataclass(frozen=True)
class Page:
    messages: list[dict[str, Any]]
    position: str  # every message that was changed before this moment has been read
    queried_at: str
    is_cut: bool = False  # the site did not give all messages of one moment


def _answer(data: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    messages, queried_at = data.get("messages", []), data.get("queried_at")
    if not isinstance(messages, list):
        raise DownloadError("官网返回的消息格式异常")
    found = [item for item in messages if isinstance(item, dict)]
    return found, queried_at if isinstance(queried_at, str) else ""


def _read_moment(ask: Callable[..., dict[str, Any]], position: str, limit: int) -> Generator[Page, None, bool]:
    """The messages of one moment in parts, by the time they were sent; says whether that worked."""
    created, seen = BEGINNING, set()
    while True:
        found, queried_at = _answer(ask(position, limit, created))
        moment = parse_timestamp(position)
        same = [item for item in found if parse_timestamp(str(item.get("updated_at") or position)) == moment]
        sent = [str(item.get("published_at") or "") for item in same]
        new = {item.get("id") for item in same} - seen
        if not new:
            return len(same) < limit  # otherwise it has not looked at the time
        if sent != sorted(sent):
            return False
        seen |= new
        yield Page(found, position, queried_at)
        if len(same) < len(found) or len(found) < limit:
            return True
        # A message can have been written some time before it was sent.
        created = format_timestamp(parse_timestamp(sent[-1]) - timedelta(days=1))


def read_timeline(ask: Callable[..., dict[str, Any]], position: str, count: int) -> Iterator[Page]:
    """Every message that was changed since a moment, some of them twice.

    The site sorts by the last change and gives a number of messages at a time.
    Many can have been changed at the same moment, thousands if the site itself
    has touched them.  So the next page begins with that moment and not after
    it, and where a page holds nothing else, a longer one is asked for.  A page
    that is not full says nothing: the site may give fewer than it was asked
    for.  The end is where nothing later comes any more.

    `ask` gets the moment of the change and the number of messages, and
    sometimes the earliest moment they may have been sent.
    """
    size, known = count, 0
    while True:
        try:
            data = ask(position, size)
        except DownloadError as exc:
            if size == count or "401" in str(exc):
                raise
            data = {}  # that was too much for the site
        found, queried_at = _answer(data)
        latest = max(
            (str(item["updated_at"]) for item in found if item.get("updated_at")),
            key=parse_timestamp, default=position,
        )
        if parse_timestamp(latest) > parse_timestamp(position):
            position, size = latest, count
            yield Page(found, position, queried_at)
            continue
        # Nothing but this one moment.
        yield Page(found, position, queried_at)
        if size == count:
            known = 0
            if len(found) < min(count, SMALLEST_LIMIT):
                return
        if len(found) > known:
            known = len(found)
            # A round number may be the most it gives, which the next answer shows.
            if known < size and known % SMALLEST_LIMIT:
                return
            if size < LONGEST_PAGE:
                size *= 2
                continue
        is_cut = False
        if known % SMALLEST_LIMIT == 0:
            is_cut = not (yield from _read_moment(ask, position, known))
        position, size = next_timestamp(position), count
        yield Page([], position, "", is_cut)


def visible_groups(groups: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    result = [
        group
        for group in groups
        if group.get("organization_id") == 1
        and group.get("state") == "open"
        and isinstance(group.get("id"), int)
        and isinstance(group.get("name"), str)
        and group["name"].strip()
    ]
    return sorted(result, key=lambda group: int(group.get("priority", 0)), reverse=True)


def readable_groups(groups: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Members whose messages this account may read, also those who have left."""
    return [
        group for group in groups
        if isinstance(group.get("subscription"), dict)
        and isinstance(group.get("id"), int) and str(group.get("name") or "").strip()
    ]


def resolve_group(
    groups: Iterable[dict[str, Any]], member_name: str
) -> dict[str, Any]:
    candidates = visible_groups(groups)
    wanted = normalize_name(member_name)
    exact = [group for group in candidates if normalize_name(group["name"]) == wanted]
    if len(exact) == 1:
        return exact[0]
    partial = [
        group for group in candidates if wanted and wanted in normalize_name(group["name"])
    ]
    if len(partial) == 1:
        return partial[0]
    if not exact and not partial:
        raise DownloadError(f"没有找到成员：{member_name}")
    names = "、".join(str(group["name"]) for group in (exact or partial))
    raise DownloadError(f"成员名称不唯一：{names}，请使用 --group-id")


def subscription_label(group: dict[str, Any]) -> str:
    subscription = group.get("subscription")
    if not isinstance(subscription, dict):
        return "-"
    subscription_type = str(subscription.get("type", "unknown"))
    state = str(subscription.get("state", "unknown"))
    return f"{subscription_type}/{state}"


@dataclass(frozen=True)
class Config:
    token: str
    group_id: int
    output: Path
    count: int
    timeout: float
    request_delay: float
    retries: int
    media_workers: int
    download_media: bool
    clear_unread: bool
    save_raw: bool
    service_id: str = "nogizaka"


class ApiClient:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.service = get_service_profile(config.service_id)

    def timeline(self, updated_from: str, count: int = 0, created_from: str = BEGINNING) -> dict[str, Any]:
        params = urlencode(
            {
                "created_from": created_from,
                "updated_from": updated_from,
                "count": count or self.config.count,
                "order": "asc",
                "clear_unread": str(self.config.clear_unread).lower(),
            }
        )
        url = f"{self.service.api_base}/groups/{self.config.group_id}/timeline?{params}"
        decoded = self._get_json(url, "时间线")
        if not isinstance(decoded, dict):
            raise DownloadError("时间线接口返回格式异常")
        return decoded

    def past_messages(self) -> list[dict[str, Any]]:
        """What was sent in the 24 hours before the subscription, which the timeline leaves out."""
        decoded = self._get_json(
            f"{self.service.api_base}/groups/{self.config.group_id}/past_messages?order=asc", "订阅前的消息"
        )
        messages = decoded.get("messages") if isinstance(decoded, dict) else None
        return [item for item in messages or [] if isinstance(item, dict)]

    def letters(self, count: int, **since: str) -> list[dict[str, Any]]:
        """What the user has written to the member, the latest first."""
        query = urlencode({"count": count, **since})
        decoded = self._get_json(f"{self.service.api_base}/groups/{self.config.group_id}/letters?{query}", "寄出的信")
        if isinstance(decoded, dict):
            decoded = decoded.get("letters")
        return [item for item in decoded or [] if isinstance(item, dict)]

    def groups(self, organization_id: int = 1) -> list[dict[str, Any]]:
        url = (
            f"{self.service.api_base}/groups?"
            f"{urlencode({'organization_id': organization_id})}"
        )
        decoded = self._get_json(url, "分组列表")
        if not isinstance(decoded, list):
            raise DownloadError("分组列表接口返回格式异常")
        return [item for item in decoded if isinstance(item, dict)]

    def members(self, group_id: int | None = None) -> list[dict[str, Any]]:
        selected_group = group_id if group_id is not None else self.config.group_id
        decoded = self._get_json(
            f"{self.service.api_base}/groups/{selected_group}/members", "成员资料"
        )
        if not isinstance(decoded, list):
            raise DownloadError("成员资料接口返回格式异常")
        return [item for item in decoded if isinstance(item, dict)]

    def _get_json(self, url: str, label: str) -> Any:
        request = Request(url, headers=self._api_headers() | {"Accept-Encoding": "gzip"})
        data, _ = self._open(request, label)
        if data.startswith(b"\x1f\x8b"):
            data = gzip.decompress(data)
        try:
            return json.loads(data)
        except json.JSONDecodeError as exc:
            raise DownloadError(f"{label}接口没有返回有效 JSON") from exc

    def _api_headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Authorization": f"Bearer {self.config.token}",
            "Origin": self.service.origin,
            "Referer": f"{self.service.origin}/",
            "User-Agent": USER_AGENT,
            "X-Talk-App-Id": self.service.app_id,
            "X-Talk-App-Platform": "web",
        }

    def download(self, url: str, destination_stem: Path) -> Path:
        request = Request(
            url,
            headers={"User-Agent": USER_AGENT, "Referer": f"{self.service.origin}/"},
        )
        for attempt in range(self.config.retries + 1):
            temporary: Path | None = None
            try:
                with open_url(request, timeout=self.config.timeout) as response:
                    content_type = response.headers.get("Content-Type")
                    destination = destination_stem.with_suffix(
                        safe_extension(url, content_type)
                    )
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    temporary = destination.with_suffix(destination.suffix + ".part")
                    with temporary.open("wb") as handle:
                        while chunk := response.read(1024 * 1024):
                            handle.write(chunk)
                    temporary.replace(destination)
                    return destination
            except HTTPError as exc:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
                if exc.code == 403:
                    raise DownloadError(
                        "媒体文件无权访问（403）：签名地址可能已过期"
                    ) from exc
                if exc.code == 429 or 500 <= exc.code < 600:
                    if attempt < self.config.retries:
                        retry_after = exc.headers.get("Retry-After")
                        delay = float(retry_after) if retry_after else 2**attempt
                        time.sleep(delay + random.random() * 0.25)
                        continue
                raise DownloadError(f"媒体文件请求失败：HTTP {exc.code}") from exc
            except (URLError, TimeoutError, OSError) as exc:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
                if attempt < self.config.retries:
                    time.sleep(2**attempt + random.random() * 0.25)
                    continue
                raise DownloadError(f"媒体文件请求失败：{exc}") from exc
        raise AssertionError("unreachable")

    def _open(self, request: Request, label: str) -> tuple[bytes, str | None]:
        for attempt in range(self.config.retries + 1):
            try:
                with open_url(request, timeout=self.config.timeout) as response:
                    return response.read(), response.headers.get("Content-Type")
            except HTTPError as exc:
                if exc.code == 401:
                    raise DownloadError(
                        f"认证失败（401）：请更新 {self.service.name} Message Token"
                    ) from exc
                if exc.code == 403:
                    raise DownloadError(
                        f"{label}无权访问（403）：请确认订阅权限或重新获取签名地址"
                    ) from exc
                if exc.code == 429 or 500 <= exc.code < 600:
                    if attempt < self.config.retries:
                        retry_after = exc.headers.get("Retry-After")
                        delay = float(retry_after) if retry_after else 2**attempt
                        time.sleep(delay + random.random() * 0.25)
                        continue
                raise DownloadError(f"{label}请求失败：HTTP {exc.code}") from exc
            except (URLError, TimeoutError, OSError) as exc:
                if attempt < self.config.retries:
                    time.sleep(2**attempt + random.random() * 0.25)
                    continue
                raise DownloadError(f"{label}请求失败：{exc}") from exc
        raise AssertionError("unreachable")


class Archive:
    def __init__(self, root: Path, group_id: int) -> None:
        self.root = root
        self.group_id = group_id
        self.metadata_dir = root / "metadata"
        self.media_dir = root / "media"
        self.raw_dir = root / "raw"
        self.state_path = root / "state.json"
        self.root.mkdir(parents=True, exist_ok=True)

    def initial_cursor(self, supplied: datetime | None) -> str:
        if self.state_path.exists():
            state = load_json(self.state_path)
            state_group = int(state.get("group_id", self.group_id))
            if state_group != self.group_id:
                raise DownloadError(
                    f"输出目录属于 group {state_group}，不能用于 group {self.group_id}"
                )
            if supplied is None:
                cursor = state.get("cursor")
                if isinstance(cursor, str):
                    return cursor
        if supplied is None:
            raise DownloadError("首次运行必须提供 --from，例如 2026-01-01T00:00:00Z")
        return format_timestamp(supplied)

    def save_message(self, message: dict[str, Any]) -> None:
        message_id = message.get("id")
        if not isinstance(message_id, int):
            raise DownloadError("响应中存在没有整数 id 的消息")
        path = self.metadata_dir / f"{message_id}.json"
        if not message.get("translation_zh") and path.is_file():
            # The API knows nothing about translations; fetching again must not lose them.
            saved = load_json(path)
            if saved.get("translation_zh") and saved.get("text") == message.get("text"):
                message["translation_zh"] = saved["translation_zh"]
        atomic_write_json(path, message)

    def save_group_info(
        self, group: dict[str, Any] | None, members: list[dict[str, Any]]
    ) -> None:
        if group is not None:
            atomic_write_json(self.root / "group.json", group)
        atomic_write_json(self.root / "members.json", members)

    def save_raw_page(self, run_id: str, page_number: int, data: dict[str, Any]) -> None:
        atomic_write_json(self.raw_dir / f"{run_id}-{page_number:04d}.json", data)

    def media_path(self, message_id: int, key: str, url: str) -> Path:
        stem = self.media_dir / f"{message_id}_{key}"
        expected = stem.with_suffix(safe_extension(url))
        if expected.exists() and expected.stat().st_size > 0:
            return expected
        matches = list(self.media_dir.glob(f"{message_id}_{key}.*"))
        for match in matches:
            if match.suffix != ".part" and match.stat().st_size > 0:
                return match
        return expected

    def update_state(self, cursor: str, queried_at: str | None) -> None:
        atomic_write_json(
            self.state_path,
            {
                "group_id": self.group_id,
                "cursor": cursor,
                "queried_at": queried_at,
                "saved_at": format_timestamp(datetime.now(tz=UTC)),
            },
        )

    def all_messages(self) -> list[dict[str, Any]]:
        messages: list[dict[str, Any]] = []
        if self.metadata_dir.exists():
            for path in self.metadata_dir.glob("*.json"):
                data = load_json(path)
                if isinstance(data, dict):
                    messages.append(data)
        messages.sort(key=message_sort_key)
        return messages

    def _media_names(self) -> dict[str, str]:
        """File name of each finished download, by name without its extension.

        Looking for the files of one message at a time would read the whole
        directory again for every message.
        """
        names: dict[str, str] = {}
        try:
            entries = sorted(entry.name for entry in os.scandir(self.media_dir))
        except OSError:
            return names
        for name in entries:
            stem, _, extension = name.partition(".")
            if extension and not extension.endswith("part"):
                names.setdefault(stem, name)
        return names

    def export(self) -> int:
        messages = self.all_messages()
        atomic_write_json(self.root / "messages.json", messages)
        fields = [
            "id",
            "group_id",
            "member_id",
            "type",
            "text",
            "translation_zh",
            "published_at",
            "updated_at",
            "is_favorite",
            "is_silent",
            "file_local",
            "thumbnail_local",
        ]
        local = self._media_names()
        csv_path = self.root / "messages.csv"
        temporary = csv_path.with_suffix(".csv.tmp")
        with temporary.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            for message in messages:
                row = {field: message.get(field, "") for field in fields}
                message_id = int(message["id"])
                for key in MEDIA_KEYS:
                    name = local.get(f"{message_id}_{key}")
                    row[f"{key}_local"] = str(Path("media") / name) if name else ""
                writer.writerow(row)
        temporary.replace(csv_path)
        return len(messages)


def download_page_media(
    client: ApiClient,
    archive: Archive,
    messages: Iterable[dict[str, Any]],
    workers: int,
) -> tuple[int, list[str]]:
    jobs: list[tuple[int, str, str, Path]] = []
    for message in messages:
        message_id = message.get("id")
        if not isinstance(message_id, int):
            continue
        for key, url in media_candidates(message):
            current = archive.media_path(message_id, key, url)
            if current.exists() and current.stat().st_size > 0:
                continue
            jobs.append((message_id, key, url, archive.media_dir / f"{message_id}_{key}"))

    downloaded = 0
    failures: list[str] = []
    with ThreadPoolExecutor(max_workers=workers) as executor:
        future_map = {
            executor.submit(client.download, url, destination): (message_id, key)
            for message_id, key, url, destination in jobs
        }
        for future in as_completed(future_map):
            message_id, key = future_map[future]
            try:
                future.result()
                downloaded += 1
            except DownloadError as exc:
                failures.append(f"{message_id}_{key}: {exc}")
    return downloaded, failures


def run(
    config: Config,
    start: datetime | None,
    group_info: dict[str, Any] | None = None,
) -> int:
    archive = Archive(config.output, config.group_id)
    client = ApiClient(config)
    members = client.members()
    archive.save_group_info(group_info, members)
    cursor = archive.initial_cursor(start)
    run_id = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%SZ")
    page_number = 0
    saved = 0
    media_downloaded = 0
    media_failures: list[str] = []
    seen: set[Any] = set()
    incomplete = False

    def ask(position: str, count: int, *created: str) -> dict[str, Any]:
        nonlocal page_number
        if page_number and config.request_delay:
            time.sleep(config.request_delay)
        page_number += 1
        print(f"[{page_number}] 获取 {position} 之后的消息...")
        data = client.timeline(position, count, *created)
        if config.save_raw:
            archive.save_raw_page(run_id, page_number, data)
        return data

    for page in read_timeline(ask, cursor, config.count):
        messages = [item for item in page.messages if item.get("id") not in seen and not is_withdrawn(item)]
        for message in messages:
            archive.save_message(message)
            seen.add(message["id"])
            saved += 1

        if config.download_media and messages:
            downloaded, failures = download_page_media(
                client, archive, messages, config.media_workers
            )
            media_downloaded += downloaded
            media_failures.extend(failures)
        incomplete = incomplete or page.is_cut
        archive.update_state(page.position, page.queried_at or None)
        cursor = page.queried_at or page.position

    archive.update_state(cursor, cursor)
    total = archive.export()
    print(
        f"完成：本次保存 {saved} 条响应消息，下载 {media_downloaded} 个媒体文件；"
        f"归档共 {total} 条消息。"
    )
    if incomplete:
        print("官网有一批消息没有给全。", file=sys.stderr)
    if media_failures:
        print("部分媒体下载失败，重新运行会再次尝试：", file=sys.stderr)
        for failure in media_failures:
            print(f"  - {failure}", file=sys.stderr)
        return 2
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="下载本人有权查看的乃木坂46/日向坂46 Message 时间线和媒体文件"
    )
    parser.add_argument(
        "--service",
        choices=sorted(SERVICE_PROFILES),
        default="nogizaka",
        help="Message 站点，默认 nogizaka",
    )
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--group-id", type=int, help="分组 ID")
    selection.add_argument(
        "--member-name", help="按成员姓名选择，姓名中的空格可以省略"
    )
    parser.add_argument(
        "--list-groups", action="store_true", help="列出当前可见成员和分组 ID 后退出"
    )
    parser.add_argument(
        "--from",
        dest="start",
        type=parse_timestamp,
        help="首次抓取起点（UTC），例如 2026-01-01T00:00:00Z",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="输出目录，默认 downloads/站点/group-ID",
    )
    parser.add_argument(
        "--count", type=bounded_int(1, 200), default=200, help="每页数量，默认 200"
    )
    parser.add_argument("--timeout", type=float, default=45.0)
    parser.add_argument("--request-delay", type=float, default=0.5)
    parser.add_argument("--retries", type=int, default=3)
    parser.add_argument("--media-workers", type=int, default=2)
    parser.add_argument("--no-media", action="store_true", help="只保存消息，不下载媒体")
    parser.add_argument(
        "--clear-unread",
        action="store_true",
        help="让接口把抓取到的消息标为已读（默认关闭）",
    )
    parser.add_argument("--save-raw", action="store_true", help="额外保留每页原始 JSON")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    service = get_service_profile(args.service)
    token = os.environ.get(service.token_environment, "").strip()
    if not token:
        parser.error(f"请先设置环境变量 {service.token_environment}")
    if args.retries < 0:
        parser.error("--retries 不能小于 0")
    if args.media_workers < 1 or args.media_workers > 8:
        parser.error("--media-workers 必须在 1 到 8 之间")
    if args.request_delay < 0:
        parser.error("--request-delay 不能小于 0")

    provisional_group_id = args.group_id or 56
    config = Config(
        token=token,
        group_id=provisional_group_id,
        output=Path(".").resolve(),
        count=args.count,
        timeout=args.timeout,
        request_delay=args.request_delay,
        retries=args.retries,
        media_workers=args.media_workers,
        download_media=not args.no_media,
        clear_unread=args.clear_unread,
        save_raw=args.save_raw,
        service_id=service.service_id,
    )
    try:
        validate_token(token)
        client = ApiClient(config)
        groups = client.groups()
        available = visible_groups(groups)
        if args.list_groups:
            print(f"{'ID':>4}  {'订阅':<13}  成员/分组")
            for group in available:
                print(
                    f"{int(group['id']):>4}  "
                    f"{subscription_label(group):<13}  {group['name']}"
                )
            return 0

        group_info: dict[str, Any] | None = None
        group_id = provisional_group_id
        if args.member_name:
            group_info = resolve_group(available, args.member_name)
            group_id = int(group_info["id"])
            print(f"已选择：{group_info['name']}（group {group_id}）")
        else:
            group_info = next(
                (group for group in available if group.get("id") == group_id), None
            )

        output = (
            args.output
            or Path("downloads") / service.service_id / f"group-{group_id}"
        )
        config = replace(config, group_id=group_id, output=output.resolve())
        return run(config, args.start, group_info)
    except (DownloadError, OSError, json.JSONDecodeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
