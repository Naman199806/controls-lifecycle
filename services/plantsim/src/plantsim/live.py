"""The two live channels (OPC UA and MQTT Sparkplug B): a protocol server, a collector connection and the signal map.

A `LiveChannel` is one collector process reading one protocol, as it would on the plant network:
    PLC / edge node (plantsim.servers)  ->  collector.mapping.run_connection (read-only source)  ->  the API
`apply(event)` is the PLC publishing a value; `link_down` / `link_up` pull and restore the cable.
"""
from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from collector.mapping import ConnectionConfig, run_connection
from collector.mqtt.config import BrokerConfig
from collector.sources import MqttSource, OpcuaSource

from plantsim.harness import BASE, ApiHarness
from plantsim.line import REASON_TEXT, SimEvent
from plantsim.servers.mqtt import SparkplugEdge
from plantsim.servers.opcua import OpcuaPlc

TAGS = {"state": "State", "fault": "FaultCode", "good": "GoodCount", "reject": "RejectCount",
        "alarm": "AlarmCount", "speed": "Speed"}
MQTT_NAMES = {"State": "Status/State", "FaultCode": "Status/FaultCode", "GoodCount": "Counts/Good",
              "RejectCount": "Counts/Reject", "AlarmCount": "Alarms/Active", "Speed": "Process/Speed"}
IDEAL_CYCLE_S = 0.6                       # 100 parts a minute


