"""Meet-and-greets: with whom, when, and what was said.

Everything here is written by the user and stays on this computer.
"""

from __future__ import annotations

import base64
import hashlib
import io
import re
import threading
import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from answering.basics import plain_name
from nogizaka_downloader import DownloadError, atomic_write_json, format_timestamp, load_json


# "cut" is a part that was left out; the text of a picture is its name.
SPEAKERS = ("me", "member", "staff", "thought", "cut", "picture")
MOST_LINES = 400
LONGEST_LINE = 1000
MEET_ID = re.compile(r"[0-9a-f]{12}")
PICTURE_ID = re.compile(r"[0-9a-f]{20}")
UNUSED = timedelta(days=1)  # until a picture that no report shows is removed
KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]")
STAGES = ("applied", "won", "lost")  # nothing at all is also possible
# Both as the user reads them on the ticket site, in Japanese time.
CLOCK = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
RESULT_NEWS = timedelta(days=2)
SIGN_UP = re.compile(r"[\w\-]{1,60}")  # an event of the ticket site, see fortune.py

# -- the events of the official schedule -----------------------------------

GREETING = r"(オンライン|リアル|全国)?\s*(?:ミート\s*[＆&]\s*グリート|ミーグリ)"
OTHERS = r"(?:(?:個別|全国|オンライン|リアル)?(?:握手会|お話し?会|サイン会|お見送り会|トーク会|チェキ会))"
MEETING = re.compile(rf"{GREETING}|{OTHERS}")
RECORD = re.compile(r"(\d+(?:st|nd|rd|th))\s*[^\s「『]{0,8}\s*[「『]([^」』]+)[」』]")


def is_meeting(title: str) -> bool:
    return bool(MEETING.search(title))


def short_event(title: str) -> str:
    """The official title without what is the same every time, such as
    "18thシングル『…』発売記念 forTUNE meets オンラインミート＆グリート（個別トーク会）"."""
    title = " ".join(title.split())
    found = re.search(GREETING, title) or MEETING.search(title)
    if not found:
        return title
    greeting = re.match(GREETING, found[0])
    kind = f"{greeting[1] or ''}ミーグリ" if greeting else found[0]
    record = RECORD.search(title)
    place = re.sub(r"^\s*(?:[（(][^）)]*[）)])?\s*", "", title[found.end():])
    parts = [f"{record[1]}「{record[2]}」{kind}" if record else kind, place if len(place) <= 24 else ""]
    return " ".join(part for part in parts if part)


# -- a conversation that was written down somewhere else -------------------

ROLES = {
    "me": "我 自分 僕 俺 私 ぼく おれ わたし わい ワイ me ファン オタク ヲタ 粉丝 本人",
    "staff": "工作人员 スタッフ staff 係員 係 剥がし 剥がしさん スタッフさん 运营 運営",
    "thought": "心里话 心声 内心 心の声 心",
}
KNOWN = {plain_name(word): role for role, words in ROLES.items() for word in words.split()}
LABELLED = re.compile(r"\s*([^\s「『：:（(][^「『：:]{0,15}?)\s*(?:([「『])|[：:])\s*(.*)", re.DOTALL)
LEFT_OUT = re.compile(r"[（(]?\s*(?:[.…・⋯]{2,}|…|中略|省略|略)\s*[）)]?")
LAUGHTER = re.compile(r"[（(](?:笑|爆笑|泣|汗|照)[）)]")


