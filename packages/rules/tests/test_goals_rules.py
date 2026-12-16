"""Brief 225: cascade sums, status projection (fixed rules, no model)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

import pytest

from rules import goals as g

D = date


@dataclass
class G:
    id: str
    kpi_key: Optional[str]
    target: float
    baseline: float
    direction: str
    unit: str = ""


def test_status_on_track_when_the_trend_reaches_the_target_by_the_date():
    pts = [(D(2027, 1, 4), 100.0), (D(2027, 1, 11), 96.0), (D(2027, 1, 18), 92.0)]
    r = g.project_status(baseline=100, target=60, due=D(2027, 3, 29), today=D(2027, 1, 18), points=pts)
    assert r.status == "on_track" and r.has_data
    assert r.projected == pytest.approx(52.0)


def test_status_at_risk_then_off_track_as_the_projection_falls_short():
    due, today = D(2027, 3, 29), D(2027, 1, 18)
    risk = [(D(2027, 1, 4), 100.0), (D(2027, 1, 18), 94.0)]   # projects to 64: 90% of the way
    off = [(D(2027, 1, 4), 100.0), (D(2027, 1, 18), 99.0)]    # projects to 94: 15% of the way
    assert g.project_status(100, 60, due, today, risk).status == "at_risk"
    assert g.project_status(100, 60, due, today, off).status == "off_track"


def test_up_goals_and_past_due_use_the_latest_value():
    pts = [(D(2027, 1, 4), 60.0), (D(2027, 1, 11), 71.0)]
    assert g.project_status(60, 70, D(2027, 1, 12), D(2027, 2, 1), pts).status == "on_track"
    assert g.project_status(60, 80, D(2027, 1, 12), D(2027, 2, 1), pts).status == "off_track"


def test_no_data_is_said_not_invented():
    r = g.project_status(100, 60, D(2027, 3, 1), D(2027, 1, 1), [])
    assert not r.has_data and r.projected is None and r.status == "at_risk"
    assert g.project_status(100, 60, D(2027, 3, 1), D(2027, 4, 1), []).status == "off_track"


def test_one_point_is_a_flat_trend():
    r = g.project_status(100, 60, D(2027, 3, 1), D(2027, 1, 1), [(D(2027, 1, 1), 55.0)])
    assert r.status == "on_track" and r.projected == 55.0


def test_milestone_status_follows_done_share_against_time():
    start, due = D(2027, 1, 1), D(2027, 4, 11)  # 100 days
    today = D(2027, 2, 20)                       # half way
    assert g.milestone_status(0.5, start, due, today).status == "on_track"
    assert g.milestone_status(0.3, start, due, today).status == "at_risk"
    assert g.milestone_status(0.1, start, due, today).status == "off_track"
    assert g.milestone_status(1.0, start, due, D(2027, 6, 1)).status == "on_track"
    assert g.milestone_status(0.9, start, due, D(2027, 6, 1)).status == "off_track"


def test_additive_kpis_must_add_up():
    parent = G("p", "downtime_minutes", 900, 1000, "down", "min")
    ok = g.cascade_check(parent, [G("a", "downtime_minutes", 400, 450, "down"),
                                  G("b", "downtime_minutes", 500, 550, "down")])
    assert ok.rule == "sum" and ok.ok and ok.total == 900 and ok.gap == 0
    short = g.cascade_check(parent, [G("a", "downtime_minutes", 500, 550, "down"),
                                     G("b", "downtime_minutes", 500, 550, "down")])
    assert not short.ok and short.total == 1000 and short.gap == 100


def test_additive_up_and_other_kpis_are_left_out_of_the_sum():
    parent = G("p", "verified_savings", 100_000, 0, "up", "$")
    r = g.cascade_check(parent, [G("a", "verified_savings", 60_000, 0, "up"), G("b", "oee", 80, 70, "up", "%"),
                                 G("c", "verified_savings", 30_000, 0, "up")])
    assert r.total == 90_000 and r.gap == 10_000 and not r.ok
    assert r.supporting == ["b"]


def test_rate_kpis_support_the_parent_instead_of_summing():
    parent = G("p", "oee", 75, 68, "up", "%")
    ok = g.cascade_check(parent, [G("a", "oee", 78, 70, "up", "%"), G("b", "oee", 72, 66, "up", "%")])
    assert ok.rule == "support" and ok.ok and ok.below_parent == ["b"] and ok.total is None
    bad = g.cascade_check(parent, [G("a", "oee", 60, 70, "up", "%")])
    assert not bad.ok and bad.wrong_way == ["a"]


def test_mtbf_in_hours_is_not_summed():
    assert not g.is_additive("mtbf", "h")
    assert g.is_additive("downtime_minutes", "min")
    assert g.is_additive("cost_of_downtime", "$")


def test_direction_from_baseline_and_target():
    assert g.direction_of(10, 5) == "down"
    assert g.direction_of(5, 10) == "up"
