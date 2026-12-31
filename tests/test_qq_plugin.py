"""The plugin itself, with the few parts of AstrBot that it uses."""

import asyncio
import importlib
import importlib.util
import io
import logging
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import qq_bot
import server

WITH_ASTRBOT = all(importlib.util.find_spec(name) for name in ("aiohttp", "cryptography"))
UMO = "qqbot:FriendMessage:U1"


class Chain:
    def __init__(self, chain=()):
        self.chain = list(chain)

    def use_markdown(self, wanted):
        self.markdown = wanted


def part_of_a_message(kind):
    class Part:
        def __init__(self, *values, **named):
            self.kind, self.values, self.named = kind, values, named

        @classmethod
        def fromFileSystem(cls, path):
            return cls(path)

    return Part


def fake_astrbot():
    def module(name, **values):
        made = types.ModuleType(name)
        made.__dict__.update(values)
        return made

    class Filter:
        class CustomFilter:
            pass

        @staticmethod
        def command(*names, **more):
            return lambda function: function

        custom_filter = command

    class Star:
        def __init__(self, context):
            self.context = context

    logger = logging.getLogger("astrbot-test")
    logger.addHandler(logging.NullHandler())
    logger.propagate = False
    components = module("astrbot.api.message_components", **{
        kind: part_of_a_message(kind) for kind in ("Plain", "Image", "Video", "Record", "File")
    })
    api = module("astrbot.api", logger=logger, AstrBotConfig=dict, message_components=components)
    return {
        "astrbot": module("astrbot", api=api), "astrbot.api": api, "astrbot.api.message_components": components,
        "astrbot.api.event": module("astrbot.api.event", AstrMessageEvent=object, MessageChain=lambda chain: Chain(chain), filter=Filter),
        "astrbot.api.star": module("astrbot.api.star", Context=object, Star=Star, StarTools=object),
    }


class Platform:
    def __init__(self, name="qq_official"):
        self.name = name
        self._session_last_message_id = {}

    def meta(self):
        return types.SimpleNamespace(id="qqbot", name=self.name)


class Event:
    """A command that somebody has sent in a private chat."""

    unified_msg_origin, session_id = UMO, "U1"

    def __init__(self, text, sent):
        self.message_str, self.sent, self.refuses = text, sent, None

    def get_platform_id(self):
        return "qqbot"

    def get_platform_name(self):
        return "qq_official"

    def get_group_id(self):
        return ""

    def should_call_llm(self, _):
        pass

    def plain_result(self, text):
        return Chain([types.SimpleNamespace(kind="Plain", values=(text,), named={})])

    def chain_result(self, chain):
        return Chain(chain)

    async def send(self, chain):
        for part in chain.chain:
            if part.kind == "File":
                if self.refuses:
                    raise self.refuses
                self.sent.append((part.named["name"], Path(part.named["file"]).read_bytes()))
            else:
                self.sent.append(part.values[0])


