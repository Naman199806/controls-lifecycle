"""TOML config. The API key is never in the file: only the name of the env var / credential holding it."""
from __future__ import annotations

import os
import platform
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping
from urllib.parse import urlparse

from collector.errors import CollectorConfigError

DEFAULT_INCLUDE = ["*.L5X", "*.l5x", "*.aml", "*.AML", "*.csv", "*.CSV"]
_KNOWN_KEYS = {
    "api_url", "api_key_env", "credential_target", "folders", "include", "proxy", "max_file_mb",
    "stable_seconds", "scan_interval_s", "state_dir", "allow_insecure_http", "poll_jobs", "plc", "site",
    "buffer_max_mb", "buffer_free_floor_mb",
}
_SECRET_KEYS = {"api_key", "key", "token", "password", "secret"}
_SITE = re.compile(r"^[\w .\-/]{1,80}$")          # what the API accepts as a site name


def site_name(value: str = "", *, node: str | None = None) -> str:
    """What the fleet page calls this collector: `site` in collector.toml, else the computer's name."""
    if value:
        return value
    node = platform.node() if node is None else node
    return re.sub(r"[^\w .\-/]", "-", node)[:80] or "collector"


@dataclass(frozen=True)
class Config:
    api_url: str
    api_key_env: str
    folders: list[Path]
    include: list[str] = field(default_factory=lambda: list(DEFAULT_INCLUDE))
    proxy: str | None = None
    max_file_mb: float = 50.0
    stable_seconds: float = 10.0
    scan_interval_s: float = 15.0
    state_dir: Path = Path("collector-state")
    credential_target: str | None = None
    poll_jobs: bool = True
    plcs: tuple[dict, ...] = ()          # [[plc]] tables: native PLC reads (brief 280), read-only
    site: str = ""                       # the name on the fleet page (brief 331); empty: the computer's name
    buffer_max_mb: int = 2048            # disk the offline buffer may use, all connections together (brief 362)
    buffer_free_floor_mb: int = 1024     # free disk it never uses

    @property
    def max_file_bytes(self) -> int:
        return int(self.max_file_mb * 1024 * 1024)

    @property
    def queue_path(self) -> Path:
        return self.state_dir / "queue.sqlite3"

    @property
    def audit_path(self) -> Path:
        return self.state_dir / "audit.jsonl"


