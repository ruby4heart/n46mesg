"""Has a translation service turn blogs and news into Chinese, on whichever side they were read."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable, Iterable
from urllib.parse import urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from . import lists, names
from .feeds import BlogRssError
from .glossary import Glossary, from_words
from .people import in_chinese


DEEPSEEK = "https://api.deepseek.com"
MODELS = {"openai": "gpt-5.4-mini", "deepseek": "deepseek-flash", "gemini": "gemini-2.5-flash"}  # unless the user names one
RETIRED = {"deepseek-chat", "deepseek-reasoner", "deepseek-v4-flash"}  # by July 2026; they are not answered any more
SERVERS = {"deepseek": DEEPSEEK, "gemini": "https://generativelanguage.googleapis.com/v1beta/openai"}
# One answer of a translation service has room for about this much.
TRANSLATION_PART = 3500
# The page has the same words for what it sends to the service itself, see ui/tools.js.
MOST_WAYS = 3  # to say a nickname, besides the plain ones
STYLE = (
    "译文要像中文母语的人平时说话、写博客那样自然：先弄懂整句话的意思，再用中文里顺口的说法写出来，"
    "不要逐字对译，也不要照搬日语的语序和句式。撒娇、玩笑、口癖和语气词换成中文里相当的说法，"
    "语气的亲疏和原文一样。日语常常省略主语，看不出是谁时不要擅自写成“他”或“她”。"
    "颜文字、emoji、换行和段落保持原样。不要漏译，不要补充、解释或总结。"
)
GOOD_WORDS = (
    "用词要规范：用普通读者都懂的标准中文词，除了专有名词，不把日语的汉字词原样搬过来，也不要音译，不要夹进原文没有的英文，不用和原文无关的网络流行语。"
    "アイドル是“偶像”，不是“爱豆”。中文粉丝已经通用的说法可以照用，"
    "比如ファンサ是“饭撒”，センター是“C位”，完売是“完售”，千秋楽是“千秋乐”。语气照样可以活泼、亲切。"
)
KEEP_NAMES = (
    "专有名词一律照抄日文原文：人的姓名、团体名、歌名、专辑名、节目名、电台名、舞台和影视作品名、杂志和写真集名、"
    "演唱会和活动名。不翻译、不音译、不改成简体字，也不要换成别人的名字；名字后面的さん、くん一起照抄。"
    "「」和『』里的内容，是作品名或节目名就照抄，是说的话就正常翻译。"
    "爱称和带ちゃん的叫法不照抄，译成中文粉丝平时的叫法，比如“某某酱”“小某某”：看语境挑读起来最顺的一种，"
    "亲昵、撒娇、开玩笑、本人自称，口气都要对得上，同一个人在同一篇里前后一致。"
    "只有在说明一个爱称怎么来的、请大家以后这样叫的时候，才写出日文，后面用括号注上中文。"
)
# What a service writes in English now and then.  What is put right besides is in the
# dictionary, "proper" in glossary.json, so that it can be changed without a new version.
ENGLISH = {"里 ?center": "第二排中央", "(?<=[一-鿿]) ?center(?! ?[a-z])": "C位"}


@dataclass(frozen=True)
class BlogTranslationSettings:
    enabled: bool
    provider: str
    api_key: str
    model: str
    base_url: str = ""  # of another service that understands the same questions


def model_now(provider: str, model: Any) -> str:
    """The model to use, also for a name that was saved long ago."""
    model = str(model or "").strip()
    return MODELS[provider] if not model or model in RETIRED else model


def chat(server: str, model: str, messages: list[dict[str, str]]) -> tuple[str, dict[str, Any]]:
    """The address and the question for a service of the kind that has "/chat/completions"."""
    server = server.rstrip("/")
    payload = {"model": model, "messages": messages, "response_format": {"type": "json_object"}, "stream": False}
    if (urlsplit(server).hostname or "").endswith("deepseek.com"):
        payload["thinking"] = {"type": "disabled"}  # a translation only gets slower and dearer by it
    return server if server.endswith("/chat/completions") else f"{server}/chat/completions", payload


def word_rule(words: dict[str, str]) -> str:
    """What the translator is told of the words of the user."""
    return "下面这些词语固定这样翻译，比其他规则优先：" + _pairs(words) if words else ""


@lru_cache(maxsize=2)
def _wrong(now: lists.Lists) -> tuple[re.Pattern[str], list[str]]:
    """The longest first: 双爱豆 before 爱豆."""
    words = {re.escape(word): now.proper[word] for word in sorted(now.proper, key=len, reverse=True)} | ENGLISH
    return re.compile("|".join(f"({word})" for word in words), re.I), list(words.values())


def _pairs(words: dict[str, str]) -> str:
    return "；".join(f"「{word}」→「{meaning}」" for word, meaning in words.items()) + "。"


def glossary_of(service: dict[str, Any]) -> Glossary:
    """The dictionary as the program has sent it; one before 2.0 only sent the words of the user."""
    if isinstance(saved := service.get("glossary"), dict):
        names = saved.get("names")
        return Glossary(saved.get("own") or (), saved.get("hidden") or (), names if isinstance(names, dict) else None)
    return Glossary(from_words(service.get("words")))


class Wording:
    """How texts of the members are put into Chinese, the same for messages, subtitles and articles."""

    def __init__(
        self, glossary: Callable[[], Glossary] = names.usual_glossary, names: Callable[[], Iterable[str]] = tuple
    ) -> None:
        self.glossary = glossary  # the dictionary, with what the user has changed
        self.names = names  # what is not translated, besides the names known here

    def names_in(self, text: str) -> list[str]:
        return names.names_in(text, self.names(), self.glossary())

    def rules(self, text: str) -> str:
        glossary = self.glossary()
        found = names.look(text, self.names(), glossary)

        def said(nickname: str, member: str) -> str:
            name = "".join(member.split())
            words = dict.fromkeys((*in_chinese(member, nickname, glossary.names.get(name, "")), *glossary.fitting(name)[:MOST_WAYS]))
            return f"{name}，可以译成{'、'.join(words)}"

        called = "；".join(
            f"{nickname}是{'，或者是'.join(said(nickname, member) for member in members)}"
            for nickname, members in found.nicknames.items() if members
        )
        return (
            STYLE + GOOD_WORDS + KEEP_NAMES
            + ("这次的原文里有这些专有名词，译文里必须一字不差地出现：" + "、".join(found.names) + "。" if found.names else "")
            + (f"这次的原文里有这些成员的爱称（说的确实是人时）：{called}。" if called else "")
            + ("粉丝用语通常这样说（原文确实是这个意思时）：" + _pairs(found.usual) if found.usual else "")
            + word_rule(found.own)
        )

    def proper(self, translation: str) -> str:
        """Put right what is never said like that, unless the user has put it into the dictionary."""
        wrong, meanings = _wrong(lists.now())
        if not wrong.search(translation):
            return translation
        wanted = " ".join(self.glossary().words.values()).casefold()

        def said(match: re.Match[str]) -> str:
            return match[0] if match[0].strip().casefold() in wanted else meanings[match.lastindex - 1]

        return wrong.sub(said, translation)

    def faithful(self, text: str, ask: Callable[[str], list[str]]) -> list[str]:
        """Ask for a translation, and once more if names have got lost on the way.

        `ask` gets what is to be added to the question.
        """
        found = self.names_in(text)
        first = [names.mended(found, self.proper(line)) for line in ask("")]
        missing = names.lost(found, "\n".join(first))
        if not missing:
            return first
        try:
            second = [names.mended(found, self.proper(line)) for line in ask(
                "上一次的译文把这些专有名词译掉或漏掉了，这次必须按原文写出来：" + "、".join(missing) + "。"
            )]
        except Exception:  # the first one is better than nothing
            return first
        better = len(names.lost(found, "\n".join(second))) < len(missing) and all(second[:1])
        return second if better else first


class Refused(BlogRssError):
    """The service has answered, but with an error."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class ArticleTranslator:
    def __init__(
        self, settings: BlogTranslationSettings, wording: Wording | None = None,
        ask: Callable[[str, str], str] | None = None,
    ) -> None:
        self.settings = settings
        self.wording = wording or Wording()
        self.asked = ask  # gets the rules and the text, and gives back what another service says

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
                "User-Agent": "Mozilla/5.0",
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
            raise Refused(exc.code, f"翻译 API 请求失败：{detail or f'HTTP {exc.code}'}") from exc
        except URLError as exc:
            raise BlogRssError(f"无法连接翻译 API：{exc.reason}") from exc
        except (OSError, json.JSONDecodeError) as exc:
            raise BlogRssError(f"翻译 API 返回无效内容：{exc}") from exc
        if not isinstance(decoded, dict):
            raise BlogRssError("翻译 API 返回格式无效")
        return decoded

    def answer(self, system: str, user: str) -> str:
        """What the service says, as text."""
        service = self.settings
        if service.provider == "openai" and not service.base_url:
            decoded = self._request(
                "https://api.openai.com/v1/responses",
                {
                    "model": service.model,
                    "store": False,
                    "input": [
                        {"role": "system", "content": [{"type": "input_text", "text": system}]},
                        {"role": "user", "content": [{"type": "input_text", "text": user}]},
                    ],
                    "text": {"format": {"type": "json_object"}},
                },
            )
            said = str(decoded.get("output_text", "")) or "".join(
                str(content.get("text", ""))
                for output in decoded.get("output", []) if isinstance(output, dict)
                for content in output.get("content", [])
                if isinstance(content, dict) and content.get("type") == "output_text"
            )
            return said.strip()
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        url, payload = chat(service.base_url or SERVERS[service.provider], service.model, messages)
        try:
            decoded = self._request(url, payload)
        except Refused as exc:
            if exc.status not in {400, 422} or not service.base_url or DEEPSEEK in url:
                raise
            # Not every service knows how to be asked for JSON, but all are told to write it.
            decoded = self._request(url, {name: value for name, value in payload.items() if name != "response_format"})
        try:
            return str(decoded["choices"][0]["message"]["content"] or "").strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise BlogRssError("翻译 API 返回格式无效") from exc

    def translate_entries(
        self,
        entries: list[dict[str, Any]],
        target_language: str = "简体中文",
        tone_style: str = "自然、亲切、忠实",
        more: str = "",
    ) -> list[dict[str, str]]:
        if not entries:
            return []
        if not (self.settings.api_key or self.asked):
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
        # A service in JSON mode sometimes answers with nothing at all.
        ask = self.asked or self.answer
        output_text = ask(system, user) or ask(system, user)
        if not output_text:
            raise BlogRssError("翻译 API 返回了空白内容，请稍后再试")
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
