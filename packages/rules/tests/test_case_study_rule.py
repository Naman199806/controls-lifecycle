"""Case study metric rule (brief 136): only measured results with a data window and a source may be shown."""
from __future__ import annotations

import math
from datetime import date

import pytest

from rules.case_study import (
    CASE_STUDY_SOURCE, MIN_REPAIRS_EACH_SIDE, MIN_WINDOW_DAYS, CaseMetric, Window, check_metric, faults_solved,
    median, median_time_to_fix, name_leaks, numbers_in, oee_change, publish_blocker, pilot_result_metric,
    select_metrics, unbacked_numbers,
)

BEFORE = Window(start=date(2026, 10, 5), end=date(2027, 1, 3))
PILOT = Window(start=date(2027, 1, 4), end=date(2027, 2, 2))


def measured(**kw) -> CaseMetric:
    base = dict(key="faults_solved", label="Faults solved", value=12, unit="faults", basis="measured", window=PILOT,
                source="work_orders:line-1")
    return CaseMetric(**{**base, **kw})


# ---- the core rule ----------------------------------------------------------------------------------

def test_a_measured_metric_with_a_window_and_a_source_is_shown():
    assert check_metric(measured()) is None


def test_estimates_are_never_shown():
    assert "estimate" in check_metric(measured(basis="estimate"))


def test_a_metric_without_a_data_window_is_not_shown():
    assert "data window" in check_metric(measured(window=None))


def test_a_window_shorter_than_the_minimum_is_not_shown():
    short = Window(start=date(2027, 1, 4), end=date(2027, 1, 4 + MIN_WINDOW_DAYS - 2))
    assert "shorter" in check_metric(measured(window=short))


def test_a_window_that_ends_before_it_starts_is_refused():
    with pytest.raises(ValueError):
        Window(start=date(2027, 2, 1), end=date(2027, 1, 1))


def test_a_metric_without_a_source_is_not_shown():
    assert "source" in check_metric(measured(source=" "))


def test_non_finite_or_negative_values_are_not_shown():
    assert check_metric(measured(value=math.nan)) is not None
    assert check_metric(measured(value=-3)) is not None


def test_a_before_after_metric_needs_its_before_window_too():
    m = measured(key="median_time_to_fix", before=3.0, after=1.5, value=-1.5)
    assert "before" in check_metric(m)
    assert check_metric(m.model_copy(update={"before_window": BEFORE})) is None


def test_select_keeps_order_drops_duplicates_and_explains_every_exclusion():
    sel = select_metrics([measured(), measured(), measured(key="x", basis="estimate", label="Money saved")])
    assert [m.key for m in sel.shown] == ["faults_solved"]
    assert [(e.key, e.label) for e in sel.excluded] == [("faults_solved", "Faults solved"), ("x", "Money saved")]
    assert "already" in sel.excluded[0].reason and "estimate" in sel.excluded[1].reason
    assert sel.source == CASE_STUDY_SOURCE


# ---- the metrics the brief asks for ----------------------------------------------------------------

def test_median_is_the_middle_value():
    assert median([3, 1, 2]) == 2
    assert median([4, 1, 2, 3]) == 2.5
    with pytest.raises(ValueError):
        median([])


def test_median_time_to_fix_before_and_after():
    before = [4.0, 5.0, 6.0, 3.0, 8.0]
    after = [2.0, 1.0, 3.0, 2.5, 1.5]
    m = median_time_to_fix(before, after, before_window=BEFORE, after_window=PILOT, source="work_orders:line-1")
    assert isinstance(m, CaseMetric)
    assert (m.before, m.after, m.value, m.unit) == (5.0, 2.0, -3.0, "hours")
    assert m.basis == "measured" and check_metric(m) is None
    assert "5 repairs before" in m.note and "5 after" in m.note


def test_median_time_to_fix_needs_enough_repairs_each_side():
    few = [1.0] * (MIN_REPAIRS_EACH_SIDE - 1)
    out = median_time_to_fix(few, [1.0] * 10, before_window=BEFORE, after_window=PILOT, source="wo")
    assert not isinstance(out, CaseMetric)
    assert "fewer than" in out.reason


