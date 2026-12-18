"""Property tests (hypothesis) for every KPI formula: never negative, bounded where the definition says so,
stable under reordered input (brief 267)."""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import given, settings, strategies as st

from rules.kpi import Period, Stop, oee, pareto, reliability
from rules.kpi_library.catalog import DEFS
from rules.kpi_library.formulas import FORMULAS, SNAPSHOTS, WEAKEST, evaluate, rollup

UTC = timezone.utc

# part name -> (numerator part, denominator part) for the ratio KPIs that are bounded to 0..100 by definition
BOUNDED_PCT = {
    "availability": ("run_minutes", "planned_production_minutes"),
    "quality_rate": ("good_count", "total_count"),
    "schedule_attainment": ("good_count", "scheduled_count"),
    "pm_compliance": ("pm_on_time", "pm_due"),
    "planned_work_pct": ("planned_hours", "total_hours"),
    "first_pass_yield": ("first_pass_good", "units_started"),
    "scrap_pct": ("scrap_count", "total_count"),
    "data_trust": ("trusted", "rated"),
    "plc_changes_reviewed": ("reviewed", "changes"),
    "projects_on_time": ("on_time", "closed_with_due"),
    "gates_on_time": ("on_time", "gates_due"),
    "goals_on_track": ("goals_on_track", "goals"),
}
PART_NAMES = sorted({n for pair in BOUNDED_PCT.values() for n in pair} | {
    "ideal_minutes", "run_minutes", "labour_hours", "up_minutes", "failures", "repair_minutes",
    "backlog_hours", "weekly_crew_hours", "repeat_groups", "units_started", "open_count", "complaint_count",
    "failure_cost", "alarms", "operator_hours", "cpk", "ppk", "minutes", "savings", "weeks", "launches",
    "downtime_cost"})

amount = st.floats(min_value=0, max_value=1e9, allow_nan=False, allow_infinity=False)
parts_st = st.dictionaries(st.sampled_from(PART_NAMES), amount, max_size=len(PART_NAMES))


def test_every_catalog_formula_is_covered_by_the_properties():
    assert {k.key for k in DEFS if not k.custom} <= set(FORMULAS) | {"cpk", "ppk"}
    assert set(BOUNDED_PCT) <= set(FORMULAS)


@pytest.mark.parametrize("key", sorted(FORMULAS))
@given(parts=parts_st)
@settings(max_examples=60, deadline=None)
def test_formula_is_never_negative_and_never_raises(key, parts):
    v = evaluate(key, parts)
    assert v is None or (v >= 0 and v == v and v != float("inf"))


@pytest.mark.parametrize("key", sorted(FORMULAS))
@given(parts=parts_st, seed=st.integers(0, 10_000))
@settings(max_examples=40, deadline=None)
def test_formula_ignores_the_order_of_its_parts(key, parts, seed):
    items = list(parts.items())
    random.Random(seed).shuffle(items)
    assert evaluate(key, dict(items)) == evaluate(key, parts)


@pytest.mark.parametrize("key", sorted(BOUNDED_PCT))
@given(den=st.floats(min_value=0.001, max_value=1e9), frac=st.floats(min_value=0, max_value=1))
@settings(max_examples=60, deadline=None)
def test_percentage_kpis_stay_between_0_and_100(key, den, frac):
    num_name, den_name = BOUNDED_PCT[key]
    parts = {num_name: den * frac, den_name: den}
    if key == "availability":
        pass
    v = evaluate(key, parts)
    assert v is not None and -1e-9 <= v <= 100 + 1e-6


@pytest.mark.parametrize("key", sorted(FORMULAS))
@given(parts=st.lists(parts_st, max_size=6), seed=st.integers(0, 10_000))
@settings(max_examples=40, deadline=None)
def test_owner_rollup_is_stable_under_reordering(key, parts, seed):
    shuffled = list(parts)
    random.Random(seed).shuffle(shuffled)
    a, b = rollup(key, parts, "owners"), rollup(key, shuffled, "owners")
    if a is None or b is None:
        assert a is b
    else:
        assert a == pytest.approx(b, rel=1e-9, abs=1e-9)
    assert a is None or a >= 0


