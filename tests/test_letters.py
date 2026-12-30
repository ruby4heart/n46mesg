import json
import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import letters
import server
from nogizaka_downloader import ApiClient, DownloadError

sys.path.insert(0, str(Path(__file__).parent))
from test_organizer import PHOTO, OrganizerCase


def letter(number, day, text="こんにちは", **more):
    return {"id": number, "text": text, "created_at": f"2024-{day}T03:00:00Z", "updated_at": f"2024-{day}T04:00:00Z", **more}


class Post:
    """Answers like the page with the letters: the latest first, a hundred at once."""

    def __init__(self, written=(), word="created_to"):
        self.written = list(written)
        self.word = word
        self.asked = []
        self.broken = False

    def letters(self, count, **since):
        self.asked.append(since)
        until = since.get(self.word, "9999")
        page = [item for item in self.written if item.get("created_at", "") <= until]
        return sorted(page, key=lambda item: item.get("created_at", ""), reverse=True)[:count]

    def download(self, url, stem):
        if self.broken:
            raise DownloadError("媒体文件请求失败")
        path = stem.with_suffix(re.search(r"\.\w+(?=\?)", url)[0])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(PHOTO)
        return path


class LettersTests(OrganizerCase):
    def setUp(self):
        super().setUp()
        self.place = self.root()
        self.place.mkdir(parents=True)

    def test_are_kept_by_time_with_the_sheet(self):
        post = Post([letter(2, "02-01", file="https://x.test/2.jpg?sig=1"), letter(1, "01-01"), {"id": "?"}])
        self.assertEqual(letters.collect(post, self.place), 2)
        self.assertEqual(
            letters.read(self.place),
            [{"id": 1, "text": "こんにちは", "sent_at": "2024-01-01T03:00:00Z"},
             {"id": 2, "text": "こんにちは", "sent_at": "2024-02-01T03:00:00Z"}],
        )
        self.assertEqual(letters.picture(self.place, 2).read_bytes(), PHOTO)
        self.assertIsNone(letters.picture(self.place, 1))
        self.assertEqual(letters.collect(post, self.place), 0)
        # What the site does not have any more stays here.
        post.written = [letter(3, "03-01")]
        self.assertEqual(letters.collect(post, self.place), 1)
        self.assertEqual([item["id"] for item in letters.read(self.place)], [1, 2, 3])

    def test_a_sheet_that_failed_comes_the_next_time(self):
        post = Post([letter(2, "02-01", file="https://x.test/2.jpg?sig=1")])
        post.broken = True
        self.assertEqual(letters.collect(post, self.place), 1)
        self.assertIsNone(letters.picture(self.place, 2))
        post.broken = False
        self.assertEqual(letters.collect(post, self.place), 0)
        self.assertIsNotNone(letters.picture(self.place, 2))

    def test_more_than_fit_on_a_page(self):
        many = [letter(number, f"{number // 28 + 1:02}-{number % 28 + 1:02}") for number in range(250)]
        for word in letters.WAYS_BACK:
            with self.subTest(word):
                post = Post(many, word)
                self.assertEqual(len(letters._everything(post, set())), 250)
        post = Post(many, "a word nobody knows")
        self.assertEqual(len(letters._everything(post, set())), 100)
        self.assertLessEqual(len(post.asked), 3)
        # Once everything is here, one question is enough.
        post = Post(many)
        letters._everything(post, set(range(250)))
        self.assertEqual(len(post.asked), 1)

    def test_nobody_wrote_a_letter(self):
        def missing(count):
            raise DownloadError("寄出的信请求失败：HTTP 404")

        post = Post()
        post.letters = missing
        self.assertEqual(letters.collect(post, self.place), 0)
        self.assertFalse((self.place / letters.NAME).exists())

    def test_the_question_to_the_site(self):
        client = ApiClient(server.make_config("token", 7, None, "nogizaka"))
        for answer in ({"letters": [letter(1, "01-01"), "?"]}, [letter(1, "01-01")]):
            with patch.object(client, "_get_json", return_value=answer) as asked:
                self.assertEqual(client.letters(100, created_to="2024-01-01T00:00:00Z"), [letter(1, "01-01")])
            self.assertTrue(asked.call_args[0][0].endswith("/groups/7/letters?count=100&created_to=2024-01-01T00%3A00%3A00Z"))

    def test_they_come_along_with_the_messages(self):
        self.site.add(1, 11, "2024-01-01T00:00:00Z")
        post = Post([letter(5, "01-02")])
        real = self.site.client

        def client(token, service_id, group_id):
            found = real(token, service_id, group_id)
            found.letters = post.letters if group_id == 1 else lambda count: (_ for _ in ()).throw(DownloadError("HTTP 500"))
            return found

        self.organizer.client = client
        self.organizer.set_enabled(True)
        self.wait(lambda: "messages" in self.organizer.status()["last"])
        self.assertEqual([item["id"] for item in letters.read(self.place)], [5])
        self.assertEqual(self.organizer.status()["last"]["messages"]["problems"], [])

    def test_opening_the_chat_asks_the_site_now_and_then(self):
        post = Post([letter(5, "01-02", file="https://x.test/5.jpg?sig=1")])
        box = letters.LetterBox(lambda service, group: self.root(group, service), lambda service, group: post)
        self.assertEqual(box.kept("nogizaka", 1), [])
        wanted = [{"id": 5, "text": "こんにちは", "sent_at": "2024-01-02T03:00:00Z", "picture": True}]
        self.assertEqual(box.look("nogizaka", 1), wanted)
        self.assertEqual(box.look("nogizaka", 1), wanted)
        self.assertEqual(len(post.asked), 1)
        self.assertEqual(box.look("nogizaka", 2), [])  # nothing is kept of that member
        self.assertEqual(len(post.asked), 1)
        self.assertEqual(box.file("nogizaka", 1, 5).read_bytes(), PHOTO)
        with self.assertRaisesRegex(DownloadError, "没有图片"):
            box.file("nogizaka", 1, 6)

    def test_two_sides_of_a_backup(self):
        here = {"letters": [{"id": 2, "sent_at": "b", "text": "here"}]}
        there = {"letters": [{"id": 2, "sent_at": "b", "text": "there"}, {"id": 1, "sent_at": "a", "text": "old"}, "?"]}
        self.assertEqual([item["text"] for item in letters.merged(here, there)["letters"]], ["old", "here"])
        self.assertEqual(letters.merged([], json.loads("{}")), {"letters": []})


if __name__ == "__main__":
    unittest.main()
