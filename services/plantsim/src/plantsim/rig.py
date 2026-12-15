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
from plantsim.files import FileChannels
from plantsim.live import BACKOFF_CAP_S, LiveChannel, make_env
from plantsim.scenario import LIVE, Fault, Scenario

PACE_S = 0.005                    # least real pause between simulated moments; the lock-step wait does the rest
SETTLE_S = 0.6                    # let a health post or a probe land
PROBE_AFTER_MIN = 12.0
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
    def __init__(self, sc: Scenario, workdir: Optional[Path] = None, *, pace: float = PACE_S,
                 upload_latency_s: float = 0.0) -> None:
        self.sc, self.pace, self.upload_latency_s = sc, pace, upload_latency_s
        self.workdir = Path(workdir or tempfile.mkdtemp(prefix=f"plantsim-{sc.name}-"))
        self.truth = simulate(sc.spec(), extra_alarms=extra_alarms(sc, sc.spec().start))
        self.api: Optional[ApiHarness] = None
        self.live: dict[str, LiveChannel] = {}
        self.now = self.truth.start
        self.probes: list[Probe] = []
        self.notes: list[str] = []
        self.rss: list[float] = []
        self.files: Optional[FileChannels] = None
        self.stored: dict = {}                      # what the API stored, per channel, exactly as stored (see fingerprint)

    def sim_seconds(self) -> float:
        """The one clock of a rig run, as the collector sees it: simulated seconds since the start of the shift. Same on a slow
        runner and a fast laptop; it moves only when the rig moves it."""
        return (self.now - self.truth.start).total_seconds()

    def _backoff_elapsed(self) -> None:
        """A simulated outage is hours long, so the collector's upload back-off (at most BACKOFF_CAP_S) has run out by its end."""
        for ch in self.live.values():
            ch.bump += BACKOFF_CAP_S

    # ---- the plan: events and fault markers in time order ------------------------------------------

    def steps(self) -> list[Step]:
        out = [Step(e.ts, 1, "event", event=e) for e in self.truth.events]
        if any(c in self.sc.channels for c in ("sql", "csv")):
            out += [Step(seg.end, 1, "stopend", fault=seg) for seg in self.truth.stops]
        for f in self.sc.faults:
            a = self.truth.start + timedelta(minutes=f.at_min)
            b = a + timedelta(minutes=f.minutes)
            if f.type == "flapping_link":
                for (wa, wb) in self.sc.windows(self.truth.start, "flapping_link"):
                    drop = Fault("link_drop", (wa - self.truth.start).total_seconds() / 60,
                                 (wb - wa).total_seconds() / 60, f.params)
                    out += [Step(wa, 0, "begin", fault=drop), Step(wb, 2, "end", fault=drop)]
            else:
                out.append(Step(a, 0, "begin", fault=f))
                out.append(Step(b, 2, "end", fault=f))
                if f.type == "collector_restart" and "mqtt" in self.sc.channels:
                    rb = b + timedelta(minutes=float(f.get("edge_rebirth_min", 2)))     # the edge node's next birth
                    out.append(Step(rb, 2, "rebirth", fault=f))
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
            self.stored = self.fingerprint()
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
        api.http.latency_s = self.upload_latency_s
        import collector.mapping.runner as runner
        self._orig_check, runner.CHECK_EVERY_S = runner.CHECK_EVERY_S, 0.2     # time is compressed ~1000x: look often
        import collector.mapping.uplink as uplink
        self._orig_iso = uplink._now_iso
        skew = next((f for f in sc.of("clock_skew") if f.get("who", "plc") == "collector"), None)
        offset = timedelta(minutes=float(skew.get("skew_minutes", 3))) if skew else timedelta(0)
        uplink._now_iso = lambda: (self.now + offset).isoformat()
        buf = next((int(f.get("max_rows", 80)) for f in sc.of("buffer_full")), 2_000_000)
        if any(c in sc.channels for c in ("sql", "csv")):
            self.files = FileChannels(sc, self.truth, self.workdir)
        for kind in LIVE:
            if kind in sc.channels:
                ch = LiveChannel(kind, api, self.workdir, machine_name=f"Filler 3 ({kind})", buffer_max_rows=buf,
                               clock=self.sim_seconds)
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
                ch.birth(self.truth.start)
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
            import collector.mapping.runner as runner
            import collector.mapping.uplink as uplink
            runner.CHECK_EVERY_S = self._orig_check
            uplink._now_iso = self._orig_iso
        except Exception:
            pass
        for ch in self.live.values():
            try:
                await ch.stop()
            except Exception as e:
                self.notes.append(f"stop {ch.kind}: {e}")
        if self.files:
            self.files.close()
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
            if self.files:
                self.files.due(ts)
                self.files.tick()
            await self._settle_moment(ts)
            if len(self.rss) < 3 and i > len(steps) // 3 * (len(self.rss)):
                self.rss.append(_rss_mb())
        self.now = self.truth.end + timedelta(seconds=1)
        if self.files:
            self.files.unlock_table()
            self.files.finish(self.truth.end)
            self.files.settle()
        self.rss.append(_rss_mb())

    async def _settle_moment(self, ts: datetime) -> None:
        """Lock-step: the next simulated moment starts when the collector has this one, not after a fixed real-time pause."""
        flood = self._in_flood(ts)
        await asyncio.sleep(0.004 if flood else self.pace)
        await asyncio.gather(*(ch.settle(flush=not flood) for ch in self.live.values()))

    def _in_flood(self, ts: datetime) -> bool:
        return any(a <= ts <= b + timedelta(seconds=5) for a, b in self.sc.windows(self.truth.start, "alarm_flood"))

    async def _step(self, s: Step) -> None:
        if s.kind == "event":
            for ch in self.live.values():
                if not ch.frozen:                      # the PLC keeps running behind a dead cable
                    await ch.apply(s.event)
        elif s.kind == "stopend":
            self.files.stop_ended(s.fault)
        elif s.kind == "rebirth":
            for ch in self.live.values():
                if ch.edge and ch.edge.connected:
                    ch.birth(s.ts)
        elif s.kind == "probe":
            ch = self.live[s.probe.channel]
            await ch.settle(flush=True)                  # what the collector holds has reached the API before we look
            await _settle(1.0)
            s.probe.health = self.api.health(self.live[s.probe.channel].cid)
        elif s.kind in ("begin", "end"):
            await self._fault(s.kind, s.fault, s.ts)

    async def _fault(self, phase: str, f, ts: datetime) -> None:
        begin = phase == "begin"
        live = list(self.live.values())
        chans = [self.live[c] for c in f.channels() if c in self.live]
        t = f.type
        if t == "link_drop":
            for ch in chans:
                await (ch.link_down() if begin else ch.link_up(ts))
        elif t == "plc_restart":
            for ch in chans:
                if begin:
                    await ch.plc_restart_begin(ts)
                else:
                    seg = self.truth.state_at(ts)
                    await ch.plc_restart_end(ts, state=1 if seg.state == "running" else {"stopped": 0, "faulted": 3}.get(seg.state, 2),
                                             fault=seg.reason_code or "", alarms=self.truth.alarms_active_at(ts),
                                             counts=self.truth.counts_at(ts))
        elif t == "sql_locked":
            self.files.lock_table() if begin else self.files.unlock_table()
        elif t == "api_down":
            self.api.http.down = begin
            if not begin:
                self._backoff_elapsed()
        elif t == "buffer_full":
            pass                                         # the small buffer is set up front; the outage is the api_down fault
        elif t == "collector_restart":
            for ch in live:
                if begin:
                    await ch.stop_collector()
                else:
                    ch.start_collector()
                    await ch.wait_ready()
        elif t == "tag_rename" and begin:
            for ch in live:
                await ch.rename_tag(str(f.get("tag", "GoodCount")), ts, remove=bool(f.get("remove")))
        elif t == "rebirth" and begin:
            for ch in live:
                if ch.edge:
                    ch.birth(ts, new_aliases=True)
        elif t == "out_of_order":
            for ch in live:
                if ch.edge:
                    ch.edge.swap_every = int(f.get("every", 5)) if begin else 0
                    if not begin:
                        ch.edge.flush_held()
        elif t == "duplicates":
            for ch in live:
                if ch.edge:
                    ch.edge.dup_every = int(f.get("every", 3)) if begin else 0
        elif t == "clock_skew" and f.get("who", "plc") == "plc":
            for ch in live:
                ch.skew = timedelta(minutes=float(f.get("skew_minutes", 3))) if begin else ch.skew
        elif t == "bad_values":
            vals = [float("nan"), -5.0, 1e12] if not f.get("values") else [float(v) for v in f.get("values")]
            for ch in live:
                ch.bad_values = vals if begin else []
        elif t == "unit_change" and begin:
            for ch in live:
                ch.speed_factor = float(f.get("factor", 1 / 60))

    async def _drain(self) -> None:
        """Let everything the collector received reach the API: wait for its count of uploaded values to catch up with its count of
        received values (not for a fixed time). A scenario that drops values on purpose (a full disk) is done once uploads stop."""
        self._backoff_elapsed()
        end = time.monotonic() + 120
        last, still = -1, 0
        while time.monotonic() < end:
            done = all(ch.stats.get("sent", 0) + ch.stats.get("dropped", 0) >= ch.stats.get("values", 0)
                       for ch in self.live.values())
            pending = sum(ch.stats.get("buffered", 0) for ch in self.live.values())
            sent = sum(ch.stats.get("sent", 0) for ch in self.live.values())
            still = still + 1 if (pending == 0 and sent == last) else 0
            if done or still >= 3:
                break
            last = sent
            await asyncio.sleep(0.2)
        await asyncio.sleep(0.3)

    def fingerprint(self) -> dict:
        """Everything the API stored for each live channel, exactly (no tolerance): the same seed must give the same bytes."""
        out: dict = {}
        for kind, ch in self.live.items():
            stops = [(e.started_at.isoformat(), e.ended_at.isoformat() if e.ended_at else None, e.reason_code)
                     for e in self.api.stops(ch.cid, ch.machine_id)]
            runs = sorted((r.started_at.isoformat() if getattr(r, "started_at", None) else None, r.good, r.scrap)
                          for r in self.api.runs(ch.cid, ch.machine_id))
            out[kind] = {"stops": stops, "runs": runs}
        return out

    def _evidence(self) -> Evidence:
        final = {k: self.api.health(ch.cid) for k, ch in self.live.items()}
        return Evidence(final_health=final, files=self.files, api=self.api, live=self.live, probes=self.probes, rss=self.rss, workdir=self.workdir,
                        notes=self.notes)


__all__ = ["Rig", "RunResult"]