def load_config(path: str | Path, *, check_folders: bool = True) -> Config:
    p = Path(path)
    if not p.is_file():
        raise CollectorConfigError(f"Config file not found: {p}", details={"path": str(p)})
    try:
        raw = tomllib.loads(p.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise CollectorConfigError(f"Config file is not valid TOML: {e}", details={"path": str(p)}) from e
    return parse_config(raw, base_dir=p.parent, check_folders=check_folders)


def _parse_plcs(raw_plcs: object, errors: list[str]) -> list[dict]:
    """Validate `[[plc]]` tables with the driver factory (unknown keys refused; there is no key that writes)."""
    from collector.sources.plc import make_plc_source

    if not isinstance(raw_plcs, list) or not all(isinstance(p, dict) for p in raw_plcs):
        errors.append("plc must be an array of tables: [[plc]]")
        return []
    out = []
    for i, p in enumerate(raw_plcs, 1):
        label = f"plc #{i} ({p.get('name') or p.get('host')})"
        try:
            make_plc_source(str(p.get("kind", "")), p)
            tags = p.get("tags", [])
            if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
                raise ValueError("tags must be a list of strings")
            out.append(dict(p))
        except (ValueError, TypeError) as e:
            errors.append(f"{label}: {e}")
    return out


def parse_config(raw: Mapping, *, base_dir: Path = Path("."), check_folders: bool = True) -> Config:
    errors: list[str] = []
    secrets = sorted(k for k in raw if k.lower() in _SECRET_KEYS)
    if secrets:
        errors.append(f"secrets must not be in the config file (found {', '.join(secrets)}); "
                      "set api_key_env to the name of an environment variable instead")
    unknown = sorted(set(raw) - _KNOWN_KEYS - set(secrets))
    if unknown:
        errors.append(f"unknown keys: {', '.join(unknown)}")

    api_url = str(raw.get("api_url", "")).rstrip("/")
    u = urlparse(api_url)
    if not api_url:
        errors.append("api_url is required")
    elif u.scheme not in ("https", "http") or not u.netloc:
        errors.append(f"api_url must be an absolute https URL, got {api_url!r}")
    elif u.scheme == "http" and not raw.get("allow_insecure_http", False):
        errors.append("api_url must use https (set allow_insecure_http = true only for local testing)")

    api_key_env = str(raw.get("api_key_env", "")).strip()
    if not api_key_env:
        errors.append("api_key_env is required (name of the env var holding the API key)")

    folders_raw = raw.get("folders")
    folders: list[Path] = []
    if not isinstance(folders_raw, list):
        errors.append("folders must be a list of paths ([] if this PC only reads live sources)")
    else:
        for f in folders_raw:
            fp = Path(str(f))
            if not fp.is_absolute():
                fp = base_dir / fp
            if check_folders and not fp.is_dir():
                errors.append(f"folder does not exist or is not a directory: {fp}")
            folders.append(fp)

    include = raw.get("include", DEFAULT_INCLUDE)
    if not isinstance(include, list) or not include or not all(isinstance(i, str) for i in include):
        errors.append("include must be a non-empty list of glob patterns")
        include = DEFAULT_INCLUDE

    proxy = raw.get("proxy")
    if proxy is not None:
        pu = urlparse(str(proxy))
        if pu.scheme not in ("http", "https") or not pu.netloc:
            errors.append(f"proxy must be a URL like http://proxy.plant.local:8080, got {proxy!r}")

    def _num(name: str, default: float, minimum: float) -> float:
        v = raw.get(name, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < minimum:
            errors.append(f"{name} must be a number >= {minimum}")
            return default
        return float(v)

    max_mb = _num("max_file_mb", 50.0, 0.001)
    stable = _num("stable_seconds", 10.0, 0)
    interval = _num("scan_interval_s", 15.0, 1)

    buffer_mb = _num("buffer_max_mb", 2048, 100)
    floor_mb = _num("buffer_free_floor_mb", 1024, 0)

    plcs = _parse_plcs(raw.get("plc", []), errors)

    state_dir = Path(str(raw.get("state_dir", "collector-state")))
    if not state_dir.is_absolute():
        state_dir = base_dir / state_dir

    site = str(raw.get("site", "")).strip()
    if site and not _SITE.match(site):
        errors.append("site may hold letters, digits, spaces and . - / _ (at most 80)")

    if errors:
        raise CollectorConfigError("Invalid collector config:\n  - " + "\n  - ".join(errors),
                                   details={"errors": errors})
    return Config(api_url=api_url, api_key_env=api_key_env, folders=folders, include=list(include),
                  proxy=str(proxy) if proxy else None, max_file_mb=max_mb, stable_seconds=stable,
                  scan_interval_s=interval, state_dir=state_dir,
                  credential_target=raw.get("credential_target"), poll_jobs=bool(raw.get("poll_jobs", True)),
                  plcs=tuple(plcs), site=site,
                  buffer_max_mb=int(buffer_mb), buffer_free_floor_mb=int(floor_mb))


def _credential_manager(target: str) -> str | None:  # pragma: no cover - Windows only
    try:
        import keyring
    except ImportError:
        return None
    return keyring.get_password(target, "api_key")


def resolve_api_key(cfg: Config, env: Mapping[str, str] | None = None,
                    credential_lookup: Callable[[str], str | None] = _credential_manager) -> str:
    """Env var first, then Windows Credential Manager (via keyring) if credential_target is set."""
    env = os.environ if env is None else env
    key = env.get(cfg.api_key_env, "").strip()
    if not key and cfg.credential_target:
        key = (credential_lookup(cfg.credential_target) or "").strip()
    if not key:
        raise CollectorConfigError(
            f"API key not found: set environment variable {cfg.api_key_env}"
            + (f" or Credential Manager entry {cfg.credential_target!r}" if cfg.credential_target else ""),
            details={"api_key_env": cfg.api_key_env})
    return key
