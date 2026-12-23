"""Subtitles for voice messages and videos, written down on this computer.

The recognition is a program of its own (sherpa-onnx) with a model for Japanese
(NVIDIA Parakeet).  Both together are too large for everybody, so they are only
fetched when somebody asks for them, and can be removed again.  No voice leaves
the computer.  The program runs for the few seconds it needs and then gives its
memory back.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tarfile
import threading
import zipfile
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from typing import Any, Callable
from urllib.request import Request, urlopen

from nogizaka_downloader import DownloadError


PROGRAM = "sherpa-onnx-vad-with-offline-asr.exe"
_WHEELS = "https://files.pythonhosted.org/packages"
_MODELS = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models"


@dataclass(frozen=True)
class Part:
    """One download, and the files that are taken out of it (name there → name here)."""

    url: str
    size: int
    sha256: str
    files: dict[str, str]


PARTS = (
    Part(
        f"{_WHEELS}/5e/bf/f3b28c07d853841d163e5e9a4b4b8fbdf12fae46ac27709b1830ad52ab0b/sherpa_onnx_bin-2.0.4-py3-none-win_amd64.whl",
        28_743_711, "9e5f3b53046bcc065a6ea8bd8624b754515b2b7a43c94c66616df0c15488ba3d", {PROGRAM: PROGRAM},
    ),
    Part(
        f"{_WHEELS}/17/1c/c257f40d17c228c627961f7d65fbb2aa4397c7393cb6779b99eeb32f9947/sherpa_onnx_core-2.0.4-py3-none-win_amd64.whl",
        18_346_926, "c4ae7a06bedc35b52f1278c2dbddd5d33758ae0573a11357bcf87577c8502574", {"onnxruntime.dll": "onnxruntime.dll"},
    ),
    Part(
        f"{_MODELS}/silero_vad.onnx",
        643_854, "9e2449e1087496d8d4caba907f23e0bd3f78d91fa552479bb9c23ac09cbb1fd6", {"silero_vad.onnx": "silero_vad.onnx"},
    ),
    Part(
        f"{_MODELS}/sherpa-onnx-nemo-parakeet-tdt_ctc-0.6b-ja-35000-int8.tar.bz2",
        489_389_564, "4b0a800ef29f4f4c8667339bf6f60d5bfdc2852ddc9dc5741aea65b6f8d1306b",
        {"model.int8.onnx": "model.onnx", "tokens.txt": "tokens.txt"},
    ),
)
# The downloads and what is unpacked from them lie side by side for a moment.
ROOM_NEEDED = 1_300_000_000
CHUNK = 256 * 1024
ATTEMPTS = 5
RATE = 16_000
LONGEST = 20 * 60 * RATE * 2 + 44  # bytes of 20 minutes
LINE = re.compile(r"^(\d+\.\d+) -- (\d+\.\d+): (.*)$")
SENTENCE_ENDS = "。！？!?"
# Pieces that follow each other this closely are one sentence, if it stays short.
SHORT_PAUSE = 0.8
LINE_LENGTH = 38


class Stopped(Exception):
    pass


def lines_of(output: str) -> list[dict[str, Any]]:
    """The lines of the program: when each begins and ends, and what is said."""
    found: list[dict[str, Any]] = []
    for row in output.splitlines():
        match = LINE.match(row.strip())
        text = re.sub(r"(?<=[^\x00-\x7f])\s+(?=[^\x00-\x7f])", "", match[3]).strip() if match else ""
        if not re.search(r"\w", text):
            continue
        line = {"start": round(float(match[1]), 2), "end": round(float(match[2]), 2), "text": text}
        last = found[-1] if found else None
        if (
            last and last["text"][-1] not in SENTENCE_ENDS and line["start"] - last["end"] <= SHORT_PAUSE
            and len(last["text"]) + len(text) <= LINE_LENGTH
        ):
            last.update(end=line["end"], text=last["text"] + text)
        else:
            found.append(line)
    return found


def is_wave(data: bytes) -> bool:
    """One channel with 16 bits at the rate the model knows."""
    return (
        len(data) > 44 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"
        and int.from_bytes(data[22:24], "little") == 1 and int.from_bytes(data[24:28], "little") == RATE
        and int.from_bytes(data[34:36], "little") == 16
    )


def run_program(folder: Path, name: str) -> str:
    """Only names inside its own folder: the program cannot read every path of Windows."""
    threads = max(1, min(4, (os.cpu_count() or 2) // 2))
    flags = 0
    if os.name == "nt":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
    done = subprocess.run(
        [
            str(folder / PROGRAM), "--silero-vad-model=silero_vad.onnx", "--silero-vad-min-silence-duration=0.4",
            "--silero-vad-max-speech-duration=14", "--nemo-ctc-model=model.onnx", "--tokens=tokens.txt",
            f"--num-threads={threads}", name,
        ],
        cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, timeout=600, creationflags=flags, check=False,
    )
    if done.returncode:
        tail = done.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or [f"代码 {done.returncode}"]
        raise DownloadError(f"语音识别没有成功：{tail[0][:200]}")
    return done.stdout.decode("utf-8", "replace")


class SpeechKit:
    """The program and its model on this computer: whether it is there, and using it."""

    def __init__(
        self, folder: Path, parts: tuple[Part, ...] = PARTS, opener: Callable[..., Any] = urlopen,
        runner: Callable[[Path, str], str] = run_program,
    ) -> None:
        self.folder = folder
        self.parts = parts
        self.open = opener
        self.runner = runner
        self.lock = threading.RLock()
        self.one_at_a_time = threading.Lock()
        self.stopping = threading.Event()
        self.thread: threading.Thread | None = None
        self.problem = ""
        self.done = 0
        self.unpacking = False

    # -- whether it is there -----------------------------------------------

    def _files(self) -> list[Path]:
        return [self.folder / name for part in self.parts for name in part.files.values()]

    @property
    def ready(self) -> bool:
        return all(path.is_file() for path in self._files())

    def status(self) -> dict[str, Any]:
        with self.lock:
            loading = bool(self.thread and self.thread.is_alive())
            ready = not loading and self.ready
            kept = sum(path.stat().st_size for path in self.folder.glob("*") if path.is_file()) if self.folder.is_dir() else 0
            return {
                "state": "loading" if loading else "ready" if ready else "absent",
                "total": sum(part.size for part in self.parts), "done": self.done, "unpacking": self.unpacking,
                "kept": kept, "problem": self.problem,
            }

    # -- fetching it -------------------------------------------------------

    def install(self) -> None:
        with self.lock:
            if self.thread and self.thread.is_alive() or self.ready:
                return
            self.folder.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(self.folder).free < ROOM_NEEDED:
                raise DownloadError("磁盘空间不够，需要先腾出大约 1.3 GB")
            self.problem, self.done = "", 0
            self.stopping.clear()
            self.thread = threading.Thread(target=self._install, name="speech-kit", daemon=True)
            self.thread.start()

    def _install(self) -> None:
        try:
            for part in self.parts:
                if not all((self.folder / name).is_file() for name in part.files.values()):
                    self._unpack(part, self._fetch(part))
                self.done = sum(item.size for item in self.parts[: self.parts.index(part) + 1])
        except Stopped:
            pass
        except (OSError, HTTPException, ValueError, tarfile.TarError, zipfile.BadZipFile) as exc:
            self.problem = f"没有下载完：{exc}。再点一次会接着下载"[:300]
        finally:
            self.unpacking = False

    def _fetch(self, part: Part) -> Path:
        """The whole file; what was there after an interruption is not fetched again."""
        target = self.folder / f"{part.sha256[:12]}.part"
        before, tries, damaged = self.done, 0, False
        problem: Exception = ValueError("下载到的文件不完整")
        while tries < ATTEMPTS:
            have = target.stat().st_size if target.is_file() else 0
            if have < part.size:
                try:
                    grown = self._read_on(part, target, have, before)
                except (OSError, HTTPException) as exc:
                    problem, grown = exc, target.is_file() and target.stat().st_size > have
                    if self.stopping.wait(1.5):
                        raise Stopped from exc
                tries = 0 if grown else tries + 1
                continue
            with target.open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() == part.sha256:
                    return target
            target.unlink()
            if damaged:
                break
            damaged = True  # once more from the beginning
        raise problem

    def _read_on(self, part: Part, target: Path, have: int, before: int) -> bool:
        headers = {"User-Agent": "sakamichimsg"} | ({"Range": f"bytes={have}-"} if have else {})
        with self.open(Request(part.url, headers=headers), timeout=60) as response:
            start = have if response.status == 206 else 0
            self.done = before + start
            with target.open("ab" if start else "wb") as file:
                while chunk := response.read(CHUNK):
                    if self.stopping.is_set():
                        raise Stopped
                    file.write(chunk)
                    self.done += len(chunk)
        return before + have < self.done

    def _unpack(self, part: Part, source: Path) -> None:
        self.unpacking = True
        wanted = dict(part.files)

        def put(name: str, file: Any) -> None:
            target = self.folder / wanted.pop(name)
            fresh = target.with_name(f"{target.name}.new")
            with fresh.open("wb") as out:
                while chunk := file.read(CHUNK):
                    if self.stopping.is_set():
                        raise Stopped
                    out.write(chunk)
            fresh.replace(target)

        if part.url.endswith(".whl"):
            with zipfile.ZipFile(source) as archive:
                for name in archive.namelist():
                    if (short := name.rpartition("/")[2]) in wanted:
                        with archive.open(name) as file:
                            put(short, file)
        elif part.url.endswith(".tar.bz2"):
            with tarfile.open(source, "r|bz2") as archive:
                for member in archive:
                    if member.isfile() and (short := member.name.rpartition("/")[2]) in wanted:
                        put(short, archive.extractfile(member))
                    if not wanted:
                        break
        else:
            with source.open("rb") as file:
                put(next(iter(wanted)), file)
        if wanted:
            raise ValueError("下载到的文件里少了内容")
        source.unlink()
        self.unpacking = False

    def cancel(self) -> None:
        """What is already here stays, so that it can go on later."""
        self.stopping.set()
        if self.thread:
            self.thread.join(timeout=10)

    def remove(self) -> None:
        self.cancel()
        with self.one_at_a_time, self.lock:
            if self.folder.is_dir():
                shutil.rmtree(self.folder)
            self.problem, self.done = "", 0

    # -- using it ----------------------------------------------------------

    def listen(self, sound: bytes) -> list[dict[str, Any]]:
        if not is_wave(sound):
            raise DownloadError("声音的格式不对")
        if len(sound) > LONGEST:
            raise DownloadError("太长了，最多听写 20 分钟")
        with self.one_at_a_time:
            if not self.ready:
                raise DownloadError("还没有下载语音识别，请到“设置 → 翻译”里下载")
            source = self.folder / "listen.wav"
            try:
                source.write_bytes(sound)
                return lines_of(self.runner(self.folder, source.name))
            except subprocess.TimeoutExpired as exc:
                raise DownloadError("听写花了太长时间，已停止") from exc
            finally:
                source.unlink(missing_ok=True)
