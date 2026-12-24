"""The collector's API key on this PC: DPAPI-encrypted key file, env var or Credential Manager (brief 277).

Its own module (brief 331) so that ``collector-updater.exe`` can sign in to our API without carrying the whole collector.
"""
from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Protocol

from collector.config import Config, resolve_api_key
from collector.errors import CollectorConfigError

API_KEY_ENV = "COLLECTOR_API_KEY"
KEY_FILE_MAGIC = b"CLC1"
MAX_KEY_LEN = 512


# --- API key at rest: Windows DPAPI -------------------------------------------------------------
class SecretProtector(Protocol):
    def protect(self, data: bytes) -> bytes: ...
    def unprotect(self, blob: bytes) -> bytes: ...


class DpapiProtector:
    """CryptProtectData, machine scope: the installer (an admin) encrypts and the service account
    decrypts. Machine scope means any local process could decrypt the blob, so the key file is also
    ACL'd to SYSTEM, Administrators and the service SID only (see data_dir_acl_command)."""

    _ENTROPY = b"ControlsLifecycleCollector/api-key/v1"
    _FLAGS = 0x1 | 0x4  # CRYPTPROTECT_UI_FORBIDDEN | CRYPTPROTECT_LOCAL_MACHINE

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise CollectorConfigError("DPAPI key storage is only available on Windows; "
                                       f"set the {API_KEY_ENV} environment variable instead")
        import ctypes
        from ctypes import wintypes

        class Blob(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

        self._ctypes, self._Blob = ctypes, Blob
        self._crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.POINTER(Blob), ctypes.c_void_p,
                    ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        self._crypt32.CryptProtectData.argtypes = argtypes
        self._crypt32.CryptProtectData.restype = wintypes.BOOL
        unprotect_args = list(argtypes)
        unprotect_args[1] = ctypes.c_void_p  # ppszDataDescr (out, unused)
        self._crypt32.CryptUnprotectData.argtypes = unprotect_args
        self._crypt32.CryptUnprotectData.restype = wintypes.BOOL
        self._kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        self._kernel32.LocalFree.restype = ctypes.c_void_p

    def _blob(self, data: bytes):
        c = self._ctypes
        buf = (c.c_ubyte * len(data)).from_buffer_copy(data) if data else (c.c_ubyte * 1)()
        return self._Blob(len(data), c.cast(buf, c.POINTER(c.c_ubyte))), buf

    def _call(self, fn, data: bytes, description) -> bytes:
        c = self._ctypes
        inp, _keep1 = self._blob(data)
        ent, _keep2 = self._blob(self._ENTROPY)
        out = self._Blob()
        if not fn(c.byref(inp), description, c.byref(ent), None, None, self._FLAGS, c.byref(out)):
            raise OSError(c.get_last_error(), "DPAPI call failed")
        try:
            return c.string_at(out.pbData, out.cbData)
        finally:
            self._kernel32.LocalFree(c.cast(out.pbData, c.c_void_p))

    def protect(self, data: bytes) -> bytes:
        return self._call(self._crypt32.CryptProtectData, data, "Controls Lifecycle collector API key")

    def unprotect(self, blob: bytes) -> bytes:
        return self._call(self._crypt32.CryptUnprotectData, blob, None)


def check_key(key: str) -> str:
    key = (key or "").strip()
    if not key:
        raise CollectorConfigError("API key is empty")
    if len(key) > MAX_KEY_LEN or any(ch.isspace() for ch in key):
        raise CollectorConfigError("API key looks wrong (spaces, line breaks or too long); "
                                   "paste exactly the key shown when it was created")
    return key


def save_api_key(path: Path, key: str, protector: SecretProtector) -> None:
    """Encrypt and write atomically. The plain key never touches disk."""
    key = check_key(key)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(KEY_FILE_MAGIC + protector.protect(key.encode("utf-8")))
    os.replace(tmp, path)


def load_api_key(path: Path, protector: SecretProtector) -> str | None:
    path = Path(path)
    if not path.is_file():
        return None
    raw = path.read_bytes()
    if not raw.startswith(KEY_FILE_MAGIC):
        raise CollectorConfigError(f"{path} is not a collector key file; run `collector configure --key-only`")
    try:
        return protector.unprotect(raw[len(KEY_FILE_MAGIC):]).decode("utf-8")
    except Exception as e:  # wrong machine, corrupted, or not DPAPI at all
        raise CollectorConfigError(
            f"{path} could not be decrypted ({type(e).__name__}); it was probably copied from another "
            "machine. Run `collector configure --key-only` on this machine") from e


MAX_SECRET_LEN = 8192                  # a database connection string is long
SECRET_MAGIC = b"CLS1"


def save_secret(path: Path, value: str, protector: SecretProtector) -> None:
    """A connection's password, token or connection string (brief 334): spaces are part of it. Encrypted, atomic."""
    value = (value or "").rstrip("\r\n")
    if not value or len(value) > MAX_SECRET_LEN:
        raise CollectorConfigError("the password is empty or too long")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(SECRET_MAGIC + protector.protect(value.encode("utf-8")))
    os.replace(tmp, path)


def load_secret(path: Path, protector: SecretProtector) -> str:
    raw = Path(path).read_bytes()
    try:
        if not raw.startswith(SECRET_MAGIC):
            raise ValueError("not a secret file")
        return protector.unprotect(raw[len(SECRET_MAGIC):]).decode("utf-8")
    except Exception as e:  # wrong machine, corrupted, or not DPAPI at all
        raise CollectorConfigError(f"{path} could not be decrypted ({type(e).__name__}); type the password again "
                                   "with `collector connection password`") from e


def resolve_key(cfg: Config, key_file: Path, protector: SecretProtector | None,
                env: Mapping[str, str] | None = None,
                credential_lookup: Callable[[str], str | None] | None = None) -> str:
    """Env var (for lab use) -> DPAPI key file (the installed default) -> Credential Manager."""
    env = os.environ if env is None else env
    if env.get(cfg.api_key_env, "").strip():
        return env[cfg.api_key_env].strip()
    if protector is not None:
        key = load_api_key(key_file, protector)
        if key:
            return key
    try:
        kwargs = {"credential_lookup": credential_lookup} if credential_lookup else {}
        return resolve_api_key(cfg, env=env, **kwargs)
    except CollectorConfigError as e:
        raise CollectorConfigError(
            f"API key not found (no {cfg.api_key_env} env var, no {key_file}). "
            "Run `collector configure --key-only` as an administrator", details=e.details) from e
