"""The menu below a chat with the robot and its panel of commands, as QQ allows them."""

import json
import sys
import threading
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import qq_menu
import server
from nogizaka_downloader import DownloadError
from answering.words import understand

sys.path.insert(0, str(Path(__file__).parent))
from test_qq_bot import GROUP, PLUGIN, ServiceCase

FEW = {"乃木坂46": ["佐倉 ひより"], "日向坂46": ["月島 あおい"]}
MANY = {"乃木坂46": [f"成员{number}" for number in range(7)], "日向坂46": ["月島 あおい"]}
FOREIGN = {"type": "link", "name": "官网", "link": "https://example.com", "sub_menu_items": [], "send_message": "", "switch": None}


class FakeQq:
    """The rules of the official documentation."""

    def __init__(self, *items):
        self.menu, self.version = list(items), 1 if items else 0
        self.panels, self.asked, self.numbers = {}, [], 0

    def __call__(self, method, route, body=None):
        self.asked.append((method, route.partition("?")[0]))
        body = json.loads(json.dumps(body))
        if route == "/v2/menu":
            if method == "PUT":
                self.check_menu(body["menu"]["items"])
                self.menu, self.version = body["menu"]["items"], self.version + 1
                return {"version": self.version}
            # Empty fields come back as well.
            filled = [{"link": "", "sub_menu_items": [], "send_message": "", "switch": None} | item for item in self.menu]
            return {"version": self.version, "menu": {"items": filled} if self.version else None}
        if route.startswith("/v2/panels?"):
            scope = route.partition("scope=")[2].partition("&")[0]
            records = [record for record in self.panels.values() if record["scope"] == scope]
            for record in records:
                record["panel"]["items"] = [{"only_admin": False, "link": ""} | item for item in record["panel"]["items"]]
            return {"records": records, "next_cursor": "", "is_end": True}
        if method == "POST":
            assert body["scope"] in {"c2c", "group"} and body["target_type"] == "all"
            self.check_panel(body["panel"])
            self.numbers += 1
            self.panels[f"p_{self.numbers}"] = {"panel_id": f"p_{self.numbers}", **body}
            return {"panel_id": f"p_{self.numbers}"}
        panel_id = route.rpartition("/")[2]
        if method == "PUT":
            self.check_panel(body["panel"])
            self.panels[panel_id]["panel"] = body["panel"]
            return {"version": 2}
        del self.panels[panel_id]
        return {}

    @staticmethod
    def check_menu(items):
        assert len(items) <= 10, "40030013"
        for item in items:
            assert item["name"] and qq_menu.width(item["name"]) <= 10, item
            assert item["type"] in {"switch", "send_message", "link", "menu"}, "40030014"
            assert "link" not in item or item["link"].startswith("https://"), "40030008"
            assert "sub_menu_items" not in item or 1 <= len(item["sub_menu_items"]) <= 5, "40030013"
            for below in item.get("sub_menu_items", []):
                assert below["name"] and qq_menu.width(below["name"]) <= 14, below
                assert below["type"] in {"send_message", "link"}, "40030014"

    @staticmethod
    def check_panel(panel):
        assert 1 <= len(panel["items"]) <= 20, "40030013"
        for item in panel["items"]:
            assert item["type"] == "command" and qq_menu.width(item["name"]) <= 14, item
            assert qq_menu.width(item["desc"]) <= 30, item

    def names(self):
        return [item["name"] for item in self.menu]


