import gzip
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from answering.feeds import BlogRssError, fetch_feed, normalize_remote_url, parse_feed
from blog_rss import (
    BlogImageRenderer,
    BlogSettings,
    BlogTranslationSettings,
    BlogTranslator,
    fetch_remote_image,
    member_look,
)


SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"
     xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <title>乃木坂46 公式ブログ</title>
    <link>https://www.nogizaka46.com/s/n46/diary/MEMBER</link>
    <item>
      <guid>post-100</guid>
      <title>こんにちは</title>
      <link>https://www.nogizaka46.com/s/n46/diary/detail/100</link>
      <pubDate>Wed, 22 Jul 2026 12:00:00 +0900</pubDate>
      <dc:creator>井上和</dc:creator>
      <content:encoded><![CDATA[<p>第一段です。</p><img src="https://img.example.test/a.jpg"><p>第二段です。</p>]]></content:encoded>
    </item>
  </channel>
</rss>"""


class BlogFeedTests(unittest.TestCase):
    def test_feed_parser_keeps_member_images_and_stable_identity(self):
        first = parse_feed(SAMPLE_RSS, "https://rss.example.test/nogizaka", 10)
        second = parse_feed(SAMPLE_RSS, "https://rss.example.test/nogizaka", 10)
        entry = first["entries"][0]

        self.assertEqual(entry["id"], second["entries"][0]["id"])
        self.assertEqual(entry["member"], "井上和")
        self.assertEqual(len(entry["images"]), 1)
        self.assertIn("[IMAGE_1]", entry["contentTextMarked"])
        self.assertEqual(
            entry["images"][0]["proxyUrl"].split("?", 1)[0],
            "/api/blog/proxy-image",
        )

    def test_settings_reuse_existing_background_translation(self):
        settings = BlogSettings.load(
            {
                "watch": {
                    "translation": {
                        "enabled": True,
                        "provider": "deepseek",
                        "api_key": "secret",
                        "model": "deepseek-test",
                    }
                },
                "blog_rss": {
                    "enabled": True,
                    "rss_urls": ["https://rss.example.test/nogizaka"],
                    "poll_interval_seconds": 300,
                    "auto_send": True,
                    "render_png": True,
                    "theme": "official",
                },
            }
        )

        self.assertTrue(settings.enabled)
        self.assertEqual(settings.translation.provider, "deepseek")
        self.assertTrue(settings.public()["translation"]["api_key_configured"])
        self.assertNotIn("api_key", settings.public()["translation"])


    def test_every_source_comes_from_the_same_server(self):
        settings = BlogSettings.load({})
        self.assertEqual(
            settings.feeds()[1:3],
            [
                ("hinatazaka:blog", "https://rsshub.yuk15n0w.asia/hinatazaka46/blog"),
                ("nogizaka:news", "https://rsshub.yuk15n0w.asia/nogizaka46/news"),
            ],
        )
        home = BlogSettings.load({"blog_rss": {"server": "http://192.168.1.5:1200", "server_key": "a b"}})
        self.assertEqual(home.feeds()[0], ("nogizaka:blog", "http://192.168.1.5:1200/nogizaka46/blog?key=a+b"))
        self.assertNotIn("a b", json.dumps(home.public()))

    def test_settings_of_earlier_versions_keep_their_meaning(self):
        addresses = [
            "https://rss.example.test/x/nogizaka46/blog?key=k",
            "https://rss.example.test/x/nogizaka46/blog/55400",
        ]
        settings = BlogSettings.load({"blog_rss": {"rss_urls": addresses, "auto_send": False}})
        self.assertEqual((settings.server, settings.server_key), ("https://rss.example.test/x", "k"))
        self.assertEqual(settings.extra_urls, (addresses[1],))
        self.assertFalse(settings.sources["nogizaka:blog"]["telegram"])
        custom = BlogSettings.load({"blog_rss": {"rss_urls": ["https://rss.example.test/nogizaka"]}})
        self.assertEqual(custom.feeds(), [("nogizaka:blog", "https://rss.example.test/nogizaka")])
        self.assertTrue(custom.sources["nogizaka:blog"]["telegram"])

    def test_pictures_may_not_come_from_this_computer(self):
        for address in ("http://127.0.0.1/a.jpg", "http://localhost/a.jpg", "file:///etc/passwd"):
            with self.assertRaises(BlogRssError):
                normalize_remote_url(address)
        self.assertEqual(normalize_remote_url("http://127.0.0.1:1200", own_server=True), "http://127.0.0.1:1200")

    def test_an_announcement_keeps_its_lines_and_links(self):
        content = """
            <p>応募は<a href="/s/n46/apply?x=1">こちら
            から</a></p>
            <table><tr><th>日時</th><td>12月25日(木)</td></tr><tr><th>会場</th><td>横浜</td></tr></table>
            <a href="javascript:x()">x</a>"""
        feed = SAMPLE_RSS.replace("<p>第一段です。</p>", content)
        entry = parse_feed(feed, "https://rss.example.test/n", 10)["entries"][0]
        self.assertTrue(entry["contentText"].startswith("応募はこちら から\n\n日時　12月25日(木)\n会場　横浜"))
        self.assertEqual(entry["links"], [{"text": "こちら から", "url": "https://www.nogizaka46.com/s/n46/apply?x=1"}])


    def test_the_empty_lines_of_the_author_are_counted(self):
        content = (
            "こんばんは<br>柚菜です<br><br><br>一行<img src='/1.jpg'><br>すぐ下<br><br><img src='/2.jpg'><br><br>"
            "<div>地元で</div><div>手羽先<br></div><div>　</div><div><br></div><div>&nbsp;</div><div>おわり</div>"
        )
        entry = parse_feed(SAMPLE_RSS.replace("<p>第一段です。</p>", content), "https://rss.example.test/n", 10)["entries"][0]
        found = [(block.get("text") or "photo", block["gap"]) for block in entry["contentBlocks"]]
        self.assertEqual(found[:9], [
            ("こんばんは\n柚菜です", 0), ("一行", 2), ("photo", 0), ("すぐ下", 0), ("photo", 1),
            ("地元で", 1), ("手羽先", 0), ("おわり", 3), found[8],
        ])
        self.assertEqual(len(entry["contentTextMarked"].split("\n\n")), len(found))


class FakeAnswer(io.BytesIO):
    def __init__(self, body, headers):
        super().__init__(body)
        self.headers = headers


class FeedDownloadTests(unittest.TestCase):
    def test_an_unchanged_feed_is_not_read_again(self):
        requests, seen = [], {}

        def answer(request, timeout):
            requests.append(request)
            if request.get_header("If-none-match") == '"1"':
                raise HTTPError(request.full_url, 304, "", {}, None)
            headers = {"ETag": '"1"', "Content-Encoding": "gzip"}
            return FakeAnswer(gzip.compress(SAMPLE_RSS.encode()), headers)

        with patch("answering.feeds.urlopen", answer):
            address = "http://127.0.0.1:1200/nogizaka46/blog?key=secret"
            feed = fetch_feed(address, own_server=True, seen=seen)
            self.assertIsNone(fetch_feed(address, own_server=True, seen=seen))
            seen["etag"] = ""  # a server without ETag, whose answer only has a new date
            self.assertIsNone(fetch_feed(address, own_server=True, seen=seen))
        self.assertEqual(len(requests), 3)
        self.assertNotIn("secret", json.dumps(feed))

    def test_the_reason_for_a_failure_is_named(self):
        def refuse(request, timeout):
            raise HTTPError(request.full_url, 403, "", {}, None)

        with patch("answering.feeds.urlopen", refuse), self.assertRaisesRegex(BlogRssError, "访问密钥"):
            fetch_feed("https://rss.example.test/nogizaka46/blog")


class PictureDownloadTests(unittest.TestCase):
    def fetch(self, *answers):
        with patch("blog_rss.urlopen", side_effect=answers) as opened:
            try:
                return fetch_remote_image("https://www.nogizaka46.com/1.jpg")
            finally:
                self.requests = opened.call_count

    @staticmethod
    def picture(body=b"whole", length=5):
        return FakeAnswer(body, {"Content-Type": "image/jpeg", "Content-Length": str(length)})

    def test_half_a_picture_is_not_taken_for_a_whole_one(self):
        self.assertEqual(self.fetch(self.picture(b"wh"), self.picture()), (b"whole", "image/jpeg"))
        with self.assertRaisesRegex(BlogRssError, "连接被断开"):
            self.fetch(self.picture(b"wh"), self.picture(b"who"))

    def test_a_connection_gets_a_second_chance_but_not_a_missing_picture(self):
        self.assertEqual(self.fetch(TimeoutError(), self.picture())[0], b"whole")
        with self.assertRaisesRegex(BlogRssError, "404"):
            self.fetch(HTTPError("https://x", 404, "", {}, None), self.picture())
        self.assertEqual(self.requests, 1)


class MemberLookTests(unittest.TestCase):
    def test_colors_and_names_of_the_members(self):
        self.assertEqual(member_look("小川 彩"), {"roman": "Ogawa Aya", "colors": ["#b447c8", "#ffffff"]})
        self.assertEqual(member_look("矢田 萌華")["colors"], ["#7f2aa5", "#7f2aa5"])
        self.assertEqual(member_look("金村 美玖", "hinatazaka")["roman"], "Kanemura Miku")
        self.assertEqual(member_look("ポカ", "hinatazaka")["roman"], "")


class BlogTranslationTests(unittest.TestCase):
    def test_prompt_preserves_names_songs_and_proper_nouns(self):
        translator = BlogTranslator(
            BlogTranslationSettings(True, "deepseek", "secret", "deepseek-test")
        )
        captured = {}

        def fake_request(_url, payload, **_kwargs):
            captured["payload"] = payload
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "posts": [
                                        {
                                            "id": "blog-1",
                                            "member": "被模型翻译的姓名",
                                            "titleZh": "今天聊「歩道橋」",
                                            "bodyZh": "今天去了乃木坂工事中。",
                                        }
                                    ]
                                },
                                ensure_ascii=False,
                            )
                        }
                    }
                ]
            }

        translator._request = fake_request
        result = translator.translate_entries(
            [
                {
                    "id": "blog-1",
                    "member": "井上 和",
                    "title": "「歩道橋」と乃木坂工事中",
                    "contentText": "今日は井上 和と「歩道橋」の話。",
                }
            ]
        )

        system_prompt = captured["payload"]["messages"][0]["content"]
        self.assertIn("人名和昵称", system_prompt)
        self.assertIn("歌名", system_prompt)
        self.assertIn("专有名词一律照抄日文原文", system_prompt)
        self.assertIn("必须一字不差地出现：歩道橋、乃木坂工事中、井上 和", system_prompt)
        self.assertEqual(result[0]["member"], "井上 和")


    def test_a_long_article_is_translated_in_parts(self):
        asked = []

        class Translator(BlogTranslator):
            def translate_entries(self, entries, *_args):
                asked.append(entries[0]["contentTextMarked"])
                return [{"id": "1", "titleZh": "标题", "bodyZh": f"第{len(asked)}部分"}]

        text = "\n\n".join(f"{number}" + "あ" * 900 for number in range(6))
        translation = Translator(None).translate_article({"id": "1", "contentTextMarked": text})
        self.assertGreater(len(asked), 1)
        self.assertEqual("\n\n".join(asked), text)
        self.assertEqual(translation["bodyZh"], "第1部分\n\n第2部分")


@unittest.skipUnless(importlib.util.find_spec("PIL"), "Pillow is only required in the packaged runtime")
class BlogRendererTests(unittest.TestCase):
    def test_bundled_cjk_font_covers_simplified_chinese_and_japanese(self):
        from PIL import ImageFont

        root = Path(__file__).resolve().parents[1]
        font_path = root / "assets" / "fonts" / "nogizaka-message" / "NotoSansSC-VF.ttf"
        self.assertTrue(font_path.is_file())
        font = ImageFont.truetype(str(font_path), 32)
        font.set_variation_by_name("Regular")
        missing_glyph = bytes(font.getmask(chr(0x10FFFF)))
        sample = "摇滚乐也来到了我这里蜷缩救赎呐喊终于发售妆容祈祷书法中西アルノ神宮"
        missing = [char for char in dict.fromkeys(sample) if bytes(font.getmask(char)) == missing_glyph]
        self.assertEqual(missing, [])

    def test_portrait_stands_beside_the_title(self):
        from PIL import Image

        root = Path(__file__).resolve().parents[1]
        settings = BlogSettings.load({"blog_rss": {"render_png": True}})
        with tempfile.TemporaryDirectory() as directory:
            portrait = Path(directory) / "portrait.jpg"
            Image.new("RGB", (400, 600), (255, 0, 0)).save(portrait, quality=95)
            for link, shape in (("https://www.nogizaka46.com/1", "square"), ("https://www.hinatazaka46.com/1", "round")):
                entry = {"member": "井上和", "title": "長い題名" * 12, "contentText": "本文", "images": [], "link": link}
                [page, *_] = BlogImageRenderer(root, settings).render(entry, {}, {}, Path(directory) / shape, portrait)
                with Image.open(page) as image:
                    red = [
                        (x, y) for x in range(0, image.width, 4) for y in range(0, 600, 4)
                        if image.getpixel((x, y))[0] > 240 and max(image.getpixel((x, y))[1:3]) < 12
                    ]
                    left, top = min(x for x, _ in red), min(y for _, y in red)
                    self.assertGreater(left, image.width * 0.7)
                    # The corner of the round one shows the paper.
                    self.assertEqual((left + 8, top + 8) in red, shape == "square")

    def test_renderer_exports_paginated_png(self):
        root = Path(__file__).resolve().parents[1]
        settings = BlogSettings.load({"blog_rss": {"render_png": True}})
        with tempfile.TemporaryDirectory() as directory:
            pages = BlogImageRenderer(root, settings).render(
                {
                    "member": "井上和",
                    "title": "原文标题",
                    "published": "Wed, 22 Jul 2026 12:00:00 +0900",
                    "contentText": "原文",
                    "contentBlocks": [{"type": "text", "text": "原文"}],
                    "images": [],
                    "link": "https://example.test/post",
                },
                {
                    "member": "井上和",
                    "titleZh": "中文标题",
                    "bodyZh": ("这是一段用于验证后台排版图片的中文正文。" * 80) + "🎸⚡️💄",
                },
                {},
                Path(directory),
            )
            self.assertGreaterEqual(len(pages), 2)
            self.assertTrue(all(path.read_bytes().startswith(b"\x89PNG") for path in pages))


if __name__ == "__main__":
    unittest.main()
