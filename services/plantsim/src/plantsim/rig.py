"""Play one scenario: simulate the shift, serve it over every channel, run the collector against it, and check what the
API stored against ground truth.

The shift runs compressed. Only the timestamps are simulated (a PLC stamps its own values, the API reads those stamps),
so 8 hours take seconds of real time. Faults happen at simulated times: the cable is pulled, the PLC restarts, the API goes
away. At each fault the rig also probes the connection health page, so a warning must appear and must clear again.
"""
from __future__ import annotations

import asyncio
import os
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

import psutil

from plantsim.checks import Evidence, evaluate
from plantsim.compare import Check
from plantsim.harness import ApiHarness
from plantsim.line import Alarm, GroundTruth, SimEvent, simulate
from plantsim.live import LiveChannel, make_env
from plantsim.scenario import LIVE, Scenario

PACE_S = 0.045                    # real seconds between simulated moments (OPC UA samples every 20 ms)
SETTLE_S = 0.6                    # let a health post or a probe land
PROBE_AFTER_MIN = 2.0
PROBE_CLEAR_MIN = 75.0            # the health page looks back one hour for gaps


@dataclass
class Probe:
    label: str                    # during | after | clear
    fault: str
    at: datetime
    channel: str
    health: dict = field(default_factory=dict)


@dataclass
class Step:
    ts: datetime
    order: int
    kind: str                     # event | begin | end | probe
    event: Optional[SimEvent] = None
    fault: Any = None
    probe: Optional[Probe] = None


@dataclass
class RunResult:
    scenario: Scenario
    truth: GroundTruth
    checks: list[Check]
    seconds: float
    notes: list[str] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None and all(c.ok for c in self.checks)


def extra_alarms(sc: Scenario, start: datetime) -> list[Alarm]:
    out: list[Alarm] = []
    for f in sc.of("alarm_flood"):
        n, a = int(f.get("count", 500)), start + timedelta(minutes=f.at_min)
        span = max(f.minutes, 1 / 60) * 60
        for i in range(n):
            t = a + timedelta(seconds=span * i / n)
            out.append(Alarm(f"A{i % 40:02d}", t, t + timedelta(seconds=span / n * 1.5)))
    for f in sc.of("stuck_alarm"):
        out.append(Alarm(str(f.get("code", "A99")), start + timedelta(minutes=f.at_min), None))
    return out


def _rss_mb() -> float:
    return psutil.Process(os.getpid()).memory_info().rss / 1e6


async def _settle(seconds: float = SETTLE_S) -> None:
    await asyncio.sleep(seconds)