class MenuTests(unittest.TestCase):
    def written(self, wanted):
        """Every text that a button writes."""
        for item in wanted:
            yield from (below["send_message"] for below in item.get("sub_menu_items", [item]))

    def test_every_button_writes_a_command_that_is_understood(self):
        texts = [*self.written(qq_menu.buttons(FEW)), *(item["name"] for item in qq_menu.commands())]
        self.assertGreater(len(texts), 40)
        for text in texts:
            with self.subTest(text):
                self.assertTrue(text.startswith("/46 "))
                command = text.removeprefix("/46 ").strip()
                if command in {"订阅", "只看", "搜索"}:  # two are for the program, the last needs a word
                    continue
                wish = understand(command, date(2026, 12, 25))
                self.assertTrue(wish.what)
                self.assertIn(wish.name, {"", "佐倉ひより", "月島あおい"})
        self.assertEqual(understand("搜索圣诞 山下", date(2026, 12, 25)).needle, "圣诞")

    def test_members_get_buttons_of_their_own(self):
        self.assertEqual([item["name"] for item in qq_menu.buttons(FEW)], [
            "消息", "成员", "博客", "照片语音", "新闻日程", "接着看", "帮助",
        ])
        below = qq_menu.buttons(FEW)[1]["sub_menu_items"]
        self.assertEqual([(item["name"], item["send_message"]) for item in below], [
            ("佐倉ひより", "/46 最新 佐倉ひより 5"), ("月島あおい", "/46 最新 月島あおい 5"),
        ])
        nogizaka, hinatazaka = qq_menu.buttons(MANY)[1:3]
        self.assertEqual((nogizaka["name"], hinatazaka["name"]), ("乃木坂", "日向坂"))
        self.assertEqual([item["name"] for item in nogizaka["sub_menu_items"]], ["成员0", "成员1", "成员2", "成员3", "全部成员"])
        self.assertEqual(len(qq_menu.buttons({"乃木坂46": [], "日向坂46": []})), 6)
        longest = qq_menu.buttons({"乃木坂46": ["とても長い名前のメンバー"]})[1]["sub_menu_items"][0]
        self.assertEqual((longest["name"], longest["send_message"]), ("とても長い名前", "/46 最新 とても長い名前のメンバー 5"))

    def test_put_up_twice_and_taken_down_again(self):
        for members in (FEW, MANY):
            qq = FakeQq()
            self.assertEqual(qq_menu.put_up(qq, qq_menu.buttons(members)), 0)
            self.assertEqual(sorted(record["scope"] for record in qq.panels.values()), ["c2c", "group"])
            qq.asked.clear()
            qq_menu.put_up(qq, qq_menu.buttons(members))
            self.assertEqual({method for method, _ in qq.asked}, {"GET"})  # nothing has changed
            qq_menu.take_down(qq)
            self.assertEqual((qq.menu, qq.panels), ([], {}))

    def test_what_others_have_put_there_stays(self):
        mine = {"type": "menu", "name": "我的", "sub_menu_items": [{"type": "send_message", "name": "天气", "send_message": "/天气"}]}
        qq = FakeQq(FOREIGN, mine)
        qq("POST", "/v2/panels", {"scope": "group", "target_type": "all", "panel": {"remark": "x", "items": [
            {"type": "command", "name": "天气", "desc": "天气"}]}})
        self.assertEqual(qq_menu.put_up(qq, qq_menu.buttons(FEW)), 2)
        self.assertEqual(qq.names()[:3], ["官网", "我的", "消息"])
        self.assertEqual(qq.menu[1], mine)
        qq.menu.append(qq.menu.pop(0))  # somebody else has moved a button behind ours
        qq_menu.put_up(qq, qq_menu.buttons(MANY))
        self.assertEqual((qq.names()[0], qq.names()[-1]), ("我的", "官网"))
        self.assertEqual(qq_menu.take_down(qq), 2)
        self.assertEqual(qq.names(), ["我的", "官网"])
        self.assertEqual([record["panel"]["remark"] for record in qq.panels.values()], ["x"])

    def test_no_room_leaves_everything_as_it_is(self):
        qq = FakeQq(*[FOREIGN] * 5)
        with self.assertRaisesRegex(DownloadError, "另外 5 个按钮"):
            qq_menu.put_up(qq, qq_menu.buttons(FEW))
        self.assertEqual({method for method, _ in qq.asked}, {"GET"})

    def test_a_panel_that_fails_is_told_apart(self):
        qq = FakeQq()

        def ask(method, route, body=None):
            if method == "POST":
                raise DownloadError("内容存在安全风险")
            return qq(method, route, body)

        with self.assertRaisesRegex(DownloadError, "私聊的菜单已经放好.*安全风险"):
            qq_menu.put_up(ask, qq_menu.buttons(FEW))