def test_faults_solved_counts_closed_corrective_orders():
    m = faults_solved(7, window=PILOT, source="work_orders:line-1")
    assert m.value == 7 and m.basis == "measured" and check_metric(m) is None


def test_pilot_results_confirmed_by_a_person_are_measured_but_avoided_stops_and_money_are_estimates():
    found = pilot_result_metric(kind="parts_found", value=14, unit="parts", summary="Found 14 discontinued parts",
                                window=PILOT, source="pilot_result:1", evidence=["device:a"])
    assert found.key == "discontinued_parts" and found.basis == "measured"
    repeat = pilot_result_metric(kind="repeat_fault_fixed", value=3, unit="faults", summary="Fixed 3 repeat stops",
                                 window=PILOT, source="pilot_result:2")
    assert repeat.key == "repeat_stops" and repeat.basis == "measured"
    avoided = pilot_result_metric(kind="stop_avoided", value=6, unit="hours", summary="Avoided a 6 hour stop",
                                  window=PILOT, source="pilot_result:3")
    assert avoided.basis == "estimate"
    money = pilot_result_metric(kind="downtime_reduced", value=9000, unit="usd", summary="Saved 9000",
                                window=PILOT, source="pilot_result:4")
    assert money.basis == "estimate"


def test_oee_change_from_a_project_result_with_its_window():
    impact = {"kpi": "oee", "label": "improved", "delta_points": 4.2,
              "before": {"start": "2026-12-01", "end": "2027-01-04", "value": 61.0},
              "after": {"start": "2027-01-04", "end": "2027-02-02", "value": 65.2}}
    m = oee_change(impact, source="project:p1")
    assert isinstance(m, CaseMetric)
    assert (m.before, m.after, m.value, m.unit) == (61.0, 65.2, 4.2, "points")
    assert m.window == Window(start=date(2027, 1, 4), end=date(2027, 2, 1))   # the after side's end is exclusive
    assert check_metric(m) is None


def test_oee_without_enough_data_is_not_a_metric():
    out = oee_change({"kpi": "oee", "label": "not_enough_data", "delta_points": None, "reason": "8 days",
                      "before": {"start": "2026-12-01", "end": "2027-01-04"},
                      "after": {"start": "2027-01-04", "end": "2027-01-12"}}, source="project:p1")
    assert not isinstance(out, CaseMetric) and "not enough data" in out.reason


# ---- words, names, publishing ----------------------------------------------------------------------

def test_every_number_in_the_words_must_come_from_a_shown_metric():
    ms = [measured(value=12), measured(key="median_time_to_fix", label="Median time to fix", value=-3, unit="hours",
                                       before=5, after=2, before_window=BEFORE)]
    assert numbers_in("12 faults, 5 to 2 hours") == ["12", "5", "2"]
    assert unbacked_numbers("12 faults solved; time to fix fell from 5 to 2 hours", ms) == []
    assert unbacked_numbers("cut downtime by 40%", ms) == ["40"]


def test_the_data_window_years_and_day_counts_may_be_written():
    assert unbacked_numbers("a 30 day pilot in 2027", [measured()]) == []


def test_plant_names_must_not_leak_into_an_anonymized_study():
    assert name_leaks("A packaging plant in the Southeast", ["Acme Foods Dayton"]) == []
    assert name_leaks("Acme Foods Dayton cut its time to fix", ["Acme Foods Dayton", "Line 3"]) == ["Acme Foods Dayton"]
    assert name_leaks("acme foods dayton's line", ["Acme Foods Dayton"]) == ["Acme Foods Dayton"]  # any case
    assert name_leaks("Packaging line L3", ["L3"]) == []                  # names under 3 letters are ignored
    assert name_leaks("Acmeville supplier", ["Acme"]) == []               # whole words only


def test_only_an_approved_non_demo_study_with_a_shown_metric_may_publish():
    ok = dict(status="approved", demo_data=False, metrics=1, approved=True)
    assert publish_blocker(**ok) is None
    assert "demo" in publish_blocker(**{**ok, "demo_data": True})
    assert "approved" in publish_blocker(**{**ok, "status": "sent_for_approval"})
    assert "measured" in publish_blocker(**{**ok, "metrics": 0})
    assert "approval" in publish_blocker(**{**ok, "approved": False})


