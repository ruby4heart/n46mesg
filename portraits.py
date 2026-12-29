"""The official photo (公式照) a member had when a blog post was written.

The official sites put today's photo next to every post, however old it is.  So
the program collects the photos, each with the time it was in use:

* Hinatazaka gives every new photo an address of its own, and the old ones stay
  on its server.  assets/portraits.json lists the addresses known so far.
* Nogizaka puts a new photo in place of the old one.  What has been replaced is
  only found in the web archive, if a copy was made at that time.  Until January
  2022 the photos of its old site were at an address made of the member's name.
* From now on the program looks once a day and keeps every photo itself.
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import re
import threading
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from email.message import Message
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app_paths import RESOURCE_ROOT
from history import japan_day
from answering.basics import plain_name
from nogizaka_downloader import atomic_write_json, load_json


LISTS = {
    "nogizaka": "https://www.nogizaka46.com/s/n46/api/list/member",
    "hinatazaka": "https://www.hinatazaka46.com/s/official/search/artist",
}
PICTURES = {
    "nogizaka": "https://www.nogizaka46.com/images/46/{0}/{1}.jpg",
    "hinatazaka": "https://cdn.hinatazaka46.com/images/14/{0}/{1}/800_800_102400.jpg",
}
PROFILES = {
    "nogizaka": "https://www.nogizaka46.com/s/n46/artist/{0}",
    "hinatazaka": "https://www.hinatazaka46.com/s/official/artist/{0}",
}
GENERATION = re.compile(r"\s*([一二三四五六七八九1-9])期生\s*")
ARCHIVE = "https://web.archive.org/web/{0:%Y%m%d%H%M%S}id_/{1}"
# Every copy the archive has of one address, with a digest of what was there.
COPIES = "https://web.archive.org/cdx/search/cdx?"
OLD_SITE = "img.nogizaka46.com/www/member/img/{0}_prof.jpg"
BETWEEN_COPIES = 2.5  # seconds; the archive shuts out whoever asks for too much at once
KNOWN = "assets/portraits.json"
ADDRESS = re.compile(r"(?:nogizaka46\.com/images/46|hinatazaka46\.com/images/14)/([0-9a-f]{3})/([0-9a-f]{29})\b")
LOOK_AGAIN = timedelta(days=1)
FACES_AGAIN = timedelta(days=7)
TRY_AGAIN = timedelta(minutes=30)
# New photos come every four months.  Two that are closer have none in between.
CLOSE = timedelta(days=100)
EDGE = 720
SIZE_LIMIT = 12 * 1024 * 1024

Fetcher = Callable[..., tuple[bytes, Message]]


def fetch(url: str, *, only_headers: bool = False, timeout: int = 30) -> tuple[bytes, Message]:
    request = Request(
        url, method="HEAD" if only_headers else "GET", headers={"User-Agent": "Mozilla/5.0 (sakamichimsg)"},
    )
    with urlopen(request, timeout=timeout) as response:
        data = response.read(SIZE_LIMIT + 1)
        if len(data) > SIZE_LIMIT:
            raise ValueError("文件太大")
        return data, response.headers


def moment(value: Any) -> datetime | None:
    """A time in either of the ways feeds and servers write it."""
    for read in (lambda text: datetime.fromisoformat(text.replace("Z", "+00:00")), parsedate_to_datetime):
        try:
            found = read(value.strip())
        except (AttributeError, TypeError, ValueError, IndexError, OverflowError):
            continue
        return found if found.tzinfo else found.replace(tzinfo=UTC)
    return None


def key_of(address: str) -> str:
    """Names one photo, whichever size its address asks for."""
    found = ADDRESS.search(address)
    return found[1] + found[2] if found else ""


def service_of_link(link: str) -> str:
    return next((service for service in LISTS if f"{service}46.com" in link), "")


def generation(words: Any) -> str:
    """"二期生" of one site and "2期生" of the other look the same here."""
    found = GENERATION.fullmatch(str(words or ""))
    return f"{'一二三四五六七八九'.find(found[1]) + 1 or found[1]}期生" if found else ""


def read_list(service: str, page: str) -> list[dict[str, Any]]:
    """Name, reading, generation and photo of every member in the list of the official site."""
    if service == "nogizaka":
        rows = [
            (
                row.get("name"), row.get("kana"), row.get("img"), row.get("graduation") != "YES",
                generation(row.get("cate")), row.get("code"),
            )
            for row in json.loads(page[page.find("{"):page.rfind("}") + 1])["data"]
        ]
    else:
        rows = []
        heading = ""
        for item in re.split(r'(?=<li class="p-member__item"|<h2 class="c-page-subtitle)', page)[1:]:
            if item.startswith("<h2"):
                heading = generation(re.sub(r"<[^>]*>", "", item.partition("</h2>")[0]))
                continue
            number = re.match(r'<li class="p-member__item"[^>]*data-member="(\d+)"', item)
            name, kana, picture = (
                html.unescape(part[1]).strip() if (part := re.search(pattern, item)) else ""
                for pattern in (r'c-member__name">([^<]*)<', r'c-member__kana">([^<]*)<', r'<img src="([^"]+)"')
            )
            rows.append((name, kana, picture, True, heading, number[1] if number else ""))
    found: dict[str, dict[str, Any]] = {}
    for name, kana, picture, active, since, number in rows:
        # One page lists everybody several times, and not always with the reading.
        if name and key_of(str(picture or "")):
            known = found.get(name, {})
            found[name] = {
                "name": str(name),
                "kana": known.get("kana") or str(kana or ""),
                "key": known.get("key") or key_of(str(picture)),
                "active": active,
                "generation": known.get("generation") or since,
                "profile": PROFILES[service].format(number) if re.fullmatch(r"\d+", str(number)) else "",
            }
    return list(found.values())


@dataclass(frozen=True)
class Photo:
    key: str
    since: datetime
    seen: datetime  # the last day it is known to have been in use

    @property
    def id(self) -> str:
        return f"{self.key}-{self.since:%Y%m%d}"


def in_use_until(photos: list[Photo], index: int) -> datetime:
    """Up to when a photo surely was the current one."""
    photo = photos[index]
    if index + 1 < len(photos) and photos[index + 1].since - photo.seen <= CLOSE:
        return photos[index + 1].since
    return photo.seen


def choose(photos: list[Photo], when: datetime) -> tuple[Photo, bool]:
    """The photo of that time and True, or else the closest one and False."""
    def distance(index: int) -> timedelta:
        until = in_use_until(photos, index)
        return max(photos[index].since - when, when - until, timedelta(0))

    # At the very moment of a change the newer one counts.
    best = min(reversed(range(len(photos))), key=distance)
    return photos[best], not distance(best)


# "さいとう あすか" was saitouasuka there: every kana as it is typed, long vowels included.
_KANA = dict(zip(
    "あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわをん"
    "がぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽ",
    "a i u e o ka ki ku ke ko sa shi su se so ta chi tsu te to na ni nu ne no ha hi fu he ho ma mi mu me mo "
    "ya yu yo ra ri ru re ro wa wo n ga gi gu ge go za ji zu ze zo da ji zu de do ba bi bu be bo pa pi pu pe po".split(),
))
_OWN_SPELLING = {"くりすてぃー": "christie"}


def old_site_name(kana: str) -> str:
    """What the old site of Nogizaka called a member in its addresses, "" if that cannot be told."""
    word = "".join(chr(ord(sign) - 0x60) if "ァ" <= sign <= "ヶ" else sign for sign in kana if not sign.isspace())
    for special, spelled in _OWN_SPELLING.items():
        word = word.replace(special, spelled)
    out, twice = "", False
    for index, sign in enumerate(word):
        if sign in "ゃゅょ":
            out = (out[:-1] if out.endswith(("shi", "chi", "ji")) else f"{out[:-1]}y") + "auo"["ゃゅょ".index(sign)]
        elif sign == "っ":
            twice = True
        elif sign in _KANA or sign.isascii():
            letters = _KANA.get(sign, sign)
            out, twice = out + (letters[0] if twice else "") + letters, False
        else:
            return ""
    return out


def _look_of(data: bytes) -> bytes:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as picture:
        return picture.convert("L").resize((12, 15)).tobytes()


def _height(data: bytes) -> int:
    from PIL import Image

    with Image.open(io.BytesIO(data)) as picture:
        return picture.height


def same_picture(one: bytes, other: bytes) -> bool:
    """The same photo is saved anew now and then, a little larger or smaller."""
    pairs = list(zip(_look_of(one), _look_of(other)))
    return sum(abs(first - second) for first, second in pairs) / len(pairs) < 3


def _small(data: bytes) -> bytes:
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as picture:
        picture = ImageOps.exif_transpose(picture).convert("RGB")
        picture.thumbnail((EDGE, EDGE))
        buffer = io.BytesIO()
        picture.save(buffer, "JPEG", quality=88, optimize=True, progressive=True)
    return buffer.getvalue()


def merged_index(here: dict[str, Any], there: dict[str, Any]) -> dict[str, Any]:
    """What this computer knows together with what a backup knows."""
    members = dict(here.get("members") or {})
    for name, other in (there.get("members") or {}).items():
        member = members.get(name)
        if not member:
            members[name] = {**other, "active": False}  # until the next look at the list
            continue
        known = {(row["key"], row["since"][:10]) for row in member["photos"]}
        rows = [row for row in other["photos"] if (row["key"], row["since"][:10]) not in known]
        members[name] = member | {"photos": [*member["photos"], *rows]}
    return here | {"members": members}


class Portraits:
    def __init__(
        self, root: Path, fetcher: Fetcher = fetch, now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.folder = Path(root) / "downloads" / "portraits"
        self.fetcher = fetcher
        self.now = now
        self.lock = threading.RLock()
        self.pauses: dict[str, datetime] = {}  # what did not answer, and when to ask again
        self.checking: dict[str, threading.Lock] = {}  # one for each member
        self.traces: dict[str, dict[str, Any]] = {}  # looking for all old photos of a member
        self.rest = BETWEEN_COPIES
        with (RESOURCE_ROOT / KNOWN).open(encoding="utf-8") as file:
            table = json.load(file)
        self.known_names = {plain_name(name): name for name in table}
        self.known = {
            plain_name(name): [Photo(key, moment(since), moment(seen)) for since, seen, key in rows]
            for name, rows in table.items()
        }

    # ---------- what is known ----------

    def _index(self, service: str) -> dict[str, Any]:
        try:
            index = load_json(self.folder / f"{service}.json")
        except (OSError, ValueError):
            index = None
        return index if isinstance(index, dict) and isinstance(index.get("members"), dict) else {"members": {}}

    def _write(self, service: str, index: dict[str, Any]) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.folder / f"{service}.json", index)

    def _photos(self, service: str, name: str, index: dict[str, Any]) -> list[Photo]:
        found = {photo.id: photo for photo in self.known.get(name, [])} if service == "hinatazaka" else {}
        for row in index["members"].get(name, {}).get("photos", []):
            photo = Photo(row["key"], moment(row["since"]), moment(row["seen"]))
            other = found.get(photo.id)
            found[photo.id] = replace(photo, seen=max(photo.seen, other.seen)) if other else photo
        return sorted(found.values(), key=lambda photo: photo.since)

    @staticmethod
    def _note(member: dict[str, Any], photo: Photo) -> bool:
        """Remember when a photo was in use; True if it is a new one."""
        for row in member.setdefault("photos", []):
            if (row["key"], moment(row["since"]).date()) == (photo.key, photo.since.date()):
                row["seen"] = max(moment(row["seen"]), photo.seen).isoformat()
                return False
        member["photos"].append(
            {"key": photo.key, "since": photo.since.isoformat(), "seen": photo.seen.isoformat()}
        )
        return True

    def number(self, service: str, name: str) -> str:
        """The number a member has on the official site, "" for whoever is not in its list."""
        member = self._index(service)["members"].get(plain_name(name)) or {}
        return next(iter(re.findall(r"\d+$", str(member.get("profile") or ""))), "")

    def _paused(self, what: str) -> bool:
        until = self.pauses.get(what)
        return until is not None and self.now() < until

    # ---------- the official sites ----------

    def look(self, service: str, *, again: bool = False) -> dict[str, Any]:
        """Read who is in the list of the site, at most once a day or if asked to."""
        with self.lock:
            index, now = self._index(service), self.now()
            looked = moment(index.get("looked"))
            # Earlier versions of the program did not write down the generation.
            whole = all("generation" in member for member in index["members"].values() if member.get("active"))
            if (looked and not again and whole and now - looked < LOOK_AGAIN) or self._paused(service):
                return index
            try:
                rows = read_list(service, self.fetcher(LISTS[service])[0].decode("utf-8", "replace"))
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                rows = []
            if not rows:  # no net, or the site looks different now
                self.pauses[service] = now + TRY_AGAIN
                return index
            present = set()
            for row in rows:
                name = plain_name(row["name"])
                present.add(name)
                index["members"].setdefault(name, {"photos": []}).update(row)
            for name, member in index["members"].items():
                member["active"] = name in present and member["active"]
            index["looked"] = now.isoformat()
            self._write(service, index)
            return index

    def _check(self, service: str, name: str) -> None:
        """See whether the photo of a member is still the same, and keep it if not."""
        with self.lock:
            one = self.checking.setdefault(f"{service}/{name}", threading.Lock())
        # Those of several members may be fetched at the same time.
        with one:
            member, now = self._index(service)["members"].get(name), self.now()
            if not member or not member.get("key") or self._paused(f"{service}/{name}"):
                return
            key, address = member["key"], PICTURES[service].format(member["key"][:3], member["key"][3:])
            try:
                begun = moment(self.fetcher(address, only_headers=True)[1]["Last-Modified"])
                same = [row for row in member["photos"] if row["key"] == key]
                if not begun:
                    begun = moment(same[-1]["since"]) if same else now
                photo = Photo(key, begun, now)
                if not self._file(service, photo.id).is_file():
                    self._save(service, photo.id, self.fetcher(address)[0])
            except (OSError, ValueError):
                self.pauses[f"{service}/{name}"] = now + TRY_AGAIN
                return
            with self.lock:
                index = self._index(service)
                self._note(index["members"][name], photo)
                index["members"][name]["checked"] = now.isoformat()
                self._write(service, index)

    def _file(self, service: str, photo_id: str) -> Path:
        return self.folder / service / f"{photo_id}.jpg"

    def _save(self, service: str, photo_id: str, data: bytes) -> None:
        path, small = self._file(service, photo_id), _small(data)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_bytes(small)
        temporary.replace(path)

    # ---------- the web archive ----------

    def _search_archive(self, service: str, name: str, when: datetime) -> None:
        """Look for what the site showed on that day; nothing about the user is sent."""
        what = f"archive/{name}/{when:%Y%m%d}"
        if self._paused("archive") or self._paused(what):
            return
        self.pauses[what] = self.now() + LOOK_AGAIN
        try:
            if service == "nogizaka":
                key = self._index(service)["members"][name]["key"]
                address = PICTURES[service].format(key[:3], key[3:])
                data, headers = self.fetcher(ARCHIVE.format(when, address), timeout=20)
                taken = moment(headers["Memento-Datetime"])
                if not taken:
                    return
                begun = moment(headers["X-Archive-Orig-Last-Modified"]) or taken
                photo = Photo(key, min(begun, taken), taken)
                self._save(service, photo.id, data)
                found = {name: photo}
            else:
                page, headers = self.fetcher(ARCHIVE.format(when, LISTS[service]), timeout=20)
                taken = moment(headers["Memento-Datetime"])
                if not taken:
                    return
                found = {
                    plain_name(row["name"]): Photo(row["key"], taken, taken)
                    for row in read_list(service, page.decode("utf-8", "replace"))
                }
        except HTTPError as exc:
            if exc.code != 404:  # 404: nothing was kept at all
                self.pauses["archive"] = self.now() + TRY_AGAIN
            return
        except OSError:
            self.pauses["archive"] = self.now() + TRY_AGAIN
            return
        except (ValueError, KeyError, TypeError):
            return
        with self.lock:
            index = self._index(service)
            for found_name, photo in found.items():
                member = index["members"].setdefault(found_name, {"photos": [], "active": False})
                older = [
                    row for row in self._photos(service, found_name, index)
                    if row.key == photo.key and row.since <= photo.since
                ]
                self._note(member, replace(older[-1], seen=max(older[-1].seen, photo.seen)) if older else photo)
            self._write(service, index)

    # ---------- everything the archive has of one member ----------

    def _addresses(self, name: str, person: dict[str, Any]) -> list[str]:
        """Where the photo of a member of Nogizaka was over the years."""
        old = old_site_name(str(person.get("kana") or ""))
        key = str(person.get("key") or "")
        return [
            *([OLD_SITE.format(old)] if old else []),
            *([PICTURES["nogizaka"].format(key[:3], key[3:])] if key else []),
        ]

    def trace(self, name: str) -> dict[str, Any]:
        """Start to look for every photo Nogizaka has replaced; the answer is how far it is."""
        name = plain_name(name)
        with self.lock:
            running = self.traces.get(name)
            if running and running["state"] == "running":
                return running
            state = self.traces[name] = {"state": "running", "done": 0, "total": 0, "found": 0}
        threading.Thread(target=self._trace, args=(name, state), name="sakamichimsg-portraits", daemon=True).start()
        return state

    def _trace(self, name: str, state: dict[str, Any]) -> None:
        try:
            person = self.look("nogizaka")["members"].get(name)
            if not person:
                raise ValueError("官网的名单里没有这位成员")
            copies = [
                (moment_of, address, digest, last)
                for address in self._addresses(name, person)
                for digest, (moment_of, last) in self._copies(address).items()
            ]
            known = {row.get("digest") for row in person["photos"]}
            copies = sorted(copy for copy in copies if copy[2] not in known)
            state["total"] = len(copies)
            for first, address, digest, last in copies:
                state["found"] += self._take_copy(name, address, digest, first, last)
                state["done"] += 1
            with self.lock:
                index = self._index("nogizaka")
                index["members"][name]["traced"] = self.now().isoformat()
                self._write("nogizaka", index)
            state["state"] = "done"
        except (OSError, ValueError) as exc:
            words = str(exc) if type(exc) is ValueError and str(exc)[:1] > "\u3000" else ""
            state.update(state="failed", trouble=words or "网页存档（web.archive.org）现在连不上，过一会儿再试")

    def _copies(self, address: str) -> dict[str, tuple[datetime, datetime]]:
        """When each picture was at this address, by its digest: the first and the last copy."""
        question = {"url": address, "output": "json", "fl": "timestamp,digest", "filter": "statuscode:200", "limit": "3000"}
        rows = json.loads(self.fetcher(COPIES + urlencode(question), timeout=60)[0] or b"[]")
        found: dict[str, tuple[datetime, datetime]] = {}
        for stamp, digest in rows[1:]:
            when = datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
            first, last = found.get(digest, (when, when))
            found[digest] = (min(first, when), max(last, when))
        return found

    def _take_copy(self, name: str, address: str, digest: str, first: datetime, last: datetime) -> bool:
        """Keep one picture of the archive; False if it is one that is here already."""
        time.sleep(self.rest)
        try:
            data, headers = self.fetcher(ARCHIVE.format(first, address), timeout=40)
            small = _small(data)
        except HTTPError as exc:
            if exc.code == 404:
                return False
            raise
        except (SyntaxError, ValueError):  # something else than a picture was kept
            return False
        begun = min(moment(headers["X-Archive-Orig-Last-Modified"]) or first, first)
        key = key_of(address) or hashlib.md5(digest.encode("ascii"), usedforsecurity=False).hexdigest()
        with self.lock:
            index = self._index("nogizaka")
            member = index["members"][name]
            rows = member.setdefault("photos", [])
            for row in rows:
                path = self._file("nogizaka", Photo(row["key"], moment(row["since"]), first).id)
                if path.is_file() and same_picture(path.read_bytes(), small):
                    # Seen once more, at another address or in another size.
                    row["seen"] = max(moment(row["seen"]), last).isoformat()
                    row.setdefault("digest", digest)
                    if _height(small) > _height(path.read_bytes()):
                        path.write_bytes(small)
                    self._write("nogizaka", index)
                    return False
            # Not from before the last time its predecessor was seen.
            before = [moment(row["seen"]) for row in rows if moment(row["seen"]) <= first]
            photo = Photo(key, max([begun, *before]), last)
            self._save("nogizaka", photo.id, data)
            if self._note(member, photo):
                rows[-1]["digest"] = digest
            self._write("nogizaka", index)
            return True

    # ---------- questions ----------

    def of(self, member: str, published: str, link: str = "", *, search: bool = False) -> dict[str, Any] | None:
        """The photos of whoever wrote a post, and which one belongs to it.

        "search" also asks the web archive if nothing here is from that time.
        """
        name, now = plain_name(member), self.now()
        when = min(moment(published) or now, now)
        service = service_of_link(link)
        for service in [service] if service else LISTS:
            index = self.look(service)
            person = index["members"].get(name, {})
            photos = self._photos(service, name, index)
            if not person and not photos:
                continue
            checked = moment(person.get("checked"))
            if person.get("key") and (not checked or now - checked >= LOOK_AGAIN or when > checked):
                if checked and when > checked:
                    self.look(service, again=True)  # the photo may have got a new address
                self._check(service, name)
                index = self._index(service)
                photos = self._photos(service, name, index)
            if search and not (photos and choose(photos, when)[1]):
                self._search_archive(service, name, when)
                index = self._index(service)
                photos = self._photos(service, name, index)
            if not photos:
                return None
            chosen, exact = choose(photos, when)
            person = index["members"].get(name, {})
            return {
                "service": service, "name": person.get("name") or member, "kana": person.get("kana", ""),
                "generation": person.get("generation", ""), "profile": person.get("profile", ""),
                "chosen": chosen.id, "exact": exact,
                "photos": [
                    {"id": photo.id, "since": japan_day(photo.since.isoformat())} for photo in photos
                ],
                # What else there may be to find, and how far the search for it is.
                "traceable": service == "nogizaka" and bool(person.get("name")),
                "traced": japan_day(str(person.get("traced") or "")), "trace": self.traces.get(name),
            }
        return None

    def people(self, service: str) -> list[dict[str, Any]]:
        """Everybody in the list of the site; those who left come last."""
        members = self.look(service)["members"]
        found = [
            {"name": person["name"], "kana": person.get("kana", ""), "active": bool(person.get("active"))}
            for person in members.values() if person.get("name")
        ]
        if service == "hinatazaka":  # its list only has those of today
            found += [
                {"name": name, "kana": "", "active": False}
                for plain, name in self.known_names.items() if not members.get(plain, {}).get("name")
            ]
        return sorted(found, key=lambda person: (not person["active"], person["kana"]))

    def file(self, service: str, photo_id: str) -> Path | None:
        """The picture itself; those of the old days are fetched when they are wanted."""
        found = re.fullmatch(r"([0-9a-f]{3})([0-9a-f]{29})-\d{8}", photo_id)
        if service not in LISTS or not found:
            return None
        path = self._file(service, photo_id)
        if path.is_file():
            return path
        if service == "nogizaka":
            return None  # there is another photo at that address by now
        try:
            self._save(service, photo_id, self.fetcher(PICTURES[service].format(found[1], found[2]))[0])
        except (OSError, ValueError):
            return None
        return path

    def face(self, member: str, day: str) -> Path | None:
        """Like picture_for, but a photo that was looked up in the last days is good enough."""
        name, when = plain_name(member), min(moment(day) or self.now(), self.now())
        for service in LISTS:
            index = self._index(service)
            checked = moment(index["members"].get(name, {}).get("checked"))
            photos = self._photos(service, name, index)
            if photos and checked and self.now() - checked < FACES_AGAIN:
                return self.file(service, choose(photos, when)[0].id)
        return self.picture_for(member, day)

    def picture_for(self, member: str, published: str, link: str = "") -> Path | None:
        found = self.of(member, published, link)
        return self.file(found["service"], found["chosen"]) if found else None

    def keep_all(self, stopped: Callable[[], bool] = lambda: False) -> None:
        """Once a day: save the photos in use before the sites replace them."""
        for service in LISTS:
            for name, member in self.look(service)["members"].items():
                if stopped() or self._paused(service):
                    break
                checked = moment(member.get("checked"))
                if member.get("active") and (not checked or self.now() - checked >= LOOK_AGAIN):
                    self._check(service, name)
