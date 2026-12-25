"""MQTT collector config (TOML). Secrets are never in the file: only the names of env vars holding them.

    [api]        api_url, api_key_env, allow_insecure_http
    [broker]     host, port, tls, ca_file, client_id, username, password_env, keepalive_s, allow_insecure
    [[json_topic]]   plain JSON topics -> one tag (kind = "sample") or a machine state (kind = "state")
    [[sparkplug]]    Sparkplug B edge node / device -> machine, metric map, state + reason metrics
    batch_seconds, max_batch

See docs/integrations/mqtt.md for a full example.
"""
from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Mapping, Optional
from urllib.parse import urlparse
from uuid import UUID

from collector.errors import CollectorConfigError

STATES = ("running", "stopped", "faulted", "idle")
MAX_UPLOAD_SAMPLES = 5000           # POST /collector/samples cap (brief 85)

# Default state rule table: raw value (lower-cased text) -> state. A binding's `states` table is merged
# over this, so plants with numeric codes (PackML, vendor enums) map their own values.
DEFAULT_STATES: dict[str, str] = {
    **{k: "running" for k in ("running", "run", "producing", "production", "execute", "executing", "started",
                              "auto", "true")},
    **{k: "stopped" for k in ("stopped", "stop", "stopping", "down", "off", "held", "holding", "paused",
                              "false")},
    **{k: "faulted" for k in ("faulted", "fault", "error", "alarm", "aborted", "aborting", "tripped", "e-stop",
                              "estop", "emergency stop")},
    **{k: "idle" for k in ("idle", "starved", "blocked", "waiting", "standby", "ready", "suspended")},
}

_TOP_KEYS = {"api", "broker", "json_topic", "sparkplug", "batch_seconds", "max_batch"}
_API_KEYS = {"api_url", "api_key_env", "allow_insecure_http"}
_BROKER_KEYS = {"host", "port", "tls", "ca_file", "client_id", "username", "password_env", "keepalive_s",
                "allow_insecure", "persistent_session"}
_JSON_KEYS = {"topic", "machine_id", "kind", "tag", "unit", "value_key", "ts_key", "reason_code_key",
              "reason_text_key", "states"}
_SPB_KEYS = {"group_id", "edge_node_id", "device_id", "machine_id", "metrics", "all_metrics", "state_metric",
             "reason_code_metric", "reason_text_metric", "states"}
_SECRET_KEYS = {"api_key", "key", "token", "password", "secret"}


@dataclass(frozen=True)
class BrokerConfig:
    host: str
    client_id: str
    port: int = 8883
    tls: bool = True
    ca_file: Optional[Path] = None
    username: Optional[str] = None
    password_env: Optional[str] = None
    keepalive_s: int = 30
    persistent_session: bool = True       # the broker holds QoS 1 messages for us while we are away


@dataclass(frozen=True)
class MetricMap:
    tag: str
    unit: Optional[str] = None


@dataclass(frozen=True)
class JsonBinding:
    topic: str
    machine_id: str
    kind: Literal["sample", "state"]
    tag: Optional[str]
    unit: Optional[str]
    value_key: Optional[str]
    ts_key: Optional[str]
    reason_code_key: Optional[str]
    reason_text_key: Optional[str]
    states: dict[str, str]


@dataclass(frozen=True)
class SparkplugBinding:
    group_id: str
    edge_node_id: str
    device_id: Optional[str]
    machine_id: str
    metrics: dict[str, MetricMap]
    all_metrics: bool
    state_metric: Optional[str]
    reason_code_metric: Optional[str]
    reason_text_metric: Optional[str]
    states: dict[str, str]


@dataclass(frozen=True)
class MqttConfig:
    api_url: str
    api_key_env: str
    broker: BrokerConfig
    json_topics: list[JsonBinding] = field(default_factory=list)
    sparkplug: list[SparkplugBinding] = field(default_factory=list)
    batch_seconds: float = 5.0
    max_batch: int = MAX_UPLOAD_SAMPLES


def state_key(raw: Any) -> Optional[str]:
    """The lookup key for a raw state value: lower-cased text; whole numbers as '3' (3 == 3.0 == '3')."""
    if isinstance(raw, bool):
        return "true" if raw else "false"
    if isinstance(raw, (int, float)):
        if isinstance(raw, float) and (not math.isfinite(raw) or not raw.is_integer()):
            return None
        return str(int(raw))
    if isinstance(raw, str):
        k = " ".join(raw.strip().lower().split())
        return k or None
    return None


def normalize_state(raw: Any, table: Mapping[str, str]) -> Optional[str]:
    k = state_key(raw)
    return table.get(k) if k is not None else None


def _is_uuid(v: Any) -> bool:
    try:
        UUID(str(v))
    except ValueError:
        return False
    return True


