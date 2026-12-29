"""Several photos on one picture, one below the other in the order of the article.

A robot may only send a few messages at once, and each has room for one picture.
The photos stay whole and are only made smaller, never cut.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Sequence

WIDTH = 1080  # of a photo, as wide as the screen of a phone
GAP = 12
IN_ONE_COLUMN = 4  # with more photos there are two next to each other
MOST_PIXELS = 20_000_000  # QQ shows a picture as a file from 20 MB on, and this stays far below


def shared_out(count: int, places: int) -> list[int]:
    """How many photos go into each picture, so that all of them have a place."""
    places = max(1, min(count, places))
    return [count // places + (number < count % places) for number in range(places)] if count else []


def readable(photo: bytes | Path) -> bool:
    from PIL import Image

    try:
        with Image.open(io.BytesIO(photo) if isinstance(photo, bytes) else photo) as picture:
            picture.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return False
    return True


def _rows(count: int) -> list[int]:
    if count <= IN_ONE_COLUMN:
        return [1] * count
    return [2] * (count // 2) if count % 2 == 0 else [*[2] * ((count - 3) // 2), 3]


def sheet(photos: Sequence[bytes | Path]) -> bytes:
    """All photos on one picture.  They have to be readable."""
    from PIL import Image, ImageOps  # AstrBot has it as well

    sources = [io.BytesIO(photo) if isinstance(photo, bytes) else photo for photo in photos]
    shapes = []
    for source in sources:
        with Image.open(source) as picture:
            turned = picture.getexif().get(0x0112, 1) >= 5
            shapes.append(picture.size[::-1] if turned else picture.size)
    rows, start = [], 0
    for size in _rows(len(sources)):
        rows.append(range(start, start + size))
        start += size
    width = WIDTH if len(rows[0]) == 1 else 2 * WIDTH + GAP

    def heights(width: int) -> list[int]:
        found = []
        for row in rows:
            height = (width - GAP * (len(row) - 1)) / sum(shapes[index][0] / shapes[index][1] for index in row)
            # A small picture is not blown up.
            found.append(max(1, round(min(height, shapes[row[0]][1]) if len(row) == 1 else height)))
        return found

    pixels = width * sum(heights(width))
    if pixels > MOST_PIXELS:
        width = int(width * (MOST_PIXELS / pixels) ** 0.5)
    tall = heights(width)
    paper = Image.new("RGB", (width, sum(tall) + GAP * (len(rows) - 1)), "white")
    top = 0
    for row, height in zip(rows, tall):
        sizes = [max(1, round(shapes[index][0] / shapes[index][1] * height)) for index in row]
        left = max(0, (width - sum(sizes) - GAP * (len(row) - 1)) // 2)
        for index, wide in zip(row, sizes):
            with Image.open(sources[index]) as picture:
                picture.draft("RGB", (wide, height))
                picture = ImageOps.exif_transpose(picture).convert("RGBA")
                picture = picture.resize((wide, height), Image.Resampling.LANCZOS)
                paper.paste(picture, (left, top), picture)
            left += wide + GAP
        top += height + GAP
    buffer = io.BytesIO()
    paper.save(buffer, "JPEG", quality=88)
    return buffer.getvalue()
