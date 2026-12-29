import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import wording
from blog_rss import BlogTranslationSettings, BlogTranslator
from nogizaka_downloader import DownloadError
from watcher import TranslationClient, TranslationSettings


class WordingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "state" / "wording.json"
        self.book = wording.WordBook(self.path)
        book = patch.object(wording, "BOOK", self.book)
        book.start()
        self.addCleanup(book.stop)

    def test_words_are_added_replaced_and_removed(self):
        self.assertEqual(self.book.words(), {})
        self.book.change({"ja": " おすみん ", "zh": "小澄"})
        self.book.change({"ja": "ミーグリ", "zh": "线上 见面会"})
        self.assertEqual(list(self.book.words().items()), [("ミーグリ", "线上 见面会"), ("おすみん", "小澄")])
        self.assertEqual(self.book.change({"ja": "おすみん", "zh": "阿澄"})["おすみん"], "阿澄")
        self.assertEqual(self.book.change({"ja": "おすみん", "remove": True}), {"ミーグリ": "线上 见面会"})

    def test_what_makes_no_sense_is_refused(self):
        for body in ({}, {"ja": "あ"}, {"zh": "啊"}, {"ja": "あ" * 61, "zh": "啊"}):
            with self.assertRaises(DownloadError):
                self.book.change(body)
        with patch.object(wording, "MOST", 1):
            self.book.change({"ja": "あ", "zh": "啊"})
            self.book.change({"ja": "あ", "zh": "阿"})
            with self.assertRaises(DownloadError):
                self.book.change({"ja": "い", "zh": "伊"})
        self.path.write_text("[1]", encoding="utf-8")
        self.assertEqual(self.book.words(), {})

    def test_only_words_of_the_text_are_told(self):
        self.book.change({"ja": "おすみん", "zh": "小澄"})
        self.book.change({"ja": "ミーグリ", "zh": "线上见面会"})
        self.assertEqual(self.book.rule("おはよう"), "")
        self.assertIn("「おすみん」→「小澄」", self.book.rule("おすみんだよ"))
        self.assertNotIn("ミーグリ", self.book.rule("おすみんだよ"))
        self.assertIn("「小澄」→「おすみん」", self.book.rule("小澄，早安", into_japanese=True))

    def test_every_translator_keeps_to_them(self):
        self.book.change({"ja": "おすみん", "zh": "小澄"})
        asked = []
        client = TranslationClient(TranslationSettings(
            enabled=True, provider="deepseek", api_key="key", model="m", require_translation=False
        ))
        answers = iter([{"translation_zh": "小澄"}, {"lines": ["小澄"]}, {"letter_ja": "おすみん", "meaning_zh": "小澄"}])
        self.enterContext(patch.object(wording.RULES, "words", self.book.words))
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


if __name__ == "__main__":
    unittest.main()
