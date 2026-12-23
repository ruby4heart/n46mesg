"""Sends what the program sakamichimsg receives to QQ, and passes on commands.

Everything is decided by the program.  This plugin asks it for the next thing to
send, sends it and reports the outcome.
"""

import asyncio
import os
import tempfile
from contextlib import asynccontextmanager

import aiohttp

import astrbot.api.message_components as Comp
from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.star import Context, Star

VERSION = "1.0.0"
OFFICIAL = {"qq_official", "qq_official_webhook"}
WAIT_SECONDS = 25
RETRY_SECONDS = 15
PAUSE_SECONDS = 1.5  # between two messages, so that QQ does not see a flood
# The program only answers requests addressed to this computer.
HEADERS = {"Host": "127.0.0.1"}


class Unconfirmed(Exception):
    """QQ may or may not have received the message."""


class SakamichiMessage(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self.session: aiohttp.ClientSession | None = None
        self.task: asyncio.Task | None = None

    async def initialize(self):
        self.session = aiohttp.ClientSession(headers=HEADERS)
        self.task = asyncio.create_task(self._work())

    async def terminate(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        if self.session:
            await self.session.close()

    # -- talking to the program ----------------------------------------------

    def _url(self, path: str) -> str:
        return str(self.config.get("address") or "http://127.0.0.1:5173").rstrip("/") + path

    async def _call(self, action: str, body: dict) -> dict:
        timeout = aiohttp.ClientTimeout(total=WAIT_SECONDS + 20)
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
                with open(path, "wb") as target:
                    async with self.session.get(self._url(part["url"])) as response:
                        response.raise_for_status()
                        async for chunk in response.content.iter_chunked(1 << 16):
                            target.write(chunk)
            if part["kind"] == "audio":
                wave = os.path.join(folder, "voice.wav")
                path = wave if await convert_audio(path, wave) else path
            yield path

    # -- sending -------------------------------------------------------------

    async def _work(self):
        reachable = True
        while True:
            try:
                robots = self._robots()
                answer = await self._call(
                    "next",
                    {
                        # Soon after the start some may still be signing in.
                        "wait": WAIT_SECONDS if robots else 3,
                        "plugin": {"version": VERSION, "robots": robots},
                    },
                )
                reachable = True
                if answer.get("job"):
                    await self._call("result", await self._run(answer["job"]))
                    await asyncio.sleep(PAUSE_SECONDS)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if reachable:
                    logger.warning(f"连不上 sakamichimsg，会一直重试：{exc}")
                reachable = False
                await asyncio.sleep(RETRY_SECONDS)

    def _robots(self) -> list[dict]:
        """Every robot that could send something now."""
        found = []
        for platform in self.context.platform_manager.platform_insts:
            meta = platform.meta()
            http = getattr(getattr(platform, "client", None), "http", None)
            signed_in = meta.name not in OFFICIAL or getattr(http, "_token", True)
            if signed_in and meta.name != "webchat":
                found.append({"id": meta.id, "name": meta.name})
        return found

    async def _run(self, job: dict) -> dict:
        result = {"id": job["id"], "ok": False}
        try:
            await self._send(job)
            result["ok"] = True
        except (Unconfirmed, asyncio.TimeoutError) as exc:
            result |= {"uncertain": True, "error": str(exc) or "等待 QQ 回应超时"}
        except Exception as exc:
            result["error"] = str(exc) or type(exc).__name__
        if not result["ok"]:
            logger.warning(f"消息没有发到 {job['umo']}：{result['error']}")
        return result

    async def _send(self, job: dict):
        platform = self.context.get_platform_inst(job["umo"].split(":", 1)[0])
        if platform is None:
            raise RuntimeError("AstrBot 里没有这个机器人")
        if job["kind"] == "text":
            await self._deliver(platform, job, [Comp.Plain(job["text"])])
            return
        async with self._file(job) as path:
            await self._deliver(platform, job, await self._media(platform, job, path))

    async def _media(self, platform, part: dict, path: str) -> list:
        chain = [Comp.Plain(part["text"])] if part["text"] else []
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

    @filter.command("坂道", alias={"sakamichi"})
    async def command(self, event: AstrMessageEvent):
        """坂道消息：最新 [名字]、博客 [名字]、新闻 [名字]、日程、状态、订阅、帮助"""
        words = event.message_str.split(maxsplit=1)
        platform = self.context.get_platform_inst(event.get_platform_id())
        scenes = getattr(platform, "_session_scene", {})
        group = await event.get_group() if event.get_group_id() else None
        try:
            answer = await self._call(
                "command",
                {
                    "umo": event.unified_msg_origin,
                    "text": words[1] if len(words) > 1 else "帮助",
                    "platform": event.get_platform_name(),
                    "scene": scenes.get(event.session_id, ""),
                    "name": getattr(group, "group_name", "") or "",
                },
            )
        except (aiohttp.ClientConnectionError, asyncio.TimeoutError):
            yield plain_text_only(event.plain_result("电脑上的 sakamichimsg 没有运行，请先打开它。"))
            return
        except Exception as exc:
            yield plain_text_only(event.plain_result(f"没有成功：{exc}"))
            return
        for part in answer["parts"]:
            if part["kind"] == "text":
                yield plain_text_only(event.plain_result(part["text"]))
                continue
            async with self._file(part) as path:
                yield plain_text_only(event.chain_result(await self._media(platform, part, path)))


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
