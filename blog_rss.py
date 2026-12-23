"""Nogizaka46 Blog RSS automation, archive, translation, and PNG rendering."""

from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import mimetypes
import os
import re
import socket
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urljoin, urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from app_paths import RESOURCE_ROOT


UTC = timezone.utc
DEFAULT_RSS_URL = "https://rsshub.yuk15n0w.asia/nogizaka46/blog"
MAX_RSS_BYTES = 5_000_000
MAX_IMAGE_BYTES = 20_000_000
MAX_FEED_ENTRIES = 50
MAX_ENTRY_IMAGES = 12
SERVICE_ID = "blog"


class BlogRssError(RuntimeError):
    pass


class BlogDeliveryUncertainError(BlogRssError):
    """Telegram may have accepted the post, so automatic retry is unsafe."""


@dataclass(frozen=True)
class BlogTranslationSettings:
    enabled: bool
    provider: str
    api_key: str
    model: str


@dataclass(frozen=True)
class BlogSettings:
    enabled: bool
    rss_urls: tuple[str, ...]
    poll_interval_seconds: int
    auto_send: bool
    render_png: bool
    theme: str
    page_width: int
    page_height: int
    translation: BlogTranslationSettings

    @classmethod
    def load(cls, config: dict[str, Any]) -> "BlogSettings":
        raw = config.get("blog_rss", {})
        if not isinstance(raw, dict):
            raise BlogRssError("config.local.json 中的 blog_rss 必须是对象")
        urls_value = raw.get("rss_urls", [DEFAULT_RSS_URL])
        if isinstance(urls_value, str):
            urls_value = [line.strip() for line in urls_value.splitlines() if line.strip()]
        if not isinstance(urls_value, list):
            raise BlogRssError("blog_rss.rss_urls 必须是数组")
        rss_urls = tuple(dict.fromkeys(normalize_remote_url(value) for value in urls_value))
        if not rss_urls:
            raise BlogRssError("请至少填写一个 Blog RSS 地址")
        try:
            interval = int(raw.get("poll_interval_seconds", 300))
        except (TypeError, ValueError) as exc:
            raise BlogRssError("Blog RSS 检查间隔必须是整数") from exc
        if not 60 <= interval <= 86400:
            raise BlogRssError("Blog RSS 检查间隔必须在 60 到 86400 秒之间")
        theme = str(raw.get("theme", "official")).strip().lower()
        if theme not in {"official", "violet", "sakura", "ink"}:
            raise BlogRssError("Blog 图片模板无效")
        try:
            page_width = int(raw.get("page_width", 1080))
            page_height = int(raw.get("page_height", 1440))
        except (TypeError, ValueError) as exc:
            raise BlogRssError("Blog 图片尺寸必须是整数") from exc
        if not 720 <= page_width <= 2160 or not 960 <= page_height <= 3840:
            raise BlogRssError("Blog 图片尺寸超出允许范围")

        translation_raw = raw.get("translation")
        if not isinstance(translation_raw, dict):
            watch = config.get("watch", {})
            watch = watch if isinstance(watch, dict) else {}
            translation_raw = watch.get("translation", {})
        translation_raw = translation_raw if isinstance(translation_raw, dict) else {}
        provider = str(translation_raw.get("provider", "deepseek")).strip().lower()
        if provider not in {"openai", "deepseek", "gemini"}:
            raise BlogRssError("Blog 翻译服务只能是 openai、deepseek 或 gemini")
        default_model = {
            "openai": "gpt-5.4-mini",
            "deepseek": "deepseek-v4-pro",
            "gemini": "gemini-2.5-flash",
        }[provider]
        translation = BlogTranslationSettings(
            enabled=bool(translation_raw.get("enabled", True)),
            provider=provider,
            api_key=str(translation_raw.get("api_key", "")).strip(),
            model=str(translation_raw.get("model", default_model)).strip() or default_model,
        )
        return cls(
            enabled=bool(raw.get("enabled", False)),
            rss_urls=rss_urls,
            poll_interval_seconds=interval,
            auto_send=bool(raw.get("auto_send", True)),
            render_png=bool(raw.get("render_png", True)),
            theme=theme,
            page_width=page_width,
            page_height=page_height,
            translation=translation,
        )

    def public(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "rss_urls": list(self.rss_urls),
            "poll_interval_seconds": self.poll_interval_seconds,
            "auto_send": self.auto_send,
            "render_png": self.render_png,
            "theme": self.theme,
            "page_width": self.page_width,
            "page_height": self.page_height,
            "translation": {
                "enabled": self.translation.enabled,
                "provider": self.translation.provider,
                "model": self.translation.model,
                "api_key_configured": bool(self.translation.api_key),
            },
        }


