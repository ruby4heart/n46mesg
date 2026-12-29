"""Several photos on one picture, for a robot that may only send a few messages."""

import importlib.util
import io
import unittest

from answering import sheets

WITH_PILLOW = importlib.util.find_spec("PIL") is not None
COLOURS = ["red", "lime", "blue", "yellow", "magenta", "cyan", "black", "gray", "orange", "purple"]


def photo(colour="red", size=(300, 400), kind="PNG", **options):
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", size, colour).save(buffer, kind, **options)
    return buffer.getvalue()


def looked_at(data):
    from PIL import Image

    return Image.open(io.BytesIO(data)).convert("RGB")


def near(one, other):
    return all(abs(a - b) < 40 for a, b in zip(one, other))


class SharingTests(unittest.TestCase):
    def test_every_photo_has_a_place(self):
        for count in range(0, 60):
            for places in range(1, 6):
                shares = sheets.shared_out(count, places)
                self.assertEqual(sum(shares), count)
                self.assertLessEqual(len(shares), places)
                self.assertTrue(all(shares))
                self.assertLessEqual(max(shares, default=0) - min(shares, default=0), 1)
        self.assertEqual(sheets.shared_out(3, 4), [1, 1, 1])
        for count in range(1, 60):
            self.assertEqual(sum(sheets._rows(count)), count)


@unittest.skipUnless(WITH_PILLOW, "needs Pillow")
class SheetTests(unittest.TestCase):
    def test_a_few_are_below_each_other_in_order(self):
        found = looked_at(sheets.sheet([photo(colour, (1500, 2000)) for colour in COLOURS[:3]]))
        self.assertEqual(found.size, (1080, 3 * 1440 + 2 * sheets.GAP))
        for number, colour in enumerate([(255, 0, 0), (0, 255, 0), (0, 0, 255)]):
            for y in (10, 1430):  # none of it is cut off
                self.assertTrue(near(found.getpixel((540, number * (1440 + sheets.GAP) + y)), colour))

    def test_many_are_next_to_each_other(self):
        from PIL import ImageColor

        found = looked_at(sheets.sheet([photo(colour, (1500, 2000)) for colour in COLOURS[:7]]))
        self.assertEqual(found.width, 2 * 1080 + sheets.GAP)
        places = [(500, 700), (1600, 700), (500, 2100), (1600, 2100), (350, 3300), (1080, 3300), (1800, 3300)]
        for place, colour in zip(places, COLOURS):
            self.assertTrue(near(found.getpixel(place), ImageColor.getrgb(colour)), (place, colour))

    def test_any_number_stays_small_enough(self):
        data = sheets.sheet([photo("red", (1200, 1600), "JPEG")] * 30)
        found = looked_at(data)
        self.assertLessEqual(found.width * found.height, sheets.MOST_PIXELS * 1.02)
        self.assertLess(len(data), 20 << 20)

    def test_shapes(self):
        tiny = looked_at(sheets.sheet([photo("red", (200, 100)), photo("blue", (1080, 500))]))
        self.assertEqual(tiny.size, (1080, 100 + sheets.GAP + 500))  # a small one is not blown up
        self.assertTrue(near(tiny.getpixel((10, 50)), (255, 255, 255)))
        self.assertTrue(near(tiny.getpixel((540, 50)), (255, 0, 0)))
        from PIL import Image

        turned = Image.Exif()
        turned[0x0112] = 6
        found = looked_at(sheets.sheet([photo("red", (400, 300), "JPEG", exif=turned), photo("blue")]))
        self.assertEqual(found.size, (1080, 800 + sheets.GAP))

    def test_what_is_no_photo(self):
        self.assertTrue(sheets.readable(photo()))
        self.assertFalse(sheets.readable(b"<html>"))
        self.assertFalse(sheets.readable(photo(kind="JPEG", size=(900, 900), quality=95)[:900]))


if __name__ == "__main__":
    unittest.main()