@pytest.mark.parametrize("key", sorted(BOUNDED_PCT))
@given(rows=st.lists(st.tuples(st.integers(0, 10_000), st.integers(0, 10_000)), min_size=1, max_size=8))
@settings(max_examples=40, deadline=None)
def test_rollup_of_bounded_percentages_stays_bounded(key, rows):
    n, d = BOUNDED_PCT[key]
    parts = [{n: min(a, b), d: max(a, b)} for a, b in rows]
    v = rollup(key, parts, "owners")
    assert v is None or 0 <= v <= 100 + 1e-6


@given(st.lists(amount, min_size=1, max_size=6))
def test_weakest_kpis_take_the_minimum(values):
    for key in WEAKEST:
        assert rollup(key, [{key: v} for v in values]) == min(values)


def test_snapshots_are_the_latest_over_time_and_the_sum_across_owners():
    for key in SNAPSHOTS:
        name = next(iter(n for n in PART_NAMES if evaluate(key, {n: 1.0}) == 1.0))
        assert rollup(key, [{name: 5.0}, {name: 2.0}], "time") == 2.0
        assert rollup(key, [{name: 5.0}, {name: 2.0}], "owners") == 7.0


# ---- OEE, pareto, reliability over generated shifts and stops -----------------------------------

DAY = datetime(2026, 11, 2, 6, tzinfo=UTC)


@st.composite
def shifts(draw):
    n = draw(st.integers(1, 4))
    out = []
    for i in range(n):
        start = DAY + timedelta(days=i)
        out.append(Period(line_id="L1", machine_id=None, shift="A", start=start, end=start + timedelta(hours=8),
                          good=draw(st.integers(0, 20_000)), scrap=draw(st.integers(0, 2_000)),
                          ideal_cycle_seconds=draw(st.floats(min_value=0.1, max_value=60)), ref=f"row {i}"))
    return out


@st.composite
def stops_for(draw, periods):
    out = []
    for _ in range(draw(st.integers(0, 8))):
        p = draw(st.sampled_from(periods))
        a = draw(st.integers(-30, 500))
        b = a + draw(st.integers(1, 300))
        out.append(Stop(line_id="L1", machine_id=draw(st.sampled_from([None, "M1", "M2"])),
                        start=p.start + timedelta(minutes=a), end=p.start + timedelta(minutes=b),
                        planned=draw(st.booleans()), reason_code=draw(st.sampled_from(["JAM", "CIP", None])),
                        reason_text=None, ref="x"))
    return out


@given(data=st.data())
@settings(max_examples=80, deadline=None)
def test_oee_is_bounded_and_ignores_input_order(data):
    periods = data.draw(shifts())
    stops = data.draw(stops_for(periods))
    r = oee(periods, stops)
    assert r.availability is None or 0 <= r.availability <= 1 + 1e-9
    assert r.quality is None or 0 <= r.quality <= 1
    assert r.performance is None or r.performance >= 0
    assert r.oee is None or r.oee >= 0
    i = r.inputs
    for v in (i.run_minutes, i.unplanned_downtime_minutes, i.planned_downtime_minutes, i.planned_production_minutes):
        assert v >= 0
    assert i.run_minutes <= i.planned_production_minutes + 1e-6
    p2, s2 = list(periods), list(stops)
    random.Random(data.draw(st.integers(0, 999))).shuffle(p2)
    random.Random(data.draw(st.integers(0, 999))).shuffle(s2)
    r2 = oee(p2, s2)
    assert r2.model_dump() == r.model_dump()


@given(data=st.data())
@settings(max_examples=60, deadline=None)
def test_mtbf_mttr_and_pareto_are_non_negative_and_order_stable(data):
    periods = data.draw(shifts())
    stops = data.draw(stops_for(periods))
    rel = reliability(stops, basis_minutes=480 * len(periods))
    for r in rel:
        assert r.failures >= 0 and r.downtime_minutes >= 0 and r.planned_minutes >= 0
        assert r.mtbf_minutes is None or r.mtbf_minutes >= 0
        assert r.mttr_minutes is None or r.mttr_minutes >= 0
    shuffled = list(stops)
    random.Random(data.draw(st.integers(0, 999))).shuffle(shuffled)
    assert [r.model_dump() for r in reliability(shuffled, basis_minutes=480 * len(periods))] == [
        r.model_dump() for r in rel]
    rows = pareto(stops, "reason")
    assert all(x.minutes >= 0 for x in rows)
    assert [x.model_dump() for x in pareto(shuffled, "reason")] == [x.model_dump() for x in rows]
