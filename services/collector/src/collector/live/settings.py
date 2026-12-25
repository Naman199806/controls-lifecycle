"""One live connection's settings on this PC (brief 334).

    <data dir>/connections/<id>.toml           where the source is (address, user name, options). No secret.
    <data dir>/connections/<id>.secret.dpapi   its password, token or database connection string (DPAPI)
    <data dir>/connections/<id>/               its certificates and SQL allow-list, copied here so the service can read them

The data dir is readable by SYSTEM, Administrators and the service only. Nothing here is ever sent to the cloud.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Optional
from uuid import UUID

from collector.errors import CollectorConfigError
from collector.keystore import SecretProtector, load_secret, save_secret
from collector.mapping.config import ConnectionConfig, make_source, parse_connection_config
from collector.sources.base import Source

SECRET_ENV = "CONNECTION_SECRET"
SECRET_NAMES = ("password", "token", "dsn", "none")
_ENV_KEY = {"password": "password_env", "token": "token_env", "dsn": "dsn_env"}
COPIED = ("certificate", "private_key", "ca_file", "allow_list")          # files the source needs to open
OPTIONS = ("flush_interval_s", "health_interval_s", "map_refresh_s", "reconnect_max_s", "period_ms",
           "watch_every_s", "watch_grace_s", "quiet_after_s", "buffer_max_rows")
REQUIRED = {"opcua": ("endpoint",), "mqtt": ("host",), "pi": ("base_url",), "canary": ("base_url",),
            "mes_rest": ("base_url",), "sql": ("query", "allow_list"), "mes_sql": ("query", "allow_list"),
            "plc": ("protocol", "host", "tags")}


def connection_id(value: str) -> str:
    try:
        return str(UUID(str(value)))
    except ValueError as e:
        raise CollectorConfigError("the connection id is the one shown in the web wizard") from e


def secret_needed(kind: str, source: Mapping[str, Any], declared: Optional[str] = None) -> str:
    """Which secret this source needs before it can be read: password, token, dsn or none."""
    if declared:
        return declared
    if kind in ("sql", "mes_sql"):
        return "none" if source.get("dialect") == "sqlite" else "dsn"
    if kind == "canary":
        return "token"
    return "password" if source.get("username") else "none"


@dataclass(frozen=True)
class LocalConnection:
    id: str
    kind: str
    source: Mapping[str, Any]
    secret_name: str
    options: Mapping[str, Any] = field(default_factory=dict)

    def missing_secret(self, store: "ConnectionStore") -> Optional[str]:
        return self.secret_name if self.secret_name != "none" and not store.has_secret(self.id) else None

    def config(self, *, api_url: str, state_dir: Path) -> ConnectionConfig:
        source = {"kind": self.kind, **self.source}
        if self.secret_name != "none":
            source[_ENV_KEY[self.secret_name]] = SECRET_ENV
        cfg = parse_connection_config({"api_url": "https://placeholder.invalid", "connection_id": self.id,
                                       "source": source, **self.options})
        return replace(cfg, api_url=api_url, state_dir=Path(state_dir))


def build_source(cfg: ConnectionConfig, secret: Optional[str]) -> Source:
    return make_source(cfg, env={} if secret is None else {SECRET_ENV: secret})


def _check(kind: str, source: Mapping[str, Any]) -> None:
    missing = [k for k in REQUIRED.get(kind, ()) if not source.get(k)]
    if kind in ("sql", "mes_sql") and source.get("dialect") == "sqlite" and not source.get("sqlite_path"):
        missing.append("sqlite_path")
    if missing:
        raise CollectorConfigError(f"a {kind} connection needs {', '.join(missing)}")
    parse_connection_config({"api_url": "https://placeholder.invalid",
                             "connection_id": "00000000-0000-0000-0000-000000000000",
                             "source": {"kind": kind, **source}})
    if kind == "plc":                                     # building it checks every key; nothing is contacted
        build_source(parse_connection_config({
            "api_url": "https://placeholder.invalid", "connection_id": "00000000-0000-0000-0000-000000000000",
            "source": {"kind": kind, **source}}), None)


class ConnectionStore:
    def __init__(self, data_dir: Path, protector: Optional[SecretProtector]) -> None:
        self.root = Path(data_dir) / "connections"
        self.protector = protector

    def _toml(self, cid: str) -> Path:
        return self.root / f"{connection_id(cid)}.toml"

    def _secret_file(self, cid: str) -> Path:
        return self.root / f"{connection_id(cid)}.secret.dpapi"

    def _files(self, cid: str) -> Path:
        return self.root / connection_id(cid)

    def ids(self) -> list[str]:
        out = []
        for p in sorted(self.root.glob("*.toml")):
            try:
                out.append(connection_id(p.stem))
            except CollectorConfigError:
                continue
        return out

    def load(self, cid: str) -> Optional[LocalConnection]:
        path = self._toml(cid)
        if not path.is_file():
            return None
        try:
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as e:
            raise CollectorConfigError(f"{path.name} cannot be read ({type(e).__name__}); "
                                       "set the connection up again") from e
        source = dict(raw.get("source") or {})
        kind = str(raw.get("kind") or "")
        for k in COPIED:
            if source.get(k) and not Path(str(source[k])).is_absolute():
                source[k] = str(self.root / str(source[k]))
        declared = raw.get("secret")
        if declared is not None and declared not in SECRET_NAMES:
            raise CollectorConfigError(f"secret must be one of {', '.join(SECRET_NAMES)}")
        return LocalConnection(connection_id(cid), kind, source, secret_needed(kind, source, declared),
                               {k: raw[k] for k in OPTIONS if k in raw})

    def save(self, cid: str, kind: str, source: Mapping[str, Any], *, secret_name: Optional[str] = None,
             options: Optional[Mapping[str, Any]] = None) -> None:
        """Validate, copy the files the source needs, then write. On any error nothing changes."""
        cid = connection_id(cid)
        source = dict(source)
        _check(kind, source)
        copies: list[tuple[Path, Path]] = []
        for k in COPIED:
            if not source.get(k):
                continue
            src, dest = Path(str(source[k])), self._files(cid) / f"{k}-{Path(str(source[k])).name}"
            if src.parent == self._files(cid):
                dest = src                                   # already our copy
            elif not src.is_file():
                raise CollectorConfigError(f"{k}: file not found: {src}")
            else:
                copies.append((src, dest))
            source[k] = f"{cid}/{dest.name}"
        lines = ["# Written by `collector connection set`. No password here: it is in the .secret.dpapi file.",
                 f"kind = {json.dumps(kind)}"]
        if secret_name:
            lines.append(f"secret = {json.dumps(secret_name)}")
        lines += [f"{k} = {json.dumps(v)}" for k, v in (options or {}).items() if k in OPTIONS]
        lines.append("[source]")
        lines += [f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in source.items() if v is not None]
        text = "\n".join(lines) + "\n"
        tomllib.loads(text)
        for src, dest in copies:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)                       # copyfile: the copy takes the data dir's permissions
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self._toml(cid).with_suffix(".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, self._toml(cid))

    def set_secret(self, cid: str, value: str) -> None:
        if self.protector is None:
            raise CollectorConfigError("passwords can only be stored on Windows (DPAPI)")
        save_secret(self._secret_file(cid), value, self.protector)

    def has_secret(self, cid: str) -> bool:
        return self._secret_file(cid).is_file()

    def secret(self, cid: str) -> Optional[str]:
        if not self.has_secret(cid) or self.protector is None:
            return None
        return load_secret(self._secret_file(cid), self.protector)

    def remove(self, cid: str) -> None:
        self._toml(cid).unlink(missing_ok=True)
        self._secret_file(cid).unlink(missing_ok=True)
        shutil.rmtree(self._files(cid), ignore_errors=True)

    def signature(self, cid: str) -> str:
        """Changes when anything the connection is built from changes."""
        h = hashlib.sha256()
        files = self._files(cid)
        for p in [self._toml(cid), self._secret_file(cid), *(sorted(files.iterdir()) if files.is_dir() else [])]:
            if p.is_file():
                h.update(p.name.encode() + p.read_bytes())
        return h.hexdigest()


__all__ = ["ConnectionStore", "LocalConnection", "OPTIONS", "REQUIRED", "build_source", "connection_id",
           "secret_needed"]
