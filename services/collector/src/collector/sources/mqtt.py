"""MQTT source, plain JSON topics and Sparkplug B, on the existing subscribe-only client.

Addresses:
  * Sparkplug B: "group/edge node/device/metric name" (device empty for node metrics), from NBIRTH / DBIRTH /
    NDATA / DDATA. Aliases are resolved from the birth certificates. Command topics (NCMD / DCMD) and host STATE
    are refused as subscriptions by `ReadOnlyMqttClient`, and this module never publishes.
  * Any other topic: the topic itself, value from the JSON payload's `value_path` (default "value"; a bare number
    or word payload is the value) and time from `ts_path` (default "ts"; else the time it arrived).

Browse lists every address seen since connect (listen a few seconds after connecting so retained and birth
messages arrive). Read returns the newest value of each address seen.
"""
from __future__ import annotations

import asyncio
import json
import threading
from typing import Any, Callable, Optional, Sequence

from collector.mqtt.config import BrokerConfig
from collector.mqtt.sparkplug import decode, parse_topic
from collector.sources.base import MAX_BROWSE, Callback, Node, Source, Value, now, utc

SPARKPLUG_DATA = {"NBIRTH", "DBIRTH", "NDATA", "DDATA"}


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
                                          "spBv1.0/+/DDATA/#"),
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

    @property
    def connected(self) -> bool:
        return self._client is not None and self._client.connected.is_set()

    # ---- messages (network thread) -----------------------------------------------------------

    def on_message(self, topic: str, data: bytes) -> list[Value]:
        """Decode one message into Values, remember the newest per address and pass them to subscribers."""
        values = self._sparkplug(topic, data) if topic.startswith("spBv1.0/") else self._plain(topic, data)
        with self._lock:
            for v in values:
                cur = self._latest.get(v.address)
                if cur is None or v.ts >= cur.ts:
                    self._latest[v.address] = v
            subs = list(self._subs)
        for wanted, cb, loop in subs:
            for v in values:
                if v.address in wanted:
                    loop.call_soon_threadsafe(cb, v)
        return values

    def _sparkplug(self, topic: str, data: bytes) -> list[Value]:
        t = parse_topic(topic)
        if t is None or t.message_type not in SPARKPLUG_DATA:
            return []
        try:
            p = decode(data)
        except Exception:
            return []
        key = (t.group_id, t.edge_node_id, t.device_id or "")
        aliases = self._aliases.setdefault(key, {})
        out = []
        for m in p.metrics:
            if m.name and m.alias is not None:
                aliases[m.alias] = m.name
            name = m.name or (aliases.get(m.alias) if m.alias is not None else None)
            if not name or m.is_historical or name.startswith(("Node Control/", "bdSeq")):
                continue
            ts = m.timestamp or p.timestamp or now()
            out.append(Value(address=f"{t.group_id}/{t.edge_node_id}/{t.device_id or ''}/{name}",
                             value=None if m.is_null else m.value, ts=ts, good=not m.is_null))
        return out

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
        with self._lock:
            self._subs.append((frozenset(addresses), callback, asyncio.get_running_loop()))

    async def unsubscribe(self) -> None:
        with self._lock:
            self._subs.clear()


__all__ = ["MqttSource"]
