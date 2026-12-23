"""Where the blogs and the official news of both groups come from.

One RSSHub server offers all of them, so its address is all that has to be known:
https://server/nogizaka46/blog, /nogizaka46/news, /hinatazaka46/blog, /hinatazaka46/news
"""

from __future__ import annotations

import re
import unicodedata
from datetime import timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from nogizaka_downloader import format_timestamp, parse_timestamp


DEFAULT_SERVER = "https://rsshub.yuk15n0w.asia"
SERVICES = {"nogizaka": "乃木坂46", "hinatazaka": "日向坂46"}
KINDS = {"blog": "博客", "news": "新闻"}
SOURCES = tuple(f"{service}:{kind}" for kind in KINDS for service in SERVICES)
OFFICIAL_SITES = ("nogizaka46.com", "hinatazaka46.com")

# Each rule is tried on the category of the site first and then on the title, in
# this order: "ライブグッズ" is about goods, "発売記念イベント" about an event.
CATEGORIES = {
    "goods": ("周边", r"グッズ|goods|カレンダー|生写真|ポップアップ|pop ?up|くじ|フィギュア"),
    "media": (
        "媒体出演",
        r"テレビ|ラジオ|雑誌|新聞|放送|掲載|連載|表紙|番組|ドラマ|映画|出演情報|メディア|\bcm\b"
        r"|media|\btv\b|radio|magazine|\bweb\b|youtube|書籍",
    ),
    "live": (
        "演出活动",
        r"ライブ|live|コンサート|ツアー|イベント|event|握手会|ミート|グリート|お見送り|サイン会|チケット"
        r"|舞台|ミュージカル|公演|フェス|バースデー|上映",
    ),
    "release": (
        "发行",
        r"リリース|release|シングル|アルバム|発売|配信|\bcd\b|dvd|blu-?ray|\bmv\b|ミュージックビデオ|写真集|discography|music",
    ),
}
OTHER_CATEGORY = "other"
CATEGORY_NAMES = {key: name for key, (name, _) in CATEGORIES.items()} | {OTHER_CATEGORY: "其他"}


def service_of(source: str) -> str:
    return source.partition(":")[0]


def kind_of(source: str) -> str:
    return source.partition(":")[2]


def source_name(source: str) -> str:
    return f"{SERVICES[service_of(source)]} {KINDS[kind_of(source)]}"


def source_of(url: str) -> str:
    """What an address somebody typed in is about."""
    address = url.casefold()
    service = "hinatazaka" if "hinatazaka" in address else "nogizaka"
    return f"{service}:{'news' if 'news' in address else 'blog'}"


def split_server(text: str) -> tuple[str, str]:
    """The address of the server, and the access key if it was copied along.

    A complete feed address is understood as well.
    """
    text = text.strip()
    if text and "://" not in text:
        text = f"https://{text}"
    parts = urlsplit(text)
    path = re.sub(r"/(?:nogizaka46|hinatazaka46)(?:/.*)?$", "", parts.path).rstrip("/")
    key = dict(parse_qsl(parts.query)).get("key", "")
    return urlunsplit((parts.scheme, parts.netloc, path, "", "")), key


def feed_address(server: str, key: str, source: str) -> str:
    address = f"{server.rstrip('/')}/{service_of(source)}46/{kind_of(source)}"
    return f"{address}?{urlencode({'key': key})}" if key else address


def without_key(url: str) -> str:
    """The access key must not end up in records or messages."""
    parts = urlsplit(url)
    query = [(name, value) for name, value in parse_qsl(parts.query) if name not in {"key", "code"}]
    return urlunsplit(parts._replace(query=urlencode(query)))


def article_key(link: str, guid: str = "") -> str:
    """The same for one article, whichever server and address it came from."""
    for address in (link, guid):
        parts = urlsplit(address.strip())
        host = (parts.hostname or "").casefold()
        for site in OFFICIAL_SITES:
            if host == site or host.endswith(f".{site}"):
                path = parts.path.rstrip("/")
                if re.search(r"\d", path.rpartition("/")[2]):  # and not the list of all articles
                    return f"{site}{quote(path, safe='/%')}"
    return guid.strip() or link.strip()


def utc_moment(published: str) -> str:
    """A date of a feed as the timestamps of the messages are written."""
    text = published.strip()
    try:
        moment = parsedate_to_datetime(text)
    except (TypeError, ValueError, OverflowError):
        try:
            moment = parse_timestamp(text)
        except Exception:  # an argparse error for anything that is no timestamp
            return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return format_timestamp(moment)


def news_category(title: str, given: str = "") -> str:
    """The category in the words of this program; both sites use their own."""
    label = re.match(r"\s*[【\[(（]([^】\])）]{1,16})[】\])）]", title)
    for text in (given, label[1] if label else "", title):
        plain = unicodedata.normalize("NFKC", text).casefold()
        for key, (_, words) in CATEGORIES.items():
            if plain and re.search(words, plain):
                return key
    return OTHER_CATEGORY
