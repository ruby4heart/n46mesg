"""Answers to what somebody asks the robot for in QQ.

An official robot may reply to one message only a few times, so several
messages become one text with the pictures behind it, and what does not fit
waits until somebody asks for "更多".  A blog always goes out as a whole, with
its translation and all photos: if there are too many photos, several of them
share one picture, and where the robot may speak without being asked, it goes on
after the last reply.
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
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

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
from .sheets import readable, shared_out, sheet
from .words import KINDS, Wish, in_words, understand


MOST_IN_GROUP, MOST_ALONE = 5, 4  # replies to one message that QQ lets through
MOST_MESSAGES = 60
MOST_ARTICLES = 60
LINES = 15  # of a list in one message
ONLY_ON_COMPUTER = "（{} 张照片可在电脑上的程序里查看）"
KEEP_SECONDS = 60 * 60
KEEP_CHATS = 50
MEDIA_SECONDS = 20  # the plugin waits 45 s for an answer
SITE_SECONDS = 15
ASK_AGAIN_SECONDS = 60 * 60
ARTICLE_LENGTH = 700  # of official news that nobody has asked for
NEW_PHOTOS = 4  # messages with photos behind such an article
NEW_SECONDS = 60  # to fetch them, as nobody is waiting
NEW_KEEP_SECONDS = 3 * 24 * 60 * 60  # a chat may get them later, for example after the night
Part = dict[str, Any]
Fetch = Callable[[], "Path | tuple[bytes, str]"]


def article_text(
    article: dict[str, Any], limit: int = 0, when: str = "", more: str = "全文在电脑上的程序里"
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
        self.lock = threading.Lock()
        self.talks: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self.asked: dict[tuple[str, int, str], float] = {}

    # -- what was said before ----------------------------------------------

    def _talk(self, umo: str) -> dict[str, Any]:
        with self.lock:
            talk = self.talks.pop(umo, None)
            if talk is None or time.monotonic() - talk["at"] > KEEP_SECONDS:
                talk = {"rest": [], "most": 0, "articles": []}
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
            if after:
                hint = f"还有{self._how_much(talk['rest'])}，会接着发。没有收全时，发送“{COMMAND} 更多”"
            if missed:
                hint = f"有 {len(missed)} 张照片没有取到，{hint or f'发送“{COMMAND} 更多”再试一次'}"
                talk["rest"] = [*_packed(missed, fits), *talk["rest"]]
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
                    text = f"{part['text']}\n（这{'张' if part['kind'] == 'photo' else '段'}{KINDS[part['kind']]}没有取到，可以在电脑上的程序里看）"
                    part = {"kind": "text", "text": text.strip(), "path": ""}
            ready.append(part)
        return ready, missed

    # -- commands ----------------------------------------------------------

    def answer(self, umo: str, text: str) -> list[Part]:
        try:
            wish = understand(text, self._today())
            return self._answer(umo, wish)
        except DownloadError as exc:
            return _text(str(exc))
        finally:
            self.library().release()

    @staticmethod
    def _today() -> date:
        return date.fromisoformat(japan_day(format_timestamp(datetime.now(timezone.utc))))

    def _answer(self, umo: str, wish: Wish) -> list[Part]:
        if wish.what in KINDS or wish.what == "messages":
            return self._messages(umo, wish)
        if wish.what in {"blog", "news"}:
            return self._articles(umo, wish)
        if wish.what == "schedule":
            return self._dates(umo, wish)
        if wish.what == "more":
            talk = self._talk(umo)
            return self._give(umo, talk["rest"], talk["most"]) if talk["rest"] else _text("没有更多了。")
        if wish.what == "pick":
            known = self._talk(umo)["articles"]
            if not 0 < wish.number <= len(known):
                return _text(f"先发送“{COMMAND} 博客 今天”或“{COMMAND} 新闻”，再用“第 2 篇”选一篇看。")
            return self._whole_article(umo, known[wish.number - 1])
        if wish.what == "years":
            return self._years(umo)
        if wish.what == "members":
            return _text(self._names())
        if wish.what == "status":
            return _text(self.status())
        if wish.name:  # only a name
            if self._matching(wish.name):
                return self._messages(umo, wish)
            if self.articles().chosen("blog", author=wish.name):
                return self._articles(umo, Wish("blog", wish.name))
            return _text(f"没有看懂“{wish.name}”。\n\n{self._help()}")
        return _text(self._help())

    def _members(self) -> list[dict[str, Any]]:
        return [member for member in self.library().overview({})["members"] if member["latest"]]

    def _matching(self, name: str) -> list[dict[str, Any]]:
        wanted = plain_name(name)
        return [member for member in self._members() if wanted in plain_name(member["name"])]

    def _names(self) -> str:
        lines = []
        for service, group in SERVICES.items():
            names = [member["name"] for member in self._members() if member["service_id"] == service]
            if names:
                lines.append(f"{group}：{'、'.join(names)}")
        return "\n".join(["可以查这些成员的消息", *lines]) if lines else "电脑上还没有接收到任何消息。"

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
            f"{COMMAND} 新闻 本周",
            f"{COMMAND} 日程 明天",
            f"{COMMAND} 搜索 圣诞",
            "",
            "时间可以写：今天、昨天、24号、12-24、2025-12-24、周三、3天、本周、上个月、12-20到12-24（日本时间）",
            "其他：更多、那年今天、成员、状态、订阅",
        ))

    # -- messages ----------------------------------------------------------

    def _messages(self, umo: str, wish: Wish) -> list[Part]:
        everybody, members, today = self._members(), self._matching(wish.name), self._today()
        if not everybody:
            return _text("电脑上还没有接收到任何消息。")
        if not members:
            return _text(f"没有找到“{wish.name}”。可以查询：{'、'.join(member['name'] for member in everybody)}")
        when = in_words(wish.first, wish.last, today)
        if wish.first > f"{today}":
            return _text(f"{when}还没有到。")
        note = self._ask_site(wish, members) if wish.first and wish.first == wish.last else ""
        several = wish.first or wish.needle
        found, total = self.library().chosen(
            members, wish.first, wish.last, kinds=wish.kinds, text=wish.needle,
            limit=min(wish.count, MOST_MESSAGES) or (MOST_MESSAGES if several else 1),
        )
        who = members[0]["name"] if wish.name and len({member["name"] for member in members}) == 1 else ""
        what = KINDS.get(wish.what, "消息")
        if not found:
            about = f"写着“{wish.needle}”的" if wish.needle else ""
            return _text("\n".join(filter(None, (f"{when}没有找到{who}{'的' if who and not about else ''}{about}{what}。", note))))
        if len(found) == 1 or wish.kinds:
            parts = [part for item in found for part in self._one(item)]
        else:
            head = [who, when, f"“{wish.needle}”" if wish.needle else "", f"{total} 条" if several else f"最新 {len(found)} 条"]
            if several and total > len(found):
                head.append(f"这里是最新的 {len(found)} 条")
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
            return _text(f"{text}\n（{KINDS[item['type']]}可在电脑上的程序里查看）")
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
            blocks.append("（照片、视频和语音可在电脑上的程序里查看）")
        elif missing:
            blocks.append("（没有附上的，可在电脑上的程序里查看）")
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
        return "（这一天没能向官网核对，只有电脑上已经存下的）" if failed else ""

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

    def _articles(self, umo: str, wish: Wish) -> list[Part]:
        today, blog = self._today(), wish.what == "blog"
        when = in_words(wish.first, wish.last, today)
        if wish.first > f"{today}":
            return _text(f"{when}还没有到。")
        found = self.articles().chosen(
            wish.what, author=wish.name if blog else "", query=wish.needle or ("" if blog else wish.name),
            first=wish.first, last=wish.last,
            limit=min(wish.count, MOST_ARTICLES) or (MOST_ARTICLES if wish.first or wish.needle else 1 if blog else 8),
        )
        if not found:
            what = "博客" if blog else "新闻"
            if not (wish.name or wish.first or wish.needle):
                return _text(f"电脑上还没有接收到{what}。")
            about = f"“{wish.needle or wish.name}”的" if wish.needle or wish.name else ""
            return _text(f"{when or '最近'}没有{'关于' if about and not blog else ''}{about}{what}。")
        if len(found) == 1 and (blog or wish.count or wish.first):
            return self._whole_article(umo, found[0]["entry_id"])
        head = " · ".join(filter(None, ("博客" if blog else "官方新闻", wish.needle or wish.name, when, f"{len(found)} 篇" if blog else "")))
        lines = []
        for number, item in enumerate(found, 1):
            title = item["title_zh"] or item["title"]
            one_day = blog and wish.first and wish.first == wish.last
            day = japan_clock(item["published_at"]) if one_day else _short_day(item["day"], today)
            who = item["member_name"] if blog else SERVICES[item["service"]][:-2]
            lines.append(f"{number}. {day} {who} · {title if len(title) <= 50 else title[:49] + '…'}")
        answer = self._give(umo, self._list(head, lines, f"看全文：发送“{COMMAND} 第1篇”"), most=1)
        self._talk(umo)["articles"] = [item["entry_id"] for item in found]
        return answer

    @staticmethod
    def _list(head: str, lines: list[str], tail: str = "") -> list[Part]:
        pages = [lines[start: start + LINES] for start in range(0, len(lines), LINES)]
        return [
            part for page in pages
            for part in _text("\n".join([head, *page, *(["", tail] if tail else [])]))
        ]

    def _whole_article(self, umo: str, entry_id: str) -> list[Part]:
        manager = self.articles()
        article = manager.detail(entry_id)
        when = f"🕒 {_short_day(article['day'], self._today())} {japan_clock(article['published_at'])}"
        parts = blog_parts(article, when) if article["kind"] == "blog" else _text(article_text(article, when=when))
        whole = self.goes_on(umo)
        if self.with_media():
            fits = self._fits(umo)
            left = fits - len(parts) if whole else fits - len(parts) % fits
            # Rather behind the last reply than all on one picture.
            parts += _packed(self._photos(article), NEW_PHOTOS if whole and left < 2 else left)
        elif article["pictures"]:
            parts += _text(ONLY_ON_COMPUTER.format(article["pictures"]))
        return self._give(umo, parts, whole=whole)

    def _photos(self, article: dict[str, Any]) -> list[Fetch]:
        picture = self.articles().picture
        return [
            lambda index=index: picture(article["entry_id"], index, reading=True) for index in range(article["pictures"])
        ]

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
            photos, missed = self._fetched(_packed(self._photos(article), NEW_PHOTOS), new=True)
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
        now, wanted = f"{datetime.now(JAPAN):%Y-%m-%d %H:%M}", plain_name(wish.name)
        lines: dict[tuple[str, str], str] = {}
        for service in SERVICES:
            if wanted or wish.first:
                found = [
                    {"day": item["day"], "time": item["time"], "official": item}
                    for item in self.schedule().items(service, first, last)
                    if wanted in plain_name("".join(item["members"]) + item["title"])
                    and (wish.first or not item["time"] or f"{item['day']} {item['time']}" >= now)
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
        when = in_words(wish.first, wish.last, today) or "接下来两周"
        if not lines:
            return _text(f"{when}没有找到{f'“{wish.name}”的' if wish.name else ''}日程。")
        head = " · ".join(filter(None, (wish.name, f"{when}（日本时间）" if not wish.first else when)))
        return self._give(umo, self._list(head, [lines[key] for key in sorted(lines)]), most=1)