def split_talk(text: str, member: str, first: str = "me") -> list[dict[str, str]]:
    """Who said what, from lines such as "僕「こんにちは」" or "我：你好".

    Without any names the two are taken to speak in turns.
    """
    # Several of them in one line.
    text = re.sub(r"」[ \t\u3000]*(?=[^「『」』\n：:]{1,12}「)", "」\n", text.replace("\r\n", "\n"))
    rows = [line.strip() for line in text.split("\n") if line.strip()]
    names = [plain_name(found[1]) for row in rows if (found := LABELLED.fullmatch(row)) and not found[1].isdigit()]
    often, quoted = Counter(names), {
        plain_name(found[1]) for row in rows if (found := LABELLED.fullmatch(row)) and found[2]
    }
    own = plain_name(member)
    roles: dict[str, str] = {}
    strangers = []
    for name in dict.fromkeys(names):
        short = re.sub(r"(?:ちゃん|さん|くん|酱|桑)$", "", name)
        if name in KNOWN:
            roles[name] = KNOWN[name]
        elif own and short and (short in own or own in short):
            roles[name] = "member"
        elif name in quoted or often[name] > 1:
            strangers.append(name)
    # Nicknames: whoever is still missing, the fan first.
    missing = [role for role in ("me", "member") if role not in roles.values()]
    for name in strangers:
        roles[name] = missing.pop(0) if missing else "staff"

    lines: list[dict[str, str]] = []
    opened = ""
    turn = first
    for row in rows:
        found = LABELLED.fullmatch(row)
        role = roles.get(plain_name(found[1])) if found else None
        if role:
            opened = found[2] or ""
            lines.append({"who": role, "text": found[3]})
        elif LEFT_OUT.fullmatch(row):
            opened = ""
            lines.append({"who": "cut", "text": ""})
        elif not opened and row[0] in "（(" and row[-1] in "）)" and not LAUGHTER.fullmatch(row):
            lines.append({"who": "thought", "text": row[1:-1].strip()})
        elif not roles:
            lines.append({"who": turn, "text": row.strip("「」")})
            turn = "me" if turn == "member" else "member"
        elif lines and lines[-1]["who"] != "cut":
            lines[-1]["text"] = f"{lines[-1]['text']}\n{row}".strip()
        else:
            lines.append({"who": "thought", "text": row})
        # The closing mark, perhaps with a laugh behind it.
        if opened and (end := re.search(rf"{'」' if opened == '「' else '』'}\s*((?:{LAUGHTER.pattern})?)$", lines[-1]["text"])):
            lines[-1]["text"] = (lines[-1]["text"][:end.start()] + end[1]).strip()
            opened = ""
    return [line for line in lines if line["text"] or line["who"] == "cut"][:MOST_LINES]


# -- what is kept ----------------------------------------------------------

def _words(value: Any, longest: int, *, lines: bool = False) -> str:
    text = str(value or "").replace("\r\n", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text) if lines else " ".join(text.split())
    return text.strip()[:longest]


def _count(value: Any, most: int) -> int:
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return min(max(number, 0), most)


def cleaned(values: dict[str, Any]) -> dict[str, Any]:
    """A report as it may be saved; whatever does not fit is an error or left out."""
    member = _words(values.get("member"), 40)
    if not member:
        raise DownloadError("先选好见的是哪位成员")
    try:
        day = date.fromisoformat(str(values.get("day") or "")).isoformat()
    except ValueError as exc:
        raise DownloadError("日期不对") from exc
    lines = []
    for line in (values.get("lines") or [])[:MOST_LINES]:
        who = line.get("who")
        text = _words(line.get("text"), LONGEST_LINE, lines=True)
        if who not in SPEAKERS or not (text or who == "cut"):
            continue
        if who == "picture" and not PICTURE_ID.fullmatch(text):
            continue
        # What it means, and for a line in Japanese how it is read.
        more = {name: words for name in ("zh", "kana") if (words := _words(line.get(name), LONGEST_LINE, lines=True))}
        lines.append({"who": who, "text": "" if who == "cut" else text} | more)
    photo = str(values.get("photo") or "")
    return {
        "member": member, "day": day, "photo": photo if PICTURE_ID.fullmatch(photo) else "", "event": _words(values.get("event"), 160),
        "part": _count(values.get("part"), 20), "tickets": _count(values.get("tickets"), 999) or 1,
        "cost": _count(values.get("cost"), 99_999_999), "lines": lines, "note": _words(values.get("note"), 5000, lines=True),
    } | _plans(values)


def _plans(values: dict[str, Any]) -> dict[str, Any]:
    """What matters before the day: how the application went, and until when to pay."""
    stage = values.get("stage") if values.get("stage") in STAGES else ""
    clock = str(values.get("time") or "")
    plans = {
        "stage": stage, "time": clock if CLOCK.fullmatch(clock) else "", "paid": values.get("paid") is True,
        "result_at": _moment(values.get("result_at")), "pay_by": _moment(values.get("pay_by")),
    }
    # The round at the ticket site, which knows both of these times.
    sign_up = str(values.get("signup") or "")
    if stage and SIGN_UP.fullmatch(sign_up):
        plans |= {"signup": sign_up, "round": _words(values.get("round"), 20)}
    return {name: value for name, value in plans.items() if value}


