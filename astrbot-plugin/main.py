"""Sends what the program sakamichimsg receives to QQ, and passes on commands.

Everything is decided by the program.  This plugin asks it for the next thing to
send, sends it and reports the outcome.  On the same computer it goes to the
program; on another machine the program comes here, see link.py.
"""

import asyncio
import importlib.util
import json
import os
import re
import tempfile
import time
from contextlib import asynccontextmanager, contextmanager
from functools import partial
from pathlib import Path
from urllib.parse import parse_qsl

import aiohttp

import astrbot.api.message_components as Comp
from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.star import Context, Star, StarTools

from .answering.basics import night_end
from .answering.packing import MOST_BYTES, why_not_sent
from .answering.translating import DEEPSEEK
from .copies import Copy, smaller_photo
from .link import Link, NotHere
from .reading import translator

VERSION = "2.4.1"
NAME = "astrbot_plugin_sakamichimsg"
OFFICIAL = {"qq_official", "qq_official_webhook"}
MENU_ROUTES = re.compile(r"/v2/(menu|panels(/[\w-]+)?(\?[\w=&%.-]+)?)", re.ASCII)
WAIT_SECONDS = 25
COMMAND_SECONDS = 80  # an old blog is looked up first, and its photos are fetched
FILE_SECONDS = 5 * 60  # for a photo or a video to come here from a computer at home
ZIP_SECONDS = 60 * 60  # and for a large file
SMALL_FILE = 9_500_000  # an AstrBot before 4.28 only sends files of up to 10 MB with an official robot
REPLY_SECONDS = 55 * 60  # after an hour QQ takes no more answers to a message
RETRY_SECONDS = 15
PACK_TRIES = 8  # with a program that is out of reach for a moment while it makes a ZIP
PAUSE_SECONDS = 1.5  # between two messages, so that QQ does not see a flood
MOST_IN_A_MINUTE = 18  # to one chat; QQ takes 20
MOST_OF_A_ROBOT = 28  # to all its chats in a minute; QQ takes 30 from one that nobody vouches for
UPLOAD_SECONDS = 60  # for a file to reach QQ; AstrBot allows 20, too little for a photo on a slow line
PHOTO_SECONDS = 80  # and if it is not there by then, the photo is made smaller
SMALL_PHOTO = 300_000  # bytes, of one that need not be made any smaller
SLOW_SECONDS = 60 * 60  # so long photos of that size are not tried again as they are
PATIENCE = 4  # with a program that may have been switched off just now
FEED_PATIENCE = 8  # with the RSS server, when somebody asks for articles
TRANSLATION_PATIENCE = 20  # and with a new one that is being translated
MODEL_SECONDS = 3 * 60  # for a model of AstrBot to translate a part of an article
GONE_SECONDS = 2 * 60  # without the program, before the feeds are read and passed on from here
# The program only answers requests addressed to this computer.
HEADERS = {"Host": "127.0.0.1"}


ON_THE_WAY = re.compile(r"None|图片|富媒体|文件|超时|upload|media|request failed|time[d ]*out|connect", re.IGNORECASE)
MADE_SMALLER = "（网络太慢，原图传不到 QQ，这张缩小了）"
QUICK = re.compile(r"[/／、]*(?:46|坂道)(?=\S)\s*(.+)", re.DOTALL)
SLASHED = re.compile(r"\s*[/／、]+(?:46|坂道)")


class TypedQuickly(filter.CustomFilter):
    """/46最新 without the space, but not every "46个"."""

    def filter(self, event: AstrMessageEvent, cfg: AstrBotConfig) -> bool:
        written = getattr(event.message_obj, "message_str", "") or ""
        return bool(
            event.is_at_or_wake_command and SLASHED.match(written) and QUICK.fullmatch(event.message_str.strip())
        )


class Unconfirmed(Exception):
    """QQ may or may not have received the message."""


