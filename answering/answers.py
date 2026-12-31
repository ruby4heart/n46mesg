"""Answers to what somebody asks the robot for in QQ.

An official robot may reply to one message only a few times, so several
messages become one text with the pictures behind it, and what does not fit
waits until somebody asks for "更多".  A blog always goes out as a whole, with
its translation and all photos: each photo in its original size, or, if the user
wants that, several of them on one picture.  Where the robot may speak without
being asked, it goes on after the last reply.

A blog that is not here is looked up on the official site, whatever year it is
from.  Its translation is only made then, and comes behind it.

A ZIP with the photos of many blogs takes minutes.  Who asks for one hears at once
that it is being made, and the plugin comes back for it, see packing.py.
"""

from __future__ import annotations

import contextlib
import mimetypes
import re
import secrets
import shutil
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .basics import (
    COMMAND,
    JAPAN,
    SERVICES,
    DownloadError,
    fill_nickname,
    format_timestamp,
    is_private,
    japan_clock,
    japan_day,
    message_parts,
    plain_name,
)
from .packing import BlogPacks, Pack, heading, span_words
from .people import current, meant, member_of
from .sheets import readable, shared_out, sheet
from .words import KINDS, SEARCH, Wish, in_words, understand


MOST_IN_GROUP, MOST_ALONE = 5, 4  # replies to one message that QQ lets through
MOST_MESSAGES = 60
MOST_ARTICLES = 60
LINES = 15  # of a list in one message
MORNING_LINES = 20  # of the dates of a day, which nobody has asked for
ONLY_ON_COMPUTER = "（{} 张照片可在程序里查看）"
KEEP_SECONDS = 60 * 60
KEEP_CHATS = 50
MEDIA_SECONDS = 20  # the plugin waits 45 s for an answer
SITE_SECONDS = 15
ASK_AGAIN_SECONDS = 60 * 60
ARTICLE_LENGTH = 700  # of official news that nobody has asked for
NEW_PHOTOS = 4  # pictures with several photos behind such an article
MOST_LOOKED_UP = 4  # members at once on the official site
FEED_DAYS = 2  # for so long a feed certainly has everything
TRANSLATION_SECONDS = 38  # for one that comes behind the blog
WAIT_SECONDS = 14  # for one that comes together with it
LOOK_UP_SECONDS = 22  # on the official site
NEW_SECONDS = 60  # to fetch them, as nobody is waiting
NEW_KEEP_SECONDS = 3 * 24 * 60 * 60  # a chat may get them later, for example after the night
PACK_DAYS = 30  # if nobody has said which time is meant
MOST_DAYS_OF_ALL = 31  # in one ZIP with the blogs of more than a few members
MOST_PACKED = 1000  # blogs
PACK_LOOK_UP_SECONDS = 10 * 60  # on the official site; nobody waits in front of it
PACK_WAIT_SECONDS = 50  # the plugin asks again after that
PACKED = re.compile(r"打包 #([0-9a-f]{16})( 收到)?")  # what the plugin says while it waits
Part = dict[str, Any]
Fetch = Callable[[], "Path | tuple[bytes, str]"]


def article_text(
    article: dict[str, Any], limit: int = 0, when: str = "", more: str = "全文在程序里"
) -> str:
    """An article the way it appears in QQ, where robots must not send links."""
    group = SERVICES[article["service"]]
    what = article["member_name"] if article["kind"] == "blog" else article["category_name"]
    title = article["title_zh"] or article["title"]
    body = _in_chat(article["translation"] or article["body"])
    if limit and len(body) > limit:
        body = f"{body[:limit].rstrip()}…\n（{more}）"
    kind = "Blog" if article["kind"] == "blog" else "新闻"
    head = "\n".join(filter(None, (f"【{group} {kind} · {what}】", when, title)))
    return f"{head}\n\n{body}".strip()


def _in_chat(body: str) -> str:
    body = re.sub(r"\s*\[IMAGE_\d+\]\s*", "\n\n", body).strip()
    return re.sub(r"https?://\S+", "", re.sub(r"\n{3,}", "\n\n", body))


def blog_parts(article: dict[str, Any], when: str = "") -> list[Part]:
    """A whole blog, and its whole translation behind it, in as many messages as it takes."""
    texts = [("原文", article_text(article | {"translation": "", "title_zh": ""}, when=when))]
    if article["translation"]:
        texts.append(("译文", f"【译文】{article['title_zh']}\n\n{_in_chat(article['translation'])}"))
    found = []
    for name, text in texts:
        parts = _text(text)
        for number, part in enumerate(parts, 1):
            if len(parts) > 1:
                part["text"] += f"\n（{name} {number}/{len(parts)}）"
        found += parts
    return found


def _text(text: str) -> list[Part]:
    return message_parts(text, None, "text")


def translated_parts(article: dict[str, Any]) -> list[Part]:
    """Only the translation, for a blog that has been sent already."""
    return blog_parts(article)[len(blog_parts(article | {"translation": ""})):]


def ask_again(member: str) -> str:
    """How to get a new article as a whole."""
    return f"发送“{COMMAND} {f'博客 {member}' if member else '新闻'}”"


def _packed(photos: list[Fetch], places: int) -> list[Part]:
    """All photos of an article, in no more messages than there are places."""
    parts, start = [], 0
    for size in shared_out(len(photos), places):
        parts.append({"kind": "photo", "text": "", "path": "", "photos": photos[start: start + size]})
        start += size
    if len(parts) < len(photos):
        parts[0]["text"] = f"{len(photos)} 张照片，按顺序拼成 {len(parts)} 张图"
    return parts


