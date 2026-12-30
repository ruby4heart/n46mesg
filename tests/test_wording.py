import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import wording
from answering.glossary import KINDS, Glossary, built_in
from answering.people import member_of, people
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
        self.assertEqual((self.entry("ミーグリ")["zh"], self.entry("ミーグリ")["own"]), ("咪咕力", False))
        self.book.change({"ja": "ミーグリ", "zh": "见面会"})
        self.assertEqual({**self.entry("ミーグリ"), "note": ""}, {
            "ja": "ミーグリ", "zh": "见面会", "kind": "term", "who": [], "note": "", "own": True, "changed": True,
        })
        self.assertEqual(self.book.change({"ja": "ミーグリ", "restore": True})["words"], {})
        self.assertEqual(self.entry("ミーグリ")["zh"], "咪咕力")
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
        self.book.change({"ja": "ミーグリー", "old": "ミーグリ", "zh": "咪咕力", "kind": "term"})
        self.assertIsNone(self.entry("ミーグリ"))
        self.assertEqual(self.entry("ミーグリー")["zh"], "咪咕力")

    def test_a_nickname_belongs_to_somebody(self):
        self.book.change({"ja": "かき様", "zh": "柿子大人", "kind": "nickname", "who": "かっきー"})
        self.assertEqual(self.entry("かき様")["who"], ["賀喜 遥香"])
        self.assertEqual(self.book.glossary().nicknames, {"かき様": ("賀喜 遥香",), "柿子大人": ("賀喜 遥香",)})
        self.assertIn("かき样", self.book.known_as()["賀喜遥香"])
        self.assertEqual(member_of("柿子大人", self.book.glossary().nicknames), ["賀喜 遥香"])
        for who in ("谁也不是", "乃木坂"):
            with self.assertRaises(DownloadError):
                self.book.change({"ja": "あだ名", "kind": "nickname", "who": who})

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

    def test_two_dictionaries_become_one(self):
        here = {"own": [{"ja": "一", "zh": "1"}, {"ja": "二", "zh": "2"}], "hidden": ["ミーグリ"]}
        there = {"own": [{"ja": "二", "zh": "两"}, {"ja": "三", "zh": "3"}, {"ja": "ミーグリ", "zh": "x"}], "hidden": ["一", "全ツ"]}
        both = wording.merged(here, there)
        self.assertEqual([(item["ja"], item["zh"]) for item in both["own"]], [("一", "1"), ("二", "2"), ("三", "3")])
        self.assertEqual(both["hidden"], ["ミーグリ", "全ツ"])

    def test_only_words_of_the_text_are_told(self):
        self.book.change({"ja": "おすみん", "zh": "小澄"})
        self.book.change({"ja": "ミーグリ", "zh": "线上见面会"})
        self.assertEqual(self.book.rule("おはよう"), "")
        self.assertIn("「おすみん」→「小澄」", self.book.rule("おすみんだよ"))
        self.assertNotIn("ミーグリ", self.book.rule("おすみんだよ"))
        self.assertIn("「小澄」→「おすみん」", self.book.rule("小澄，早安", into_japanese=True))
        self.assertIn("「千秋乐」→「千秋楽」", self.book.rule("千秋乐辛苦了", into_japanese=True))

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


class BuiltInTests(unittest.TestCase):
    def test_every_entry_is_complete(self):
        entries = built_in()
        self.assertEqual({entry.kind for entry in entries.values()}, set(KINDS))
        for ja, entry in entries.items():
            self.assertTrue(ja.strip() == ja and ja and len(ja) <= wording.LONGEST, ja)
            self.assertTrue(entry.zh if entry.kind == "term" else not entry.zh, ja)
            self.assertEqual(bool(entry.who), entry.kind == "nickname", ja)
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


if __name__ == "__main__":
    unittest.main()
