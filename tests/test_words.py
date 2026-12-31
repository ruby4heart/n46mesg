"""Word lists that come from a server: read, looked through, changed there, and fetched."""

import copy
import gzip
import hashlib
import http.client
import json
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import server
import wording
from answering import lists, online
from answering.basics import DownloadError
from answering.glossary import Glossary, built_in
from answering.names import look, usual_glossary
from answering.people import in_chinese, member_of, people
from answering.translating import Wording
from gate import Gate
from wordserver import __main__ as serving
from wordserver.book import Book


ROOT = Path(__file__).resolve().parents[1]


def answer(version=3, **changes):
    glossary, members = lists.files()
    return copy.deepcopy({"format": 1, "version": version, "updated": "2026-12-31T00:00:00Z", "glossary": glossary, "people": members, "changes": changes})


class ListsCase(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lists.use, None)
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)


class ListsTests(ListsCase):
    def test_a_new_edition_for_other_lists(self):
        """Whoever changes glossary.json or people.json raises "edition", or a server with older ones would win."""
        glossary, members = lists.files()
        inside = json.dumps([{kind: rows for kind, rows in glossary.items() if kind != "edition"}, members], sort_keys=True)
        self.assertEqual((glossary["edition"], hashlib.sha256(inside.encode()).hexdigest()[:16]), (1, "2c824a954689efd6"))

    def test_what_a_server_says_is_used_at_once(self):
        self.assertEqual((built_in()["ファンサ"].zh, lists.now().version), ("饭撒", 0))
        lists.use(answer(
            words={"ファンサ": {"zh": "互动", "kind": "term", "note": ""}, "完売": None, "新番組": {"zh": "", "kind": "show"}},
            people={"新人花子": {"name": "新人 花子", "cn": "新人花子", "service": "nogizaka", "kana": "しんじん はなこ", "generation": 7, "nicknames": {"はなぴょん": True}},
                    "川﨑桜": {"cn": "川崎小樱", "nicknames": {"さくたん": False}, "called": {"樱花": ["yh"], "小小樱": False}, "graduated": True}},
            proper={"饭撒": "互动"},
        ))
        words = built_in()
        self.assertEqual((words["ファンサ"].zh, words["新番組"].kind, "完売" in words, "さくたん" in words, "小小樱" in words), ("互动", "show", False, False, False))
        self.assertEqual((words["樱花"].note, words["樱花"].who), ("yh", ("川﨑 桜",)))
        self.assertEqual((member_of("はなぴょん"), member_of("新人")), (["新人 花子"], ["新人 花子"]))
        self.assertEqual((people()["川﨑桜"]["cn"], people()["川﨑桜"]["graduated"]), ("川崎小樱", True))
        self.assertIn("小樱", " ".join(in_chinese("川﨑桜", "さくちゃん")))
        self.assertEqual(Wording().proper("爱豆的饭撒"), "偶像的互动")
        lists.use(None)
        self.assertEqual((built_in()["ファンサ"].zh, "完売" in built_in(), len(people()), member_of("はなぴょん")), ("饭撒", True, len(lists.files()[1]), []))
        self.assertEqual(Wording().proper("爱豆的饭撒"), "偶像的饭撒")

    def test_the_user_has_the_last_word(self):
        lists.use(answer(words={"ファンサ": {"zh": "互动", "kind": "term"}}, people={"川﨑桜": {"cn": "川崎小樱"}}))
        mine = Glossary([{"ja": "ファンサ", "zh": "回应", "kind": "term"}], ["完売"], {"川﨑桜": "樱"})
        self.assertEqual((mine.entries["ファンサ"].zh, "完売" in mine.entries, mine.names["川﨑桜"]), ("回应", False, "樱"))

    def test_whoever_has_the_newer_files(self):
        newer = answer(words={"完売": None})
        newer["glossary"]["edition"] += 1
        newer["glossary"]["term"][0][1] = "新的说法"
        first = newer["glossary"]["term"][0][0]
        lists.use(newer)
        self.assertEqual(built_in()[first].zh, "新的说法")
        newer["glossary"]["edition"] = 0  # of a server that nobody has updated
        lists.use(newer)
        self.assertNotEqual(built_in()[first].zh, "新的说法")
        self.assertNotIn("完売", built_in())  # but what its owner has changed is still wanted

    def test_nothing_strange_is_let_in(self):
        def with_word(ja, **word):
            return answer(words={ja: {"zh": "好", "kind": "term"} | word})

        shorter = answer()
        shorter["people"] = shorter["people"][:20]
        for number, wrong in enumerate((
            [], "<html>", {}, {"format": 1}, {"format": 1, "version": 1}, answer() | {"version": 0}, answer() | {"glossary": {"edition": 9}},
            answer() | {"people": [{"name": "一"}]}, shorter, with_word("a" * 61), with_word("词", zh="一\n二"), with_word("词", zh="\u202e反"), with_word("词", zh=5),
            with_word("词", zh=""), answer(words=["x"]), answer(people={"川﨑桜": {"service": "akb"}}), answer(people={"川﨑桜": {"name": "别人 名字"}}),
            answer(people={"川﨑桜": {"latin": "<b>"}}), answer(proper={"的": "地"}), answer(proper={"call": "打call"}), answer(proper={"完售": "售罄", "售罄": "完售"}),
            answer(words={str(number): None for number in range(lists.MOST_WORDS + 1)}),
        )):
            with self.subTest(number), self.assertRaises(lists.NotALists):
                lists.use(wrong)
        with self.assertRaisesRegex(lists.NotALists, "先更新软件"):
            lists.use(answer() | {"format": 2})
        lists.use(with_word("词", kind="later", zh=5))  # of a kind that is not known yet
        self.assertNotIn("词", built_in())
        lists.use(answer(people={"没有人": {"cn": "谁"}}))  # about somebody this program does not know
        self.assertNotIn("没有人", people())

    def test_an_emoji_of_several_parts_is_fine(self):
        lists.use(answer(words={"家族": {"zh": "👨‍👩‍👧", "kind": "term"}}))
        self.assertEqual(built_in()["家族"].zh, "👨‍👩‍👧")

    def test_what_is_remembered_follows(self):
        before = usual_glossary()
        self.assertIs(before, usual_glossary())
        lists.use(answer(words={"完売": None}, people={"新人花子": {"name": "新人 花子", "cn": "新人花子", "service": "nogizaka", "kana": "しんじん はなこ", "generation": 7}}))
        self.assertIsNot(before, usual_glossary())
        self.assertEqual((usual_glossary().hidden, "完売" in usual_glossary().entries), ((), False))
        self.assertNotIn("完売", look("完売しました").usual)


