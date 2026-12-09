"""rules.review_routing (brief 121): who reviews a change to line main, deterministic. Synthetic data only."""
from __future__ import annotations

from datetime import date

import pytest

from rules import review_routing as rr

TODAY = date(2026, 12, 8)
OWNER, BACKUP, REVIEWER, SAFETY, AUTHOR = "u-owner", "u-backup", "u-rev", "u-safety", "u-author"


def st(user, role, *, away=None, safety=False, name=None):
    a_from, a_until = away or (None, None)
    return rr.Steward(user_id=user, role=role, display_name=name or user.replace("u-", "").title(),
                      away_from=a_from, away_until=a_until, safety_reviewer=safety)


def team(**kw):
    return [st(OWNER, "owner", **kw), st(BACKUP, "backup"), st(REVIEWER, "reviewer")]


# ---- safety content ----------------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["Apply LOTO before opening the guard door", "lock-out the main disconnect",
                                  "Lockout/tagout procedure", "Bypass the light curtain for setup",
                                  "Reset the safety relay", "Machine guarding: fixed guard on the infeed",
                                  "Check the E-stop circuit", "Emergency stop chain", "verify zero energy state",
                                  "Door interlock switch"])
def test_safety_content_is_recognised(text):
    hit = rr.safety_content("troubleshooting", "Guide", text)
    assert hit.safety and hit.matched and hit.source == rr.SAFETY_SOURCE


def test_ordinary_content_and_safety_kinds():
    assert not rr.safety_content("troubleshooting", "Capper jam E21", "Clear the starwheel, then reset the fault.").safety
    assert not rr.safety_content("sop", "Change-over", "Guardian brand grease on the cam").safety   # whole words only
    assert rr.safety_content("loto", "Capper", "").safety                     # the kind itself is safety content
    assert rr.safety_content("sop", "Capper", "", tags=["guarding"]).safety


# ---- routing -------------------------------------------------------------------------------------------

def test_owner_reviews_when_present():
    r = rr.route_review(team(), author_id=AUTHOR, safety=False, today=TODAY)
    assert r.primary == OWNER and r.covering is None and r.state == "routed"
    assert set(r.approvers) == {OWNER, BACKUP, REVIEWER}
    assert r.rule == "REVIEW-ROUTE-1" and r.warnings == []
    assert rr.can_approve(r, BACKUP) and not rr.can_approve(r, AUTHOR)


def test_owner_away_routes_to_backup_and_says_who_is_covering():
    r = rr.route_review(team(away=(date(2026, 12, 7), date(2026, 12, 20))), author_id=AUTHOR, safety=False,
                        today=TODAY)
    assert r.primary == BACKUP and r.covering == BACKUP and OWNER not in r.approvers
    assert "away until 2026-12-20" in r.reasons[0] and "Backup covers" in r.reasons[0]
    assert rr.covering(team(away=(date(2026, 12, 7), date(2026, 12, 20))), TODAY).user_id == BACKUP
    assert rr.covering(team(), TODAY) is None
    # away dates are inclusive; the day after, the owner is back
    assert rr.route_review(team(away=(date(2026, 12, 1), date(2026, 12, 7))), author_id=AUTHOR, safety=False,
                           today=TODAY).primary == OWNER
    assert rr.is_away(st(OWNER, "owner", away=(TODAY, TODAY)), TODAY)


def test_the_author_never_reviews_their_own_change():
    r = rr.route_review(team(), author_id=OWNER, safety=False, today=TODAY)
    assert OWNER not in r.approvers and r.primary == BACKUP


def test_safety_content_needs_the_owner_or_a_safety_reviewer():
    r = rr.route_review(team() + [st(SAFETY, "reviewer", safety=True)], author_id=AUTHOR, safety=True, today=TODAY)
    assert set(r.approvers) == {OWNER, SAFETY} and r.primary == OWNER and r.rule == "REVIEW-SAFETY-1"
    assert not rr.can_approve(r, BACKUP)
    assert r.source == rr.ROUTING_SOURCE


