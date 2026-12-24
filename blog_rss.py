"""Reads the feeds of blogs and news, translates them and draws blogs as pictures."""

from __future__ import annotations

import hashlib
import html
import ipaddress
import json
import os
import re
import socket
import ssl
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urljoin, urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree

import wording
from history import JAPAN
from site_sources import (
    DEFAULT_SERVER,
    SOURCES,
    article_key,
    feed_address,
    kind_of,
    source_of,
    split_server,
    utc_moment,
    without_key,
)


UTC = timezone.utc
MAX_RSS_BYTES = 8_000_000
MAX_IMAGE_BYTES = 20_000_000
IMAGE_SECONDS = 25  # without a sign of life from the site
MAX_FEED_ENTRIES = 100
MAX_ENTRY_IMAGES = 40
MAX_ENTRY_LINKS = 40
# One answer of a translation service has room for about this much.
TRANSLATION_PART = 3500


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


PICTURES = ("online", "small", "original")
FLAGS = ("receive", "notify", "translate", "telegram", "qq")


def _source_flags(raw: dict[str, Any]) -> dict[str, dict[str, bool]]:
    """What happens with each of the four sources.

    News is only translated or sent on when somebody asked for it.
    """
    saved = raw.get("sources")
    saved = saved if isinstance(saved, dict) else {}
    result = {}
    for source in SOURCES:
        is_blog = kind_of(source) == "blog"
        flags = {
            "receive": True,
            "notify": True,
            "translate": is_blog,
            # The first versions only knew this one blog.
            "telegram": source == SOURCES[0] and raw.get("auto_send", True) is True,
            "qq": False,
        }
        own = saved.get(source)
        own = own if isinstance(own, dict) else {}
        result[source] = flags | {name: own[name] is True for name in FLAGS if name in own}
    return result


