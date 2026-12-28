"""Checks that belong to one kind of fault (alarms, bad values, duplicates ...), on top of the common ones."""
from __future__ import annotations

import math
import sqlite3
from datetime import timedelta

from plantsim.compare import Check
from plantsim.line import GroundTruth
from plantsim.scenario import Scenario


def _series(ev, ch, tag: str) -> list[tuple]:
    addr = ch.address(tag)
    return sorted((t, v) for (a, t), v in ev.api.signals(ch.cid).items() if a == addr)


def _dropped(ev, ch) -> int:
    path = ev.workdir / ch.kind / f"connection-{ch.cid}.sqlite"
    if not path.is_file():
        return 0
    con = sqlite3.connect(path)
    try:
        row = con.execute("SELECT value FROM stats WHERE name='dropped'").fetchone()
    finally:
        con.close()
    return int(row[0]) if row else 0


def extra_checks(sc: Scenario, truth: GroundTruth, ev) -> list[Check]:
    out: list[Check] = []
    live = ev.live
    if sc.has("alarm_flood", "stuck_alarm"):
        want = truth.alarms_active_at(truth.end)
        n_events = len([e for e in truth.events if e.kind == "alarm"])
        for kind, ch in live.items():
            s = _series(ev, ch, "AlarmCount")
            last = int(s[-1][1]) if s else None
            out.append(Check(f"{kind}: alarm count ends at the true value", last == want,
                             f"truth {want} active at the end of the shift, stored {last}"))
            if sc.has("alarm_flood"):
                if kind == "mqtt":
                    # the count as the shift began is a value too: heard before the tag was mapped, sent when it was
                    changes = [(t, v) for t, v in s if (t, v) != (truth.start, 0)]
                    out.append(Check("mqtt: every alarm change is stored once", len(changes) == n_events,
                                     f"{n_events} changes published, {len(changes)} stored"))
                else:
                    out.append(Check("opcua: the flood is sampled, not lost", len(s) >= max(10, n_events // 100),
                                     f"{n_events} changes published, {len(s)} sampled (OPC UA coalesces a burst faster than "
                                     f"its sampling interval; the last value is exact)",
                                     "a burst faster than the sampling interval is coalesced"))
    if sc.has("duplicates", "out_of_order"):
        for kind, ch in live.items():
            if ch.edge:
                if sc.has("duplicates"):
                    out.append(Check("mqtt: duplicates were really sent", ch.edge.duplicated > 0,
                                     f"{ch.edge.duplicated} messages delivered twice, none stored twice (stops exact)"))
                if sc.has("out_of_order"):
                    out.append(Check("mqtt: out-of-order messages were really sent", ch.edge.out_of_order > 0,
                                     f"{ch.edge.out_of_order} messages delivered after the one that followed them"))
    if sc.has("bad_values"):
        for kind, ch in live.items():
            vals = [v for _, v in _series(ev, ch, "Speed")]
            bad = [v for v in vals if isinstance(v, float) and not math.isfinite(v)]
            out.append(Check(f"{kind}: no NaN is stored", not bad and bool(vals),
                             f"{len(vals)} speed values stored, {len(bad)} not finite"))
    if sc.has("unit_change"):
        f = sc.of("unit_change")[0]
        at = truth.start + timedelta(minutes=f.at_min)
        for kind, ch in live.items():
            s = _series(ev, ch, "Speed")
            before = [v for t, v in s if t < at and v > 50]
            after = [v for t, v in s if t > at + timedelta(minutes=5)]
            out.append(Check(f"{kind}: the new unit is stored as sent", bool(before) and bool(after) and max(after) < 5,
                             f"before {len(before)} readings near 120, after {len(after)} readings at most "
                             f"{max(after) if after else None} (never rescaled)"))
    if sc.has("buffer_full"):
        for kind, ch in live.items():
            n = _dropped(ev, ch)
            out.append(Check(f"{kind}: dropped readings are counted", n > 0,
                             f"{n} oldest readings dropped and counted while the disk was full",
                             "the oldest readings of the outage are gone; the newest were replayed in order"))
    if sc.has("api_down"):
        out.append(Check("the API was really unreachable", ev.api.http.refused > 0,
                         f"{ev.api.http.refused} collector calls refused, none lost"))
    if sc.has("collector_restart"):
        for kind, ch in live.items():
            out.append(Check(f"{kind}: collector restarted and resumed", ch.collector_runs == 2 and ch.collector_alive,
                             f"{ch.collector_runs} runs, buffer file kept between them"))
    if sc.has("rebirth"):
        for kind, ch in live.items():
            if ch.edge:
                out.append(Check("mqtt: aliases changed", ch.edge.bdseq >= 3 and min(ch.edge.aliases.values()) > 105,
                                 f"edge node birthed {ch.edge.bdseq} times, aliases now {sorted(ch.edge.aliases.values())[:2]}..."))
    return out


__all__ = ["extra_checks"]
