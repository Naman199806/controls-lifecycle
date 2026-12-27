"""A live connection's local config (TOML on the collector host). Secrets live here as environment variable
NAMES only; the values are read on the host when the source is built and never leave it.

    api_url = "https://api.example.com"            # outbound HTTPS only
    api_key_env = "COLLECTOR_API_KEY"              # an ingest:write key for this tenant
    connection_id = "<uuid from the wizard>"
    state_dir = "C:/ProgramData/ControlsCollector/line1"
    flush_interval_s = 5
    health_interval_s = 60
    map_refresh_s = 60
    signal_map_file = "signal-map.toml"           # optional: read this local map instead of asking the API

    [source]                                       # one of the kinds below
    kind = "opcua"
    endpoint = "opc.tcp://10.0.0.5:4840"
    username = "readonly"
    password_env = "OPCUA_PASSWORD"

There is no key that writes, and unknown keys are refused, so a typo cannot silently enable anything.
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Optional
from uuid import UUID

from collector.errors import CollectorConfigError
from collector.sources.base import Source

COMMON = {"kind"}
KEYS: dict[str, set[str]] = {
    "opcua": {"endpoint", "username", "password_env", "security", "certificate", "private_key", "browse_depth", "queue_size",
              "session_timeout_s"},
    "mqtt": {"host", "port", "tls", "ca_file", "client_id", "username", "password_env", "topics", "value_path",
             "ts_path", "listen_seconds", "persistent_session"},
    "sql": {"dialect", "dsn_env", "sqlite_path", "allow_list", "query", "shape", "address_column", "ts_column",
            "value_column", "poll_seconds"},
    "pi": {"base_url", "username", "password_env", "data_server", "name_filter", "verify", "poll_seconds"},
    "canary": {"base_url", "token_env", "path", "verify", "poll_seconds"},
    "mes_rest": {"base_url", "path", "profile", "token_env", "username", "password_env", "address_field",
                 "value_field", "ts_field", "records_path", "verify", "poll_seconds"},
    "plc": {"protocol", "host", "port", "tags", "slot", "rack", "unit_id", "network", "station", "max_requests_per_s",
            "max_tags_per_packet", "max_connections", "timeout_s", "poll_seconds"},        # native drivers (brief 280)
}
KEYS["mes_sql"] = KEYS["sql"]
SECRET_KEYS = {"password", "token", "api_key", "apikey", "secret", "dsn"}


@dataclass(frozen=True)
class ConnectionConfig:
    api_url: str
    api_key_env: str
    connection_id: str
    kind: str
    source: Mapping[str, Any]
    state_dir: Path
    flush_interval_s: float = 5.0
    health_interval_s: float = 60.0
    map_refresh_s: float = 60.0
    reconnect_max_s: float = 60.0
    buffer_max_rows: Optional[int] = None       # only when someone sets it: the limit is disk space (brief 362)
    buffer_max_mb: int = 2048                    # all connections of the state folder together
    buffer_free_floor_mb: int = 1024             # free disk the buffers never use
    period_ms: int = 1000
    signal_map_file: Optional[Path] = None
    watch_every_s: Optional[float] = None        # how often delivery is checked (brief 333); None = by source kind
    watch_grace_s: Optional[float] = None        # how long a newer value may stay undelivered; None = by period
    quiet_after_s: float = 120.0                 # after this long with nothing new, health says "quiet", not "up"
    extra: dict = field(default_factory=dict)


def _num(raw: Mapping, key: str, default: float, lo: float, hi: float) -> float:
    try:
        v = float(raw.get(key, default))
    except (TypeError, ValueError) as e:
        raise CollectorConfigError(f"{key} must be a number") from e
    if not lo <= v <= hi:
        raise CollectorConfigError(f"{key} must be between {lo} and {hi}")
    return v


def parse_connection_config(raw: Mapping[str, Any], *, base_dir: Path = Path(".")) -> ConnectionConfig:
    api_url = str(raw.get("api_url") or "")
    if not api_url.startswith("https://"):
        raise CollectorConfigError("api_url must be an https:// URL (outbound HTTPS only)")
    try:
        cid = str(UUID(str(raw.get("connection_id"))))
    except ValueError as e:
        raise CollectorConfigError("connection_id must be the connection's UUID from the wizard") from e
    src = dict(raw.get("source") or {})
    kind = src.get("kind")
    if kind not in KEYS:
        raise CollectorConfigError(f"source.kind must be one of {', '.join(KEYS)}")
    for k in src:
        if k.lower() in SECRET_KEYS:
            raise CollectorConfigError(f"source.{k}: put secrets in an environment variable and name it with "
                                       f"{k}_env / password_env / token_env, never inline")
    unknown = sorted(set(src) - KEYS[kind] - COMMON)
    if unknown:
        raise CollectorConfigError(f"unknown keys in [source] for {kind}: {', '.join(unknown)} "
                                   "(live connections only read; there is no write option)")
    for k in ("allow_list", "sqlite_path", "ca_file"):               # relative to the config file
        if src.get(k) and not Path(str(src[k])).is_absolute():
            src[k] = str(base_dir / str(src[k]))
    smf = raw.get("signal_map_file")
    smf_path = (Path(str(smf)) if Path(str(smf)).is_absolute() else base_dir / str(smf)) if smf else None
    state = Path(str(raw.get("state_dir") or "state"))
    return ConnectionConfig(
        api_url=api_url.rstrip("/"), api_key_env=str(raw.get("api_key_env") or "COLLECTOR_API_KEY"),
        connection_id=cid, kind=kind, source=src, state_dir=state if state.is_absolute() else base_dir / state,
        flush_interval_s=_num(raw, "flush_interval_s", 5, 0.01, 3600),
        health_interval_s=_num(raw, "health_interval_s", 60, 0.01, 3600),
        map_refresh_s=_num(raw, "map_refresh_s", 60, 0.01, 3600),
        reconnect_max_s=_num(raw, "reconnect_max_s", 60, 0.01, 3600),
        buffer_max_rows=(int(_num(raw, "buffer_max_rows", 0, 1000, 50_000_000)) if "buffer_max_rows" in raw else None),
        buffer_max_mb=int(_num(raw, "buffer_max_mb", 2048, 100, 1_000_000)),
        buffer_free_floor_mb=int(_num(raw, "buffer_free_floor_mb", 1024, 0, 1_000_000)),
        period_ms=int(_num(raw, "period_ms", 1000, 50, 600_000)), signal_map_file=smf_path)


def load_connection_config(path: str | Path) -> ConnectionConfig:
    p = Path(path)
    if not p.is_file():
        raise CollectorConfigError(f"Config file not found: {p}")
    try:
        raw = tomllib.loads(p.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise CollectorConfigError(f"Config file is not valid TOML: {e}") from e
    return parse_connection_config(raw, base_dir=p.parent)


def _secret(env: Mapping[str, str], name: Optional[str]) -> Optional[str]:
    if not name:
        return None
    if name not in env:
        raise CollectorConfigError(f"environment variable {name} is not set on this host")
    return env[name]


def make_source(cfg: ConnectionConfig, env: Optional[Mapping[str, str]] = None) -> Source:
    """Build the read-only adapter for the config, reading secrets from this host's environment."""
    env = os.environ if env is None else env
    s = cfg.source
    from collector import sources as src

    if cfg.kind == "opcua":
        return src.OpcuaSource(str(s["endpoint"]), username=s.get("username"),
                               password=_secret(env, s.get("password_env")), security=s.get("security", "None"),
                               certificate=s.get("certificate"), private_key=s.get("private_key"),
                               browse_depth=int(s.get("browse_depth", 4)),
                               queue_size=int(s.get("queue_size", 1000)),
                               session_timeout_s=float(s.get("session_timeout_s", 300)))
    if cfg.kind == "mqtt":
        from collector.mqtt.config import BrokerConfig

        broker = BrokerConfig(host=str(s["host"]), client_id=str(s.get("client_id") or f"collector-{cfg.connection_id[:8]}"),
                              port=int(s.get("port", 8883)), tls=bool(s.get("tls", True)),
                              ca_file=Path(s["ca_file"]) if s.get("ca_file") else None, username=s.get("username"),
                              password_env=s.get("password_env"),
                              persistent_session=bool(s.get("persistent_session", True)))
        kw: dict[str, Any] = {k: s[k] for k in ("value_path", "ts_path", "listen_seconds") if k in s}
        if s.get("topics"):
            kw["topics"] = list(s["topics"])
        return src.MqttSource(broker, password=_secret(env, s.get("password_env")), **kw)
    if cfg.kind in ("sql", "mes_sql"):
        from collector.sql.allowlist import AllowList
        from collector.sql.source import SqlSource, sqlite_readonly

        allow = AllowList.from_toml(s["allow_list"])
        dialect = s.get("dialect", "mssql")
        if dialect == "sqlite":
            connect = (lambda p=s["sqlite_path"]: sqlite_readonly(p))
        else:
            dsn = _secret(env, s.get("dsn_env"))

            def connect(d=dsn, dia=dialect):
                if dia == "postgres":
                    import psycopg
                    return psycopg.connect(d)
                import pyodbc  # mssql / mysql through ODBC
                return pyodbc.connect(d, readonly=True)
        cls = src.MesSqlSource if cfg.kind == "mes_sql" else src.SqlSignalSource
        return cls(SqlSource(connect, allow, dialect=dialect), str(s["query"]), shape=s.get("shape", "long"),
                   address_column=s.get("address_column", "address"), ts_column=s.get("ts_column", "ts"),
                   value_column=s.get("value_column", "value"), poll_seconds=float(s.get("poll_seconds", 10)))
    if cfg.kind == "plc":
        from collector.sources.plc import make_plc_source

        tags = s.get("tags") or []
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise CollectorConfigError("source.tags must be a list of addresses")
        try:
            plc = make_plc_source(str(s.get("protocol", "")),
                                  {k: v for k, v in s.items() if k not in ("kind", "protocol", "tags")})
        except (ValueError, TypeError) as e:
            raise CollectorConfigError(str(e)) from e
        plc.tags = tuple(tags)
        return plc
    pw = _secret(env, s.get("password_env"))
    auth = (str(s["username"]), pw or "") if s.get("username") else None
    token = _secret(env, s.get("token_env"))
    if cfg.kind == "pi":
        http = src.ReadOnlyHttp(str(s["base_url"]), auth=auth, verify=s.get("verify", True))
        return src.PiWebApiSource(http, data_server=s.get("data_server"), name_filter=s.get("name_filter", "*"),
                                  poll_seconds=float(s.get("poll_seconds", 10)))
    if cfg.kind == "canary":
        http = src.ReadOnlyHttp(str(s["base_url"]), verify=s.get("verify", True))
        return src.CanarySource(http, api_token=token, path=s.get("path", ""),
                                poll_seconds=float(s.get("poll_seconds", 10)))
    headers = {"Authorization": f"Bearer {token}"} if token else None
    http = src.ReadOnlyHttp(str(s["base_url"]), headers=headers, auth=auth, verify=s.get("verify", True))
    return src.MesRestSource(http, str(s.get("path", "/")), profile=s.get("profile", "generic"),
                             address_field=s.get("address_field"), value_field=s.get("value_field"),
                             ts_field=s.get("ts_field"), records_path=s.get("records_path"),
                             poll_seconds=float(s.get("poll_seconds", 15)))


__all__ = ["ConnectionConfig", "KEYS", "load_connection_config", "make_source", "parse_connection_config"]
