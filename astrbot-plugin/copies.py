"""Keeps a compressed copy of what the program has, and answers from it while the program is away.

The program says each time which state is its newest.  Whatever is missing here
is fetched in the background: first the texts, which are small, then photos and
voice messages if the user wants them, the newest first and up to a limit.  The
copy that is complete stays in use until the next one is.  Blogs and news that
are newer come from the feeds, see reading.py, and old blogs from the official
sites, see others.py.
"""

import asyncio
import contextlib
import datetime
import io
import shutil
import time
import urllib.request
from pathlib import Path

from astrbot.api import logger

from .answering import kept
from .answering.answers import FEED_DAYS, QqAnswers, ask_again
from .answering.basics import BEIJING, JAPAN, UTC, DownloadError, night_end, parse_timestamp
from .answering.sites import KINDS
from .answering.template import TelegramTemplateSettings, message_text
from .answering.translating import glossary_of
from .answering.words import members_wanted, understand
from .others import Others
from .reading import Reader

MOST_BYTES = 1 << 30  # for photos and voice messages
LEAST_FREE = 1 << 30  # of the disk, so that nothing else runs out of space
AT_ONCE = 3
FILE_SECONDS = 5 * 60
RETRY_SECONDS = 60
EDGE = 1080
QQ_EDGE = 1280
PICTURE_BYTES = 20 << 20
PHOTOS, VOICES = (".avif", ".webp", ".jpg"), (".ogg", ".m4a")


