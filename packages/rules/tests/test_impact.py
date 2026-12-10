"""Downtime minutes recovered (brief 140): MTTR, repeat stops, recovered minutes, dollars and the comparability
checks. Every expected number is worked by hand in the comment beside it. Synthetic data only."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from rules import impact
from rules.impact import (
    BENCHMARK, MIN_STOPS, ImpactInputError, ImpactStop, ImpactWindow, ImpactWorkOrder, compute, headline,
    pilot_windows, round_half, stops_from_work_orders,
)

UTC = timezone.utc
BASE = ImpactWindow(date(2026, 10, 1), date(2026, 10, 30))      # 30 days
PILOT = ImpactWindow(date(2026, 10, 31), date(2026, 11, 29))    # 30 days
VECTORS = Path(__file__).resolve().parents[3] / "apps" / "web" / "features" / "impact" / "impact-vectors.json"


def stop(day: date, minutes: float | None, machine: str = "M1", fault: str = "F1", hour: int = 6) -> ImpactStop:
    t = datetime(day.year, day.month, day.day, hour, tzinfo=UTC)
    return ImpactStop(start=t, end=None if minutes is None else t + timedelta(minutes=minutes), machine=machine,
                      fault_code=fault)


def run(first: date, n: int, minutes: float, step: int = 2, **kw) -> list[ImpactStop]:
    """n stops, one every ``step`` days (inside a 30-day window up to 15), each on its own machine: none repeats."""
    return [stop(first + timedelta(days=step * i), minutes, machine=f"M{i}", **kw) for i in range(n)]


def fig(r, key):
    return next(f for f in r.figures if f.key == key)


def check(r, key):
    return next(c for c in r.checks if c.key == key)


def test_worked_example_from_the_method_doc():
    # Baseline: 10 stops x 60 min = 600 min in 30 days -> MTTR 60, 600 min/month.
    # Pilot:    10 stops x 45 min = 450 min in 30 days -> MTTR 45, 450 min/month.
    # Recovered 600 - 450 = 150 min/month; faster fixes 10 x (60 - 45) = 150; fewer stops (10 - 10) x 60 = 0.
    # Plant cost $12,000/h = $200/min -> $30,000/month.
    r = compute(baseline=BASE, pilot=PILOT, stops=run(BASE.start, 10, 60) + run(PILOT.start, 10, 45),
                plant_cost_per_hour=12_000, plant_cost_source="Plant finance")
    assert r.status == "ok" and r.source == "stops"
    assert (r.mttr_before_minutes, r.mttr_after_minutes) == (60.0, 45.0)
    assert r.recovered_minutes_per_month == 150.0
    assert (r.recovered_from_faster_fixes, r.recovered_from_fewer_stops) == (150.0, 0.0)
    assert r.dollars_per_month == 30_000.0
    assert r.cost.basis == "plant" and r.cost.citation == "Plant finance"
    assert fig(r, "recovered").formula.endswith("600.0 - 450.0 = 150.0 min/month")
    assert fig(r, "mttr_before").formula.startswith("600.0 stop minutes / 10 stops = 60.0 min")
    assert all(c.ok for c in r.checks)
    assert headline(r).startswith("150.0 downtime minutes recovered per month")


def test_fewer_stops_and_faster_fixes_split_exactly():
    # Baseline 15 x 40 = 600 (MTTR 40, 15 stops/month); pilot 10 x 30 = 300 (MTTR 30).
    # Recovered 300 = faster 10 x 10 = 100 + fewer (15 - 10) x 40 = 200.
    r = compute(baseline=BASE, pilot=PILOT, stops=run(BASE.start, 15, 40) + run(PILOT.start, 10, 30))
    assert r.recovered_minutes_per_month == 300.0
    assert r.recovered_from_faster_fixes == 100.0 and r.recovered_from_fewer_stops == 200.0


def test_repeat_stop_is_same_fault_same_machine_within_14_days():
    d = BASE.start
    stops = run(d, 10, 30, fault="X") + [
        stop(d, 20, "PK1", "JAM"), stop(d + timedelta(days=10), 20, "PK1", "JAM"),      # repeat (10 days)
        stop(d + timedelta(days=24), 20, "PK1", "JAM"),                                  # repeat (14 days after day 10)
        stop(d + timedelta(days=11), 20, "PK2", "JAM"),                                  # other machine: not
        stop(d + timedelta(days=12), 20, "PK1", "TEMP"),                                 # other fault: not
        stop(d + timedelta(days=13), 20, None, "JAM"), stop(d + timedelta(days=14), 20, None, "JAM"),  # no machine
        stop(d + timedelta(days=15), 20, "PK3", None), stop(d + timedelta(days=16), 20, "PK3", None),  # no code
    ]
    r = compute(baseline=BASE, pilot=PILOT, stops=stops + run(PILOT.start, 10, 30))
    assert r.repeat_stops_before == 2 and r.repeat_stops_after == 0


def test_fifteen_days_apart_is_not_a_repeat_and_codes_are_folded():
    d = BASE.start
    stops = [stop(d, 10, "pk1", " jam "), stop(d + timedelta(days=15), 10, "PK1", "JAM"),
             stop(d + timedelta(days=16), 10, "PK1 ", "jam")]                          # 1 day later: repeat
    r = compute(baseline=BASE, pilot=PILOT, stops=stops + run(BASE.start, 10, 10) + run(PILOT.start, 10, 10))
    assert r.repeat_stops_before == 1


def test_too_few_stops_gives_no_comparison_but_shows_both_sides():
    r = compute(baseline=BASE, pilot=PILOT, stops=run(BASE.start, 10, 60) + run(PILOT.start, MIN_STOPS - 1, 45))
    assert r.status == "too_few_stops"
    assert r.recovered_minutes_per_month is None and r.dollars_per_month is None
    assert r.message.startswith("Too few stops to compare")
    assert not check(r, "min_sample").ok and check(r, "min_sample").blocking
    assert r.mttr_after_minutes == 45.0 and r.pilot.stops == 9
    assert {f.key for f in r.figures} == {"mttr_before", "mttr_after", "repeat_before", "repeat_after"}
    assert headline(r) == r.message


def test_missing_end_times_are_left_out_and_counted():
    stops = run(BASE.start, 10, 60) + [stop(BASE.start, None), stop(BASE.start + timedelta(days=1), None)]
    # an end before its start is no end time either
    t = datetime(2026, 11, 2, 6, tzinfo=UTC)
    stops += [ImpactStop(start=t, end=t - timedelta(minutes=5), machine="M1", fault_code="F1")]
    r = compute(baseline=BASE, pilot=PILOT, stops=stops + run(PILOT.start, 10, 45))
    assert r.baseline.records_in == 12 and r.baseline.excluded_missing_end == 2 and r.baseline.stops == 10
    assert r.pilot.excluded_missing_end == 1
    assert r.mttr_before_minutes == 60.0
    c = check(r, "missing_end")
    assert not c.ok and not c.blocking and "2 stop(s) in the baseline and 1 in the pilot" in c.message


def test_unequal_windows_compare_per_30_days_and_are_flagged():
    pilot = ImpactWindow(date(2026, 10, 31), date(2026, 11, 14))    # 15 days
    # Baseline 600 min / 30 d x 30 = 600; pilot 10 x 30 = 300 min / 15 d x 30 = 600 -> nothing recovered.
    r = compute(baseline=BASE, pilot=pilot,
                stops=run(BASE.start, 10, 60) + [stop(pilot.start + timedelta(days=i), 30, f"M{i}") for i in range(10)])
    assert r.recovered_minutes_per_month == 0.0
    c = check(r, "equal_windows")
    assert not c.ok and "Baseline 30 days, pilot 15 days" in c.message


def test_big_change_in_volume_or_run_hours_is_flagged_not_hidden():
    s = run(BASE.start, 10, 60) + run(PILOT.start, 10, 45)
    r = compute(baseline=BASE, pilot=PILOT, stops=s, baseline_volume=300_000, pilot_volume=200_000,
                baseline_run_hours=600, pilot_run_hours=630)
    vol, hrs = check(r, "volume"), check(r, "run_hours")
    assert not vol.ok and "-33%" in vol.message and "More than 20%" in vol.message
    assert hrs.ok and "+5%" in hrs.message
    assert r.status == "ok"                                     # flagged, the number is still shown
    unchecked = compute(baseline=BASE, pilot=PILOT, stops=s)
    assert check(unchecked, "volume").ok and "not checked" in check(unchecked, "volume").message


def test_benchmark_cost_is_labelled_with_its_source():
    r = compute(baseline=BASE, pilot=PILOT, stops=run(BASE.start, 10, 60) + run(PILOT.start, 10, 45))
    assert r.cost.basis == "benchmark" and r.cost.cost_per_hour == 36_000 == BENCHMARK.cost_per_hour
    assert r.cost.citation.startswith("Public benchmark") and r.cost.url and "siemens" in r.cost.url
    assert r.dollars_per_month == 90_000.0                       # 150 min x $600/min
    assert fig(r, "dollars").label.endswith("(public benchmark)")


def test_work_orders_stand_in_only_without_a_stop_log():
    o = []
    for i in range(10):
        t = datetime(2026, 10, 1 + i, 7, tzinfo=UTC)
        o.append(ImpactWorkOrder(id=f"b{i}", machine="M1", opened_at=t, closed_at=t + timedelta(hours=2),
                                 failure_code=None, downtime_minutes=60 if i % 2 else None))
        t = datetime(2026, 11, 1 + i, 7, tzinfo=UTC)
        o.append(ImpactWorkOrder(id=f"p{i}", machine="M1", opened_at=t, closed_at=t + timedelta(hours=1),
                                 failure_code=None, downtime_minutes=None))
    o.append(ImpactWorkOrder(id="pm", machine="M1", opened_at=datetime(2026, 11, 3, tzinfo=UTC), closed_at=None,
                             failure_code="X", downtime_minutes=500, type="preventive"))
    # Baseline: 5 x 60 (recorded downtime) + 5 x 120 (opened to closed) = 900 -> MTTR 90. Pilot 10 x 60 -> MTTR 60.
    r = compute(baseline=BASE, pilot=PILOT, work_orders=o)
    assert r.source == "work_orders"
    assert (r.mttr_before_minutes, r.mttr_after_minutes) == (90.0, 60.0)
    assert r.recovered_minutes_per_month == 300.0
    assert "failure work orders" in check(r, "min_sample").message
    assert len(stops_from_work_orders(o)) == 20                  # preventive order is not a stop
    with_log = compute(baseline=BASE, pilot=PILOT, work_orders=o,
                       stops=run(BASE.start, 10, 60) + run(PILOT.start, 10, 45))
    assert with_log.source == "stops" and with_log.mttr_before_minutes == 60.0


def test_no_data_says_so():
    r = compute(baseline=BASE, pilot=PILOT)
    assert r.source == "none" and r.status == "too_few_stops" and r.mttr_before_minutes is None


def test_bad_inputs():
    with pytest.raises(ImpactInputError):
        ImpactWindow(date(2026, 10, 2), date(2026, 10, 1))
    with pytest.raises(ImpactInputError):
        compute(baseline=BASE, pilot=ImpactWindow(date(2026, 10, 20), date(2026, 11, 20)))
    with pytest.raises(ImpactInputError):
        compute(baseline=BASE, pilot=PILOT, plant_cost_per_hour=0)


def test_pilot_windows_are_the_goal_doc_windows():
    b, p = pilot_windows(date(2026, 11, 1), date(2026, 12, 9))
    assert (b.start, b.end, b.days) == (date(2026, 10, 2), date(2026, 10, 31), 30)
    assert (p.start, p.end, p.days) == (date(2026, 11, 1), date(2026, 11, 30), 30)
    _, early = pilot_windows(date(2026, 11, 1), date(2026, 11, 10))
    assert early.end == date(2026, 11, 10) and early.days == 10


def test_round_half_away_from_zero():
    assert round_half(0.25) == 0.3 and round_half(-0.25) == -0.3 and round_half(2.5, 0) == 3.0
    assert round_half(-0.04) == 0.0 and str(round_half(-0.04)) == "0.0"


def test_every_figure_carries_its_formula_and_the_method():
    r = compute(baseline=BASE, pilot=PILOT, stops=run(BASE.start, 10, 60) + run(PILOT.start, 10, 45))
    assert all(f.formula for f in r.figures)
    assert r.method_doc == "docs/impact-method.md"
    assert Path(__file__).resolve().parents[3].joinpath(r.method_doc).is_file()
    assert {c.key for c in r.checks} == {"min_sample", "equal_windows", "run_hours", "volume", "missing_end"}


def test_golden_vectors_for_the_web_mirror():
    """apps/web/features/impact/logic.ts mirrors this module and checks the same file."""
    vectors = json.loads(VECTORS.read_text(encoding="utf-8"))
    assert vectors == impact.golden_vectors(), f"{VECTORS} is stale: regenerate with python -m rules.impact"
    statuses = {v["expected"]["status"] for v in vectors}
    assert statuses == {"ok", "too_few_stops"}
    assert {v["expected"]["source"] for v in vectors} == {"stops", "work_orders"}