@dataclass(frozen=True)
class BlogSettings:
    enabled: bool
    server: str
    server_key: str
    extra_urls: tuple[str, ...]
    sources: dict[str, dict[str, bool]]
    subscribed_only: bool
    pictures: str
    poll_interval_seconds: int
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
        urls = raw.get("rss_urls", [])
        if isinstance(urls, str):
            urls = urls.splitlines()
        if not isinstance(urls, list):
            raise BlogRssError("blog_rss.rss_urls 必须是数组")
        urls = [str(value).strip() for value in urls if str(value).strip()]
        if "server" in raw:
            server, server_key = str(raw["server"] or "").strip(), str(raw.get("server_key") or "").strip()
        else:
            # Before 1.6 every feed had to be written out.
            servers = [split_server(url) for url in urls if re.search(r"/nogizaka46/blog/?(?:\?|$)", url)]
            server, server_key = servers[0] if servers else ("" if urls else DEFAULT_SERVER, "")
            urls = [
                url for url in urls
                if server != split_server(url)[0] or not re.search(r"46/(?:blog|news)/?(?:\?|$)", url)
            ]
        if server:
            server = normalize_remote_url(server, own_server=True).rstrip("/")
        extra_urls = tuple(dict.fromkeys(normalize_remote_url(url, own_server=True) for url in urls))
        if not server and not extra_urls:
            raise BlogRssError("请填写 RSS 服务器地址")
        try:
            interval = int(raw.get("poll_interval_seconds", 300))
        except (TypeError, ValueError) as exc:
            raise BlogRssError("RSS 检查间隔必须是整数") from exc
        if not 60 <= interval <= 86400:
            raise BlogRssError("RSS 检查间隔必须在 1 分钟到 24 小时之间")
        theme = str(raw.get("theme", "official")).strip().lower()
        if theme not in {"official", "violet", "sakura", "ink"}:
            raise BlogRssError("Blog 图片模板无效")
        pictures = str(raw.get("pictures", "small"))
        if pictures not in PICTURES:
            raise BlogRssError("照片的保存方式无效")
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
            server=server,
            server_key=server_key,
            extra_urls=extra_urls,
            sources=_source_flags(raw),
            subscribed_only=raw.get("subscribed_only") is True,
            pictures=pictures,
            poll_interval_seconds=interval,
            render_png=bool(raw.get("render_png", False)),
            theme=theme,
            page_width=page_width,
            page_height=page_height,
            translation=translation,
        )

    def feeds(self) -> list[tuple[str, str]]:
        """Every address to read, and which of the sources it belongs to."""
        own = [
            (source, feed_address(self.server, self.server_key, source))
            for source in SOURCES if self.server and self.sources[source]["receive"]
        ]
        return own + [(source_of(url), url) for url in self.extra_urls]

    def public(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "server": self.server,
            "server_key_set": bool(self.server_key),
            "extra_urls": list(self.extra_urls),
            "sources": self.sources,
            "subscribed_only": self.subscribed_only,
            "pictures": self.pictures,
            "poll_interval_seconds": self.poll_interval_seconds,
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


def normalize_remote_url(value: Any, *, own_server: bool = False) -> str:
    """Only the server the user typed in may be on this computer or at home."""
    raw = str(value or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise BlogRssError("RSS 或图片地址必须是有效的 HTTP/HTTPS URL")
    if own_server:
        return parsed.geturl()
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
    # Python says nothing when the connection ends too early.
    if declared.isdigit() and len(data) < int(declared):
        raise ConnectionResetError(f"{label}没有传完")
    return data


def _unpacked(payload: bytes, encoding: str) -> bytes:
    if encoding.lower() != "gzip":
        return payload
    unpacker = zlib.decompressobj(wbits=31)
    try:
        data = unpacker.decompress(payload, MAX_RSS_BYTES)
    except zlib.error as exc:
        raise BlogRssError("RSS 内容不完整") from exc
    if unpacker.unconsumed_tail:
        raise BlogRssError("RSS 内容超过大小限制")
    return data


def network_trouble(error: OSError | HTTPException) -> str:
    """What to look at when a connection fails; the system only knows it in English."""
    reason = getattr(error, "reason", error)
    if isinstance(reason, ConnectionRefusedError):
        return "那里没有程序在运行，请检查地址和端口"
    if isinstance(reason, socket.gaierror):
        return "找不到这个地址，请检查有没有写错"
    if isinstance(reason, TimeoutError):
        return "对方很久没有回答"
    if isinstance(reason, ssl.SSLError):
        return "加密连接失败，请检查该用 http 还是 https"
    if isinstance(reason, (ConnectionError, HTTPException)):
        return "连接被断开"
    return str(reason)


def fetch_feed(
    url: str,
    limit: int = MAX_FEED_ENTRIES,
    *,
    own_server: bool = False,
    seen: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """The entries of a feed, or None if it is the same as the last time.

    "seen" remembers what the server called its last answer.  Most of the time
    nothing has changed, and then the server does not send everything again.
    """
    address = normalize_remote_url(url, own_server=own_server)
    seen = {} if seen is None else seen
    headers = {
        "User-Agent": "sakamichimsg-blog/1.0 (+http://127.0.0.1)",
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
        "Accept-Encoding": "gzip",
    }
    if seen.get("etag"):
        headers["If-None-Match"] = seen["etag"]
    try:
        with urlopen(Request(address, headers=headers), timeout=60) as response:
            payload = _unpacked(
                _read_limited(response, MAX_RSS_BYTES, "RSS 内容"),
                str(response.headers.get("Content-Encoding", "")),
            )
            etag = str(response.headers.get("ETag", ""))
    except HTTPError as exc:
        if exc.code == 304:
            return None
        if exc.code in {401, 403}:
            raise BlogRssError("RSS 服务器不允许访问，请检查访问密钥") from exc
        if exc.code == 404:
            raise BlogRssError("RSS 服务器上没有这个地址") from exc
        raise BlogRssError(f"RSS 服务器暂时读不到官网：HTTP {exc.code}") from exc
    except (OSError, HTTPException) as exc:
        raise BlogRssError(f"连不上 RSS 服务器：{network_trouble(exc)}") from exc
    # Some servers stamp every answer with the time and so never repeat themselves.
    digest = hashlib.sha256(re.sub(rb"<lastBuildDate>.*?</lastBuildDate>", b"", payload)).hexdigest()
    if digest == seen.get("digest"):
        seen["etag"] = etag
        return None
    parsed = parse_feed(payload.decode("utf-8-sig", errors="replace"), without_key(address), limit)
    seen.update(etag=etag, digest=digest)
    return parsed


class _ContentParser(HTMLParser):
    """Paragraphs and pictures in their order.

    "gap" says how many lines the author has left empty before each of them.
    """

    BLOCK_TAGS = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "table", "dl"}
    LINE_TAGS = {"tr", "dt", "dd"}
    # What ends a line only if there is something on it; the second one also ends the paragraph.
    NEW_LINE, NEW_PARAGRAPH = "\x1e", "\x1f"

    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.blocks: list[dict[str, Any]] = []
        self.images: list[dict[str, str]] = []
        self.links: list[dict[str, str]] = []
        self._text: list[str] = []
        self._link: tuple[str, int] | None = None
        self._ignored = 0
        self._empty = 0  # lines since the last block
        self._beside_picture = False

    def _flush(self) -> None:
        # Pasted pictures leave an "object replacement character" behind.
        text = re.sub(r"[ \t]+", " ", "".join(self._text).replace("\ufffc", ""))
        self._text.clear()
        if self._link:
            self._link = (self._link[0], 0)
        paragraph: list[str] = []
        apart = True
        # The pieces are a line, what ended it, the next line and so on.
        pieces = [*re.split(f"([\n{self.NEW_LINE}{self.NEW_PARAGRAPH}])", text), ""]
        for line, end in zip(pieces[::2], pieces[1::2]):
            if line.strip():
                if apart or self._empty:
                    self._add_paragraph(paragraph)
                    paragraph = []
                    self.blocks.append({"type": "text", "text": "", "gap": self._empty})
                paragraph.append(line.strip(" ").rstrip(" \u3000"))
                self._empty, apart = 0, False
            elif self._beside_picture and end:
                pass  # the line with the picture ends here
            elif end == "\n" or (end and line.strip(" ")):
                self._empty += 1
            if end:
                self._beside_picture = False
            apart = apart or end == self.NEW_PARAGRAPH
        self._add_paragraph(paragraph)

    def _add_paragraph(self, lines: list[str]) -> None:
        if lines:
            self.blocks[-1]["text"] = "\n".join(lines).strip()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        if lower in {"script", "style"}:
            self._ignored += 1
            return
        if self._ignored:
            return
        values = {key.lower(): value or "" for key, value in attrs}
        if lower in self.BLOCK_TAGS or lower in self.LINE_TAGS:
            self._text.append(self.NEW_LINE)
        if lower == "br":
            self._text.append("\n")
        elif lower == "li":
            self._text.append("・")
        elif lower == "a":
            self._link = (values.get("href", "").strip(), len(self._text))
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
                    self.blocks.append({
                        "type": "image", "imageIndex": len(self.images) - 1, "marker": marker, "gap": self._empty,
                    })
                    self._empty, self._beside_picture = 0, True

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in {"script", "style"}:
            self._ignored = max(0, self._ignored - 1)
            return
        if self._ignored:
            return
        if lower == "a":
            self._finish_link()
        elif lower in self.BLOCK_TAGS:
            self._text.append(self.NEW_PARAGRAPH)
        elif lower in self.LINE_TAGS:
            self._text.append(self.NEW_LINE)
        elif lower in {"td", "th"}:
            self._text.append("　")

    def _finish_link(self) -> None:
        """Announcements lead to other pages, for example to apply for tickets."""
        if self._link is None:
            return
        address, start = self._link
        self._link = None
        text = re.sub(r"\s+", " ", "".join(self._text[start:])).strip()
        if not address or address.startswith("#") or len(self.links) >= MAX_ENTRY_LINKS:
            return
        try:
            resolved = normalize_remote_url(urljoin(self.base_url, address))
        except (BlogRssError, ValueError):
            return
        if text and all(item["url"] != resolved for item in self.links):
            self.links.append({"text": text[:200], "url": resolved})

    def handle_data(self, data: str) -> None:
        if not self._ignored:
            # Line breaks of the source mean nothing, <br> does.
            self._text.append(re.sub(r"[ \r\n\t\x1e\x1f]+", " ", data))

    def finish(self) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        self.close()  # the parser keeps text back when it ends right behind an "&"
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


def _stable_entry_id(key: str, title: str, published: str) -> str:
    identity = key or f"{title}\n{published}"
    return "blog-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]


def _entry(
    *, title: str, link: str, published: str, key: str, guid: str, member: str, category: str,
    links: list[dict[str, str]], blocks: list[dict[str, Any]], images: list[dict[str, str]],
    feed_title: str, feed_link: str, source: str,
) -> dict[str, Any]:
    """An article in the form in which it is stored."""
    return {
        "id": _stable_entry_id(key, title, published),
        "key": key,
        "guid": guid,
        "feedTitle": feed_title,
        "feedLink": feed_link,
        "member": member,
        "title": title,
        "link": link,
        "published": published,
        "publishedAt": utc_moment(published),
        "category": category,
        "links": links,
        "contentText": "\n\n".join(str(block.get("text", "")) for block in blocks if block.get("type") == "text").strip(),
        "contentTextMarked": "\n\n".join(
            str(block.get("marker", "")) if block.get("type") == "image" else str(block.get("text", ""))
            for block in blocks
        ).strip(),
        "contentBlocks": blocks,
        "image": images[0]["url"] if images else "",
        "images": images,
        "sourceUrl": source,
    }


def entry_from_html(
    content: str, *, title: str, link: str, published: str, author: str, source: str
) -> dict[str, Any]:
    """An article of the site itself, in the same form as those of a feed."""
    parser = _ContentParser(link)
    parser.feed(content)
    blocks, images = parser.finish()
    link = link.partition("?")[0]
    return _entry(
        title=_clean_inline(title) or "Untitled", link=link, published=published, key=article_key(link), guid=link,
        member=_clean_inline(author), category="", links=parser.links, blocks=blocks, images=images,
        feed_title="", feed_link="", source=source,
    )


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
        category = " ".join(
            _clean_inline("".join(child.itertext())) or str(child.attrib.get("term", ""))
            for child in item if _local_name(child.tag) == "category"
        ).strip()
        key = article_key(link if link != feed_link else "", guid)
        raw_content = _child_value(item, {"encoded", "content", "description", "summary"})
        parser = _ContentParser(link or feed_link or feed_url)
        if "<" not in raw_content:  # escaped twice, or no HTML at all
            raw_content = html.unescape(raw_content)
        if "<" not in raw_content:
            raw_content = raw_content.replace("\n", "<br>")
        parser.feed(raw_content)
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
            blocks.append({"type": "image", "imageIndex": len(images) - 1, "marker": marker, "gap": 1})
        entries.append(_entry(
            title=title, link=link, published=published, key=key, guid=guid or f"{feed_url}#{index}",
            member=author or feed_title, category=category, links=parser.links, blocks=blocks, images=images,
            feed_title=feed_title, feed_link=feed_link, source=feed_url,
        ))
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
            raise BlogRssError("还没有保存翻译服务的 API Key，请先到“设置 → 翻译”填写")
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
                ),
                "sourceUrl": str(entry.get("link", ""))[:500],
            }
            for entry in entries[:12]
        ]
        system = (
            MESSAGE_STYLE_TRANSLATION_RULES
            + wording.BOOK.rule("\n".join(f"{item['title']}\n{item['body']}" for item in compact))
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


    def translate_article(self, entry: dict[str, Any]) -> dict[str, str]:
        """One article, in several requests if it is a long one."""
        parts = _text_parts(str(entry.get("contentTextMarked") or entry.get("contentText") or ""))
        answers = []
        for part in parts or [""]:
            posts = self.translate_entries([entry | {"contentTextMarked": part, "contentText": part}])
            answer = posts[0] if posts else {}
            if part and not answer.get("bodyZh"):
                raise BlogRssError("翻译服务没有返回中文正文")
            answers.append(answer)
        return answers[0] | {"bodyZh": "\n\n".join(item.get("bodyZh", "") for item in answers).strip()}


def _text_parts(text: str, limit: int = TRANSLATION_PART) -> list[str]:
    """Cut between paragraphs where possible."""
    parts: list[str] = []
    for paragraph in re.split(r"(?<=\n)\n+", text.strip()):
        paragraph = paragraph.strip()
        while len(paragraph) > limit:
            cut = max(paragraph.rfind("\n", limit // 2, limit), paragraph.rfind("。", limit // 2, limit)) + 1
            cut = cut or limit
            parts.append(paragraph[:cut].strip())
            paragraph = paragraph[cut:].strip()
        if parts and len(parts[-1]) + len(paragraph) + 2 <= limit:
            parts[-1] = f"{parts[-1]}\n\n{paragraph}"
        elif paragraph:
            parts.append(paragraph)
    return parts


def fetch_remote_image(url: str) -> tuple[bytes, str]:
    """A picture from the official site; a connection that breaks off gets a second chance."""
    try:
        return _fetch_image(url)
    except (OSError, HTTPException):
        pass
    try:
        return _fetch_image(url)
    except (OSError, HTTPException) as exc:
        raise BlogRssError(f"图片下载失败：{network_trouble(exc)}") from exc


def _fetch_image(url: str) -> tuple[bytes, str]:
    normalized = normalize_remote_url(url)
    request = Request(
        normalized,
        headers={
            "User-Agent": "Mozilla/5.0 (sakamichimsg Blog RSS)",
            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        },
    )
    try:
        with urlopen(request, timeout=IMAGE_SECONDS) as response:
            content_type = str(response.headers.get("Content-Type", "application/octet-stream")).split(";", 1)[0]
            if not content_type.lower().startswith("image/"):
                raise BlogRssError("图片地址没有返回图片")
            return _read_limited(response, MAX_IMAGE_BYTES, "图片"), content_type
    except HTTPError as exc:
        raise BlogRssError(f"图片下载失败：HTTP {exc.code}") from exc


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
# Members of the other group; their posts are shown in its sky blue.
HINATAZAKA_NAMES = {
    "潮紗理菜": "Ushio Sarina", "影山優佳": "Kageyama Yuka", "加藤史帆": "Kato Shiho", "齊藤京子": "Saito Kyoko",
    "佐々木久美": "Sasaki Kumi", "佐々木美玲": "Sasaki Mirei", "高瀬愛奈": "Takase Mana",
    "高本彩花": "Takamoto Ayaka", "東村芽依": "Higashimura Mei", "金村美玖": "Kanemura Miku",
    "河田陽菜": "Kawata Hina", "小坂菜緒": "Kosaka Nao", "富田鈴花": "Tomita Suzuka", "丹生明里": "Nibu Akari",
    "濱岸ひより": "Hamagishi Hiyori", "松田好花": "Matsuda Konoka", "宮田愛萌": "Miyata Manamo",
    "渡邉美穂": "Watanabe Miho", "上村ひなの": "Kamimura Hinano", "髙橋未来虹": "Takahashi Mikuni",
    "森本茉莉": "Morimoto Marie", "山口陽世": "Yamaguchi Haruyo", "石塚瑶季": "Ishizuka Tamaki",
    "岸帆夏": "Kishi Honoka", "小西夏菜実": "Konishi Nanami", "清水理央": "Shimizu Rio",
    "正源司陽子": "Shogenji Yoko", "竹内希来里": "Takeuchi Kirari", "平尾帆夏": "Hirao Honoka",
    "平岡海月": "Hiraoka Mitsuki", "藤嶌果歩": "Fujishima Kaho", "宮地すみれ": "Miyachi Sumire",
    "山下葉留花": "Yamashita Haruka", "渡辺莉奈": "Watanabe Rina",
    "大田美月": "Ota Mizuki", "大野愛実": "Ono Manami", "片山紗希": "Katayama Saki",
    "蔵盛妃那乃": "Kuramori Hinano", "坂井新奈": "Sakai Niina", "佐藤優羽": "Sato Yu",
    "下田衣珠季": "Shimoda Izuki", "高井俐香": "Takai Rika", "鶴崎仁香": "Tsurusaki Niko", "松尾桜": "Matsuo Sakura",
}
HINATAZAKA_COLORS = ("#2787b8", "#5bbee5")
FALLBACK_PALETTES = (
    ("#b447c8", "#7f2aa5"),
    ("#8e67d7", "#a84bb8"),
    ("#d05b89", "#a342b3"),
    ("#2b9d94", "#7f2aa5"),
    ("#c28a2c", "#9b4ec1"),
    ("#4d78c7", "#a342b3"),
)


def _member_profile(member: str, service: str = "nogizaka") -> tuple[str, str, str]:
    compact = re.sub(r"\s+", "", member)
    if service == "hinatazaka":
        return HINATAZAKA_NAMES.get(compact, ""), *HINATAZAKA_COLORS
    for name, profile in MEMBER_PROFILES.items():
        if name in compact or compact in name:
            return profile
    digest = int(hashlib.sha256(compact.encode("utf-8")).hexdigest()[:8], 16)
    first, second = FALLBACK_PALETTES[digest % len(FALLBACK_PALETTES)]
    return "", first, second


def roman_name(member: str) -> str:
    """The name in Latin letters, if this member is known."""
    compact = "".join(member.split())
    profile = MEMBER_PROFILES.get(compact)
    return profile[0] if profile else HINATAZAKA_NAMES.get(compact, "")


def member_look(member: str, service: str = "nogizaka") -> dict[str, Any]:
    """Name in Latin letters and the colours a post is shown in."""

    def luminance(color: str) -> float:
        channels = (int(color[index:index + 2], 16) / 255 for index in (1, 3, 5))
        linear = (
            value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
            for value in channels
        )
        return sum(weight * value for weight, value in zip((0.2126, 0.7152, 0.0722), linear))

    roman, first, second = _member_profile(member, service)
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
        portrait: Path | None = None,
    ) -> list[Path]:
        try:
            from PIL import Image, ImageDraw, ImageFont, ImageOps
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
        service = "hinatazaka" if "hinatazaka46.com" in str(entry.get("link", "")) else "nogizaka"
        roman, accent_a, accent_b = _member_profile(member, service)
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

        def paste_portrait(image: Any) -> tuple[int, int]:
            """The photo beside the title, shaped as on the official site; gives back what it covers."""
            wide = int(208 * scale)
            high = wide if service == "hinatazaka" else int(wide * 1.21)
            with Image.open(portrait) as opened:
                photo = ImageOps.fit(
                    opened.convert("RGB"), (wide, high), Image.Resampling.LANCZOS, centering=(0.5, 0),
                )
            mask = Image.new("L", (wide * 2, high * 2), 0)
            radius = wide if service == "hinatazaka" else int(14 * scale)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, wide * 2 - 1, high * 2 - 1), radius, fill=255)
            top = int(52 * scale)
            image.paste(photo, (width - margin - wide, top), mask.resize((wide, high), Image.Resampling.LANCZOS))
            return wide + int(44 * scale), top + high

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
                beside, below = paste_portrait(image) if portrait else (0, 0)
                draw_text(
                    draw,
                    (margin, int(52 * scale)),
                    f"{service.upper()}46  BLOG",
                    label_font,
                    accent_one,
                )
                draw_text(
                    draw,
                    (margin, int(92 * scale)),
                    "  /  ".join(filter(None, (roman, member))),
                    label_font,
                    (86, 89, 101),
                )
                y = int(154 * scale)
                for line in wrap(draw, title, bold, width - margin * 2 - beside):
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
                y = max(y + int(78 * scale), below + int(30 * scale) if portrait else 0)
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
    return parsed.astimezone(JAPAN).strftime("%Y.%m.%d  %H:%M")  # as on the official site


def public_providers() -> dict[str, dict[str, str]]:
    return {
        "openai": {"label": "OpenAI", "defaultModel": "gpt-5.4-mini"},
        "gemini": {"label": "Gemini", "defaultModel": "gemini-2.5-flash"},
        "deepseek": {"label": "DeepSeek", "defaultModel": "deepseek-v4-flash"},
    }