class Copy:
    def __init__(self, folder: Path, fetch, tell, own=dict):
        self.folder = folder
        self.fetch = fetch  # writes a file of the program to a path
        self.tell = tell  # lets the program know how far it is
        self.kept: kept.Kept | None = None
        self.newest = ""
        self.finished = ""  # the last state of which everything is here
        self.checked = ""
        self.task: asyncio.Task | None = None
        self.retry_at = 0.0
        self.size = self.files = self.left = 0
        self.full = False  # only the newest photos and voice messages have a place
        self.problem = ""
        self.lost: set[tuple] = set()  # what the program could not send either
        self.reader = Reader(folder.with_name("feeds.json"), self._known, self._looked, own)
        self.others = Others(folder.with_name("old-blogs.bz2"), self._known, self.reader)
        self.telling: asyncio.Task | None = None
        self.answers = QqAnswers(
            library=lambda: self.kept, organizer=lambda: self, articles=self._articles,
            schedule=lambda: self.kept, upcoming=lambda *days: self.kept.upcoming(*days),
            write=self._write, status=self._status, with_media=lambda: self.kept.contents["send_media"],
            receiving=lambda: False, folder=folder / "sent", available=lambda item: self._stored(item) is not None,
            goes_on=lambda umo: not night_end(time.time()),
            photos=lambda: self.kept.contents.get("photos", "each"),
            called=lambda: glossary_of(self.reader.plan).nicknames,
        )

    # -- what is here ------------------------------------------------------

    @property
    def blocks(self) -> Path:
        return self.folder / "blocks"

    def load(self) -> None:
        """What was kept before AstrBot was started."""
        self.reader.load()
        self.others.load()
        self.answers.packs.tidy()
        try:
            name, _, self.checked = (self.folder / "current").read_text("utf-8").partition("\n")
            state = kept.Kept(self.blocks, name, see)
        except (OSError, ValueError):
            return
        if all(state.path(block).is_file() for block in state.blocks()):
            self.kept = state
        self._measure()

    def _measure(self) -> None:
        self.size = self.files = 0
        for path in self.folder.rglob("*"):
            if path.is_file() and not {"sent", "qq-packs"} & set(path.parts):
                self.size += path.stat().st_size
                self.files += path.suffix != ".bz2" and path.name != "current"

    def report(self) -> dict:
        return {
            "heard": self.newest, "has": self.kept.contents["mode"] if self.kept else "",
            "ready": self.kept is not None, "finished": bool(self.finished) and self.finished == self.newest,
            "bytes": self.size, "files": self.files, "left": self.left, "full": self.full,
            "problem": self.problem, "feeds": self.reader.report(),
        }

    def _articles(self) -> kept.KeptArticles:
        return kept.KeptArticles(self.kept, self.reader.newer, self.others)

    def _known(self, source: str, first: str, last: str) -> set[str]:
        if not self.kept:
            return set()
        try:
            return self._articles().ids(source, first, last)
        finally:
            self.kept.release()

    def _looked(self) -> None:
        """The feeds were read; the program may want to know how that went."""
        self.telling = asyncio.create_task(self._tell())

    async def _tell(self) -> None:
        with contextlib.suppress(Exception):  # it will hear it with the next question
            await self.tell(self.report())

    # -- keeping up ----------------------------------------------------------

    async def heard(self, news) -> None:
        """What the program says about its newest state; older programs say nothing."""
        if not isinstance(news, dict) or not isinstance(news.get("stamp"), str):
            return
        self.newest = news["stamp"]
        if self.newest:
            # Without a plan, but with its mark, it is still the one that is here.
            if not news.get("plan") or news["plan"] != self.reader.plan_mark:
                self.reader.heard(news.get("feeds") or {}, news.get("plan") or "")
        busy = self.task is not None and not self.task.done()
        if not self.newest:
            await self.stop()
            await self.reader.forget()
            await asyncio.to_thread(self.others.forget)
            self.kept, self.finished, self.problem, self.left, self.full = None, "", "", 0, False
            if self.folder.is_dir():
                await asyncio.to_thread(shutil.rmtree, self.folder, True)
                self._measure()
        elif self.newest != self.finished:
            if not busy and time.monotonic() >= self.retry_at:
                self.task = asyncio.create_task(self._sync())
        if self.kept and self.kept.name == self.newest and news.get("checked"):
            self._mark(str(news["checked"]))

    def _mark(self, checked: str) -> None:
        """Up to when the texts here are complete."""
        if checked != self.checked:
            self.checked = checked
            write(self.folder / "current", f"{self.kept.name}\n{checked}".encode())

    async def stop(self) -> None:
        await self.reader.stop()
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None

    async def _sync(self) -> None:
        name = self.newest
        try:
            if not self.kept or self.kept.name != name:
                await self._fetch_texts(name)
            if await self._fetch_media():
                self.finished, self.problem = name, ""
        except (ConnectionError, asyncio.TimeoutError):
            self.retry_at = time.monotonic() + 5  # it goes on where it was
        except Exception as exc:
            if str(exc) != self.problem:
                logger.warning(f"没能存下电脑上的内容，过一会儿再试：{exc or type(exc).__name__}")
            self.problem, self.retry_at = str(exc) or type(exc).__name__, time.monotonic() + RETRY_SECONDS
        finally:
            await asyncio.to_thread(self._measure)
        await self._tell()

    async def _fetch_texts(self, name: str) -> None:
        self.blocks.mkdir(parents=True, exist_ok=True)
        await self._fetch_block(name)
        state = await asyncio.to_thread(kept.Kept, self.blocks, name, see)
        needed = state.blocks()
        places = asyncio.Semaphore(AT_ONCE)

        async def bring(block: str) -> None:
            async with places:
                await self._fetch_block(block)

        await gathered(bring(block) for block in needed)
        # Somebody may be reading the state that was used until now.
        needed |= self.kept.blocks() if self.kept else set()
        await asyncio.to_thread(write, self.folder / "current", f"{name}\n{self.checked}".encode())
        first, self.kept = self.kept is None, state
        for path in self.blocks.iterdir():
            if path.stem not in needed:
                path.unlink(missing_ok=True)
        await self.reader.tidy()
        if first:
            counts = state.contents["counts"]
            logger.info(f"电脑关机时也能查了：存下 {counts['messages']} 条消息、{counts['blog']} 篇博客")

    async def _fetch_block(self, name: str) -> None:
        path = self.blocks / f"{name}.bz2"
        if path.is_file():
            return
        part = path.with_suffix(".part")
        await self.fetch(f"/qq-copy/{name}", str(part), FILE_SECONDS)
        await asyncio.to_thread(check, part, name)
        part.replace(path)

    # -- photos and voice messages ---------------------------------------------

    def _place(self, service: str, group: int) -> Path:
        return self.folder / "media" / f"{service}-{group}"

    def _plan(self, state: kept.Kept) -> tuple[list[tuple], dict[tuple, Path]]:
        """Everything that was ever sent, the newest first, and what is here of it."""
        wanted, here = [], {}
        for member in state.contents["members"]:
            service, group = member["service"], member["group"]
            wanted += [
                (at, service, group, number, kind, has)
                for at, number, kind, has in kept.unpack_media(state.read(member["media"]))
            ]
        for path in (self.folder / "media").glob("*/*"):
            service, _, group = path.parent.name.rpartition("-")
            if path.suffix in (*PHOTOS, *VOICES):
                here[service, int(group), int(path.stem)] = path
            else:
                path.unlink(missing_ok=True)  # left over from a run that was cut short
        return sorted(wanted, reverse=True), here

    async def _fetch_media(self) -> bool:
        """Whether everything is here now; False if there is something newer to begin with."""
        state = self.kept
        if state.contents["mode"] != "all":
            self.left, self.full = 0, False
            await asyncio.to_thread(shutil.rmtree, self.folder / "media", True)
            return True
        wanted, here = await asyncio.to_thread(self._plan, state)
        keep: set[tuple] = set()
        missing = {(service, group, number) for _, service, group, number, _, has in wanted if has}
        self.left = len(missing - here.keys() - self.lost)
        size, turn, self.full = 0, iter(wanted), False

        async def bring() -> None:
            nonlocal size
            for _, service, group, number, kind, has in turn:
                if self.full or self.newest != state.name:
                    return
                key = (service, group, number)
                if (path := here.get(key)) is None:
                    if not has or key in self.lost:
                        continue
                    if shutil.disk_usage(self.folder).free < LEAST_FREE:
                        raise RuntimeError("服务器的硬盘只剩不到 1 GB，照片和语音没有继续存")
                    path = await self._fetch_medium(service, group, number, kind)
                    self.left -= 1
                    if path is None:
                        self.lost.add(key)
                        continue
                    self.size, self.files = self.size + path.stat().st_size, self.files + 1
                size += path.stat().st_size
                if size > MOST_BYTES:
                    self.full = True
                    return
                keep.add(key)

        await gathered([bring(), bring()])
        if self.newest != state.name:
            return False
        for path in (self.folder / "media").glob("*/*"):
            service, _, group = path.parent.name.rpartition("-")
            if (service, int(group), int(path.stem)) not in keep:
                path.unlink(missing_ok=True)
        self.left = 0
        return True

    async def _fetch_medium(self, service: str, group: int, number: int, kind: str) -> Path | None:
        place = self._place(service, group)
        place.mkdir(parents=True, exist_ok=True)
        part = place / f"{number}.part"
        try:
            await self.fetch(f"/qq-copy/{service}/{group}/{number}", str(part), FILE_SECONDS)
            if kind == "photo":
                return await asyncio.to_thread(shrink_photo, part)
            return await shrink_voice(part)
        except (ConnectionError, asyncio.TimeoutError):
            raise  # the program has gone
        except Exception as exc:
            logger.warning(f"有一个文件没能存下：{exc or type(exc).__name__}")
            return None
        finally:
            part.unlink(missing_ok=True)

    def _stored(self, item: dict) -> Path | None:
        if item["type"] == "video":
            return None
        base = self._place(item["service_id"], item["group_id"]) / str(item["id"])
        return next((path for end in (*PHOTOS, *VOICES) if (path := base.with_suffix(end)).is_file()), None)

    # -- answers -----------------------------------------------------------------

    def answer(self, umo: str, text: str, files: int = 0) -> list[dict] | None:
        """Nothing if the program itself is needed, or if the user has not allowed this chat."""
        if not self.kept or umo not in self.kept.contents["chats"] or text.split()[:1] == ["订阅"]:
            return None
        if members_wanted(text) is not None:
            return [{"kind": "text", "text": "电脑没连上，现在改不了。等电脑上的程序打开以后再发一次。", "path": ""}]
        parts = self.answers.answer(umo, text, follows=True, files=files)
        if not parts or any(part["kind"] in {"wait", "file"} for part in parts):
            return parts  # made here, from what the official site has now
        if HERE not in parts[0]["text"] and text != "译文":
            note = f"（电脑没连上{self._how_new(text)}）"
            for part in parts:
                if part["kind"] in {"text", "photo"}:  # QQ shows video and voice without any text
                    part["text"] = f"{part['text']}\n\n{note}".strip()
                    break
        return parts

    def morning(self, umo: str) -> list[dict]:
        """What the day brings; nothing if there is nothing."""
        return self.answers.morning(self.reader.only(umo))

    def new_article(self, entry_id: str) -> list[dict]:
        try:
            return self.answers.new_article(entry_id)
        finally:
            self.kept.release()

    def what_is_missing(self, entry_id: str, *, sure: bool = True) -> str:
        article = self._articles().detail(entry_id)
        blog = article["kind"] == "blog"
        return (
            f"上面这篇{'博客' if blog else '新闻'}{'' if sure else '可能'}没有发全，"
            f"{ask_again(article['member_name'] if blog else '')}可以再看。"
        )

    def asks_for(self, umo: str, text: str) -> str:
        """Whether an allowed chat asks for "blog" or "news", which may be newer in the feeds."""
        if not self.kept or umo not in self.kept.contents["chats"]:
            return ""
        with contextlib.suppress(DownloadError):
            wish = understand(text, datetime.datetime.now(JAPAN).date())
            if wish.what in KINDS and not self._long_ago(wish):
                return wish.what
        return ""

    @staticmethod
    def _long_ago(wish) -> bool:
        """Whether nothing in a feed can be meant."""
        today = datetime.datetime.now(JAPAN).date()
        return bool(wish.order or wish.last and wish.last < f"{today - datetime.timedelta(days=FEED_DAYS)}")

    def _how_new(self, text: str) -> str:
        with contextlib.suppress(DownloadError):
            wish = understand(text, datetime.datetime.now(JAPAN).date())
            if wish.what in KINDS and self._long_ago(wish):
                return ""  # it does not become newer
            kinds = KINDS if wish.what == "pick" else {wish.what} & KINDS.keys()  # "第 2 篇" of either
            if read := min(filter(None, map(self.reader.until, kinds)), default=0):
                return f"，{in_beijing(datetime.datetime.fromtimestamp(read, UTC))} 从 RSS 读取"
        return f"，存到 {moment}" if (moment := self._until()) else ""

    def _until(self) -> str:
        return in_beijing(parse_timestamp(self.checked)) if self.checked else ""

    def _status(self) -> str:
        counts = self.kept.contents["counts"]
        return "\n".join(filter(None, (
            f"电脑没连上，现在用的是{HERE}。",
            f"内容到：{self._until()}" if self.checked else "",
            f"消息 {counts['messages']} 条，博客 {counts['blog']} 篇",
            self._feeds_in_words(),
            "新消息要等电脑打开以后才会接收。",
        )))

    def _feeds_in_words(self) -> str:
        if not self.reader.sources():
            return ""
        if self.reader.problem:
            return "博客和新闻由服务器自己读，但现在读不到 RSS。"
        return f"博客和新闻由服务器自己读{'，有新的会照常转发' if self.reader.plan.get('forward') else ''}。"

    def _write(self, item: dict, name: str, service: str) -> str:
        return message_text(item, name, service, TelegramTemplateSettings(**self.kept.contents["template"]))

    @staticmethod
    def day_is_complete(service: str, day: str, group: int) -> bool:
        return True  # there is nobody to ask for more

    def media(self, service: str, group: int, number: int, _: str):
        """A file in a form that QQ understands."""
        path = self._stored({"service_id": service, "group_id": group, "id": number, "type": ""})
        if path is None:
            raise DownloadError(kept.ONLY_THERE)
        if path.suffix in VOICES or path.suffix == ".jpg":
            return path
        from PIL import Image

        with Image.open(path) as picture:
            buffer = io.BytesIO()
            picture.convert("RGB").save(buffer, "JPEG", quality=88)
        return buffer.getvalue(), "image/jpeg"


