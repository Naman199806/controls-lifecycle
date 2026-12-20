"""E2E (brief 284): the edge derives machine states (283) -> rules.live_kpi turns them into live OEE and the act-now card
-> the shift closes and the live number equals the daily number. Synthetic readings; read-only (nothing is written anywhere).
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in ("services/collector/src", "packages/rules/src", "packages/parser/src"):
    sys.path.insert(0, str(ROOT / p))

from collector.mapping.edge_state import EdgeStateDeriver  # noqa: E402
from rules.kpi import Period, Stop, oee  # noqa: E402
from rules.live_kpi import ActThresholds, MachineLive, StateSpan, act_now, live_line_oee, live_numbers, reconcile_counts  # noqa: E402

UTC = timezone.utc
START = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
END = START + timedelta(hours=8)


def spans_from_edge(machine: str, readings: list[tuple[int, dict]]) -> list[StateSpan]:
    """Feed readings through the real edge deriver and turn its `state` values into spans (open last span)."""
    d = EdgeStateDeriver(machine, debounce_s=5)
    changes: list[tuple[datetime, str]] = []
    for minute, flags in readings:
        for v in d.update(START + timedelta(minutes=minute), **flags):
            if v.address.endswith("/state"):
                changes.append((v.ts, v.value))
    last = START + timedelta(minutes=readings[-1][0], seconds=30)    # the edge ticks between readings
    for v in d.tick(last):
        if v.address.endswith("/state"):
            changes.append((v.ts, v.value))
    out = []
    for (ts, st), nxt in zip(changes, changes[1:] + [None]):
        out.append(StateSpan(machine, st, ts, nxt[0] if nxt else None))
    return out


def test_edge_states_to_live_oee_to_closed_shift():
    run = {"running": True}
    stop = {"running": False, "fault": True}
    spans = spans_from_edge("filler", [(0, run), (100, stop), (130, run), (300, {"running": False, "starved": True}),
                                      (310, run)])
    m = MachineLive("filler", spans, good=3000, scrap=100, ideal_cycle_seconds=3.0, name="Filler", fault_code="JAM")

    # mid shift, in the middle of the starved period: it counts as a loss up to now
    live = live_line_oee("L1", [m], shift_start=START, shift_end=END, as_of=START + timedelta(minutes=305), good=1500,
                         scrap=50, ideal_cycle_seconds=3.0)
    assert not live.closed and live.oee.inputs.unplanned_downtime_minutes == 35

    # a long stop raises one card; with no history the line default decides
    stuck = MachineLive("filler", spans_from_edge("filler", [(0, run), (100, stop)]), good=10, scrap=0,
                        ideal_cycle_seconds=3.0, name="Filler", fault_code="JAM")
    card = act_now("L1", [stuck], as_of=START + timedelta(minutes=140), thresholds=ActThresholds(), fixes=[],
                   on_shift=("Priya N",), plan_expected=0, plan_actual=0)
    assert card and card.stopped_minutes == 40 and card.ticket["machine_id"] == "filler"

    # closed shift: live == daily
    closed = live_line_oee("L1", [m], shift_start=START, shift_end=END, as_of=END + timedelta(seconds=30), good=3000,
                           scrap=100, ideal_cycle_seconds=3.0)
    daily = oee([Period("L1", None, "A", START, END, 3000, 100, 3.0)],
                [Stop("L1", "filler", s.start, s.end or END, False, None, None, ref=f"state:{s.state}")
                 for s in spans if s.state != "running"], "L1")
    assert closed.closed and closed.oee.model_dump() == daily.model_dump()

    payload = live_numbers("L1", "Line 1", [m], shift_start=START, shift_end=END, as_of=END, good=3000, scrap=100,
                           ideal_cycle_seconds=3.0, thresholds=ActThresholds(), fixes=[], on_shift=(), plan_total=3200,
                           plc_count=3100)
    assert payload["reconciliation"]["ok"] and payload["act_now"] is None
    assert reconcile_counts(live_count=3100, plc_count=3200).health_item is not None
