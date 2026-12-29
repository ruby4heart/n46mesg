"""Reads a feed: what an RSSHub server says about the blogs and the news of both groups."""

from __future__ import annotations

import hashlib
import html
import ipaddress
import re
import socket
import ssl
import zlib
from html.parser import HTMLParser
from http.client import HTTPException
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote, urljoin, urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from .sites import article_key, utc_moment, without_key


MAX_RSS_BYTES = 8_000_000
MAX_FEED_ENTRIES = 100
MAX_ENTRY_IMAGES = 40
MAX_ENTRY_LINKS = 40


class BlogRssError(RuntimeError):
    pass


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


def read_limited(response: Any, limit: int, label: str) -> bytes:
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
                read_limited(response, MAX_RSS_BYTES, "RSS 内容"),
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


def stable_entry_id(key: str, title: str = "", published: str = "") -> str:
    identity = key or f"{title}\n{published}"
    return "blog-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]


def _entry(
    *, title: str, link: str, published: str, key: str, guid: str, member: str, category: str,
    links: list[dict[str, str]], blocks: list[dict[str, Any]], images: list[dict[str, str]],
    feed_title: str, feed_link: str, source: str,
) -> dict[str, Any]:
    """An article in the form in which it is stored."""
    return {
        "id": stable_entry_id(key, title, published),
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


def entry_text(entry: dict[str, Any]) -> str:
    return str(entry.get("contentTextMarked") or entry.get("contentText") or "")


def text_version(text: str) -> str:
    """Tells whether a translation still belongs to a text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def picture_address(picture: Any) -> str:
    try:
        return normalize_remote_url(picture.get("url"))
    except (BlogRssError, AttributeError):
        return ""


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
