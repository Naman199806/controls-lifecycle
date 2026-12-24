"""MQTT message -> samples and machine-state events. Pure: no network, no clock unless injected.

Sparkplug B session rules (spec 3.0, host-side subset for a passive subscriber):
  * NBIRTH starts a node session: seq restarts, aliases and device births are forgotten, bdSeq recorded.
  * DBIRTH adds device metric names / aliases. Births carry current values, so they also yield samples.
  * NDATA / DDATA before a birth (for example after the collector restarts) are dropped and counted:
    a host would normally send an NCMD "Rebirth" request, but this collector never publishes, so it
    waits for the edge node's next birth (edge nodes rebirth whenever they reconnect).
  * seq is 0-255 per edge node across all its messages; a gap is counted and the collector re-syncs.
  * NDEATH with the bdSeq of the current birth ends the session; a stale NDEATH (older bdSeq) is ignored.
  * NCMD / DCMD / STATE are never subscribed to and are ignored if they arrive.
"""
from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Literal, Optional

from collector.mqtt.config import JsonBinding, MqttConfig, SparkplugBinding, normalize_state
from collector.mqtt.errors import MqttPayloadError
from collector.mqtt.sparkplug import COMMAND_TYPES, Metric, Topic, as_number, decode, parse_topic

log = logging.getLogger("collector.mqtt")

MAX_JSON_BYTES = 256 * 1024
_SESSION_METRICS = ("bdSeq",)
_SESSION_PREFIX = "Node Control/"


def _iso(ts: datetime) -> str:
    return ts.astimezone(timezone.utc).isoformat(timespec="milliseconds" if ts.microsecond else "seconds") \
        .replace("+00:00", "Z")


@dataclass(frozen=True)
class Sample:
    tag: str
    ts: datetime
    value: float
    unit: Optional[str]

    def as_json(self) -> dict:
        return {"tag": self.tag, "ts": _iso(self.ts), "value": self.value, "unit": self.unit}


@dataclass(frozen=True)
class StateEvent:
    state: str
    ts: datetime
    reason_code: Optional[str]
    reason_text: Optional[str]

    def as_json(self) -> dict:
        return {"kind": "state", "state": self.state, "ts": _iso(self.ts), "reason_code": self.reason_code,
                "reason_text": self.reason_text}


@dataclass(frozen=True)
class Output:
    machine_id: str
    kind: Literal["sample", "event"]
    item: Any   # Sample | StateEvent


@dataclass
class Stats:
    messages: int = 0
    samples: int = 0
    events: int = 0
    invalid: int = 0
    non_numeric: int = 0
    unknown_state: int = 0
    unknown_alias: int = 0
    awaiting_birth: int = 0
    seq_gaps: int = 0
    stale_deaths: int = 0
    ignored: int = 0


@dataclass
class _Node:
    bdseq: Optional[int]
    next_seq: Optional[int]
    aliases: dict[int, str] = field(default_factory=dict)
    devices: set[str] = field(default_factory=set)


def _text(v: Any) -> Optional[str]:
    if v is None or isinstance(v, bytes):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    return s[:200] or None


def topic_matches(filter_: str, topic: str) -> bool:
    f, t = filter_.split("/"), topic.split("/")
    for i, lv in enumerate(f):
        if lv == "#":
            return True
        if i >= len(t) or (lv != "+" and lv != t[i]):
            return False
    return len(f) == len(t)


def _dig(obj: Any, path: Optional[str]) -> Any:
    if not path:
        return obj
    for part in path.split("."):
        if not isinstance(obj, dict) or part not in obj:
            return None
        obj = obj[part]
    return obj


