"""MQTT source, plain JSON topics and Sparkplug B, on the existing subscribe-only client.

Addresses:
  * Sparkplug B: "group/edge node/device/metric name" (device empty for node metrics), from NBIRTH / DBIRTH /
    NDATA / DDATA. Aliases are resolved from the birth certificates. Command topics (NCMD / DCMD) and host STATE
    are refused as subscriptions by `ReadOnlyMqttClient`, and this module never publishes.
  * Any other topic: the topic itself, value from the JSON payload's `value_path` (default "value"; a bare number
    or word payload is the value) and time from `ts_path` (default "ts"; else the time it arrived).

Browse lists every address seen since connect (listen a few seconds after connecting so retained and birth
messages arrive). Read returns the newest value of each address seen.

Nothing lost on a reconnect (brief 336): the client keeps a persistent QoS 1 session, so the broker holds what was
published while we were away; values that arrive before the runner has subscribed are held and handed over then. A
Sparkplug metric flagged historical is delivered with its own time and never becomes the current value. When the
broker did not keep the session, or a Sparkplug sequence number is missing, that stretch is a gap.
"""
from __future__ import annotations

import asyncio
import json
import threading
from collections import deque
from datetime import datetime, timedelta
from typing import Any, Callable, Optional, Sequence

from collector.mqtt.config import BrokerConfig
from collector.mqtt.sparkplug import decode, parse_topic
from collector.sources.base import MAX_BROWSE, Callback, Node, Source, SourceGap, Value, now, utc

SPARKPLUG_DATA = {"NBIRTH", "DBIRTH", "NDATA", "DDATA"}
BACKLOG_MAX = 100_000
NO_SESSION = "the broker did not keep our session, so what was published meanwhile is not held for us"
SEQ_MISSING = "a Sparkplug message is missing (its sequence number was skipped)"


def _dig(obj: Any, path: Optional[str]) -> Any:
    if not path:
        return obj
    for part in path.split("."):
        if not isinstance(obj, dict) or part not in obj:
            return None
        obj = obj[part]
    return obj


