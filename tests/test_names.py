"""Names of members, programmes and songs in translations."""

import json
import re
import unittest
from pathlib import Path
from unittest.mock import patch

from answering import names
from answering.glossary import Glossary
from answering import lists
from answering.translating import ENGLISH, GOOD_WORDS, KEEP_NAMES, STYLE, ArticleTranslator, BlogTranslationSettings, Wording
from nogizaka_downloader import DownloadError
from tests.test_site_server import SiteCase
from watcher import TranslationClient, TranslationSettings

import blog_rss
import server
import wording

MORE = ("賀喜 遥香", "遠藤さくら", "林 瑠奈", "「Kissのタイミング」")


class NameTests(unittest.TestCase):
    def test_names_are_found_as_they_are_written(self):
        text = "日向坂で会いましょう！と乃木坂って、どこ？を見て、遠藤 さくらちゃんと賀喜さん、林さんに会った。オールナイトニッポンXも"
        self.assertEqual(
            names.names_in(text, MORE),
            ["日向坂で会いましょう", "乃木坂って、どこ？", "遠藤 さくら", "賀喜", "林", "オールナイトニッポンX"],
        )
        self.assertEqual(names.names_in("賀喜を過ぎて", MORE), [])  # a family name only with さん and the like
        self.assertEqual(names.names_in("今日もお疲れさま", MORE), [])

    def test_nicknames_are_pointed_out_with_the_name(self):
        found = names.look("かっきーとなぎちゃん、つなぎの服", MORE)
        self.assertEqual(found.nicknames, {"かっきー": ("賀喜 遥香",), "なぎちゃん": ("井上 和",)})
        self.assertEqual(found.names, [])  # they are no names that have to be in the translation
        rules = Wording().rules("かっきーとなぎちゃん")
        self.assertIn("かっきー是賀喜遥香，可以译成贺喜酱、喜子、喜子哥；なぎちゃん是井上和，可以译成和酱、小和、和宝、阿和。", rules)
        own = Glossary([{"ja": "かっきー", "zh": "柿子", "kind": "nickname"}], ["ミーグリ"])
        rules = Wording(lambda: own).rules("かっきーとミーグリ")
        self.assertIn("「かっきー」→「柿子」", rules)
        self.assertNotIn("賀喜", rules)
        self.assertNotIn("见面会", rules)  # taken out by the user

    def test_a_name_with_chan_is_a_nickname(self):
        found = names.look("瑠奈ちゃんと遥香さん、賀喜 遥香ちゃん", MORE)
        self.assertEqual((found.names, found.nicknames), (["遥香", "賀喜 遥香"], {"瑠奈ちゃん": ("林 瑠奈",)}))
        self.assertIn("瑠奈ちゃん是林瑠奈，可以译成瑠奈酱、小瑠奈。", Wording(names=lambda: MORE).rules("瑠奈ちゃん"))
        # Two are called that, and the translator is told of both.
        self.assertIn("，或者是", Wording().rules("なおちゃん"))
        # Somebody who has no place in the dictionary keeps the name.
        self.assertEqual(names.look("花子ちゃん", ("山田 花子",)).names, ["花子"])

    def test_songs_only_count_between_quotation_marks(self):
        self.assertEqual(names.names_in("歩道橋を渡って「歩道橋」と『Kissのタイミング』を聴いた", MORE), ["歩道橋", "Kissのタイミング"])
        self.assertEqual(names.names_in("Kissのタイミングって難しい", MORE), [])

    def test_the_words_of_the_user_come_first(self):
        self.assertEqual(names.names_in("乃木坂工事中と賀喜遥香", MORE, Glossary([{"ja": "工事中", "zh": "施工中"}])), ["賀喜遥香"])

    def test_simplified_names_are_put_right_without_asking_again(self):
        found = ["遠藤 さくら", "賀喜", "乃木坂工事中"]
        text = names.mended(found, "贺喜和远藤さくら上了《乃木坂工事中》，贺喜笑了")
        self.assertEqual(text, "賀喜和遠藤さくら上了《乃木坂工事中》，賀喜笑了")
        self.assertEqual(names.lost(found, text), [])
        self.assertEqual(names.names_in("瑠奈さんと遥香さん", MORE), ["瑠奈", "遥香"])
        self.assertEqual(names.mended(["桜"], "樱花开了"), "樱花开了")
        self.assertEqual(names.lost(["Kissのタイミング"], "《接吻的时机》"), ["Kissのタイミング"])

    def test_what_fans_say(self):
        text = "アンダーライブとミーグリ"
        self.assertEqual((names.look(text).names, names.look(text).usual), (["アンダーライブ"], {"ミーグリ": "见面会"}))
        rules = Wording(lambda: Glossary([{"ja": "ミーグリ", "zh": "线上见面会"}])).rules(text)
        self.assertIn("「ミーグリ」→「线上见面会」", rules)
        self.assertNotIn("「见面会」", rules)

    def test_headlines(self):
        self.assertEqual(names.titles_in("42ndシングル「是非に及ばず」発売！『X』"), ["「是非に及ばず」"])


