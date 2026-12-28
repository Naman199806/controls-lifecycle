"""The two live channels (OPC UA and MQTT Sparkplug B): a protocol server, a collector connection and the signal map.

A `LiveChannel` is one collector process reading one protocol, as it would on the plant network:
    PLC / edge node (plantsim.servers)  ->  collector.mapping.run_connection (read-only source)  ->  the API
`apply(event)` is the PLC publishing a value; `link_down` / `link_up` pull and restore the cable.
"""
from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime, timedelta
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
FLUSH_S = 0.005                           # the collector uploads often, so the lock-step wait below stays short
SETTLE_TIMEOUT_S = 90.0                   # a hang, not a pace: running out of it fails the scenario, it never changes the result
BACKOFF_CAP_S = 900.0                     # the collector's longest upload back-off (collector.outbox.backoff_seconds)
MS = timedelta(milliseconds=2)            # Sparkplug timestamps are whole milliseconds


class LiveChannel:
    def __init__(self, kind: str, api: ApiHarness, workdir: Path, *, machine_name: str, buffer_max_rows: int = 2_000_000,
                 period_ms: int = 20, clock=None) -> None:
        self.kind, self.api, self.workdir = kind, api, workdir
        # The collector's one clock (map refresh, upload back-off). The rig hands in simulated time, so no decision the
        # collector takes depends on how fast this machine is. `bump` moves it forward when a simulated outage was long enough
        # for the back-off to have run out.
        self.bump = 0.0
        self._clock = clock
        self._subscribed: set[str] = set()
        self.awaiting_birth = False
        self._never: set[str] = set()                             # addresses that stop existing for good (renamed, removed)
        self.machine_id = api.machine(machine_name)
        self.cid = api.connection(kind, f"Line 1 {'OPC UA' if kind == 'opcua' else 'MQTT'} (simulated)")
        self.buffer_max_rows, self.period_ms = buffer_max_rows, period_ms
        self.plc: Optional[OpcuaPlc] = OpcuaPlc(clock=lambda: api.sim_now() + self.skew) if kind == "opcua" else None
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
        self.skew = timedelta(0)                                  # the PLC's own clock is off by this much
        self.count_offset = (0, 0)                                # counters restarted from 0 at this reading
        self.frozen = False                                       # the PLC is not publishing (restarting)
        self.speed_factor = 1.0                                   # a unit change rescales the speed tag
        self.bad_values: list[float] = []                         # NaN / negative / huge readings to inject
        self._bad_i = 0
        self.alarm_last = 0
        # Lock-step delivery. The shift is time compressed, so the simulated clock must not run ahead of what the collector has
        # delivered: the API closes an open stop at "now", and a clock that is ahead of the data makes the result depend on how
        # fast this machine is. `put` records what the collector should receive, `settle` waits for it.
        self.got: dict[str, list[datetime]] = {}                  # source timestamps the collector received since the last settle, per address
        self._expect: dict[str, datetime] = {}
        self._last_put: dict[str, tuple] = {}
        self._deaf: set[str] = set()                              # addresses the collector never got (renamed, removed tag)
        self._flush_wait = True
        self.barrier_timeouts: list[str] = []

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
                self._last_put[tag] = (repr(v), True)   # the server already holds this value
        else:
            for tag, v in (("State", 1), ("FaultCode", ""), ("GoodCount", 0), ("RejectCount", 0), ("AlarmCount", 0),
                           ("Speed", 120.0)):
                self.edge.values[MQTT_NAMES[tag]] = (v, start_ts, True)
            self.edge.connect()
            self.birth(start_ts)

    def config(self) -> ConnectionConfig:
        return ConnectionConfig(api_url=BASE, api_key_env="COLLECTOR_API_KEY", connection_id=self.cid, kind=self.kind,
                                source={}, state_dir=self.workdir / self.kind, flush_interval_s=FLUSH_S,
                                health_interval_s=0.25, map_refresh_s=0.2, reconnect_max_s=1.0,
                                buffer_max_rows=self.buffer_max_rows, period_ms=self.period_ms)

    def _source(self):
        if self.plc:
            src = OpcuaSource(self.plc.endpoint)
        else:
            src = MqttSource(BrokerConfig(host="127.0.0.1", port=self.edge.port, tls=False,
                                          client_id=f"plantsim-collector-{self.collector_runs}"), listen_seconds=0.3)
        subscribe = src.subscribe

        async def tapped(addresses, callback, **kw):             # note what arrived, then hand it on unchanged
            self._subscribed = set(addresses)
            def tap(v):
                if v.ts is not None:
                    self.got.setdefault(v.address, []).append(v.ts)       # every timestamp, in any order (a PLC clock can step back)
                return callback(v)
            return await subscribe(addresses, tap, **kw)

        src.subscribe = tapped
        return src

    async def _run(self, stop: asyncio.Event) -> None:
        try:
            await run_connection(self.config(), source=self._source(), http=self.api.http, stop=stop, stats_out=self.stats,
                                 **({"clock": lambda: self._clock() + self.bump, "keeps_reading": False}
                                    if self._clock else {}))          # no time of day in a compressed shift (368)
        except asyncio.CancelledError:
            raise
        except BaseException as e:                               # the collector must never die
            self.crashes.append(f"{type(e).__name__}: {e}")

    def birth(self, ts: datetime, **kw) -> None:
        """The edge node (re)publishes its birth: a Sparkplug subscriber sees the current values again from here on."""
        self.awaiting_birth = False
        self.edge.birth(ts, **kw)

    def start_collector(self) -> None:
        self.collector_runs += 1
        self.stats["subscribed"] = 0              # the old run's count must not say "ready" before the new run has subscribed
        self._expect.clear()                    # published while it was down (same moment as the restart): not owed to the new run
        if self.edge and self.collector_runs > 1:
            self.awaiting_birth = True          # Sparkplug does not replay: a host that came back sees nothing until the next birth
        self.forget_deaf()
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
            self.bump += 0.2                       # the collector asks for the map again once a map refresh has gone by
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
        ts = ts + self.skew
        if tag == "Speed" and good and isinstance(value, (int, float)):
            if self.bad_values:
                value = self.bad_values[self._bad_i % len(self.bad_values)]
                self._bad_i += 1
            else:
                value = value * self.speed_factor
        key = (repr(value), good)
        changed = self._last_put.get(tag) != key
        self._last_put[tag] = key
        watched = tag != "AlarmCount" or self.map_alarms        # the collector only subscribes to what is in the signal map
        addr = self.address(tag)
        if addr in self._never or self.awaiting_birth or (self._subscribed and addr not in self._subscribed):
            watched = False                                       # it is not subscribed: no delivery to wait for, by construction
        if self.plc:
            if self.plc.up and changed and watched:                          # an unchanged value is not a data change: no notification
                self._expect[addr] = ts
            await self.plc.put(self.tag_names.get(tag, tag), value, ts, good=good)
        else:
            if self.edge.connected and watched:                  # the edge node publishes every value it is given
                self._expect[addr] = ts
            held_before = self.edge._held
            self.edge.put(MQTT_NAMES[tag], value, ts, good=good, send=self.edge.connected)
            if held_before is None and self.edge._held is not None:
                self._expect.pop(addr, None)             # delivered late on purpose (out of order): it arrives with the next message

    def _delivered(self) -> bool:
        return all(self._arrived(a, t) for a, t in self._expect.items()
                   if a not in self._deaf)

    def _arrived(self, addr: str, ts: datetime) -> bool:
        return any(abs(g - ts) <= MS for g in self.got.get(addr, ()))

    def _flushed(self) -> bool:
        st = self.stats
        return st.get("sent", 0) + st.get("dropped", 0) + st.get("evicted", 0) >= st.get("values", 0)

    async def settle(self, *, flush: bool = True, timeout: float = SETTLE_TIMEOUT_S) -> None:
        """Wait until the collector has received what the PLC just published and (with `flush`) sent it to the API, so the next
        moment starts only then. What the collector can never receive (a renamed or removed tag) is known in advance and is not
        waited for. There is no give-up path that changes the outcome: a collector that does not deliver within `timeout` is a
        failed scenario, not a shorter wait."""
        if self.frozen or not self.link_up_flag or not self.collector_alive or not self.stats.get("subscribed"):
            self._expect.clear(); self.got.clear()
            return
        want_flush = flush and self._flush_wait and not getattr(self.api.http, "down", False)
        end = time.monotonic() + timeout
        while not (self._delivered() and (not want_flush or self._flushed())):
            if time.monotonic() > end:
                lost = [a for a, t in self._expect.items() if not self._arrived(a, t)]
                what = f"never received {lost[0][-40:]}" if lost else f"did not finish uploading ({self.stats})"
                self.barrier_timeouts.append(f"{self.kind}: {what}")
                raise TimeoutError(f"{self.kind} collector {what} within {timeout:.0f} s")
            await asyncio.sleep(0.003)
        self._expect.clear(); self.got.clear()

    def forget_deaf(self) -> None:
        """The collector reconnected or restarted and re-reads its map: give every address a fresh chance."""
        self._deaf.clear()
        self._flush_wait = True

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
            await self.put("GoodCount", ev.good - self.count_offset[0], ev.ts)
            await self.put("RejectCount", ev.reject - self.count_offset[1], ev.ts)
            if self.speed_noise:                              # an analog tag moves a little on every reading
                await self.put("Speed", (118.0 + ev.ts.minute % 5) if running else 0.1 * (1 + ev.ts.minute % 5), ev.ts)
        elif ev.kind == "alarm":
            self.alarm_last = ev.alarms_active
            await self.put("AlarmCount", ev.alarms_active, ev.ts)

    # ---- faults ---------------------------------------------------------------------------------------

    async def _until(self, cond, timeout: float) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            await asyncio.sleep(0.05)
        return False

    async def _must(self, cond, timeout: float, what: str) -> None:
        if not await self._until(cond, timeout):
            raise TimeoutError(f"{self.kind} collector did not {what} within {timeout:.0f} s (stats: {self.stats})")

    async def link_down(self) -> None:
        """Pull the cable. Real outages last longer than the collector needs to notice, so wait until it has."""
        self.link_up_flag = False
        before = self.stats.get("reconnects", 0)
        if self.plc:
            await self.plc.stop()
            await self._must(lambda: self.stats.get("reconnects", 0) > before, 90, "notice the cable was pulled")
        else:
            self.edge.disconnect()

    async def link_up(self, ts: datetime) -> None:
        self.link_up_flag = True
        self.forget_deaf()
        if self.plc:
            await self.plc.start()
            await self._must(lambda: self.stats.get("connected") and self.stats.get("subscribed"), 90, "reconnect and subscribe")
            await asyncio.sleep(0.3)
        else:
            self.edge.connect()
            self.birth(ts)
            await asyncio.sleep(0.3)

    async def plc_restart_begin(self, ts: datetime) -> None:
        """The PLC reboots: every tag reads Bad quality and nothing new is published."""
        for tag in TAGS.values():
            await self.put(tag, "" if tag == "FaultCode" else 0, ts, good=False)
        self.frozen = True

    async def plc_restart_end(self, ts: datetime, *, state: int, fault: str, alarms: int, counts: tuple[int, int]) -> None:
        """The PLC is back: counters restart from 0, state and alarms are republished, every tag is Good again."""
        self.frozen = False
        self.count_offset = counts
        await self.put("GoodCount", 0, ts)
        await self.put("RejectCount", 0, ts)
        await self.put("FaultCode", fault, ts)
        await self.put("State", state, ts)
        await self.put("AlarmCount", alarms, ts) if self.map_alarms else None
        await self.put("Speed", 119.0 if state == 1 else 0.1, ts)
        if self.edge and self.edge.connected:
            self.birth(ts)

    async def rename_tag(self, tag: str, ts: datetime, *, remove: bool) -> None:
        """A tag is renamed (or removed) in the PLC program mid-shift."""
        new = f"{tag}_v2"
        if self.plc is None or remove:
            self._never.add(self.address(tag))                     # that address gets nothing more, whatever the collector does
        if self.plc:
            if remove:
                await self.plc.remove(tag)
            else:
                await self.plc.rename(tag, new, ts)
                self.tag_names[tag] = new
        else:
            if remove:
                self.edge.names[MQTT_NAMES[tag]] = MQTT_NAMES[tag] + "/removed"
            else:
                self.edge.names[MQTT_NAMES[tag]] = MQTT_NAMES[tag] + "_v2"
            self.birth(ts)


def make_env() -> None:
    os.environ.setdefault("COLLECTOR_API_KEY", "plantsim-collector-key")


__all__ = ["IDEAL_CYCLE_S", "LiveChannel", "TAGS"]