class MqttSource(Source):
    kind = "mqtt"
    _direct_read = False            # read() is the newest message received, so it cannot show what was missed

    def __init__(self, broker: BrokerConfig, *, password: Optional[str] = None,
                 topics: Sequence[str] = ("spBv1.0/+/NBIRTH/#", "spBv1.0/+/DBIRTH/#", "spBv1.0/+/NDATA/#",
                                          "spBv1.0/+/DDATA/#", "spBv1.0/+/DDEATH/#"),
                 value_path: str = "value", ts_path: str = "ts", listen_seconds: float = 3.0,
                 client_factory: Optional[Callable[[BrokerConfig, Optional[str]], Any]] = None) -> None:
        super().__init__()
        self.broker = broker
        self.topics = list(topics)
        self.value_path = value_path
        self.ts_path = ts_path
        self.listen_seconds = listen_seconds
        self._password = password
        self._factory = client_factory
        self._client: Any = None
        self._lock = threading.Lock()
        self._latest: dict[str, Value] = {}
        self._aliases: dict[tuple[str, str, str], dict[int, str]] = {}
        self._subs: list[tuple[frozenset[str], Callback, asyncio.AbstractEventLoop]] = []
        self._backlog: deque[Value] = deque(maxlen=BACKLOG_MAX)
        self._gaps: list[SourceGap] = []
        self._down_at: Optional[datetime] = None
        self._session_present = False
        self._seq: dict[tuple[str, str], tuple[int, datetime]] = {}       # next expected, time of the last message

    @property
    def connected(self) -> bool:
        return self._client is not None and self._client.connected.is_set()

    # ---- messages (network thread) -----------------------------------------------------------

    def on_message(self, topic: str, data: bytes) -> list[Value]:
        """Decode one message into Values, remember the newest per address and pass them to subscribers."""
        old: list[Value] = []
        if topic.startswith("spBv1.0/"):
            values, old = self._sparkplug(topic, data)
        else:
            values = self._plain(topic, data)
        with self._lock:
            for v in values:
                cur = self._latest.get(v.address)
                if cur is None or v.ts >= cur.ts:
                    self._latest[v.address] = v
            values = old + values
            subs = list(self._subs)
            if not subs and self._session_present:       # queued for us by the broker: hand over on subscribe
                self._backlog.extend(values)
        for wanted, cb, loop in subs:
            for v in values:
                if v.address in wanted:
                    loop.call_soon_threadsafe(cb, v)
        return values

    def _sparkplug(self, topic: str, data: bytes) -> tuple[list[Value], list[Value]]:
        """(current values, historical values)."""
        t = parse_topic(topic)
        if t is None or t.message_type not in SPARKPLUG_DATA | {"DDEATH"}:
            return [], []
        try:
            p = decode(data)
        except Exception:
            return [], []
        self._check_seq(t, p)
        if t.message_type == "DDEATH":
            return [], []
        if t.message_type == "NBIRTH":                  # a new session of the node: earlier aliases mean nothing
            for k in [k for k in self._aliases if k[:2] == t.node_key]:
                del self._aliases[k]
        key = (t.group_id, t.edge_node_id, t.device_id or "")
        aliases = self._aliases.setdefault(key, {})
        out: list[Value] = []
        old: list[Value] = []
        for m in p.metrics:
            if m.name and m.alias is not None:
                aliases[m.alias] = m.name
            name = m.name or (aliases.get(m.alias) if m.alias is not None else None)
            if not name or name.startswith(("Node Control/", "bdSeq")):
                continue
            if m.is_historical and m.timestamp is None:          # a past value with no time of its own: unusable
                continue
            ts = m.timestamp or p.timestamp or now()
            (old if m.is_historical else out).append(Value(address=f"{t.group_id}/{t.edge_node_id}/{t.device_id or ''}/{name}",
                             value=None if m.is_null else m.value, ts=ts, good=not m.is_null))
        return out, old

    def _check_seq(self, t: Any, p: Any) -> None:
        if p.seq is None or not any(s.endswith("#") for s in self.topics):
            return
        ts = p.timestamp or now()
        last = self._seq.get(t.node_key)
        self._seq[t.node_key] = ((p.seq + 1) % 256, ts)
        if t.message_type == "NBIRTH" or last is None:
            return
        if 0 < (p.seq - last[0]) % 256 < 128:           # forward only: a redelivery steps back
            with self._lock:
                self._gaps.append(SourceGap(last[1], max(ts, last[1] + timedelta(milliseconds=1)), SEQ_MISSING))

    def _connection_changed(self, connected: bool, session_present: bool, at: Optional[datetime] = None) -> None:
        at = at or now()
        with self._lock:
            if not connected:
                self._down_at = self._down_at or at
                return
            self._session_present = session_present
            down, self._down_at = self._down_at, None
            if down is not None and not session_present:
                self._gaps.append(SourceGap(down, at, NO_SESSION))
                self._seq.clear()

    async def check(self) -> Optional[datetime]:
        return now() if self.connected else None

    def take_gaps(self) -> list[SourceGap]:
        with self._lock:
            out, self._gaps = self._gaps, []
        return out

    async def catch_up(self, addresses: Sequence[str], anchors: dict[str, datetime], heard: Optional[datetime], *,
                       resumed: bool) -> tuple[list[Value], list[SourceGap]]:
        """After the collector itself was away: the broker's queue arrives by itself if the session was kept."""
        if self._session_present or heard is None or not anchors:
            return [], []
        return [], [SourceGap(heard, max(now(), heard), NO_SESSION, tuple(sorted(anchors)))]

    def _plain(self, topic: str, data: bytes) -> list[Value]:
        try:
            doc = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return []
        if isinstance(doc, dict):
            value, ts = _dig(doc, self.value_path), utc(_dig(doc, self.ts_path))
        else:
            value, ts = doc, None
        if value is None or isinstance(value, (dict, list)):     # no value at the path, or not a single value
            return []
        return [Value(address=topic, value=value, ts=ts or now())]

    # ---- interface ----------------------------------------------------------------------------

    async def connect(self) -> None:
        if self._factory is not None:
            self._client = self._factory(self.broker, self._password)
        else:
            from collector.mqtt.client import ReadOnlyMqttClient
            self._client = ReadOnlyMqttClient(self.broker, self._password)
        try:
            self._client.start(self.topics, self.on_message, self._connection_changed)
        except TypeError:                                    # a client that reports no connection state
            self._client.start(self.topics, self.on_message)
        await asyncio.get_running_loop().run_in_executor(None, self._client.connected.wait, 15)
        if not self.connected:
            from collector.sources.http import SourceUnavailable
            raise SourceUnavailable("MQTT broker unreachable", details={"host": self.broker.host})
        await asyncio.sleep(self.listen_seconds)                   # retained / birth messages

    async def close(self) -> None:
        with self._lock:
            self._subs.clear()
        if self._client is not None:
            self._client.stop()
            self._client = None

    async def browse(self, path: Optional[str] = None) -> list[Node]:
        with self._lock:
            addrs = sorted(a for a in self._latest if not path or a.startswith(path))
        return [Node(address=a, name=a) for a in addrs[:MAX_BROWSE]]

    async def read(self, addresses: Sequence[str]) -> list[Value]:
        with self._lock:
            return [self._latest.get(a) or Value(address=a, value=None, ts=now(), good=False) for a in addresses]

    async def subscribe(self, addresses: Sequence[str], callback: Callback, *, period_ms: int = 1000) -> None:
        wanted = frozenset(addresses)
        loop = asyncio.get_running_loop()
        with self._lock:
            for v in self._backlog:
                if v.address in wanted:
                    loop.call_soon(callback, v)
            self._backlog.clear()
            self._subs.append((wanted, callback, loop))

    async def unsubscribe(self) -> None:
        with self._lock:
            self._subs.clear()


__all__ = ["MqttSource"]
