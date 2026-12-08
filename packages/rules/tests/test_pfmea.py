"""rules.pfmea (brief 94): S / O / D, RPN, AIAG-VDA action priority, occurrence from real data, detection from
controls, proposed rows from incidents and approved 8D root causes, row checks. Synthetic data only."""
from __future__ import annotations

import pytest

from rules.pfmea import (
    COLUMNS, MIN_WINDOW_DAYS_FOR_OCCURRENCE, POLICY_VERSION, SOURCE, Control, FailureModeData, PfmeaInputError,
    PfmeaRow, RowAction, action_priority, check_row, detection_from_controls, occurrence_from_data, propose_rows,
    rpn, score_row, severity_from_incident, xlsx_rows,
)


# ---- action priority (AIAG-VDA 2019) ----------------------------------------------------------

@pytest.mark.parametrize("s,o,d,ap", [
    (10, 10, 10, "H"), (9, 1, 10, "L"), (9, 2, 7, "H"), (9, 3, 5, "M"), (9, 2, 3, "L"), (9, 4, 1, "M"),
    (9, 5, 2, "H"), (8, 8, 1, "H"), (8, 6, 1, "M"), (7, 4, 7, "H"), (7, 4, 5, "M"), (7, 5, 1, "M"),
    (8, 2, 8, "M"), (8, 3, 4, "L"), (6, 8, 7, "H"), (5, 8, 3, "M"), (4, 6, 6, "M"), (6, 7, 1, "L"),
    (5, 4, 8, "M"), (5, 5, 5, "L"), (4, 3, 10, "L"), (3, 9, 8, "M"), (2, 8, 4, "L"), (3, 7, 10, "L"),
    (1, 10, 10, "L"),
])
def test_action_priority_table(s, o, d, ap):
    assert action_priority(s, o, d) == ap


def test_ratings_out_of_range_are_refused():
    with pytest.raises(PfmeaInputError):
        action_priority(0, 5, 5)
    with pytest.raises(PfmeaInputError):
        rpn(5, 11, 5)


def test_rpn_is_the_product():
    assert rpn(7, 4, 5) == 140


# ---- occurrence from data ---------------------------------------------------------------------

@pytest.mark.parametrize("failures,days,rating", [
    (60, 365, 10), (30, 365, 9), (12, 365, 8), (6, 365, 7), (4, 365, 6), (2, 365, 5), (1, 365, 4),
    (1, 730, 3), (1, 1000, 2),
])
def test_occurrence_from_the_failure_rate(failures, days, rating):
    b = occurrence_from_data(failures, days)
    assert b.rating == rating and b.status == "ok"
    assert b.failures_per_year == pytest.approx(failures * 365 / days, rel=1e-3)


def test_occurrence_needs_a_long_enough_window():
    b = occurrence_from_data(3, MIN_WINDOW_DAYS_FOR_OCCURRENCE - 1)
    assert b.rating is None and b.status == "not_enough_data"


def test_no_failures_is_not_a_rating_of_one():
    b = occurrence_from_data(0, 365)
    assert b.rating is None and b.status == "not_enough_data"


# ---- detection from controls ------------------------------------------------------------------

def test_detection_is_the_best_control():
    got = detection_from_controls([Control(kind="visual_inspection", text="Operator looks"),
                                   Control(kind="automatic_stop", text="Vacuum switch stops the robot")])
    assert got.rating == 3 and got.control == "Vacuum switch stops the robot"


def test_detection_without_controls_is_unknown():
    got = detection_from_controls([])
    assert got.rating is None and got.status == "not_enough_data"
    assert detection_from_controls([Control(kind="none", text="Nothing")]).rating == 10


# ---- rows -------------------------------------------------------------------------------------

def row(**kw):
    d = dict(process_step="Palletize", function="Place cartons on the pallet", failure_mode="Carton dropped",
             effect="Damaged product, line stop", severity=7, cause="Worn vacuum cups", occurrence=5, detection=5,
             prevention_controls=[Control(kind="pm_task", text="Cup swap every 4 months")],
             detection_controls=[Control(kind="automatic_alarm", text="Vacuum low alarm")])
    d.update(kw)
    return PfmeaRow(**d)


def test_score_row():
    sc = score_row(row())
    assert (sc.rpn, sc.action_priority, sc.complete) == (175, "M", True)
    assert score_row(row(severity=None)).action_priority is None


def test_check_row_requires_the_core_fields():
    res = check_row(row(failure_mode="", severity=None))
    assert not res.ok and {i.field for i in res.issues} >= {"failure_mode", "severity"}


def test_high_priority_needs_an_action_or_a_justification():
    r = row(severity=9, occurrence=6, detection=7)
    res = check_row(r)
    assert not res.ok and any(i.code == "high_priority_without_action" for i in res.issues)
    ok = check_row(r.model_copy(update={"actions": [RowAction(text="Add vacuum switch interlock", owner="A. Lee",
                                                              due_on="2027-01-31")]}))
    assert ok.ok
    just = check_row(r.model_copy(update={"justification": "Customer accepted the risk (deviation 42)"}))
    assert just.ok


def test_action_needs_owner_and_due_date():
    res = check_row(row(actions=[RowAction(text="Fit a sensor")]))
    assert not res.ok and any(i.code == "action_without_owner" for i in res.issues)


def test_severity_from_incident_is_a_starting_point():
    assert [severity_from_incident(s) for s in (1, 2, 3, 4)] == [7, 6, 5, 4]
    with pytest.raises(PfmeaInputError):
        severity_from_incident(5)


def test_propose_rows_from_incidents_and_approved_8d():
    modes = [
        FailureModeData(machine_name="Palletizing robot", process_step="Palletize", fault_code="E-101",
                        title="Gripper drops cartons", failures=6, window_days=365, worst_incident_severity=2,
                        root_cause="Worn vacuum cups", root_cause_category="material",
                        permanent_fixes=["Cup swap on a 4-month PM"], incident_ids=["i1", "i2"], report_ids=["r1"],
                        detection_controls=[Control(kind="automatic_alarm", text="Vacuum low alarm")]),
        FailureModeData(machine_name="Wrapper", process_step="Wrap", fault_code="W-7", title="Film break",
                        failures=1, window_days=60, worst_incident_severity=4, incident_ids=["i9"]),
    ]
    rows = propose_rows(modes)
    a, b = rows
    assert a.row.failure_mode == "Gripper drops cartons (E-101)" and a.row.cause == "Worn vacuum cups"
    assert a.row.occurrence == 7 and a.row.detection == 5 and a.row.severity == 6
    assert a.row.prevention_controls[0].text == "Cup swap on a 4-month PM"
    assert a.basis.occurrence.status == "ok" and a.basis.severity_note
    assert a.incident_ids == ["i1", "i2"] and a.report_ids == ["r1"]
    assert a.score.action_priority == action_priority(6, 7, 5)
    # too short a window: occurrence left for the engineer, cause unknown until an 8D says it
    assert b.row.occurrence is None and b.basis.occurrence.status == "not_enough_data"
    assert b.row.cause == "" and b.row.detection is None
    assert a.policy_version == POLICY_VERSION and SOURCE


def test_xlsx_rows_follow_the_standard_layout():
    out = xlsx_rows([row()])
    assert out[0] == list(COLUMNS)
    assert out[1][COLUMNS.index("Failure mode")] == "Carton dropped"
    assert out[1][COLUMNS.index("AP")] == "M" and out[1][COLUMNS.index("RPN")] == 175