class MenuServiceTests(ServiceCase):
    """From the settings page to QQ and back, with a plugin that passes it on."""

    def setUp(self):
        super().setUp()
        self.qq = FakeQq()
        self.command("订阅")
        self.request("POST", "/api/qq", {"umo": GROUP, "action": "on"})

    def plugin(self, version="1.2.0", trouble=""):
        """Works until the test is over."""
        gone = threading.Event()
        plugin = {"version": version, "robots": [{"id": GROUP.partition(":")[0], "name": "qq_official"}]}

        def work():
            while not gone.is_set():
                job = self.request("POST", "/api/qq/plugin/next", {"wait": 0.3, "plugin": plugin})["job"]
                if not job:
                    continue
                self.assertEqual((job["kind"], job["robot"]), ("robot", plugin["robots"][0]["id"]))
                result = {"id": job["id"], "ok": not trouble, "error": trouble}
                if not trouble:
                    result["answer"] = self.qq(job["method"], job["route"], job["body"])
                self.request("POST", "/api/qq/plugin/result", result)

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(gone.set)
        while not server.QQ_BOT.waiting:
            gone.wait(0.01)

    def test_put_up_and_taken_down_from_the_settings(self):
        self.assertEqual(self.request("GET", "/api/qq")["menu"], {"state": ""})  # no robot yet
        self.plugin()
        self.assertEqual(self.request("GET", "/api/qq")["menu"]["state"], "none")
        done = self.request("POST", "/api/qq", {"menu": True})
        self.assertEqual((done["menu"]["state"], done["others"]), ("set", 0))
        self.assertEqual(self.qq.names()[:2], ["消息", "成员"])
        self.assertEqual(self.qq.menu[1]["sub_menu_items"][0]["name"], "山下美月")
        with patch.object(server, "qq_menu_members", lambda: MANY):
            self.assertEqual(self.request("GET", "/api/qq")["menu"]["state"], "old")
        self.assertEqual(self.request("POST", "/api/qq", {"menu": False})["menu"]["state"], "none")
        self.assertEqual((self.qq.menu, self.qq.panels), ([], {}))

    def test_an_old_plugin_is_asked_nothing(self):
        self.plugin("1.1.1")
        self.assertTrue(self.request("GET", "/api/qq")["menu"]["outdated_plugin"])
        self.assertIn("重新保存", self.request("POST", "/api/qq", {"menu": True}, status=400)["error"])

    def test_what_qq_says_reaches_the_page(self):
        self.plugin(trouble="内容存在安全风险，请修改后重试")
        self.assertIn("安全风险", self.request("POST", "/api/qq", {"menu": True}, status=400)["error"])
        self.assertEqual(self.request("GET", "/api/qq")["menu"]["state"], "none")

    def test_a_question_that_did_not_arrive_is_asked_again(self):
        bot, answers = server.QQ_BOT, []
        robot = PLUGIN | {"version": "1.2.0", "robots": [{"id": "qq", "name": "qq_official"}]}
        thread = threading.Thread(target=lambda: answers.append(bot.ask_robot("qq", "GET", "/v2/menu")))
        thread.start()
        job = bot.next_job(5, robot)
        bot.give_back(job["id"])
        self.assertEqual(bot.next_job(5, robot), job)
        bot.answered(job["id"], {"ok": True, "answer": {"version": 3}})
        thread.join(5)
        self.assertEqual((answers, bot.errands), ([{"version": 3}], {}))
        with patch("qq_bot.ROBOT_SECONDS", 0.05), self.assertRaisesRegex(DownloadError, "没有回应"):
            bot.ask_robot("qq", "GET", "/v2/menu")

    def test_the_model_of_the_plugin_is_asked(self):
        """The key was filled in there, and it stays there."""
        bot, answers = server.QQ_BOT, []
        plugin = PLUGIN | {"version": "2.0.0", "robots": [], "model": True}
        self.assertFalse(bot.has_model)
        self.assertIsNone(bot.next_job(0, plugin))
        self.assertTrue(bot.has_model and self.request("GET", "/api/qq")["model"])
        thread = threading.Thread(target=lambda: answers.append(bot.ask_model("rules", "text")))
        thread.start()
        job = bot.next_job(5, plugin)
        self.assertEqual((job["kind"], job["system"], job["user"]), ("model", "rules", "text"))
        bot.answered(job["id"], {"ok": True, "answer": {"text": "译文"}})
        thread.join(5)
        self.assertEqual(answers, ["译文"])
        with patch("qq_bot.MODEL_SECONDS", 5):
            thread = threading.Thread(target=lambda: self.assertRaisesRegex(DownloadError, "402", bot.ask_model, "rules", "text"))
            thread.start()
            bot.answered(bot.next_job(5, plugin)["id"], {"ok": False, "error": "HTTP 402"})
            thread.join(5)
        self.assertEqual(bot.errands, {})
        self.assertIsNone(bot.next_job(0, plugin | {"model": False}))
        self.assertFalse(bot.has_model)


if __name__ == "__main__":
    unittest.main()
