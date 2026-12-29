"""Safe, code-free templates for the messages in Telegram and QQ."""

from __future__ import annotations

import argparse
import re
from dataclasses import asdict, dataclass
from typing import Any

from .basics import JAPAN, SERVICES, DownloadError, parse_timestamp


MAX_TEMPLATE_LENGTH = 12_000
ALLOWED_PLACEHOLDERS = (
    "member_name",
    "published_at",
    "translated_text",
    "original_text",
    "message_type",
    "service_name",
    "media_count",
    "message_id",
)
ALLOWED_CONDITIONS = ("original", "translation", "timestamp", "media")
PLACEHOLDER_TOKEN = re.compile(r"(?<!\{)\{([a-z_][a-z0-9_]*)\}(?!\})")
CONDITION_TOKEN = re.compile(r"\{\{\s*([#/])([a-z_][a-z0-9_]*)\s*\}\}")

DEFAULT_TEXT_TEMPLATE = """【{member_name}】
{{#timestamp}}🕒 {published_at}

{{/timestamp}}{{#translation}}译：{translated_text}

{{/translation}}{{#original}}────────────
原文：
{original_text}
{{/original}}"""

DEFAULT_MEDIA_TEMPLATE = """【{member_name}】
{{#timestamp}}🕒 {published_at}

{{/timestamp}}{{#translation}}译：{translated_text}

{{/translation}}{{#original}}────────────
原文：
{original_text}

{{/original}}{{#media}}📎 {message_type}{{/media}}"""


@dataclass(frozen=True)
class TelegramTemplateSettings:
    enabled: bool = True
    text_template: str = DEFAULT_TEXT_TEMPLATE
    media_template: str = DEFAULT_MEDIA_TEMPLATE
    show_original: bool = True
    show_translation: bool = True
    show_timestamp: bool = True

    def public(self) -> dict[str, Any]:
        return asdict(self)


DEFAULT_TEMPLATE_SETTINGS = TelegramTemplateSettings()


