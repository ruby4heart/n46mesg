"""The menu below a private chat with the robot in QQ, and its panel of commands.

QQ knows one menu per robot, which can only be replaced as a whole, and several
panels.  Buttons and panels that somebody else made are kept as they are.
https://bot.q.qq.com/wiki/develop/api-v2/server-inter/menu-panel/
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Callable
from urllib.parse import quote

from answering.basics import COMMAND
from nogizaka_downloader import DownloadError


OLD_COMMAND = "/坂道"  # for a plugin up to 1.4, and on buttons that were made for one
REMARK = "sakamichimsg"  # by this name the panels are found again
MOST_BUTTONS, MOST_BELOW = 10, 5
WIDEST_BUTTON, WIDEST_BELOW, WIDEST_COMMAND, WIDEST_NOTE = 10, 14, 14, 30
SCOPES = ("c2c", "group")
Item = dict[str, Any]
Ask = Callable[..., dict[str, Any]]  # method, route and maybe a body

MESSAGES = (
    ("今天", "今天"), ("昨天", "昨天"), ("最新 5 条", "最新 5"), ("最近三天", "3天"), ("那年今天", "那年今天"),
)
BLOGS = (
    ("最新一篇", "博客"), ("今天的博客", "博客 今天"), ("昨天的博客", "博客 昨天"),
    ("本周的博客", "博客 本周"), ("最近 10 篇", "博客 10篇"),
)
MEDIA = (
    ("最新照片", "照片 3张"), ("今天的照片", "照片 今天"), ("昨天的照片", "照片 昨天"),
    ("最新视频", "视频"), ("最新语音", "语音"),
)
NEWS = (
    ("最新新闻", "新闻"), ("本周的新闻", "新闻 本周"), ("今天的日程", "日程 今天"),
    ("明天的日程", "日程 明天"), ("两周内日程", "日程"),
)
HELP = (("怎么查", "帮助"), ("搜索消息", "搜索 "), ("成员名单", "成员"), ("订阅新消息", "订阅"), ("接收状态", "状态"))
# A click writes the name itself, so it has to be a command.
PANEL = (
    ("最新", "最新一条消息"),
    ("今天", "今天的全部消息"),
    ("昨天", "昨天的全部消息"),
    ("照片", "最新一张照片"),
    ("语音", "最新一条语音"),
    ("视频", "最新一段视频"),
    ("博客", "最新一篇博客的全文和照片"),
    ("今天博客", "今天更新的博客"),
    ("本周博客", "这一周的博客标题"),
    ("博客最早", "后面写上名字，看第一篇博客"),
    ("打包", "加名字和月份，照片做成ZIP"),
    ("新闻", "官方新闻标题"),
    ("日程", "两周内的播出、截止和演出"),
    ("那年今天", "往年今天的消息"),
    ("搜索", "后面写上要找的词"),
    ("更多", "接着看没发完的部分"),
    ("成员", "能查哪些成员"),
    ("订阅", "申请接收新消息"),
    ("只看", "后面写名字，只收这几位的"),
    ("帮助", "名字、日期、条数怎么写"),
)


def width(text: str) -> int:
    """The way QQ counts: one for a Latin letter, two for a Chinese one."""
    return sum(1 if ord(letter) < 0x100 else 2 for letter in text)


def _button(name: str, command: str) -> Item:
    return {"type": "send_message", "name": name, "send_message": f"{COMMAND} {command}"}


def _group(name: str, below: list[Item]) -> Item:
    return {"type": "menu", "name": name, "sub_menu_items": below}


def _members(names: list[str]) -> list[Item]:
    """One button each, and the way to all others if there are too many."""
    shown = names if len(names) <= MOST_BELOW else names[: MOST_BELOW - 1]
    buttons = []
    for name in shown:
        label = whole = "".join(name.split())
        while width(label) > WIDEST_BELOW:
            label = label[:-1]
        buttons.append(_button(label, f"最新 {whole} 5"))
    return [*buttons, *([_button("全部成员", "成员")] if len(names) > len(shown) else [])]


def named(items: list[Item], command: str) -> list[Item]:
    """The same for a plugin that listens to another name."""
    return json.loads(json.dumps(items).replace(json.dumps(COMMAND)[1:-1] + " ", json.dumps(command)[1:-1] + " "))


def buttons(members: dict[str, list[str]]) -> list[Item]:
    """The menu for the members of each group, the most important first."""
    everybody = [name for names in members.values() for name in names]
    if len(everybody) <= MOST_BELOW:
        groups = [_group("成员", _members(everybody))] if everybody else []
    else:
        groups = [_group(group.removesuffix("46"), _members(names)) for group, names in members.items() if names]
    return [
        _group("消息", [_button(*entry) for entry in MESSAGES]),
        *groups,
        _group("博客", [_button(*entry) for entry in BLOGS]),
        _group("照片语音", [_button(*entry) for entry in MEDIA]),
        _group("新闻日程", [_button(*entry) for entry in NEWS]),
        _button("接着看", "更多"),
        _group("帮助", [_button(*entry) for entry in HELP]),
    ]


def commands() -> list[Item]:
    return [{"type": "command", "name": f"{COMMAND} {name}", "desc": note} for name, note in PANEL]


def fingerprint(wanted: list[Item], command: str = COMMAND) -> str:
    """Tells whether the menu in QQ is still the one that would be made now."""
    return hashlib.sha256(json.dumps([wanted, named(commands(), command)], ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _plain(item: Item) -> Item:
    """Without the empty fields that QQ adds, some of which it would not take back."""
    found = {name: value for name, value in item.items() if value not in (None, False, "", [], {})}
    if below := found.get("sub_menu_items"):
        found["sub_menu_items"] = [_plain(entry) for entry in below]
    return found


def _is_ours(item: Item) -> bool:
    if below := item.get("sub_menu_items"):
        return all(_is_ours(entry) for entry in below)
    return str(item.get("send_message") or "").startswith((COMMAND, OLD_COMMAND))


def _change_menu(ask: Ask, wanted: list[Item]) -> int:
    """Put these buttons where ours were, and give back how many others there are."""
    now = [_plain(item) for item in (ask("GET", "/v2/menu").get("menu") or {}).get("items") or []]
    others = [item for item in now if not _is_ours(item)]
    place = next((index for index, item in enumerate(now) if _is_ours(item)), len(now))
    before = sum(not _is_ours(item) for item in now[:place])
    new = [*others[:before], *wanted, *others[before:]]
    if len(new) > MOST_BUTTONS:
        raise DownloadError(
            f"机器人的菜单里已经有另外 {len(others)} 个按钮，加上这 {len(wanted)} 个，超过了 QQ 的上限 {MOST_BUTTONS} 个"
        )
    if new != now:
        ask("PUT", "/v2/menu", {"menu": {"items": new}})
    return len(others)


def _our_panels(ask: Ask, scope: str) -> list[dict[str, Any]]:
    found, cursor = [], ""
    for _ in range(3):  # there can be 20 panels at most
        page = ask("GET", f"/v2/panels?scope={scope}&limit=50" + (f"&cursor={quote(cursor, safe='')}" if cursor else ""))
        found += [record for record in page.get("records") or [] if (record.get("panel") or {}).get("remark") == REMARK]
        cursor = str(page.get("next_cursor") or "")
        if not cursor or page.get("is_end"):
            break
    return found


def _change_panels(ask: Ask, wanted: list[Item]) -> None:
    panel = {"items": wanted, "remark": REMARK}
    for scope in SCOPES:
        kept, *spare = _our_panels(ask, scope) or [None]
        if kept is None:
            if wanted:
                ask("POST", "/v2/panels", {"scope": scope, "target_type": "all", "panel": panel})
            continue
        if not wanted:
            spare = [kept, *spare]
        elif [_plain(item) for item in kept["panel"].get("items") or []] != wanted:
            ask("PUT", f"/v2/panels/{kept['panel_id']}", {"panel": panel})
        for record in spare:
            ask("DELETE", f"/v2/panels/{record['panel_id']}")


def put_up(ask: Ask, wanted: list[Item], command: str = COMMAND) -> int:
    """Make the menu and the panels; the buttons of others that were kept are counted."""
    others = _change_menu(ask, wanted)
    try:
        _change_panels(ask, named(commands(), command))
    except DownloadError as exc:
        raise DownloadError(f"私聊的菜单已经放好，指令面板没有成功：{exc}") from exc
    return others


def take_down(ask: Ask) -> int:
    others = _change_menu(ask, [])
    _change_panels(ask, [])
    return others
