import hashlib
import io
import subprocess
import tarfile
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from nogizaka_downloader import DownloadError
from speech import PARTS, RATE, Part, SpeechKit, lines_of
from watcher import TranslationClient, TranslationSettings


def packed(files, kind):
    data = io.BytesIO()
    if kind == "whl":
        with zipfile.ZipFile(data, "w") as archive:
            for name, text in files.items():
                archive.writestr(name, text)
    else:
        with tarfile.open(fileobj=data, mode="w:bz2") as archive:
            for name, text in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(text)
                archive.addfile(info, io.BytesIO(text))
    return data.getvalue()


def wave(seconds=1, rate=RATE):
    size = int(seconds * rate) * 2
    return (
        b"RIFF" + (36 + size).to_bytes(4, "little") + b"WAVEfmt " + (16).to_bytes(4, "little") + b"\1\0\1\0"
        + rate.to_bytes(4, "little") + (rate * 2).to_bytes(4, "little") + b"\2\0\x10\0data" + size.to_bytes(4, "little")
        + bytes(size)
    )


class Answer(io.BytesIO):
    def __init__(self, data, status):
        super().__init__(data)
        self.status = status


class LinesTests(unittest.TestCase):
    def test_short_pieces_become_one_line(self):
        output = "started\n0.500 -- 2.100: おはよう\n2.600 -- 3.900: ございます。\n4.000 -- 5.000: 今日も\n9.000 -- 9.500: 。\n9.900 -- 11.000: A B です\n"
        self.assertEqual(lines_of(output), [
            {"start": 0.5, "end": 3.9, "text": "おはようございます。"},
            {"start": 4.0, "end": 5.0, "text": "今日も"},
            {"start": 9.9, "end": 11.0, "text": "A B です"},
        ])

    def test_long_ones_stay_apart(self):
        output = f"0.0 -- 5.0: {'あ' * 30}\n5.1 -- 9.0: {'い' * 30}\n"
        self.assertEqual(len(lines_of(output)), 2)


class KitTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "speech"
        self.files = {
            "https://x/program.whl": packed({"a/b/program.exe": b"program" * 50, "a/other.exe": b"no"}, "whl"),
            "https://x/model.tar.bz2": packed({"m/model.int8.onnx": b"model" * 90, "m/tokens.txt": b"t", "m/wav/a.wav": b"no"}, "tar"),
            "https://x/vad.onnx": b"vad",
        }
        names = [{"program.exe": "program.exe"}, {"model.int8.onnx": "model.onnx", "tokens.txt": "tokens.txt"}, {"vad.onnx": "vad.onnx"}]
        parts = tuple(
            Part(url, len(data), hashlib.sha256(data).hexdigest(), wanted)
            for (url, data), wanted in zip(self.files.items(), names)
        )
        self.asked, self.heard, self.cut = [], [], {}
        self.kit = SpeechKit(self.folder, parts, self.open, self.run_program)

    def open(self, request, timeout):
        start = int((request.get_header("Range") or "bytes=0-")[6:-1])
        self.asked.append((request.full_url, start))
        end = self.cut.pop(request.full_url, None)
        return Answer(self.files[request.full_url][start:end], 206 if start else 200)

    def run_program(self, folder, name):
        self.heard.append((folder / name).read_bytes())
        return "0.1 -- 0.9: はい\n"

    def finish(self):
        self.kit.install()
        self.kit.thread.join(20)

    def test_fetching_unpacking_and_removing(self):
        self.assertEqual(self.kit.status()["state"], "absent")
        self.finish()
        status = self.kit.status()
        self.assertEqual((status["state"], status["problem"], status["done"]), ("ready", "", status["total"]))
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), ["model.onnx", "program.exe", "tokens.txt", "vad.onnx"])
        self.assertEqual((self.folder / "model.onnx").read_bytes(), b"model" * 90)
        self.kit.remove()
        self.assertFalse(self.folder.exists())
        self.assertEqual(self.kit.status()["state"], "absent")

    def test_a_broken_connection_goes_on_where_it_stopped(self):
        self.cut["https://x/program.whl"] = 40
        self.finish()
        self.assertEqual(self.asked[:2], [("https://x/program.whl", 0), ("https://x/program.whl", 40)])
        self.assertEqual(self.kit.status()["state"], "ready")

    def test_a_damaged_file_is_not_used(self):
        self.files["https://x/vad.onnx"] = b"bad"
        self.finish()
        status = self.kit.status()
        self.assertEqual(status["state"], "absent")
        self.assertIn("不完整", status["problem"])
        self.assertFalse((self.folder / "vad.onnx").exists())
        self.files["https://x/vad.onnx"] = b"vad"
        self.asked.clear()
        self.finish()
        self.assertEqual(self.asked, [("https://x/vad.onnx", 0)])  # the rest is there already
        self.assertEqual(self.kit.status()["state"], "ready")

    def test_stopping(self):
        def slow(request, timeout):
            class Slow(Answer):
                def read(self, size=-1):
                    time.sleep(0.02)
                    return b"x"
            return Slow(b"", 200)
        self.kit.open = slow
        self.kit.install()
        time.sleep(0.1)
        self.assertEqual(self.kit.status()["state"], "loading")
        self.kit.cancel()
        status = self.kit.status()
        self.assertEqual((status["state"], status["problem"]), ("absent", ""))
        self.assertGreater(status["kept"], 0)

    def test_listening(self):
        with self.assertRaisesRegex(DownloadError, "还没有下载"):
            self.kit.listen(wave())
        self.finish()
        self.assertEqual(self.kit.listen(wave()), [{"start": 0.1, "end": 0.9, "text": "はい"}])
        self.assertEqual(self.heard, [wave()])
        self.assertFalse((self.folder / "listen.wav").exists())
        for sound in (b"", b"RIFF" + bytes(80), wave(rate=48000)):
            with self.assertRaisesRegex(DownloadError, "格式"):
                self.kit.listen(sound)
        self.kit.runner = lambda folder, name: (_ for _ in ()).throw(subprocess.TimeoutExpired("x", 1))
        with self.assertRaisesRegex(DownloadError, "太长时间"):
            self.kit.listen(wave())
        self.assertFalse((self.folder / "listen.wav").exists())

    def test_every_part_can_be_checked(self):
        for part in PARTS:
            self.assertRegex(part.sha256, r"^[0-9a-f]{64}$")
            self.assertTrue(part.url.startswith("https://"))
            self.assertGreater(part.size, 0)


class TranslatingLinesTests(unittest.TestCase):
    def test_every_line_has_its_own_translation(self):
        client = TranslationClient(TranslationSettings(True, "deepseek", "key", "model", True))
        with patch.object(client, "_deepseek", return_value={"lines": ["一", " 二 "]}) as ask:
            self.assertEqual(client.translate_lines(["いち", "に"]), ["一", "二"])
        self.assertIn('["いち", "に"]', ask.call_args[0][0])
        for wrong in ({"lines": ["一"]}, {"translation_zh": "一"}):
            with patch.object(client, "_deepseek", return_value=wrong), self.assertRaisesRegex(DownloadError, "行数"):
                client.translate_lines(["いち", "に"])

    def test_a_letter_comes_back_with_what_it_says(self):
        client = TranslationClient(TranslationSettings(True, "deepseek", "key", "model", True))
        answer = {"letter_ja": " 応援しています！ ", "meaning_zh": "一直支持你！"}
        with patch.object(client, "_deepseek", return_value=answer) as ask:
            self.assertEqual(client.compose_letter("加油！", "佐倉 ひより"),
                             {"letter_ja": "応援しています！", "meaning_zh": "一直支持你！"})
        self.assertIn("佐倉 ひより", ask.call_args[0][0])
        self.assertTrue(ask.call_args[0][0].endswith("加油！"))
        with patch.object(client, "_deepseek", return_value={}), self.assertRaisesRegex(DownloadError, "日语"):
            client.compose_letter("加油！", "佐倉 ひより")


if __name__ == "__main__":
    unittest.main()
