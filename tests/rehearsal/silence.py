"""Brief 368, silence has a proof: a simulated machine, the collector's real buffer, reading log and uplink, and the
real connection routes (in-memory store) with a clock we move. Shared by the weekly rehearsal, the e2e scenario and
(by path) nothing else. Synthetic data only."""
from __future__ import annotations

import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "api" / "tests"))

import httpx
from test_connections_routes import env, wizard_to_mapped  # noqa: F401 - env is a fixture

from api.routes import connections as routes
from collector.mapping.buffer import SignalBuffer
from collector.mapping.uplink import Uplink
from collector.sources.base import Value

START = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
STATE, GOOD = "ns=2;s=Filler3.State", "ns=2;s=Filler3.Good"
STEP = 10                                     # seconds between two looks of the collector at the machine


def at(minute: float) -> datetime:
    return START + timedelta(minutes=minute)


class Link:
    """The API behind the plant's internet: it can be down, and it can lose the answer to a request it has taken."""

    def __init__(self, client, rng: random.Random) -> None:
        self.client, self.rng, self.down, self.lose = client, rng, False, 0.0

    def get(self, *a, **kw):
        return self.client.get(*a, **kw)

    def post(self, *a, **kw):
        if self.down:
            raise httpx.ConnectError("no internet")
        r = self.client.post(*a, **kw)
        if self.rng.random() < self.lose:
            raise httpx.ReadError("the answer was lost")
        return r


def inside(minute: float, spans) -> bool:
    return any(a <= minute < b for a, b in spans)


def run(env, monkeypatch, tmp_path, *, minutes: int, stops, internet=(), power=(), restarts=(), source=(),
        batch: int = 5000, lose: float = 0.0, seed: int = 0):
    """Drive the collector through the day. `stops` are (from, to) minutes the machine stood; `internet` outages,
    `power` cuts of the PC, `restarts` of the service and `source` outages likewise. Returns (connection id, kpis)."""
    from collector.mapping import uplink as uplink_mod

    c, _who, conns, kpis, _inc, ids = env
    clock = [START]
    monkeypatch.setattr(routes, "_now", lambda: clock[0])
    monkeypatch.setattr(uplink_mod, "MAX_BATCH", batch)
    cid = wizard_to_mapped(c, ids)
    assert c.post(f"/connections/{cid}/status", json={"on": True}).status_code == 200
    link = Link(c, random.Random(seed))
    link.lose = lose
    path = tmp_path / f"connection-{cid}.sqlite"
    wall = lambda: clock[0].timestamp()                                              # noqa: E731
    buffer = up = None
    last_state, changed_at, good, counted = None, START, 0, None
    was_source_down = False

    def open_() -> None:
        nonlocal buffer, up, counted, last_state
        buffer = SignalBuffer(path)
        buffer.reading_recover()
        up = Uplink(link, cid, clock=wall, wall=wall)
        counted = last_state = None                       # a fresh subscription delivers the current values

    for step in range(minutes * 60 // STEP + 1):
        minute = step * STEP / 60
        clock[0] = START + timedelta(seconds=step * STEP)
        link.down = inside(minute, internet)
        state = 0 if inside(minute, stops) else 1
        since = max([a for a, _b in stops if a <= minute] + [b for _a, b in stops if b <= minute] + [0])
        changed_at = at(since)
        if state and step % (60 // STEP) == 0 and step:
            good += 20
        off = inside(minute, power) or inside(minute, restarts)
        if off:
            if buffer is not None:
                if inside(minute, restarts):
                    buffer.reading_end("stopped")
                buffer.close()                            # a power cut ends nothing: the next start finds it open
                buffer = None
            continue
        if buffer is None:
            open_()
        source_down = inside(minute, source)
        if source_down:
            if not was_source_down:
                buffer.reading_end("source_down")
                up.send_health("down", buffered=buffer.count(), buffer=buffer, error="no answer")
            was_source_down = True
        else:
            if was_source_down:
                counted = last_state = None
            was_source_down = False
            fresh = []
            if state != last_state:
                fresh.append(Value(STATE, state, changed_at))
                last_state = state
            if good != counted:
                fresh.append(Value(GOOD, good, clock[0] if state else changed_at))
                counted = good
            if fresh:
                buffer.add(fresh, now=wall())
            buffer.reading_good(clock[0])
        if step % (20 // STEP) == 0:
            up.flush(buffer)
        if step % (60 // STEP) == 0:
            up.send_health("down" if source_down else "up", buffered=buffer.count(), buffer=buffer)

    link.down, link.lose = False, 0.0
    if buffer is None:
        open_()
    buffer.reading_end("stopped")
    for _ in range(2000):
        clock[0] += timedelta(seconds=40)                 # past any back-off
        up.flush(buffer)
        up.send_health("up", buffered=buffer.count(), buffer=buffer)
        if not buffer.count() and not buffer.reading_unsent():
            break
    assert not buffer.count() and not buffer.reading_unsent()
    buffer.close()
    return cid, kpis, conns


def picture(cid, kpis, conns, minutes: int) -> list[set[str]]:
    """For the middle of every minute, what the product says: any of stopped, running, not read."""
    tag = f"conn:{cid}"
    stops = [(e.started_at, e.ended_at) for e in kpis.events if e.source_file == tag]
    periods = [(r.started_at, r.ended_at) for r in kpis.runs if r.source_file == tag]
    gaps = [(g.start, g.end) for g in conns.gaps.get(next(k for k in conns.conns if str(k) == cid), {}).values()]
    out = []
    for m in range(minutes):
        when = at(m + 0.5)
        has = lambda spans: any(a <= when < b for a, b in spans)                     # noqa: E731
        says = set()
        if has(gaps):
            says.add("not read")
        if has(stops):
            says.add("stopped")
        elif has(periods):
            says.add("running")
        out.append(says)
    return out


def stops_of(cid, kpis) -> list[tuple[float, float]]:
    """The stops as (from, to) minutes."""
    return sorted((round((e.started_at - START).total_seconds() / 60, 1),
                   round((e.ended_at - START).total_seconds() / 60, 1))
                  for e in kpis.events if e.source_file == f"conn:{cid}")
