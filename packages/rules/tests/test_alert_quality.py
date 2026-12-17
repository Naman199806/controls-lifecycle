"""rules.alert_quality (brief 240): dedupe windows, chattering, escalation timing, quiet hours, mutes, health. Synthetic."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from rules import alert_quality as q

UTC = timezone.utc
NOW = datetime(2026, 12, 8, 14, 0, tzinfo=UTC)
LINE, M1, M2 = "line-1", "m-1", "m-2"


def fire(minutes_ago, kind="line_down", line=LINE, machine=M1, key=None):
    at = NOW - timedelta(minutes=minutes_ago)
    return q.Fire(kind=kind, line_id=line, machine_id=machine, at=at, key=key or f"{kind}:{minutes_ago}")


# ---- dedupe ----------------------------------------------------------------------------------------

def test_same_rule_same_machine_in_window_is_one_alert_with_a_count():
    groups = q.group_fires([fire(50), fire(40), fire(35)], window_minutes=30)
    assert len(groups) == 1 and groups[0].count == 3
    assert groups[0].first_at == NOW - timedelta(minutes=50) and groups[0].last_at == NOW - timedelta(minutes=35)


def test_window_is_measured_from_the_first_fire_so_a_slow_drip_still_splits():
    groups = q.group_fires([fire(100), fire(80), fire(60), fire(40)], window_minutes=30)
    assert [g.count for g in groups] == [2, 2]
    # exactly on the boundary starts a new alert
    edge = q.group_fires([fire(60), fire(30)], window_minutes=30)
    assert [g.count for g in edge] == [1, 1]


def test_different_machine_kind_or_line_never_merge():
    fs = [fire(10, machine=M1), fire(9, machine=M2), fire(8, kind="review_waiting"), fire(7, line="line-2")]
    assert len(q.group_fires(fs, window_minutes=30)) == 4


def test_a_line_wide_fire_without_machine_groups_on_the_line():
    fs = [fire(10, machine=None), fire(5, machine=None)]
    assert [g.count for g in q.group_fires(fs, window_minutes=30)] == [2]


def test_group_order_is_stable_whatever_the_input_order():
    a = q.group_fires([fire(5), fire(50), fire(45)], 30)
    b = q.group_fires([fire(45), fire(5), fire(50)], 30)
    assert [(g.first_at, g.count) for g in a] == [(g.first_at, g.count) for g in b]


def test_window_must_be_sensible():
    with pytest.raises(ValueError):
        q.group_fires([fire(1)], window_minutes=0)
    with pytest.raises(ValueError):
        q.group_fires([fire(1)], window_minutes=24 * 60 + 1)


# ---- chattering ------------------------------------------------------------------------------------

def test_more_than_n_in_the_last_hour_is_chattering_and_exactly_n_is_not():
    times = [NOW - timedelta(minutes=m) for m in (1, 5, 10, 20, 30, 40)]
    assert q.is_chattering(times, NOW, limit_per_hour=5) is True
    assert q.is_chattering(times, NOW, limit_per_hour=6) is False


def test_fires_older_than_an_hour_do_not_count_and_future_ones_are_ignored():
    times = [NOW - timedelta(minutes=m) for m in (61, 90, 120, 3)] + [NOW + timedelta(minutes=5)]
    assert q.fires_in_last_hour(times, NOW) == 1
    assert q.is_chattering(times, NOW, limit_per_hour=1) is False


def test_chatter_limit_must_be_positive():
    with pytest.raises(ValueError):
        q.is_chattering([], NOW, limit_per_hour=0)


# ---- escalation ------------------------------------------------------------------------------------

def esc(**kw):
    base = dict(state="open", created_at=NOW - timedelta(minutes=61), escalated_at=None, after_minutes=60)
    base.update(kw)
    return q.EscalationInput(**base)


def test_escalates_at_exactly_the_deadline_not_a_minute_before():
    assert q.should_escalate(esc(created_at=NOW - timedelta(minutes=60)), NOW) is True
    assert q.should_escalate(esc(created_at=NOW - timedelta(minutes=59, seconds=59)), NOW) is False


def test_escalates_at_most_once():
    assert q.should_escalate(esc(escalated_at=NOW - timedelta(minutes=1)), NOW) is False


def test_acknowledged_or_resolved_alerts_never_escalate():
    assert q.should_escalate(esc(state="acknowledged"), NOW) is False
    assert q.should_escalate(esc(state="resolved"), NOW) is False


def test_a_muted_rule_does_not_escalate():
    assert q.should_escalate(esc(muted=True), NOW) is False


def test_escalation_after_minutes_must_be_in_range():
    with pytest.raises(ValueError):
        q.should_escalate(esc(after_minutes=0), NOW)


def test_state_machine_only_moves_forward():
    assert q.next_state("open", "acknowledge") == "acknowledged"
    assert q.next_state("acknowledged", "resolve") == "resolved"
    assert q.next_state("open", "resolve") == "resolved"
    assert q.next_state("acknowledged", "acknowledge") == "acknowledged"      # idempotent
    assert q.next_state("resolved", "resolve") == "resolved"
    with pytest.raises(ValueError):
        q.next_state("resolved", "acknowledge")
    with pytest.raises(ValueError):
        q.next_state("open", "reopen")


# ---- quiet hours by shift --------------------------------------------------------------------------

def at(h, m=0):
    return datetime(2026, 12, 8, h, m, tzinfo=UTC)


def test_quiet_window_across_midnight():
    night = [q.QuietWindow(shift="Night", start="22:00", end="06:00")]
    assert q.quiet_shift(night, at(23, 30), 0) == "Night"
    assert q.quiet_shift(night, at(0, 0), 0) == "Night"
    assert q.quiet_shift(night, at(5, 59), 0) == "Night"
    assert q.quiet_shift(night, at(6, 0), 0) is None          # end is exclusive
    assert q.quiet_shift(night, at(22, 0), 0) == "Night"      # start is inclusive
    assert q.quiet_shift(night, at(12, 0), 0) is None


def test_quiet_window_uses_the_lines_local_time():
    night = [q.QuietWindow(shift="Night", start="22:00", end="06:00")]
    # UTC-5: 03:00 UTC is 22:00 local
    assert q.quiet_shift(night, at(3, 0), -300) == "Night"
    assert q.quiet_shift(night, at(2, 59), -300) is None
    assert q.quiet_shift(night, at(10, 0), -300) == "Night"          # 05:00 local
    assert q.quiet_shift(night, at(11, 0), -300) is None             # 06:00 local, end is exclusive


def test_two_windows_and_equal_start_end_means_no_window():
    ws = [q.QuietWindow(shift="Lunch", start="12:00", end="12:30"), q.QuietWindow(shift="Night", start="22:00", end="06:00"),
          q.QuietWindow(shift="Never", start="08:00", end="08:00")]
    assert q.quiet_shift(ws, at(12, 10), 0) == "Lunch"
    assert q.quiet_shift(ws, at(8, 0), 0) is None


def test_bad_quiet_windows_are_rejected():
    with pytest.raises(ValueError):
        q.QuietWindow(shift="x", start="25:00", end="06:00")
    with pytest.raises(ValueError):
        q.QuietWindow(shift="", start="22:00", end="06:00")


# ---- mutes -----------------------------------------------------------------------------------------

def mute(**kw):
    base = dict(kind="line_down", line_id=LINE, until=NOW + timedelta(hours=2), reason="Sensor swap in progress", by="u-1")
    base.update(kw)
    return q.Mute(**base)


def test_active_mute_until_its_time_then_it_lapses():
    m = mute()
    assert q.active_mute([m], "line_down", LINE, NOW) == m
    assert q.active_mute([m], "line_down", LINE, NOW + timedelta(hours=2)) is None
    assert q.active_mute([m], "review_waiting", LINE, NOW) is None
    assert q.active_mute([m], "line_down", "line-2", NOW) is None


def test_a_line_wide_mute_with_no_kind_covers_every_rule_on_that_line():
    m = mute(kind=None)
    assert q.active_mute([m], "oee_below_target", LINE, NOW) == m


def test_mute_needs_a_reason_and_a_future_end_within_a_month():
    assert q.validate_mute(reason="Sensor swap", until=NOW + timedelta(hours=1), now=NOW) == []
    errors = q.validate_mute(reason="  ", until=NOW + timedelta(hours=1), now=NOW)
    assert any("reason" in e for e in errors)
    assert any("future" in e for e in q.validate_mute(reason="ok ok", until=NOW, now=NOW))
    assert any("30 days" in e for e in q.validate_mute(reason="ok ok", until=NOW + timedelta(days=31), now=NOW))
    assert any("timezone" in e for e in q.validate_mute(reason="ok ok", until=datetime(2026, 12, 9), now=NOW))


def test_muted_rule_is_labelled_with_who_why_and_until():
    label = q.mute_label(mute())
    assert "Muted" in label and "Sensor swap in progress" in label and "2026-12-08 16:00 UTC" in label


def test_mute_audit_entry_records_who_why_when_and_what():
    e = q.mute_audit("mute", mute(), NOW)
    assert (e.action, e.kind, e.line_id, e.actor, e.reason, e.at, e.until) == (
        "mute", "line_down", LINE, "u-1", "Sensor swap in progress", NOW, NOW + timedelta(hours=2))
    assert q.mute_audit("unmute", mute(), NOW).action == "unmute"
    with pytest.raises(ValueError):
        q.mute_audit("delete", mute(), NOW)


# ---- every alert says why --------------------------------------------------------------------------

def test_why_names_rule_number_threshold_and_link():
    w = q.why("line_down", 40, 30, rule_id="ALERT-THRESHOLD-1", link="/incidents/abc")
    assert "40 minutes" in w.text and "30 minutes" in w.text and "Line down" in w.text
    assert w.rule_id == "ALERT-THRESHOLD-1" and w.link == "/incidents/abc" and w.tune_link == "/alerts/settings?kind=line_down"


def test_why_for_oee_and_spares_reads_the_right_way_round():
    assert "below" in q.why("oee_below_target", 58.5, 65, rule_id="r", link="/l").text
    spare = q.why("critical_spare_below_min", 1, 2, rule_id="r", link="/spares").text
    assert "1 pieces" in spare or "1 piece" in spare


def test_why_with_no_threshold_still_gives_the_number_and_the_rule():
    w = q.why("review_waiting", 9, None, rule_id="r", link="/l")
    assert "9 hours" in w.text and w.rule_id == "r"


# ---- health ----------------------------------------------------------------------------------------

def ev(i, user="u-1", kind="line_down", line=LINE, count=1, state="open", age_h=1.0, last_ago_min=None):
    created = NOW - timedelta(hours=age_h)
    return q.HealthEvent(id=f"e{i}", recipient=user, kind=kind, line_id=line, count=count, state=state, created_at=created,
                         last_fired_at=NOW - timedelta(minutes=last_ago_min) if last_ago_min is not None else created)


def test_alerts_per_person_per_hour_uses_occurrences_and_the_window():
    events = [ev(1, count=6, age_h=2), ev(2, user="u-2", count=1, age_h=3)]
    h = q.health(events, [], NOW, window_hours=24)
    by = {p.user: p for p in h.people}
    assert by["u-1"].alerts == 6 and by["u-1"].per_hour == pytest.approx(0.25)
    assert h.people[0].user == "u-1"                       # busiest first


def test_person_over_target_is_flagged():
    events = [ev(i, count=1, age_h=0.5) for i in range(8)]
    h = q.health(events, [], NOW, window_hours=1)
    assert h.people[0].per_hour == 8 and h.people[0].over_target is True
    assert q.health([ev(1)], [], NOW, window_hours=1).people[0].over_target is False


def test_top_ten_noisiest_rules_ordered_by_occurrences_with_tune_link():
    events = [ev(i, kind=k, line=f"line-{i}", count=i + 1) for i, k in enumerate(["line_down"] * 12)]
    h = q.health(events, [], NOW, window_hours=24)
    assert len(h.noisiest) == 10 and h.noisiest[0].count == 12 and h.noisiest[0].line_id == "line-11"
    assert all(n.tune_link.startswith("/alerts/settings?") for n in h.noisiest)


def test_noisiest_merges_people_on_the_same_rule_and_line():
    events = [ev(1, user="u-1", count=3), ev(2, user="u-2", count=4)]
    h = q.health(events, [], NOW, window_hours=24)
    assert len(h.noisiest) == 1 and h.noisiest[0].count == 7


def test_chattering_rules_come_from_the_fire_log():
    times = [NOW - timedelta(minutes=m) for m in range(1, 9)]
    fires = [q.Fire("line_down", LINE, M1, t, f"k{i}") for i, t in enumerate(times)]
    h = q.health([ev(1, count=8)], fires, NOW, window_hours=24, chatter_limit=5)
    assert [(c.kind, c.line_id, c.fires_last_hour) for c in h.chattering] == [("line_down", LINE, 8)]
    assert q.health([ev(1, count=8)], fires, NOW, window_hours=24, chatter_limit=8).chattering == []


def test_standing_means_open_over_24_hours_oldest_first_and_acknowledged_is_not_standing():
    events = [ev(1, age_h=25), ev(2, age_h=48), ev(3, age_h=30, state="acknowledged"), ev(4, age_h=23.9), ev(5, age_h=72, state="resolved")]
    h = q.health(events, [], NOW, window_hours=24 * 7)
    assert [s.id for s in h.standing] == ["e2", "e1"]
    assert h.standing[0].open_hours == pytest.approx(48)


def test_empty_health_is_all_empty_not_an_error():
    h = q.health([], [], NOW, window_hours=24)
    assert h.people == [] and h.noisiest == [] and h.chattering == [] and h.standing == []
    assert q.SOURCE in h.source


def test_health_window_bounds():
    with pytest.raises(ValueError):
        q.health([], [], NOW, window_hours=0)
    with pytest.raises(ValueError):
        q.health([], [], NOW, window_hours=24 * 31)


# ---- per-line settings -----------------------------------------------------------------------------

def test_line_settings_defaults_and_validation():
    s = q.LineSettings()
    assert s.dedupe_window_minutes == q.DEFAULT_DEDUPE_MINUTES and s.chatter_limit_per_hour == q.DEFAULT_CHATTER_PER_HOUR
    with pytest.raises(ValueError):
        q.LineSettings(thresholds={"coffee": 3})
    with pytest.raises(ValueError):
        q.LineSettings(thresholds={"line_down": -1})
    with pytest.raises(ValueError):
        q.LineSettings(manager_escalate_minutes=0)
    ok = q.LineSettings(thresholds={"line_down": 20}, quiet_windows=[q.QuietWindow(shift="Night", start="22:00", end="06:00")])
    assert ok.thresholds["line_down"] == 20
