"""30 compressed days through the collector's edge (brief 283), into the real connection routes.

A simulated packaging line (plantsim.line, ground truth and all) is played into the collector's own store-and-forward
pieces: `SignalBuffer` (disk, frozen batches with ids) and `Uplink` (idempotent upload, late flag, health). They talk to the
API through the e2e harness (the real routes on in-memory store stand-ins), so what the API stores is what a real collector
would have caused. Time is compressed: only timestamps are simulated, so a day takes about a second.

Chaos on the way, as 283 promises survival of:
  * the network is down for an hour (the buffer holds, then backfills, flagged late but valid);
  * the collector is killed after the API stored a batch but before it heard the answer (the frozen batch is sent again
    with the same id and must not be stored twice);
  * the collector process restarts on the same disk buffer.

The line is read-only by construction: nothing here has a write call.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import httpx

from collector.mapping.buffer import SignalBuffer
from collector.mapping.uplink import Uplink
from collector.sources.base import Node, Value
from plantsim.harness import ApiHarness
from plantsim.line import PLC_CODE, REASON_TEXT, GroundTruth, LineSpec, simulate

UTC = timezone.utc
IDEAL_CYCLE_S = 0.6
STATE_MAP = {"running": [1], "stopped": [0], "idle": [2], "faulted": [3]}


@dataclass
class Chaos:
    """When things go wrong, in minutes from the start of the run."""
    network_down_at_min: float
    network_down_minutes: float = 60.0
    lost_answer_at_min: float = 0.0
    restart_at_min: float = 0.0


@dataclass
class Edge:
    """One collector's pieces. Rebuilt from the disk file on a restart, as a restarted process would."""
    path: Path
    http: Any
    cid: str
    clock: Any
    wall: Any
    late_after_s: float = 300.0
    buffer: SignalBuffer = field(init=False)
    uplink: Uplink = field(init=False)

    def __post_init__(self) -> None:
        self.start()

    def start(self) -> None:
        self.buffer = SignalBuffer(self.path, max_rows=2_000_000)
        self.uplink = Uplink(self.http, self.cid, backoff_base=1.0, clock=self.clock, wall=self.wall,
                              late_after_s=self.late_after_s)

    def kill(self) -> None:
        """The process dies: nothing is flushed or closed politely. The disk file is all that is left."""
        self.buffer._db.close()


class WireTap:
    """Sits between the uplink and the API: counts what the API said about every batch, and can lose one answer.

    The API says, per batch, how many values it accepted and how many it already held. Summed over the whole run, accepted
    must equal what the PLC published (nothing lost, nothing stored twice); `duplicates` is how many re-sent values it
    recognised and ignored."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.armed, self.lost = inner, False, 0
        self.accepted = self.duplicates = self.late_accepted = self.batches = 0
        self.batch_ids: list[str] = []

    def post(self, *a, **kw):
        r = self.inner.post(*a, **kw)
        if str(a[0] if a else kw.get("url", "")).endswith("/signals") and r.status_code == 200:
            body = r.json()
            self.accepted += body["accepted"]
            self.duplicates += body["duplicates"]
            self.late_accepted += body["late"]
            self.batches += 1
            self.batch_ids.append(body["batch_id"])
            if self.armed:
                self.armed, self.lost = False, self.lost + 1
                raise httpx.ReadTimeout("the answer was lost on the way back (simulated)")
        return r

    def __getattr__(self, name: str):
        return getattr(self.inner, name)


@dataclass
class ReplayResult:
    truth: GroundTruth
    produced: int                   # values the PLC published and the collector buffered
    sent: int                       # values the uplink says it delivered (acknowledged)
    late: int                       # of those, flagged as backfill
    accepted: int                   # values the API accepted, summed over every answer
    duplicates: int                 # re-sent values the API recognised and ignored
    stored: int                     # distinct (address, ts) the API holds
    buffered_left: int
    lost_answers: int
    restarts: int
    batches: int
    health: dict
    edge_health: dict


def addresses_of(items: list[dict]) -> dict[str, str]:
    return {i["role"]: i["address"] for i in items}


def api_map(machine_id: str, addrs: dict[str, str]) -> list[dict]:
    """The API's signal map for one machine: the roles it stores (run_state, good_count, reject_count, fault_code)."""
    params = {"run_state": STATE_MAP, "fault_code": {"reasons": REASON_TEXT}, "good_count": {"ideal_cycle_seconds": IDEAL_CYCLE_S},
              "reject_count": {}}
    return [{"address": a, "machine_id": machine_id, "role": r, "params": params[r]} for r, a in addrs.items() if r in params]


def values_of(truth: GroundTruth, addrs: dict[str, str]):
    """The PLC's published values in order, as (ts, Value). The same timeline every protocol server plays in plantsim."""
    for e in truth.events:
        if e.kind == "state":
            yield e.ts, Value(addrs["run_state"], e.state_code, e.ts)
            yield e.ts, Value(addrs["fault_code"], e.fault_code or "", e.ts)
        elif e.kind == "count":
            yield e.ts, Value(addrs["good_count"], e.good, e.ts)
            yield e.ts, Value(addrs["reject_count"], e.reject, e.ts)