class BookTests(ListsCase):
    def setUp(self):
        super().setUp()
        self.book = Book(self.folder / "words.json")

    def do(self, do, **body):
        return self.book.change({"do": do, **body})

    def member(self, name):
        return next(row for row in self.book.listing()["members"] if row["key"] == name)

    def word(self, ja):
        return next((row for row in self.book.listing()["words"] if row["ja"] == ja), None)

    def test_words(self):
        self.assertEqual(self.book.now.version, 1)
        with self.assertRaisesRegex(DownloadError, "已经有“ファンサ”了，译成“饭撒”"):
            self.do("word", ja="ファンサ", zh="互动")
        self.do("word", old="ファンサ", ja="ファンサ", zh="互动", kind="term")
        self.do("word", ja=" 新しい  歌 ", zh="", kind="song")
        self.assertEqual((self.word("ファンサ")["zh"], self.word("ファンサ")["state"], self.word("新しい 歌")["state"]), ("互动", "changed", "new"))
        self.do("word", old="新しい 歌", ja="新しい曲", zh="新歌", kind="song")
        self.assertIsNone(self.word("新しい 歌"))
        self.do("word", ja="完売", remove=True)
        listing = self.do("word", ja="新しい曲", remove=True)
        self.assertEqual([item["key"] for item in listing["gone"]], ["完売"])
        self.assertEqual(self.book.state["changes"]["words"].keys(), {"ファンサ", "完売"})
        self.do("back", section="words", key="完売")
        self.do("word", old="ファンサ", ja="ファンサ", zh="饭撒", kind="term", note=self.book.words["ファンサ"]["note"])  # as it was
        self.assertEqual(self.book.state["changes"]["words"], {})
        self.assertEqual(self.book.now.version, 8)
        self.do("word", old="完売", ja="完売", **{name: self.word("完売")[name] for name in ("zh", "kind", "note")})
        self.assertEqual(self.book.now.version, 8)  # nothing has changed
        for wrong in ({"ja": ""}, {"ja": "x"}, {"ja": "x", "zh": "长" * 70}, {"ja": "x", "zh": "x", "kind": "nickname"}, {"ja": "没有", "remove": True}):
            with self.assertRaises(DownloadError):
                self.do("word", **wrong)
        self.assertEqual(self.book.now.version, 8)

    def test_members(self):
        self.do("member", member="川﨑 桜", cn="川崎小樱", graduated=True)
        self.do("call", member="川﨑 桜", word="樱花", letters="yinghua, YH")
        self.do("call", member="川﨑 桜", word="さくちゃん")
        self.do("call", member="川﨑 桜", word="小小樱", there=False)
        found = self.member("川﨑桜")
        self.assertEqual((found["cn"], found["graduated"], found["called"], "さくちゃん" in found["nicknames"], found["state"]), ("川崎小樱", True, ["樱花"], True, "changed"))
        self.assertEqual(self.book.now.people["川﨑桜"]["called"], {"樱花": ["yinghua", "yh"]})
        self.do("call", member="川﨑 桜", word="小小樱", letters="xiaoxiaoying,xxy")
        self.do("call", member="川﨑 桜", word="樱花", there=False)
        self.do("call", member="川﨑 桜", word="さくちゃん", there=False)
        self.do("member", member="川﨑 桜", cn="川崎樱", graduated=False)
        self.assertEqual(self.book.state["changes"]["people"], {})
        self.do("member", new=True, member="新人 花子", cn="新人花子", kana="しんじん はなこ", service="hinatazaka", generation=6, initials="xrhz")
        self.do("call", member="新人花子", word="花子")
        self.assertEqual((self.member("新人花子")["state"], self.member("新人花子")["called"]), ("new", ["花子"]))
        lists.use(json.loads(self.book.plain))
        self.assertEqual(member_of("xrhz"), ["新人 花子"])
        self.do("member", member="新人花子", remove=True)
        self.assertNotIn("新人花子", self.book.now.people)
        for wrong in ({"new": True, "member": "新人花子"}, {"new": True, "member": "新人 花子", "cn": "x"}, {"member": "川﨑 桜", "remove": True},
                      {"member": "没有", "cn": "x"}, {"member": "川﨑 桜", "latin": "桜"}, {"member": "川﨑 桜", "generation": -1}):
            with self.assertRaises(DownloadError):
                self.do("member", **wrong)

    def test_what_is_put_right(self):
        self.do("proper", wrong="花车", right="移动舞台车")
        self.do("proper", wrong="爱豆", remove=True)
        self.assertEqual({row["wrong"]: row["right"] for row in self.book.listing()["proper"]}, {"愛豆": "偶像", "花车": "移动舞台车"})
        for wrong in ({"wrong": "call", "right": "打call"}, {"wrong": "偶像", "right": "明星"}, {"wrong": "的", "right": "地"}, {"wrong": "愛豆", "right": "明星"}, {"wrong": "x", "right": ""}):
            with self.assertRaises(DownloadError):
                self.do("proper", **wrong)
        self.assertEqual([item["key"] for item in self.do("proper", old="花车", wrong="花車", right="移动舞台车")["gone"]], ["爱豆"])

    def test_going_back(self):
        self.do("word", old="ファンサ", ja="ファンサ", zh="互动", kind="term")
        self.do("word", old="ファンサ", ja="ファンサ", zh="回应", kind="term")
        self.do("word", ja="別の", zh="别的")
        self.do("undo", version=3)
        self.assertEqual((self.word("ファンサ")["zh"], self.word("別の")["zh"]), ("互动", "别的"))
        self.do("undo", version=5)  # the undoing itself
        self.assertEqual(self.word("ファンサ")["zh"], "回应")
        self.do("undo", version=4)
        self.assertIsNone(self.word("別の"))
        self.assertEqual([item["what"] for item in self.book.listing()["history"]][:3], ["撤销：加上 別の → 别的", "撤销：ファンサ：互动 → 回应", "撤销：ファンサ：互动 → 回应"])
        for version in (1, 99, None):
            with self.assertRaises(DownloadError):
                self.do("undo", version=version)

    def test_the_dictionary_of_the_program(self):
        file = {
            "own": [{"ja": "ファンサ", "zh": "互动", "kind": "term"}, {"ja": "別の", "zh": "", "kind": "term"}, {"ja": "樱花", "zh": "", "kind": "called", "who": ["川﨑 桜"]},
                    {"ja": "さくちゃん", "zh": "", "kind": "nickname", "who": ["川﨑 桜", "没有 的人"]}, "x"],
            "hidden": ["完売", "小小樱"], "names": {"川﨑桜": "川崎小樱"},
        }
        listing = self.do("import", file=file)
        self.assertEqual(listing["history"][0]["what"], "从软件的词典导入 6 条")
        found = self.member("川﨑桜")
        self.assertEqual((found["cn"], found["called"], "さくちゃん" in found["nicknames"], "さくたん" in found["nicknames"]), ("川崎小樱", ["樱花"], True, True))
        self.assertEqual((self.word("ファンサ")["zh"], self.word("完売"), self.word("別の")), ("互动", None, None))
        self.do("undo", version=2)
        self.assertEqual(self.book.state["changes"], {"words": {}, "people": {}, "proper": {}})
        for wrong in (None, {}, {"own": "x"}, {"own": []}):
            with self.assertRaises(DownloadError):
                self.do("import", file=wrong)

    def test_it_is_still_there_after_a_restart(self):
        self.do("word", ja="別の", zh="别的")
        etag, again = self.book.etag, Book(self.folder / "words.json")
        self.assertEqual((again.now.version, again.etag, again.listing()), (2, etag, self.book.listing()))
        state = json.loads((self.folder / "words.json").read_text("utf-8"))
        (self.folder / "words.json").write_text(json.dumps(state | {"files": "older"}), "utf-8")
        newer = Book(self.folder / "words.json")
        self.assertEqual((newer.now.version, newer._now_word("別の")["zh"]), (3, "别的"))
        (self.folder / "words.json").write_text("{", "utf-8")
        with self.assertRaises(ValueError):  # rather than to begin anew and forget everything
            Book(self.folder / "words.json")