class FaithfulTests(unittest.TestCase):
    """The answer is looked through, and asked for once more if a name is not in it."""

    def answers(self, *lines):
        self.asked = []
        lines = iter(lines)

        def ask(prompt):
            self.asked.append(prompt)
            answer = next(lines)
            if isinstance(answer, Exception):
                raise answer
            return answer

        return ask

    def client(self, *lines):
        client = TranslationClient(TranslationSettings(True, "deepseek", "x", "m", False))
        return patch.object(client, "_ask", side_effect=self.answers(*lines)), client

    def test_a_message(self):
        there, client = self.client({"translation_zh": "聊聊《同步性》"}, {"translation_zh": "聊聊《シンクロニシティ》"})
        with there:
            self.assertEqual(client.translate("「シンクロニシティ」の話"), "聊聊《シンクロニシティ》")
        self.assertEqual(len(self.asked), 2)
        self.assertNotIn("上一次的译文", self.asked[0])
        self.assertIn("这次必须按原文写出来：シンクロニシティ", self.asked[1])
        self.assertTrue(self.asked[1].endswith("「シンクロニシティ」の話"))

    def test_only_once_and_never_worse(self):
        for second in ({"translation_zh": "还是同步性"}, DownloadError("翻译 API 请求失败：HTTP 500")):
            there, client = self.client({"translation_zh": "聊聊同步性"}, second)
            with there:
                self.assertEqual(client.translate("「シンクロニシティ」の話"), "聊聊同步性")
        there, client = self.client({"translation_zh": "早上好"})
        with there:
            self.assertEqual(client.translate("おはよう"), "早上好")
        self.assertEqual(len(self.asked), 1)

    def test_subtitles_keep_their_lines(self):
        there, client = self.client({"lines": ["今天录节目", "很开心"]}, {"lines": ["今天录乃木坂工事中", "很开心"]})
        with there:
            self.assertEqual(client.translate_lines(["今日は乃木坂工事中の収録", "楽しかった"]), ["今天录乃木坂工事中", "很开心"])

    def test_an_article(self):
        def post(title, body):
            text = json.dumps({"posts": [{"id": "1", "titleZh": title, "bodyZh": body}]})
            return {"choices": [{"message": {"content": text}}]}

        translator = ArticleTranslator(BlogTranslationSettings(True, "deepseek", "x", "m"), Wording(names=lambda: MORE))
        requests = self.answers(post("行人天桥", "和贺喜遥香一起"), post("歩道橋", "和贺喜遥香一起"))
        with patch.object(translator, "_request", side_effect=lambda url, payload: requests(json.dumps(payload, ensure_ascii=False))):
            answer = translator.translate_article({"id": "1", "member": "池田 瑛紗", "title": "「歩道橋」", "contentText": "賀喜遥香と"})
        self.assertEqual(answer, {"id": "1", "member": "池田 瑛紗", "titleZh": "歩道橋", "bodyZh": "和賀喜遥香一起"})
        self.assertIn("这次必须按原文写出来：歩道橋。", self.asked[1])


class KnownTests(SiteCase):
    def test_the_program_learns_names_from_the_schedule_and_the_news(self):
        self.announce_officially()
        rows = [
            {"where": "TOKYO MX", "kind": "tv", "title": "小峠英二のなんて美だ！"}, {"where": "TBS", "kind": "tv", "title": "朝"},
            {"where": "", "kind": "live", "title": "舞台『夜のふもと』"}, {"where": "", "kind": "event", "title": "「ミート&グリート」"},
        ]
        with patch.object(server.SCHEDULE, "items", lambda service: rows), patch.object(
            self.manager.store, "headlines", lambda: ["43rdシングル「君とロス」発売"]
        ):
            found = server.announced_names()
        self.assertEqual(set(found), {"小峠英二のなんて美だ！", "「夜のふもと」", "「君とロス」"})
        self.assertEqual(sorted(self.manager.store.headlines()), ["グッズ12", "久保史緒里 出演11"])

    def test_one_source_that_fails_does_not_spoil_the_others(self):
        known = wording.KnownNames()

        def broken():
            raise OSError("no disk")

        known.sources = [lambda: ["一", "二"], broken, lambda: ["二", "三"]]
        with patch("builtins.print"):
            self.assertEqual(known.all(), ("一", "二", "三"))

    def test_members_are_known_by_either_name(self):
        known = blog_rss.wording.NAMES.sources[0]()
        self.assertIn("賀喜 遥香", known)
        self.assertEqual({name.split()[0] for name in known if len(name.split()[0]) != 2}, set(blog_rss.FAMILY_NAMES))
        self.assertTrue(all(len(name.split()) == 2 for name in known))

    def test_the_page_asks_for_the_same(self):
        page = (Path(server.__file__).parent / "ui" / "tools.js").read_text(encoding="utf-8")
        self.assertIn(STYLE, page)
        self.assertIn(KEEP_NAMES, page)
        self.assertIn(GOOD_WORDS, page)
        self.assertFalse(re.search(r'"', STYLE + GOOD_WORDS + KEEP_NAMES))
        for word, meaning in ENGLISH.items():
            self.assertIn(f'.replace(/{word}/gi, "{meaning}")', page)
        for word, meaning in lists.built_in().proper.items():
            self.assertIn(f'"{word}": "{meaning}"', page)


del SiteCase


if __name__ == "__main__":
    unittest.main()
