"""How the translation services are asked, without asking one."""

import json
import unittest
from unittest.mock import patch

from answering import translating
from answering.feeds import BlogRssError
from answering.translating import ArticleTranslator, BlogTranslationSettings, chat, model_now

POST = {"id": "blog-1", "member": "井上 和", "title": "夜明け", "contentText": "おはよう"}


def answer(title="破晓", body="早上好"):
    return json.dumps({"posts": [{"id": "blog-1", "member": "x", "titleZh": title, "bodyZh": body}]}, ensure_ascii=False)


class ServiceTests(unittest.TestCase):
    def translator(self, *answers, provider="deepseek", model="", base_url="", key="sk-geheim"):
        self.asked, left = [], list(answers)
        translator = ArticleTranslator(BlogTranslationSettings(True, provider, key, model_now(provider, model), base_url))

        def request(url, payload, **_):
            self.asked.append((url, payload))
            found = left.pop(0)
            if isinstance(found, Exception):
                raise found
            return {"choices": [{"message": {"content": found}}]}

        translator._request = request
        return translator

    def test_deepseek_is_asked_without_thinking(self):
        done = self.translator(answer()).translate_article(POST)
        self.assertEqual((done["titleZh"], done["bodyZh"]), ("破晓", "早上好"))
        (url, payload), = self.asked
        self.assertEqual((url, payload["model"]), ("https://api.deepseek.com/chat/completions", "deepseek-flash"))
        self.assertEqual(payload["thinking"], {"type": "disabled"})
        self.assertEqual(payload["response_format"], {"type": "json_object"})

    def test_a_blank_answer_is_asked_for_again(self):
        self.assertEqual(self.translator("", answer()).translate_article(POST)["titleZh"], "破晓")
        self.assertEqual(len(self.asked), 2)

    def test_models_that_are_gone(self):
        self.assertEqual(model_now("deepseek", "deepseek-chat"), "deepseek-flash")
        self.assertEqual(model_now("deepseek", "deepseek-v4-pro"), "deepseek-v4-pro")
        self.assertEqual(model_now("openai", ""), translating.MODELS["openai"])

    def test_another_server_that_speaks_the_same_way(self):
        url, payload = chat("https://api.example.test/v1/", "glm", [])
        self.assertEqual(url, "https://api.example.test/v1/chat/completions")
        self.assertNotIn("thinking", payload)
        refused = translating.Refused(400, "HTTP 400")
        self.translator(refused, answer(), base_url="https://api.example.test/v1", model="glm").translate_article(POST)
        self.assertIn("response_format", self.asked[0][1])
        self.assertNotIn("response_format", self.asked[1][1])
        with self.assertRaises(BlogRssError):  # but a wrong key stays wrong
            self.translator(translating.Refused(401, "HTTP 401"), base_url="https://api.example.test/v1").translate_article(POST)

    def test_somebody_else_may_be_asked(self):
        asked = []

        def other(system, user):
            asked.append((system, json.loads(user)))
            return answer()

        settings = BlogTranslationSettings(True, "deepseek", "", "")
        with patch.object(ArticleTranslator, "answer", side_effect=AssertionError):
            self.assertEqual(ArticleTranslator(settings, None, other).translate_article(POST)["bodyZh"], "早上好")
        self.assertEqual(asked[0][1]["posts"][0]["title"], "夜明け")
        with self.assertRaisesRegex(BlogRssError, "API Key"):
            ArticleTranslator(settings).translate_article(POST)


if __name__ == "__main__":
    unittest.main()
