"""rules.alerting (brief 129): thresholds, quiet hours, escalation to the backup, de-duplication. Synthetic data."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from rules import alerting as al
from rules.review_routing import Steward

UTC = timezone.utc
NOW = datetime(2026, 12, 8, 14, 0, tzinfo=UTC)
TODAY = NOW.date()
LINE = "line-1"
OWNER, BACKUP = "u-owner", "u-backup"


def spec(kind="line_down", **kw):
    base = al.default_rule(kind, "owner")
    return al.RuleSpec(**{**base.model_dump(), **kw})


def person(user=OWNER, role="owner", rules=None, away=None, name=None):
    a_from, a_until = away or (None, None)
    st = Steward(user_id=user, role=role, display_name=name or user, away_from=a_from, away_until=a_until)
    return al.Person(steward=st, rules=rules if rules is not None else [al.default_rule(k, role) for k in al.KINDS])


def team(**owner_kw):
    return [person(OWNER, "owner", **owner_kw), person(BACKUP, "backup")]


def stop(minutes=40, key="stop-1", at=None):
    return al.Fact(kind="line_down", line_id=LINE, key=key, value=minutes, occurred_at=at or NOW - timedelta(minutes=5),
                   title="Line down", detail=f"{minutes} min", deep_link="/incidents/1")


def sent(user=OWNER, key="stop-1", kind="line_down", minutes_ago=20, ack=False, esc=False, escalated=False):
    return al.Existing(recipient=user, event_key=key, kind=kind, line_id=LINE,
                       created_at=NOW - timedelta(minutes=minutes_ago), acknowledged=ack,
                       is_escalation=esc, escalated=escalated)


# ---- thresholds ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind,value,limit,thr,expect", [
    ("line_down", 29, None, 30, False), ("line_down", 30, None, 30, True), ("line_down", 90, None, 30, True),
    ("oee_below_target", 64.9, None, 65, True), ("oee_below_target", 65, None, 65, False),
    ("unapproved_plc_change", 0.5, None, 1, False), ("unapproved_plc_change", 2, None, 1, True),
    ("review_waiting", 7.9, None, 8, False), ("review_waiting", 8, None, 8, True),
    ("critical_spare_below_min", 1, 2, None, True), ("critical_spare_below_min", 2, 2, None, False),
    ("critical_spare_below_min", 0, None, None, False),
])
def test_triggered(kind, value, limit, thr, expect):
    f = al.Fact(kind=kind, line_id=LINE, key="k", value=value, limit=limit, occurred_at=NOW, title="t")
    assert al.triggered(spec(kind, threshold=thr), f) is expect


def test_disabled_rule_never_triggers():
    assert al.triggered(spec(enabled=False), stop(90)) is False


def test_defaults_per_role_and_bounds():
    assert al.default_rule("line_down", "owner").threshold == 30
    assert al.default_rule("review_waiting", "reviewer").threshold == 4
    assert al.default_rule("oee_below_target", "reviewer").enabled is False   # reviewers get review alerts only
    assert al.default_rule("critical_spare_below_min", "owner").threshold is None
    for k in al.KINDS:
        assert al.default_rule(k, "owner").escalate_after_minutes == 15
    with pytest.raises(ValueError):
        al.default_rule("coffee_low", "owner")
    with pytest.raises(ValueError):
        spec(threshold=-1)
    with pytest.raises(ValueError):
        spec(quiet_start="25:00", quiet_end="06:00")
    with pytest.raises(ValueError):
        spec(quiet_start="22:00", quiet_end=None)


# ---- quiet hours --------------------------------------------------------------------------------------

def test_quiet_hours_wrap_midnight_and_offset():
    r = spec(quiet_start="22:00", quiet_end="06:00")
    assert al.in_quiet_hours(r, datetime(2026, 12, 8, 23, 0, tzinfo=UTC))
    assert al.in_quiet_hours(r, datetime(2026, 12, 8, 5, 59, tzinfo=UTC))
    assert not al.in_quiet_hours(r, datetime(2026, 12, 8, 6, 0, tzinfo=UTC))
    assert not al.in_quiet_hours(r, datetime(2026, 12, 8, 21, 59, tzinfo=UTC))
    r2 = spec(quiet_start="22:00", quiet_end="06:00", utc_offset_minutes=-300)    # 14:00 UTC = 09:00 local
    assert not al.in_quiet_hours(r2, NOW)
    assert al.in_quiet_hours(r2, datetime(2026, 12, 8, 4, 0, tzinfo=UTC))          # 23:00 local the day before
    assert not al.in_quiet_hours(spec(), NOW)


def test_quiet_hours_defer_instead_of_sending():
    p = al.plan([stop()], team(rules=[spec(quiet_start="13:00", quiet_end="15:00")]), [], NOW, TODAY)
    assert p.sends == []
    assert [(s.recipient, s.reason) for s in p.suppressed] == [(OWNER, "quiet_hours")]
    later = al.plan([stop()], team(rules=[spec(quiet_start="13:00", quiet_end="15:00")]), [], NOW + timedelta(hours=2), TODAY)
    assert [s.recipient for s in later.sends] == [OWNER]                           # sent once quiet hours end


# ---- one alert, to the right person ---------------------------------------------------------------------

def test_forty_minute_stop_alerts_owner_once():
    p = al.plan([stop(40)], team(), [], NOW, TODAY)
    assert [(s.recipient, s.event_key, s.kind) for s in p.sends] == [(OWNER, "stop-1", "line_down")]
    s = p.sends[0]
    assert s.deep_link == "/incidents/1" and s.rule == "ALERT-THRESHOLD-1" and al.ALERT_SOURCE in s.source


def test_below_threshold_sends_nothing():
    assert al.plan([stop(12)], team(), [], NOW, TODAY).sends == []


def test_never_two_alerts_for_one_event():
    p = al.plan([stop(40)], team(), [sent(minutes_ago=5)], NOW, TODAY)
    assert p.sends == [] and [s.reason for s in p.suppressed] == ["duplicate"]
    p = al.plan([stop(40), stop(40)], team(), [], NOW, TODAY)                      # same fact twice in one run
    assert len(p.sends) == 1


def test_window_collapses_a_flapping_line():
    e = sent(key="stop-0", minutes_ago=10)
    p = al.plan([stop(40, key="stop-2")], team(), [e], NOW, TODAY)
    assert p.sends == [] and [s.reason for s in p.suppressed] == ["duplicate_window"]
    old = sent(key="stop-0", minutes_ago=al.DEDUPE_WINDOW_MINUTES + 1, ack=True)
    assert len(al.plan([stop(40, key="stop-2")], team(), [old], NOW, TODAY).sends) == 1
    other_kind = sent(key="x", kind="review_waiting", minutes_ago=5)
    assert len(al.plan([stop(40, key="stop-2")], team(), [other_kind], NOW, TODAY).sends) == 1


def test_daily_cap_per_person_not_for_others():
    facts = [stop(40, key=f"s{i}", at=NOW - timedelta(minutes=300 - i)) for i in range(4)]
    cap2 = team(rules=[spec(daily_cap=2)])
    p = al.plan(facts, cap2, [], NOW, TODAY)
    assert len(p.sends) == 1                       # the window keeps four stops from becoming four pushes
    assert al.DEDUPE_WINDOW_MINUTES > 0
    mixed = [stop(40, key="a"), al.Fact(kind="review_waiting", line_id=LINE, key="r1", value=9, occurred_at=NOW, title="r"),
             al.Fact(kind="unapproved_plc_change", line_id=LINE, key="c1", value=3, occurred_at=NOW, title="c")]
    p = al.plan(mixed, team(rules=[spec(daily_cap=2), spec("review_waiting", threshold=8, daily_cap=2),
                                   spec("unapproved_plc_change", threshold=1, daily_cap=2)]), [], NOW, TODAY)
    assert len(p.sends) == 2 and [s.reason for s in p.suppressed] == ["daily_cap"]
    yesterday = sent(key="old", kind="review_waiting", minutes_ago=60 * 30, ack=True)
    assert len(al.plan(mixed[:1], team(rules=[spec(daily_cap=1)]), [yesterday], NOW, TODAY).sends) == 1


def test_owner_away_alerts_the_covering_backup():
    p = al.plan([stop(40)], team_away := [person(OWNER, "owner", away=(date(2026, 12, 7), date(2026, 12, 9))),
                                          person(BACKUP, "backup")], [], NOW, TODAY)
    assert [(s.recipient, s.reason_note) for s in p.sends] == [(BACKUP, "covering for owner")]
    assert al.plan([stop(40)], [person(OWNER, "owner", away=(date(2026, 12, 7), date(2026, 12, 9)))], [], NOW,
                   TODAY).suppressed[0].reason == "nobody_present"


def test_each_person_uses_their_own_rule():
    t = [person(OWNER, "owner", rules=[spec(threshold=30)]), person(BACKUP, "backup", rules=[spec(threshold=20)])]
    p = al.plan([stop(25)], t, [], NOW, TODAY)
    assert [s.recipient for s in p.sends] == [BACKUP]


# ---- escalation --------------------------------------------------------------------------------------

def test_no_response_in_15_minutes_alerts_the_backup():
    e = sent(minutes_ago=16)
    out = al.plan([stop(55)], team(), [e], NOW, TODAY)
    esc = [s for s in out.sends if s.escalated_from]
    assert [(s.recipient, s.event_key, s.escalated_from) for s in esc] == [(BACKUP, "stop-1#esc", "stop-1")]
    assert esc[0].rule == "ALERT-ESCALATE-1"


def test_escalation_opens_the_same_incident_review_or_change():
    e = al.Existing(recipient=OWNER, event_key="cr-1", kind="review_waiting", line_id=LINE, created_at=NOW - timedelta(minutes=20),
                    title="Review waiting: Jam guide", deep_link="/lines/x/hub/changes/1")
    s = al.plan([], team(), [e], NOW, TODAY).sends[0]
    assert s.deep_link == "/lines/x/hub/changes/1" and s.title == "No response: Review waiting: Jam guide"


def test_no_escalation_before_time_after_ack_or_twice():
    assert al.plan([stop(55)], team(), [sent(minutes_ago=14)], NOW, TODAY).sends == []
    assert al.plan([stop(55)], team(), [sent(minutes_ago=30, ack=True)], NOW, TODAY).sends == []
    twice = [sent(minutes_ago=30, escalated=True), sent(user=BACKUP, key="stop-1#esc", esc=True, minutes_ago=14)]
    assert al.plan([stop(55)], team(), twice, NOW, TODAY).sends == []


def test_escalation_skips_an_away_backup_and_says_so_when_nobody():
    t = [person(OWNER, "owner"), person(BACKUP, "backup", away=(date(2026, 12, 8), date(2026, 12, 8)))]
    p = al.plan([], t, [sent(minutes_ago=20)], NOW, TODAY)
    assert p.sends == [] and [(s.reason, s.event_key) for s in p.suppressed] == [("no_backup", "stop-1")]


def test_escalation_uses_the_owners_escalate_after_setting():
    t = team(rules=[spec(escalate_after_minutes=45)])
    assert al.plan([], t, [sent(minutes_ago=30)], NOW, TODAY).sends == []
    assert len(al.plan([], t, [sent(minutes_ago=46)], NOW, TODAY).sends) == 1


def test_escalation_respects_backups_quiet_hours_and_is_never_sent_to_the_backup_again():
    t = [person(OWNER, "owner"), person(BACKUP, "backup", rules=[spec(quiet_start="13:00", quiet_end="15:00")])]
    p = al.plan([], t, [sent(minutes_ago=20)], NOW, TODAY)
    assert p.sends == [] and p.suppressed[0].reason == "quiet_hours"
    # an escalation sent to the backup is not itself escalated again
    chain = al.plan([], team(), [sent(user=BACKUP, key="stop-1#esc", esc=True, minutes_ago=60)], NOW, TODAY)
    assert chain.sends == []


def test_ack_by_anyone_on_the_event_stops_escalation():
    other = sent(user=BACKUP, key="stop-1#esc", esc=True, minutes_ago=3, ack=True)
    assert al.plan([], team(), [sent(minutes_ago=30, escalated=True), other], NOW, TODAY).sends == []


def test_plan_is_deterministic():
    facts = [stop(40, key="b"), stop(50, key="a")]
    assert al.plan(facts, team(), [], NOW, TODAY) == al.plan(list(reversed(facts)), team(), [], NOW, TODAY)
