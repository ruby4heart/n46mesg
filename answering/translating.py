"""Has a translation service turn blogs and news into Chinese, on whichever side they were read."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Callable, Iterable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import names
from .feeds import BlogRssError


# One answer of a translation service has room for about this much.
TRANSLATION_PART = 3500
# The page has the same words for what it sends to the service itself, see ui/tools.js.
STYLE = (
    "译文要像中文母语的人平时说话、写博客那样自然：先弄懂整句话的意思，再用中文里顺口的说法写出来，"
    "不要逐字对译，也不要照搬日语的语序和句式。撒娇、玩笑、口癖和语气词换成中文里相当的说法，"
    "语气的亲疏和原文一样。日语常常省略主语，看不出是谁时不要擅自写成“他”或“她”。"
    "颜文字、emoji、换行和段落保持原样。不要漏译，不要补充、解释或总结。"
)
KEEP_NAMES = (
    "专有名词一律照抄日文原文：人名和昵称、团体名、歌名、专辑名、节目名、电台名、舞台和影视作品名、杂志和写真集名、"
    "演唱会和活动名。不翻译、不音译、不改成简体字，也不要换成别人的名字；名字后面的ちゃん、さん、くん一起照抄。"
    "「」和『』里的内容，是作品名或节目名就照抄，是说的话就正常翻译。"
)


@dataclass(frozen=True)
class BlogTranslationSettings:
    enabled: bool
    provider: str
    api_key: str
    model: str


def word_rule(words: dict[str, str], text: str) -> str:
    """What the translator is told of the words of the user, only as far as it has to do with this text."""
    found = {word: meaning for word, meaning in words.items() if word in text}
    if not found:
        return ""
    return "下面这些词语固定这样翻译，比其他规则优先：" + _pairs(found)


def _pairs(words: dict[str, str]) -> str:
    return "；".join(f"「{word}」→「{meaning}」" for word, meaning in words.items()) + "。"


class Wording:
    """How texts of the members are put into Chinese, the same for messages, subtitles and articles."""

    def __init__(self, words: Callable[[], dict[str, str]] = dict, names: Callable[[], Iterable[str]] = tuple) -> None:
        self.words = words  # what the user wants to have translated in a certain way
        self.names = names  # what is not translated, besides the names known here

    def names_in(self, text: str) -> list[str]:
        return names.names_in(text, self.names(), self.words())

    def rules(self, text: str) -> str:
        words, found = self.words(), self.names_in(text)
        usual = {word: meaning for word, meaning in names.fan_words_in(text, found).items() if word not in words}
        return (
            STYLE + KEEP_NAMES
            + ("这次的原文里有这些专有名词，译文里必须一字不差地出现：" + "、".join(found) + "。" if found else "")
            + ("粉丝用语通常这样说（原文确实是这个意思时）：" + _pairs(usual) if usual else "")
            + word_rule(words, text)
        )

    def faithful(self, text: str, ask: Callable[[str], list[str]]) -> list[str]:
        """Ask for a translation, and once more if names have got lost on the way.

        `ask` gets what is to be added to the question.
        """
        found = self.names_in(text)
        first = [names.mended(found, line) for line in ask("")]
        missing = names.lost(found, "\n".join(first))
        if not missing:
            return first
        try:
            second = [names.mended(found, line) for line in ask(
                "上一次的译文把这些专有名词译掉或漏掉了，这次必须按原文写出来：" + "、".join(missing) + "。"
            )]
        except Exception:  # the first one is better than nothing
            return first
        better = len(names.lost(found, "\n".join(second))) < len(missing) and all(second[:1])
        return second if better else first


class ArticleTranslator:
    def __init__(self, settings: BlogTranslationSettings, wording: Wording | None = None) -> None:
        self.settings = settings
        self.wording = wording or Wording()

    @staticmethod
    def _json_object(value: str) -> dict[str, Any]:
        cleaned = value.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.I)
            cleaned = re.sub(r"\s*```$", "", cleaned)
        match = re.search(r"\{[\s\S]*\}", cleaned)
        if match:
            cleaned = match.group(0)
        try:
            decoded = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise BlogRssError("翻译 API 返回的正文不是有效 JSON") from exc
        if not isinstance(decoded, dict):
            raise BlogRssError("翻译 API 返回格式无效")
        return decoded

    def _request(self, url: str, payload: dict[str, Any], *, api_key: str | None = None) -> dict[str, Any]:
        key = api_key if api_key is not None else self.settings.api_key
        request = Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
                "User-Agent": "sakamichimsg-blog/1.0",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=120) as response:
                decoded = json.loads(response.read())
        except HTTPError as exc:
            try:
                detail = json.loads(exc.read()).get("error", {}).get("message", "")
            except (json.JSONDecodeError, AttributeError):
                detail = ""
            raise BlogRssError(f"翻译 API 请求失败：{detail or f'HTTP {exc.code}'}") from exc
        except URLError as exc:
            raise BlogRssError(f"无法连接翻译 API：{exc.reason}") from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise BlogRssError(f"翻译 API 返回无效内容：{exc}") from exc
        if not isinstance(decoded, dict):
            raise BlogRssError("翻译 API 返回格式无效")
        return decoded

    def translate_entries(
        self,
        entries: list[dict[str, Any]],
        target_language: str = "简体中文",
        tone_style: str = "自然、亲切、忠实",
        more: str = "",
    ) -> list[dict[str, str]]:
        if not entries:
            return []
        if not self.settings.api_key:
            raise BlogRssError("还没有保存翻译服务的 API Key，请先到“设置 → 翻译”填写")
        compact = [
            {
                "id": str(entry.get("id", "")),
                "member": str(entry.get("member") or entry.get("feedTitle") or "乃木坂46")[:80],
                "title": str(entry.get("title", ""))[:300],
                "published": str(entry.get("published", ""))[:80],
                "body": str(
                    entry.get("contentTextMarked")
                    or entry.get("contentText")
                    or entry.get("summary")
                    or ""
                ),
                "sourceUrl": str(entry.get("link", ""))[:500],
            }
            for entry in entries[:12]
        ]
        system = (
            "把下面每篇日文偶像博客或官方新闻分别翻译成简体中文，不要合并不同文章。"
            + self.wording.rules("\n".join(f"{item['title']}\n{item['body']}" for item in compact))
            + more
            + "[IMAGE_1] 等图片占位符必须原样保留并单独成行。\n"
            "member 必须从输入原样复制，不得翻译或改写。\n"
            '只输出 JSON：{"posts":[{"id":"...","member":"...","titleZh":"...","bodyZh":"..."}]}。'
        )
        user = json.dumps(
            {"targetLanguage": target_language[:40], "toneStyle": tone_style[:80], "posts": compact},
            ensure_ascii=False,
        )
        provider = self.settings.provider
        if provider == "openai":
            decoded = self._request(
                "https://api.openai.com/v1/responses",
                {
                    "model": self.settings.model,
                    "store": False,
                    "input": [
                        {"role": "system", "content": [{"type": "input_text", "text": system}]},
                        {"role": "user", "content": [{"type": "input_text", "text": user}]},
                    ],
                    "text": {"format": {"type": "json_object"}},
                },
            )
            output_text = str(decoded.get("output_text", ""))
            if not output_text:
                for output in decoded.get("output", []):
                    if not isinstance(output, dict):
                        continue
                    for content in output.get("content", []):
                        if isinstance(content, dict) and content.get("type") == "output_text":
                            output_text += str(content.get("text", ""))
        else:
            endpoint = (
                "https://api.deepseek.com/chat/completions"
                if provider == "deepseek"
                else "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
            )
            decoded = self._request(
                endpoint,
                {
                    "model": self.settings.model,
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": user},
                    ],
                    "response_format": {"type": "json_object"},
                    "stream": False,
                },
            )
            try:
                output_text = str(decoded["choices"][0]["message"]["content"])
            except (KeyError, IndexError, TypeError) as exc:
                raise BlogRssError("翻译 API 返回格式无效") from exc
        parsed = self._json_object(output_text)
        posts = parsed.get("posts", [])
        if not isinstance(posts, list):
            raise BlogRssError("翻译 API 没有返回博客数组")
        original_members = {item["id"]: item["member"] for item in compact}
        result: list[dict[str, str]] = []
        for item in posts:
            if not isinstance(item, dict):
                continue
            item_id = str(item.get("id", ""))
            result.append(
                {
                    "id": item_id,
                    "member": original_members.get(item_id, str(item.get("member", ""))),
                    "titleZh": str(item.get("titleZh", "")).strip(),
                    "bodyZh": str(item.get("bodyZh", "")).strip(),
                }
            )
        return result

    def translate_article(self, entry: dict[str, Any]) -> dict[str, str]:
        """One article, in several requests if it is a long one."""
        parts = _text_parts(str(entry.get("contentTextMarked") or entry.get("contentText") or ""))
        answers = []
        title = str(entry.get("title", ""))
        for part in parts or [""]:

            def ask(more: str) -> list[str]:
                asked = entry | {"contentTextMarked": part, "contentText": part}
                posts = self.translate_entries([asked], **({"more": more} if more else {}))
                answer = posts[0] if posts else {}
                if part and not answer.get("bodyZh"):
                    raise BlogRssError("翻译服务没有返回中文正文")
                return [answer.get("bodyZh", ""), answer.get("titleZh", "")]

            answers.append(self.wording.faithful(f"{title}\n{part}", ask))
        return {
            "id": str(entry.get("id", "")), "member": str(entry.get("member") or entry.get("feedTitle") or ""),
            "titleZh": answers[0][1], "bodyZh": "\n\n".join(body for body, _ in answers).strip(),
        }


def _text_parts(text: str, limit: int = TRANSLATION_PART) -> list[str]:
    """Cut between paragraphs where possible."""
    parts: list[str] = []
    for paragraph in re.split(r"(?<=\n)\n+", text.strip()):
        paragraph = paragraph.strip()
        while len(paragraph) > limit:
            cut = max(paragraph.rfind("\n", limit // 2, limit), paragraph.rfind("。", limit // 2, limit)) + 1
            cut = cut or limit
            parts.append(paragraph[:cut].strip())
            paragraph = paragraph[cut:].strip()
        if parts and len(parts[-1]) + len(paragraph) + 2 <= limit:
            parts[-1] = f"{parts[-1]}\n\n{paragraph}"
        elif paragraph:
            parts.append(paragraph)
    return parts
