"""Brief 347: the gate and the wording facts around a what-if from a machine. Synthetic data only.
The numbers themselves are rules.line_sim's and are tested there."""
from __future__ import annotations

import pytest

from rules.line_sim import ActualKpis, Change, LineModel, LineSimInputError, Station, StopMode, compare
from rules.try_change import (
    MIN_PRODUCTION_DAYS, MIN_STOPS, Ask, assumed, changes_for, gain_verdict, judge, next_holder, readiness,
)

ACTUAL = ActualKpis(oee=0.62, availability=0.8, performance=0.85, quality=0.99, planned_production_minutes=4800,
                    good_count=50000, total_count=50500)
OWN = "data: this machine's production rows"


def mode(code="JAM", events=14, minutes=280.0):
    return StopMode(reason_code=code, label=f"{code} · sample", events_per_hour=0.2, mean_minutes=20, cv=0.5,
                    observed_events=events, observed_minutes=minutes)


def station(key, stops=(), source=OWN, scrap="data: this machine's production rows", cycle=3.0):
    return Station(key=key, name=key.title(), cycle_seconds=cycle, stops=list(stops),
                   sources={"cycle_seconds": source, "scrap_rate": scrap, "stops": "data: sample"})


def model(**kw):
    base = dict(stations=[station("filler", [mode(), mode("MAT", 4, 80)]), station("press", [mode("TRQ", 7)])],
                buffers=[0], ideal_cycle_seconds=3.0, actual=ACTUAL,
                missing=["Buffer sizes between stations (0 = no buffer until you enter them)"])
    base.update(kw)
    return LineModel(**base)


def codes(notes):
    return [n.code for n in notes]


def test_enough_data_names_the_biggest_stop_when_none_is_asked():
    found, missing = readiness(model(), Ask(kind="fewer_stops", station="filler"), production_days=14)
    assert missing == [] and found.reason_code == "JAM"


@pytest.mark.parametrize("reason", ["mat", "MAT · sample"])
def test_a_reason_is_found_by_code_or_label(reason):
    found, _ = readiness(model(), Ask(kind="fewer_stops", station="filler", reason=reason), production_days=14)
    assert found.reason_code == "MAT"


def test_too_few_stops_gives_what_is_missing():
    found, missing = readiness(model(), Ask(kind="shorter_stop", station="filler", reason="MAT"), production_days=14)
    assert codes(missing) == ["few_stops"]
    assert missing[0].params == {"have": 4, "need": MIN_STOPS, "reason": "MAT · sample"}


@pytest.mark.parametrize("changes,expected", [
    ({"actual": None}, "no_production_counts"),
    ({"stations": [station("filler"), station("press")]}, "no_stops"),
    ({"stations": [station("filler", [mode()]), station("press", source="default: no production data")]},
     "no_cycle_time"),
])
def test_each_gap_is_named(changes, expected):
    _, missing = readiness(model(**changes), Ask(kind="fewer_stops", station="filler"), production_days=14)
    assert expected in codes(missing)


def test_a_reason_the_machine_does_not_have_is_missing_not_an_error():
    found, missing = readiness(model(), Ask(kind="fewer_stops", station="press", reason="JAM"), production_days=14)
    assert found is None and codes(missing) == ["no_stops"]


def test_too_few_production_days():
    _, missing = readiness(model(), Ask(kind="fewer_stops", station="filler"), production_days=2)
    assert missing[0].code == "few_production_days"
    assert missing[0].params == {"have": 2, "need": MIN_PRODUCTION_DAYS}


def test_no_buffer_after_the_last_machine():
    _, missing = readiness(model(), Ask(kind="more_buffer", station="press", parts=100), production_days=14)
    assert codes(missing) == ["no_buffer_after"]


def test_a_machine_that_is_not_in_the_line_is_refused():
    with pytest.raises(LineSimInputError):
        readiness(model(), Ask(kind="fewer_stops", station="nope"), production_days=14)


def test_changes_are_the_engines_own():
    m = model()
    jam = m.stations[0].stops[0]
    assert changes_for(m, Ask(kind="fewer_stops", station="filler", percent=30), jam) == [
        Change(kind="reduce_stop", station="filler", reason_code="JAM", reduction=0.3, target="frequency")]
    assert changes_for(m, Ask(kind="shorter_stop", station="filler", percent=25), jam)[0].target == "duration"
    assert changes_for(model(buffers=[200]), Ask(kind="more_buffer", station="filler", parts=300), jam) == [
        Change(kind="buffer", buffer_index=0, capacity=500)]
    res = compare(m, changes_for(m, Ask(kind="fewer_stops", station="filler"), jam), horizon_minutes=600,
                  replications=3, seed=1)
    assert res.delta_oee_points.p50 >= 0


def test_assumed_values_are_listed():
    m = model(stations=[
        station("filler", [mode()], source="data: the line's production rows; ideal 3 s / performance 0.850",
                scrap="default: 0"),
        station("press", [mode()])], missing=["Buffer sizes …", "Planned production minutes per week (placeholder)"])
    got = {n.code: n.params for n in assumed(m, saved_version=None)}
    assert got["buffers_none"] == {}
    assert got["cycle_from_line"] == {"machines": "Filler"}
    assert got["cycle_from_performance"] == {"machines": "Filler"}
    assert got["scrap_zero"] == {"machines": "Filler"}
    assert "week_placeholder" in got and "draft_model" in got


def test_a_saved_model_says_whose_values_it_uses():
    got = {n.code: n.params for n in assumed(model(buffers=[400], missing=[]), saved_version=3)}
    assert got["saved_model"] == {"version": 3} and got["buffers_entered"] == {}
    assert "buffers_none" not in got and "draft_model" not in got
    assert "buffers_start_half_full" not in got
    assert "buffers_start_half_full" in codes(assumed(model(), saved_version=None, kind="more_buffer"))


@pytest.mark.parametrize("p10,p90,verdict", [(0.4, 2.0, "gain"), (-0.3, 1.0, "unclear"), (0.0, 0.01, "none"),
                                             (-2.0, -0.5, "loss")])
def test_gain_verdict(p10, p90, verdict):
    assert gain_verdict(p10, p90) == verdict


def test_next_holder_only_when_another_machine_clearly_limits():
    a, b = ("filler", "Filler", 1.0), ("press", "Press", 0.9)
    assert next_holder("filler", a) is None
    assert next_holder("filler", b) == ("press", "Press")
    assert next_holder("filler", ("press", "Press", 0.4)) is None


@pytest.mark.parametrize("impact,expected", [
    (None, "not_measured"),
    ({"label": "not_enough_data", "kpi": "oee", "delta_points": None}, "not_measured"),
    ({"label": "improved", "kpi": "availability", "delta_points": 2.0}, "other_kpi"),
    ({"label": "improved", "kpi": "oee", "delta_points": 2.0}, "inside"),
    ({"label": "no_change", "kpi": "oee", "delta_points": 0.1}, "below"),
    ({"label": "improved", "kpi": "oee", "delta_points": 5.0}, "above"),
])
def test_judge(impact, expected):
    assert judge(1.0, 3.0, impact) == expected
