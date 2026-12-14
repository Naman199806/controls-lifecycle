"""Line book rules without a database (brief 202): General vs Controlled, the approval matrix, all-teams-required,
effective-date publishing, content validation and diffs."""
from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

import pytest

from store import line_book_rules as R
from store.errors import StoreInvalidInput, StoreInvalidTransition

CONTROLS, PROD, QUALITY, EHS, MAINT, ENG = (str(uuid4()) for _ in range(6))
TEAMS = [{"id": CONTROLS, "name": "Controls"}, {"id": PROD, "name": "Production"}, {"id": QUALITY, "name": "Quality"},
         {"id": EHS, "name": "EHS"}, {"id": MAINT, "name": "Maintenance"}, {"id": ENG, "name": "Engineering"}]


def rule(key, overrides=None):
    return R.resolve_type(key, overrides or {}, TEAMS)


# ---- general vs controlled, decided by section TYPE -----------------------------------------------------------------

def test_defaults_general_and_controlled():
    for k in ("contacts", "notes", "how_to", "photos", "lessons", "links", "faq", "announcements"):
        assert rule(k).controlled is False, k
    for k in ("settings", "recipe", "safety", "quality_spec", "sop_steps", "plc_version", "substitution", "bom"):
        assert rule(k).controlled is True, k


def test_default_matrix_resolves_team_names_to_ids():
    assert set(rule("settings").team_ids) == {CONTROLS, PROD, QUALITY}
    assert set(rule("safety").team_ids) == {EHS, PROD}
    assert set(rule("quality_spec").team_ids) == {QUALITY, ENG}
    assert set(rule("recipe").team_ids) == {PROD, QUALITY}
    assert set(rule("bom").team_ids) == {MAINT, ENG} and set(rule("substitution").team_ids) == {MAINT, ENG}


def test_a_plant_override_changes_the_matrix_and_a_deleted_team_drops_out():
    gone = str(uuid4())
    r = rule("settings", {"settings": {"team_ids": [CONTROLS, gone], "ack": False}})
    assert r.team_ids == (CONTROLS,) and r.ack is False
    assert rule("notes", {"notes": {"controlled": True}}).controlled is True


def test_missing_default_team_is_simply_not_required():
    teams = [t for t in TEAMS if t["name"] != "EHS"]
    assert R.resolve_type("safety", {}, teams).team_ids == (PROD,)


def test_unknown_type():
    with pytest.raises(StoreInvalidInput) as e:
        rule("nonsense")
    assert e.value.details["book_code"] == R.TYPE_UNKNOWN


def test_controlled_to_general_needs_approval_but_general_to_controlled_does_not():
    with pytest.raises(StoreInvalidTransition) as e:
        R.check_matrix_edit(False, True, None)
    assert e.value.details["book_code"] == R.NEEDS_APPROVAL
    R.check_matrix_edit(True, False, [CONTROLS])           # making it stricter is immediate
    R.check_matrix_edit(False, False, None)                # General stays General
    R.check_matrix_edit(None, True, [CONTROLS, PROD])      # changing teams alone is fine
    with pytest.raises(StoreInvalidInput):
        R.check_matrix_edit(None, True, [CONTROLS, CONTROLS])


def test_required_teams_are_named():
    got = R.required_teams(rule("settings"), TEAMS)
    assert {t["name"] for t in got} == {"Controls", "Production", "Quality"}


# ---- all required teams must approve --------------------------------------------------------------------------------

REQ = [{"team_id": CONTROLS, "name": "Controls"}, {"team_id": PROD, "name": "Production"}, {"team_id": QUALITY, "name": "Quality"}]


def d(team, decision, comment=None):
    return {"team_id": team, "decision": decision, "comment": comment, "by_name": "x", "created_at": None}