class SakamichiMessage(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self.session: aiohttp.ClientSession | None = None
        self.task: asyncio.Task | None = None
        self.link: Link | None = None
        self.copy: Copy | None = None  # only on another machine; here the program sleeps when this does
        self.got: int | None = None  # the last thing to send that arrived here
        self.asked: set[asyncio.Task] = set()  # what takes long and goes on by itself
        self.busy: set[int] = set()  # files of the program that are being sent
        self.sent: dict[str, list[float]] = {}  # when something went to a chat, or from a robot, in the last minute
        self.patient: dict[int, list] = {}  # how long the requests of a robot may take otherwise
        self.narrow = (0, 0.0)  # from which size on photos do not get through, and until when this counts

    async def initialize(self):
        self.loop = asyncio.get_running_loop()
        # Only in a plugin file that was saved for another machine.
        place = Path(__file__).with_name("link.json")
        if place.is_file():
            values = json.loads(place.read_text("utf-8"))
            folder = Path(StarTools.get_data_dir(NAME))
            self.link = Link(int(values["port"]), str(values["secret"]), folder, values.get("ports"))
            self.copy = Copy(folder / "copy", self._fetch, lambda report: self._call("copied", report), self._translator)
            await asyncio.to_thread(self.copy.load)
        self.session = aiohttp.ClientSession(headers=HEADERS)
        self.task = asyncio.create_task(self._work())

    async def terminate(self):
        for task in (tasks := [task for task in (self.task, *self.asked) if task]):
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self.copy:
            await self.copy.stop()
        if self.link:
            await self.link.stop()
        if self.session:
            await self.session.close()

    # -- translating here ------------------------------------------------------

    def _translator(self) -> dict:
        """The service that was set for this plugin in AstrBot, if any."""
        chosen = self.config.get("translation") or {}
        if key := str(chosen.get("api_key") or "").strip():
            model = str(chosen.get("other_model") or "").strip() or str(chosen.get("model") or "deepseek-flash")
            address = str(chosen.get("base_url") or "").strip() or DEEPSEEK
            return {"provider": "deepseek", "api_key": key, "model": model, "base_url": address}
        if provider := str(chosen.get("astrbot_model") or ""):
            return {"provider": "astrbot", "api_key": "-", "model": provider, "ask": lambda *said: self._ask(provider, *said)}
        return {}

    def _ask(self, name: str, system: str, user: str) -> str:
        """A question to a model that is set up in AstrBot, from another thread."""
        provider = self.context.get_provider_by_id(name)
        if provider is None:
            raise RuntimeError("AstrBot 里没有这个模型了，请到插件设置里重新选一个")
        answer = asyncio.run_coroutine_threadsafe(provider.text_chat(prompt=user, system_prompt=system), self.loop)
        return (answer.result(MODEL_SECONDS).completion_text or "").strip()

    async def _answer_program(self, job: dict) -> None:
        """The program has no service of its own and asks the one that is set here."""
        result = {"id": job["id"], "ok": False}
        try:
            result["answer"] = {"text": await asyncio.to_thread(self._translate, job["system"], job["user"])}
            result["ok"] = True
        except Exception as exc:
            result["error"] = str(exc) or type(exc).__name__
            logger.warning(f"没能翻译：{result['error']}")
        await self._report(result)

    def _translate(self, system: str, user: str) -> str:
        if not (service := self._translator()):
            raise RuntimeError("插件设置里没有填 API Key")
        ask = service.get("ask") or translator(service).answer
        return ask(system, user)

    # -- talking to the program ----------------------------------------------

    def _url(self, path: str) -> str:
        return str(self.config.get("address") or "http://127.0.0.1:5173").rstrip("/") + path

    async def _call(self, action: str, body: dict) -> dict:
        seconds = COMMAND_SECONDS if action == "command" else WAIT_SECONDS + 20
        if self.link:
            patience = PATIENCE if action == "command" and self.copy.kept else 0
            answer = await self.link.call(action, body, seconds, patience=patience)
            if answer.get("error"):
                raise RuntimeError(answer["error"])
            return answer
        timeout = aiohttp.ClientTimeout(total=seconds)
        async with self.session.post(
            self._url(f"/api/qq/plugin/{action}"), json=body, timeout=timeout
        ) as response:
            answer = await response.json(content_type=None)
            if response.status != 200:
                raise RuntimeError(answer.get("error") or f"HTTP {response.status}")
            return answer

    @asynccontextmanager
    async def _file(self, part: dict):
        """The file on this computer, in a form that can be sent."""
        with tempfile.TemporaryDirectory(prefix="sakamichimsg-", ignore_cleanup_errors=True) as folder:
            path = part["path"]
            if not os.path.isfile(path):  # AstrBot runs somewhere else, for example in Docker
                path = os.path.join(folder, os.path.basename(part["url"]))
                try:
                    await self._fetch(part["url"], path, ZIP_SECONDS if part["kind"] == "file" else FILE_SECONDS)
                except asyncio.TimeoutError as exc:  # which would be taken for a silence of QQ
                    raise RuntimeError("等了很久，文件也没有从电脑传过来") from exc
            if part["kind"] == "audio":
                wave = os.path.join(folder, "voice.wav")
                path = wave if await convert_audio(path, wave) else path
            yield path

    async def _fetch(self, url: str, path: str, seconds: float = FILE_SECONDS):
        if self.link:
            answer = await self.link.call("file", {"url": url}, seconds, path)
            if answer.get("error"):
                raise RuntimeError(answer["error"])
            return
        with open(path, "wb") as target:
            async with self.session.get(self._url(url), timeout=aiohttp.ClientTimeout(total=seconds)) as response:
                response.raise_for_status()
                async for chunk in response.content.iter_chunked(1 << 16):
                    target.write(chunk)

    async def _wait_for_program(self):
        """On another machine there is nothing to do until the program has come."""
        try:
            await self.link.start()
        except OSError as exc:
            if len(self.link.ports) > 1:
                raise RuntimeError(f"{self.link.ports[0]} 到 {self.link.ports[-1]} 这些端口都被占用了（{exc}）") from exc
            raise RuntimeError(
                f"端口 {self.link.port} 已经被占用。请在电脑上的 sakamichimsg 里把服务器地址改成别的端口，"
                f"例如 1.2.3.4:6191，再重新保存、安装插件文件（{exc}）"
            ) from exc
        if self.link.here:
            return
        logger.info(f"正在 {self.link.port} 端口等待 sakamichimsg 连接")
        gone = time.monotonic()
        while not self.link.here:
            if time.monotonic() - gone > GONE_SECONDS:
                await self._pass_on()
            await asyncio.sleep(1)
        logger.info("sakamichimsg 已连接")

    async def _report(self, result: dict):
        """Until the program knows, or the message might be sent a second time."""
        while True:
            try:
                await self._call("result", result)
                return
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
                await asyncio.sleep(3)

    async def _pass_on(self):
        """The program is away: a new blog or a news item goes to a chat from here."""
        reader = self.copy.reader
        reader.look(alone=True)
        reader.translate()
        robots = {robot["id"]: robot["name"] for robot in self._robots()}
        resting = {robot for robot, name in robots.items() if name in OFFICIAL} if night_end(time.time()) else set()

        def ready(umo: str) -> bool:
            return umo.partition(":")[0] in robots.keys() - resting

        morning = reader.next_morning(ready) if self.copy.kept else None
        found = morning or (reader.next(ready) if self.copy.kept else None)
        if not found:
            return
        umo, scene, article = found
        try:
            make = partial(self.copy.morning, umo) if morning else partial(self.copy.new_article, article)
            parts = await asyncio.to_thread(make)
        except Exception as exc:
            logger.warning(f"有一篇文章没能转发，过一会儿再试：{type(exc).__name__}: {exc}")
            reader.failed(umo, article)
            return
        reader.mark(umo, article, told=not parts)
        chat, missing, unsure = {"id": 0, "umo": umo, "scene": scene}, False, False
        for number, part in enumerate(parts):
            result = await self._run(part | chat)
            if number and not result["ok"] and not result.get("uncertain"):
                await asyncio.sleep(RETRY_SECONDS)
                result = await self._run(part | chat)
            await asyncio.sleep(PAUSE_SECONDS)
            if not result["ok"] and not result.get("uncertain"):
                if number == 0:
                    reader.failed(umo, article)
                    return
                missing = True
            unsure = unsure or not result["ok"] and part["kind"] != "text"
        if (missing or unsure) and not morning:
            await self._run({"kind": "text", "text": self.copy.what_is_missing(article, sure=missing)} | chat)

    # -- sending -------------------------------------------------------------

    async def _work(self):
        reachable = True
        while True:
            try:
                if self.link:
                    await self._wait_for_program()
                robots, copy = self._robots(), {"copy": self.copy.report()} if self.copy else {}
                passed_on = self.copy.reader.untold() if self.copy else []
                translations = self.copy.reader.translations() if self.copy else []
                answer = await self._call(
                    "next",
                    {
                        # Soon after the start some may still be signing in.
                        "wait": WAIT_SECONDS if robots else 3,
                        "plugin": {"version": VERSION, "robots": robots, "model": bool(self._translator())} | copy,
                        "got": self.got, "busy": list(self.busy),
                        "passed_on": passed_on, "translations": translations,
                    },
                )
                reachable = True
                if self.copy:
                    self.copy.reader.told(passed_on, translations)
                    await self.copy.heard(answer.get("copy"))
                    self.copy.reader.look(alone=False)
                if job := answer.get("job"):
                    if job["kind"] == "model":  # takes longer, and the messages need not wait for it
                        self._aside(self._answer_program(job))
                        continue
                    self.got = job["id"]
                    if job["kind"] == "file":
                        self.busy.add(job["id"])
                        self._aside(self._send_file(job))
                        continue
                    result = await self._run(job)
                    if self.copy and job.get("article") and (result["ok"] or result.get("uncertain")):
                        self.copy.reader.mark(job["umo"], job["article"], told=True)
                    await self._report(result)
                    if job["kind"] != "robot":
                        await asyncio.sleep(PAUSE_SECONDS)
            except asyncio.CancelledError:
                raise
            except NotHere:
                await asyncio.sleep(1)
            except Exception as exc:
                if reachable:
                    logger.warning(f"连不上 sakamichimsg，会一直重试：{str(exc) or type(exc).__name__}")
                reachable = False
                await asyncio.sleep(RETRY_SECONDS)

    def _aside(self, work) -> None:
        """What takes long, while everything else goes on."""
        self.asked.add(asked := asyncio.create_task(work))
        asked.add_done_callback(self.asked.discard)

    async def _send_file(self, job: dict) -> None:
        try:
            await self._report(await self._run(job))
        except Exception as exc:
            logger.warning(f"程序没有听到文件有没有发出去：{str(exc) or type(exc).__name__}")
        finally:
            self.busy.discard(job["id"])

    @staticmethod
    def _most_bytes(platform: str) -> int:
        """How large a file may be that this robot sends."""
        # The library that AstrBot changes to after 4.30 does it by itself.
        places = "astrbot.core.platform.sources.qqofficial.qqofficial_chunked_upload", "qqbot.api.files"
        return MOST_BYTES if platform not in OFFICIAL or any(map(is_there, places)) else SMALL_FILE

    def _robots(self) -> list[dict]:
        """Every robot that could send something now."""
        found = []
        for platform in self.context.platform_manager.platform_insts:
            meta = platform.meta()
            http = getattr(getattr(platform, "client", None), "http", None)
            signed_in = meta.name not in OFFICIAL or getattr(http, "_token", True)
            if signed_in and meta.name != "webchat":
                found.append({"id": meta.id, "name": meta.name, "files": self._most_bytes(meta.name)})
        return found

    async def _run(self, job: dict) -> dict:
        result = {"id": job["id"], "ok": False}
        try:
            if job["kind"] == "robot":
                result["answer"] = await self._ask_robot(job)
            else:
                await self._send(job)
            result["ok"] = True
        except (Unconfirmed, asyncio.TimeoutError) as exc:
            result |= {"uncertain": True, "error": str(exc) or "等待 QQ 回应超时"}
        except Exception as exc:
            result["error"] = str(exc) or type(exc).__name__
            if "API返回None" in result["error"]:  # the words of AstrBot for its own code
                result["error"] = "没能传到 QQ：网络太慢，或者 QQ 没有回应"
        if not result["ok"]:
            what = "机器人的菜单没有改好" if job["kind"] == "robot" else f"消息没有发到 {job['umo']}"
            logger.warning(f"{what}：{result['error']}")
        return result

    async def _ask_robot(self, job: dict) -> dict:
        """Look at or change the menu in QQ, and nothing else; what is in it the program decides."""
        platform = self.context.get_platform_inst(job["robot"])
        if platform is None or platform.meta().name not in OFFICIAL:
            raise RuntimeError("AstrBot 里没有这个 QQ 官方机器人")
        if not MENU_ROUTES.fullmatch(job["route"]):
            raise RuntimeError("不支持的操作")
        body = {} if job.get("body") is None else {"json": job["body"]}
        if hasattr(platform.client, "http"):
            from botpy.http import Route  # comes with AstrBot, for the official robots

            answer = await platform.client.http.request(Route(job["method"], job["route"]), **body)
        else:  # with the library that AstrBot changes to after 4.30
            path, _, query = job["route"].partition("?")
            answer = await platform.client.request(job["method"], path, params=dict(parse_qsl(query)), **body)
        if isinstance(answer, str):
            answer = json.loads(answer or "{}")
        if not isinstance(answer, dict):
            # This also comes when the time was up, and must not be taken for an empty menu.
            if job["method"] != "DELETE":
                raise RuntimeError("QQ 没有回应，请再试一次")
            answer = {}
        return answer

    async def _wait_for_turn(self, umo: str):
        limits = {umo: MOST_IN_A_MINUTE, umo.partition(":")[0]: MOST_OF_A_ROBOT}
        while True:
            now = time.monotonic()
            self.sent = {name: recent for name, moments in self.sent.items() if (recent := [at for at in moments if now - at < 60])}
            full = [moments for name, most in limits.items() if len(moments := self.sent.get(name, [])) >= most]
            if not full:
                for name in limits:
                    self.sent.setdefault(name, []).append(now)
                return
            await asyncio.sleep(60 - (now - min(moments[0] for moments in full)))

    async def _send(self, job: dict):
        platform = self.context.get_platform_inst(job["umo"].split(":", 1)[0])
        if platform is None:
            raise RuntimeError("AstrBot 里没有这个机器人")
        if platform.meta().name in OFFICIAL:
            await self._wait_for_turn(job["umo"])
        if job["kind"] == "text":
            await self._deliver(platform, job, [Comp.Plain(job["text"])])
            return
        async with self._file(job) as path:
            await self._get_through(platform, job, path, partial(self._deliver, platform, job))

    @contextmanager
    def _patience(self, platform):
        """More time for a file than AstrBot allows, as long as there is one on its way."""
        client = getattr(platform, "client", None)
        http = getattr(client, "http", None) or getattr(client, "_http", None)
        usual = getattr(http, "timeout", None)
        others = self.patient.setdefault(id(http), [])
        if not others and not 0 < (getattr(usual, "total", usual) or 0) < UPLOAD_SECONDS:
            yield
            return
        others.append(others[0] if others else usual)
        http.timeout = aiohttp.ClientTimeout(total=UPLOAD_SECONDS) if hasattr(usual, "total") else UPLOAD_SECONDS
        try:
            yield
        finally:
            usual = others.pop()
            if not others:
                http.timeout = usual

    async def _get_through(self, platform, part: dict, path: str, send):
        """Send something that has a file.  A photo for which the line to QQ is too slow goes smaller, rather than not at all."""
        with self._patience(platform):
            size = os.path.getsize(path)
            if platform.meta().name not in OFFICIAL or part["kind"] != "photo" or size <= SMALL_PHOTO:
                await send(await self._media(platform, part, path))
                return
            most, until = self.narrow
            known = size >= most and time.monotonic() < until
            if not known:
                try:
                    await asyncio.wait_for(send(await self._media(platform, part, path)), PHOTO_SECONDS)
                    return
                except Unconfirmed:
                    raise
                except Exception as exc:
                    if not isinstance(exc, (asyncio.TimeoutError, OSError, aiohttp.ClientError)) and not ON_THE_WAY.search(str(exc)):
                        raise
                    logger.warning(f"{size // 1000} KB 的照片没能传到 QQ，缩小了再试：{str(exc) or type(exc).__name__}")
            with tempfile.TemporaryDirectory(prefix="sakamichimsg-", ignore_cleanup_errors=True) as folder:
                smaller = os.path.join(folder, "photo.jpg")
                await asyncio.to_thread(smaller_photo, path, smaller)
                words = part["text"] if known else f"{part['text']}\n{MADE_SMALLER}".strip()
                await send(await self._media(platform, part | {"text": words}, smaller))
            if not known:
                self.narrow = size * 3 // 4, time.monotonic() + SLOW_SECONDS  # one that is a little smaller would not get through either

    async def _media(self, platform, part: dict, path: str) -> list:
        chain = [Comp.Plain(part["text"])] if part["text"] else []
        if part["kind"] == "file":
            return [*chain, Comp.File(name=part.get("name") or os.path.basename(path), file=path)]
        if part["kind"] == "photo":
            return [*chain, Comp.Image.fromFileSystem(path)]
        if part["kind"] == "video":
            return [*chain, Comp.Video.fromFileSystem(path)]
        if platform.meta().name in OFFICIAL and not path.endswith(".wav"):
            # AstrBot would only log a failed conversion and send nothing.
            return [*chain, Comp.File(name=os.path.basename(path), file=path)]
        return [*chain, Comp.Record.fromFileSystem(path)]

    async def _deliver(self, platform, job: dict, components: list):
        chain = plain_text_only(MessageChain(chain=components))
        if platform.meta().name not in OFFICIAL:
            await self.context.send_message(job["umo"], chain)
            return
        # AstrBot keeps in memory which sessions are groups.  After a restart it
        # would silently drop messages to a group that has not spoken since.
        session = job["umo"].split(":", 2)[2]
        if ":GroupMessage:" in job["umo"]:
            session = session.rsplit("_", 1)[-1]
            platform.remember_session_scene(session, job["scene"] or "group")
        confirmed = getattr(platform, "_session_last_message_id", {})
        before = confirmed.pop(session, None)
        try:
            await self.context.send_message(job["umo"], chain)
            if session not in confirmed and hasattr(platform, "_session_last_message_id"):
                raise Unconfirmed("QQ 没有确认收到，请看一下会话里有没有这条消息")
        finally:
            if before:
                confirmed.setdefault(session, before)

    # -- commands ------------------------------------------------------------

    # With a slash of its own, in case QQ puts another one in front of the command, or a
    # Chinese keyboard writes another one that AstrBot does not know.
    @filter.command("46", alias={"/46", "／46", "、46", "坂道", "/坂道", "sakamichi"})
    async def command(self, event: AstrMessageEvent):
        """坂道消息：最新、今天、照片、博客、新闻、日程、搜索，加上名字和日期；发“/46 帮助”看全部"""
        words = event.message_str.split(maxsplit=1)
        async for result in self._answer(event, words[1] if len(words) > 1 else "帮助"):
            yield result

    @filter.custom_filter(TypedQuickly)
    async def typed_quickly(self, event: AstrMessageEvent):
        """同上，不打空格也可以：“/46最新”"""
        async for result in self._answer(event, QUICK.match(event.message_str)[1]):
            yield result

    async def _answer(self, event: AstrMessageEvent, text: str):
        platform = self.context.get_platform_inst(event.get_platform_id())
        try:
            parts = await self._parts(event, platform, text)
        except Exception as exc:
            yield plain_text_only(event.plain_result(f"没有成功：{exc}"))
            return
        event.should_call_llm(True)  # which means that it should not
        async for result in self._say(event, platform, parts):
            yield result
        # A blog that was not translated yet goes out at once, and what comes "then" is its translation.
        if then := next((part["text"] for part in parts if part["kind"] == "then"), ""):
            try:
                parts = await self._parts(event, platform, then)
            except Exception as exc:
                logger.warning(f"译文没有接着发出去：{str(exc) or type(exc).__name__}")
                return
            async for result in self._say(event, platform, parts):
                yield result
        if number := next((part["text"] for part in parts if part["kind"] == "wait"), ""):
            self._aside(self._bring(event, platform, number))

    async def _bring(self, event: AstrMessageEvent, platform, number: str) -> None:
        """A ZIP takes minutes to make: ask until it is there, and then answer with it."""
        begun, parts = time.monotonic(), [{"kind": "wait"}]
        try:
            while parts and parts[0]["kind"] == "wait":
                parts = await self._ask_for_pack(event, platform, f"打包 #{number}")
            if time.monotonic() - begun > REPLY_SECONDS:
                parts = [part | {"after": True} for part in parts]
            async for result in self._say(event, platform, parts):
                await event.send(result)
            await self._ask_for_pack(event, platform, f"打包 #{number} 收到")
        except Exception as exc:
            logger.warning(f"打包好的照片没能发出去：{str(exc) or type(exc).__name__}")
            await self._run({
                "id": 0, "umo": event.unified_msg_origin, "scene": getattr(platform, "_session_scene", {}).get(event.session_id, ""),
                "kind": "text", "text": f"打包没有成功：{str(exc) or type(exc).__name__}",
            })

    async def _ask_for_pack(self, event: AstrMessageEvent, platform, text: str) -> list[dict]:
        """Whoever makes it, the program or this plugin, has to be the one who is asked for it."""
        umo = event.unified_msg_origin
        if self.copy and self.copy.answers.packs.of(umo, text.split("#")[1][:16]):
            return await asyncio.to_thread(self.copy.answer, umo, text) or []
        for attempt in range(PACK_TRIES):
            try:
                return (await self._ask_program(event, platform, text))["parts"]
            except (aiohttp.ClientConnectionError, asyncio.TimeoutError, NotHere):
                if attempt < PACK_TRIES - 1:
                    await asyncio.sleep(RETRY_SECONDS)
        return [{"kind": "text", "text": "电脑上的程序断开了，这次没有打包完。再发一次试试。", "path": ""}]

    async def _ask_program(self, event: AstrMessageEvent, platform, text: str) -> dict:
        scenes = getattr(platform, "_session_scene", {})
        group = await event.get_group() if event.get_group_id() else None
        return await self._call(
            "command",
            {
                "umo": event.unified_msg_origin,
                "text": text,
                "platform": event.get_platform_name(),
                "scene": scenes.get(event.session_id, ""),
                "name": getattr(group, "group_name", "") or "",
                "follows": True,
                "files": self._most_bytes(event.get_platform_name()),
            },
        )

    async def _parts(self, event: AstrMessageEvent, platform, text: str) -> list[dict]:
        """What to send, from the program or from what is kept here."""
        try:
            answer = await self._ask_program(event, platform, text)
        except (aiohttp.ClientConnectionError, asyncio.TimeoutError, NotHere):
            answer = await self._from_copy(event.unified_msg_origin, text, self._most_bytes(event.get_platform_name()))
        return answer["parts"]

    async def _say(self, event: AstrMessageEvent, platform, parts: list[dict]):
        # What does not fit into the replies to one message, and is sent like something new.
        after = [part for part in parts if part.get("after")]
        unsent, words = 0, []  # QQ counts the answers, so what is to be said about them is one
        for part in parts:
            if part.get("after") or part["kind"] in {"then", "wait"}:
                continue
            if part["kind"] != "text":
                try:
                    # Not left to AstrBot, which would only log that it has not arrived.
                    async with self._file(part) as path:
                        await self._get_through(
                            platform, part, path, lambda chain: event.send(plain_text_only(event.chain_result(chain)))
                        )
                    continue
                except Exception as exc:
                    logger.warning(f"有照片、视频、语音或文件没能发出去：{str(exc) or type(exc).__name__}")
                    if part["kind"] == "file":
                        words.append(f"“{part.get('name') or 'ZIP'}”没能发出来：{why_not_sent(str(exc) or type(exc).__name__)[:200]}")
                        continue
                    unsent += 1
                    words += [part["text"]] if part["text"] else []
                    continue
            yield plain_text_only(event.plain_result(part["text"]))
        if unsent:
            words.append(f"有 {unsent} 张图或语音、视频没能发出来，把刚才的指令再发一次可以重试。")
        if words:
            yield plain_text_only(event.plain_result("\n\n".join(words)))
        scenes = getattr(platform, "_session_scene", {})
        chat = {"id": 0, "umo": event.unified_msg_origin, "scene": scenes.get(event.session_id, "")}
        for part in after:
            await asyncio.sleep(PAUSE_SECONDS)
            result = await self._run(part | chat)
            if not result["ok"] and not result.get("uncertain"):
                break  # the last reply has said what to do now

    async def _from_copy(self, umo: str, text: str, files: int = 0) -> dict:
        """What is known here while the program is away."""
        parts = None
        if self.copy:
            try:
                if self.copy.asks_for(umo, text):
                    await self.copy.reader.fresh(FEED_PATIENCE, TRANSLATION_PATIENCE)
                parts = await asyncio.to_thread(self.copy.answer, umo, text, files)
            except Exception as exc:
                logger.warning(f"没能用存下的内容回答：{type(exc).__name__}: {exc}")
        return {"parts": parts or [{"kind": "text", "text": "sakamichimsg 没有运行或没有联网，请先打开它。"}]}


def is_there(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except ImportError:
        return False


def plain_text_only(chain):
    """Member messages are no Markdown; # and * have to stay what they are."""
    if hasattr(chain, "use_markdown"):
        chain.use_markdown(False)
    return chain


async def convert_audio(source: str, target: str) -> bool:
    """QQ only plays voice messages of its own kind, which are made from this."""
    try:
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-i", source, "-ar", "24000", "-ac", "1", target,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        if await process.wait() == 0:
            return True
        logger.warning("ffmpeg 无法转换这条语音，改为以文件发送")
    except OSError:
        logger.warning("没有找到 ffmpeg，语音改为以文件发送")
    return False
