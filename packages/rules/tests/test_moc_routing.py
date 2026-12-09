"""rules.moc_routing (brief 125): who must approve a management-of-change request. Deterministic, synthetic data."""
from __future__ import annotations

from datetime import date

import pytest

from rules import moc_routing as mr
from rules import review_routing as rr

TODAY = date(2026, 12, 8)
OWNER, BACKUP, SAFETY, ENG, REQ = "u-owner", "u-backup", "u-safety", "u-eng", "u-req"
AWAY = (date(2026, 12, 1), date(2026, 12, 31))


def st(user, role, *, away=None, safety=False):
    a_from, a_until = away or (None, None)
    return rr.Steward(user_id=user, role=role, display_name=user.replace("u-", "").title(), away_from=a_from,
                      away_until=a_until, safety_reviewer=safety)


def eng(user=ENG, away=None):
    a_from, a_until = away or (None, None)
    return mr.Engineer(user_id=user, display_name=user.replace("u-", "").title(), away_from=a_from, away_until=a_until)


def route(kind="mechanical", stewards=None, engineers=(), **kw):
    stewards = stewards if stewards is not None else [st(OWNER, "owner"), st(BACKUP, "backup")]
    kw.setdefault("title", "Change the guide rail width")
    kw.setdefault("reason", "New bottle format")
    return mr.route_moc(stewards, requester_id=kw.pop("requester_id", REQ), kind=kind, controls_engineers=engineers,
                        today=TODAY, **kw)


def slots(r):
    return {s.key: s for s in r.slots}


def test_plain_change_needs_the_line_owner_only():
    r = route("procedure")
    assert r.state == "routed" and not r.safety and list(slots(r)) == ["line_owner"]
    assert slots(r)["line_owner"].candidates == [OWNER] and r.rules == ["MOC-ROUTE-1"]
    assert "ISO 9001:2015 8.5.6" in r.source and "IATF 16949:2016 8.5.6.1" in r.source


def test_plc_change_needs_owner_and_a_controls_engineer():
    r = route("plc", engineers=[eng()])
    assert r.state == "routed" and list(slots(r)) == ["line_owner", "controls_engineer"]
    assert slots(r)["controls_engineer"].candidates == [ENG] and "MOC-PLC-1" in r.rules


def test_plc_change_without_a_controls_engineer_waits():
    r = route("plc", engineers=[])
    assert r.state == "unrouted" and any("controls engineer" in x.lower() for x in r.reasons)


def test_requester_never_approves_their_own_change():
    r = route("plc", engineers=[eng(REQ), eng()])
    assert slots(r)["controls_engineer"].candidates == [ENG]
    r = route("plc", engineers=[eng(REQ)])
    assert r.state == "unrouted"
    r = route(stewards=[st(OWNER, "owner"), st(BACKUP, "backup")], requester_id=OWNER)
    assert slots(r)["line_owner"].candidates == [BACKUP]      # the owner asked: a backup approves instead


@pytest.mark.parametrize("kw", [{"safety": True}, {"title": "Bypass the light curtain for setup"},
                                {"risk_notes": "Guard door interlock moved"}, {"reason": "Reset the safety relay"}])
def test_safety_related_needs_owner_plus_a_safety_reviewer(kw):
    stewards = [st(OWNER, "owner"), st(BACKUP, "backup", safety=True)]
    r = route("mechanical", stewards=stewards, **kw)
    assert r.safety and r.state == "routed" and "MOC-SAFETY-1" in r.rules
    assert slots(r)["line_owner"].candidates == [OWNER] and slots(r)["safety_reviewer"].candidates == [BACKUP]
    assert "OSHA" in slots(r)["safety_reviewer"].source


def test_safety_without_a_safety_reviewer_waits_and_never_falls_back():
    r = route("mechanical", safety=True)
    assert r.state == "unrouted" and slots(r)["safety_reviewer"].candidates == []
    assert any("safety reviewer" in x.lower() for x in r.reasons)


def test_one_person_cannot_fill_both_slots():
    r = route("mechanical", stewards=[st(OWNER, "owner", safety=True)], safety=True)
    assert r.state == "unrouted" and any("different people" in x for x in r.reasons)


def test_safety_plc_change_needs_three_people():
    stewards = [st(OWNER, "owner"), st(SAFETY, "reviewer", safety=True)]
    r = route("plc", stewards=stewards, engineers=[eng()], safety=True)
    assert r.state == "routed" and list(slots(r)) == ["line_owner", "safety_reviewer", "controls_engineer"]


def test_owner_away_backup_covers():
    r = route(stewards=[st(OWNER, "owner", away=AWAY), st(BACKUP, "backup")])
    s = slots(r)["line_owner"]
    assert r.state == "routed" and s.candidates == [BACKUP] and s.covering == BACKUP
    assert any("away" in x for x in r.reasons)


def test_owner_away_no_backup_waits_and_warns():
    r = route(stewards=[st(OWNER, "owner", away=AWAY)])
    assert r.state == "unrouted" and slots(r)["line_owner"].candidates == []
    assert rr.NO_BACKUP in r.warnings


def test_no_backup_warning_when_owner_present():
    r = route(stewards=[st(OWNER, "owner")])
    assert r.state == "routed" and r.warnings == [rr.NO_BACKUP]


def test_away_engineer_is_skipped():
    r = route("plc", engineers=[eng(away=AWAY)])
    assert r.state == "unrouted"


def test_kind_must_be_known():
    with pytest.raises(ValueError):
        route("magic")


def decision(user, d="approve"):
    return mr.Decision(user_id=user, decision=d)


def test_evaluate_waits_until_every_slot_is_approved():
    r = route("plc", engineers=[eng()])
    assert mr.evaluate(r, []).state == "pending"
    e = mr.evaluate(r, [decision(OWNER)])
    assert e.state == "pending" and e.pending == ["controls_engineer"] and e.satisfied == {"line_owner": OWNER}
    e = mr.evaluate(r, [decision(OWNER), decision(ENG)])
    assert e.state == "approved" and e.pending == []


def test_evaluate_latest_decision_wins_and_reject_stops_it():
    r = route("plc", engineers=[eng()])
    assert mr.evaluate(r, [decision(OWNER), decision(OWNER, "reject")]).state == "rejected"
    assert mr.evaluate(r, [decision(OWNER, "reject"), decision(OWNER)]).state == "pending"
    assert mr.evaluate(r, [decision("u-nobody", "reject")]).state == "pending"      # not an approver: ignored


def test_evaluate_needs_distinct_people_for_distinct_slots():
    stewards = [st(OWNER, "owner", safety=True), st(BACKUP, "backup", safety=True)]
    r = route("mechanical", stewards=stewards, safety=True)
    assert r.state == "routed"
    assert mr.evaluate(r, [decision(OWNER)]).state == "pending"
    assert mr.evaluate(r, [decision(OWNER), decision(BACKUP)]).state == "approved"


def test_evaluate_on_unrouted_is_blocked():
    assert mr.evaluate(route("plc", engineers=[]), [decision(OWNER)]).state == "blocked"


def test_can_decide():
    r = route("plc", engineers=[eng()])
    assert mr.can_decide(r, OWNER) and mr.can_decide(r, ENG) and not mr.can_decide(r, REQ)
    assert not mr.can_decide(route("plc", engineers=[]), OWNER)
