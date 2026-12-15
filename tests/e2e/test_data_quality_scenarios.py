"""Brief 214: plant-in-a-box scenarios as tests of the data-quality monitor.

One simulated shift (``plantsim.simulate``, the public API only) is played as the three signals a line maps (state,
good count, reject count). Each test injects ONE fault the way the bad-day scenarios of brief 194 describe it, runs the
monitor, and asserts it flags that fault and nothing else. No network, no database: the rules are pure.
"""
from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path
from typing import Callable, Optional

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "plantsim" / "src"))   # the pure simulator; the CI e2e job does not install plantsim
from plantsim import LineSpec, simulate  # noqa: E402

from rules import data_quality as dq

STATE = dq.SignalSpec("plc/State", "m1", "run_state", "Filler")
GOOD = dq.SignalSpec("plc/Good", "m1", "good_count", "Filler", limits=dq.Limits(max=1e7))
REJECT = dq.SignalSpec("plc/Reject", "m1", "reject_count", "Filler", limits=dq.Limits(max=1e7))
SPECS = [STATE, GOOD, REJECT]

Streams = dict[str, list[dq.Sample]]


def shift(**kw):
    return simulate(LineSpec(seed=kw.pop("seed", 7), **kw))


def streams(gt) -> Streams:
    out: Streams = {s.address: [] for s in SPECS}
    for e in gt.events:
        if e.kind == "state":
            out[STATE.address].append(dq.Sample(e.ts, e.state_code))
        elif e.kind == "count":
            out[GOOD.address].append(dq.Sample(e.ts, e.good))
            out[REJECT.address].append(dq.Sample(e.ts, e.reject))
    return out


def minutes(gt, m: float):
    return gt.start + timedelta(minutes=m)


def monitor(gt, data: Streams, *, stops=(), drift: Optional[float] = None):
    return dq.assess(SPECS, data, start=gt.start, end=gt.end, now=gt.end, stops=stops, clock_drift_seconds=drift)


def flagged(a: dq.Assessment) -> set[tuple[str, str]]:
    return {(f.code, f.address) for f in a.findings}


def drop(data: Streams, a, b, addresses=(GOOD.address, REJECT.address)) -> Streams:
    return {k: [s for s in v if not (a <= s.ts < b)] if k in addresses else v for k, v in data.items()}


def test_a_normal_shift_is_clean():
    gt = shift()
    a = monitor(gt, streams(gt))
    assert a.findings == ()
    assert {k: t.status for k, t in a.kpis.items()} == {k: "trusted" for k in dq.KPIS}


def test_network_drop_is_a_gap_and_the_kpis_say_so():
    gt = shift()
    d = streams(gt)
    d = drop(d, minutes(gt, 180), minutes(gt, 192))
    a = monitor(gt, d)
    assert flagged(a) == {("gap", GOOD.address), ("gap", REJECT.address)}
    t = a.kpis["performance"]
    assert t.status == "check" and t.gaps and t.minutes_affected >= 12
    assert a.kpis["availability"].status == "trusted"      # the state signal kept its readings


def test_plc_restart_is_bad_quality_then_a_handled_reset():
    gt = shift()
    d = streams(gt)
    a0, b0 = minutes(gt, 150), minutes(gt, 156)
    offset = {}
    for addr in (GOOD.address, REJECT.address):
        out = []
        for s in d[addr]:
            if a0 <= s.ts < b0:
                out.append(dq.Sample(s.ts, None))
                continue
            if s.ts >= b0 and addr not in offset:
                offset[addr] = s.value
            out.append(dq.Sample(s.ts, s.value - offset[addr]) if s.ts >= b0 else s)
        d[addr] = out
    a = monitor(gt, d)
    assert flagged(a) == {("bad_quality", GOOD.address), ("bad_quality", REJECT.address),
                          ("counter_reset", GOOD.address), ("counter_reset", REJECT.address)}
    resets = [f for f in a.findings if f.code == "counter_reset"]
    assert all(f.severity == "note" for f in resets)
    deltas, _ = dq.counter_deltas([s for s in d[GOOD.address] if s.value is not None])
    assert min(x for _t, x in deltas) >= 0                       # never negative production