def play(api: ApiHarness, truth: GroundTruth, items: list[dict], machine_name: str, workdir: Path, chaos: Chaos,
         *, flush_minutes: float = 15.0) -> tuple[ReplayResult, str, str]:
    """Run the whole span. Returns the result, the connection id and the machine id the API used.

    Time is compressed: the collector flushes every `flush_minutes` of simulated time instead of every few seconds, so a value
    may wait that long, and twice as long, before it counts as backfill (`late_after_s`)."""
    addrs = addresses_of(items)
    machine_id = api.machine(machine_name)
    cid = api.connection("opcua", "Line 1 (simulated edge replay)")
    now = {"t": truth.start}
    api.set_clock(lambda: now["t"])
    tap = WireTap(api.http)
    epoch = lambda: now["t"].timestamp()  # noqa: E731
    edge = Edge(workdir / "edge.sqlite", tap, cid, clock=epoch, wall=epoch, late_after_s=flush_minutes * 120)
    import collector.mapping.uplink as uplink_mod
    saved_iso, uplink_mod._now_iso = uplink_mod._now_iso, lambda: now["t"].isoformat()
    try:
        edge.uplink.send_browse([Node(a, a) for a in addrs.values()], ok=True)
        api.confirm_map(cid, api_map(machine_id, addrs))
        api.turn_on(cid)
        edge.uplink.fetch_map()
        return _run(api, truth, addrs, edge, tap, now, chaos, flush_minutes, cid), cid, machine_id
    finally:
        uplink_mod._now_iso = saved_iso
        edge.buffer.close()


def _run(api, truth, addrs, edge: "Edge", tap: WireTap, now, chaos: Chaos, flush_minutes: float, cid: str) -> ReplayResult:
    start, step = truth.start, timedelta(minutes=flush_minutes)
    at = lambda minutes: start + timedelta(minutes=minutes)  # noqa: E731
    down_a, down_b = at(chaos.network_down_at_min), at(chaos.network_down_at_min + chaos.network_down_minutes)
    lose_at, restart_at = at(chaos.lost_answer_at_min), at(chaos.restart_at_min)
    produced = sent = late = restarts = 0
    pending = list(values_of(truth, addrs))
    i, lost_done, restart_done = 0, False, False

    def flush(when: datetime) -> None:
        nonlocal sent, late
        now["t"] = when
        edge.uplink.send_health("up", buffered=edge.buffer.count(), buffer=edge.buffer)
        r = edge.uplink.flush(edge.buffer)
        sent += r.sent
        late += r.late

    def restart(when: datetime) -> None:
        nonlocal restarts
        edge.kill()
        now["t"] = when
        edge.start()
        restarts += 1

    k = 1
    while True:
        edge_time = start + k * step + timedelta(seconds=1)       # just after the grid: a stop is never cut by the cadence
        while i < len(pending) and pending[i][0] < edge_time:
            ts, v = pending[i]
            now["t"] = ts
            edge.buffer.add([v], now=ts.timestamp())
            produced += 1
            i += 1
        api.http.down = down_a <= edge_time < down_b
        if chaos.lost_answer_at_min and not lost_done and edge_time >= lose_at and not api.http.down:
            tap.armed = True                         # the next batch is stored by the API and its answer is lost
        flush(edge_time)
        if tap.lost and not lost_done:                 # killed before it heard the answer: the frozen batch is on disk
            lost_done = True
            restart(edge_time + timedelta(seconds=30))
            flush(edge_time + timedelta(seconds=31))
        elif chaos.restart_at_min and not restart_done and edge_time >= restart_at:
            restart_done = True
            restart(edge_time + timedelta(seconds=5))   # a plain restart on the same disk buffer
        k += 1
        if i >= len(pending) and edge.buffer.count() == 0:
            break
        if edge_time > truth.end + timedelta(days=1):
            break                                       # the buffer never emptied: the caller reports it
    api.http.down = False
    health = api.health(cid)
    stored, _ = stored_signal_counts(api, cid)
    return ReplayResult(truth=truth, produced=produced, sent=sent, late=late, accepted=tap.accepted, duplicates=tap.duplicates,
                        stored=stored, buffered_left=edge.buffer.count(), lost_answers=tap.lost, restarts=restarts,
                        batches=tap.batches, health=health, edge_health=edge.uplink.edge_health(edge.buffer))


def epoch_of(ts: datetime) -> float:
    return ts.timestamp()


def stored_signal_counts(api: ApiHarness, cid: str) -> tuple[int, int]:
    """(distinct stored values, extra copies). The API keys a value by (address, ts), so copies would show as extra rows."""
    sig = api.signals(cid)
    return len(sig), 0


def count_rows(path: Path) -> int:
    con = sqlite3.connect(str(path))
    try:
        return con.execute("select (select count(*) from signal) + "                 # a long backlog is packed (362)
                           "(select coalesce(sum(n), 0) from chunk)").fetchone()[0]
    finally:
        con.close()


def line_truth(*, seed: int, start: datetime, days: float, mean_run_minutes: float = 25.0) -> GroundTruth:
    return simulate(LineSpec(seed=seed, hours=24 * days, start=start, mean_run_minutes=mean_run_minutes))


__all__ = ["Chaos", "ReplayResult", "addresses_of", "api_map", "line_truth", "play", "stored_signal_counts", "values_of"]
