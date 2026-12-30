"""Encrypted storage for Message bearer tokens and keys.

Windows encrypts them for the user who is signed in there (DPAPI).  A server has
nothing like that: there the key lies in a file of its own that only this
program may read.  A copy of the other files, such as a backup, is then of no
use to anybody; who may read everything on the server reads this as well.
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Any


DPAPI_SECRET_MARKER = "__WINDOWS_DPAPI__"
KEY_FILE = "secret.key"
NONCE_SIZE = 12


class TokenStoreError(RuntimeError):
    pass


class DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _input_blob(data: bytes) -> tuple[DataBlob, Any]:
    buffer = ctypes.create_string_buffer(data)
    pointer = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
    return DataBlob(len(data), pointer), buffer


def _crypt32() -> Any:
    if os.name != "nt":
        raise TokenStoreError("DPAPI Token 存储只支持 Windows")
    library = ctypes.windll.crypt32
    library.CryptProtectData.argtypes = [
        ctypes.POINTER(DataBlob),
        wintypes.LPCWSTR,
        ctypes.POINTER(DataBlob),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(DataBlob),
    ]
    library.CryptProtectData.restype = wintypes.BOOL
    library.CryptUnprotectData.argtypes = [
        ctypes.POINTER(DataBlob),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(DataBlob),
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(DataBlob),
    ]
    library.CryptUnprotectData.restype = wintypes.BOOL
    return library


def protect_bytes(data: bytes) -> bytes:
    source, source_buffer = _input_blob(data)
    destination = DataBlob()
    library = _crypt32()
    if not library.CryptProtectData(
        ctypes.byref(source),
        "sakamichimsg Message Token",
        None,
        None,
        None,
        0,
        ctypes.byref(destination),
    ):
        raise TokenStoreError(f"Token 加密失败：Windows 错误 {ctypes.get_last_error()}")
    try:
        return ctypes.string_at(destination.pbData, destination.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(destination.pbData)
        del source_buffer


def unprotect_bytes(data: bytes) -> bytes:
    source, source_buffer = _input_blob(data)
    destination = DataBlob()
    description = wintypes.LPWSTR()
    library = _crypt32()
    if not library.CryptUnprotectData(
        ctypes.byref(source),
        ctypes.byref(description),
        None,
        None,
        None,
        0,
        ctypes.byref(destination),
    ):
        raise TokenStoreError(f"Token 解密失败：Windows 错误 {ctypes.get_last_error()}")
    try:
        return ctypes.string_at(destination.pbData, destination.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(destination.pbData)
        if description:
            ctypes.windll.kernel32.LocalFree(description)
        del source_buffer


def _file_key(folder: Path) -> Any:
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:
        raise TokenStoreError("缺少 cryptography，不能加密保存") from exc
    path = folder / KEY_FILE
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
            file.write(AESGCM.generate_key(256))
    except FileExistsError:
        pass
    except OSError as exc:
        raise TokenStoreError("没能写下加密用的密钥文件") from exc
    try:
        return AESGCM(path.read_bytes())
    except (OSError, ValueError) as exc:
        raise TokenStoreError("加密用的密钥文件读不出来") from exc


def lock_up(data: bytes, folder: Path) -> bytes:
    if os.name == "nt":
        return protect_bytes(data)
    nonce = os.urandom(NONCE_SIZE)
    return nonce + _file_key(folder).encrypt(nonce, data, None)


def unlock(data: bytes, folder: Path) -> bytes:
    if os.name == "nt":
        return unprotect_bytes(data)
    from cryptography.exceptions import InvalidTag

    try:
        return _file_key(folder).decrypt(data[:NONCE_SIZE], data[NONCE_SIZE:], None)
    except (InvalidTag, ValueError) as exc:
        raise TokenStoreError("Token 解密失败：不是在这台机器上加密的") from exc


class TokenVault:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.RLock()

    def _read(self) -> dict[str, str]:
        if not self.path.is_file():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise TokenStoreError("加密 Token 文件无法读取") from exc
        if not isinstance(data, dict) or data.get("version") != 1:
            raise TokenStoreError("加密 Token 文件格式无效")
        tokens = data.get("tokens", {})
        if not isinstance(tokens, dict):
            raise TokenStoreError("加密 Token 文件格式无效")
        return {
            str(key): str(value)
            for key, value in tokens.items()
            if isinstance(key, str) and isinstance(value, str)
        }

    def _write(self, tokens: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(
            json.dumps({"version": 1, "tokens": tokens}, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.path)

    def save(self, service_id: str, token: str) -> None:
        normalized_service = service_id.strip().lower()
        normalized_token = token.strip()
        if not normalized_service or not normalized_token:
            raise TokenStoreError("站点或 Token 为空")
        encrypted = base64.b64encode(lock_up(normalized_token.encode("utf-8"), self.path.parent)).decode(
            "ascii"
        )
        with self.lock:
            tokens = self._read()
            tokens[normalized_service] = encrypted
            self._write(tokens)

    def load(self, service_id: str) -> str:
        with self.lock:
            encoded = self._read().get(service_id.strip().lower(), "")
        if not encoded:
            return ""
        try:
            encrypted = base64.b64decode(encoded, validate=True)
            return unlock(encrypted, self.path.parent).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise TokenStoreError("加密 Token 内容无效") from exc

    def remove(self, service_id: str) -> None:
        with self.lock:
            tokens = self._read()
            tokens.pop(service_id.strip().lower(), None)
            self._write(tokens)

    def services(self) -> list[str]:
        with self.lock:
            return sorted(self._read())