def test_a_frozen_good_count_during_production_is_flagged_and_alerts_once():
    gt = shift()
    d = streams(gt)
    at = minutes(gt, 200)
    held = next(s.value for s in reversed(d[GOOD.address]) if s.ts <= at)
    d[GOOD.address] = [s if s.ts <= at else dq.Sample(s.ts, held) for s in d[GOOD.address]]
    a = monitor(gt, d)
    assert flagged(a) == {("frozen", GOOD.address)}
    alerts = dq.frozen_alerts(a.findings)
    assert len(alerts) == 1 and alerts[0].producing
    again = dq.frozen_alerts(dq.assess(SPECS, d, start=gt.start, end=gt.end, now=gt.end).findings)
    assert [x.key for x in again] == [x.key for x in alerts]     # same episode, same key: one alert, not one per minute
    assert a.kpis["performance"].status == "check" and a.kpis["availability"].status == "trusted"


def test_a_removed_tag_stops_reporting_and_is_flagged():
    gt = shift()
    d = streams(gt)
    cut = minutes(gt, 300)
    d[REJECT.address] = [s for s in d[REJECT.address] if s.ts <= cut]
    a = monitor(gt, d)
    assert flagged(a) == {("frozen", REJECT.address)}


def test_a_16_bit_counter_rollover_is_handled_and_not_a_problem():
    gt = shift(rate_per_min=400.0)
    d = streams(gt)
    d[GOOD.address] = [dq.Sample(s.ts, s.value % 65_536) for s in d[GOOD.address]]
    assert gt.totals["good"] > 65_536
    a = monitor(gt, d)
    assert flagged(a) == {("counter_rollover", GOOD.address)}
    assert a.kpis["oee"].status == "trusted"
    deltas, _ = dq.counter_deltas(d[GOOD.address])
    assert sum(x for _t, x in deltas) == pytest.approx(gt.totals["good"], abs=1)


def test_bad_values_are_flagged_and_do_not_fake_a_reset():
    gt = shift()
    d = streams(gt)
    first = next(i for i, s in enumerate(d[GOOD.address]) if s.ts >= minutes(gt, 120))
    for k, wild in enumerate((-5, 1e12, -5)):
        d[GOOD.address][first + k] = dq.Sample(d[GOOD.address][first + k].ts, wild)
    a = monitor(gt, d)
    assert flagged(a) == {("out_of_range", GOOD.address)}


def test_the_plc_clock_five_minutes_ahead_is_flagged_on_every_signal():
    gt = shift()
    d = {k: [dq.Sample(s.ts, s.value, received_at=s.ts - timedelta(minutes=5)) for s in v] for k, v in streams(gt).items()}
    a = monitor(gt, d)
    assert flagged(a) == {("future_timestamp", s.address) for s in SPECS}


def test_collector_clock_off_is_flagged():
    gt = shift()
    a = monitor(gt, streams(gt), drift=-240.0)
    assert [f.code for f in a.findings] == ["clock_drift"]
    assert a.kpis["oee"].status == "check"


@pytest.mark.parametrize("name,inject", [
    ("duplicate messages", lambda d: {k: v + v[::7] for k, v in d.items()}),
    ("out of order messages", lambda d: {k: v[::-1] for k, v in d.items()}),
    ("api down then the outbox replays", lambda d: {k: [dq.Sample(s.ts, s.value, received_at=s.ts + timedelta(hours=2))
                                                        for s in v] for k, v in d.items()}),
])
def test_delivery_problems_that_lose_nothing_raise_nothing(name: str, inject: Callable[[Streams], Streams]):
    gt = shift()
    a = monitor(gt, inject(streams(gt)))
    assert a.findings == (), name


def test_an_alarm_flood_or_stuck_alarm_does_not_touch_the_mapped_signals():
    from plantsim import Alarm

    base = shift()
    gt = simulate(LineSpec(seed=7), extra_alarms=[Alarm("A99", minutes(base, 60), None)] +
                  [Alarm(f"A{i}", minutes(base, 200) + timedelta(seconds=i / 10), minutes(base, 202)) for i in range(500)])
    assert monitor(gt, streams(gt)).findings == ()


def test_the_same_stop_reported_twice_is_flagged_once():
    gt = shift()
    stops = [dq.StopRef("m1", s.start, s.end, s.reason_code) for s in gt.stops]
    assert dq.check_duplicate_stops(stops, now=gt.end) == []
    twice = stops + [dq.StopRef("m1", stops[3].start + timedelta(seconds=1), stops[3].end, stops[3].reason)]
    a = monitor(gt, streams(gt), stops=twice)
    assert [f.code for f in a.findings] == ["duplicate_stop"]