class Rig:
    def __init__(self, sc: Scenario, workdir: Optional[Path] = None, *, pace: float = PACE_S) -> None:
        self.sc, self.pace = sc, pace
        self.workdir = Path(workdir or tempfile.mkdtemp(prefix=f"plantsim-{sc.name}-"))
        self.truth = simulate(sc.spec(), extra_alarms=extra_alarms(sc, sc.spec().start))
        self.api: Optional[ApiHarness] = None
        self.live: dict[str, LiveChannel] = {}
        self.now = self.truth.start
        self.probes: list[Probe] = []
        self.notes: list[str] = []
        self.rss: list[float] = []

    # ---- the plan: events and fault markers in time order ------------------------------------------

    def steps(self) -> list[Step]:
        out = [Step(e.ts, 1, "event", event=e) for e in self.truth.events]
        for f in self.sc.faults:
            a = self.truth.start + timedelta(minutes=f.at_min)
            b = a + timedelta(minutes=f.minutes)
            out.append(Step(a, 0, "begin", fault=f))
            out.append(Step(b, 2, "end", fault=f))
            if f.type in ("link_drop", "flapping_link", "plc_restart", "api_down", "collector_restart", "tag_rename",
                          "clock_skew", "buffer_full"):
                for ch in (f.channels() if "channels" in f.params or f.type in ("link_drop", "flapping_link",
                                                                               "plc_restart") else self.sc.channels):
                    if ch not in LIVE or ch not in self.sc.channels:
                        continue
                    during = a + timedelta(minutes=min(f.minutes, 30) / 2)
                    for label, at in (("during", during), ("after", b + timedelta(minutes=PROBE_AFTER_MIN)),
                                      ("clear", b + timedelta(minutes=PROBE_CLEAR_MIN))):
                        if f.minutes > 0 or label != "during":
                            p = Probe(label, f.type, at, ch)
                            self.probes.append(p)
                            out.append(Step(at, 3, "probe", probe=p))
        return sorted(out, key=lambda s: (s.ts, s.order))

    # ---- lifecycle ----------------------------------------------------------------------------------

    async def run(self) -> RunResult:
        t0 = time.monotonic()
        make_env()
        self.api = ApiHarness()
        err = None
        checks: list[Check] = []
        try:
            await self._setup()
            await self._play()
            await self._drain()
            checks = evaluate(self.sc, self.truth, self._evidence())
        except BaseException as e:                       # a crash of the rig or the collector is a failed scenario
            err = "".join(traceback.format_exception_only(type(e), e)).strip()
            self.notes.append(traceback.format_exc()[-1500:])
        finally:
            await self._teardown()
        return RunResult(self.sc, self.truth, checks, time.monotonic() - t0, self.notes, err)

    async def _setup(self) -> None:
        sc, api = self.sc, self.api
        api.set_clock(lambda: self.now)
        import collector.mapping.uplink as uplink
        self._orig_iso = uplink._now_iso
        skew = next((f for f in sc.of("clock_skew") if f.get("who", "plc") == "collector"), None)
        offset = timedelta(minutes=float(skew.get("skew_minutes", 3))) if skew else timedelta(0)
        uplink._now_iso = lambda: (self.now + offset).isoformat()
        buf = next((int(f.get("max_rows", 80)) for f in sc.of("buffer_full")), 2_000_000)
        for kind in LIVE:
            if kind in sc.channels:
                ch = LiveChannel(kind, api, self.workdir, machine_name=f"Filler 3 ({kind})", buffer_max_rows=buf)
                ch.map_alarms = sc.has("alarm_flood", "stuck_alarm")
                self.live[kind] = ch
                await ch.start_server(self.truth.start)
                ch.start_collector()
        for ch in self.live.values():
            if ch.edge:                                   # a subscriber-only host cannot ask for a rebirth: the edge node
                for _ in range(100):                      # births when the host comes online (Sparkplug primary host)
                    if ch.edge.spy and ch.stats.get("connected"):
                        break
                    await asyncio.sleep(0.05)
                await asyncio.sleep(0.4)
                ch.edge.birth(self.truth.start)
            for _ in range(200):                          # the collector's connection test reaches the API
                if api.engineer.get(f"/connections/{ch.cid}").json()["status"] == "tested":
                    break
                await asyncio.sleep(0.05)
            api.confirm_map(ch.cid, ch.map_items())
            await ch.wait_ready()
            api.turn_on(ch.cid)
        self.rss.append(_rss_mb())

    async def _teardown(self) -> None:
        try:
            import collector.mapping.uplink as uplink
            uplink._now_iso = self._orig_iso
        except Exception:
            pass
        for ch in self.live.values():
            try:
                await ch.stop()
            except Exception as e:
                self.notes.append(f"stop {ch.kind}: {e}")
        if self.api:
            self.api.close()

    # ---- playing the shift ----------------------------------------------------------------------------

    async def _play(self) -> None:
        steps = self.steps()
        i = 0
        while i < len(steps):
            ts = steps[i].ts
            group = []
            while i < len(steps) and steps[i].ts == ts:
                group.append(steps[i])
                i += 1
            self.now = ts
            for s in group:
                await self._step(s)
            await asyncio.sleep(self.pace)
            if len(self.rss) < 3 and i > len(steps) // 3 * (len(self.rss)):
                self.rss.append(_rss_mb())
        self.now = self.truth.end + timedelta(seconds=1)
        self.rss.append(_rss_mb())

    async def _step(self, s: Step) -> None:
        if s.kind == "event":
            for ch in self.live.values():
                if ch.link_up_flag and not getattr(ch, "frozen", False):
                    await ch.apply(s.event)
        elif s.kind == "probe":
            await _settle()
            s.probe.health = self.api.health(self.live[s.probe.channel].cid)
        elif s.kind in ("begin", "end"):
            await self._fault(s.kind, s.fault, s.ts)

    async def _fault(self, phase: str, f, ts: datetime) -> None:
        chans = [self.live[c] for c in f.channels() if c in self.live] if f.type in (
            "link_drop", "flapping_link", "plc_restart") else list(self.live.values())
        if f.type == "link_drop":
            for ch in chans:
                await (ch.link_down() if phase == "begin" else ch.link_up(ts))
            if phase == "end":
                await self._republish(chans, ts)

    async def _republish(self, chans: list[LiveChannel], ts: datetime) -> None:
        """After a cable is back the PLC keeps its last values (with their own source stamps); MQTT edge nodes rebirth."""

    async def _drain(self) -> None:
        """Let everything buffered reach the API."""
        end = time.monotonic() + 30
        last = -1
        while time.monotonic() < end:
            pending = sum(ch.stats.get("buffered", 0) for ch in self.live.values())
            sent = sum(ch.stats.get("sent", 0) for ch in self.live.values())
            if pending == 0 and sent == last:
                break
            last = sent
            await asyncio.sleep(0.4)
        await asyncio.sleep(0.3)

    def _evidence(self) -> Evidence:
        final = {k: self.api.health(ch.cid) for k, ch in self.live.items()}
        return Evidence(final_health=final, api=self.api, live=self.live, probes=self.probes, rss=self.rss, workdir=self.workdir,
                        notes=self.notes)


__all__ = ["Rig", "RunResult"]