@unittest.skipUnless(WITH_ASTRBOT, "aiohttp and cryptography come with AstrBot")
class PluginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        place = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(place.cleanup)
        with zipfile.ZipFile(io.BytesIO(qq_bot.plugin_archive(server.RESOURCE_ROOT / "astrbot-plugin"))) as archive:
            archive.extractall(place.name)
        package = types.ModuleType("whole_plugin")
        package.__path__ = [str(Path(place.name) / qq_bot.PLUGIN_NAME)]
        with patch.dict(sys.modules, fake_astrbot() | {"whole_plugin": package}):
            cls.main = importlib.import_module("whole_plugin.main")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.zip = Path(folder.name) / "0123.zip"
        self.zip.write_bytes(b"zip")
        self.platform, self.sent, self.unasked = Platform(), [], []
        context = types.SimpleNamespace(
            platform_manager=types.SimpleNamespace(platform_insts=[self.platform]),
            get_platform_inst=lambda name: self.platform, send_message=self.send_message,
        )
        self.plugin = self.main.SakamichiMessage(context, {})
        self.calls, self.program = [], {}
        self.plugin._call = self.call
        for name in ("PAUSE_SECONDS", "RETRY_SECONDS"):
            quick = patch.object(self.main, name, 0)
            quick.start()
            self.addCleanup(quick.stop)

    async def send_message(self, umo, chain):
        event = Event("", self.unasked)
        await event.send(chain)
        self.platform._session_last_message_id["U1"] = "confirmed"

    async def call(self, action, body):
        self.calls.append((action, body))
        found = self.program[action]
        found = found.pop(0) if isinstance(found, list) else found(body)
        if isinstance(found, BaseException):
            raise found
        return found

    def file(self, **more):
        return {"kind": "file", "text": "", "path": str(self.zip), "name": "井上 和 博客照片 2026-12.zip", "url": "/qq-file/1.zip"} | more

    def say(self, text="打包 井上 12月", refuses=None):
        async def run():
            event = Event(text, self.sent)
            event.refuses = refuses
            async for result in self.plugin._answer(event, text):
                await event.send(result)
            while self.plugin.asked:
                await asyncio.gather(*self.plugin.asked)

        asyncio.run(run())
        return self.sent

    def test_it_comes_back_for_a_zip(self):
        wait = {"kind": "wait", "text": "ab" * 8, "path": ""}
        self.program["command"] = [
            {"parts": [{"kind": "text", "text": "正在打包", "path": ""}, wait]}, {"parts": [wait]}, OSError("gone for a moment"),
            {"parts": [{"kind": "text", "text": "打包好了", "path": ""}, self.file()]}, {"parts": []},
        ]
        with patch.object(self.main.aiohttp, "ClientConnectionError", OSError):
            self.assertEqual(self.say(), ["正在打包", "打包好了", ("井上 和 博客照片 2026-12.zip", b"zip")])
        self.assertEqual([body["text"] for _, body in self.calls], [
            "打包 井上 12月", f"打包 #{'ab' * 8}", f"打包 #{'ab' * 8}", f"打包 #{'ab' * 8}", f"打包 #{'ab' * 8} 收到",
        ])
        self.assertEqual({body["files"] for _, body in self.calls}, {self.main.SMALL_FILE})  # this AstrBot cannot do more

    def test_a_zip_that_qq_does_not_take(self):
        self.program["command"] = [
            {"parts": [{"kind": "text", "text": "正在打包", "path": ""}, {"kind": "wait", "text": "1", "path": ""}]},
            {"parts": [self.file()]}, {"parts": []},
        ]
        self.assertEqual(self.say(refuses=RuntimeError("quota 40093002")), [
            "正在打包", "“井上 和 博客照片 2026-12.zip”没能发出来：QQ 今天能发的文件额度已经用完，明天再发",
        ])

    def test_the_program_fails_or_is_gone(self):
        begin = {"parts": [{"kind": "text", "text": "正在打包", "path": ""}, {"kind": "wait", "text": "1", "path": ""}]}
        self.program["command"] = [begin, RuntimeError("程序出错了")]
        self.say()
        self.assertEqual(self.unasked, ["打包没有成功：程序出错了"])
        self.sent.clear()
        self.program["command"] = lambda body: begin if body["text"] == "打包" else self.main.NotHere("away")
        self.assertEqual(self.say("打包"), ["正在打包", "电脑上的程序断开了，这次没有打包完。再发一次试试。"])

    def test_after_an_hour_it_is_no_reply_any_more(self):
        self.program["command"] = [
            {"parts": [{"kind": "wait", "text": "1", "path": ""}]}, {"parts": [self.file()]}, {"parts": []},
        ]
        with patch.object(self.main, "REPLY_SECONDS", -1):
            self.assertEqual(self.say(), [])
        self.assertEqual(self.unasked, [("井上 和 博客照片 2026-12.zip", b"zip")])

    def test_messages_go_on_while_a_file_is_sent(self):
        async def run():
            hold, jobs = asyncio.Event(), [
                self.file(id=1, umo=UMO, scene="friend"), {"id": 2, "umo": UMO, "scene": "friend", "kind": "text", "text": "おはよう", "path": ""},
            ]
            send = self.send_message

            async def slowly(umo, chain):
                if chain.chain[0].kind == "File":
                    await hold.wait()
                await send(umo, chain)

            self.plugin.context.send_message = slowly
            asked, reported = [], []

            async def call(action, body):
                if action == "result":
                    reported.append(body)
                    return {}
                asked.append((body["got"], body["busy"]))
                if len(asked) == 4:
                    hold.set()
                await asyncio.sleep(0.01)
                return {"job": jobs.pop(0) if jobs else None}

            self.plugin._call = call
            work = asyncio.create_task(self.plugin._work())
            while len(reported) < 2 or len(asked) < 6:
                await asyncio.sleep(0.005)
            work.cancel()
            await asyncio.gather(work, return_exceptions=True)
            return asked, reported

        asked, reported = asyncio.run(asyncio.wait_for(run(), 10))
        self.assertEqual(asked[:3], [(None, []), (1, [1]), (2, [1])])
        self.assertEqual(asked[-1], (2, []))
        self.assertEqual([(result["id"], result["ok"]) for result in reported], [(2, True), (1, True)])
        self.assertEqual(self.unasked, ["おはよう", ("井上 和 博客照片 2026-12.zip", b"zip")])

    def test_what_a_robot_can_send(self):
        self.assertEqual(self.plugin._robots()[0]["files"], self.main.SMALL_FILE)
        with patch.object(self.main.importlib.util, "find_spec", lambda name: object()):
            self.assertEqual(self.plugin._robots()[0]["files"], self.main.MOST_BYTES)
        self.platform.name = "aiocqhttp"
        self.assertEqual(self.plugin._robots()[0]["files"], self.main.MOST_BYTES)


if __name__ == "__main__":
    unittest.main()
