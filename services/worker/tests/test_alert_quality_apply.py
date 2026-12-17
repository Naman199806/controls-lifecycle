"""Alerts people trust (brief 240), pure part of the worker: mutes, quiet shifts, line thresholds, window grouping. No database."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

from rules import alert_quality as aq
from store import alerts as repo

from worker import jobs_alert_rules as job
from worker.alert_quality_apply import apply_quality, line_settings, threshold_for, to_mutes

NOW = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)
LINE, OWNER, BACKUP, MACHINE = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def inputs(facts=(), rules=(), existing=()):
    return repo.EvalInputs(
        tenant_id=uuid.uuid4(),
        stewards=(repo.StewardFact(LINE, OWNER, "owner", "Olga", None, None), repo.StewardFact(LINE, BACKUP, "backup", "Ben", None, None)),
        rules=tuple(rules), facts=tuple(facts), existing=tuple(existing))


def down(minutes=40.0, key="downtime:1", ago=5):
    return repo.FactRow("line_down", LINE, key, minutes, None, NOW - timedelta(minutes=ago), "Line down", "jam", "/incidents/1", MACHINE)


def run(inp, settings=None, mutes=(), now=NOW):
    st = {str(k): v for k, v in (settings or {}).items()}
    plan = job.plan_tenant(inp, now, st)
    return plan, apply_quality(plan, inp, st, list(mutes), now)


def mute(kind="line_down", until_h=2):
    return aq.Mute(kind=kind, line_id=str(LINE), until=NOW + timedelta(hours=until_h), reason="Sensor swap", by="u-1")


def test_a_normal_fire_is_sent_and_logged_once():
    _, a = run(inputs([down()]))
    assert [s.kind for s in a.sends] == ["line_down"]
    assert [(f.fact_key, f.muted, f.bump_recipients, f.machine_id) for f in a.fires] == [("downtime:1", False, [], MACHINE)]


def test_a_muted_rule_sends_nothing_but_the_fire_is_logged_as_muted():
    _, a = run(inputs([down()]), mutes=[mute()])
    assert a.sends == [] and a.muted == 1
    assert [(f.fact_key, f.muted) for f in a.fires] == [("downtime:1", True)]


def test_a_mute_on_another_rule_or_line_changes_nothing():
    assert len(run(inputs([down()]), mutes=[mute(kind="review_waiting")])[1].sends) == 1
    other = aq.Mute(kind=None, line_id=str(uuid.uuid4()), until=NOW + timedelta(hours=1), reason="x y z", by="u")
    assert len(run(inputs([down()]), mutes=[other])[1].sends) == 1


def test_a_lapsed_mute_no_longer_applies():
    assert len(run(inputs([down()]), mutes=[mute(until_h=-1)])[1].sends) == 1


def test_quiet_shift_holds_the_alert_for_later():
    st = {LINE: aq.LineSettings(quiet_windows=[aq.QuietWindow(shift="Night", start="13:00", end="15:00")])}
    _, a = run(inputs([down()]), settings=st)
    assert a.sends == [] and a.quiet_held == 1
    _, later = run(inputs([down()]), settings=st, now=NOW + timedelta(hours=2))
    assert len(later.sends) == 1                                           # quiet hours ended: it goes out


def test_a_repeat_inside_the_window_is_counted_on_the_open_alert_not_sent():
    first = repo.ExistingEvent(LINE, OWNER, "downtime:1", "line_down", NOW - timedelta(minutes=10), False, False, False)
    plan, a = run(inputs([down(key="downtime:2", ago=1)], existing=[first]))
    assert a.sends == []
    assert [(f.fact_key, f.bump_recipients) for f in a.fires] == [("downtime:2", [OWNER])]


def test_a_longer_line_window_keeps_grouping_where_the_default_would_start_a_new_alert():
    first = repo.ExistingEvent(LINE, OWNER, "downtime:1", "line_down", NOW - timedelta(minutes=45), False, False, False)
    _, default = run(inputs([down(key="downtime:2", ago=1)], existing=[first]))
    assert len([x for x in default.sends if x.escalated_from is None]) == 1   # 45 minutes > the 30 minute default window
    _, long = run(inputs([down(key="downtime:2", ago=1)], existing=[first]), settings={LINE: aq.LineSettings(dedupe_window_minutes=60)})
    assert [x for x in long.sends if x.escalated_from is None] == [] and long.fires[0].bump_recipients == [OWNER]


def test_a_muted_repeat_is_not_counted():
    first = repo.ExistingEvent(LINE, OWNER, "downtime:1", "line_down", NOW - timedelta(minutes=10), False, False, False)
    _, a = run(inputs([down(key="downtime:2", ago=1)], existing=[first]), mutes=[mute()])
    assert a.fires[0].muted and a.fires[0].bump_recipients == []


def test_line_threshold_replaces_the_role_default_but_not_a_saved_rule():
    st = {LINE: aq.LineSettings(thresholds={"line_down": 60})}
    assert run(inputs([down(minutes=40)]), settings=st)[1].sends == []     # default is 30, the line says 60
    saved = repo.AlertRule(uuid.uuid4(), LINE, OWNER, "line_down", 20.0, True, "push", None, None, 0, 15, 10)
    _, a = run(inputs([down(minutes=40)], rules=[saved]), settings=st)
    assert [s.recipient for s in a.sends] == [str(OWNER)]                  # Olga's own 20 minute rule wins


def test_threshold_for_names_the_number_the_alert_was_compared_with():
    fact = down()
    inp = inputs([fact])
    assert threshold_for(inp, {}, str(OWNER), str(LINE), "line_down", fact) == 30
    st = {str(LINE): aq.LineSettings(thresholds={"line_down": 45})}
    assert threshold_for(inp, st, str(OWNER), str(LINE), "line_down", fact) == 45
    saved = repo.AlertRule(uuid.uuid4(), LINE, OWNER, "line_down", 20.0, True, "push", None, None, 0, 15, 10)
    assert threshold_for(inputs([fact], rules=[saved]), st, str(OWNER), str(LINE), "line_down", fact) == 20
    spare = repo.FactRow("critical_spare_below_min", LINE, "spare:1:1", 1.0, 3.0, NOW, "Spare", "", "/spares")
    assert threshold_for(inp, {}, str(OWNER), str(LINE), "critical_spare_below_min", spare) == 3.0


def test_backup_escalations_pass_through_untouched():
    old = repo.ExistingEvent(LINE, OWNER, "downtime:1", "line_down", NOW - timedelta(minutes=16), False, False, False)
    _, a = run(inputs(existing=[old]), mutes=[])
    assert [s.escalated_from for s in a.sends] == ["downtime:1"]


def test_bad_stored_settings_fall_back_to_defaults():
    assert line_settings(None) == aq.LineSettings()
    bad = N(dedupe_window_minutes=30, chatter_limit_per_hour=5, manager_escalate_minutes=60, utc_offset_minutes=0,
            thresholds={"coffee": 3}, quiet_windows=[])
    assert line_settings(bad) == aq.LineSettings()
    ok = N(dedupe_window_minutes=45, chatter_limit_per_hour=8, manager_escalate_minutes=90, utc_offset_minutes=-300,
           thresholds={"line_down": 20}, quiet_windows=[{"shift": "Night", "start": "22:00", "end": "06:00"}])
    s = line_settings(ok)
    assert (s.dedupe_window_minutes, s.chatter_limit_per_hour, s.thresholds["line_down"], s.quiet_windows[0].shift) == (45, 8, 20, "Night")


def test_mute_rows_become_rules_mutes():
    row = N(kind=None, line_id=LINE, muted_until=NOW + timedelta(hours=1), reason="Planned stop", muted_by=OWNER)
    [m] = to_mutes([row])
    assert m.kind is None and m.line_id == str(LINE) and aq.active_mute([m], "review_waiting", str(LINE), NOW)


def test_a_low_line_threshold_never_pulls_the_backup_in_before_escalation():
    st = {LINE: aq.LineSettings(thresholds={"line_down": 5})}
    _, a = run(inputs([down(minutes=10)]), settings=st)
    assert [s.recipient for s in a.sends] == [str(OWNER)]                  # Ben's own default is 60 minutes
    _, high = run(inputs([down(minutes=70)]), settings={LINE: aq.LineSettings(thresholds={"line_down": 90})})
    assert high.sends == []                                                # a high line number holds back the backup too


def test_a_fire_already_counted_on_an_open_alert_is_not_sent_again_after_the_window():
    # 45 minutes on, the 30 minute window is over: this stop (folded into the owner's alert) must not come round as new,
    # and must not make a phantom alert that swallows a real stop a minute later
    first = repo.ExistingEvent(LINE, OWNER, "downtime:1", "line_down", NOW - timedelta(minutes=45), True, False, False)
    old, new = down(key="downtime:2", ago=44), down(key="downtime:3", ago=1)
    inp = inputs([old, new], existing=[first])
    without = job.plan_tenant(inp, NOW, {})
    assert [x.event_key for x in without.sends] == ["downtime:2"]                    # the problem: old stop resurfaces
    plan = job.plan_tenant(inp, NOW, {}, {"downtime:2": {str(OWNER)}})
    a = apply_quality(plan, inp, {}, [], NOW, {"downtime:2": {str(OWNER)}})
    assert [x.event_key for x in a.sends] == ["downtime:3"]                          # the real new stop is the one that goes
