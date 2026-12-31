import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import wording
from answering.glossary import KINDS, Glossary, built_in
from answering.names import look
from answering.people import CALLED, FAMILIAR, WRITTEN, in_chinese, member_of, people, plain_word
from answering.translating import Wording, glossary_of
from blog_rss import BlogTranslationSettings, BlogTranslator
from nogizaka_downloader import DownloadError
from watcher import TranslationClient, TranslationSettings


class WordingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "state" / "dictionary.json"
        self.path.parent.mkdir()
        self.book = wording.WordBook(self.path)
        book = patch.object(wording, "BOOK", self.book)
        book.start()
        self.addCleanup(book.stop)

    def entry(self, ja):
        return next((item for item in self.book.listing()["entries"] if item["ja"] == ja), None)

    def test_words_are_added_replaced_and_removed(self):
        self.assertEqual(self.book.words(), {})
        self.book.change({"ja": " おすみん ", "zh": "小澄"})
        self.book.change({"ja": "ミーグリ", "zh": "线上 见面会"})
        self.assertEqual(list(self.book.words().items()), [("ミーグリ", "线上 见面会"), ("おすみん", "小澄")])
        self.assertEqual(self.book.change({"ja": "おすみん", "zh": "阿澄"})["words"]["おすみん"], "阿澄")
        self.assertEqual(self.book.change({"ja": "おすみん", "remove": True})["words"], {"ミーグリ": "线上 见面会"})
        self.assertIsNone(self.entry("おすみん"))

    def test_what_is_built_in_can_be_changed_taken_out_and_brought_back(self):
        self.assertEqual((self.entry("ミーグリ")["zh"], self.entry("ミーグリ")["own"]), ("见面会", False))
        self.book.change({"ja": "ミーグリ", "zh": "线上见面"})
        self.assertEqual({**self.entry("ミーグリ"), "note": ""}, {
            "ja": "ミーグリ", "zh": "线上见面", "kind": "term", "who": [], "note": "", "own": True, "changed": True,
        })
        self.assertEqual(self.book.change({"ja": "ミーグリ", "restore": True})["words"], {})
        self.assertEqual(self.entry("ミーグリ")["zh"], "见面会")
        self.assertEqual(self.book.change({"ja": "ミーグリ", "remove": True})["hidden"], 1)
        self.assertIsNone(self.entry("ミーグリ"))
        self.book.change({"ja": "かっきー", "remove": True})
        self.assertEqual(self.book.change({"restore_all": True})["hidden"], 0)
        self.assertEqual(self.entry("かっきー")["who"], ["賀喜 遥香"])

    def test_an_entry_may_stay_in_japanese_or_get_another_spelling(self):
        self.book.change({"ja": "新しい歌", "zh": "", "kind": "song"})
        self.assertEqual((self.entry("新しい歌")["kind"], self.entry("新しい歌")["zh"]), ("song", ""))
        self.book.change({"ja": "新しいうた", "old": "新しい歌", "zh": "", "kind": "song"})
        self.assertIsNone(self.entry("新しい歌"))
        self.book.change({"ja": "ミーグリー", "old": "ミーグリ", "zh": "见面会", "kind": "term"})
        self.assertIsNone(self.entry("ミーグリ"))
        self.assertEqual(self.entry("ミーグリー")["zh"], "见面会")

    def test_a_nickname_belongs_to_somebody(self):
        self.book.change({"ja": "かき様", "zh": "柿子大人", "kind": "nickname", "who": "かっきー"})
        self.assertEqual(self.entry("かき様")["who"], ["賀喜 遥香"])
        self.assertEqual(self.book.glossary().nicknames, {"かき様": ("賀喜 遥香",), "柿子大人": ("賀喜 遥香",)})
        self.assertIn("かき样", self.book.known_as()["賀喜遥香"])
        self.assertEqual(member_of("柿子大人", self.book.glossary().nicknames), ["賀喜 遥香"])
        for who in ("谁也不是", "乃木坂"):
            with self.assertRaises(DownloadError):
                self.book.change({"ja": "あだ名", "kind": "nickname", "who": who})

    def called(self, typed):
        return member_of(typed, self.book.glossary().nicknames)

    def test_what_a_member_is_called_can_be_added_and_taken_away(self):
        nagi, sakura = "井上 和", "川﨑 桜"
        self.book.change({"ja": "和和酱", "member": nagi})
        self.assertEqual((self.entry("和和酱")["kind"], self.called("和和酱")), ("called", [nagi]))
        self.book.change({"ja": "なぎっち", "member": nagi})
        self.assertEqual((self.entry("なぎっち")["kind"], self.called("nagicchi")), ("nickname", [nagi]))
        self.assertNotIn("和和酱", self.book.words())
        self.book.change({"ja": "和和酱", "member": sakura})
        self.assertEqual(self.called("和和酱"), [sakura, nagi])  # it is both now
        self.book.change({"ja": "和和酱", "member": nagi, "remove": True})
        self.assertEqual(self.called("和和酱"), [sakura])
        self.book.change({"ja": "和和酱", "member": sakura, "remove": True})
        self.assertIsNone(self.entry("和和酱"))
        self.assertIn("nagicchi", self.book.known_as()["井上和"])

    def test_what_is_built_in_leads_nowhere_once_it_is_taken_away(self):
        self.assertEqual((self.called("嫂子"), self.called("saozi")), (["秋元 真夏"],) * 2)
        self.book.change({"ja": "嫂子", "member": "秋元 真夏", "remove": True})
        self.assertEqual((self.called("嫂子"), self.called("saozi"), self.entry("嫂子")), ([], [], None))
        self.assertFalse({"嫂子", "saozi"} & set(self.book.known_as()["秋元真夏"]))
        self.book.change({"ja": "嫂子", "member": "秋元 真夏"})
        self.assertEqual((self.called("saozi"), self.entry("嫂子")["own"]), (["秋元 真夏"], False))
        # Of two who are called the same only one is left, or it is somebody else from now on.
        both = built_in()["なおちゃん"].who
        self.assertEqual(len(both), 2)
        self.book.change({"ja": "なおちゃん", "member": both[0], "remove": True})
        self.assertEqual(self.called("なおちゃん"), [both[1]])
        self.book.change({"ja": "小樱", "kind": "called", "who": "川﨑 桜", "old": "小樱"})
        self.assertEqual(self.called("小樱"), ["川﨑 桜"])
        self.assertEqual(self.book.change({"restore_all": True})["hidden"], 0)

    def test_a_translation_stays_with_the_nickname(self):
        self.book.change({"ja": "かっきー", "zh": "柿子", "kind": "nickname", "who": "賀喜 遥香"})
        self.book.change({"ja": "かっきー", "member": "井上 和"})
        self.assertEqual((self.entry("かっきー")["zh"], self.called("柿子")), ("柿子", ["井上 和", "賀喜 遥香"]))
        self.book.change({"ja": "かっきー", "member": "井上 和", "remove": True})
        self.assertEqual((self.entry("かっきー")["zh"], self.called("kakki")), ("柿子", ["賀喜 遥香"]))

    def test_what_a_member_cannot_be_called(self):
        for body in ({"ja": ""}, {"ja": "a" * 61}, {"ja": "ミーグリ"}, {"ja": "某", "member": "谁也不是"}):
            with self.assertRaises(DownloadError):
                self.book.change({"member": "井上 和"} | body)
        with self.assertRaises(DownloadError):
            self.book.change({"ja": "某", "kind": "called", "who": ""})
        self.assertFalse(self.path.exists())

    def test_chinese_nicknames_have_nothing_to_do_with_translations(self):
        self.book.change({"ja": "花火", "member": "井上 和"})
        found = look("少年と花火の社長、苹果", (), self.book.glossary())
        self.assertEqual((found.nicknames, found.names, found.own), ({}, [], {}))
        self.assertEqual(self.book.rule("少年と花火"), "")

    def test_what_makes_no_sense_is_refused(self):
        for body in ({}, {"ja": "あ"}, {"zh": "啊"}, {"ja": "あ" * 61, "zh": "啊"}, {"ja": "あ", "zh": "啊", "kind": "x"}):
            with self.assertRaises(DownloadError):
                self.book.change(body)
        with patch.object(wording, "MOST", 1):
            self.book.change({"ja": "あ", "zh": "啊"})
            self.book.change({"ja": "あ", "zh": "阿"})
            with self.assertRaises(DownloadError):
                self.book.change({"ja": "い", "zh": "伊"})
        for broken in ("[1]", "{", '{"own": 3, "hidden": {}}', '{"own": [1, {}, {"zh": "x"}]}'):
            self.path.write_text(broken, encoding="utf-8")
            self.assertEqual(self.book.words(), {})

    def test_the_words_of_older_versions_are_still_there(self):
        before = self.path.with_name("wording.json")
        before.write_text(json.dumps({"おすみん": "小澄", "かっきー": "柿子"}), encoding="utf-8")
        self.assertEqual(self.book.words(), {"おすみん": "小澄", "かっきー": "柿子"})
        self.assertEqual(self.entry("かっきー")["kind"], "nickname")
        self.book.change({"ja": "おすみん", "remove": True})
        self.assertEqual(self.book.words(), {"かっきー": "柿子"})  # and it does not come back
        self.assertEqual(len(json.loads(before.read_text(encoding="utf-8"))), 2)

    def test_the_chinese_names_are_the_official_ones(self):
        # www.nogizaka46.com and www.hinatazaka46.com in 简体中文, December 2026
        official = {
            "中西 アルノ": "中西阿尔诺", "奥田 いろは": "奥田伊吕波", "筒井 あやめ": "筒井彩萌", "遠藤 さくら": "远藤樱", "大越 ひなの": "大越雏乃",
            "弓木 奈於": "弓木奈于", "冨里 奈央": "富里奈央", "一ノ瀬 美空": "一之濑美空", "吉田 綾乃クリスティー": "吉田绫乃克莉丝蒂",
            "上村 ひなの": "上村日菜乃", "宮地 すみれ": "宫地堇", "藤嶌 果歩": "藤嶌果步", "髙橋 未来虹": "高桥未来虹", "鶴崎 仁香": "鹤崎仁香",
        }
        for name, chinese in official.items():
            self.assertEqual(people()["".join(name.split())]["cn"], chinese)
            self.assertEqual(member_of(chinese), [name])
        # What it said before still leads there.
        for before, name in {"奥田彩叶": "奥田 いろは", "中西亚诺": "中西 アルノ", "伊藤花林": "伊藤 かりん", "藤岛果步": "藤嶌 果歩"}.items():
            self.assertEqual(member_of(before), [name])

    def test_the_chinese_name_of_a_member_can_be_written_differently(self):
        def written():
            return next(member for member in self.book.listing()["members"] if member["name"] == "奥田 いろは")

        self.assertEqual((written()["zh"], written()["usual"]), ("奥田伊吕波", "奥田伊吕波"))
        self.assertIn("伊吕波酱", Wording(self.book.glossary).rules("いろはちゃん"))
        self.book.change({"member": "奥田 いろは", "chinese": " 奥田色叶 "})
        self.assertEqual((written()["zh"], written()["usual"]), ("奥田色叶", "奥田伊吕波"))
        for typed in ("奥田色叶", "色叶", "奥田伊吕波"):
            self.assertEqual(self.called(typed), ["奥田 いろは"])
        self.assertIn("奥田色叶", self.book.known_as()["奥田いろは"])
        self.assertIn("色叶酱", Wording(self.book.glossary).rules("いろはちゃん"))
        self.assertIn("いろは", self.book.rule("小色叶，早安", into_japanese=True))
        self.book.change({"ja": "ミーグリ", "zh": "线上见面会"})  # changing something else leaves it alone
        self.assertEqual(written()["zh"], "奥田色叶")
        self.assertEqual(glossary_of({"glossary": self.book.saved()}).names, {"奥田いろは": "奥田色叶"})  # in the plugin as well
        for back in ("", "奥田伊吕波"):
            self.book.change({"member": "奥田 いろは", "chinese": "奥田色叶"})
            self.book.change({"member": "奥田 いろは", "chinese": back})
            self.assertEqual(written()["zh"], "奥田伊吕波")
        self.assertNotIn("names", json.loads(self.book.path.read_text(encoding="utf-8")))
        for body in ({"member": "谁也不是", "chinese": "某"}, {"member": "奥田 いろは", "chinese": "长" * 61}):
            with self.assertRaises(DownloadError):
                self.book.change(body)

    def test_two_dictionaries_become_one(self):
        here = {"own": [{"ja": "一", "zh": "1"}, {"ja": "二", "zh": "2"}], "hidden": ["ミーグリ"], "names": {"奥田いろは": "奥田彩叶"}}
        there = {"own": [{"ja": "二", "zh": "两"}, {"ja": "三", "zh": "3"}, {"ja": "ミーグリ", "zh": "x"}], "hidden": ["一", "全ツ"],
                 "names": {"奥田いろは": "奥田色叶", "中西アルノ": "中西亚诺"}}
        both = wording.merged(here, there)
        self.assertEqual([(item["ja"], item["zh"]) for item in both["own"]], [("一", "1"), ("二", "2"), ("三", "3")])
        self.assertEqual(both["hidden"], ["ミーグリ", "全ツ"])
        self.assertEqual(both["names"], {"奥田いろは": "奥田彩叶", "中西アルノ": "中西亚诺"})

    def test_only_words_of_the_text_are_told(self):
        self.book.change({"ja": "おすみん", "zh": "小澄"})
        self.book.change({"ja": "ミーグリ", "zh": "线上见面会"})
        self.assertEqual(self.book.rule("おはよう"), "")
        self.assertIn("「おすみん」→「小澄」", self.book.rule("おすみんだよ"))
        self.assertNotIn("ミーグリ", self.book.rule("おすみんだよ"))
        self.assertIn("「小澄」→「おすみん」", self.book.rule("小澄，早安", into_japanese=True))
        self.assertIn("「千秋乐」→「千秋楽」", self.book.rule("千秋乐辛苦了", into_japanese=True))

    def test_a_letter_knows_both_ways_to_write_a_meeting(self):
        for written in ("见面会", "咪咕力"):
            self.assertIn("ミーグリ", self.book.rule(f"下次{written}见！", into_japanese=True))

    def test_a_letter_says_the_nickname_in_japanese(self):
        rule = self.book.rule("小和，早安！樱酱和嫂子也是，像少年一样", into_japanese=True, to="井上 和")
        self.assertIn("「小和」→「なぎちゃん」", rule)
        self.assertIn("さくちゃん（遠藤さくら）", rule)  # it may be one of several
        for word in ("嫂子", "少年"):  # which may well be what it says
            self.assertNotIn(word, rule)
        self.assertIn("「嫂子」→「まなつさん」", self.book.rule("嫂子好", into_japanese=True, to="秋元真夏"))
        self.assertEqual(self.book.rule("你好", into_japanese=True, to="谁"), "")
        self.book.change({"ja": "なぎ様", "zh": "小和", "kind": "nickname", "who": "井上 和"})
        self.assertIn("「小和」→「なぎ様」", self.book.rule("小和，早安", into_japanese=True, to="井上 和"))

    def test_what_the_user_calls_a_member_is_offered_first(self):
        self.book.change({"ja": "柿柿", "member": "賀喜 遥香"})
        self.assertIn("かっきー是賀喜遥香，可以译成贺喜酱、柿柿、喜子", Wording(self.book.glossary).rules("かっきー"))
        self.book.change({"ja": "かっきー", "zh": "柿子", "kind": "nickname", "who": "賀喜 遥香"})
        rules = Wording(self.book.glossary).rules("かっきー")
        self.assertIn("「かっきー」→「柿子」", rules)
        self.assertNotIn("喜子哥", rules)

    def test_only_nicknames_that_read_well_go_into_a_translation(self):
        rules = Wording(self.book.glossary).rules("まなつさん")
        self.assertIn("まなつさん是秋元真夏，可以译成真夏酱、小真夏、秋队、真夏糖。", rules)
        self.assertNotIn("嫂子", rules)  # which finds the member all the same
        self.assertEqual(self.called("嫂子"), ["秋元 真夏"])
        self.book.change({"ja": "队长大人", "member": "秋元 真夏"})
        self.assertIn("小真夏、队长大人、秋队", Wording(self.book.glossary).rules("まなつさん"))

    def test_every_translator_keeps_to_them(self):
        self.book.change({"ja": "おすみん", "zh": "小澄"})
        asked = []
        client = TranslationClient(TranslationSettings(
            enabled=True, provider="deepseek", api_key="key", model="m", require_translation=False
        ))
        answers = iter([{"translation_zh": "小澄"}, {"lines": ["小澄"]}, {"letter_ja": "おすみん", "meaning_zh": "小澄"}])
        self.enterContext(patch.object(wording.RULES, "glossary", self.book.glossary))
        with patch.object(client, "_ask", side_effect=lambda prompt: asked.append(prompt) or next(answers)):
            client.translate("おすみん")
            client.translate_lines(["おすみん"])
            client.compose_letter("小澄，你好", "test")
        blog = BlogTranslator(BlogTranslationSettings(enabled=True, provider="deepseek", api_key="key", model="m"))
        with patch.object(blog, "_request", side_effect=lambda url, key_or_payload, *more: asked.append(
            json.dumps(key_or_payload, ensure_ascii=False)
        ) or {"choices": [{"message": {"content": '{"posts": []}'}}]}):
            blog.translate_entries([{"id": "1", "title": "おすみん", "contentText": "本文"}])
        self.assertEqual(len(asked), 4)
        self.assertTrue(all("词语固定这样翻译" in prompt for prompt in asked))


