"""Brief 290: live alert rules on synthetic streams. Includes a noisy tag that must not page."""
from datetime import datetime, timedelta, timezone

from rules.live_alerts import (Choice, FaultFact, Handled, OeeSample, Person, StopFact, TagFact, hidden, long_stops,
                               one_per_hour, oee_below_target, p90, quiet_tags, recipients, repeat_faults,
                               state_of, stop_threshold, usefulness_pct, visible, weekly_line)

T0 = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)


def test_p90_nearest_rank():
    assert p90([]) is None
    assert p90(list(range(1, 11))) == 9
    assert p90([5]) == 5


def test_threshold_is_p90_or_cited_default():
    v, src = stop_threshold([3, 4, 5, 6, 7, 8, 9, 10, 11, 30], reason="jam")
    assert v == 11 and "90th percentile" in src.text and "10 stops" in src.text
    v, src = stop_threshold([3, 4], default_minutes=20, reason="jam")
    assert v == 20 and "default" in src.text


def test_long_stop_only_past_usual_and_not_planned():
    hist = {"m1|jam": [4, 5, 5, 6, 6, 7, 8, 9, 10, 12]}
    now = T0 + timedelta(minutes=30)
    stops = [StopFact("m1", "Filler", "jam", T0), StopFact("m2", "Capper", "jam", T0, planned=True),
             StopFact("m3", "Labeler", "jam", T0 + timedelta(minutes=25))]
    got = long_stops("L1", stops, hist, now)
    assert [c.machine_id for c in got] == ["m1"]          # m1 30 > 10; m2 planned; m3 5 min < default 15
    assert got[0].threshold == 10 and got[0].department == "maintenance" and got[0].source.id == "LIVE-STOP-1"


def test_finished_stop_does_not_alert():
    s = StopFact("m1", "Filler", "jam", T0, ended_at=T0 + timedelta(hours=1))
    assert long_stops("L1", [s], {}, T0 + timedelta(hours=2)) == []


def _oee(values, step=5):
    return [OeeSample(T0 + timedelta(minutes=i * step), v) for i, v in enumerate(values)]


def test_oee_needs_30_minutes_below_target():
    now = T0 + timedelta(minutes=30)
    assert len(oee_below_target("L1", _oee([60] * 7), 75, now)) == 1
    assert oee_below_target("L1", _oee([60, 60, 80, 60, 60, 60, 60]), 75, now) == []          # one good reading clears it
    assert oee_below_target("L1", _oee([60, 60, 60], step=5), 75, now) == []                  # only 10 min of evidence
    assert oee_below_target("L1", [], 75, now) == []


def test_repeat_fault_three_in_shift_only():
    f = lambda m, c, mins: FaultFact(m, "Filler", c, T0 + timedelta(minutes=mins))
    faults = [f("m1", "F12", 5), f("m1", "F12", 50), f("m1", "F12", 95), f("m1", "F7", 10), f("m1", "F7", 20),
              f("m1", "F12", -600)]                                     # before the shift: not counted
    got = repeat_faults("L1", faults, T0, T0 + timedelta(hours=2))
    assert [c.detail["code"] for c in got] == ["F12"] and got[0].value == 3


def test_quiet_tag_only_while_machine_runs():
    now = T0 + timedelta(minutes=20)
    tags = [TagFact("t1", "Temp", "m1", T0, True), TagFact("t2", "Temp2", "m2", T0, False),
            TagFact("t3", "Temp3", "m3", now - timedelta(minutes=2), True)]
    assert [c.cause_key for c in quiet_tags("L1", tags, now)] == ["t1"]


def test_noisy_tag_does_not_page():
    """A tag that flips every few seconds has plenty of values: it is not silent, and it is not a rule hit."""
    now = T0 + timedelta(hours=1)
    noisy = TagFact("t1", "Level", "m1", now - timedelta(seconds=3), True, reports_every_seconds=2)
    assert quiet_tags("L1", [noisy], now) == []


def test_chattering_cause_raises_one_alert_an_hour():
    hits = []
    for i in range(40):                                                  # a stop that flaps 40 times in 80 minutes
        hits += long_stops("L1", [StopFact("m1", "Filler", "jam", T0)], {}, T0 + timedelta(minutes=20 + 2 * i))
    alerts = one_per_hour(hits)
    assert len(alerts) == 2 and sum(a.count for a in alerts) == 40       # hour 1 and the next hour, grouped with counts
    assert alerts[0].count > 1


def test_different_causes_are_separate_alerts():
    a = long_stops("L1", [StopFact("m1", "F", "jam", T0), StopFact("m1", "F", "starved", T0)], {}, T0 + timedelta(hours=1))
    assert len(one_per_hour(a)) == 2


def test_snooze_and_not_useful_hide_then_return():
    hits = long_stops("L1", [StopFact("m1", "F", "jam", T0)], {}, T0 + timedelta(hours=1))
    al = one_per_hour(hits)
    key = al[0].group_key
    now = T0 + timedelta(hours=1)
    assert visible(al, {key: Choice(snoozed_until=now + timedelta(minutes=30))}, now) == []
    assert len(visible(al, {key: Choice(snoozed_until=now - timedelta(minutes=1))}, now)) == 1
    assert hidden(Choice(not_useful_at=now - timedelta(hours=2)), now)
    assert not hidden(Choice(not_useful_at=now - timedelta(hours=30)), now)


def test_state_open_ack_resolved():
    al = one_per_hour(long_stops("L1", [StopFact("m1", "F", "jam", T0)], {}, T0 + timedelta(hours=1)))[0]
    assert state_of(al, None, True) == "open"
    assert state_of(al, Choice(acknowledged_at=al.first_at + timedelta(minutes=1)), True) == "acknowledged"
    assert state_of(al, Choice(acknowledged_at=al.first_at + timedelta(minutes=1)), False) == "resolved"


def test_routing_department_and_shift():
    c = long_stops("L1", [StopFact("m1", "F", "jam", T0)], {}, T0 + timedelta(hours=1))[0]
    people = [Person("a", "Ana", "maintenance", "A"), Person("b", "Ben", "maintenance", "B"),
              Person("c", "Cy", "production", "A"), Person("d", "Di", "maintenance", None),
              Person("e", "Ed", "maintenance", "A", on_leave=True)]
    assert [p.user_id for p in recipients(c, people, "A")] == ["a", "d"]       # not Ben (off shift), Cy (wrong dept), Ed (leave)
    assert [p.user_id for p in recipients(c, people, None)] == ["d"]            # between shifts: only no-shift people


def test_oee_goes_to_production():
    c = oee_below_target("L1", _oee([60] * 7), 75, T0 + timedelta(minutes=30))[0]
    assert [p.user_id for p in recipients(c, [Person("c", "Cy", "production", "A"), Person("a", "Ana", "maintenance", "A")], "A")] == ["c"]


def test_weekly_line():
    assert weekly_line(Handled(0, 0, 0)) == "No alerts handled this week."
    assert weekly_line(Handled(7, 1, 2)) == "10 alerts handled this week: 7 acted on (70%), 1 snoozed, 2 not useful."
    assert usefulness_pct(2, 10) == 80.0 and usefulness_pct(0, 0) == 100.0