def _check_filter(topic: str, where: str, errors: list[str]) -> None:
    levels = topic.split("/")
    if not topic or any(("#" in lv and lv != "#") or ("+" in lv and lv != "+") for lv in levels) \
            or ("#" in levels and levels[-1] != "#"):
        errors.append(f"{where}: topic {topic!r} has a misplaced wildcard (+ and # must fill a whole level, "
                      "# only last)")
    if topic.startswith("spBv1.0/") and len(levels) > 2 and levels[2] in ("NCMD", "DCMD", "STATE", "+", "#"):
        errors.append(f"{where}: topic {topic!r} would subscribe to Sparkplug command or host STATE messages; "
                      "use [[sparkplug]] for Sparkplug B")


def _states(raw: Any, where: str, errors: list[str]) -> dict[str, str]:
    table = dict(DEFAULT_STATES)
    if raw is None:
        return table
    if not isinstance(raw, Mapping):
        errors.append(f"{where}: states must be a table of raw value -> state")
        return table
    for k, v in raw.items():
        if v not in STATES:
            errors.append(f"{where}: state must be one of {', '.join(STATES)} (got {v!r} for {k!r})")
            continue
        key = state_key(k)
        if key is not None:
            table[key] = v
    return table


def _opt_str(d: Mapping, key: str) -> Optional[str]:
    v = d.get(key)
    return str(v).strip() or None if v is not None else None


def _secrets(d: Mapping, where: str, errors: list[str]) -> set[str]:
    found = {k for k in d if k.lower() in _SECRET_KEYS}
    if found:
        errors.append(f"secrets must not be in the config file ({where}: {', '.join(sorted(found))}); "
                      "put the name of an environment variable in password_env / api_key_env instead")
    return found


def _unknown(d: Mapping, allowed: set[str], skip: set[str], where: str, errors: list[str]) -> None:
    extra = sorted(set(d) - allowed - skip)
    if extra:
        errors.append(f"{where}: unknown keys: {', '.join(extra)}")


