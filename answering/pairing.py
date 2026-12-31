"""Puts each line of a translation beside the line of the article it belongs to.

A translation service is told to keep the lines as they are, and mostly does.  Now and
then it makes one of two lines or two of one, and then the lines are matched by what
they have in common: names, numbers, signs, the same characters, and their length.
"""

from __future__ import annotations

import re
from collections import Counter
from functools import lru_cache


MARKER = re.compile(r"(\[IMAGE_\d+\])")
KANA = re.compile(r"[\u3040-\u30ff]")
SHORTER = 0.62  # Chinese needs about this much of the length of the Japanese
WAYS = ((1, 1, 0.0), (1, 2, 0.45), (2, 1, 0.45), (1, 0, 1.1), (0, 1, 1.1), (1, 3, 0.9), (3, 1, 0.9))


def pieces(text: str) -> list[str]:
    """The lines of a text without the empty ones; each picture is a line of its own."""
    return [
        piece.strip() for line in str(text or "").replace("\r", "").split("\n")
        for piece in MARKER.split(line) if piece.strip()
    ]


def is_picture(piece: str) -> bool:
    return bool(MARKER.fullmatch(piece))


def lines_of(text: str) -> list[str]:
    """What can be translated of it."""
    return [piece for piece in pieces(text) if not is_picture(piece)]


@lru_cache(maxsize=64)
def matched(original: str, translation: str) -> tuple[str, ...]:
    """For every line of the original what the translation says there; "" if that is said at another line.

    Nothing of the translation gets lost: what belongs to no line stays with the one before it.
    """
    ours, theirs = _sections(original), _sections(translation)
    same = [name for name, _ in ours] == [name for name, _ in theirs]
    if not same or any(bool(a) != bool(b) for (_, a), (_, b) in zip(ours, theirs)):
        ours, theirs = [("", lines_of(original))], [("", lines_of(translation))]
    return tuple(line for (_, a), (_, b) in zip(ours, theirs) for line in _aligned(a, b))


def composed(original: str, lines: list[str] | tuple[str, ...]) -> str:
    """The text again, with the lines of matched() in the places of the original ones."""
    waiting = iter(lines)
    written = []
    for line in str(original or "").replace("\r", "").split("\n"):
        found = [piece if is_picture(piece) else next(waiting, "") for piece in MARKER.split(line) if piece.strip()]
        if not line.strip() or any(found):
            written.append("\n".join(filter(None, found)))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(written)).strip()


def _sections(text: str) -> list[tuple[str, list[str]]]:
    """What is between the pictures, with the name of the picture before it."""
    found: list[tuple[str, list[str]]] = [("", [])]
    for piece in pieces(text):
        if is_picture(piece):
            found.append((piece, []))
        else:
            found[-1][1].append(piece)
    return found


def _aligned(ours: list[str], theirs: list[str]) -> list[str]:
    if len(ours) == len(theirs):
        return theirs
    if not ours:
        return []
    if not theirs:
        return [""] * len(ours)
    most, wide = len(ours) + 1, len(theirs) / len(ours)
    room = max(8, abs(len(ours) - len(theirs)) + 6)  # how far a line may be from where it is expected
    best: dict[tuple[int, int], tuple[float, int, int]] = {(0, 0): (0.0, 0, 0)}
    for i in range(most):
        middle = int(i * wide)
        for j in range(max(0, middle - room), min(len(theirs), middle + room) + 1):
            for a, b, price in WAYS:
                before = best.get((i - a, j - b))
                if before is None or (a == b == 0):
                    continue
                cost = before[0] + price + (_difference(tuple(ours[i - a:i]), tuple(theirs[j - b:j])) * (a + b) / 2 if a and b else 0)
                if (i, j) not in best or cost < best[i, j][0]:
                    best[i, j] = (cost, a, b)
    if (len(ours), len(theirs)) not in best:  # cannot happen as long as the room reaches the corner
        return [*theirs[:len(ours) - 1], "\n".join(theirs[len(ours) - 1:])] + [""] * (len(ours) - len(theirs))
    result = [""] * len(ours)
    i, j = len(ours), len(theirs)
    while i or j:
        _, a, b = best[i, j]
        if b:
            place = max(i - 1, 0)
            if a > 1:  # what has become one line stands at the most similar of them
                place = min(range(i - 1, i - a - 1, -1), key=lambda k: _difference((ours[k],), tuple(theirs[j - b:j])))
            result[place] = "\n".join(filter(None, ["\n".join(theirs[j - b:j]), result[place]]))
        i, j = i - a, j - b
    return result


@lru_cache(maxsize=4096)
def _difference(ours: tuple[str, ...], theirs: tuple[str, ...]) -> float:
    """From 0 for the same to about 2 for nothing in common."""
    a, b = "".join(ours), "".join(theirs)
    long, short = len(a) * SHORTER, len(b)
    length = abs(long - short) / max(long + short, 1)
    signs, other = Counter(char for char in b if not char.isspace()), Counter(char for char in a if not char.isspace())
    if not KANA.search(b):
        other = Counter({char: count for char, count in other.items() if not KANA.match(char)})
    common, all_of = sum((signs & other).values()), sum(signs.values()) + sum(other.values())
    return length + 1.2 * (1 - (2 * common / all_of if all_of else 0))
