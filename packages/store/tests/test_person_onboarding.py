"""Brief 228 rules: step order per department, skip and resume, change request instead of an edit, nudge limits and the
funnel counts. No database."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from store import org as store_org
from store import person_onboarding as ob
from store.errors import StoreInvalidInput

NOW = datetime(2026, 12, 16, 12, tzinfo=timezone.utc)
D = timedelta(days=1)


@pytest.mark.parametrize("department", store_org.DEPARTMENT_KEYS)
def test_every_department_has_one_action_and_the_same_step_order(department):
    assert department in ob.ACTIONS
    assert ob.steps_for(department) == ["sign_in", "patch", "action", "numbers"]
    assert ob.steps_for(department, goals_waiting=2) == ["sign_in", "patch", "action", "numbers", "goals"]


def test_no_proposed_goals_means_no_goals_step_and_no_department_means_no_action():
    assert "goals" not in ob.steps_for("quality", goals_waiting=0)
    assert ob.steps_for(None) == ["sign_in", "patch", "numbers"]
    assert max(len(ob.steps_for(d, goals_waiting=1)) for d in store_org.DEPARTMENT_KEYS) == 5


def test_only_reviews_and_data_fixes_can_be_self_declared():
    assert {k for k, a in ob.ACTIONS.items() if a.confirm} == {"plant_leadership", "controls"}
    assert {k for k, a in ob.ACTIONS.items() if a.phone} == {"production", "maintenance", "quality"}
    assert set(ob.EVIDENCE) == set(ob.ACTIONS) - {"plant_leadership"}


def statuses(flow):
    return [s["status"] for s in flow]


def test_skip_moves_on_and_resume_returns_to_the_first_open_step():
    steps = ob.steps_for("production", goals_waiting=1)
    assert statuses(ob.flow(steps, ["sign_in"], [])) == ["done", "current", "todo", "todo", "todo"]
    skipped = ob.flow(steps, ["sign_in"], ["patch", "action"])
    assert statuses(skipped) == ["done", "skipped", "skipped", "current", "todo"]
    assert ob.current_step(skipped) == "numbers"
    assert ob.current_step(ob.flow(steps, ["sign_in"], ["action"])) == "patch"      # un-skipped: back to it
    done = ob.flow(steps, ["sign_in", "patch", "action"], ["patch"])
    assert statuses(done)[1] == "done"                                              # done beats skipped


def test_two_nudges_at_most_two_days_apart():
    signed = NOW - 2 * D
    assert ob.nudge_due(signed, None, 0, None, NOW)
    assert not ob.nudge_due(NOW - D, None, 0, None, NOW)
    assert not ob.nudge_due(None, None, 0, None, NOW)
    assert not ob.nudge_due(signed, NOW - D, 0, None, NOW)                          # step 3 done
    assert not ob.nudge_due(NOW - 10 * D, None, 1, NOW - D, NOW)
    assert ob.nudge_due(NOW - 10 * D, None, 1, NOW - 2 * D, NOW)
    assert not ob.nudge_due(NOW - 100 * D, None, 2, NOW - 50 * D, NOW)


def test_funnel_counts_per_department_with_step_3_within_24_hours():
    person = lambda d, invited, signed, done: {"department_key": d, "invited_at": invited, "signed_in_at": signed,  # noqa: E731
                                               "step3_done_at": done}
    got = {r["department_key"]: r for r in ob.funnel_counts([
        person("quality", NOW, NOW, NOW + timedelta(hours=23)),
        person("quality", NOW, NOW, NOW + timedelta(hours=25)),
        person("quality", NOW, None, None),
        person("quality", None, None, None),
        person("production", None, NOW, NOW + timedelta(hours=24)),
        person(None, NOW, NOW, NOW),
    ])}
    assert len(got) == 8
    q = got["quality"]
    assert (q["invited"], q["signed_in"], q["step3"], q["step3_24h"]) == (3, 2, 2, 1)
    p = got["production"]
    assert (p["invited"], p["signed_in"], p["step3"], p["step3_24h"]) == (1, 1, 1, 1)
    assert not any(k in r for r in got.values() for k in ("person_id", "email"))    # counts, never people


def test_the_invite_says_who_and_why():
    assert ob.invite_reason("Maria", "Line lead", "Production", [("line", "Filler line 1")]) == \
        "Maria added you as line owner of Filler line 1"
    assert ob.invite_reason("Maria", "Quality engineer", "Quality", []) == "Maria added you as Quality engineer in Quality"
    assert ob.invite_reason("Maria", "Tech", None, [("area", "Hall B"), ("machine", "Filler")]) == \
        "Maria added you as owner of machine Filler"


def test_templates_cover_the_department_list():
    by = {t["key"]: t for t in ob.TEMPLATES}
    assert set(by) == {"shift_handover", "pm_by_usage", "hold_and_rework", "connection_checklist", "engineering_change",
                       "a3_kaizen", "launch_apqp_ppap"}
    launch = by["launch_apqp_ppap"]["sections"]
    assert len(launch[0]["items"]) == 5 and len(launch[1]["items"]) == 18
    for t in ob.TEMPLATES:
        assert ob.clean_sections(t["sections"]) == t["sections"]


def test_template_edits_are_bounded():
    for bad in ([], [{"title": "", "items": []}], [{"title": "x", "items": ["y" * 201]}]):
        with pytest.raises(StoreInvalidInput):
            ob.clean_sections(bad)


class _Result:
    def __init__(self, row):
        self.row, self.rowcount = row, 1

    def first(self):
        return self.row


class _Conn:
    """Records every statement; answers "yes, this person is in onboarding"."""

    def __init__(self):
        self.sql: list[str] = []

    def execute(self, statement, params=None):
        self.sql.append(str(statement))
        row = type("Row", (), {"_mapping": {"person_id": "p"}})()
        return _Result(row)


def test_a_wrong_patch_becomes_a_change_request_and_never_edits_the_org():
    from store.session import TenantSession

    conn = _Conn()
    ob.request_change(TenantSession(conn, uuid4(), uuid4()), kind="line", note="Not my line", target_label="Filler")
    writes = [q for q in conn.sql if q.split()[0] in ("insert", "update", "delete")]
    assert len(writes) == 1 and writes[0].startswith("insert into onboarding_change_request")
    assert not any(t in q for q in writes for t in ("org_ownership", "org_position"))
    with pytest.raises(StoreInvalidInput):
        ob.request_change(TenantSession(conn, uuid4(), uuid4()), kind="line", note="  ")