class LiveChannel:
    def __init__(self, kind: str, api: ApiHarness, workdir: Path, *, machine_name: str, buffer_max_rows: int = 2_000_000,
                 period_ms: int = 20) -> None:
        self.kind, self.api, self.workdir = kind, api, workdir
        self.machine_id = api.machine(machine_name)
        self.cid = api.connection(kind, f"Line 1 {'OPC UA' if kind == 'opcua' else 'MQTT'} (simulated)")
        self.buffer_max_rows, self.period_ms = buffer_max_rows, period_ms
        self.plc: Optional[OpcuaPlc] = OpcuaPlc() if kind == "opcua" else None
        self.edge: Optional[SparkplugEdge] = SparkplugEdge() if kind == "mqtt" else None
        self.stats: dict[str, Any] = {}
        self.task: Optional[asyncio.Task] = None
        self._stop: Optional[asyncio.Event] = None
        self.collector_runs = 0
        self.crashes: list[str] = []
        self.tag_names = {t: t for t in TAGS.values()}            # a rename changes the name of a tag
        self.link_up_flag = True
        self.speed_noise = True
        self.running = True
        self.map_alarms = False

    # ---- addresses and the signal map ----------------------------------------------------------

    def address(self, tag: str) -> str:
        name = self.tag_names.get(tag, tag)
        if self.plc:
            return self.plc.node_id(name)
        return self.edge.address(MQTT_NAMES[tag])

    def map_items(self) -> list[dict]:
        m = self.machine_id
        state = {"running": [1], "stopped": [0], "idle": [2], "faulted": [3]}
        spec = [("State", "run_state", state), ("FaultCode", "fault_code", {"reasons": REASON_TEXT}),
                ("GoodCount", "good_count", {"ideal_cycle_seconds": IDEAL_CYCLE_S}), ("RejectCount", "reject_count", {}),
                ("AlarmCount", "speed", {}), ("Speed", "speed", {})]
        return [{"address": self.address(t), "machine_id": m, "role": role, "params": p} for t, role, p in spec
                if t != "AlarmCount" or self.map_alarms]

    # ---- servers and the collector ---------------------------------------------------------------

    async def start_server(self, start_ts: datetime) -> None:
        if self.plc:
            await self.plc.start()
            for tag, v in (("State", 1), ("FaultCode", ""), ("GoodCount", 0), ("RejectCount", 0), ("AlarmCount", 0),
                           ("Speed", 120.0)):
                await self.plc.put(tag, v, start_ts)
        else:
            for tag, v in (("State", 1), ("FaultCode", ""), ("GoodCount", 0), ("RejectCount", 0), ("AlarmCount", 0),
                           ("Speed", 120.0)):
                self.edge.values[MQTT_NAMES[tag]] = (v, start_ts, True)
            self.edge.connect()
            self.edge.birth(start_ts)

    def config(self) -> ConnectionConfig:
        return ConnectionConfig(api_url=BASE, api_key_env="COLLECTOR_API_KEY", connection_id=self.cid, kind=self.kind,
                                source={}, state_dir=self.workdir / self.kind, flush_interval_s=0.1,
                                health_interval_s=0.25, map_refresh_s=0.2, reconnect_max_s=1.0,
                                buffer_max_rows=self.buffer_max_rows, period_ms=self.period_ms)

    def _source(self):
        if self.plc:
            return OpcuaSource(self.plc.endpoint)
        return MqttSource(BrokerConfig(host="127.0.0.1", port=self.edge.port, tls=False,
                                       client_id=f"plantsim-collector-{self.collector_runs}"), listen_seconds=0.3)

    async def _run(self, stop: asyncio.Event) -> None:
        try:
            await run_connection(self.config(), source=self._source(), http=self.api.http, stop=stop, stats_out=self.stats)
        except asyncio.CancelledError:
            raise
        except BaseException as e:                               # the collector must never die
            self.crashes.append(f"{type(e).__name__}: {e}")

    def start_collector(self) -> None:
        self.collector_runs += 1
        self._stop = asyncio.Event()
        self.task = asyncio.create_task(self._run(self._stop))

    async def stop_collector(self) -> None:
        if self.task is None:
            return
        self._stop.set()
        try:
            await asyncio.wait_for(self.task, 15)
        except asyncio.TimeoutError:
            self.task.cancel()
            self.crashes.append("collector did not stop within 15 s")
        self.task = None

    @property
    def collector_alive(self) -> bool:
        return self.task is not None and not self.task.done()

    async def wait_ready(self, timeout: float = 20.0) -> None:
        """The collector has connected, reported its browse, fetched the map and subscribed."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.stats.get("subscribed") == len(self.map_items()):
                return
            await asyncio.sleep(0.05)
        raise TimeoutError(f"{self.kind} collector did not subscribe (stats: {self.stats}, crashes: {self.crashes})")

    async def stop(self) -> None:
        await self.stop_collector()
        if self.plc:
            await self.plc.stop()
        else:
            self.edge.stop()

    # ---- the PLC publishing ------------------------------------------------------------------------

    async def put(self, tag: str, value: Any, ts: datetime, *, good: bool = True) -> None:
        if self.plc:
            await self.plc.put(self.tag_names.get(tag, tag), value, ts, good=good)
        else:
            self.edge.put(MQTT_NAMES[tag], value, ts, good=good, send=self.edge.connected)

    async def apply(self, ev: SimEvent, *, running: bool = True) -> None:
        running = ev.kind != 'count' or self.running
        if ev.kind == "state":
            self.running = ev.state_code == 1
            if ev.state_code == 1:
                await self.put("State", ev.state_code, ev.ts)
                await self.put("FaultCode", ev.fault_code or "", ev.ts)
                await self.put("Speed", 120.0, ev.ts)
            else:
                await self.put("FaultCode", ev.fault_code or "", ev.ts)
                await self.put("State", ev.state_code, ev.ts)
                await self.put("Speed", 0.1, ev.ts)
        elif ev.kind == "count":
            await self.put("GoodCount", ev.good, ev.ts)
            await self.put("RejectCount", ev.reject, ev.ts)
            if self.speed_noise:                              # an analog tag moves a little on every reading
                await self.put("Speed", (118.0 + ev.ts.minute % 5) if running else 0.1 * (1 + ev.ts.minute % 5), ev.ts)
        elif ev.kind == "alarm":
            await self.put("AlarmCount", ev.alarms_active, ev.ts)

    # ---- faults ---------------------------------------------------------------------------------------

    async def link_down(self) -> None:
        self.link_up_flag = False
        if self.plc:
            await self.plc.stop()
        else:
            self.edge.disconnect()

    async def link_up(self, ts: datetime) -> None:
        self.link_up_flag = True
        if self.plc:
            await self.plc.start()
        else:
            self.edge.connect()
            self.edge.birth(ts)

    async def plc_restart_begin(self, ts: datetime) -> None:
        """The PLC reboots: every tag reads Bad quality."""
        for tag in TAGS.values():
            await self.put(tag, 0 if tag not in ("FaultCode",) else "", ts, good=False)

    async def plc_restart_end(self, ts: datetime, *, state: int, fault: str, alarms: int) -> None:
        """The PLC is back: counters restart from 0, state and alarms are republished, tags are Good again."""
        await self.put("GoodCount", 0, ts)
        await self.put("RejectCount", 0, ts)
        await self.put("FaultCode", fault, ts)
        await self.put("State", state, ts)
        await self.put("AlarmCount", alarms, ts)
        await self.put("Speed", 120.0 if state == 1 else 0.0, ts)
        if self.edge:
            self.edge.birth(ts)


def make_env() -> None:
    os.environ.setdefault("COLLECTOR_API_KEY", "plantsim-collector-key")


__all__ = ["IDEAL_CYCLE_S", "LiveChannel", "TAGS"]
