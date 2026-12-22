import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import server
from nogizaka_downloader import DownloadError
from telegram_templates import (
    DEFAULT_TEMPLATE_SETTINGS,
    TelegramTemplateSettings,
    normalize_template_settings,
    render_telegram_template,
)


class TelegramTemplateEngineTests(unittest.TestCase):
    def context(self, **overrides):
        value = {
            "member_name": "测试成员",
            "published_at": "7/17 11:30",
            "translated_text": "今天参加了拍摄。",
            "original_text": "今日は撮影でした。",
            "message_type": "文字",
            "service_name": "乃木坂46",
            "media_count": "0",
            "message_id": "20260717",
        }
        value.update(overrides)
        return value

    def test_default_template_is_bilingual_and_translation_first(self):
        rendered = render_telegram_template(
            DEFAULT_TEMPLATE_SETTINGS,
            self.context(),
            media=False,
        )

        self.assertIn("【测试成员】", rendered)
        self.assertIn("译：今天参加了拍摄。", rendered)
        self.assertIn("原文：\n今日は撮影でした。", rendered)
        self.assertLess(rendered.index("译："), rendered.index("原文："))

    def test_empty_or_hidden_values_remove_their_condition_blocks(self):
        settings = TelegramTemplateSettings(
            text_template=(
                "{member_name}\n"
                "{{#timestamp}}时间 {published_at}\n{{/timestamp}}"
                "{{#translation}}中文 {translated_text}\n{{/translation}}"
                "{{#original}}原文 {original_text}{{/original}}"
            ),
            media_template=DEFAULT_TEMPLATE_SETTINGS.media_template,
            show_translation=False,
            show_timestamp=False,
        )
        rendered = render_telegram_template(settings, self.context(), media=False)

        self.assertEqual(rendered, "测试成员\n原文 今日は撮影でした。")
        self.assertNotIn("中文", rendered)
        self.assertNotIn("时间", rendered)

    def test_media_template_and_media_condition_are_selected(self):
        settings = TelegramTemplateSettings(
            text_template="文字 {message_type}",
            media_template="{{#media}}附件 {message_type} {media_count}{{/media}}",
        )
        rendered = render_telegram_template(
            settings,
            self.context(message_type="视频", media_count="1"),
            media=True,
        )

        self.assertEqual(rendered, "附件 视频 1")

    def test_unknown_variable_condition_and_nesting_are_rejected(self):
        invalid_templates = (
            "{unknown_value}",
            "{{#unknown}}内容{{/unknown}}",
            "{{#translation}}没有结束",
            "{{#translation}}{{#original}}嵌套{{/original}}{{/translation}}",
        )
        for value in invalid_templates:
            with self.subTest(value=value), self.assertRaises(DownloadError):
                normalize_template_settings({"text_template": value})

    def test_server_message_text_uses_explicit_template_without_config_read(self):
        settings = TelegramTemplateSettings(
            text_template="{service_name}|{member_name}|{message_id}|{original_text}",
            media_template="{message_type}",
        )
        text = server.telegram_message_text(
            {
                "id": 46,
                "type": "text",
                "text": "おはよう",
                "published_at": "2026-07-17T03:30:00Z",
            },
            "成员A",
            "nogizaka",
            settings,
        )

        self.assertEqual(text, "乃木坂46|成员A|46|おはよう")


class TelegramTemplateConfigTests(unittest.TestCase):
    def write_config(self, directory):
        path = Path(directory) / "config.local.json"
        path.write_text(
            json.dumps(
                {
                    "telegram": {
                        "bot_token": "123456789:" + "A" * 30,
                        "targets": [{"chat_id": "@example_channel", "enabled": True}],
                        "notification_targets": ["100000001"],
                        "report_targets": ["100000001"],
                        "protect_content": True,
                    },
                    "watch": {},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return path

    def test_save_preserves_secret_and_returns_safe_status(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_config(directory)
            settings = {
                "enabled": True,
                "text_template": "成员：{member_name}",
                "media_template": "媒体：{message_type}",
                "show_original": False,
                "show_translation": True,
                "show_timestamp": False,
            }
            with patch.object(server, "LOCAL_CONFIG_PATH", path):
                result = server.save_telegram_template(settings)

            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["telegram"]["message_template"], settings)
            self.assertTrue(saved["telegram"]["bot_token"].startswith("123456789:"))
            self.assertEqual(result["test_target"], "100000001")
            self.assertNotIn("bot_token", result)
            self.assertNotIn("123456789", json.dumps(result, ensure_ascii=False))

    def test_test_message_only_uses_first_personal_report_target(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.write_config(directory)
            with (
                patch.object(server, "LOCAL_CONFIG_PATH", path),
                patch.object(server, "send_telegram_text", return_value=1) as sender,
            ):
                result = server.send_telegram_template_test(
                    DEFAULT_TEMPLATE_SETTINGS.public(),
                    "photo",
                )

            self.assertEqual(result["target"], "100000001")
            self.assertEqual(result["api_calls"], 1)
            args = sender.call_args.args
            self.assertEqual(args[1], "100000001")
            self.assertNotEqual(args[1], "@example_channel")
            self.assertIn("【推送模板测试】", args[2])


if __name__ == "__main__":
    unittest.main()