def normalize_remote_url(value: Any) -> str:
    raw = str(value or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise BlogRssError("RSS 或图片地址必须是有效的 HTTP/HTTPS URL")
    hostname = parsed.hostname.lower().rstrip(".")
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(".local"):
        raise BlogRssError("不允许访问本机或局域网地址")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        address = None
    if address and not address.is_global:
        raise BlogRssError("不允许访问本机或局域网地址")
    return parsed.geturl()


def _read_limited(response: Any, limit: int, label: str) -> bytes:
    declared = response.headers.get("Content-Length", "")
    try:
        if declared and int(declared) > limit:
            raise BlogRssError(f"{label}超过大小限制")
    except ValueError:
        pass
    data = response.read(limit + 1)
    if len(data) > limit:
        raise BlogRssError(f"{label}超过大小限制")
    return data


def fetch_feed(url: str, limit: int = MAX_FEED_ENTRIES) -> dict[str, Any]:
    normalized = normalize_remote_url(url)
    request = Request(
        normalized,
        headers={
            "User-Agent": "sakamichimsg-blog/1.0 (+http://127.0.0.1)",
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
        },
    )
    try:
        with urlopen(request, timeout=30) as response:
            payload = _read_limited(response, MAX_RSS_BYTES, "RSS 内容")
    except HTTPError as exc:
        raise BlogRssError(f"RSS 请求失败：HTTP {exc.code}") from exc
    except URLError as exc:
        raise BlogRssError(f"无法连接 RSS：{exc.reason}") from exc
    except OSError as exc:
        raise BlogRssError(f"RSS 连接中断：{exc}") from exc
    try:
        xml = payload.decode("utf-8-sig")
    except UnicodeDecodeError:
        xml = payload.decode("utf-8", errors="replace")
    return parse_feed(xml, normalized, limit)


class _ContentParser(HTMLParser):
    BLOCK_TAGS = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote"}

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.blocks: list[dict[str, Any]] = []
        self.images: list[dict[str, str]] = []
        self._text: list[str] = []
        self._ignored = 0

    def _flush(self) -> None:
        text = re.sub(r"[ \t]+", " ", "".join(self._text))
        text = re.sub(r" *\n *", "\n", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        self._text.clear()
        if text:
            for paragraph in re.split(r"\n{2,}", text):
                cleaned = paragraph.strip()
                if cleaned:
                    self.blocks.append({"type": "text", "text": cleaned})

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower in {"script", "style"}:
            self._ignored += 1
            return
        if self._ignored:
            return
        values = {key.lower(): value or "" for key, value in attrs}
        if lower == "br":
            self._text.append("\n")
        elif lower == "li":
            self._text.append("・")
        elif lower == "img" and len(self.images) < MAX_ENTRY_IMAGES:
            source = (
                values.get("src")
                or values.get("data-src")
                or values.get("data-original")
                or values.get("data-lazy-src")
                or str(values.get("srcset", "")).split(",", 1)[0].split(" ", 1)[0]
            )
            if source and not source.startswith("data:"):
                resolved = urljoin(self.base_url, html.unescape(source.strip()))
                try:
                    resolved = normalize_remote_url(resolved)
                except BlogRssError:
                    return
                if all(item["url"] != resolved for item in self.images):
                    self._flush()
                    marker = f"[IMAGE_{len(self.images) + 1}]"
                    image = {
                        "url": resolved,
                        "proxyUrl": f"/api/blog/proxy-image?url={quote(resolved, safe='')}",
                        "alt": re.sub(r"\s+", " ", values.get("alt", "")).strip(),
                        "marker": marker,
                    }
                    self.images.append(image)
                    self.blocks.append(
                        {"type": "image", "imageIndex": len(self.images) - 1, "marker": marker}
                    )

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in {"script", "style"}:
            self._ignored = max(0, self._ignored - 1)
            return
        if not self._ignored and lower in self.BLOCK_TAGS:
            self._text.append("\n\n")

    def handle_data(self, data: str) -> None:
        if not self._ignored:
            self._text.append(data)

    def finish(self) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        self._flush()
        return self.blocks, self.images


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].split(":", 1)[-1].lower()


def _child_value(element: ElementTree.Element, names: set[str]) -> str:
    for child in list(element):
        if _local_name(child.tag) in names:
            return "".join(child.itertext()).strip()
    return ""


def _atom_link(element: ElementTree.Element) -> str:
    links = [child for child in list(element) if _local_name(child.tag) == "link"]
    selected = next((item for item in links if item.attrib.get("rel") == "alternate"), None)
    selected = selected or (links[0] if links else None)
    return str(selected.attrib.get("href", "")).strip() if selected is not None else ""


def _clean_inline(value: str) -> str:
    parser = _ContentParser("https://example.invalid/")
    parser.feed(value)
    blocks, _ = parser.finish()
    return re.sub(
        r"\s+",
        " ",
        " ".join(str(block.get("text", "")) for block in blocks if block.get("type") == "text"),
    ).strip()


def _stable_entry_id(feed_url: str, guid: str, link: str, title: str, published: str) -> str:
    identity = guid.strip() or link.strip() or f"{title}\n{published}"
    return "blog-" + hashlib.sha256(f"{feed_url}\n{identity}".encode("utf-8")).hexdigest()[:24]


def parse_feed(xml: str, feed_url: str, limit: int = MAX_FEED_ENTRIES) -> dict[str, Any]:
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError as exc:
        raise BlogRssError("RSS XML 无法解析") from exc
    channel = next((item for item in root.iter() if _local_name(item.tag) == "channel"), root)
    feed_title = _clean_inline(_child_value(channel, {"title"})) or "乃木坂46 Blog"
    feed_link = _child_value(channel, {"link"}) or feed_url
    items = [item for item in root.iter() if _local_name(item.tag) in {"item", "entry"}]
    entries: list[dict[str, Any]] = []
    for index, item in enumerate(items[: max(1, min(int(limit), MAX_FEED_ENTRIES))]):
        title = _clean_inline(_child_value(item, {"title"})) or "Untitled"
        link = _child_value(item, {"link"}) or _atom_link(item) or feed_link
        published = _child_value(item, {"pubdate", "published", "updated", "date"})
        author = _clean_inline(_child_value(item, {"creator", "author", "name"}))
        guid = _child_value(item, {"guid", "id"})
        raw_content = _child_value(item, {"encoded", "content", "description", "summary"})
        parser = _ContentParser(link or feed_link or feed_url)
        parser.feed(html.unescape(raw_content))
        blocks, images = parser.finish()
        for child in list(item):
            if _local_name(child.tag) not in {"content", "thumbnail", "enclosure"}:
                continue
            image_url = str(child.attrib.get("url", "")).strip()
            media_type = str(child.attrib.get("type", "")).lower()
            if not image_url or (media_type and not media_type.startswith("image/")):
                continue
            try:
                resolved = normalize_remote_url(urljoin(link or feed_url, image_url))
            except BlogRssError:
                continue
            if len(images) >= MAX_ENTRY_IMAGES or any(image["url"] == resolved for image in images):
                continue
            marker = f"[IMAGE_{len(images) + 1}]"
            images.append(
                {
                    "url": resolved,
                    "proxyUrl": f"/api/blog/proxy-image?url={quote(resolved, safe='')}",
                    "alt": "",
                    "marker": marker,
                }
            )
            blocks.append({"type": "image", "imageIndex": len(images) - 1, "marker": marker})
        content_text = "\n\n".join(
            str(block.get("text", "")) for block in blocks if block.get("type") == "text"
        ).strip()
        content_marked = "\n\n".join(
            str(block.get("marker", "")) if block.get("type") == "image" else str(block.get("text", ""))
            for block in blocks
        ).strip()
        entries.append(
            {
                "id": _stable_entry_id(feed_url, guid, link, title, published),
                "guid": guid or f"{feed_url}#{index}",
                "feedTitle": feed_title,
                "feedLink": feed_link,
                "member": author or feed_title,
                "title": title,
                "link": link,
                "published": published,
                "contentText": content_text,
                "contentTextMarked": content_marked,
                "contentBlocks": blocks,
                "image": images[0]["url"] if images else "",
                "images": images,
                "sourceUrl": feed_url,
            }
        )
    return {"feed": {"title": feed_title, "link": feed_link, "url": feed_url}, "entries": entries}


MESSAGE_STYLE_TRANSLATION_RULES = (
    "把下面每篇日文偶像博客分别翻译成自然简体中文。"
    "保留原文语气、称呼、颜文字、emoji、换行和段落，不要合并不同文章，不要补充解释。"
    "原文中的人名（包括成员姓名和昵称）、歌名、团体名、组合名、节目名、"
    "演唱会名、活动名、作品名以及其他专有名词，必须逐字保留日文原文；"
    "禁止音译、意译、改写或替换成中文译名，即使存在常见中文译名也保留原文。"
)


class BlogTranslator:
    def __init__(self, settings: BlogTranslationSettings) -> None:
        self.settings = settings

    @staticmethod
    def _json_object(value: str) -> dict[str, Any]:
        cleaned = value.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.I)
            cleaned = re.sub(r"\s*```$", "", cleaned)
        match = re.search(r"\{[\s\S]*\}", cleaned)
        if match:
            cleaned = match.group(0)
        try:
            decoded = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise BlogRssError("翻译 API 返回的正文不是有效 JSON") from exc
        if not isinstance(decoded, dict):
            raise BlogRssError("翻译 API 返回格式无效")
        return decoded

    def _request(self, url: str, payload: dict[str, Any], *, api_key: str | None = None) -> dict[str, Any]:
        key = api_key if api_key is not None else self.settings.api_key
        request = Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "User-Agent": "sakamichimsg-blog/1.0",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=120) as response:
                decoded = json.loads(response.read())
        except HTTPError as exc:
            try:
                detail = json.loads(exc.read()).get("error", {}).get("message", "")
            except (json.JSONDecodeError, AttributeError):
                detail = ""
            raise BlogRssError(f"翻译 API 请求失败：{detail or f'HTTP {exc.code}'}") from exc
        except URLError as exc:
            raise BlogRssError(f"无法连接翻译 API：{exc.reason}") from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise BlogRssError(f"翻译 API 返回无效内容：{exc}") from exc
        if not isinstance(decoded, dict):
            raise BlogRssError("翻译 API 返回格式无效")
        return decoded

    def translate_entries(
        self,
        entries: list[dict[str, Any]],
        target_language: str = "简体中文",
        tone_style: str = "自然、亲切、忠实",
    ) -> list[dict[str, str]]:
        if not entries:
            return []
        if not self.settings.api_key:
            raise BlogRssError("Blog 自动翻译已开启，但尚未配置翻译 API Key")
        compact = [
            {
                "id": str(entry.get("id", "")),
                "member": str(entry.get("member") or entry.get("feedTitle") or "乃木坂46")[:80],
                "title": str(entry.get("title", ""))[:300],
                "published": str(entry.get("published", ""))[:80],
                "body": str(
                    entry.get("contentTextMarked")
                    or entry.get("contentText")
                    or entry.get("summary")
                    or ""
                )[:12000],
                "sourceUrl": str(entry.get("link", ""))[:500],
            }
            for entry in entries[:12]
        ]
        system = (
            MESSAGE_STYLE_TRANSLATION_RULES
            + "[IMAGE_1] 等图片占位符必须原样保留并单独成行。\n"
            "member 必须从输入原样复制，不得翻译或改写。\n"
            '只输出 JSON：{"posts":[{"id":"...","member":"...","titleZh":"...","bodyZh":"..."}]}。'
        )
        user = json.dumps(
            {"targetLanguage": target_language[:40], "toneStyle": tone_style[:80], "posts": compact},
            ensure_ascii=False,
        )
        provider = self.settings.provider
        if provider == "openai":
            decoded = self._request(
                "https://api.openai.com/v1/responses",
                {
                    "model": self.settings.model,
                    "store": False,
                    "input": [
                        {"role": "system", "content": [{"type": "input_text", "text": system}]},
                        {"role": "user", "content": [{"type": "input_text", "text": user}]},
                    ],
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
        else:
            endpoint = (
                "https://api.deepseek.com/chat/completions"
                if provider == "deepseek"
                else "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
            )
            decoded = self._request(
                endpoint,
                {
                    "model": self.settings.model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    "response_format": {"type": "json_object"},
                    "stream": False,
                },
            )
            try:
                output_text = str(decoded["choices"][0]["message"]["content"])
            except (KeyError, IndexError, TypeError) as exc:
                raise BlogRssError("翻译 API 返回格式无效") from exc
        parsed = self._json_object(output_text)
        posts = parsed.get("posts", [])
        if not isinstance(posts, list):
            raise BlogRssError("翻译 API 没有返回博客数组")
        original_members = {item["id"]: item["member"] for item in compact}
        result: list[dict[str, str]] = []
        for item in posts:
            if not isinstance(item, dict):
                continue
            item_id = str(item.get("id", ""))
            result.append(
                {
                    "id": item_id,
                    "member": original_members.get(item_id, str(item.get("member", ""))),
                    "titleZh": str(item.get("titleZh", "")).strip(),
                    "bodyZh": str(item.get("bodyZh", "")).strip(),
                }
            )
        return result


def fetch_remote_image(url: str) -> tuple[bytes, str]:
    normalized = normalize_remote_url(url)
    request = Request(
        normalized,
        headers={
            "User-Agent": "Mozilla/5.0 (sakamichimsg Blog RSS)",
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        },
    )
    try:
        with urlopen(request, timeout=45) as response:
            content_type = str(response.headers.get("Content-Type", "application/octet-stream")).split(";", 1)[0]
            if not content_type.lower().startswith("image/"):
                raise BlogRssError("图片地址没有返回图片")
            return _read_limited(response, MAX_IMAGE_BYTES, "图片"), content_type
    except HTTPError as exc:
        raise BlogRssError(f"图片下载失败：HTTP {exc.code}") from exc
    except URLError as exc:
        raise BlogRssError(f"无法下载博客图片：{exc.reason}") from exc
    except OSError as exc:
        raise BlogRssError(f"博客图片连接中断：{exc}") from exc


def _safe_name(value: str, fallback: str = "blog") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" ._")
    return cleaned[:80] or fallback


MEMBER_PROFILES = {
    "伊藤理々杏": ("Ito Riria", "#7f2aa5", "#df3f45"),
    "岩本蓮加": ("Iwamoto Renka", "#df3f45", "#f06aa7"),
    "梅澤美波": ("Umezawa Minami", "#2f66d8", "#5bc8ee"),
    "吉田綾乃クリスティー": ("Yoshida Ayano Christie", "#f06aa7", "#7f2aa5"),
    "遠藤さくら": ("Endo Sakura", "#f06aa7", "#ffffff"),
    "賀喜遥香": ("Kaki Haruka", "#f28a24", "#22a65d"),
    "金川紗耶": ("Kanagawa Saya", "#5bc8ee", "#df3f45"),
    "黒見明香": ("Kuromi Haruka", "#7f2aa5", "#22a65d"),
    "柴田柚菜": ("Shibata Yuna", "#2f66d8", "#9bd84a"),
    "田村真佑": ("Tamura Mayu", "#7f2aa5", "#5bc8ee"),
    "筒井あやめ": ("Tsutsui Ayame", "#7f2aa5", "#7f2aa5"),
    "林瑠奈": ("Hayashi Runa", "#f06aa7", "#f06aa7"),
    "弓木奈於": ("Yumiki Nao", "#df3f45", "#9bd84a"),
    "五百城茉央": ("Ioki Mao", "#28bfc3", "#2f66d8"),
    "池田瑛紗": ("Ikeda Teresa", "#22a65d", "#ffffff"),
    "一ノ瀬美空": ("Ichinose Miku", "#5bc8ee", "#5bc8ee"),
    "井上和": ("Inoue Nagi", "#df3f45", "#ffffff"),
    "岡本姫奈": ("Okamoto Hina", "#7f2aa5", "#2f66d8"),
    "小川彩": ("Ogawa Aya", "#ffffff", "#ffffff"),
    "奥田いろは": ("Okuda Iroha", "#9bd84a", "#f06aa7"),
    "川﨑桜": ("Kawasaki Sakura", "#f06aa7", "#22a65d"),
    "菅原咲月": ("Sugawara Satsuki", "#f06aa7", "#5bc8ee"),
    "冨里奈央": ("Tomisato Nao", "#28bfc3", "#28bfc3"),
    "中西アルノ": ("Nakanishi Aruno", "#5bc8ee", "#28bfc3"),
    "愛宕心響": ("Atago Kokone", "#f06aa7", "#2f66d8"),
    "大越ひなの": ("Okoshi Hinano", "#ffffff", "#f4d23a"),
    "小津玲奈": ("Ozu Reina", "#7f2aa5", "#28bfc3"),
    "川端晃菜": ("Kawabata Hina", "#5bc8ee", "#22a65d"),
    "海邉朱莉": ("Kaibe Akari", "#2f66d8", "#df3f45"),
    "鈴木佑捺": ("Suzuki Yuna", "#5bc8ee", "#ffffff"),
    "瀬戸口心月": ("Setoguchi Mitsuki", "#2f66d8", "#f4d23a"),
    "長嶋凛桜": ("Nagashima Rio", "#f06aa7", "#f28a24"),
    "増田三莉音": ("Masuda Mirine", "#2f66d8", "#2f66d8"),
    "森平麗心": ("Morihira Urumi", "#f4d23a", "#f4d23a"),
    "矢田萌華": ("Yada Moeka", "#ffffff", "#7f2aa5"),
}
FALLBACK_PALETTES = (
    ("#b447c8", "#7f2aa5"),
    ("#8e67d7", "#a84bb8"),
    ("#d05b89", "#a342b3"),
    ("#2b9d94", "#7f2aa5"),
    ("#c28a2c", "#9b4ec1"),
    ("#4d78c7", "#a342b3"),
)


def _member_profile(member: str) -> tuple[str, str, str]:
    compact = re.sub(r"\s+", "", member)
    for name, profile in MEMBER_PROFILES.items():
        if name in compact or compact in name:
            return profile
    digest = int(hashlib.sha256(compact.encode("utf-8")).hexdigest()[:8], 16)
    first, second = FALLBACK_PALETTES[digest % len(FALLBACK_PALETTES)]
    return "Nogizaka46 Member", first, second


def roman_name(member: str) -> str:
    """The name in Latin letters, if this member is known."""
    profile = MEMBER_PROFILES.get("".join(member.split()))
    return profile[0] if profile else ""


def member_look(member: str) -> dict[str, Any]:
    """Name in Latin letters and the colours a post is shown in."""

    def luminance(color: str) -> float:
        channels = (int(color[index:index + 2], 16) / 255 for index in (1, 3, 5))
        linear = (
            value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
            for value in channels
        )
        return sum(weight * value for weight, value in zip((0.2126, 0.7152, 0.0722), linear))

    roman, first, second = _member_profile(member)
    # A white penlight cannot colour a title, so the member's other one does.
    readable = [color for color in (first, second) if luminance(color) < 0.78]
    title = readable[0] if readable else FALLBACK_PALETTES[0][0]
    return {"roman": roman, "colors": [title, second]}


def _translated_blocks(entry: dict[str, Any], body: str) -> list[dict[str, Any]]:
    images = entry.get("images", []) if isinstance(entry.get("images"), list) else []
    marker_pattern = re.compile(r"(\[IMAGE_(\d+)\])")
    parts = marker_pattern.split(body)
    if any(marker_pattern.fullmatch(part or "") for part in parts):
        blocks: list[dict[str, Any]] = []
        for part in parts:
            marker = marker_pattern.fullmatch(part or "")
            if marker:
                index = int(marker.group(2)) - 1
                if 0 <= index < len(images):
                    blocks.append({"type": "image", "imageIndex": index})
            elif part.strip():
                blocks.extend(
                    {"type": "text", "text": value.strip()}
                    for value in re.split(r"\n{2,}", part)
                    if value.strip()
                )
        return blocks
    original = entry.get("contentBlocks", [])
    original = original if isinstance(original, list) else []
    image_positions = [i for i, block in enumerate(original) if isinstance(block, dict) and block.get("type") == "image"]
    paragraphs = [value.strip() for value in re.split(r"\n{2,}", body) if value.strip()]
    if not image_positions:
        return [{"type": "text", "text": value} for value in paragraphs] + [
            {"type": "image", "imageIndex": index} for index in range(len(images))
        ]
    segments = len(image_positions) + 1
    counts = [0] * segments
    for index in range(len(paragraphs)):
        counts[min(segments - 1, index * segments // max(1, len(paragraphs)))] += 1
    blocks = []
    cursor = 0
    for segment, count in enumerate(counts):
        for value in paragraphs[cursor:cursor + count]:
            blocks.append({"type": "text", "text": value})
        cursor += count
        if segment < len(image_positions):
            source = original[image_positions[segment]]
            blocks.append({"type": "image", "imageIndex": int(source.get("imageIndex", segment))})
    return blocks


class BlogImageRenderer:
    def __init__(self, root: Path, settings: BlogSettings) -> None:
        self.root = root
        self.settings = settings

    def render(
        self,
        entry: dict[str, Any],
        translation: dict[str, str],
        image_paths: dict[int, Path],
        output: Path,
    ) -> list[Path]:
        try:
            from PIL import Image, ImageDraw, ImageFont
        except ImportError as exc:
            raise BlogRssError("后台 PNG 运行库尚未打包，请重新安装完整版本") from exc
        width, height = self.settings.page_width, self.settings.page_height
        scale = width / 1080
        margin = int(76 * scale)
        footer_height = int(74 * scale)
        body_size = max(26, int(39 * scale))
        body_line = int(body_size * 1.65)
        title_size = max(38, int(58 * scale))
        label_size = max(18, int(24 * scale))
        font_root = self.root / "assets" / "fonts" / "nogizaka-message"
        cjk_path = font_root / "NotoSansSC-VF.ttf"
        regular_path = cjk_path if cjk_path.is_file() else font_root / "NotoSansJP-Regular.ttf"
        bold_path = cjk_path if cjk_path.is_file() else font_root / "NotoSansJP-SemiBold.ttf"
        if not regular_path.is_file() or not bold_path.is_file():
            raise BlogRssError("找不到 Blog PNG 所需字体")
        regular = ImageFont.truetype(str(regular_path), body_size)
        bold = ImageFont.truetype(str(bold_path), title_size)
        label_font = ImageFont.truetype(str(bold_path), label_size)
        if cjk_path.is_file():
            regular.set_variation_by_name("Regular")
            bold.set_variation_by_name("Bold")
            label_font.set_variation_by_name("Bold")
        emoji_path = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "seguiemj.ttf"
        emoji_fonts: dict[int, Any] = {}
        if emoji_path.is_file():
            emoji_fonts = {
                id(regular): ImageFont.truetype(
                    str(emoji_path), max(12, int(body_size * 0.72))
                ),
                id(bold): ImageFont.truetype(
                    str(emoji_path), max(12, int(title_size * 0.72))
                ),
                id(label_font): ImageFont.truetype(
                    str(emoji_path), max(10, int(label_size * 0.72))
                ),
            }
        member = str(translation.get("member") or entry.get("member") or "乃木坂46")
        title = str(translation.get("titleZh") or entry.get("title") or "Untitled")
        body = str(translation.get("bodyZh") or entry.get("contentText") or "暂无正文")
        roman, accent_a, accent_b = _member_profile(member)
        blocks = _translated_blocks(entry, body)
        output.mkdir(parents=True, exist_ok=True)
        pages: list[Any] = []
        draws: list[Any] = []
        cursors: list[int] = []

        def color(value: str) -> tuple[int, int, int]:
            value = value.lstrip("#")
            return tuple(int(value[index:index + 2], 16) for index in (0, 2, 4))

        accent_one, accent_two = color(accent_a), color(accent_b)
        theme_bg = {
            "official": (255, 255, 255),
            "violet": (249, 246, 253),
            "sakura": (255, 247, 250),
            "ink": (245, 244, 239),
        }[self.settings.theme]

        missing_masks: dict[int, bytes] = {}
        glyph_support: dict[tuple[int, str], bool] = {}

        def glyph_runs(value: str, font: Any) -> list[tuple[str, Any]]:
            emoji_font = emoji_fonts.get(id(font))
            runs: list[tuple[str, Any]] = []
            for char in str(value):
                if char in {"\ufe0e", "\ufe0f"}:
                    continue
                selected = font
                if emoji_font is not None and not char.isspace():
                    key = (id(font), char)
                    supported = glyph_support.get(key)
                    if supported is None:
                        missing = missing_masks.setdefault(
                            id(font), bytes(font.getmask(chr(0x10FFFF)))
                        )
                        supported = bytes(font.getmask(char)) != missing
                        glyph_support[key] = supported
                    if not supported:
                        selected = emoji_font
                if runs and runs[-1][1] is selected:
                    runs[-1] = (runs[-1][0] + char, selected)
                else:
                    runs.append((char, selected))
            return runs

        def text_width(draw: Any, value: str, font: Any) -> float:
            return sum(
                float(draw.textlength(run, font=run_font))
                for run, run_font in glyph_runs(value, font)
            )

        def draw_text(
            draw: Any,
            position: tuple[float, float],
            value: str,
            font: Any,
            fill: Any,
        ) -> None:
            x, y = position
            primary_bottom = font.getbbox("国")[3]
            for run, run_font in glyph_runs(value, font):
                run_bottom = run_font.getbbox(run or "国")[3]
                draw.text(
                    (x, y + primary_bottom - run_bottom),
                    run,
                    font=run_font,
                    fill=fill,
                )
                x += float(draw.textlength(run, font=run_font))

        def wrap(draw: Any, text: str, font: Any, max_width: int) -> list[str]:
            lines: list[str] = []
            for paragraph in str(text).replace("\r", "").split("\n"):
                if not paragraph:
                    lines.append("")
                    continue
                current = ""
                for char in paragraph:
                    candidate = current + char
                    if current and text_width(draw, candidate, font) > max_width:
                        lines.append(current)
                        current = char
                    else:
                        current = candidate
                if current:
                    lines.append(current)
            return lines or [""]

        def new_page(first: bool = False) -> tuple[Any, Any, int]:
            image = Image.new("RGB", (width, height), theme_bg)
            draw = ImageDraw.Draw(image)
            draw.rectangle((0, 0, width, max(7, int(8 * scale))), fill=accent_one)
            glow = int(150 * scale)
            for offset in range(glow):
                ratio = 1 - offset / max(1, glow)
                left = tuple(int(theme_bg[i] * (1 - ratio * 0.11) + accent_one[i] * ratio * 0.11) for i in range(3))
                right = tuple(int(theme_bg[i] * (1 - ratio * 0.11) + accent_two[i] * ratio * 0.11) for i in range(3))
                draw.line((offset, 0, offset, height), fill=left)
                draw.line((width - 1 - offset, 0, width - 1 - offset, height), fill=right)
            if first:
                draw_text(
                    draw,
                    (margin, int(52 * scale)),
                    "NOGIZAKA46  BLOG",
                    label_font,
                    accent_one,
                )
                draw_text(
                    draw,
                    (margin, int(92 * scale)),
                    f"{roman}  /  {member}",
                    label_font,
                    (86, 89, 101),
                )
                y = int(154 * scale)
                for line in wrap(draw, title, bold, width - margin * 2):
                    draw_text(draw, (margin, y), line, bold, (31, 35, 48))
                    y += int(title_size * 1.28)
                published = format_blog_time(str(entry.get("published", "")))
                draw_text(
                    draw,
                    (margin, y + int(12 * scale)),
                    published,
                    label_font,
                    (125, 128, 140),
                )
                y += int(78 * scale)
            else:
                short_title = title if len(title) <= 34 else title[:33] + "…"
                draw_text(
                    draw,
                    (margin, int(52 * scale)),
                    f"{member}  ·  {short_title}",
                    label_font,
                    accent_one,
                )
                y = int(118 * scale)
            draw.line((margin, y, width - margin, y), fill=accent_one, width=max(2, int(3 * scale)))
            pages.append(image)
            draws.append(draw)
            cursors.append(y + int(44 * scale))
            return image, draw, cursors[-1]

        page, draw, y = new_page(True)
        bottom = height - footer_height - int(26 * scale)
        max_body_width = width - margin * 2

        def switch_page() -> tuple[Any, Any, int]:
            return new_page(False)

        for block in blocks:
            if block.get("type") == "image":
                try:
                    source_index = int(block.get("imageIndex", -1))
                except (TypeError, ValueError):
                    continue
                source_path = image_paths.get(source_index)
                if source_path is None or not source_path.is_file():
                    continue
                with Image.open(source_path) as opened:
                    photo = opened.convert("RGB")
                    max_h = int(600 * scale)
                    ratio = min(max_body_width / photo.width, max_h / photo.height, 1.0)
                    size = (max(1, int(photo.width * ratio)), max(1, int(photo.height * ratio)))
                    photo = photo.resize(size, Image.Resampling.LANCZOS)
                    needed = photo.height + int(34 * scale)
                    if y + needed > bottom:
                        page, draw, y = switch_page()
                    x = margin + (max_body_width - photo.width) // 2
                    page.paste(photo, (x, y))
                    y += needed
                continue
            paragraph = str(block.get("text", "")).strip()
            if not paragraph:
                continue
            for line in wrap(draw, paragraph, regular, max_body_width):
                if y + body_line > bottom:
                    page, draw, y = switch_page()
                draw_text(draw, (margin, y), line, regular, (34, 39, 54))
                y += body_line
            y += int(24 * scale)

        page_paths: list[Path] = []
        total = len(pages)
        link = str(entry.get("link", ""))
        for index, (image, draw) in enumerate(zip(pages, draws), start=1):
            footer_y = height - int(52 * scale)
            draw_text(
                draw,
                (margin, footer_y),
                "Translated by sakamichimsg",
                label_font,
                (132, 135, 146),
            )
            page_text = f"{index} / {total}"
            page_width = text_width(draw, page_text, label_font)
            draw_text(
                draw,
                (width - margin - page_width, footer_y),
                page_text,
                label_font,
                accent_one,
            )
            path = output / f"page-{index:02d}.png"
            image.save(path, format="PNG", optimize=True)
            page_paths.append(path)
        (output / "source.txt").write_text(link + "\n", encoding="utf-8")
        return page_paths


def format_blog_time(value: str) -> str:
    raw = value.strip()
    if not raw:
        return "未注明发布时间"
    parsed: datetime | None = None
    try:
        parsed = parsedate_to_datetime(raw)
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return raw[:80]
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone().strftime("%Y.%m.%d  %H:%M")


class BlogStore:
    PUBLIC_COLUMNS = (
        "entry_id, member_name, title, link, published, status, attempts, last_error,"
        " archive_directory, page_paths_json, first_seen_at, last_seen_at, sent_at"
    )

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
                CREATE TABLE IF NOT EXISTS blog_entries (
                    entry_id TEXT PRIMARY KEY,
                    feed_url TEXT NOT NULL,
                    member_name TEXT NOT NULL,
                    title TEXT NOT NULL,
                    link TEXT NOT NULL,
                    published TEXT NOT NULL,
                    entry_json TEXT NOT NULL,
                    translation_json TEXT NOT NULL DEFAULT '{}',
                    page_paths_json TEXT NOT NULL DEFAULT '[]',
                    archive_directory TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_retry_at REAL,
                    last_error TEXT NOT NULL DEFAULT '',
                    first_seen_at REAL NOT NULL,
                    last_seen_at REAL NOT NULL,
                    sent_at REAL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS blog_deliveries (
                    entry_id TEXT NOT NULL,
                    chat_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (entry_id, chat_id)
                )
                """
            )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS blog_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
            connection.execute(
                "UPDATE blog_entries SET status='failed', next_retry_at=0, last_error='上次处理意外中断' WHERE status='processing'"
            )

    def initialized(self) -> bool:
        with self.lock, closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT value FROM blog_metadata WHERE key='feed_initialized'"
            ).fetchone()
        return bool(row and str(row["value"]) == "1")

    def mark_initialized(self) -> None:
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute(
                "INSERT OR REPLACE INTO blog_metadata (key, value) VALUES ('feed_initialized', '1')"
            )

    def discover(self, entry: dict[str, Any], *, baseline: bool) -> tuple[bool, str]:
        now = time.time()
        entry_id = str(entry.get("id", ""))
        payload = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
        with self.lock, closing(self._connect()) as connection, connection:
            row = connection.execute(
                "SELECT status FROM blog_entries WHERE entry_id=?", (entry_id,)
            ).fetchone()
            if row:
                connection.execute(
                    "UPDATE blog_entries SET last_seen_at=?, entry_json=? WHERE entry_id=?",
                    (now, payload, entry_id),
                )
                return False, str(row["status"])
            status = "baseline" if baseline else "pending"
            connection.execute(
                """
                INSERT INTO blog_entries
                    (entry_id, feed_url, member_name, title, link, published,
                     entry_json, status, first_seen_at, last_seen_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry_id,
                    str(entry.get("sourceUrl", "")),
                    str(entry.get("member") or entry.get("feedTitle") or "乃木坂46"),
                    str(entry.get("title", "")),
                    str(entry.get("link", "")),
                    str(entry.get("published", "")),
                    payload,
                    status,
                    now,
                    now,
                ),
            )
            return True, status

    def claim_due(self, limit: int = 10) -> list[dict[str, Any]]:
        now = time.time()
        with self.lock, closing(self._connect()) as connection, connection:
            rows = connection.execute(
                """
                SELECT * FROM blog_entries
                WHERE status IN ('pending','failed')
                  AND (next_retry_at IS NULL OR next_retry_at <= ?)
                  AND attempts < 6
                ORDER BY first_seen_at ASC
                LIMIT ?
                """,
                (now, max(1, min(int(limit), 50))),
            ).fetchall()
            claimed: list[dict[str, Any]] = []
            for row in rows:
                changed = connection.execute(
                    "UPDATE blog_entries SET status='processing', attempts=attempts+1 WHERE entry_id=? AND status IN ('pending','failed')",
                    (str(row["entry_id"]),),
                )
                if changed.rowcount:
                    item = dict(row)
                    item["attempts"] = int(item["attempts"]) + 1
                    try:
                        item["entry"] = json.loads(str(item["entry_json"]))
                    except json.JSONDecodeError:
                        item["entry"] = {}
                    claimed.append(item)
            return claimed

    def prepared(self, entry_id: str, translation: dict[str, Any], pages: list[Path], archive: Path) -> None:
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute(
                """
                UPDATE blog_entries
                SET translation_json=?, page_paths_json=?, archive_directory=?, last_error=''
                WHERE entry_id=?
                """,
                (
                    json.dumps(translation, ensure_ascii=False),
                    json.dumps([str(path) for path in pages], ensure_ascii=False),
                    str(archive),
                    entry_id,
                ),
            )

    def delivery_status(self, entry_id: str, chat_id: str) -> str:
        with self.lock, closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT status FROM blog_deliveries WHERE entry_id=? AND chat_id=?",
                (entry_id, chat_id),
            ).fetchone()
        return str(row["status"]) if row else "pending"

    def mark_delivery(self, entry_id: str, chat_id: str, status: str, error: str = "") -> None:
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute(
                """
                INSERT INTO blog_deliveries (entry_id, chat_id, status, attempts, last_error, updated_at)
                VALUES (?, ?, ?, 1, ?, ?)
                ON CONFLICT(entry_id, chat_id) DO UPDATE SET
                    status=excluded.status,
                    attempts=blog_deliveries.attempts+1,
                    last_error=excluded.last_error,
                    updated_at=excluded.updated_at
                """,
                (entry_id, chat_id, status, error[:1000], time.time()),
            )

    def sent(self, entry_id: str) -> None:
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute(
                "UPDATE blog_entries SET status='sent', sent_at=?, next_retry_at=NULL, last_error='' WHERE entry_id=?",
                (time.time(), entry_id),
            )

    def archived(self, entry_id: str) -> None:
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute(
                "UPDATE blog_entries SET status='archived', next_retry_at=NULL, last_error='' WHERE entry_id=?",
                (entry_id,),
            )

    def failed(self, entry_id: str, error: str, attempts: int, *, uncertain: bool = False) -> None:
        delays = (60, 300, 900, 1800, 3600, 21600)
        status = "uncertain" if uncertain else "failed"
        retry = None if uncertain else time.time() + delays[min(max(attempts - 1, 0), len(delays) - 1)]
        with self.lock, closing(self._connect()) as connection, connection:
            connection.execute(
                "UPDATE blog_entries SET status=?, next_retry_at=?, last_error=? WHERE entry_id=?",
                (status, retry, error[:2000], entry_id),
            )

    def retry(self, entry_id: str, *, force_uncertain: bool = False) -> None:
        with self.lock, closing(self._connect()) as connection, connection:
            row = connection.execute(
                "SELECT status FROM blog_entries WHERE entry_id=?", (entry_id,)
            ).fetchone()
            if not row:
                raise BlogRssError("找不到这篇 Blog 记录")
            if str(row["status"]) == "uncertain" and not force_uncertain:
                raise BlogRssError("Telegram 接收状态不明，确认频道未收到后才能强制重试")
            connection.execute(
                "UPDATE blog_entries SET status='pending', attempts=0, next_retry_at=0, last_error='' WHERE entry_id=?",
                (entry_id,),
            )
            if force_uncertain:
                connection.execute(
                    "UPDATE blog_deliveries SET status='pending', last_error='' WHERE entry_id=? AND status='uncertain'",
                    (entry_id,),
                )

    def list(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.lock, closing(self._connect()) as connection:
            rows = connection.execute(
                f"SELECT {self.PUBLIC_COLUMNS} FROM blog_entries"
                " ORDER BY first_seen_at DESC LIMIT ?",
                (max(1, min(int(limit), 200)),),
            ).fetchall()
        return [self._public(row) for row in rows]

    def get(self, entry_id: str) -> dict[str, Any]:
        with self.lock, closing(self._connect()) as connection:
            row = connection.execute(
                f"SELECT {self.PUBLIC_COLUMNS} FROM blog_entries WHERE entry_id=?", (entry_id,)
            ).fetchone()
        if row is None:
            raise BlogRssError("找不到这篇 Blog")
        return self._public(row)

    @staticmethod
    def _public(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        try:
            pages = json.loads(str(item.pop("page_paths_json")))
        except json.JSONDecodeError:
            pages = []
        item["page_count"] = len(pages) if isinstance(pages, list) else 0
        for key in ("first_seen_at", "last_seen_at", "sent_at"):
            value = item.get(key)
            item[key] = datetime.fromtimestamp(float(value), tz=UTC).isoformat() if value else ""
        return item

    def stats(self) -> dict[str, int]:
        with self.lock, closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT status, COUNT(*) AS count FROM blog_entries GROUP BY status"
            ).fetchall()
        counts = {str(row["status"]): int(row["count"]) for row in rows}
        counts["total"] = sum(counts.values())
        counts["active"] = sum(counts.get(key, 0) for key in ("pending", "processing", "failed", "uncertain"))
        return counts


class BlogRssManager:
    def __init__(
        self,
        root: Path,
        config_provider: Callable[[], dict[str, Any]],
        target_provider: Callable[[], list[str]],
        sender: Callable[[dict[str, Any], list[Path], str], int],
        notification: Callable[[str], None],
        report_store: Any | None = None,
        feed_fetcher: Callable[[str, int], dict[str, Any]] = fetch_feed,
        translator_factory: Callable[[BlogTranslationSettings], BlogTranslator] = BlogTranslator,
        renderer_factory: Callable[[Path, BlogSettings], BlogImageRenderer] = BlogImageRenderer,
    ) -> None:
        self.root = root
        self.config_provider = config_provider
        self.target_provider = target_provider
        self.sender = sender
        self.notification = notification
        self.report_store = report_store
        self.feed_fetcher = feed_fetcher
        self.translator_factory = translator_factory
        self.renderer_factory = renderer_factory
        self.store = BlogStore(root / "state" / "blog-rss.sqlite3")
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self.run_lock = threading.Lock()
        self.status_lock = threading.RLock()
        self.thread: threading.Thread | None = None
        self.runtime: dict[str, Any] = {
            "running": False,
            "cycle_running": False,
            "last_cycle_started": "",
            "last_cycle_finished": "",
            "next_cycle": "",
            "last_error": "",
            "last_feed_count": 0,
            "new_entries": 0,
            "baseline_entries": 0,
            "sent_entries": 0,
        }
        self._last_notice = ""

    def settings(self) -> BlogSettings:
        return BlogSettings.load(self.config_provider())

    def start(self) -> None:
        with self.status_lock:
            if self.thread and self.thread.is_alive():
                return
            self.stop_event.clear()
            self.thread = threading.Thread(target=self._loop, name="sakamichimsg-blog-rss", daemon=True)
            self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.wake_event.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=15)

    def trigger(self) -> None:
        self.wake_event.set()

    def retry(self, entry_id: str, *, force_uncertain: bool = False) -> dict[str, Any]:
        self.store.retry(entry_id, force_uncertain=force_uncertain)
        self.start()
        self.trigger()
        return self.status()

    def status(self) -> dict[str, Any]:
        try:
            settings = self.settings()
            public_settings = settings.public()
        except BlogRssError as exc:
            public_settings = {"enabled": False, "error": str(exc)}
        with self.status_lock:
            runtime = dict(self.runtime)
            runtime["running"] = bool(self.thread and self.thread.is_alive())
        runtime["settings"] = public_settings
        runtime["store"] = self.store.stats()
        runtime["entries"] = self.store.list(30)
        return runtime

    def _set_runtime(self, **values: Any) -> None:
        with self.status_lock:
            self.runtime.update(values)

    def _loop(self) -> None:
        self._set_runtime(running=True)
        try:
            while not self.stop_event.is_set():
                try:
                    settings = self.settings()
                    if settings.enabled:
                        self._cycle(settings)
                    else:
                        self._set_runtime(next_cycle="", last_error="")
                except Exception as exc:
                    self._set_runtime(last_error=str(exc)[:1000])
                    self._notify_once(f"乃木坂 Blog RSS 后台异常：{exc}")
                try:
                    interval = self.settings().poll_interval_seconds
                except BlogRssError:
                    interval = 300
                next_at = datetime.fromtimestamp(time.time() + interval, tz=UTC).isoformat()
                self._set_runtime(next_cycle=next_at)
                self.wake_event.wait(interval)
                self.wake_event.clear()
        finally:
            self._set_runtime(running=False, cycle_running=False, next_cycle="")

    def _notify_once(self, message: str) -> None:
        fingerprint = hashlib.sha256(message.encode("utf-8")).hexdigest()
        if fingerprint == self._last_notice:
            return
        self._last_notice = fingerprint
        try:
            self.notification(message)
        except Exception:
            pass

    def _report(self, metric: str, entry: dict[str, Any], page_count: int = 1) -> None:
        if self.report_store is None:
            return
        member = str(entry.get("member") or entry.get("feedTitle") or "乃木坂46 Blog")
        group_id = int(hashlib.sha256(member.encode("utf-8")).hexdigest()[:8], 16) % 2_000_000_000 + 1
        base_id = int(hashlib.sha256(str(entry.get("id", "")).encode("utf-8")).hexdigest()[:12], 16) % 1_900_000_000 + 1
        try:
            if metric == "sent":
                self.report_store.record_message(
                    SERVICE_ID,
                    group_id,
                    member,
                    {"id": base_id, "type": "text"},
                )
                for index in range(max(1, page_count)):
                    self.report_store.record_message(
                        SERVICE_ID,
                        group_id,
                        member,
                        {"id": base_id + index + 1, "type": "photo"},
                    )
            elif metric == "failed":
                self.report_store.record_failure(SERVICE_ID, group_id, member, base_id)
            elif metric == "duplicate":
                self.report_store.record_duplicate(SERVICE_ID, group_id, member, base_id)
        except Exception:
            pass

    def _cycle(self, settings: BlogSettings) -> None:
        if not self.run_lock.acquire(blocking=False):
            return
        started = datetime.now(tz=UTC).isoformat()
        self._set_runtime(cycle_running=True, last_cycle_started=started, last_error="")
        try:
            baseline = not self.store.initialized()
            feed_count = new_count = baseline_count = 0
            for url in settings.rss_urls:
                parsed = self.feed_fetcher(url, MAX_FEED_ENTRIES)
                entries = parsed.get("entries", []) if isinstance(parsed, dict) else []
                if not isinstance(entries, list):
                    raise BlogRssError("RSS 返回的博客列表无效")
                feed_count += len(entries)
                for entry in entries:
                    if not isinstance(entry, dict) or not str(entry.get("id", "")):
                        continue
                    is_new, status = self.store.discover(entry, baseline=baseline)
                    if is_new and status == "pending":
                        new_count += 1
                    elif is_new and status == "baseline":
                        baseline_count += 1
                    elif not baseline:
                        self._report("duplicate", entry)
            if baseline:
                self.store.mark_initialized()
            sent_count = 0
            for record in self.store.claim_due(10):
                if self.stop_event.is_set():
                    break
                if self._process(record, settings):
                    sent_count += 1
            self._set_runtime(
                last_feed_count=feed_count,
                new_entries=new_count,
                baseline_entries=baseline_count,
                sent_entries=int(self.runtime.get("sent_entries", 0)) + sent_count,
            )
        finally:
            self._set_runtime(
                cycle_running=False,
                last_cycle_finished=datetime.now(tz=UTC).isoformat(),
            )
            self.run_lock.release()

    def _archive_directory(self, entry: dict[str, Any]) -> Path:
        published = format_blog_time(str(entry.get("published", "")))
        date_match = re.search(r"\d{4}\.\d{2}\.\d{2}", published)
        date_part = date_match.group(0).replace(".", "-") if date_match else datetime.now().strftime("%Y-%m-%d")
        member = _safe_name(str(entry.get("member") or entry.get("feedTitle") or "乃木坂46"))
        entry_id = _safe_name(str(entry.get("id", "blog")))
        return self.root / "downloads" / "blog" / date_part / member / entry_id

    def _download_images(self, entry: dict[str, Any], archive: Path) -> dict[int, Path]:
        images = entry.get("images", []) if isinstance(entry.get("images"), list) else []
        media = archive / "media"
        media.mkdir(parents=True, exist_ok=True)
        paths: dict[int, Path] = {}
        for index, item in enumerate(images[:MAX_ENTRY_IMAGES]):
            if not isinstance(item, dict) or not str(item.get("url", "")):
                continue
            try:
                data, content_type = fetch_remote_image(str(item["url"]))
            except BlogRssError:
                continue
            suffix = mimetypes.guess_extension(content_type) or Path(urlparse(str(item["url"])).path).suffix
            if suffix.lower() in {".jpe", ".jpeg"}:
                suffix = ".jpg"
            if not re.fullmatch(r"\.[A-Za-z0-9]{1,8}", suffix or ""):
                suffix = ".img"
            path = media / f"{index + 1:02d}{suffix.lower()}"
            path.write_bytes(data)
            paths[index] = path
        return paths

    def _process(self, record: dict[str, Any], settings: BlogSettings) -> bool:
        entry_id = str(record.get("entry_id", ""))
        attempts = int(record.get("attempts", 1) or 1)
        entry = record.get("entry", {})
        if not isinstance(entry, dict):
            self.store.failed(entry_id, "Blog 队列数据无效", attempts)
            return False
        try:
            translation: dict[str, str]
            if settings.translation.enabled:
                posts = self.translator_factory(settings.translation).translate_entries([entry])
                translation = posts[0] if posts else {}
                if not translation.get("bodyZh"):
                    raise BlogRssError("Blog 翻译没有返回中文正文")
            else:
                translation = {
                    "id": entry_id,
                    "member": str(entry.get("member", "")),
                    "titleZh": str(entry.get("title", "")),
                    "bodyZh": str(entry.get("contentTextMarked") or entry.get("contentText") or ""),
                }
            archive = self._archive_directory(entry)
            archive.mkdir(parents=True, exist_ok=True)
            (archive / "entry.json").write_text(
                json.dumps(entry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            (archive / "translation.json").write_text(
                json.dumps(translation, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            image_paths = self._download_images(entry, archive)
            pages = (
                self.renderer_factory(RESOURCE_ROOT, settings).render(entry, translation, image_paths, archive / "rendered")
                if settings.render_png
                else []
            )
            if settings.render_png and not pages:
                raise BlogRssError("Blog 排版图片没有生成")
            self.store.prepared(entry_id, translation, pages, archive)
            if not settings.auto_send:
                self.store.archived(entry_id)
                return True
            targets = self.target_provider()
            if not targets:
                raise BlogRssError("尚未配置 Blog Telegram 内容目标")
            failures: list[str] = []
            uncertain = False
            for target in targets:
                state = self.store.delivery_status(entry_id, target)
                if state == "delivered":
                    continue
                if state == "uncertain":
                    failures.append(f"{target}: 上次投递状态不明")
                    uncertain = True
                    continue
                try:
                    self.sender(entry | {"translation": translation}, pages, target)
                    self.store.mark_delivery(entry_id, target, "delivered")
                except BlogDeliveryUncertainError as exc:
                    self.store.mark_delivery(entry_id, target, "uncertain", str(exc))
                    failures.append(f"{target}: {exc}")
                    uncertain = True
                except Exception as exc:
                    self.store.mark_delivery(entry_id, target, "failed", str(exc))
                    failures.append(f"{target}: {exc}")
            if failures:
                raise BlogDeliveryUncertainError("；".join(failures)) if uncertain else BlogRssError("；".join(failures))
            self.store.sent(entry_id)
            self._report("sent", entry, len(pages))
            return True
        except BlogDeliveryUncertainError as exc:
            self.store.failed(entry_id, str(exc), attempts, uncertain=True)
            self._report("failed", entry)
            self._notify_once(
                f"乃木坂 Blog Telegram 投递状态不明，已停止自动重发。\n成员：{entry.get('member', '')}\n标题：{entry.get('title', '')}\n{exc}"
            )
        except Exception as exc:
            self.store.failed(entry_id, str(exc), attempts)
            self._report("failed", entry)
            if attempts >= 3:
                self._notify_once(
                    f"乃木坂 Blog 自动处理连续失败。\n成员：{entry.get('member', '')}\n标题：{entry.get('title', '')}\n{exc}"
                )
        return False


def public_providers() -> dict[str, dict[str, str]]:
    return {
        "openai": {"label": "OpenAI", "defaultModel": "gpt-5.4-mini"},
        "gemini": {"label": "Gemini", "defaultModel": "gemini-2.5-flash"},
        "deepseek": {"label": "DeepSeek", "defaultModel": "deepseek-v4-flash"},
    }