HERE = "服务器上存的一份"


def in_beijing(moment: datetime.datetime) -> str:
    moment = moment.astimezone(BEIJING)
    return f"{moment.month}/{moment.day} {moment:%H:%M} 北京时间"


async def gathered(tasks) -> None:
    """All of them; the first that fails ends the others."""
    tasks = [asyncio.ensure_future(task) for task in tasks]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_bytes(data)
    part.replace(path)


def check(path: Path, name: str) -> None:
    try:
        kept.unpacked(path.read_bytes(), name)
    except ValueError:
        path.unlink(missing_ok=True)
        raise


def smaller_photo(source: str, target: str) -> None:
    """About 200 KB for a photo that is too much for a slow line."""
    from PIL import Image, ImageOps

    with Image.open(source) as picture:
        picture = ImageOps.exif_transpose(picture).convert("RGB")
        picture.thumbnail((QQ_EDGE, QQ_EDGE))
        picture.save(target, "JPEG", quality=80, optimize=True)


def shrink_photo(source: Path) -> Path:
    """About 50 KB for a photo that still fills the screen of a phone."""
    from PIL import Image, ImageOps, features

    with Image.open(source) as picture:
        picture.draft("RGB", (EDGE, EDGE))
        picture = ImageOps.exif_transpose(picture).convert("RGB")
        picture.thumbnail((EDGE, EDGE))
        if features.check("avif"):
            end, options = ".avif", {"format": "AVIF", "quality": 50, "speed": 8, "max_threads": 1}
        else:
            end, options = ".webp", {"format": "WEBP", "quality": 70}
        half = source.with_suffix(".half")
        picture.save(half, **options)
    target = source.with_suffix(end)
    half.replace(target)
    return target


async def shrink_voice(source: Path) -> Path:
    """Speech needs 3 KB a second; without ffmpeg it stays as it is."""
    half = source.with_suffix(".half")
    try:
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-i", str(source), "-vn", "-ac", "1", "-c:a", "libopus", "-b:a", "24k",
            "-application", "voip", "-f", "ogg", str(half),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            worked = await process.wait() == 0
        except asyncio.CancelledError:
            process.kill()
            raise
    except OSError:
        worked = False
    if worked and half.stat().st_size < source.stat().st_size:
        target = source.with_suffix(".ogg")
        half.replace(target)
    else:
        half.unlink(missing_ok=True)
        target = source.with_suffix(".m4a")
        source.replace(target)
    return target


def see(address: str) -> tuple[bytes, str]:
    """A picture of a blog, which the official site shows to everybody."""
    request = urllib.request.Request(address, headers={"User-Agent": "Mozilla/5.0", "Accept": "image/*"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            kind, data = response.headers.get_content_type(), response.read(PICTURE_BYTES + 1)
    except OSError as exc:
        raise DownloadError(f"图片下载失败：{exc}") from exc
    if not kind.startswith("image/") or len(data) > PICTURE_BYTES:
        raise DownloadError("图片地址没有返回图片")
    return data, kind
