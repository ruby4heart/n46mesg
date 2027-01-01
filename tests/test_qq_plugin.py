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

from PIL import Image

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

    # -- photos on a slow line to QQ ----------------------------------------------

    def photo(self, name="1.jpg", size=(2400, 1800), **more):
        path = self.zip.with_name(name)
        picture = Image.effect_noise(size, 60).convert("RGB")
        picture.save(path, quality=92)
        self.assertGreater(path.stat().st_size, self.main.SMALL_PHOTO)
        return {"id": 1, "umo": UMO, "scene": "friend", "kind": "photo", "text": "", "path": str(path), "url": ""} | more

    def send_photos(self, *jobs, most=500_000, trouble=None):
        """What becomes of them if QQ takes nothing that is larger; "arrived" has the words, the edge and the size."""
        arrived, tried = [], []

        async def send_message(umo, chain):
            words = "".join(part.values[0] for part in chain.chain if part.kind == "Plain")
            path = next(part.values[0] for part in chain.chain if part.kind == "Image")
            size = Path(path).stat().st_size
            tried.append(size)
            if size > most:
                if trouble:
                    raise trouble
                await asyncio.sleep(60)
            with Image.open(path) as picture:
                arrived.append((words, max(picture.size), size))
            self.platform._session_last_message_id["U1"] = "confirmed"

        async def run():
            self.plugin.context.send_message = send_message
            return [await self.plugin._run(job) for job in jobs]

        with patch.object(self.main, "PHOTO_SECONDS", 0.1):
            return asyncio.run(asyncio.wait_for(run(), 20)), arrived, tried

    def test_a_photo_that_does_not_get_through_goes_smaller(self):
        with self.subTest("the line is too slow"):
            results, arrived, tried = self.send_photos(self.photo(), self.photo("2.jpg"), self.photo("3.jpg", text="井上和"))
            self.assertEqual([result["ok"] for result in results], [True] * 3)
            self.assertEqual([words for words, _, _ in arrived], [self.main.MADE_SMALLER, "", "井上和"])  # said once
            self.assertEqual({edge for _, edge, _ in arrived}, {1280})
            self.assertEqual(len(tried), 4)  # and the others are not tried as they are
        with self.subTest("after a while the line may be better"):
            self.plugin.narrow = self.plugin.narrow[0], 0.0
            _, arrived, _ = self.send_photos(self.photo(), most=1 << 30)
            self.assertEqual(arrived[0][:2], ("", 2400))

    def test_what_astrbot_says_when_the_time_is_up(self):
        for words in ("上传图片API返回None，触发重试", "QQ POST request failed"):
            self.plugin.narrow = (0, 0.0)
            results, arrived, _ = self.send_photos(self.photo(), trouble=RuntimeError(words))
            self.assertTrue(results[0]["ok"], words)
            self.assertEqual(arrived[0][1], 1280)

        results, _, tried = self.send_photos(self.photo(), most=0, trouble=RuntimeError("上传图片API返回None，触发重试"))
        self.assertEqual((results[0]["ok"], results[0].get("uncertain"), len(tried)), (False, None, 1))  # small at once
        self.assertEqual(results[0]["error"], "没能传到 QQ：网络太慢，或者 QQ 没有回应")

    def test_a_smaller_photo_is_no_help_if_qq_says_no(self):
        results, arrived, tried = self.send_photos(self.photo(), trouble=RuntimeError("主动消息失败, 无权限 40034105"))
        self.assertEqual((results[0]["ok"], results[0].get("uncertain"), arrived, len(tried)), (False, None, [], 1))
        self.assertIn("40034105", results[0]["error"])
        self.assertEqual(self.plugin.narrow, (0, 0.0))

    def test_a_silent_qq_is_not_asked_again_with_a_smaller_one(self):
        async def send_message(umo, chain):
            pass  # and nothing is confirmed

        self.plugin.context.send_message = send_message
        result = asyncio.run(self.plugin._run(self.photo()))
        self.assertTrue(result["uncertain"])

    def test_a_reply_also_goes_smaller(self):
        refused = []

        class Slow(Event):
            async def send(self, chain):
                part = chain.chain[-1]
                if part.kind == "Image" and Path(part.values[0]).stat().st_size > 500_000:
                    refused.append(part)
                    raise RuntimeError("上传图片API返回None，触发重试")
                await super().send(chain)

        async def run():
            event = Slow("", self.sent)
            async for result in self.plugin._say(event, self.platform, [self.photo()]):
                await event.send(result)

        asyncio.run(run())
        self.assertEqual((len(refused), self.sent[0]), (1, self.main.MADE_SMALLER))
        self.assertEqual(len(self.sent), 2)

    def test_a_file_gets_more_time_than_astrbot_allows(self):
        for usual, seconds in ((20, lambda value: value), (self.main.aiohttp.ClientTimeout(total=20), lambda value: value.total)):
            http = types.SimpleNamespace(timeout=usual)
            platform = types.SimpleNamespace(client=types.SimpleNamespace(**{"http" if usual == 20 else "_http": http}))
            first, second = self.plugin._patience(platform), self.plugin._patience(platform)
            first.__enter__()
            self.assertEqual(seconds(http.timeout), self.main.UPLOAD_SECONDS)
            second.__enter__()
            first.__exit__(None, None, None)
            self.assertEqual(seconds(http.timeout), self.main.UPLOAD_SECONDS)  # another one is still on its way
            second.__exit__(None, None, None)
            self.assertIs(http.timeout, usual)
        for usual in (300, None):
            http = types.SimpleNamespace(timeout=usual)
            with self.plugin._patience(types.SimpleNamespace(client=types.SimpleNamespace(http=http))):
                self.assertEqual(http.timeout, usual)
        with self.plugin._patience(self.platform):  # a robot of another kind has nothing of this
            pass

    def test_a_file_that_does_not_come_from_the_computer(self):
        async def fetch(*_):
            raise asyncio.TimeoutError

        self.plugin._fetch = fetch
        result = asyncio.run(self.plugin._run(self.photo() | {"path": "", "url": "/qq-file/1.jpg"}))
        self.assertEqual((result["ok"], result.get("uncertain")), (False, None))  # so it is sent again later

    def test_a_robot_does_not_speak_too_often_in_all_its_chats(self):
        waited = []

        async def sleep(seconds):
            waited.append(seconds)
            self.plugin.sent = {name: [at - 60 for at in moments] for name, moments in self.plugin.sent.items()}

        async def run():
            for number in range(self.main.MOST_OF_A_ROBOT):
                await self.plugin._wait_for_turn(f"qqbot:GroupMessage:G{number % 2}")
            self.assertEqual(waited, [])
            await self.plugin._wait_for_turn("another:GroupMessage:G1")
            self.assertEqual(waited, [])
            await self.plugin._wait_for_turn("qqbot:GroupMessage:G3")

        with patch.object(self.main.asyncio, "sleep", sleep):
            asyncio.run(run())
        self.assertEqual(len(waited), 1)
        self.assertTrue(0 < waited[0] <= 60)

    def test_an_article_that_may_not_be_complete(self):
        said = {"sure": None}
        photo = {name: value for name, value in self.photo().items() if name not in {"id", "umo", "scene"}}
        words = {"kind": "text", "text": "ブログ", "path": ""}
        reader = types.SimpleNamespace(
            look=lambda alone: None, translate=lambda: None, next_morning=lambda ready: None, next=lambda ready: (UMO, "friend", "blog-1"),
            mark=lambda *_, told: None, failed=self.fail,
        )
        self.plugin.copy = types.SimpleNamespace(
            reader=reader, kept=True, new_article=lambda article: [words, photo],
            what_is_missing=lambda article, *, sure: said.update(sure=sure) or "没有发全",
        )
        for outcome, expected in ({"ok": True}, None), ({"ok": False, "uncertain": True}, False), ({"ok": False}, True):
            said["sure"], sent = None, []

            async def run(job, sent=sent, outcome=outcome):
                sent.append(job["text"])
                return outcome if job["kind"] == "photo" else {"ok": True}

            with patch.object(self.plugin, "_run", run), patch.object(self.main, "night_end", lambda _: 0):
                asyncio.run(self.plugin._pass_on())
            self.assertIs(said["sure"], expected)
            self.assertEqual("没有发全" in sent, expected is not None)

    def test_the_menu_with_the_library_that_comes_next(self):
        asked = []

        async def request(method, path, **more):
            asked.append((method, path, more))
            return {"ok": 1}

        self.platform.client = types.SimpleNamespace(request=request)
        job = {"kind": "robot", "robot": "qqbot", "method": "GET", "route": "/v2/panels?limit=5", "id": -1, "umo": ""}
        self.assertEqual(asyncio.run(self.plugin._run(job))["answer"], {"ok": 1})
        asyncio.run(self.plugin._run(job | {"method": "POST", "route": "/v2/menu", "body": {"a": 1}}))
        self.assertEqual(asked, [("GET", "/v2/panels", {"params": {"limit": "5"}}), ("POST", "/v2/menu", {"params": {}, "json": {"a": 1}})])

    def test_what_a_robot_can_send(self):
        self.assertEqual(self.plugin._robots()[0]["files"], self.main.SMALL_FILE)
        with patch.object(self.main.importlib.util, "find_spec", lambda name: object()):
            self.assertEqual(self.plugin._robots()[0]["files"], self.main.MOST_BYTES)
        self.platform.name = "aiocqhttp"
        self.assertEqual(self.plugin._robots()[0]["files"], self.main.MOST_BYTES)


if __name__ == "__main__":
    unittest.main()
