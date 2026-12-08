"""Synthetic Sparkplug B payloads and an in-process MQTT broker (localhost only) for tests.

Shared by services/collector/tests/mqtt and tests/e2e/test_live_mqtt.py. Nothing here comes from a
real plant: group / node / device names and values are made up.
"""
from __future__ import annotations

import asyncio
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from collector.mqtt.sparkplug import BOOLEAN, DOUBLE, FLOAT, INT32, INT64, STRING, UINT64, Payload

GROUP, NODE, DEVICE = "SynthPlant", "Line1Edge", "Filler"
T0_MS = 1_796_000_000_000   # 2026-11-30T... UTC, fixed so tests are exact


def metric(name: str | None, value: Any, datatype: int | None = None, *, alias: int | None = None,
           ts_ms: int | None = None, is_null: bool = False, historical: bool = False) -> dict:
    return {"name": name, "value": value, "datatype": datatype, "alias": alias, "ts_ms": ts_ms,
            "is_null": is_null, "historical": historical}


def payload(metrics: list[dict], *, seq: int | None, ts_ms: int = T0_MS) -> bytes:
    p = Payload()
    p.timestamp = ts_ms
    if seq is not None:
        p.seq = seq
    for m in metrics:
        pm = p.metrics.add()
        if m["name"] is not None:
            pm.name = m["name"]
        if m["alias"] is not None:
            pm.alias = m["alias"]
        if m["ts_ms"] is not None:
            pm.timestamp = m["ts_ms"]
        v, dt = m["value"], m["datatype"]
        if dt is None:
            dt = BOOLEAN if isinstance(v, bool) else INT64 if isinstance(v, int) else \
                DOUBLE if isinstance(v, float) else STRING
        pm.datatype = dt
        if m["historical"]:
            pm.is_historical = True
        if m["is_null"] or v is None:
            pm.is_null = True
            continue
        if dt == BOOLEAN:
            pm.boolean_value = bool(v)
        elif dt == STRING:
            pm.string_value = str(v)
        elif dt == FLOAT:
            pm.float_value = float(v)
        elif dt == DOUBLE:
            pm.double_value = float(v)
        elif dt in (INT64, UINT64):
            pm.long_value = int(v) & 0xFFFFFFFFFFFFFFFF
        else:
            pm.int_value = int(v) & 0xFFFFFFFF
    return p.SerializeToString()


def topic(mtype: str, device: str | None = None, *, group: str = GROUP, node: str = NODE) -> str:
    return f"spBv1.0/{group}/{mtype}/{node}" + (f"/{device}" if device else "")


def nbirth(seq: int = 0, bdseq: int = 1, extra: list[dict] | None = None) -> bytes:
    return payload([metric("bdSeq", bdseq, UINT64), metric("Node Control/Rebirth", False, BOOLEAN),
                    *(extra or [])], seq=seq)


def ndeath(bdseq: int = 1) -> bytes:
    return payload([metric("bdSeq", bdseq, UINT64)], seq=None)


def filler_dbirth(seq: int, temp: float = 21.5, state: str = "RUNNING") -> bytes:
    """The filler device: temperature (alias 10), state (alias 11), stop reason (alias 12), count (13)."""
    return payload([metric("Process/Temperature", temp, FLOAT, alias=10),
                    metric("Status/State", state, STRING, alias=11),
                    metric("Status/StopReason", "", STRING, alias=12),
                    metric("Counts/Good", 0, INT32, alias=13)], seq=seq)


# ---- in-process broker --------------------------------------------------------------------------

def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@dataclass
class InProcessBroker:
    """amqtt broker on 127.0.0.1 in a background thread (anonymous, plain TCP, test only)."""
    port: int = field(default_factory=free_port)

    def __post_init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._broker = None
        self._ready = threading.Event()
        self._error: BaseException | None = None

    def start(self) -> "InProcessBroker":
        from amqtt.broker import Broker

        cfg = {"listeners": {"default": {"type": "tcp", "bind": f"127.0.0.1:{self.port}"}},
               "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}}}

        def run() -> None:
            asyncio.set_event_loop(self._loop)
            try:
                self._broker = Broker(cfg, loop=self._loop)
                self._loop.run_until_complete(self._broker.start())
            except BaseException as e:  # pragma: no cover - surfaced below
                self._error = e
                self._ready.set()
                return
            self._ready.set()
            self._loop.run_forever()

        threading.Thread(target=run, daemon=True, name="test-mqtt-broker").start()
        self._ready.wait(10)
        if self._error:
            raise self._error
        return self

    def stop(self) -> None:
        if self._broker is not None:
            asyncio.run_coroutine_threadsafe(self._broker.shutdown(), self._loop).result(10)
        self._loop.call_soon_threadsafe(self._loop.stop)


class Spy:
    """A plain paho subscriber on '#': sees every PUBLISH the broker routes, from anyone."""

    def __init__(self, port: int) -> None:
        import paho.mqtt.client as mqtt

        self.messages: list[tuple[str, bytes]] = []
        self._c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="test-spy")
        self._c.on_message = lambda c, u, m: self.messages.append((m.topic, bytes(m.payload)))
        self._c.connect("127.0.0.1", port)
        self._c.subscribe("#", qos=1)
        self._c.loop_start()

    def stop(self) -> None:
        self._c.loop_stop()
        self._c.disconnect()


class EdgeNode:
    """A synthetic Sparkplug edge node / JSON publisher (the only thing in tests that publishes)."""

    def __init__(self, port: int, client_id: str = "synthetic-edge") -> None:
        import paho.mqtt.client as mqtt

        self.sent: list[str] = []
        self._c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
        self._c.connect("127.0.0.1", port)
        self._c.loop_start()

    def publish(self, topic_: str, data: bytes) -> None:
        self._c.publish(topic_, data, qos=1).wait_for_publish(5)
        self.sent.append(topic_)

    def stop(self) -> None:
        self._c.loop_stop()
        self._c.disconnect()


def wait_until(cond, timeout: float = 5.0, step: float = 0.02) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return cond()
