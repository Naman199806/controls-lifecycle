"""The line as a Sparkplug B edge node publishing through an in-process MQTT broker (127.0.0.1 only).

Group SynthPlant, edge node Line1Edge, device Filler. Metrics (names as an Ignition-style edge node would send them):
Status/State (Int32 PLC code), Status/FaultCode (String), Counts/Good, Counts/Reject, Alarms/Active (Int32),
Process/Speed (Double). Data messages use aliases only, so the collector must have seen the birth to read them.

The broker and payload builders are the collector's own test fixtures. A `Spy` on `#` sees every PUBLISH the broker
routes; anything the edge node did not publish itself is a write attempt by someone else and is recorded.
"""
from __future__ import annotations

import threading
import time
from collections import Counter
from datetime import datetime
from typing import Any, Optional

from plantsim.servers._fixtures import mqtt_fixtures

F = mqtt_fixtures()
GROUP, NODE, DEVICE = F.GROUP, F.NODE, F.DEVICE
NAMES = ("Status/State", "Status/FaultCode", "Counts/Good", "Counts/Reject", "Alarms/Active", "Process/Speed")
DEFAULTS: dict[str, Any] = {"Status/State": 1, "Status/FaultCode": "", "Counts/Good": 0, "Counts/Reject": 0,
                            "Alarms/Active": 0, "Process/Speed": 120.0}
TYPES = {"Status/State": F.INT32, "Status/FaultCode": F.STRING, "Counts/Good": F.INT32, "Counts/Reject": F.INT32,
         "Alarms/Active": F.INT32, "Process/Speed": F.DOUBLE}
FIRST_ALIAS = 100


def ms(ts: Optional[datetime]) -> Optional[int]:
    return None if ts is None else int(ts.timestamp() * 1000)


class SparkplugEdge:
    def __init__(self) -> None:
        self.broker = F.InProcessBroker().start()
        self.port = self.broker.port
        self.spy = F.Spy(self.port)
        self.values: dict[str, tuple[Any, Optional[datetime], bool]] = {}
        self.aliases: dict[str, int] = {n: FIRST_ALIAS + i for i, n in enumerate(NAMES)}
        self.names: dict[str, str] = {n: n for n in NAMES}          # metric -> published name (a rename changes it)
        self.bdseq = 0
        self.seq = 0
        self.edge: Any = None
        self.connected = False
        self.published: Counter = Counter()
        self._lock = threading.Lock()
        self.dup_every = 0                  # every Nth data message is delivered twice
        self.swap_every = 0                 # every Nth data message is delivered after the next one
        self.duplicated = 0
        self.out_of_order = 0
        self._n = 0
        self._held: Optional[tuple[str, bytes]] = None

    # ---- connection ---------------------------------------------------------------------------

    def connect(self) -> None:
        self.edge = F.EdgeNode(self.port, client_id=f"edge-{time.time_ns()}")
        self.connected = True

    def flush_held(self) -> None:
        if self._held is not None and self.connected:
            held, self._held = self._held, None
            self._send(*held)

    def disconnect(self) -> None:
        self._held = None
        if self.edge is not None:
            self.edge.stop()
        self.edge, self.connected = None, False

    def _publish(self, topic: str, data: bytes) -> None:
        if not self.connected:
            return
        if self.swap_every and topic.endswith("/" + DEVICE) and "DDATA" in topic:
            self._n += 1
            if self._held is not None:                       # the late message arrives after the one that followed it
                held, self._held = self._held, None
                self._send(topic, data)
                self._send(*held)
                return
            if self._n % self.swap_every == 0:
                self._held = (topic, data)
                self.out_of_order += 1
                return
        self._send(topic, data)
        if self.dup_every and "DDATA" in topic:
            self._n += 1
            if self._n % self.dup_every == 0:
                self._send(topic, data)                      # the broker redelivers it: same bytes, same timestamp
                self.duplicated += 1

    def _send(self, topic: str, data: bytes) -> None:
        self.published[(topic, data)] += 1
        self.edge.publish(topic, data)

    def _next_seq(self) -> int:
        s, self.seq = self.seq, (self.seq + 1) % 256
        return s

    # ---- births and data ----------------------------------------------------------------------

    def birth(self, ts: Optional[datetime], *, new_aliases: bool = False) -> None:
        """NBIRTH + DBIRTH with every current value (an edge node does this on connect and on a rebirth request)."""
        with self._lock:
            if new_aliases:
                base = max(self.aliases.values()) + 1 + len(NAMES)
                self.aliases = {n: base + i for i, n in enumerate(NAMES)}
            self.bdseq += 1
            self.seq = 0
            self._publish(F.topic("NBIRTH"), F.nbirth(seq=self._next_seq(), bdseq=self.bdseq))
            metrics = []
            for m in NAMES:
                value, vts, good = self.values.get(m, (DEFAULTS[m], None, True))
                metrics.append(F.metric(self.names[m], value if good else None, TYPES[m], alias=self.aliases[m],
                                        ts_ms=ms(vts or ts), is_null=not good))
            self._publish(F.topic("DBIRTH", DEVICE), F.payload(metrics, seq=self._next_seq(), ts_ms=ms(ts) or F.T0_MS))

    def put(self, name: str, value: Any, ts: Optional[datetime], *, good: bool = True, send: bool = True) -> None:
        self.values[name] = (value, ts, good)
        if send:
            self.data([name])

    def data(self, names: list[str], ts: Optional[datetime] = None) -> None:
        with self._lock:
            metrics = []
            for n in names:
                value, vts, good = self.values.get(n, (DEFAULTS[n], None, True))
                metrics.append(F.metric(None, value if good else None, TYPES[n], alias=self.aliases[n],
                                        ts_ms=ms(vts or ts), is_null=not good))
            self._publish(F.topic("DDATA", DEVICE), F.payload(metrics, seq=self._next_seq(), ts_ms=ms(ts) or F.T0_MS))

    def address(self, name: str) -> str:
        return f"{GROUP}/{NODE}/{DEVICE}/{self.names[name]}"

    # ---- checks -------------------------------------------------------------------------------

    def foreign_publishes(self) -> list[str]:
        """Messages the broker routed that the edge node did not publish itself: the collector wrote something."""
        mine = Counter(self.published)
        out = []
        for topic, data in list(self.spy.messages):
            if mine.get((topic, data), 0) > 0:
                mine[(topic, data)] -= 1
            else:
                out.append(topic)
        return out

    def stop(self) -> None:
        self.disconnect()
        self.spy.stop()
        self.broker.stop()


__all__ = ["DEVICE", "GROUP", "NAMES", "NODE", "SparkplugEdge"]