def _moment(value: Any) -> str:
    """Such as "2026-12-28T23:00"."""
    try:
        return datetime.fromisoformat(str(value or "")).replace(tzinfo=None).isoformat(timespec="minutes")
    except ValueError:
        return ""


def in_words(meet: dict[str, Any]) -> str:
    """"（第2部 11:00）", as far as it is known."""
    known = " ".join(filter(None, (f"第{meet['part']}部" if meet.get("part") else "", meet.get("time", ""))))
    return f"（{known}）" if known else ""


def worth_telling(meet: dict[str, Any], now: datetime) -> tuple[str, str, str] | None:
    """What the user should hear about right now: a mark of its own, a title and the words.

    "now" is the time in Japan, without a zone.
    """
    member, stage = meet["member"], meet.get("stage", "")
    if stage == "won" and not meet.get("paid") and meet.get("pay_by"):
        left = datetime.fromisoformat(meet["pay_by"]) - now
        if timedelta(0) < left <= timedelta(hours=24):
            last = left <= timedelta(hours=3)
            hours, minutes = divmod(int(left.total_seconds()) // 60, 60)
            words = f"{hours} 小时" if hours else f"{max(minutes, 1)} 分钟"
            return (
                f"pay:{meet['pay_by']}:{'last' if last else 'day'}", "见面会还没付款",
                f"和{member}见面的券，还有 {words}截止付款（日本时间 {meet['pay_by'][11:]}）",
            )
    if stage == "applied" and meet.get("result_at"):
        since = now - datetime.fromisoformat(meet["result_at"])
        if timedelta(0) <= since <= RESULT_NEWS:
            return f"result:{meet['result_at']}", "抽选结果", f"{member}的见面会应该出结果了，去看看有没有当选"
    if stage not in ("applied", "lost") and date.fromisoformat(meet["day"]) - now.date() == timedelta(days=1):
        ready = any(line["who"] == "me" for line in meet["lines"])
        return (
            f"eve:{meet['day']}", "明天见面",
            f"明天和{member}见面{in_words(meet)}，{'想说的话再练一遍吧' if ready else '可以先写好想说的话'}",
        )
    return None


def merged(here: dict[str, Any], there: dict[str, Any]) -> dict[str, Any]:
    """Two copies of the file; the later change of a report counts."""
    both = dict(there)
    for meet_id, meet in here.items():
        if str(meet.get("changed", "")) >= str((both.get(meet_id) or {}).get("changed", "")):
            both[meet_id] = meet
    return both


COMING = ("id", "member", "day", "event", "part", "tickets", "photo", "stage", "time", "paid", "result_at", "pay_by")


def keep_jpeg(directory: Path, address: str) -> str:
    """Saves a picture as the page wrote it, "data:image/jpeg;base64,…"; gives back its id."""
    from PIL import Image

    try:
        data = base64.b64decode(address.partition("data:image/jpeg;base64,")[2], validate=True)
        with Image.open(io.BytesIO(data), formats=["JPEG"]) as picture:
            picture.verify()
    except (ValueError, OSError, SyntaxError) as exc:
        raise DownloadError("这张图片读不出来，请换一张") from exc
    picture_id = hashlib.sha256(data).hexdigest()[:20]
    path = directory / f"{picture_id}.jpg"
    directory.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(path)
    return picture_id


class Meets:
    def __init__(
        self, path: Path, pictures: Path, now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self.path = path
        self.pictures = pictures
        self.now = now
        self.lock = threading.RLock()

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self.path.is_file():
            return {}
        # A file that cannot be read must not be replaced by an empty one.
        try:
            saved = load_json(self.path)
        except (OSError, ValueError) as exc:
            raise DownloadError(f"见面会的记录读不出来：{self.path}") from exc
        return {key: meet for key, meet in saved.items() if isinstance(meet, dict)} if isinstance(saved, dict) else {}

    def list(self, service: str) -> list[dict[str, Any]]:
        """The latest first."""
        with self.lock:
            found = [meet for meet in self._load().values() if meet.get("service") == service]
        return sorted(found, key=lambda meet: (meet["day"], meet["part"], meet["created"]), reverse=True)

    def coming(self, service: str, first_day: str, last_day: str) -> list[dict[str, Any]]:
        return [
            {name: meet[name] for name in COMING if name in meet}
            for meet in reversed(self.list(service))
            if first_day <= meet["day"] <= last_day and meet.get("stage") != "lost"
        ]

    def save(self, service: str, values: dict[str, Any]) -> dict[str, Any]:
        meet = cleaned(values)
        meet_id = str(values.get("id") or "")
        if meet_id and not MEET_ID.fullmatch(meet_id):
            raise DownloadError("请求无效")
        meet_id = meet_id or uuid.uuid4().hex[:12]
        moment = format_timestamp(self.now())
        with self.lock:
            saved = self._load()
            created = str((saved.get(meet_id) or values).get("created") or moment)
            saved[meet_id] = {"id": meet_id, "service": service, **meet, "created": created, "changed": moment}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_json(self.path, saved)
            return saved[meet_id]

    def remove(self, meet_id: str) -> None:
        with self.lock:
            saved = self._load()
            if saved.pop(meet_id, None):
                atomic_write_json(self.path, saved)

    # ---------- pictures of the user's own choice ----------

    def keep_picture(self, address: str) -> str:
        with self.lock:
            return keep_jpeg(self.pictures, address)

    def picture(self, picture_id: str) -> Path:
        if not PICTURE_ID.fullmatch(picture_id):
            raise DownloadError("请求无效")
        return self.pictures / f"{picture_id}.jpg"

    def tidy(self) -> None:
        """Remove what no report shows any more; not at once, as it can still be taken back."""
        with self.lock:
            saved = self._load().values()
            if not saved or not self.pictures.is_dir():
                return
            used = {meet.get("photo") for meet in saved}
            used.update(line["text"] for meet in saved for line in meet["lines"] if line["who"] == "picture")
            for path in self.pictures.iterdir():
                if path.stem not in used and self.now().timestamp() - path.stat().st_mtime > UNUSED.total_seconds():
                    path.unlink(missing_ok=True)

    def translate(self, meet_id: str, translate: Callable[[list[str]], list[str]]) -> dict[str, Any]:
        """Add what is missing; lines without any Japanese stay as they are."""
        with self.lock:
            meet = self._load().get(meet_id)
        if not meet:
            raise DownloadError("找不到这篇记录")
        wanted = [line["text"] for line in meet["lines"] if not line.get("zh") and KANA.search(line["text"])]
        if not wanted:
            raise DownloadError("没有需要翻译的日文")
        found = dict(zip(wanted, translate(wanted)))
        return self._change_lines(
            meet_id, lambda line: line if line.get("zh") or not found.get(line["text"]) else line | {"zh": found[line["text"]]}
        )

    def _change_lines(self, meet_id: str, change: Callable[[dict[str, Any]], dict[str, Any]]) -> dict[str, Any]:
        """The user may go on writing meanwhile, so whoever changes a line goes by its words."""
        with self.lock:
            meet = self._load().get(meet_id)
            if not meet:
                raise DownloadError("找不到这篇记录")
            return self.save(meet["service"], meet | {"lines": [change(line) for line in meet["lines"]]})

    def prepare(self, meet_id: str, ask: Callable[[list[str], str], list[dict[str, str]]]) -> dict[str, Any]:
        """What the user is going to say, in Japanese and with how it is read.

        A line that is already in Japanese stays as it is; Chinese moves below the Japanese.
        """
        with self.lock:
            meet = self._load().get(meet_id)
        if not meet:
            raise DownloadError("找不到这篇记录")
        wanted = [line["text"] for line in meet["lines"] if line["who"] == "me" and not line.get("kana")]
        if not wanted:
            raise DownloadError("都已经有读音了" if meet["lines"] else "先写几句想说的话")
        found = dict(zip(wanted, ask(wanted, meet["member"])))

        def ready(line: dict[str, Any]) -> dict[str, Any]:
            answer = found.get(line["text"])
            if line["who"] != "me" or line.get("kana") or not answer:
                return line
            if KANA.search(line["text"]):
                return line | {"kana": answer["kana"], "zh": line.get("zh") or answer["zh"]}
            return line | {"text": answer["ja"], "kana": answer["kana"], "zh": line["text"]}

        return self._change_lines(meet_id, ready)
