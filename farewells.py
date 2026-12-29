"""Finds out from the official news that a member is leaving, and until when their pages are open.

Both groups announce it the same way: first "○○ 卒業のお知らせ", and later when the
blog is closed and until when the messages can still be subscribed to.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any

from history import japan_day
from mentioned_dates import DATE, find_dates
from answering.basics import plain_name

# Directly behind the name: "過去の卒業メンバーの振替" says nothing about anybody.
# The title is compared in the form of plain_name(), so these words are written that way too.
WORDS = "|".join(map(plain_name, ("クローズ", "活動終了", "活動辞退", "契約解除", "契約終了")))
LEAVING = re.compile(rf"[^。！!「]{{0,20}}?(?:{plain_name('卒業')}(?!メンバ|生)|{WORDS})")
CLOSING = re.compile(r"クローズ|閉鎖|閲覧(?:が)?(?:でき|出来)なく")
SUBSCRIPTION = re.compile(r"(?:新規|購読|トーク|メッセージ).{0,40}(?:終了|締め?切)")
LAST_DAY = re.compile(rf"{DATE.pattern}\s*(?:をもって|をもちまして|付けで|付で|に).{{0,30}}卒業")
KINDS = ("last", "message", "blog")
# Without any date nobody is reminded for ever.
STILL_NEWS = timedelta(days=200)


def leaving_in(title: str, names: Iterable[str]) -> list[str]:
    """Who of these members the title says goodbye to."""
    plain = plain_name(unicodedata.normalize("NFKC", title))
    found = []
    for name in names:
        wanted = plain_name(name)
        place = plain.find(wanted) if len(wanted) > 1 else -1
        if place >= 0 and LEAVING.match(plain[place + len(wanted):]):
            found.append(name)
    return found


def last_dates(text: str, published: str) -> dict[str, dict[str, str]]:
    """What ends when, as far as the text says so."""
    found: dict[str, dict[str, str]] = {}
    for sentence in re.split(r"[。\n]", unicodedata.normalize("NFKC", text)):
        for kind, sign in (("last", LAST_DAY), ("message", SUBSCRIPTION), ("blog", CLOSING)):
            match = sign.search(sentence)
            if kind in found or not match:
                continue
            dates = find_dates(match[0] if kind == "last" else sentence, published)
            if dates:
                found[kind] = {"day": dates[0]["day"], "time": dates[0]["time"]}
    return found


def find_farewells(news: Iterable[dict[str, Any]], names: Iterable[str], today: str) -> list[dict[str, Any]]:
    """The members who are leaving, with what the news have said about it so far.

    "news" are articles with entry_id, title, text and published_at.
    """
    names = list(names)
    members: dict[str, dict[str, Any]] = {}
    for article in sorted(news, key=lambda item: item["published_at"]):
        for name in leaving_in(article["title"], names):
            day = japan_day(article["published_at"])
            member = members.setdefault(name, {"name": name, "announced": day, "dates": {}})
            # The latest announcement is the right one.
            member["dates"] |= last_dates(article["text"], day)
            member.update(entry_id=article["entry_id"], title=article["title"], told=day)
    current = []
    for member in members.values():
        ends = [found["day"] for kind, found in member["dates"].items() if kind != "message"]
        until = max(ends, default=f"{date.fromisoformat(member['told']) + STILL_NEWS}")
        if until >= today:
            member["until"] = member["dates"].get("blog", {}).get("day", "")
            current.append(member)
    return sorted(current, key=lambda member: (member["until"] or "9999", member["announced"]))
