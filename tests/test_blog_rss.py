import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from blog_rss import (
    BlogImageRenderer,
    BlogRssManager,
    BlogSettings,
    BlogStore,
    BlogTranslationSettings,
    BlogTranslator,
    parse_feed,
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
        self.assertIn("人名（包括成员姓名和昵称）", system_prompt)
        self.assertIn("歌名", system_prompt)
        self.assertIn("其他专有名词", system_prompt)
        self.assertIn("必须逐字保留日文原文", system_prompt)
        self.assertEqual(result[0]["member"], "井上 和")


class BlogStoreTests(unittest.TestCase):
    def test_first_discovery_is_baseline_and_new_items_are_pending(self):
        with tempfile.TemporaryDirectory() as directory:
            store = BlogStore(Path(directory) / "blog.sqlite3")
            entry = parse_feed(SAMPLE_RSS, "https://rss.example.test/nogizaka", 10)["entries"][0]

            created, status = store.discover(entry, baseline=True)
            self.assertTrue(created)
            self.assertEqual(status, "baseline")
            store.mark_initialized()
            self.assertTrue(store.initialized())

            duplicate, duplicate_status = store.discover(entry, baseline=False)
            self.assertFalse(duplicate)
            self.assertEqual(duplicate_status, "baseline")

            newer = dict(entry, id="blog-new", title="新しいブログ")
            created, status = store.discover(newer, baseline=False)
            self.assertTrue(created)
            self.assertEqual(status, "pending")
            self.assertEqual(store.claim_due(5)[0]["entry_id"], "blog-new")


class FakeTranslator:
    def __init__(self, settings):
        self.settings = settings

    def translate_entries(self, entries, *_args):
        entry = entries[0]
        return [
            {
                "id": entry["id"],
                "member": entry["member"],
                "titleZh": "中文标题",
                "bodyZh": "中文正文",
            }
        ]


class FakeRenderer:
    def __init__(self, _root, _settings):
        pass

    def render(self, _entry, _translation, _images, output):
        output.mkdir(parents=True, exist_ok=True)
        page = output / "page-01.png"
        page.write_bytes(b"png")
        return [page]


class BlogManagerTests(unittest.TestCase):
    def test_manager_baselines_old_feed_then_sends_only_new_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old_entry = parse_feed(SAMPLE_RSS, "https://rss.example.test/nogizaka", 10)["entries"][0]
            new_entry = dict(
                old_entry,
                id="blog-new",
                title="新しいブログ",
                images=[],
                image="",
                contentBlocks=[{"type": "text", "text": "新しい本文"}],
            )
            feed_results = [
                {"entries": [old_entry]},
                {"entries": [new_entry, old_entry]},
            ]
            sent = []
            config = {
                "watch": {
                    "translation": {
                        "enabled": True,
                        "provider": "deepseek",
                        "api_key": "secret",
                        "model": "test",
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

            def fetcher(_url, _limit):
                return feed_results.pop(0)

            manager = BlogRssManager(
                root=root,
                config_provider=lambda: config,
                target_provider=lambda: ["@channel"],
                sender=lambda entry, pages, target: sent.append((entry["id"], len(pages), target)) or 1,
                notification=lambda _message: None,
                feed_fetcher=fetcher,
                translator_factory=FakeTranslator,
                renderer_factory=FakeRenderer,
            )
            settings = manager.settings()
            manager._cycle(settings)
            self.assertEqual(sent, [])
            manager._cycle(settings)

            self.assertEqual(sent, [("blog-new", 1, "@channel")])
            self.assertEqual(manager.store.stats()["sent"], 1)
            self.assertEqual(manager.store.stats()["baseline"], 1)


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

    def test_renderer_exports_paginated_png(self):
        root = Path(__file__).resolve().parents[1]
        settings = BlogSettings(
            enabled=True,
            rss_urls=("https://rss.example.test/nogizaka",),
            poll_interval_seconds=300,
            auto_send=True,
            render_png=True,
            theme="official",
            page_width=1080,
            page_height=1440,
            translation=BlogTranslationSettings(True, "deepseek", "secret", "test"),
        )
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