def test_safety_content_with_the_owner_away_goes_to_a_safety_reviewer_not_the_backup():
    members = team(away=(TODAY, date(2026, 12, 31))) + [st(SAFETY, "reviewer", safety=True)]
    r = rr.route_review(members, author_id=AUTHOR, safety=True, today=TODAY)
    assert r.approvers == [SAFETY] and r.primary == SAFETY


def test_safety_content_with_nobody_qualified_waits():
    r = rr.route_review(team(away=(TODAY, date(2026, 12, 31))), author_id=AUTHOR, safety=True, today=TODAY)
    assert r.state == "unrouted" and r.approvers == [] and r.primary is None
    assert "safety reviewer" in r.reasons[-1]


def test_a_backup_who_is_a_safety_reviewer_can_approve_safety_content():
    members = [st(OWNER, "owner", away=(TODAY, TODAY)), st(BACKUP, "backup", safety=True)]
    r = rr.route_review(members, author_id=AUTHOR, safety=True, today=TODAY)
    assert r.approvers == [BACKUP] and r.covering == BACKUP


def test_no_backup_warns_and_owner_away_falls_to_reviewers_or_nobody():
    solo = [st(OWNER, "owner")]
    r = rr.route_review(solo, author_id=AUTHOR, safety=False, today=TODAY)
    assert r.primary == OWNER and r.warnings == [rr.NO_BACKUP]
    away = [st(OWNER, "owner", away=(TODAY, TODAY)), st(REVIEWER, "reviewer")]
    r = rr.route_review(away, author_id=AUTHOR, safety=False, today=TODAY)
    assert r.primary == REVIEWER and r.covering is None and rr.NO_BACKUP in r.warnings
    r = rr.route_review([st(OWNER, "owner", away=(TODAY, TODAY))], author_id=AUTHOR, safety=False, today=TODAY)
    assert r.state == "unrouted" and r.approvers == []


def test_no_stewards_at_all():
    r = rr.route_review([], author_id=AUTHOR, safety=False, today=TODAY)
    assert r.state == "unrouted" and rr.NO_OWNER in r.warnings and rr.NO_BACKUP in r.warnings


def test_an_away_backup_is_skipped_for_the_next_one():
    members = [st(OWNER, "owner", away=(TODAY, TODAY)), st(BACKUP, "backup", away=(TODAY, TODAY)),
               st("u-b2", "backup")]
    r = rr.route_review(members, author_id=AUTHOR, safety=False, today=TODAY)
    assert r.primary == "u-b2" and r.covering == "u-b2"


def test_question_routing_follows_the_same_rule():
    assert rr.route_question(team(), TODAY).user_id == OWNER
    assert rr.route_question(team(away=(TODAY, TODAY)), TODAY).user_id == BACKUP
    assert rr.route_question([], TODAY) is None


def test_steward_checks():
    assert rr.check_stewards(team()) == []
    assert rr.check_stewards([st(OWNER, "owner")]) == [rr.NO_BACKUP]
    assert rr.check_stewards([st(BACKUP, "backup")]) == [rr.NO_OWNER]
    with pytest.raises(ValueError):
        rr.check_stewards([st(OWNER, "owner"), st("u-2", "owner")])
    with pytest.raises(ValueError):
        rr.check_stewards([st(OWNER, "owner", away=(date(2026, 12, 9), date(2026, 12, 8)))])
    with pytest.raises(ValueError):
        rr.check_stewards([st(OWNER, "owner"), st(OWNER, "backup")])


def test_routing_is_deterministic_regardless_of_input_order():
    a = rr.route_review(team() + [st("u-b2", "backup")], author_id=AUTHOR, safety=False, today=TODAY)
    b = rr.route_review(list(reversed(team() + [st("u-b2", "backup")])), author_id=AUTHOR, safety=False, today=TODAY)
    assert a == b
