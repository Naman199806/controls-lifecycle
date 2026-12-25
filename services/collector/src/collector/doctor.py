"""`collector doctor`: preflight checks an IT admin can run before installing the service."""
from __future__ import annotations

import os
import socket
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from collector.client import ApiClient
from collector.config import Config, load_config, resolve_api_key
from collector.errors import CollectorError


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""

    def line(self) -> str:
        return f"[{'PASS' if self.ok else 'FAIL'}] {self.name}" + (f": {self.detail}" if self.detail else "")


def check_folders(cfg: Config) -> list[Check]:
    out = []
    for folder in cfg.folders:
        p = Path(folder)
        try:
            there = p.is_dir()
        except OSError:                                   # access denied on the way to it
            out.append(Check(f"folder {p}", False, "no read access for this account"))
            continue
        if not there:
            out.append(Check(f"folder {p}", False, "not a directory or not reachable"))
        elif not os.access(p, os.R_OK | os.X_OK):
            out.append(Check(f"folder {p}", False, "no read access for this account"))
        else:
            out.append(Check(f"folder {p}", True, "readable"))
    state = Path(cfg.state_dir)
    try:
        state.mkdir(parents=True, exist_ok=True)
        ok = os.access(state, os.W_OK)
        out.append(Check(f"state dir {state}", ok, "writable" if ok else "not writable"))
    except OSError as e:
        out.append(Check(f"state dir {state}", False, type(e).__name__))
    return out


def check_network(cfg: Config, timeout: float = 5.0) -> list[Check]:
    u = urlsplit(cfg.api_url)
    host, port = u.hostname or "", u.port or (443 if u.scheme == "https" else 80)
    if cfg.proxy:
        pu = urlsplit(cfg.proxy)
        try:
            socket.create_connection((pu.hostname, pu.port or 8080), timeout=timeout).close()
            out = [Check(f"proxy {pu.hostname}:{pu.port or 8080}", True, "reachable")]
        except OSError as e:
            return [Check(f"proxy {pu.hostname}", False, f"{type(e).__name__}: {e}")]
        out.append(Check(f"DNS/TLS {host}", True, "skipped direct check: traffic goes through proxy"))
        return out
    try:
        socket.getaddrinfo(host, port)
    except OSError as e:
        return [Check(f"DNS {host}", False, f"{type(e).__name__}: {e}")]
    out = [Check(f"DNS {host}", True, "resolves")]
    if u.scheme != "https":
        out.append(Check(f"TLS {host}:{port}", False, "api_url is not https (allow_insecure_http set)"))
        return out
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, port), timeout=timeout) as raw, \
                ctx.wrap_socket(raw, server_hostname=host) as tls:
            out.append(Check(f"TLS {host}:{port}", True, tls.version() or "ok"))
    except (OSError, ssl.SSLError) as e:
        out.append(Check(f"TLS {host}:{port}", False, f"{type(e).__name__}: {e}"))
    return out


def check_key(cfg: Config, client_factory: Callable[[Config, str], ApiClient]) -> list[Check]:
    try:
        key = resolve_api_key(cfg)
    except CollectorError as e:
        return [Check("API key", False, e.message)]
    client = client_factory(cfg, key)
    try:
        ok, detail = client.check_key()
    except CollectorError as e:
        return [Check("API key", False, e.message)]
    finally:
        client.close()
    return [Check("API key", ok, detail)]


def _default_client(cfg: Config, key: str) -> ApiClient:
    return ApiClient(cfg.api_url, key, proxy=cfg.proxy)


def run_doctor(config_path: str | Path, *, network: bool = True,
               client_factory: Callable[[Config, str], ApiClient] = _default_client,
               emit: Callable[[str], None] = print) -> int:
    try:
        cfg = load_config(config_path, check_folders=False)
    except CollectorError as e:
        emit(Check("config", False, e.message).line())
        for err in e.details.get("errors", []):
            emit(f"       - {err}")
        return 1
    checks = [Check("config", True, str(config_path))]
    checks += check_folders(cfg)
    if network:
        checks += check_network(cfg)
    checks += check_key(cfg, client_factory)
    for c in checks:
        emit(c.line())
    failed = [c for c in checks if not c.ok]
    emit(f"{len(checks) - len(failed)}/{len(checks)} checks passed")
    return 1 if failed else 0