def parse_mqtt_config(raw: Mapping, *, base_dir: Path = Path(".")) -> MqttConfig:
    errors: list[str] = []
    _unknown(raw, _TOP_KEYS, _secrets(raw, "top level", errors), "top level", errors)

    api = raw.get("api") or {}
    _unknown(api, _API_KEYS, _secrets(api, "api", errors), "api", errors)
    api_url = str(api.get("api_url", "")).rstrip("/")
    u = urlparse(api_url)
    if not api_url:
        errors.append("api.api_url is required")
    elif u.scheme not in ("https", "http") or not u.netloc:
        errors.append(f"api.api_url must be an absolute https URL, got {api_url!r}")
    elif u.scheme == "http" and not api.get("allow_insecure_http", False):
        errors.append("api.api_url must use https (allow_insecure_http = true only for local testing)")
    api_key_env = str(api.get("api_key_env", "")).strip()
    if not api_key_env:
        errors.append("api.api_key_env is required (name of the env var holding the API key)")

    b = raw.get("broker") or {}
    _unknown(b, _BROKER_KEYS, _secrets(b, "broker", errors), "broker", errors)
    host = str(b.get("host", "")).strip()
    if not host:
        errors.append("broker.host is required")
    client_id = str(b.get("client_id", "")).strip()
    if not client_id:
        errors.append("broker.client_id is required (one unique id per collector)")
    tls = bool(b.get("tls", not b.get("allow_insecure", False)))
    if not tls and not b.get("allow_insecure", False):
        errors.append("broker.tls must be true (allow_insecure = true only for a broker on the same host)")
    port = b.get("port", 8883 if tls else 1883)
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        errors.append("broker.port must be 1-65535")
        port = 8883
    keepalive = b.get("keepalive_s", 30)
    if isinstance(keepalive, bool) or not isinstance(keepalive, int) or not 5 <= keepalive <= 3600:
        errors.append("broker.keepalive_s must be 5-3600")
        keepalive = 30
    ca = _opt_str(b, "ca_file")
    ca_path = None if ca is None else (Path(ca) if Path(ca).is_absolute() else base_dir / ca)
    broker = BrokerConfig(host=host, client_id=client_id, port=port, tls=tls, ca_file=ca_path,
                          username=_opt_str(b, "username"), password_env=_opt_str(b, "password_env"),
                          keepalive_s=keepalive, persistent_session=bool(b.get("persistent_session", True)))

    json_topics: list[JsonBinding] = []
    for i, j in enumerate(raw.get("json_topic") or []):
        where = f"json_topic[{i}]"
        _unknown(j, _JSON_KEYS, _secrets(j, where, errors), where, errors)
        topic = str(j.get("topic", "")).strip()
        _check_filter(topic, where, errors)
        if not _is_uuid(j.get("machine_id")):
            errors.append(f"{where}: machine_id must be a UUID (copy it from the machine page)")
        kind = j.get("kind", "sample")
        if kind not in ("sample", "state"):
            errors.append(f"{where}: kind must be sample or state")
        tag = _opt_str(j, "tag")
        if kind == "sample" and not tag:
            errors.append(f"{where}: tag is required for a sample topic")
        json_topics.append(JsonBinding(
            topic=topic, machine_id=str(j.get("machine_id")), kind=kind, tag=tag, unit=_opt_str(j, "unit"),
            value_key=_opt_str(j, "value_key"), ts_key=_opt_str(j, "ts_key"),
            reason_code_key=_opt_str(j, "reason_code_key"), reason_text_key=_opt_str(j, "reason_text_key"),
            states=_states(j.get("states"), where, errors)))

    sparkplug: list[SparkplugBinding] = []
    for i, s in enumerate(raw.get("sparkplug") or []):
        where = f"sparkplug[{i}]"
        _unknown(s, _SPB_KEYS, _secrets(s, where, errors), where, errors)
        ids = {}
        for key in ("group_id", "edge_node_id", "device_id"):
            v = _opt_str(s, key)
            if v is None and key != "device_id":
                errors.append(f"{where}: {key} is required")
            if v is not None and any(c in v for c in "/+#"):
                errors.append(f"{where}: {key} must not contain / + or #")
            ids[key] = v
        if not _is_uuid(s.get("machine_id")):
            errors.append(f"{where}: machine_id must be a UUID (copy it from the machine page)")
        metrics: dict[str, MetricMap] = {}
        raw_metrics = s.get("metrics") or {}
        if not isinstance(raw_metrics, Mapping):
            errors.append(f"{where}: metrics must be a table of metric name -> {{ tag, unit }}")
            raw_metrics = {}
        for name, m in raw_metrics.items():
            if isinstance(m, str):
                metrics[name] = MetricMap(tag=m)
            elif isinstance(m, Mapping) and _opt_str(m, "tag"):
                metrics[name] = MetricMap(tag=_opt_str(m, "tag"), unit=_opt_str(m, "unit"))
            else:
                errors.append(f"{where}: metric {name!r} needs a tag")
        all_metrics = bool(s.get("all_metrics", False))
        state_metric = _opt_str(s, "state_metric")
        if not metrics and not all_metrics and not state_metric:
            errors.append(f"{where}: map at least one metric, set all_metrics = true, or set state_metric")
        sparkplug.append(SparkplugBinding(
            group_id=ids["group_id"] or "", edge_node_id=ids["edge_node_id"] or "", device_id=ids["device_id"],
            machine_id=str(s.get("machine_id")), metrics=metrics, all_metrics=all_metrics,
            state_metric=state_metric, reason_code_metric=_opt_str(s, "reason_code_metric"),
            reason_text_metric=_opt_str(s, "reason_text_metric"), states=_states(s.get("states"), where, errors)))

    if not json_topics and not sparkplug:
        errors.append("configure at least one [[json_topic]] or [[sparkplug]] binding")

    batch_seconds = raw.get("batch_seconds", 5.0)
    if isinstance(batch_seconds, bool) or not isinstance(batch_seconds, (int, float)) or not 0.5 <= batch_seconds <= 300:
        errors.append("batch_seconds must be 0.5-300")
        batch_seconds = 5.0
    max_batch = raw.get("max_batch", MAX_UPLOAD_SAMPLES)
    if isinstance(max_batch, bool) or not isinstance(max_batch, int) or not 1 <= max_batch <= MAX_UPLOAD_SAMPLES:
        errors.append(f"max_batch must be 1-{MAX_UPLOAD_SAMPLES} (the upload API cap)")
        max_batch = MAX_UPLOAD_SAMPLES

    if errors:
        raise CollectorConfigError("Invalid MQTT collector config:\n  - " + "\n  - ".join(errors),
                                   details={"errors": errors})
    return MqttConfig(api_url=api_url, api_key_env=api_key_env, broker=broker, json_topics=json_topics,
                      sparkplug=sparkplug, batch_seconds=float(batch_seconds), max_batch=max_batch)


def load_mqtt_config(path: str | Path) -> MqttConfig:
    p = Path(path)
    if not p.is_file():
        raise CollectorConfigError(f"Config file not found: {p}", details={"path": str(p)})
    try:
        raw = tomllib.loads(p.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise CollectorConfigError(f"Config file is not valid TOML: {e}", details={"path": str(p)}) from e
    return parse_mqtt_config(raw, base_dir=p.parent)


def subscriptions(cfg: MqttConfig) -> list[str]:
    """Topic filters to subscribe to. Sparkplug: birth / data / death only, never NCMD, DCMD or STATE."""
    subs: list[str] = []
    for j in cfg.json_topics:
        subs.append(j.topic)
    for g, n in dict.fromkeys((s.group_id, s.edge_node_id) for s in cfg.sparkplug):
        subs += [f"spBv1.0/{g}/{t}/{n}" for t in ("NBIRTH", "NDATA", "NDEATH")]
        subs += [f"spBv1.0/{g}/{t}/{n}/+" for t in ("DBIRTH", "DDATA", "DDEATH")]
    return list(dict.fromkeys(subs))