# ---- from a pilot's raw facts ----------------------------------------------------------------------

from dataclasses import dataclass, field  # noqa: E402
from datetime import datetime, timedelta, timezone  # noqa: E402

from rules.case_study import before_window, metrics_from_facts, word_problems  # noqa: E402


@dataclass
class Order:
    id: str
    opened_at: datetime
    closed_at: datetime | None
    type: str = "corrective"


@dataclass
class Result:
    id: str
    kind: str
    value: float
    unit: str
    summary: str
    evidence_ids: list[str] = field(default_factory=list)


def _at(d: date, hours: float = 0) -> datetime:
    return datetime(d.year, d.month, d.day, 8, tzinfo=timezone.utc) + timedelta(hours=hours)


def test_before_window_uses_the_captured_baseline_else_the_90_days_before():
    assert before_window({"since": "2026-11-01", "until": "2026-12-31"}, date(2027, 1, 4)) == \
        Window(start=date(2026, 11, 1), end=date(2026, 12, 31))
    assert before_window({}, date(2027, 1, 4)) == Window(start=date(2026, 10, 6), end=date(2027, 1, 3))


def test_metrics_from_facts_selects_measured_and_explains_the_rest():
    before = [Order(f"b{i}", _at(date(2026, 11, 2 + i)), _at(date(2026, 11, 2 + i), 4 + i)) for i in range(5)]
    during = [Order(f"a{i}", _at(date(2027, 1, 10 + i)), _at(date(2027, 1, 10 + i), 1 + i)) for i in range(6)]
    noise = [Order("pm", _at(date(2027, 1, 9)), _at(date(2027, 1, 9), 9), type="preventive"),
             Order("open", _at(date(2027, 1, 9)), None)]
    results = [Result("r1", "parts_found", 14, "parts", "Found 14 discontinued parts", ["device:a"]),
               Result("r2", "stop_avoided", 6, "hours", "Avoided a 6 hour stop")]
    impact = {"kpi": "oee", "label": "improved", "delta_points": 3.5,
              "before": {"start": "2026-12-01", "end": "2027-01-04", "value": 60.0},
              "after": {"start": "2027-01-04", "end": "2027-02-03", "value": 63.5}}
    sel = metrics_from_facts(start=date(2027, 1, 4), end=date(2027, 2, 2), baseline={}, orders=before + during + noise,
                             results=results, projects=[("p1", impact)], line_ref="line:L1")
    shown = {m.key: m for m in sel.shown}
    assert list(shown) == ["faults_solved", "median_time_to_fix", "discontinued_parts", "oee_change"]
    assert shown["faults_solved"].value == 6
    assert (shown["median_time_to_fix"].before, shown["median_time_to_fix"].after) == (6.0, 3.5)
    assert shown["oee_change"].value == 3.5
    assert [e.key for e in sel.excluded] == ["result_stop_avoided"]


def test_word_problems_flag_unbacked_numbers_and_leaked_names():
    ms = [measured(value=12)]
    ok = word_problems(title="12 faults solved", summary="", anonymized=True,
                       anonymized_label="A packaging plant in the Southeast", metrics=ms, names=["Acme Foods"])
    assert ok == []
    bad = word_problems(title="Acme Foods solved 40 faults", summary="", anonymized=True,
                        anonymized_label="Acme Foods, Ohio", metrics=ms, names=["Acme Foods"])
    assert {p["field"] for p in bad} == {"title", "anonymized_label"} and len(bad) == 3
    named = word_problems(title="Acme Foods solved 12 faults", summary="", anonymized=False,
                          anonymized_label="x", metrics=ms, names=["Acme Foods"])
    assert named == []


def test_no_work_orders_is_not_zero_faults():
    sel = metrics_from_facts(start=date(2027, 1, 4), end=date(2027, 2, 2), baseline={}, orders=[], results=[],
                             projects=[], line_ref="line:L1")
    assert sel.shown == []
    assert [e.key for e in sel.excluded] == ["faults_solved", "median_time_to_fix"]
    assert all("no CMMS work orders" in e.reason for e in sel.excluded)