def _arranged(photos: list[Fetch], places: int, how: str) -> list[Part]:
    """The photos of an article, one by one or several on one picture."""
    return _packed(photos, places) if how == "sheet" else _packed(photos, len(photos))


def _with_media(text: str, kind: str, fetch: Fetch) -> list[Part]:
    """A photo carries its text; video and voice come behind it."""
    *before, last = message_parts(text, Path("-"), kind)
    return [*before, last | {"path": "", "fetch": fetch}]


def _short_day(day: str, today: date) -> str:
    year, month, number = (int(part) for part in day.split("-"))
    return f"{'' if year == today.year else f'{year}/'}{month}/{number}"


class QqAnswers:
    def __init__(
        self,
        *,
        library: Callable[[], Any],
        organizer: Callable[[], Any],
        articles: Callable[[], Any],
        schedule: Callable[[], Any],
        upcoming: Callable[[str, str, str], list[dict[str, Any]]],
        write: Callable[[dict[str, Any], str, str], str],
        status: Callable[[], str],
        with_media: Callable[[], bool],
        receiving: Callable[[], bool],
        folder: Path,
        available: Callable[[dict[str, Any]], bool] = lambda item: True,
        goes_on: Callable[[str], bool] = lambda umo: False,
        photos: Callable[[], str] = lambda: "each",
        called: Callable[[], Mapping[str, Iterable[str]]] = dict,
    ) -> None:
        self.library = library
        self.organizer = organizer
        self.articles = articles
        self.schedule = schedule
        self.upcoming = upcoming
        self.write = write
        self.status = status
        self.with_media = with_media
        self.receiving = receiving
        self.folder = folder  # for pictures that are not kept on this computer
        self.available = available  # whether the file of a message can be had at all
        self.goes_on = goes_on  # whether the robot may speak to a chat without being asked
        self.photos = photos  # whether photos of blogs come one by one ("each") or as a "sheet"
        self.called = called  # the nicknames the user has added
        self.packs = BlogPacks(folder.with_name("qq-packs"), articles, lambda: articles().release())
        self.lock = threading.Lock()
        self.talks: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self.asked: dict[tuple[str, int, str], float] = {}
        self.translating: dict[str, threading.Thread] = {}
        self.untranslated: dict[str, str] = {}  # why it did not work

    # -- what was said before ----------------------------------------------

    def _talk(self, umo: str) -> dict[str, Any]:
        with self.lock:
            talk = self.talks.pop(umo, None)
            if talk is None or time.monotonic() - talk["at"] > KEEP_SECONDS:
                talk = {"rest": [], "most": 0, "articles": [], "last": ""}
            self.talks[umo] = talk | {"at": time.monotonic()}
            while len(self.talks) > KEEP_CHATS:
                self.talks.popitem(last=False)
            return self.talks[umo]

    @staticmethod
    def _fits(umo: str) -> int:
        return MOST_ALONE if is_private(umo) else MOST_IN_GROUP

    def _give(self, umo: str, parts: list[Part], most: int = 0, whole: bool = False) -> list[Part]:
        """As much as may be sent now; the rest is kept for "更多".

        With "whole" the rest comes along, to be sent without being a reply.  That
        may fail, so the last reply says what to do then.
        """
        fits = most or self._fits(umo)
        talk = self._talk(umo)
        now, talk["rest"], talk["most"] = parts, [], most
        if len(parts) > fits:
            # The hint needs a place, and QQ shows video and voice without any text.
            place = fits if parts[fits - 1]["kind"] in {"text", "photo"} else fits - 1
            now, talk["rest"] = parts[:place], parts[place:]
        now, missed = self._fetched([*now, *(part | {"after": True} for part in talk["rest"] if whole)])
        now, after = [part for part in now if "after" not in part], [part for part in now if "after" in part]
        if talk["rest"] or missed:
            hint = f"还有{self._how_much(talk['rest'])}，发送“{COMMAND} 更多”接着看" if talk["rest"] else ""
            if len(talk["rest"]) > fits and all(len(part.get("photos", ())) == 1 for part in talk["rest"]):
                hint += f"，或发送“{COMMAND} 拼图”拼在一起看"
            if after:
                hint = f"还有{self._how_much(talk['rest'])}，会接着发。没有收全时，发送“{COMMAND} 更多”"
            if missed:
                hint = f"有 {len(missed)} 张照片没有取到，{hint or f'发送“{COMMAND} 更多”再试一次'}"
                several = any(len(part.get("photos", ())) > 1 for part in parts)
                talk["rest"] = [*_arranged(missed, fits, "sheet" if several else "each"), *talk["rest"]]
            if len(now) < fits:
                now.append(_text(hint)[0])
            else:
                now[-1] = now[-1] | {"text": f"{now[-1]['text']}\n\n{hint}".strip()}
        return now + after

    @staticmethod
    def _how_much(parts: list[Part]) -> str:
        kinds = [part["kind"] for part in parts for _ in part.get("photos") or [part]]
        counts = [(kinds.count(kind), unit) for kind, unit in (("photo", "张照片"), ("video", "段视频"), ("audio", "段语音"))]
        words = "、".join(f"{count} {unit}" for count, unit in counts if count)
        return f" {words}" if "text" not in kinds else f"后面的文字和 {words}" if words else "一些内容"

    # -- pictures ----------------------------------------------------------

    def _file(self, fetch: Fetch, new: bool = False) -> Path:
        found = fetch()
        if isinstance(found, Path) and self.folder.parent not in found.parents:
            return found
        folder = self.folder.with_name(f"{self.folder.name}-new") if new else self.folder
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.iterdir():
            with contextlib.suppress(FileNotFoundError):  # somebody else has done it
                if time.time() - old.stat().st_mtime > (NEW_KEEP_SECONDS if new else KEEP_SECONDS):
                    old.unlink()
        name = secrets.token_hex(16)
        if isinstance(found, Path):  # a player's file, which goes away again
            return Path(shutil.copy(found, folder / f"{name}{found.suffix}"))
        data, content_type = found
        suffix = mimetypes.guess_extension(content_type.partition(";")[0].strip()) or ".jpg"
        path = folder / f"{name}{suffix}"
        path.write_bytes(data)
        return path

    @staticmethod
    def _photo(fetch: Fetch, shares: bool) -> Path | tuple[bytes, str]:
        found = fetch()
        if shares and not readable(found if isinstance(found, Path) else found[0]):
            raise DownloadError("照片读不出来")
        return found

    def _fetched(self, parts: list[Part], new: bool = False) -> tuple[list[Part], list[Fetch]]:
        """The parts with their files, and the photos of an article that could not be had.

        Any other file that is missing leaves its text and a word about it.
        """
        def got(job) -> bool:
            if job.done() and not job.cancelled() and job.exception():
                print(f"没有取到要发到 QQ 的文件：{job.exception()}")
            return job.done() and not job.cancelled() and not job.exception()

        def together(found: list[Path | tuple[bytes, str]]) -> Path | tuple[bytes, str]:
            if len(found) == 1:
                return found[0]
            return sheet([item if isinstance(item, Path) else item[0] for item in found]), "image/jpeg"

        workers = ThreadPoolExecutor(max_workers=6)
        jobs = {index: [workers.submit(self._file, part["fetch"])] for index, part in enumerate(parts) if "fetch" in part}
        jobs |= {
            index: [workers.submit(self._photo, photo, len(part["photos"]) > 1) for photo in part["photos"]]
            for index, part in enumerate(parts) if "photos" in part
        }
        wait([job for several in jobs.values() for job in several], timeout=NEW_SECONDS if new else MEDIA_SECONDS)
        workers.shutdown(wait=False, cancel_futures=True)
        ready, missed = [], []
        for index, part in enumerate(parts):
            arrived = [job.result() for job in jobs.get(index, []) if got(job)]
            if photos := part.get("photos"):
                missed += [photo for photo, job in zip(photos, jobs[index]) if not got(job)]
                if arrived:
                    path = self._file(lambda found=arrived: together(found), new)
                    ready.append({name: value for name, value in part.items() if name != "photos"} | {"path": str(path)})
                continue
            if "fetch" in part:
                part = {name: value for name, value in part.items() if name != "fetch"}
                if arrived:
                    part["path"] = str(arrived[0])
                else:
                    text = f"{part['text']}\n（这{'张' if part['kind'] == 'photo' else '段'}{KINDS[part['kind']]}没有取到，可以在程序里看）"
                    part = {"kind": "text", "text": text.strip(), "path": ""}
            ready.append(part)
        return ready, missed

    # -- commands ----------------------------------------------------------

    def answer(self, umo: str, text: str, follows: bool = False, files: int = 0) -> list[Part]:
        """What to send.  Whoever "follows" may get a part "then": the next command, to be asked by itself.

        `files` is how large a file may be that is sent to this chat, 0 if there cannot be any.
        """
        try:
            if again := PACKED.fullmatch(text):
                return self._packed(umo, again[1], bool(again[2]))
            wish = understand(text, self._today())
            if wish.what == "pack":
                return self._pack(umo, wish, files)
            return self._answer(umo, wish, follows)
        except DownloadError as exc:
            return _text(str(exc))
        finally:
            self.library().release()

    @staticmethod
    def _today() -> date:
        return date.fromisoformat(japan_day(format_timestamp(datetime.now(timezone.utc))))

    def _answer(self, umo: str, wish: Wish, follows: bool) -> list[Part]:
        if wish.what in KINDS or wish.what == "messages":
            return self._messages(umo, wish)
        if wish.what in {"blog", "news"}:
            return self._articles(umo, wish, follows)
        if wish.what == "schedule":
            return self._dates(umo, wish)
        if wish.what == "drawn":
            return _text("消息做成图片要在程序里画：到“制图”点右上角的“批量打包”，做好以后按“发到 QQ”。在这里能打包的是博客照片。")
        if wish.what == "more":
            talk = self._talk(umo)
            return self._give(umo, talk["rest"], talk["most"]) if talk["rest"] else _text("没有更多了。")
        if wish.what == "pick":
            known = self._talk(umo)["articles"]
            if not 0 < wish.number <= len(known):
                return _text(f"先发送“{COMMAND} 博客 今天”或“{COMMAND} 新闻”，再用“第 2 篇”选一篇看。")
            return self._whole_article(umo, known[wish.number - 1], wish.photos, follows)
        if wish.what in {"each", "sheet"}:
            return self._photos_again(umo, wish.what)
        if wish.what == "translation":
            return self._translation(umo)
        if wish.what == "years":
            return self._years(umo)
        if wish.what == "members":
            return _text(self._names())
        if wish.what == "status":
            return _text(self.status())
        if wish.name:  # only a name
            if self._matching(wish.name):
                return self._messages(umo, wish)
            if self._authors(wish.name):
                return self._articles(umo, Wish("blog", wish.name), follows)
            return _text(f"没有看懂“{wish.name}”。\n\n{self._help()}")
        return _text(self._help())

    def _members(self) -> list[dict[str, Any]]:
        return [member for member in self.library().overview({})["members"] if member["latest"]]

    def _matching(self, name: str) -> list[dict[str, Any]]:
        members = self._members()
        found = set(meant(name, (member["name"] for member in members), self.called()))
        return [member for member in members if member["name"] in found]

    def _authors(self, name: str) -> list[str]:
        """Whose blogs are meant; not only of members, the staff also writes some."""
        return member_of(name, self.called()) or meant(name, self.articles().names(), self.called())

    def whom(self, typed: str) -> tuple[list[str], list[str]]:
        """The members several names lead to, and the names that lead to nobody."""
        everybody = member_of("乃木坂46") + member_of("日向坂46")
        own = [member["name"] for member in self._members()]
        known = {plain_name(name) for name in own}
        near = own + [name for name in current(everybody) if plain_name(name) not in known]

        def people(words: str) -> list[str]:
            """Those who have graduated only if it is nobody else."""
            return meant(words, near, self.called()) or meant(words, everybody, self.called())

        if found := people(typed):
            return found, []
        by_word = {word: people(word) for word in typed.split()}
        return list(dict.fromkeys(name for found in by_word.values() for name in found)), [word for word, found in by_word.items() if not found]

    def _names(self) -> str:
        lines = []
        for service, group in SERVICES.items():
            names = [member["name"] for member in self._members() if member["service_id"] == service]
            if names:
                lines.append(f"{group}：{'、'.join(names)}")
        return "\n".join(["可以查这些成员的消息", *lines]) if lines else "程序还没有接收到任何消息。"

    def _help(self) -> str:
        members = self._members()
        name = "".join(members[0]["name"].split()) if members else "名字"
        return "\n".join((
            "名字、时间、条数可以随便组合：",
            f"{COMMAND} 最新 {name} 5",
            f"{COMMAND} 今天 {name}",
            f"{COMMAND} {name} 12-24",
            f"{COMMAND} 照片 昨天（也可以是视频、语音）",
            f"{COMMAND} 博客 今天",
            f"{COMMAND} 博客 {name} 3篇",
            f"{COMMAND} 博客 {name} 2024年5月（官网上有的都能查）",
            f"{COMMAND} 博客 {name} 最早（也可以是随机）",
            f"{COMMAND} 博客 {name} 圣诞（写到这个词的）",
            f"{COMMAND} 打包 {name} 12月（博客照片做成 ZIP 发过来）",
            f"{COMMAND} 新闻 本周",
            f"{COMMAND} 日程 明天",
            f"{COMMAND} 搜索 圣诞",
            "",
            "名字可以写姓、名、爱称（小和、xxy、城主也行）、读音或拼音首字母，也可以写“5期”“日向坂”",
            "时间可以写：今天、昨天、24号、12-24、2025-12-24、周三、3天、本周、上个月、12-20到12-24（日本时间）",
            "看过一篇博客后：译文、原图、拼图、打包",
            f"只想收几位成员的：{COMMAND} 只看 {name}（“只看 全部”改回来）",
            "其他：更多、那年今天、成员、状态、订阅",
        ))

    # -- messages ----------------------------------------------------------

    def _messages(self, umo: str, wish: Wish) -> list[Part]:
        everybody, members, today = self._members(), self._matching(wish.name), self._today()
        if not everybody:
            return _text("程序还没有接收到任何消息。")
        if not members:
            return _text(f"没有找到“{wish.name}”。可以查询：{'、'.join(member['name'] for member in everybody)}")
        when = in_words(wish.first, wish.last, today)
        if wish.first > f"{today}":
            return _text(f"{when}还没有到。")
        note = self._ask_site(wish, members) if wish.first and wish.first == wish.last else ""
        several = wish.first or wish.needle
        found, total = self.library().chosen(
            members, wish.first, wish.last, kinds=wish.kinds, text=wish.needle, order=wish.order,
            limit=min(wish.count, MOST_MESSAGES) or (MOST_MESSAGES if several and not wish.order else 1),
        )
        who = members[0]["name"] if wish.name and len({member["name"] for member in members}) == 1 else ""
        what = KINDS.get(wish.what, "消息")
        if not found:
            about = f"写着“{wish.needle}”的" if wish.needle else ""
            return _text("\n".join(filter(None, (f"{when}没有找到{who}{'的' if who and not about else ''}{about}{what}。", note))))
        if len(found) == 1 or wish.kinds:
            parts = [part for item in found for part in self._one(item)]
        else:
            which = {"oldest": "最早", "any": "随机"}.get(wish.order, "最新")
            head = [who, when, f"“{wish.needle}”" if wish.needle else "", f"{total} 条" if several else f"{which} {len(found)} 条"]
            if several and total > len(found):
                head.append(f"这里是{which}的 {len(found)} 条")
            parts = self._several(" · ".join(filter(None, head)), found, today, names=not who)
        if note:
            parts[0] = parts[0] | {"text": f"{parts[0]['text']}\n\n{note}".strip()}  # never a video or voice
        return self._give(umo, parts)

    def _media_of(self, item: dict[str, Any]) -> Callable[[], Path | tuple[bytes, str]]:
        return lambda: self.organizer().media(item["service_id"], item["group_id"], item["id"], "file")

    @staticmethod
    def _filled(item: dict[str, Any]) -> dict[str, Any]:
        return item | {
            "text": fill_nickname(item["text"], translated=False),
            "translation_zh": fill_nickname(item["translation_zh"], translated=True),
        }

    def _one(self, item: dict[str, Any]) -> list[Part]:
        """A message like those that arrive by themselves."""
        text = self.write(self._filled(item), item["name"], item["service_id"])
        if item["type"] == "text":
            return _text(text)
        if not (self.with_media() and self.available(item)):
            return _text(f"{text}\n（{KINDS[item['type']]}可在程序里查看）")
        return _with_media(text, item["type"], self._media_of(item))

    def _several(self, head: str, found: list[dict[str, Any]], today: date, *, names: bool) -> list[Part]:
        """One text with everything that was written, and what belongs to it behind."""
        days = len({item["day"] for item in found}) > 1
        with_media, counts = self.with_media(), dict.fromkeys(KINDS, 0)
        blocks, media, missing = [head], [], False
        for item in map(self._filled, found):
            label = " ".join(filter(None, (
                _short_day(item["day"], today) if days else "", japan_clock(item["published_at"]), item["name"] if names else "",
            )))
            mark = ""
            if kind := KINDS.get(item["type"]):
                counts[item["type"]] += 1
                number = f"{kind} {counts[item['type']]}"
                mark = f"［{number}］"
                if not self.available(item):
                    missing = True
                elif with_media:
                    # Video and voice are shown without a text, in the order of their numbers.
                    caption = f"{number} · {label}" if item["type"] == "photo" else ""
                    media += _with_media(caption, item["type"], self._media_of(item))
            translation = item["translation_zh"].strip()
            blocks.append("\n".join(filter(None, (
                f"{label} {mark}".strip(), item["text"].strip(), f"译：{translation}" if translation else "",
            ))))
        if any(counts.values()) and not media:
            blocks.append("（照片、视频和语音可在程序里查看）")
        elif missing:
            blocks.append("（没有附上的，可在程序里查看）")
        return [*_text("\n\n".join(blocks)), *media]

    def _ask_site(self, wish: Wish, members: list[dict[str, Any]]) -> str:
        """Fill in a day that is not complete here, but do not wait for long."""
        organizer = self.organizer()
        if wish.first == f"{self._today()}" and self.receiving():
            return ""  # everything of today has just arrived by itself
        # One member is asked for alone; for more of them it is the whole group at once.
        places = {(member["service_id"], member["group_id"] if len(members) <= 3 else 0) for member in members}
        now, asking = time.monotonic(), []
        for service, group in sorted(places):
            key = (service, group, wish.first)
            if now - self.asked.get(key, -ASK_AGAIN_SECONDS) < ASK_AGAIN_SECONDS or organizer.day_is_complete(service, wish.first, group):
                continue
            self.asked[key] = now
            asking.append(key)
        if not asking:
            return ""

        failed: list[tuple[str, int, str]] = []

        def ask(key: tuple[str, int, str]) -> None:
            try:
                problems = organizer.look_up(key[0], key[2], key[1])["problems"]
            except Exception as exc:  # signed out, no subscription, no network
                problems = [str(exc)]
            if problems:
                self.asked.pop(key, None)
                failed.append(key)
                print(f"没能向官网查 {key[2]}：{'；'.join(problems)}")

        threads = [threading.Thread(target=ask, args=(key,), name="qq-day", daemon=True) for key in asking]
        for thread in threads:
            thread.start()
        until = time.monotonic() + SITE_SECONDS
        for thread in threads:
            thread.join(max(0, until - time.monotonic()))
        if any(thread.is_alive() for thread in threads):
            return "（还在向官网查这一天，过一会儿再发一次会更全）"
        return "（这一天没能向官网核对，只有程序已经存下的）" if failed else ""

    def _years(self, umo: str) -> list[Part]:
        today, names = self._today(), {(item["service_id"], item["group_id"]): item["name"] for item in self._members()}
        found = [
            message | {"name": names.get((service, message["group_id"]), "")}
            for service in SERVICES
            for message in self.library().on_this_day(service, f"{today}", limit=5)["messages"]
        ]
        if not found:
            return _text("往年的今天还没有保存下来的消息。")
        found.sort(key=lambda item: item["published_at"])
        return self._give(umo, self._several("那年今天", found, today, names=True))

    # -- blogs and news ----------------------------------------------------

    def _articles(self, umo: str, wish: Wish, follows: bool) -> list[Part]:
        today, blog = self._today(), wish.what == "blog"
        when = in_words(wish.first, wish.last, today)
        if wish.first > f"{today}":
            return _text(f"{when}还没有到。")
        authors, nobody = self._authors(wish.name) if blog and wish.name else None, ""
        if authors == []:  # "山下 圣诞" is a member and what to look for, "圣诞" only the latter
            names = [word for word in wish.name.split() if self._authors(word)]
            sought = " ".join(word for word in wish.name.split() if word not in names and word not in SEARCH)
            wish = replace(wish, name=" ".join(names), needle=" ".join(filter(None, (wish.needle, sought))))
            authors = list(dict.fromkeys(name for word in names for name in self._authors(word))) or None
            nobody = "" if names else sought

        def chosen() -> list[dict[str, Any]]:
            return self.articles().chosen(
                wish.what, authors=authors, query=wish.needle or ("" if blog else wish.name),
                first=wish.first, last=wish.last, order=wish.order,
                limit=min(wish.count, MOST_ARTICLES)
                or (1 if wish.order else MOST_ARTICLES if wish.first or wish.needle else 1 if blog else 8),
            )

        # A plugin before 2.0 does not wait for longer than 45 s for everything together.
        note = self._look_up(wish, authors, chosen, LOOK_UP_SECONDS if follows else LOOK_UP_SECONDS / 2) if blog and not nobody else ""
        found = chosen()
        who = "".join(authors[0].split()) if authors and len(authors) == 1 else wish.name
        if not found and nobody:
            return _text(f"没有找到叫“{nobody}”的成员，存下的博客里也没有写到。")
        if not found and blog and wish.needle:
            note = f"\n（{note}）" if note else ""
            return _text(f"{when}{who + '的' if who else ''}博客里没有写到“{wish.needle}”。{note}")
        if not found:
            what = "博客" if blog else "新闻"
            if not (wish.name or wish.first or wish.needle):
                return _text(f"程序还没有接收到{what}。")
            about = f"“{wish.needle or who}”的" if wish.needle or who else ""
            return _text("\n".join(filter(None, (
                f"{when or '最近'}没有{'关于' if about and not blog else ''}{about}{what}。", f"（{note}）" if note else "",
            ))))
        if "撤下" in note or not (wish.first or wish.order or wish.needle):
            note = ""  # some of it is here, and a feed has the newest ones
        if len(found) == 1 and (blog or wish.count or wish.first):
            return self._whole_article(umo, found[0]["entry_id"], wish.photos, follows)
        head = " · ".join(filter(None, ("博客" if blog else "官方新闻", who, wish.needle and f"“{wish.needle}”", when, f"{len(found)} 篇" if blog else "")))
        lines = []
        for number, item in enumerate(found, 1):
            title = item["title_zh"] or item["title"]
            one_day = blog and wish.first and wish.first == wish.last
            day = japan_clock(item["published_at"]) if one_day else _short_day(item["day"], today)
            author = item["member_name"] if blog else SERVICES[item["service"]][:-2]
            lines.append(f"{number}. {day} {author} · {title if len(title) <= 50 else title[:49] + '…'}")
        tail = "\n".join(filter(None, (f"（{note}）" if note else "", f"看全文：发送“{COMMAND} 第1篇”")))
        answer = self._give(umo, self._list(head, lines, tail), most=1)
        self._talk(umo)["articles"] = [item["entry_id"] for item in found]
        return answer

    def _look_up(
        self, wish: Wish, authors: list[str] | None, chosen: Callable[[], list[dict[str, Any]]], seconds: float
    ) -> str:
        """Have the official site asked for what a feed does not have; says what went wrong."""
        members = current(authors) or authors[:MOST_LOOKED_UP] if authors else []
        enough = 0 if wish.needle else wish.count or 1
        if 0 < len(members) <= MOST_LOOKED_UP:
            return self.articles().look_up(members, wish.first, wish.last, order=wish.order, count=enough, seconds=seconds)
        lately = f"{self._today() - timedelta(days=FEED_DAYS)}"
        if (not wish.first or wish.first >= lately) and chosen():
            return ""
        return self.articles().look_up([], wish.first or lately, wish.last or f"{self._today()}", seconds=seconds)

    @staticmethod
    def _list(head: str, lines: list[str], tail: str = "") -> list[Part]:
        pages = [lines[start: start + LINES] for start in range(0, len(lines), LINES)]
        return [
            part for page in pages
            for part in _text("\n".join([head, *page, *(["", tail] if tail else [])]))
        ]

    def _whole_article(self, umo: str, entry_id: str, how: str = "", follows: bool = False) -> list[Part]:
        manager, how = self.articles(), how or self.photos()
        self._talk(umo)["last"] = entry_id
        article = manager.detail(entry_id)
        blog = article["kind"] == "blog"
        waits = blog and not article["translation"] and self._translate(article)
        if waits and not follows:
            self.translating[entry_id].join(WAIT_SECONDS)
            article = manager.detail(entry_id)
        when = f"🕒 {_short_day(article['day'], self._today())} {japan_clock(article['published_at'])}"
        parts = blog_parts(article, when) if blog else _text(article_text(article, when=when))
        waits = waits and not article["translation"]
        if waits and not follows:
            parts += _text(f"译文还在翻译，过一会儿发送“{COMMAND} 译文”")
        whole, fits = self.goes_on(umo), self._fits(umo) - (1 if waits and follows else 0)
        if self.with_media():
            left = fits - len(parts) if whole else fits - len(parts) % fits
            # Rather behind the last reply than all on one picture.
            parts += _arranged(self._photos(article, how), NEW_PHOTOS if whole and left < 2 else left, how)
        elif article["pictures"]:
            parts += _text(ONLY_ON_COMPUTER.format(article["pictures"]))
        answer = self._give(umo, parts, most=fits if waits and follows else 0, whole=whole)
        if waits and follows:
            self._talk(umo)["most"] = 0  # what is left comes as an answer to something else
            answer.append({"kind": "then", "text": "译文", "path": ""})
        return answer

    def _photos(self, article: dict[str, Any], how: str) -> list[Fetch]:
        picture = self.articles().picture
        size = {"reading": True} if how == "sheet" else {"original": True}
        return [lambda index=index: picture(article["entry_id"], index, **size) for index in range(article["pictures"])]

    def _last_article(self, umo: str) -> dict[str, Any]:
        if not (entry_id := self._talk(umo)["last"]):
            raise DownloadError(f"先看一篇博客，例如“{COMMAND} 博客”，再发这个指令。")
        return self.articles().detail(entry_id)

    def _photos_again(self, umo: str, how: str) -> list[Part]:
        """Those of the last article, put another way."""
        article = self._last_article(umo)
        if not article["pictures"]:
            return _text("这篇没有照片。")
        if not self.with_media():
            return _text(ONLY_ON_COMPUTER.format(article["pictures"]))
        return self._give(umo, _arranged(self._photos(article, how), self._fits(umo), how), whole=self.goes_on(umo))

    # -- all photos of some blogs in a ZIP file -------------------------------------

    def _pack(self, umo: str, wish: Wish, files: int) -> list[Part]:
        """Begin with one; the plugin comes back for it."""
        if wish.order == "stop":
            return _text("好的，不打包了。" if self.packs.stop(umo) else "现在没有在打包。")
        if not files:
            return _text("要先更新 AstrBot 里的插件：在程序的“设置 → 转发 → QQ”里重新保存插件文件，再到 AstrBot 安装一次。")
        talk, today = self._talk(umo), self._today()
        hint = ""
        if wish.number or not (wish.name or wish.first or wish.count or wish.order or wish.needle):
            known = talk["articles"]
            if wish.number > len(known):
                return _text(f"先发送“{COMMAND} 博客 今天”，再用“{COMMAND} 打包 第2篇”选一篇。")
            if not (entry_id := known[wish.number - 1] if wish.number else talk["last"]):
                return _text(f"要打包谁的博客照片？例如“{COMMAND} 打包 {self._example()} 12月”。看过一篇博客后，发“{COMMAND} 打包”就是那一篇的。")
            row = self.articles().detail(entry_id)
            title = f"{row['member_name']} {heading(row, row['day'])}".strip()

            def find() -> tuple[list[dict[str, Any]], str]:
                return [row], ""
        else:
            authors, nobody = self._several_authors(wish.name)
            if nobody:
                return _text(f"没有找到叫“{'、'.join(nobody)}”的成员。例如“{COMMAND} 打包 {self._example()} 12月”。")
            members = current(authors) or authors
            if not (wish.first or wish.count or wish.order or wish.needle):
                wish = replace(wish, first=f"{today - timedelta(days=PACK_DAYS - 1)}", last=f"{today}")
                hint = f"没有写时间，先打包最近 {PACK_DAYS} 天的。也可以写“12月”“{today.year}年”或“全部”。\n"
            if wish.first > f"{today}":
                return _text(f"{in_words(wish.first, wish.last, today)}还没有到。")
            days = (date.fromisoformat(wish.last) - date.fromisoformat(wish.first)).days + 1 if wish.first else 0
            if not 0 < len(members) <= MOST_LOOKED_UP and not 0 < days <= MOST_DAYS_OF_ALL and not wish.count:
                return _text(
                    f"这样太多了。{MOST_LOOKED_UP} 位以内的成员，多长时间都可以；人再多，一次最多一个月，例如“{COMMAND} 打包 {wish.name or '全部'} 本周”。"
                )
            who = members[0] if len(members) == 1 else wish.name or "全部成员"
            order = "" if wish.order == "all" else wish.order
            count = wish.count or (1 if order else 0)
            which = {"oldest": "最早", "any": "随机"}.get(order, "最新")
            span = span_words(wish.first, wish.last) if wish.first or not count else f"{which} {count} 篇"
            title = " ".join(filter(None, (who, "博客照片", wish.needle, span)))

            def find() -> tuple[list[dict[str, Any]], str]:
                note = self.articles().look_up(
                    members if len(members) <= MOST_LOOKED_UP else [], wish.first, wish.last,
                    order=order, count=0 if wish.needle else count, seconds=PACK_LOOK_UP_SECONDS,
                )
                return self.articles().chosen(
                    "blog", authors=authors or None, query=wish.needle, first=wish.first, last=wish.last, order=order,
                    limit=min(count, MOST_PACKED) or MOST_PACKED,
                ), note

        pack = self.packs.order(umo, title, files, find)
        return [
            *_text(f"正在打包：{title}\n{hint}做好就发到这里，照片多的时候要等一会儿。不想要了，发送“{COMMAND} 打包 停止”。"),
            self._still_packing(pack),
        ]

    def _example(self) -> str:
        members = self._members()
        return "".join(members[0]["name"].split()) if members else "名字"

    def _several_authors(self, names: str) -> tuple[list[str], list[str]]:
        """Whose blogs are meant by one or more names, and the names that lead to nobody."""
        if not names or (found := self._authors(names)):
            return found if names else [], []
        by_word = {word: self._authors(word) for word in names.split()}
        return list(dict.fromkeys(name for found in by_word.values() for name in found)), [word for word, found in by_word.items() if not found]

    @staticmethod
    def _still_packing(pack: Pack) -> Part:
        return {"kind": "wait", "text": pack.number, "path": ""}

    def _packed(self, umo: str, number: str, arrived: bool) -> list[Part]:
        """The files for which the plugin comes back, or that it has to wait some more."""
        if arrived:
            self.packs.forget(number)
            return []
        if (pack := self.packs.of(umo, number)) is None:
            return _text("刚才的打包中断了，请再发一次。")
        if not pack.done.wait(PACK_WAIT_SECONDS):
            return [self._still_packing(pack)]
        if pack.trouble:
            return _text(pack.trouble)
        size = f"{pack.bytes / 1e6:.0f} MB" if pack.bytes >= 1e6 else "不到 1 MB"
        several = f"，分成 {len(pack.files)} 个文件" if len(pack.files) > 1 else ""
        words = f"打包好了：{pack.articles} 篇博客，{pack.pictures} 张照片，{size}{several}。"
        files = [{"kind": "file", "text": "", "path": str(path)} for path in pack.files]
        said = _text("\n".join([words, *(f"（{note}）" for note in pack.notes)]))
        if len(files) + len(said) < self._fits(umo):  # one was that it had begun
            return [*said, *files]
        return [*files, *([part | {"after": True} for part in said] if pack.notes else [])]

    # -- translations of blogs that were not here before ----------------------------

    def _translate(self, article: dict[str, Any]) -> bool:
        """Begin with it in the background; False if there will not be any."""
        manager, entry_id = self.articles(), article["entry_id"]
        if not article["body"].strip() or not manager.translates(entry_id):
            return False

        def work() -> None:
            try:
                manager.translate(entry_id)
                self.untranslated.pop(entry_id, None)
            except Exception as exc:  # it is asked for once more with the next command
                print(f"没能翻译这篇博客：{exc}")
                self.untranslated[entry_id] = str(exc) or type(exc).__name__

        with self.lock:
            self.translating = {name: thread for name, thread in self.translating.items() if thread.is_alive()}
            if entry_id not in self.translating:
                self.translating[entry_id] = threading.Thread(target=work, name="qq-translation", daemon=True)
                self.translating[entry_id].start()
        return True

    def _translation(self, umo: str) -> list[Part]:
        article = self._last_article(umo)
        if not article["translation"]:
            if not self._translate(article):
                return _text("没有译文：还没有填翻译服务的 API Key，或者没有打开博客的翻译。")
            self.translating[article["entry_id"]].join(TRANSLATION_SECONDS)
            article = self._last_article(umo)
        if not article["translation"]:
            if trouble := self.untranslated.pop(article["entry_id"], ""):
                return _text(f"没能翻译：{trouble[:200]}\n发送“{COMMAND} 译文”再试一次。")
            return _text(f"译文还没有好，过一会儿发送“{COMMAND} 译文”再看。")
        parts = translated_parts(article) if article["kind"] == "blog" else _text(article_text(article))
        before = self._talk(umo)["rest"]
        answer = self._give(umo, parts, most=1, whole=self.goes_on(umo))
        talk = self._talk(umo)
        talk["rest"], talk["most"] = [*talk["rest"], *before], 0
        return answer

    def new_article(self, entry_id: str) -> list[Part]:
        """An article as it goes to a chat that wants to have everything new.

        A blog as a whole, of official news the beginning, and all photos.
        """
        article = self.articles().detail(entry_id)
        again = ask_again(article["member_name"] if article["kind"] == "blog" else "")
        parts, note = _text(article_text(article, ARTICLE_LENGTH, more=f"{again}看全文")), ""
        if article["kind"] == "blog":
            parts = blog_parts(article)
        if self.with_media():
            how = self.photos()
            photos, missed = self._fetched(_arranged(self._photos(article, how), NEW_PHOTOS, how), new=True)
            parts += photos
            if missed:
                note = f"（这篇有 {article['pictures']} 张照片，{len(missed)} 张没有取到。{again}再看）"
        elif article["pictures"]:
            note = ONLY_ON_COMPUTER.format(article["pictures"])
        if note:
            parts[-1]["text"] = f"{parts[-1]['text']}\n\n{note}".strip()
        return parts

    # -- dates -------------------------------------------------------------

    def _dates(self, umo: str, wish: Wish) -> list[Part]:
        """What the next two weeks bring, or some days: for one member, or whatever is worth knowing."""
        today = self._today()
        first, last = wish.first or f"{today}", wish.last or f"{today + timedelta(days=14)}"
        # A name, however it was written, or a word from the title.
        lines = self._lines_of_dates(first, last, [wish.name, *member_of(wish.name, self.called())], whole=bool(wish.first))
        when = in_words(wish.first, wish.last, today) or "接下来两周"
        if not lines:
            return _text(f"{when}没有找到{f'“{wish.name}”的' if wish.name else ''}日程。")
        head = " · ".join(filter(None, (wish.name, f"{when}（日本时间）" if not wish.first else when)))
        return self._give(umo, self._list(head, lines), most=1)

    def morning(self, names: list[str]) -> list[Part]:
        """What this day brings, for a chat that wants to know in the morning; nothing if there is nothing."""
        try:
            today = self._today()
            lines = self._lines_of_dates(f"{today}", f"{today}", names, whole=True)
            if not lines:
                return []
            head = f"早上好！今天 {today.month}月{today.day}日 周{'一二三四五六日'[today.weekday()]}（日本时间）"
            left = len(lines) - MORNING_LINES
            tail = f"还有 {left} 项，发送“{COMMAND} 日程 今天”看全部" if left > 0 else ""
            return _text("\n".join([head, "", *lines[:MORNING_LINES], *(["", tail] if tail else [])]))
        finally:
            self.library().release()

    def _lines_of_dates(self, first: str, last: str, names: list[str], *, whole: bool) -> list[str]:
        """With "whole" everything of these days, also what is over; otherwise what is worth knowing of the time to come."""
        today = self._today()
        now = f"{datetime.now(JAPAN):%Y-%m-%d %H:%M}"
        wanted = [plain_name(name) for name in names if name]
        lines: dict[tuple[str, str], str] = {}
        for service in SERVICES:
            if wanted or whole:
                found = [
                    {"day": item["day"], "time": item["time"], "official": item}
                    for item in self.schedule().items(service, first, last)
                    if not wanted or any(name in plain_name("".join(item["members"]) + item["title"]) for name in wanted)
                    and (whole or not item["time"] or f"{item['day']} {item['time']}" >= now)
                ]
            else:
                found = []
            if not wanted:
                # What the ticket shop says is for the user alone.
                found += [item for item in self.upcoming(service, first, last) if "signup" not in (item.get("official") or {})]
            for item in found:
                official = item.get("official")
                title = " ".join(part for part in (official["where"], official["title"]) if part) if official else (
                    item["article"]["title_zh"] or item["article"]["title"]
                )
                entry = official["id"] if official else item["article"]["entry_id"]
                people = "、".join(official["members"][:3]) if official and not wanted else ""
                when = " ".join(filter(None, ("" if first == last else _short_day(item["day"], today), item["time"])))
                what = " · ".join(filter(None, (
                    f"{when}{' 截止' if item.get('deadline') else ''}".strip(), title if len(title) <= 40 else title[:39] + "…",
                )))
                lines.setdefault((item["day"] + (item["time"] or "99"), entry), what + (f"（{people}）" if people else ""))
        return [lines[key] for key in sorted(lines)]