def test_all_three_teams_must_approve():
    assert R.evaluate(REQ, []).state == "pending"
    assert R.evaluate(REQ, [d(CONTROLS, "approve"), d(PROD, "approve")]).pending == ["Quality"]
    assert R.evaluate(REQ, [d(CONTROLS, "approve"), d(PROD, "approve")]).state == "pending"
    assert R.evaluate(REQ, [d(CONTROLS, "approve"), d(PROD, "approve"), d(QUALITY, "approve")]).state == "approved"


def test_any_team_can_reject_or_ask_for_changes():
    assert R.evaluate(REQ, [d(CONTROLS, "approve"), d(QUALITY, "reject", "limits wrong")]).state == "rejected"
    assert R.evaluate(REQ, [d(CONTROLS, "approve"), d(QUALITY, "changes", "add a unit")]).state == "changes"
    assert R.evaluate(REQ, [d(CONTROLS, "changes", "a"), d(PROD, "reject", "b")]).state == "rejected"   # reject wins


def test_a_teams_latest_answer_counts():
    ev = R.evaluate(REQ, [d(QUALITY, "reject", "no"), d(QUALITY, "approve"), d(CONTROLS, "approve"), d(PROD, "approve")])
    assert ev.state == "approved"


def test_no_required_team_is_unrouted_never_approved():
    assert R.evaluate([], [d(CONTROLS, "approve")]).state == "unrouted"


def test_decider_rules():
    me, other = str(uuid4()), str(uuid4())
    ok = dict(user_id=me, requester_id=other, is_lead_or_member=True, team_has_people=True, is_admin=False)
    assert R.can_decide(**ok) is None
    assert "another person" in R.can_decide(**{**ok, "requester_id": me})            # never your own change
    assert R.can_decide(**{**ok, "is_lead_or_member": False}) is not None            # not on the team
    assert R.can_decide(**{**ok, "is_lead_or_member": False, "is_admin": True}) is not None      # admin cannot override a staffed team
    assert R.can_decide(**{**ok, "is_lead_or_member": False, "is_admin": True, "team_has_people": False}) is None   # empty team


# ---- effective date and reminders -----------------------------------------------------------------------------------

def test_publish_on_the_effective_date():
    today = date(2026, 12, 14)
    assert R.publish_state(None, today) == "publish"
    assert R.publish_state(date(2026, 12, 14), today) == "publish"
    assert R.publish_state(date(2026, 12, 20), today) == "wait"
    assert R.publish_state(date(2026, 12, 1), today) == "publish"


def test_reminder_and_escalation_windows():
    t0 = datetime(2026, 12, 14, 8, tzinfo=timezone.utc)
    assert R.reminders_due(t0, t0 + timedelta(hours=3)) == "none"
    assert R.reminders_due(t0, t0 + timedelta(hours=25)) == "remind"
    assert R.reminders_due(t0, t0 + timedelta(hours=80)) == "escalate"
    assert R.reminders_due(None, t0) == "none"


# ---- content --------------------------------------------------------------------------------------------------------

def table(*rows):
    return {"columns": [{"key": "name", "label": "Setpoint", "unit": ""}, {"key": "value", "label": "Value", "unit": "ml"},
                        {"key": "min", "label": "Min", "unit": "ml"}, {"key": "max", "label": "Max", "unit": "ml"}],
            "rows": [{"id": rid, "cells": dict(zip(("name", "value", "min", "max"), vals))} for rid, *vals in rows]}


def test_validate_table_adds_ids_and_trims():
    got = R.validate_content("table", {"columns": [{"key": "a", "label": " A "}], "rows": [{"cells": {"a": " 5 "}}]})
    assert got["columns"][0]["label"] == "A" and got["rows"][0]["cells"] == {"a": "5"} and got["rows"][0]["id"]