def _parse_ts(v: Any) -> Optional[datetime]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        if not math.isfinite(v) or v <= 0:
            return None
        secs = v / 1000.0 if v > 1e11 else float(v)      # epoch ms or epoch s
        try:
            return datetime.fromtimestamp(secs, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(v, str):
        try:
            d = datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
    return None


class LiveMapper:
    def __init__(self, cfg: MqttConfig, *, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.cfg = cfg
        self.clock = clock
        self.stats = Stats()
        self._nodes: dict[tuple[str, str], _Node] = {}
        self._state: dict[str, tuple[str, Optional[str]]] = {}     # machine -> (state, reason_code)
        self._reason: dict[str, tuple[Optional[str], Optional[str]]] = {}
        self._spb: dict[tuple[str, str, Optional[str]], list[SparkplugBinding]] = {}
        for b in cfg.sparkplug:
            self._spb.setdefault((b.group_id, b.edge_node_id, b.device_id), []).append(b)

    def node_online(self, group_id: str, edge_node_id: str) -> bool:
        return (group_id, edge_node_id) in self._nodes

    # ---- entry point --------------------------------------------------------------------------

    def handle(self, topic: str, data: bytes) -> list[Output]:
        self.stats.messages += 1
        if topic.startswith("spBv1.0/"):
            t = parse_topic(topic)
            if t is None or t.message_type in COMMAND_TYPES:
                self.stats.ignored += 1
                return []
            try:
                return self._sparkplug(t, data)
            except MqttPayloadError as e:
                self.stats.invalid += 1
                log.warning("mqtt.payload_invalid", extra={"topic": topic, "code": e.code})
                return []
        out: list[Output] = []
        for b in self.cfg.json_topics:
            if topic_matches(b.topic, topic):
                out += self._json(b, data)
        return out

    # ---- state events -------------------------------------------------------------------------

    def _state_change(self, machine: str, raw: Any, table: dict[str, str], ts: datetime, *,
                      historical: bool = False) -> list[Output]:
        state = normalize_state(raw, table)
        if state is None:
            self.stats.unknown_state += 1
            return []
        if historical:              # a past value (store-and-forward): kept with its time, not the current state
            self.stats.events += 1
            return [Output(machine, "event", StateEvent(state=state, ts=ts, reason_code=None, reason_text=None))]
        code, text = self._reason.get(machine, (None, None)) if state != "running" else (None, None)
        if self._state.get(machine, (None, None))[0] == state:
            return []
        self._state[machine] = (state, code)
        self.stats.events += 1
        return [Output(machine, "event", StateEvent(state=state, ts=ts, reason_code=code, reason_text=text))]

    def _sample(self, machine: str, tag: str, unit: Optional[str], value: Any, ts: datetime) -> list[Output]:
        v = as_number(value)
        if v is None:
            self.stats.non_numeric += 1
            return []
        self.stats.samples += 1
        return [Output(machine, "sample", Sample(tag=tag, ts=ts, value=v, unit=unit))]

    # ---- JSON ---------------------------------------------------------------------------------

    def _json(self, b: JsonBinding, data: bytes) -> list[Output]:
        if len(data) > MAX_JSON_BYTES:
            self.stats.invalid += 1
            return []
        try:
            body = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self.stats.invalid += 1
            return []
        ts = (_parse_ts(_dig(body, b.ts_key)) if b.ts_key and isinstance(body, dict) else None) or self.clock()
        value = _dig(body, b.value_key) if isinstance(body, dict) else body
        if b.kind == "state":
            if isinstance(body, dict):
                self._reason[b.machine_id] = (_text(_dig(body, b.reason_code_key)) if b.reason_code_key else None,
                                              _text(_dig(body, b.reason_text_key)) if b.reason_text_key else None)
            return self._state_change(b.machine_id, value, b.states, ts)
        return self._sample(b.machine_id, b.tag or b.topic, b.unit, value, ts)

    # ---- Sparkplug B --------------------------------------------------------------------------

    def _check_seq(self, node: _Node, seq: Optional[int], topic: Topic) -> None:
        if seq is None:
            return
        if node.next_seq is not None and seq != node.next_seq:
            self.stats.seq_gaps += 1
            log.warning("mqtt.sparkplug_seq_gap", extra={"group": topic.group_id, "node": topic.edge_node_id,
                                                          "expected": node.next_seq, "got": seq})
        node.next_seq = (seq + 1) % 256

    def _sparkplug(self, t: Topic, data: bytes) -> list[Output]:
        mtype = t.message_type
        p = decode(data)
        node = self._nodes.get(t.node_key)

        if mtype == "NBIRTH":
            bd = next((m.value for m in p.metrics if m.name == "bdSeq" and isinstance(m.value, int)), None)
            node = _Node(bdseq=bd, next_seq=None)
            self._nodes[t.node_key] = node
            self._check_seq(node, p.seq, t)
        elif mtype == "NDEATH":
            bd = next((m.value for m in p.metrics if m.name == "bdSeq" and isinstance(m.value, int)), None)
            if node is not None and (node.bdseq is None or bd is None or bd == node.bdseq):
                del self._nodes[t.node_key]
            else:
                self.stats.stale_deaths += 1
            return []
        elif node is None:
            self.stats.awaiting_birth += 1
            return []
        else:
            self._check_seq(node, p.seq, t)
            if mtype == "DDEATH":
                node.devices.discard(t.device_id or "")
                return []
            if mtype == "DBIRTH":
                node.devices.add(t.device_id or "")
            elif mtype == "DDATA" and t.device_id not in node.devices:
                self.stats.awaiting_birth += 1
                return []

        birth = mtype in ("NBIRTH", "DBIRTH")
        named: list[tuple[str, Metric]] = []
        for m in p.metrics:
            name = m.name
            if birth and name and m.alias is not None:
                node.aliases[m.alias] = name
            if not name and m.alias is not None:
                name = node.aliases.get(m.alias)
                if name is None:
                    self.stats.unknown_alias += 1
                    continue
            if name:
                named.append((name, m))

        out: list[Output] = []
        now = self.clock()
        for b in self._spb.get((t.group_id, t.edge_node_id, t.device_id), []):
            # reasons first, so a stop and its reason in one message become one event
            for name, m in named:
                if m.is_null or m.is_historical:
                    continue
                if name == b.reason_code_metric or name == b.reason_text_metric:
                    code, text = self._reason.get(b.machine_id, (None, None))
                    if name == b.reason_code_metric:
                        code = _text(m.value)
                    else:
                        text = _text(m.value)
                    self._reason[b.machine_id] = (code, text)
            for name, m in named:
                if m.is_null or (m.is_historical and m.timestamp is None):
                    continue
                ts = m.timestamp or p.timestamp or now
                if name == b.state_metric:
                    out += self._state_change(b.machine_id, m.value, b.states, ts, historical=m.is_historical)
                elif name in b.metrics:
                    mm = b.metrics[name]
                    out += self._sample(b.machine_id, mm.tag, mm.unit, m.value, ts)
                elif b.all_metrics and name not in (b.reason_code_metric, b.reason_text_metric) \
                        and name not in _SESSION_METRICS and not name.startswith(_SESSION_PREFIX):
                    if as_number(m.value) is not None:
                        out += self._sample(b.machine_id, name, None, m.value, ts)
        return out


__all__ = ["LiveMapper", "Output", "Sample", "StateEvent", "Stats", "topic_matches"]
