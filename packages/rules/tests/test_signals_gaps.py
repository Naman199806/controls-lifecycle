"""Brief 336: a stretch nothing was read for is never counted as running or stopped, and its parts are not counted.
Synthetic values only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from rules import data_quality as dq
from rules import signals as sg

T = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


def at(minutes: float) -> datetime:
    return T + timedelta(minutes=minutes)


def sig(role: str, minutes: float, value) -> sg.Signal:
    return sg.Signal(machine_id="m1", role=role, ts=at(minutes), value=value, ref=f"{role}@{minutes}")


MACHINE = sg.MachineConfig(machine_id="m1", line_id="l1", ideal_cycle_seconds=1.0)
SIGNALS = [sig("run_state", 0, 1), sig("good_count", 0, 0), sig("good_count", 10, 600),
           sig("good_count", 30, 1800), sig("good_count", 40, 2400)]


def report(signals=SIGNALS, gaps=()):
    return sg.report(signals, [MACHINE], start=T, end=at(40), gaps=gaps)


def test_a_gap_is_neither_running_nor_stopped_time_and_counts_no_parts():
    r = report(gaps=[(at(10), at(30))])
    assert r.line.inputs.period_minutes == 20                  # 40 minutes less the 20 not read
    assert r.line.inputs.good_count == 1200                    # 0-10 and 30-40; the 1200 made across it are not
    assert [(e.start, e.end) for e in r.events] == [(at(0), at(10)), (at(30), at(40))]
    assert all(c.end <= at(10) or c.start >= at(30) for c in r.counts)


def test_a_stop_across_a_gap_is_cut_at_it():
    r = report([sig("run_state", 0, 1), sig("run_state", 5, 0), sig("run_state", 35, 1)], gaps=[(at(10), at(30))])
    stops = [(e.start, e.end) for e in r.events if e.is_stop]
    assert stops == [(at(5), at(10)), (at(30), at(35))]


def test_no_gaps_changes_nothing():
    assert report(gaps=[]) == report()
    assert report().line.inputs.good_count == 2400


def test_a_gap_makes_the_kpis_say_check_this_and_names_the_stretch():
    specs = [dq.SignalSpec("S", "m1", "run_state"), dq.SignalSpec("G", "m1", "good_count")]
    samples = {a: [dq.Sample(at(m), v) for m, v in ((0, 1), (1, 1), (2, 1))] for a in ("S", "G")}
    out = dq.assess(specs, samples, start=T, end=at(4), now=at(4), link_gaps=[(at(1), at(2), ("S", "G"))])
    trust = out.kpis["availability"]
    assert trust.status == "check" and (at(1), at(2)) in trust.gaps
    assert any(f.code == "link_gap" for f in out.findings)