@pytest.mark.parametrize("kind,bad", [
    ("rich_text", {"text": "x" * (R.MAX_TEXT + 1)}),
    ("rich_text", "not an object"),
    ("table", {"columns": [], "rows": []}),
    ("table", {"columns": [{"key": "a"}, {"key": "a"}], "rows": []}),
    ("table", {"columns": [{"key": "id"}], "rows": []}),
    ("table", {"columns": [{"key": "a"}], "rows": [{"id": "1"}, {"id": "1"}]}),
    ("checklist", {"items": [{"text": ""}]}),
    ("links", {"items": [{"label": "x", "kind": "carrier-pigeon"}]}),
    ("contacts", {"people": [{"role": "no name"}]}),
    ("gallery", {"items": [{"name": "a"}] * 1 + [{"name": "b", "id": "1"}, {"name": "c", "id": "1"}]}),
])
def test_invalid_content_is_refused(kind, bad):
    with pytest.raises(StoreInvalidInput) as e:
        R.validate_content(kind, bad)
    assert e.value.details["book_code"] == R.CONTENT_INVALID


def test_every_kind_roundtrips_and_has_text():
    assert R.validate_content("checklist", {"items": [{"text": "Lock out the filler", "done": True}]})["items"][0]["done"] is True
    c = R.validate_content("contacts", {"people": [{"name": "Dev Patel", "role": "Controls", "shift": "night", "phone": "555"}]})
    assert "Dev Patel" in R.content_text("contacts", c)
    assert R.is_blank("rich_text", {"text": "  "}) and not R.is_blank("rich_text", {"text": "a"})
    for kind in R.CONTENT_KINDS:
        assert R.is_blank(kind, R.empty_content(kind))


# ---- diff -----------------------------------------------------------------------------------------------------------

def test_table_diff_marks_changed_cells_added_and_removed_rows():
    old = table(("r1", "Fill volume", "500", "490", "510"), ("r2", "Cap torque", "12", "10", "14"), ("r3", "Belt", "1", "0", "2"))
    new = table(("r1", "Fill volume", "505", "490", "510"), ("r2", "Cap torque", "12", "10", "14"), ("r4", "Purge", "3", "1", "5"))
    d = R.diff_content("table", old, new)
    rows = {r["id"]: r for r in d["rows"]}
    assert d["changed"] and rows["r1"]["status"] == "changed" and rows["r2"]["status"] == "same"
    assert rows["r1"]["cells"]["value"] == {"old": "500", "new": "505", "changed": True}
    assert rows["r1"]["cells"]["min"]["changed"] is False
    assert rows["r4"]["status"] == "added" and rows["r3"]["status"] == "removed"
    assert d["summary"] == "1 cell changed, 1 row added, 1 row removed"


def test_identical_content_has_no_diff():
    t = table(("r1", "Fill volume", "500", "490", "510"))
    assert R.diff_content("table", t, t)["changed"] is False
    assert R.diff_content("rich_text", {"text": "a\nb"}, {"text": "a\nb"})["summary"] == "No change"


def test_text_diff_by_line():
    d = R.diff_content("rich_text", {"text": "Wear gloves\nCheck guard\nLock out"}, {"text": "Wear gloves\nCheck both guards\nLock out"})
    ops = [(x["op"], x["text"]) for x in d["lines"]]
    assert ("del", "Check guard") in ops and ("add", "Check both guards") in ops and ("same", "Wear gloves") in ops


def test_list_diff_uses_ids():
    old = {"items": [{"id": "a", "text": "Lock out", "done": False}, {"id": "b", "text": "Verify zero", "done": False}]}
    new = {"items": [{"id": "a", "text": "Lock out", "done": False}, {"id": "b", "text": "Verify zero energy", "done": False},
                     {"id": "c", "text": "Tag it", "done": False}]}
    d = R.diff_content("checklist", old, new)
    st = {r["id"]: r["status"] for r in d["rows"]}
    assert st == {"a": "same", "b": "changed", "c": "added"}


def test_diff_from_nothing_is_all_added():
    d = R.diff_content("table", None, table(("r1", "Fill volume", "500", "490", "510")))
    assert d["rows"][0]["status"] == "added"


def test_snippet_finds_the_word():
    assert "torque" in R.snippet("x" * 200 + " cap torque 12 Nm " + "y" * 200, "torque")
