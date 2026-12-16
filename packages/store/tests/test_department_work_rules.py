"""Department front doors (brief 227): routing per kind, SLA timers, escalation, idea outcomes, cause-link minutes.
Pure rules only; the database flow is tests/e2e/test_department_work.py."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from store import department_work as D
from store import tickets
from store.department_work_fake import FakeDepartmentWork
from store.errors import StoreInvalidInput, StoreNotFound

T0 = datetime(2026, 3, 2, 8, 0, tzinfo=timezone.utc)
H = timedelta(hours=1)

ROUTES = {
    "eng_change": ("process_engineering", "Engineering", 120), "standard_work": ("process_engineering", "Engineering", 240),
    "cycle_time_study": ("process_engineering", "Engineering", 336),
    "ci_idea": ("continuous_improvement", "Continuous improvement", 168),
    "kaizen": ("continuous_improvement", "Continuous improvement", 336), "a3": ("continuous_improvement", "Continuous improvement", 336),
    "npi_issue": ("npi", "NPI", 48), "ppap_item": ("npi", "NPI", 240), "gate_review": ("npi", "NPI", 168),
    "escalation": ("plant_leadership", "Plant leadership", 24),
}


def test_every_kind_routes_to_its_department_team_and_sla():
    assert set(D.KINDS) == set(ROUTES)
    for key, (dept, team, hours) in ROUTES.items():
        k = D.KINDS[key]
        assert (k.department_key, k.team, k.sla_hours) == (dept, team, hours)
        assert k.ticket_kind in tickets.KINDS
        assert dept in D.DEPARTMENTS


def test_existing_ticket_kinds_are_labelled_with_a_department_and_none_added():
    assert set(D.EXISTING_KIND_DEPARTMENT) == set(tickets.KINDS)
    assert {D.EXISTING_KIND_DEPARTMENT[k] for k in ("work_order", "quality_hold", "controls_check", "follow_up")} == {
        "maintenance", "quality", "controls", "production"}


def test_forms_are_short_and_checked():
    ok = D.clean_form("eng_change", {"what": " new guide ", "why": "jams", "affected": "Capper, SOP-4"})
    assert ok["what"] == "new guide"
    assert D.title_for("eng_change", ok) == "Engineering change request: new guide"
    assert D.title_for("ci_idea", D.clean_form("ci_idea", {"category": "safety"})) == "Improvement idea: Safety idea"
    for kind, form in (("eng_change", {"what": "x", "why": "y"}), ("ci_idea", {"category": "fun"}),
                       ("ppap_item", {"element": "PSW", "due_on": "soon", "status": "submitted"}),
                       ("kaizen", {"area": "a", "goal": "b", "extra": "c"}), ("nope", {})):
        with pytest.raises(StoreInvalidInput):
            D.clean_form(kind, form)


def test_sla_timer_and_ppap_due_date():
    assert D.sla_due("npi_issue", T0, {}) == T0 + 48 * H
    assert D.sla_due("ppap_item", T0, {"due_on": "2026-03-10"}) == D.end_of_day(date(2026, 3, 10))
    assert D.sla_due("ppap_item", T0, {"due_on": "2026-01-01"}) == T0 + H
    assert D.existing_due("work_order", T0, None) == T0 + 72 * H
    assert D.existing_due("work_order", T0, date(2026, 3, 4)) == D.end_of_day(date(2026, 3, 4))


def test_escalation_needs_two_breaches():
    due = T0 + 48 * H
    assert D.breach_count(T0, due, due) == 0
    assert D.breach_count(T0, due, due + H) == 1
    assert D.breach_count(T0, due, T0 + 96 * H) == 1
    assert D.breach_count(T0, due, T0 + 97 * H) == 2
    assert not D.needs_escalation(T0, due, T0 + 96 * H)
    assert D.needs_escalation(T0, due, T0 + 97 * H)


def test_cause_minutes_are_the_tagged_parts_minutes():
    base = {"started_at": T0, "ended_at": T0 + timedelta(minutes=30), "split_at": None, "segment": 0, "planned": False}
    split = {**base, "split_at": T0 + timedelta(minutes=10)}
    got = D.cause_totals([
        {**base, "department_key": "quality"},
        {**split, "department_key": "controls"},
        {**split, "segment": 1, "department_key": "process_engineering"},
        {**base, "planned": True, "department_key": "quality"},
        {**base, "department_key": None},
        {**base, "segment": 1, "department_key": "quality"},
    ])
    assert got == {"quality": 30.0, "controls": 10.0, "process_engineering": 20.0}


def test_idea_gets_only_verified_results():
    dt = {"status": "ok", "recovered_minutes_per_month": 120.0, "dollars_per_month": 900.0, "cost": {"basis": "plant"}}
    assert D.verified_outcome("done", {"downtime": dt}) == {"state": "verified", "minutes_per_month": 120.0, "savings_per_month": 900.0}
    assert D.verified_outcome("done", {"downtime": {**dt, "cost": {"basis": "benchmark"}}})["savings_per_month"] is None
    for status, result in (("in_progress", {"downtime": dt}), ("done", None), ("done", {"downtime": {**dt, "status": "too_few_stops"}})):
        assert D.verified_outcome(status, result)["state"] == "no_data"


def test_fake_work_counts_follow_the_same_rules():
    item = {"department_key": "npi", "plant_id": "p1", "kind_key": "npi_issue", "created_at": T0, "due_at": T0 + 48 * H, "closed_at": None}
    fake = FakeDepartmentWork([item, {**item, "closed_at": T0 + H}, {**item, "plant_id": "p2"}], {("npi", "p1"): 5.0})
    got = fake.work_counts("npi", "p1", T0, now=T0 + 50 * H)
    assert got == {"department_key": "npi", "opened": 2, "closed": 1, "open": 1, "breached": 1, "by_kind": {"npi_issue": 2}, "cause_minutes": 5.0}
    with pytest.raises(StoreNotFound):
        fake.work_counts("hr", "p1", T0)
