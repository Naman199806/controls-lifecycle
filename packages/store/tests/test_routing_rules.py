"""Routing rules without a database (brief 200). The same rules run in the web demo (apps/web/features/action-routing)."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from store import routing as r
from store.errors import StoreInvalidInput

CONTROLS, QUALITY, MAINT = uuid4(), uuid4(), uuid4()
RAVI, DEV, LEAD = uuid4(), uuid4(), uuid4()
FILLER = uuid4()
LINE_OWNER = (uuid4(), "Priya Raman")


def cfg(unavailable=()):
    teams = [
        {"id": MAINT, "name": "Maintenance", "lead_id": None, "lead_name": None},
        {"id": CONTROLS, "name": "Controls", "lead_id": LEAD, "lead_name": "Lena Lead"},
        {"id": QUALITY, "name": "Quality", "lead_id": None, "lead_name": None},
    ]
    by = {"Maintenance": MAINT, "Controls": CONTROLS, "Quality": QUALITY}
    rules = [{"id": uuid4(), "label": lbl, "kinds": k, "fault_patterns": p, "team_id": by[t]} for lbl, k, p, t in r.DEFAULT_RULES if t in by]
    owners = [{"machine_id": FILLER, "team_id": CONTROLS, "shift_id": "night", "owner_id": RAVI, "owner_name": "Ravi Menon", "backup_id": DEV, "backup_name": "Dev Patel"},
              {"machine_id": FILLER, "team_id": CONTROLS, "shift_id": "day", "owner_id": DEV, "owner_name": "Dev Patel", "backup_id": None, "backup_name": None}]
    return {"teams": teams, "rules": rules, "owners": owners,
            "settings": {"escalation_minutes": 30, "channels": {}, "shifts": r.DEFAULT_SHIFTS, "unavailable": list(unavailable)}}


NIGHT = datetime(2026, 12, 14, 23, 0, tzinfo=timezone.utc)


def go(c, **kw):
    base = dict(kind="work_order", fault_code=None, machine_id=FILLER, machine_name="Filler", at=NIGHT)
    return r.route(c, **{**base, **kw})


def test_patterns_and_families():
    assert r.pattern_matches("F-4*", "f-401") and not r.pattern_matches("F-4*", "F-501")
    assert r.pattern_matches("COMMLOSS", "commloss") and not r.pattern_matches("", "x")
    c = cfg()
    assert go(c, fault_code="F-412")["team"]["name"] == "Controls"
    assert go(c, fault_code="MECH_JAM")["team"]["name"] == "Maintenance"
    assert go(c, fault_code="REJECT_RATE")["team"]["name"] == "Quality"
    assert go(c, kind="quality_hold")["team"]["name"] == "Quality"
    assert go(c, fault_code="ZZ-9", kind="follow_up")["reason"].endswith("no rule matched, sent to the default team")


def test_shift_crosses_midnight():
    s = r.DEFAULT_SHIFTS
    at = lambda h: datetime(2026, 12, 14, h, 0)
    assert [r.shift_at(s, at(h))["id"] for h in (23, 3, 6, 14)] == ["night", "night", "day", "evening"]


def test_owner_then_backup_then_lead_then_nobody_with_the_reason():
    res = go(cfg(), fault_code="F-412")
    assert (res["person"][0], res["role"]) == (RAVI, "owner")
    assert res["reason"] == "Controls · Ravi (owns Filler, night shift) · rule: servo fault F-4xx"
    res = go(cfg([RAVI]), fault_code="F-412")
    assert (res["person"][0], res["role"]) == (DEV, "backup")
    res = go(cfg([RAVI, DEV]), fault_code="F-412")
    assert (res["person"][0], res["role"]) == (LEAD, "lead") and "Lena (team lead)" in res["reason"]
    res = go(cfg([RAVI, DEV, LEAD]), fault_code="F-412")
    assert res["person"] is None and "nobody on duty yet" in res["reason"]
    assert go(cfg(), fault_code="F-412", at=datetime(2026, 12, 14, 9, tzinfo=timezone.utc))["person"][0] == DEV


def ticket(c, priority="high", level=0, accepted=False, status="todo", offered=NIGHT):
    res = go(c, fault_code="F-412")
    routing = {"team_id": res["team"]["id"], "origin": res["person"], "offered_at": offered.isoformat(),
               "accepted_at": NIGHT.isoformat() if accepted else None, "escalation_level": level}
    return {"routing": routing, "status": status, "priority": priority, "machine_id": FILLER}


def test_escalation_backup_then_lead_then_line_owner_one_step_per_window():
    c = cfg()
    t = ticket(c)
    assert r.next_escalation(c, t, LINE_OWNER, NIGHT + timedelta(minutes=29)) is None
    s1 = r.next_escalation(c, t, LINE_OWNER, NIGHT + timedelta(minutes=30))
    assert (s1["level"], s1["role"], s1["to"][0]) == (1, "backup", DEV)
    t["routing"]["escalation_level"] = 1
    assert r.next_escalation(c, t, LINE_OWNER, NIGHT + timedelta(minutes=45)) is None
    s2 = r.next_escalation(c, t, LINE_OWNER, NIGHT + timedelta(minutes=60))
    assert (s2["level"], s2["role"], s2["to"][0]) == (2, "lead", LEAD)
    t["routing"]["escalation_level"] = 2
    s3 = r.next_escalation(c, t, LINE_OWNER, NIGHT + timedelta(minutes=90))
    assert (s3["level"], s3["role"]) == (3, "line_owner")
    t["routing"]["escalation_level"] = 3
    assert r.next_escalation(c, t, LINE_OWNER, NIGHT + timedelta(hours=9)) is None


def test_escalation_never_for_accepted_closed_or_normal_priority_and_window_is_a_setting():
    c = cfg()
    late = NIGHT + timedelta(hours=2)
    assert r.next_escalation(c, ticket(c, accepted=True), LINE_OWNER, late) is None
    assert r.next_escalation(c, ticket(c, status="done"), LINE_OWNER, late) is None
    assert r.next_escalation(c, ticket(c, priority="normal"), LINE_OWNER, late) is None
    c["settings"]["escalation_minutes"] = 10
    assert r.next_escalation(c, ticket(c), LINE_OWNER, NIGHT + timedelta(minutes=10))["level"] == 1


def test_links_expire_revoke_and_are_hashed():
    now = datetime(2026, 12, 14, tzinfo=timezone.utc)
    link = {"expires_at": r.guest_expiry(now, 3), "revoked_at": None}
    assert r.link_state(link, now) == "ok"
    assert r.link_state(link, now + timedelta(days=3)) == "expired"
    assert r.link_state({**link, "revoked_at": now}, now) == "revoked"
    assert r.link_state(None, now) == "unknown"
    assert r.guest_expiry(now, 100) == now + timedelta(days=14) and r.guest_expiry(now, 0) == now + timedelta(days=1)
    t = r.new_token()
    assert t.startswith("rlk_") and len(r.hash_token(t)) == 64 and t not in r.hash_token(t)


def test_validation():
    with pytest.raises(StoreInvalidInput):
        r.check_rule("", ["rework"], [])
    with pytest.raises(StoreInvalidInput):
        r.check_rule("x", [], [])
    with pytest.raises(StoreInvalidInput):
        r.check_rule("x", ["poem"], [])
    r.check_rule("servo", [], ["F-4*"])
    assert r.check_shifts([{"id": "a", "label": "A", "start": "06:00", "end": "14:00"}])[0]["id"] == "a"
    for bad in ([], [{"id": "a", "label": "A", "start": "6:00", "end": "14:00"}],
                [{"id": "a", "label": "A", "start": "06:00", "end": "14:00"}, {"id": "a", "label": "B", "start": "14:00", "end": "22:00"}]):
        with pytest.raises(StoreInvalidInput):
            r.check_shifts(bad)