def _validate_template(value: Any, label: str) -> str:
    template = str(value or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not template:
        raise DownloadError(f"{label}不能为空")
    if len(template) > MAX_TEMPLATE_LENGTH:
        raise DownloadError(f"{label}最多允许 {MAX_TEMPLATE_LENGTH} 个字符")

    stack: list[str] = []
    without_conditions: list[str] = []
    cursor = 0
    for match in CONDITION_TOKEN.finditer(template):
        before = template[cursor:match.start()]
        if "{{" in before or "}}" in before:
            raise DownloadError(f"{label}包含无效的条件区块")
        without_conditions.append(before)
        marker, condition = match.groups()
        if condition not in ALLOWED_CONDITIONS:
            raise DownloadError(f"{label}使用了未知条件：{condition}")
        if marker == "#":
            if stack:
                raise DownloadError(f"{label}暂不支持嵌套条件区块")
            stack.append(condition)
        elif not stack or stack.pop() != condition:
            raise DownloadError(f"{label}的条件区块未正确闭合：{condition}")
        cursor = match.end()
    tail = template[cursor:]
    if "{{" in tail or "}}" in tail:
        raise DownloadError(f"{label}包含无效的条件区块")
    without_conditions.append(tail)
    if stack:
        raise DownloadError(f"{label}的条件区块未闭合：{stack[-1]}")

    placeholder_source = "".join(without_conditions)
    placeholders = set(PLACEHOLDER_TOKEN.findall(placeholder_source))
    unknown = sorted(placeholders - set(ALLOWED_PLACEHOLDERS))
    if unknown:
        raise DownloadError(f"{label}使用了未知变量：{unknown[0]}")
    stripped = PLACEHOLDER_TOKEN.sub("", placeholder_source)
    if "{" in stripped or "}" in stripped:
        raise DownloadError(f"{label}包含无效的变量花括号")
    return template


def normalize_template_settings(value: Any) -> TelegramTemplateSettings:
    raw = value if isinstance(value, dict) else {}
    return TelegramTemplateSettings(
        enabled=bool(raw.get("enabled", True)),
        text_template=_validate_template(
            raw.get("text_template", DEFAULT_TEXT_TEMPLATE), "文字模板"
        ),
        media_template=_validate_template(
            raw.get("media_template", DEFAULT_MEDIA_TEMPLATE), "媒体模板"
        ),
        show_original=bool(raw.get("show_original", True)),
        show_translation=bool(raw.get("show_translation", True)),
        show_timestamp=bool(raw.get("show_timestamp", True)),
    )


def template_payload(settings: TelegramTemplateSettings) -> dict[str, Any]:
    return {
        **settings.public(),
        "allowed_placeholders": list(ALLOWED_PLACEHOLDERS),
        "allowed_conditions": list(ALLOWED_CONDITIONS),
        "max_template_length": MAX_TEMPLATE_LENGTH,
        "defaults": DEFAULT_TEMPLATE_SETTINGS.public(),
    }


def _render_conditions(template: str, flags: dict[str, bool]) -> str:
    output: list[str] = []
    cursor = 0
    active_condition = ""
    include = True
    for match in CONDITION_TOKEN.finditer(template):
        if include:
            output.append(template[cursor:match.start()])
        marker, condition = match.groups()
        if marker == "#":
            active_condition = condition
            include = bool(flags.get(condition))
        else:
            active_condition = ""
            include = True
        cursor = match.end()
    if include or not active_condition:
        output.append(template[cursor:])
    return "".join(output)


def render_telegram_template(
    settings: TelegramTemplateSettings,
    context: dict[str, Any],
    *,
    media: bool,
) -> str:
    selected = settings.media_template if media else settings.text_template
    values = {key: str(context.get(key, "") or "") for key in ALLOWED_PLACEHOLDERS}
    if not settings.show_original:
        values["original_text"] = ""
    if not settings.show_translation:
        values["translated_text"] = ""
    if not settings.show_timestamp:
        values["published_at"] = ""
    flags = {
        "original": bool(values["original_text"].strip()),
        "translation": bool(values["translated_text"].strip()),
        "timestamp": bool(values["published_at"].strip()),
        "media": media and int(values["media_count"] or "0") > 0,
    }
    rendered = _render_conditions(selected, flags)
    rendered = PLACEHOLDER_TOKEN.sub(lambda match: values[match.group(1)], rendered)
    lines = [line.rstrip() for line in rendered.splitlines()]
    rendered = "\n".join(lines).strip()
    rendered = re.sub(r"\n{3,}", "\n\n", rendered)
    return rendered or ("媒体消息" if media else "文字消息")


def template_context(
    message: dict[str, Any],
    member_name: str,
    service_id: str,
) -> tuple[dict[str, Any], bool]:
    timestamp = ""
    raw_time = str(message.get("published_at", "")).strip()
    if raw_time:
        try:
            value = parse_timestamp(raw_time).astimezone(JAPAN)
            timestamp = f"{value.month}/{value.day} {value:%H:%M}"
        except (ValueError, argparse.ArgumentTypeError):
            timestamp = raw_time
    message_type = str(message.get("type", "text")).strip().lower()
    photo_types = {"photo", "image", "picture"}
    media = message_type in photo_types | {"video"}
    type_label = (
        "图片" if message_type in photo_types else "视频" if message_type == "video" else "文字"
    )
    return (
        {
            "member_name": member_name.strip(),
            "published_at": timestamp,
            "translated_text": str(message.get("translation_zh", "")).strip(),
            "original_text": str(message.get("text", "")).strip(),
            "message_type": type_label,
            "service_name": SERVICES.get(service_id, service_id),
            "media_count": "1" if media else "0",
            "message_id": str(message.get("id", "")),
        },
        media,
    )


def message_text(
    message: dict[str, Any], member_name: str, service_id: str, settings: TelegramTemplateSettings
) -> str:
    context, media = template_context(message, member_name, service_id)
    if settings.enabled:
        return render_telegram_template(settings, context, media=media)
    header = " · ".join(part for part in (context["member_name"], context["published_at"]) if part)
    parts = [header, context["original_text"]]
    if context["translated_text"]:
        parts.append(f"译：{context['translated_text']}")
    return "\n\n".join(part for part in parts if part) or "媒体消息"