class DoorCase(ListsCase):
    def setUp(self):
        super().setUp()
        self.book = Book(self.folder / "words.json")
        self.gate = Gate(self.folder / "door.json", cookie=serving.COOKIE)
        self.password = self.gate.set_password()
        self.public = self.open(serving.Visitor)
        self.own = self.open(serving.Owner, gate=self.gate)

    def open(self, handler, **more):
        door = serving.Door(("127.0.0.1", 0), handler, self.book, **more)
        threading.Thread(target=door.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(door.server_close)
        self.addCleanup(door.shutdown)
        return door

    def ask(self, door, method, path, body=None, context=None, **headers):
        port = door.server_address[1]
        line = http.client.HTTPSConnection("127.0.0.1", port, timeout=10, context=context) if context else http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        data = None if body is None else json.dumps(body).encode()
        if data is not None:
            headers = {"Content-Type": "application/json", "Origin": f"{'https' if context else 'http'}://127.0.0.1:{port}"} | {name.replace("_", "-"): value for name, value in headers.items()}
        else:
            headers = {name.replace("_", "-"): value for name, value in headers.items()}
        line.request(method, path, data, headers)
        found = line.getresponse()
        content = found.read()
        line.close()
        return found, gzip.decompress(content) if found.headers.get("Content-Encoding") == "gzip" else content


class ServerTests(DoorCase):
    def test_everybody_may_read(self):
        found, plain = self.ask(self.public, "GET", "/words.json")
        self.assertEqual((found.status, found.headers["Content-Encoding"], json.loads(plain)["version"]), (200, None, 1))
        found, packed = self.ask(self.public, "GET", "/words.json", Accept_Encoding="gzip")
        self.assertEqual((found.headers["Content-Encoding"], packed), ("gzip", plain))
        self.assertLess(int(found.headers["Content-Length"]), 60_000)
        again, nothing = self.ask(self.public, "GET", "/words.json", If_None_Match=found.headers["ETag"])
        self.assertEqual((again.status, nothing), (304, b""))
        listing = json.loads(self.ask(self.public, "GET", "/list.json")[1])
        self.assertFalse({"history", "gone", "asked"} & listing.keys())
        self.book.change({"do": "word", "ja": "別の", "zh": "别的"})
        self.assertEqual(self.ask(self.public, "GET", "/words.json", If_None_Match=found.headers["ETag"])[0].status, 200)
        listing = json.loads(self.ask(self.public, "GET", "/list.json")[1])
        self.assertEqual((listing["version"], [row for row in listing["words"] if row["ja"] == "別の"]), (2, [{"ja": "別の", "zh": "别的", "note": "", "kind": "term"}]))
        self.assertEqual(self.public.counter.one_more(0), 4)

    def test_but_not_change_anything(self):
        for path in ("/api/list", "/words.json/../door.json", "/door.json", "/page/index.html", "/../gate.py"):
            self.assertEqual(self.ask(self.public, "GET", path)[0].status, 404, path)
        self.assertEqual(self.ask(self.public, "POST", "/api/change", {"do": "word"})[0].status, 501)
        page = self.ask(self.public, "GET", "/")[1].decode()
        self.assertNotIn("<html data-owner", page)
        for name in ("/page.css", "/page.js", "/icon.svg"):
            self.assertEqual(self.ask(self.public, "HEAD", name)[1], b"")

    def test_the_owner_needs_the_password(self):
        self.assertIn(b"<html data-owner", self.ask(self.own, "GET", "/")[1])
        self.assertEqual(self.ask(self.own, "GET", "/api/list")[0].status, 401)
        self.assertEqual(self.ask(self.own, "POST", "/api/change", {"do": "word", "ja": "別の", "zh": "别的"})[0].status, 401)
        self.assertEqual(self.ask(self.own, "POST", "/api/enter", {"password": "wrong"})[0].status, 400)
        found, listing = self.ask(self.own, "POST", "/api/enter", {"password": self.password})
        cookie = found.headers["Set-Cookie"].partition(";")[0]
        self.assertTrue(cookie.startswith("sakamichiwords="))
        self.assertIn("history", json.loads(listing))
        found, listing = self.ask(self.own, "POST", "/api/change", {"do": "word", "ja": "別の", "zh": "别的"}, Cookie=cookie)
        self.assertEqual((found.status, json.loads(listing)["version"]), (200, 2))
        found, said = self.ask(self.own, "POST", "/api/change", {"do": "word", "ja": "別の", "zh": "别的"}, Cookie=cookie)
        self.assertEqual((found.status, json.loads(said)["error"]), (400, "已经有“別の”了，译成“别的”"))
        for strange in ({"Origin": "http://evil.example"}, {"Origin": ""}, {"Content-Type": "text/plain"}):
            self.assertEqual(self.ask(self.own, "POST", "/api/change", {"do": "x"}, Cookie=cookie, **strange)[0].status, 403)
        found, _ = self.ask(self.own, "POST", "/api/password", {"old": self.password, "password": "another-one"}, Cookie=cookie)
        fresh = found.headers["Set-Cookie"].partition(";")[0]
        self.assertEqual([self.ask(self.own, "GET", "/api/list", Cookie=value)[0].status for value in (cookie, fresh)], [401, 200])
        self.ask(self.own, "POST", "/api/leave", {}, Cookie=fresh)
        self.assertEqual(self.ask(self.own, "GET", "/api/list", Cookie=fresh)[0].status, 401)

    def test_too_many_at_once(self):
        for _ in range(serving.AT_ONCE):
            self.assertTrue(self.public.room.acquire(blocking=False))
        with self.assertRaises((OSError, http.client.HTTPException)):
            self.ask(self.public, "GET", "/")
        for _ in range(serving.AT_ONCE):
            self.public.room.release()
        self.assertEqual(self.ask(self.public, "GET", "/")[0].status, 200)

    @unittest.skipUnless(shutil.which("openssl") and os.name != "nt", "needs openssl")
    def test_the_way_of_the_owner_is_encrypted(self):
        path = self.folder / "state" / "certificate.pem"
        door = self.open(serving.Owner, gate=self.gate, context=serving.own_certificate(path))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual([item.name for item in path.parent.iterdir()], [path.name])
        mine = path.read_bytes()
        context = ssl.create_default_context(cafile=str(path))
        context.check_hostname = False
        found, _ = self.ask(door, "POST", "/api/enter", {"password": self.password}, context=context)
        self.assertEqual(found.status, 200)
        self.assertIn("; Secure", found.headers["Set-Cookie"])
        serving.own_certificate(path)
        self.assertEqual(path.read_bytes(), mine)


class OnlineTests(DoorCase):
    def setUp(self):
        super().setUp()
        self.told = []
        self.online = online.OnlineWords(self.folder / "online-words.json", f"127.0.0.1:{self.public.server_address[1]}", lambda: self.told.append(1))
        self.online.load()

    def test_what_is_typed_in(self):
        for typed, address in {
            "": "", " 1.2.3.4 ": "http://1.2.3.4:5248", "1.2.3.4:80": "http://1.2.3.4:80", "words.example.com/": "http://words.example.com:5248",
            "https://words.example.com": "https://words.example.com", "http://1.2.3.4:5248/words.json": "http://1.2.3.4:5248", "https://a.example/w/": "https://a.example/w",
            "词库.example": "http://xn--dxtr02h.example:5248", "https://a.example/词库": "https://a.example/%E8%AF%8D%E5%BA%93", "[::1]:80": "http://[::1]:80",
        }.items():
            self.assertEqual(online.where(typed), address)
        for wrong in ("ftp://a", "a b", "http://user:word@host", "http://host:port", "https://", "http://a..b", "a" * 80 + ".com"):
            with self.assertRaises(DownloadError):
                online.where(wrong)

    def test_whatever_a_server_says(self):
        """The last lists stay, there is a reason to read, and it goes on asking."""
        self.online.check()
        glossary, members = lists.files()
        good = {"format": 1, "version": 3, "updated": "", "glossary": glossary, "people": members, "changes": {}}
        whole = json.dumps(good).encode()
        for said in (b"[" * 200_000, whole[:-1] + b',"x":' + b'{"a":' * 100_000 + b"1" + b"}" * 100_001, b"\xff\xfe", b"null", whole.replace(b'"version": 3', b'"version": ' + b"9" * 4000),
                     json.dumps(good | {"updated": [1]}).encode(), json.dumps(good | {"updated": "\ud800"}).encode(), json.dumps(good | {"people": [{"name": 5}]}).encode()):
            with self.subTest(said[:40]), patch.object(online, "unpacked", return_value=said), self.assertRaises(DownloadError):
                self.online.known.pop("etag", None)
                self.online.check()
            self.assertTrue(self.online.status()["trouble"])
            self.assertEqual(lists.now().version, 1)
        with patch.object(online, "unpacked", return_value=json.dumps(good | {"other": "\ud800"}).encode()):  # nobody looks at that
            self.assertTrue(self.online.check())
        self.online.load()
        self.assertEqual(lists.now().version, 3)

    def test_nothing_ends_the_asking(self):
        asked = threading.Semaphore(0)
        with patch.object(online, "FIRST", 0), patch.object(online, "AFTER_TROUBLE", 0.01), patch("builtins.print"), \
                patch.object(self.online, "check", side_effect=lambda: asked.release() or 1 / 0):
            self.online.start()
            self.assertTrue(asked.acquire(timeout=5) and asked.acquire(timeout=5))
            self.online.stop()
            self.online.thread.join(5)

    def test_the_newest_ones_are_fetched(self):
        self.book.change({"do": "word", "ja": "別の", "zh": "别的"})
        self.assertTrue(self.online.check())
        self.assertEqual((built_in()["別の"].zh, lists.now().version), ("别的", 2))
        self.assertFalse(self.online.check())
        self.book.change({"do": "word", "ja": "別の", "remove": True})
        self.assertTrue(self.online.check())
        self.assertNotIn("別の", built_in())
        status = self.online.status()
        self.assertEqual((status["on"], status["version"], status["trouble"], status["members"]), (True, 3, "", len(people())))
        self.assertTrue(status["updated"] and status["checked"])

    def test_without_a_connection_the_last_ones_stay(self):
        self.book.change({"do": "word", "ja": "別の", "zh": "别的"})
        self.online.check()
        lists.use(None)
        self.public.shutdown()
        self.public.server_close()
        again = online.OnlineWords(self.online.path, self.online.usual)
        again.load()
        self.assertEqual(built_in()["別の"].zh, "别的")
        with self.assertRaisesRegex(DownloadError, "没有程序在运行"):
            again.check()
        self.assertEqual((again.status()["trouble"], built_in()["別の"].zh), ("那里没有程序在运行，请检查地址和端口", "别的"))

    def test_it_can_be_switched_off(self):
        self.book.change({"do": "word", "ja": "別の", "zh": "别的"})
        self.online.check()
        self.online.choose(on=False)
        self.assertNotIn("別の", built_in())
        self.assertFalse(self.online.check())
        self.online.choose(on=True)
        self.assertIn("別の", built_in())
        self.assertGreaterEqual(len(self.told), 4)

    def test_another_server(self):
        self.online.check()
        other = Book(self.folder / "other.json")
        other.change({"do": "word", "ja": "別の", "zh": "那边的"})
        door = serving.Door(("127.0.0.1", 0), serving.Visitor, other)
        threading.Thread(target=door.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(door.server_close)
        self.addCleanup(door.shutdown)
        self.online.choose(address=f"127.0.0.1:{door.server_address[1]}")
        self.assertTrue(self.online.check())
        self.assertEqual((built_in()["別の"].zh, self.online.status()["own"]), ("那边的", True))
        self.online.choose(address="")
        self.assertEqual((self.online.address, self.online.status()["own"]), (self.online.usual, False))

    def test_nobody_has_said_where(self):
        nowhere = online.OnlineWords(self.folder / "nowhere.json", "")
        nowhere.load()
        self.assertFalse(nowhere.check())
        self.assertEqual((nowhere.status()["address"], nowhere.status()["version"]), ("", 0))

    def test_what_is_no_word_server(self):
        said = {}

        class Strange(serving.Visitor):
            def do_GET(self):
                self._send(said["status"], said["data"], "text/html", packed=said.get("packed", False))

        door = self.open(Strange)
        self.online.check()
        self.online.choose(address=f"127.0.0.1:{door.server_address[1]}")
        for answer_, words in (
            ((200, b"<html>"), "不是词库服务器"), ((200, b"[]"), "不是词库服务器"), ((404, b""), "不是词库服务器"), ((502, b""), "出了问题（502）"),
            ((200, gzip.compress(b" " * 9_000_000), True), "超过大小限制"), ((200, b"\x1f\x8bxx", True), "不完整"),
            ((200, json.dumps(answer(proper={"的": "地"})).encode()), "只有一个字"),
        ):
            said.update(status=answer_[0], data=answer_[1], packed=len(answer_) > 2)
            with self.assertRaisesRegex(DownloadError, words):
                self.online.check()
        self.assertEqual(lists.now().version, 1)  # still those of before
        self.assertIn("只有一个字", self.online.status()["trouble"])

    def test_a_broken_file_is_no_trouble(self):
        self.online.check()
        self.online.path.write_text(json.dumps({"answer": {"format": 1}, "etag": '"x"'}), "utf-8")
        self.online.load()
        self.assertEqual(lists.now().version, 0)
        self.assertTrue(self.online.check())

    def test_by_itself(self):
        done = threading.Event()
        with patch.object(online, "FIRST", 0.01), patch.object(self.online, "changed", done.set):
            self.online.start()
            self.assertTrue(done.wait(5))
        self.online.stop()
        before = self.online.thread
        self.online.start()  # at once, while the other one is still on its way out
        before.join(5)
        self.assertTrue(self.online.thread.is_alive())
        self.online.stop()
        self.online.thread.join(5)
        self.assertFalse(self.online.thread.is_alive())
        self.assertEqual(lists.now().version, 1)


class ProgramTests(DoorCase):
    """The settings of the program."""

    def setUp(self):
        super().setUp()
        self.online = online.OnlineWords(self.folder / "state" / "online-words.json", "")
        for place, name, value in ((wording, "ONLINE", self.online), (wording, "BOOK", wording.WordBook(self.folder / "state" / "dictionary.json"))):
            change = patch.object(place, name, value)
            change.start()
            self.addCleanup(change.stop)
        self.online.load()
        self.program = server.LocalHttpServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.program.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self.program.server_close)
        self.addCleanup(self.program.shutdown)

    def set(self, **body):
        found, said = self.ask(self.program, "POST", "/api/wording/online", body)
        return found.status, json.loads(said)

    def test_the_address_is_enough(self):
        self.assertEqual(json.loads(self.ask(self.program, "GET", "/api/wording")[1])["online"]["address"], "")
        self.book.change({"do": "word", "ja": "別の", "zh": "别的"})
        address = f"127.0.0.1:{self.public.server_address[1]}"
        status, said = self.set(address=address, on=True)
        self.assertEqual((status, said["fresh"], said["online"]["version"], said["online"]["trouble"]), (200, True, 2, ""))
        self.assertIn({"ja": "別の", "zh": "别的"}, [{name: entry[name] for name in ("ja", "zh")} for entry in said["entries"]])
        self.assertFalse(self.set()[1]["fresh"])
        self.assertEqual(server.qq_word_server(), {"on": True, "address": ""})  # nobody else can reach that one
        status, said = self.set(address="127.0.0.1:9")
        self.assertEqual((status, said["online"]["version"], said["online"]["trouble"]), (200, 2, "那里没有程序在运行，请检查地址和端口"))
        self.assertEqual(self.set(address="a b")[0], 400)
        with patch.object(self.online, "check", return_value=False):
            self.assertEqual(self.set(address="https://words.example.com")[0], 200)
        self.assertEqual(server.qq_word_server(), {"on": True, "address": "https://words.example.com"})
        self.assertEqual(self.set(on=False)[1]["online"]["version"], 0)

    def test_the_words_of_the_user_stay(self):
        wording.BOOK.change({"ja": "ファンサ", "zh": "回应"})
        self.book.change({"do": "word", "old": "ファンサ", "ja": "ファンサ", "zh": "互动", "kind": "term"})
        said = self.set(address=f"127.0.0.1:{self.public.server_address[1]}")[1]
        entry = next(entry for entry in said["entries"] if entry["ja"] == "ファンサ")
        self.assertEqual((entry["zh"], entry["changed"]), ("回应", True))
        wording.BOOK.change({"ja": "ファンサ", "restore": True})
        self.assertEqual(wording.BOOK.glossary().entries["ファンサ"].zh, "互动")


class ScriptTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("bash") and os.name != "nt", "needs bash")
    def test_the_script_can_be_read(self):
        path = ROOT / "wordserver" / "manage.sh"
        self.assertNotIn(b"\r", path.read_bytes())
        self.assertEqual(subprocess.run(["bash", "-n", path], capture_output=True).returncode, 0)
        self.assertTrue(os.access(path, os.X_OK))

    def test_the_port_is_the_same_everywhere(self):
        self.assertEqual(serving.PORT, online.PORT)
        self.assertIn(f"PORT={online.PORT}\n", (ROOT / "wordserver" / "manage.sh").read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