class GoodWordsTests(unittest.TestCase):
    """アイドル is 偶像.  What Chinese fans have their own word for keeps that word."""

    setUp = WordingTests.setUp

    def test_the_dictionary_says_it_like_the_fans(self):
        terms = {ja: entry.zh for ja, entry in built_in().items() if entry.kind == "term"}
        for ja, zh in {"アイドル": "偶像", "センター": "C位", "ファンサ": "饭撒", "完売": "完售", "千秋楽": "千秋乐", "推し": "推", "箱推し": "箱推"}.items():
            self.assertEqual(terms[ja], zh)
        self.assertFalse([ja for ja, zh in terms.items() if any(word in zh for word in ("爱豆", "center", "call", "solo", "c/w"))])
        rules = Wording(self.book.glossary).rules("アイドルとしてセンターに")
        self.assertIn("「アイドル」→「偶像」；「センター」→「C位」", rules)
        self.assertIn("不是“爱豆”", Wording(self.book.glossary).rules("おはよう"))  # always

    def test_what_a_service_writes_all_the_same_is_put_right(self):
        rules = Wording(self.book.glossary)
        self.assertEqual(rules.faithful("アイドル", lambda more: ["做爱豆真好，给你打 Call", "站在C位，收到了饭撒"]), ["做偶像真好，给你打 Call", "站在C位，收到了饭撒"])
        self.assertEqual(rules.proper("第一次当 center，里 center是谁，双 center的表题曲完售"), "第一次当C位，第二排中央是谁，双C位的表题曲完售")
        for untouched in ("红豆和土豆", "ABC位置", "打电话", "学生写的信", "Sakae Center", "在 center stage", "神推的生诞祭", "大千秋乐"):
            self.assertEqual(rules.proper(untouched), untouched)

    def test_the_user_may_want_it_that_way(self):
        self.book.change({"ja": "アイドル", "zh": "爱豆"})
        rules = Wording(self.book.glossary)
        self.assertEqual(rules.proper("爱豆站 center"), "爱豆站C位")
        self.assertIn("「アイドル」→「爱豆」", rules.rules("アイドル"))

    def test_a_letter_may_still_be_written_like_that(self):
        for written, ja in {"爱豆": "アイドル", "偶像": "アイドル", "饭撒": "ファンサ", "C位": "センター", "箱推": "箱推し", "生写": "生写真"}.items():
            self.assertIn(f"「{written}」→「{ja}」", self.book.rule(f"{written}！", into_japanese=True))


