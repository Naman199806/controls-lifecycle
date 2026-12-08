"""OPC UA collector config: one TOML file, read at start. No secrets in it, no inbound ports.

    api_url = "https://api.example.com"
    api_key_env = "COLLECTOR_API_KEY"          # name of the env var with the key (or the DPAPI key file)
    state_dir = "opcua-state"                  # disk buffer for offline periods

    [opcua]
    endpoint = "opc.tcp://plc.plant.local:4840"
    mode = "subscribe"                         # or "poll"
    interval_ms = 1000
    # username = "cl_reader"; password_env = "OPCUA_PASSWORD"     (omit both for anonymous)
    # security = "Basic256Sha256,SignAndEncrypt"; certificate = "client.der"; private_key = "client.pem"

    [[opcua.tags]]                             # numeric values -> POST /collector/samples
    node_id = "ns=2;s=Filler3.FillWeight"
    machine_id = "<machine uuid>"
    tag = "Fill weight"
    unit = "g"

    [[opcua.states]]                           # machine state -> POST /collector/events
    node_id = "ns=2;s=Filler3.State"
    machine_id = "<machine uuid>"
    running = [1]; stopped = [0]; faulted = [3, 4]; idle = [2]
    reason_node_id = "ns=2;s=Filler3.FaultCode"  # optional: read as the stop's reason code
    reasons = { "12" = "Jam at infeed" }         # optional: reason code -> text

See docs/integrations/opcua.md for the full reference.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Optional
from urllib.parse import urlparse
from uuid import UUID

from collector.errors import CollectorConfigError
from collector.opcua.states import DEFAULT_RULE, STATES, StateRule

_TOP_KEYS = {"api_url", "api_key_env", "credential_target", "proxy", "state_dir", "allow_insecure_http",
             "flush_interval_s", "max_buffer_rows", "opcua"}
_OPCUA_KEYS = {"endpoint", "mode", "interval_ms", "username", "password_env", "security", "certificate",
               "private_key", "allow_writable", "timeout_s", "tags", "states"}
_TAG_KEYS = {"node_id", "machine_id", "tag", "unit"}
_STATE_KEYS = {"node_id", "machine_id", "reason_node_id", "reasons", *STATES}
_SECRET_KEYS = {"api_key", "key", "token", "password", "secret"}
_SECURITY = {"None", "Basic256Sha256,Sign", "Basic256Sha256,SignAndEncrypt",
             "Aes128Sha256RsaOaep,Sign", "Aes128Sha256RsaOaep,SignAndEncrypt",
             "Aes256Sha256RsaPss,Sign", "Aes256Sha256RsaPss,SignAndEncrypt"}
MAX_NODES = 2_000


@dataclass(frozen=True)
class TagMap:
    node_id: str
    machine_id: UUID
    tag: str
    unit: Optional[str] = None


@dataclass(frozen=True)
class StateMap:
    node_id: str
    machine_id: UUID
    rule: StateRule = DEFAULT_RULE
    reason_node_id: Optional[str] = None
    reasons: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class OpcuaConfig:
    endpoint: str
    tags: tuple[TagMap, ...] = ()
    states: tuple[StateMap, ...] = ()
    mode: str = "subscribe"
    interval_ms: int = 1000
    username: Optional[str] = None
    password_env: Optional[str] = None
    security: str = "None"
    certificate: Optional[Path] = None
    private_key: Optional[Path] = None
    allow_writable: bool = False
    timeout_s: float = 10.0

    @property
    def machine_ids(self) -> set[UUID]:
        return {t.machine_id for t in self.tags} | {s.machine_id for s in self.states}

    @property
    def node_ids(self) -> list[str]:
        """Every node the collector reads: tags, state tags, reason tags (each once, in config order)."""
        out: dict[str, None] = {}
        for t in self.tags:
            out[t.node_id] = None
        for s in self.states:
            out[s.node_id] = None
            if s.reason_node_id:
                out[s.reason_node_id] = None
        return list(out)

    def password(self, env: Mapping[str, str] | None = None) -> Optional[str]:
        if not self.username:
            return None
        env = os.environ if env is None else env
        pw = env.get(self.password_env or "")
        if pw is None:
            raise CollectorConfigError(f"OPC UA password not found: set environment variable {self.password_env}",
                                       details={"password_env": self.password_env})
        return pw


@dataclass(frozen=True)
class LiveConfig:
    api_url: str
    api_key_env: str
    opcua: OpcuaConfig
    state_dir: Path = Path("opcua-state")
    proxy: Optional[str] = None
    credential_target: Optional[str] = None
    flush_interval_s: float = 5.0
    max_buffer_rows: int = 1_000_000

    @property
    def buffer_path(self) -> Path:
        return self.state_dir / "live.sqlite3"

    @property
    def audit_path(self) -> Path:
        return self.state_dir / "audit.jsonl"


def load_opcua_config(path: str | Path, *, check_files: bool = True) -> LiveConfig:
    p = Path(path)
    if not p.is_file():
        raise CollectorConfigError(f"Config file not found: {p}", details={"path": str(p)})
    try:
        raw = tomllib.loads(p.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise CollectorConfigError(f"Config file is not valid TOML: {e}", details={"path": str(p)}) from e
    return parse_opcua_config(raw, base_dir=p.parent, check_files=check_files)


def _uuid(v: Any, where: str, errors: list[str]) -> Optional[UUID]:
    try:
        return UUID(str(v))
    except (ValueError, TypeError):
        errors.append(f"{where}: machine_id must be a UUID (copy it from the machine page), got {v!r}")
        return None


def _text(v: Any, name: str, where: str, errors: list[str], limit: int, required: bool = True) -> Optional[str]:
    s = "" if v is None else str(v).strip()
    if not s:
        if required:
            errors.append(f"{where}: {name} is required")
        return None
    if len(s) > limit:
        errors.append(f"{where}: {name} must be at most {limit} characters")
    return s


def _path(v: Any, base: Path) -> Optional[Path]:
    if not v:
        return None
    p = Path(str(v))
    return p if p.is_absolute() else base / p


def parse_opcua_config(raw: Mapping, *, base_dir: Path = Path("."), check_files: bool = True) -> LiveConfig:
    errors: list[str] = []
    o = raw.get("opcua")
    secrets = sorted(k for k in raw if k.lower() in _SECRET_KEYS)
    if isinstance(o, Mapping):
        secrets += sorted(f"opcua.{k}" for k in o if k.lower() in _SECRET_KEYS)
    if secrets:
        errors.append(f"secrets must not be in the config file (found {', '.join(secrets)}); "
                      "name an environment variable instead (api_key_env, password_env)")
    unknown = sorted(set(raw) - _TOP_KEYS - {k for k in raw if k.lower() in _SECRET_KEYS})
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
    proxy = raw.get("proxy")
    if proxy is not None and urlparse(str(proxy)).scheme not in ("http", "https"):
        errors.append(f"proxy must be a URL like http://proxy.plant.local:8080, got {proxy!r}")

    def _num(src: Mapping, name: str, default: float, lo: float, hi: float) -> float:
        v = src.get(name, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            errors.append(f"{name} must be a number from {lo} to {hi}")
            return default
        return v

    flush = float(_num(raw, "flush_interval_s", 5.0, 0.1, 3600))
    max_rows = int(_num(raw, "max_buffer_rows", 1_000_000, 1_000, 50_000_000))
    state_dir = _path(raw.get("state_dir", "opcua-state"), base_dir) or base_dir / "opcua-state"

    if not isinstance(o, Mapping):
        errors.append("an [opcua] section is required")
        o = {}
    bad = sorted(set(o) - _OPCUA_KEYS - {k for k in o if k.lower() in _SECRET_KEYS})
    if bad:
        errors.append(f"unknown keys in [opcua]: {', '.join(bad)} (the collector only reads; there is no write option)")
    endpoint = str(o.get("endpoint", "")).strip()
    if not endpoint.startswith("opc.tcp://") or len(endpoint) <= len("opc.tcp://"):
        errors.append(f"opcua.endpoint must look like opc.tcp://host:4840, got {endpoint!r}")
    mode = o.get("mode", "subscribe")
    if mode not in ("subscribe", "poll"):
        errors.append(f"opcua.mode must be subscribe or poll, got {mode!r}")
    interval = int(_num(o, "interval_ms", 1000, 100, 3_600_000))
    timeout = float(_num(o, "timeout_s", 10.0, 1, 120))
    username = (str(o["username"]).strip() or None) if o.get("username") is not None else None
    password_env = (str(o["password_env"]).strip() or None) if o.get("password_env") is not None else None
    if username and not password_env:
        errors.append("opcua.username needs opcua.password_env (the name of the env var with the password)")
    security = str(o.get("security", "None")).strip()
    if security not in _SECURITY:
        errors.append(f"opcua.security must be one of {sorted(_SECURITY)}, got {security!r}")
    cert, pkey = _path(o.get("certificate"), base_dir), _path(o.get("private_key"), base_dir)
    if security != "None":
        if cert is None or pkey is None:
            errors.append("opcua.security other than None needs certificate and private_key paths")
        elif check_files:
            for f in (cert, pkey):
                if not f.is_file():
                    errors.append(f"file not found: {f}")
    allow_writable = o.get("allow_writable", False)
    if not isinstance(allow_writable, bool):
        errors.append("opcua.allow_writable must be true or false")
        allow_writable = False

    tags: list[TagMap] = []
    names: set[tuple[UUID, str]] = set()
    for i, t in enumerate(o.get("tags") or []):
        where = f"opcua.tags[{i}]"
        if not isinstance(t, Mapping):
            errors.append(f"{where} must be a table")
            continue
        extra = sorted(set(t) - _TAG_KEYS)
        if extra:
            errors.append(f"{where}: unknown keys {', '.join(extra)}")
        nid = _text(t.get("node_id"), "node_id", where, errors, 500)
        mid = _uuid(t.get("machine_id"), where, errors)
        tag = _text(t.get("tag"), "tag", where, errors, 200)
        unit = _text(t.get("unit"), "unit", where, errors, 40, required=False)
        if mid and tag:
            if (mid, tag) in names:
                errors.append(f"{where}: duplicate tag {tag!r} for machine {mid}")
            names.add((mid, tag))
        if nid and mid and tag:
            tags.append(TagMap(node_id=nid, machine_id=mid, tag=tag, unit=unit))

    states: list[StateMap] = []
    for i, st in enumerate(o.get("states") or []):
        where = f"opcua.states[{i}]"
        if not isinstance(st, Mapping):
            errors.append(f"{where} must be a table")
            continue
        extra = sorted(set(st) - _STATE_KEYS)
        if extra:
            errors.append(f"{where}: unknown keys {', '.join(extra)}")
        nid = _text(st.get("node_id"), "node_id", where, errors, 500)
        mid = _uuid(st.get("machine_id"), where, errors)
        reason_nid = _text(st.get("reason_node_id"), "reason_node_id", where, errors, 500, required=False)
        reasons = st.get("reasons") or {}
        if not isinstance(reasons, Mapping) or not all(isinstance(v, str) for v in reasons.values()):
            errors.append(f"{where}: reasons must be a table of code = \"text\"")
            reasons = {}
        rule = DEFAULT_RULE
        if any(k in st for k in STATES):
            try:
                rule = StateRule(**{k: tuple(st.get(k) or ()) for k in STATES})
            except (ValueError, TypeError) as e:
                errors.append(f"{where}: {e}")
        if nid and mid:
            states.append(StateMap(node_id=nid, machine_id=mid, rule=rule, reason_node_id=reason_nid,
                                   reasons={str(k).strip(): v[:500] for k, v in reasons.items()}))
    if not tags and not states and not any("tags[" in e or "states[" in e for e in errors):
        errors.append("map at least one node in [[opcua.tags]] or [[opcua.states]]")
    if len(tags) + len(states) > MAX_NODES:
        errors.append(f"at most {MAX_NODES} mapped nodes per collector")

    if errors:
        raise CollectorConfigError("Invalid OPC UA collector config:\n  - " + "\n  - ".join(errors),
                                   details={"errors": errors})
    return LiveConfig(
        api_url=api_url, api_key_env=api_key_env, state_dir=state_dir, proxy=str(proxy) if proxy else None,
        credential_target=raw.get("credential_target"), flush_interval_s=flush, max_buffer_rows=max_rows,
        opcua=OpcuaConfig(endpoint=endpoint, tags=tuple(tags), states=tuple(states), mode=mode,
                          interval_ms=interval, username=username, password_env=password_env, security=security,
                          certificate=cert, private_key=pkey, allow_writable=allow_writable, timeout_s=timeout))


__all__ = ["LiveConfig", "OpcuaConfig", "StateMap", "TagMap", "load_opcua_config", "parse_opcua_config"]
