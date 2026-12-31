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

from .basics import SERVICES, format_timestamp, parse_timestamp, plain_name
from .people import current


DEFAULT_SERVER = "https://rsshub.yuk15n0w.asia"
KINDS = {"blog": "博客", "news": "新闻"}
SOURCES = tuple(f"{service}:{kind}" for kind in KINDS for service in SERVICES)
OFFICIAL_SITES = ("nogizaka46.com", "hinatazaka46.com")

# Each rule is tried on the category of the site first and then on the title, in
# this order: "ライブグッズ" is about goods, "発売記念イベント" about an event.
CATEGORIES = {
    "goods": ("周边", r"グッズ|goods|カレンダー|生写真|ポップアップ|pop ?up|くじ|フィギュア"),
    "media": (
        "媒体出演",
        r"テレビ|ラジオ|雑誌|新聞|放送|掲載|連載|表紙|番組|ドラマ|映画|出演情報|メディア|tvcm|\bcm\b|ちゃんねる"
        r"|tbs|nhk|フジ系|テレ朝|テレ東|日テレ|media|\btv\b|radio|magazine|\bweb\b|youtube|書籍|\bbook\b|movie|streaming|tieup",
    ),
    "live": (
        "演出活动",
        r"ライブ|\blive|meetandgreet|コンサート|ツアー|イベント|event|握手会|ミート|グリート|お見送り|サイン会|チケット"
        r"|舞台|ミュージカル|公演|フェス|バースデー|上映",
    ),
    "release": (
        "发行",
        r"リリース|release|photo_?book|シングル|アルバム|発売|配信|\bcd\b|dvd|blu-?ray|\bmv\b|ミュージックビデオ|写真集|discography|music",
    ),
}
# The number of each member on the official sites, by which they offer the
# blogs of one member.  From the lists of members, December 2026.
_NUMBERS = {
    "nogizaka": (
        "253生田絵梨花 254生駒里奈 255市來玲奈 256伊藤寧々 257伊藤万理華 258井上小百合 260衛藤美彩 261柏幸奈 "
        "262川後陽菜 263川村真洋 264齋藤飛鳥 265斎藤ちはる 266斉藤優里 267桜井玲香 268白石麻衣 269高山一実 "
        "270中田花奈 271中元日芽香 272永島聖羅 273西野七瀬 274能條愛未 275橋本奈々未 276畠中清羅 277樋口日奈 "
        "278深川麻衣 279星野みなみ 280松村沙友理 281宮澤成良 282大和里菜 283若月佑美 284和田まあや 7639秋元真夏 "
        "14470堀未央奈 16454北野日奈子 17068新内眞衣 17375伊藤かりん 17376伊藤純奈 17377佐々木琴子 "
        "17378鈴木絢音 17379寺田蘭世 17380矢田里沙子 17381山崎怜奈 17382米徳京花 17383渡辺みり愛 "
        "17822松井玲奈 19634相楽伊織 36749伊藤理々杏 36750岩本蓮加 36751梅澤美波 36752大園桃子 "
        "36753久保史緒里 36754阪口珠美 36755佐藤楓 36756中村麗乃 36757向井葉月 36758山下美月 "
        "36759吉田綾乃クリスティー 36760与田祐希 48006遠藤さくら 48008賀喜遥香 48009掛橋沙耶香 48010金川紗耶 "
        "48012北川悠理 48013柴田柚菜 48014清宮レイ 48015田村真佑 48017筒井あやめ 48018早川聖来 "
        "48019矢久保美緒 55383黒見明香 55384佐藤璃果 55385林瑠奈 55386松尾美佑 55387弓木奈於 55388岩瀬佑美子 "
        "55389井上和 55390一ノ瀬美空 55391菅原咲月 55392小川彩 55393冨里奈央 55394奥田いろは 55395中西アルノ "
        "55396五百城茉央 55397池田瑛紗 55400川﨑桜 55401岡本姫奈 63101愛宕心響 63102大越ひなの 63103小津玲奈 "
        "63104海邉朱莉 63105川端晃菜 63106鈴木佑捺 63107瀬戸口心月 63108長嶋凛桜 63109増田三莉音 "
        "63110森平麗心 63111矢田萌華 "
    ),
    "hinatazaka": (
        "2潮紗理菜 4影山優佳 5加藤史帆 6齊藤京子 7佐々木久美 8佐々木美玲 9高瀬愛奈 10高本彩花 11東村芽依 12金村美玖 "
        "13河田陽菜 14小坂菜緒 15富田鈴花 16丹生明里 17濱岸ひより 18松田好花 21上村ひなの 22髙橋未来虹 23森本茉莉 "
        "24山口陽世 25石塚瑶季 26岸帆夏 27小西夏菜実 28清水理央 29正源司陽子 30竹内希来里 31平尾帆夏 32平岡海月 "
        "33藤嶌果歩 34宮地すみれ 35山下葉留花 36渡辺莉奈 37大田美月 38大野愛実 39片山紗希 40蔵盛妃那乃 41坂井新奈 "
        "42佐藤優羽 43下田衣珠季 44高井俐香 45鶴崎仁香 46松尾桜 "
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


def member_number(service: str, name: str) -> str:
    """The number of a member on the official site, "" if it is not known."""
    wanted = plain_name(name)
    for entry in _NUMBERS[service].split():
        number, called = re.fullmatch(r"(\d+)(.+)", entry).groups()
        if plain_name(called) == wanted:
            return number
    return ""


def members(service: str) -> list[str]:
    """Who has a blog on the official site now."""
    return current(re.sub(r"^\d+", "", entry) for entry in _NUMBERS[service].split())


def feed_address(server: str, key: str, source: str) -> str:
    """One of the four sources."""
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
    if given.casefold() == "mobile":  # the site for members and the message app
        return OTHER_CATEGORY
    for text in (given, label[1] if label else "", title):
        plain = unicodedata.normalize("NFKC", text).casefold()
        for key, (_, words) in CATEGORIES.items():
            if plain and re.search(words, plain):
                return key
    return OTHER_CATEGORY