class BuiltInTests(unittest.TestCase):
    def test_every_entry_is_complete(self):
        entries = built_in()
        self.assertEqual({entry.kind for entry in entries.values()}, set(KINDS))
        for ja, entry in entries.items():
            self.assertTrue(ja.strip() == ja and ja and len(ja) <= wording.LONGEST, ja)
            self.assertTrue(entry.zh if entry.kind == "term" else not entry.zh, ja)
            self.assertEqual(bool(entry.who), entry.kind in {"nickname", "called"}, ja)
        self.assertGreater(sum(entry.kind == "song" for entry in entries.values()), 450)
        self.assertEqual(Glossary().own, [])

    def test_every_member_has_a_reading(self):
        for name, row in people().items():
            self.assertEqual(name, "".join(row["name"].split()))
            self.assertRegex(row["latin"], r"^[a-z]+ [a-z]+$")
            for words in (*row["pinyin"], *row["initials"]):
                self.assertRegex(words, r"^[a-z ]+$")
            if row["generation"]:  # not somebody who was only there for a while
                self.assertTrue(row["nicknames"], name)
            for word, letters in row.get("called", {}).items():
                self.assertNotIn(word, row["nicknames"])
                self.assertTrue(len(letters) <= 2 and all(re.fullmatch("[a-z]+", typed) for typed in letters), word)

    def test_every_member_is_found_the_way_chinese_fans_write_the_name(self):
        for row in people().values():
            name, chinese, given = row["name"], row["cn"], row["latin"].split()[-1]
            self.assertRegex(chinese, r"^[\u4e00-\u9fff]{3,9}$")
            for typed in (chinese, chinese + "酱", given):
                self.assertIn(name, member_of(typed), typed)
            self.assertEqual((member_of(name), member_of(chinese)), ([name], [name]))
            # A translation does not write the name in another way than the window.
            self.assertIn(in_chinese(name, name.split()[-1])[0].removesuffix("酱"), chinese)
            self.assertIn(name, member_of(row["initials"][0]))
            for word, letters in row.get("called", {}).items():
                for typed in (word, *letters):
                    self.assertIn(name, member_of(typed), typed)

    def test_the_names_fans_use(self):
        for typed, name in {
            "nagi": "井上 和", "nagichan": "井上 和", "小和": "井上 和", "和宝": "井上 和", "xxy": "川﨑 桜", "小小樱": "川﨑 桜", "城主": "五百城 茉央",
            "teresa": "池田 瑛紗", "捏宝": "冨里 奈央", "彩彩": "小川 彩", "月宝": "菅原 咲月", "小樱": "遠藤 さくら", "kakki": "賀喜 遥香",
            "喜子哥": "賀喜 遥香", "彩芽": "筒井 あやめ", "来来": "早川 聖来", "莲糖": "岩本 蓮加", "阿梅": "梅澤 美波", "嫂子": "秋元 真夏",
            "白麻": "白石 麻衣", "小鸟": "齋藤 飛鳥", "小鱼": "小坂 菜緒", "寿司": "金村 美玖", "咪胖": "佐々木 美玲", "京哥": "齊藤 京子",
            "一之濑美空": "一ノ瀬 美空", "美空宝宝": "一ノ瀬 美空", "佐佐木美玲": "佐々木 美玲", "理理杏": "伊藤 理々杏",
        }.items():
            self.assertEqual(member_of(typed), [name], typed)
        self.assertEqual(member_of("樱酱"), ["川﨑 桜", "遠藤 さくら", "松尾 桜"])  # it could be any of them

    def test_the_page_compares_names_in_the_same_way(self):
        page = (Path(wording.__file__).parent / "ui" / "finder.js").read_text(encoding="utf-8")
        self.assertIn(CALLED.pattern, page)
        self.assertIn(FAMILIAR.pattern, page)
        self.assertEqual(plain_word("".join(WRITTEN)), plain_word("".join(WRITTEN.values())))


if __name__ == "__main__":
    unittest.main()
