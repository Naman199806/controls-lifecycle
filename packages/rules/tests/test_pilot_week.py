"""Weekly pilot check-in rules (brief 147): weeks, each rule, a pilot with no data, a pilot on track. Synthetic."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from rules import pilot_week as pw
from rules.pilot_week import (EvidencePoint, PilotWeekInput, WeekAnswer, WeekCriterion, PilotWeekImpact, WeekStop,
                              check_in, handled_with_racklore, pilot_weeks, plain_text, week_of)

START = date(2027, 1, 4)            # a Monday
END = START + timedelta(days=29)    # 30-day pilot


def at(day: int, hour: int = 10) -> datetime:
    """Pilot day ``day`` (1-based) at ``hour`` UTC."""
    return datetime.combine(START + timedelta(days=day - 1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=hour)


def today(day: int) -> date:
    return START + timedelta(days=day - 1)


def inp(day: int, **kw) -> PilotWeekInput:
    return PilotWeekInput(plan_id="plan-1", line_id="line-1", start=START, end=END, today=today(day),
                          plant="Synthetic Plant 7", line="Bottling line 2", **kw)


def stops_daily(first: int, last: int, *, machine="M1", ai=0, prefix="s") -> list[WeekStop]:
    return [WeekStop(id=f"{prefix}{d}", start=at(d), end=at(d) + timedelta(hours=2), machine=machine,
                     fault_code="F1", ai_events=ai) for d in range(first, last + 1)]


def answers(day: int, n: int, verdict=None, prefix="a", machine="M1") -> list[WeekAnswer]:
    return [WeekAnswer(id=f"{prefix}{day}-{i}", shown_at=at(day, 11), machine=machine, verdict=verdict) for i in range(n)]


MTTR = "mttr_repeat_faults"           # at least, percent, default 20
LIVE = "line_live_hours"              # at most, hours


# ---- weeks ------------------------------------------------------------------------------------------------------

def test_a_30_day_pilot_has_five_weeks_the_last_one_two_days():
    weeks = pilot_weeks(START, END)
    assert [w.week for w in weeks] == [1, 2, 3, 4, 5]
    assert weeks[0].start == START and weeks[0].end == START + timedelta(days=6)
    assert weeks[1].start == START + timedelta(days=7)
    assert weeks[4].start == START + timedelta(days=28) and weeks[4].end == END


@pytest.mark.parametrize("day,week", [(1, 1), (7, 1), (8, 2), (14, 2), (15, 3), (29, 5), (30, 5)])
def test_week_boundaries(day, week):
    assert week_of(START, END, today(day)) == week


def test_before_the_start_is_week_1_and_after_the_end_the_last_week():
    assert week_of(START, END, START - timedelta(days=3)) == 1
    assert week_of(START, END, END + timedelta(days=10)) == 5


def test_a_week_outside_the_pilot_is_refused():
    with pytest.raises(pw.PilotWeekInputError):
        check_in(inp(3), week=6)
    with pytest.raises(pw.PilotWeekInputError):
        pilot_weeks(END, START)


def test_records_count_in_the_week_their_day_falls_in():
    s = [WeekStop(id="late", start=at(7, 23), end=at(8, 1)), WeekStop(id="early", start=at(8, 0), end=at(8, 2))]
    w1, w2 = check_in(inp(10, stops=s), week=1), check_in(inp(10, stops=s), week=2)
    assert w1.stops.logged == 1 and w1.stops.not_handled_refs == ["incident:late"]
    assert w2.stops.logged == 1 and w2.stops.not_handled_refs == ["incident:early"]


def test_a_past_week_is_read_as_of_its_last_day_and_the_running_week_as_of_today():
    p = check_in(inp(10), week=1)
    assert p.as_of == today(7) and not p.is_current
    q = check_in(inp(10))
    assert q.week == 2 and q.as_of == today(10) and q.is_current and q.pilot_day == 10 and q.pilot_days == 30


# ---- criteria ---------------------------------------------------------------------------------------------------

def crit(key, target, *points, confirmed=None):
    return WeekCriterion(key=key, target=target, evidence=[EvidencePoint(at=t, value=v, ref=None) for t, v in points],
                         confirmed_met=confirmed)


def test_criterion_value_trend_and_states():
    c = crit(MTTR, 20, (at(5), 8.0), (at(10), 14.0))
    p = check_in(inp(12, criteria=[c]))
    (x,) = p.criteria
    assert (x.value, x.previous, x.trend, x.state) == (14.0, 8.0, "up", "moving")
    assert x.ref == f"criterion:{MTTR}" and "20%" in x.label


def test_a_met_criterion_uses_rules_pricing_direction():
    p = check_in(inp(12, criteria=[crit(LIVE, 8, (at(3), 12.0), (at(9), 6.0))]))
    assert p.criteria[0].state == "met" and p.criteria[0].trend == "down"


def test_criterion_moving_away_from_its_target_is_off_track_and_raised_red():
    p = check_in(inp(12, criteria=[crit(MTTR, 20, (at(5), 10.0), (at(10), 6.0))]))
    assert p.criteria[0].state == "off_track"
    assert p.to_raise[0].rule == "criterion_off_track" and p.to_raise[0].severity == "red"
    assert p.to_raise[0].ref == f"criterion:{MTTR}" and p.status == "red"


def test_flat_is_off_track_too():
    p = check_in(inp(12, criteria=[crit(MTTR, 20, (at(5), 10.0), (at(9), 10.0))]))
    assert p.criteria[0].trend == "flat" and p.criteria[0].state == "off_track"


def test_no_value_is_not_started_in_week_1_and_off_track_from_week_2():
    assert check_in(inp(3, criteria=[crit(MTTR, 20)])).criteria[0].state == "not_started"
    assert check_in(inp(9, criteria=[crit(MTTR, 20)])).criteria[0].state == "off_track"


def test_a_first_value_gets_until_week_3_then_counts_as_off_track():
    assert check_in(inp(17, criteria=[crit(MTTR, 20, (at(16), 5.0))])).criteria[0].state == "moving"
    assert check_in(inp(23, criteria=[crit(MTTR, 20, (at(23), 5.0))])).criteria[0].state == "off_track"


def test_a_person_confirming_not_met_is_off_track():
    assert check_in(inp(12, criteria=[crit(MTTR, 20, (at(5), 5.0), (at(9), 9.0), confirmed=False)])).criteria[0].state == "off_track"


def test_evidence_after_the_week_is_not_used_for_that_week():
    c = crit(MTTR, 20, (at(5), 8.0), (at(10), 25.0))
    assert check_in(inp(12, criteria=[c]), week=1).criteria[0].value == 8.0


# ---- stops and answers ------------------------------------------------------------------------------------------

def test_handled_with_racklore_by_ai_event_or_an_answer_on_the_machine_while_open():
    stop = WeekStop(id="s", start=at(3, 10), end=at(3, 12), machine="M1")
    assert handled_with_racklore(WeekStop(id="s", start=at(3), end=None, ai_events=1), [])
    assert handled_with_racklore(stop, [WeekAnswer(id="a", shown_at=at(3, 11), machine="M1")])
    assert not handled_with_racklore(stop, [WeekAnswer(id="a", shown_at=at(3, 11), machine="M2")])
    assert not handled_with_racklore(stop, [WeekAnswer(id="a", shown_at=at(3, 13), machine="M1")])
    no_end = WeekStop(id="s", start=at(3, 10), end=None, machine="M1")
    assert handled_with_racklore(no_end, [WeekAnswer(id="a", shown_at=at(4, 9), machine="M1")])
    assert not handled_with_racklore(no_end, [WeekAnswer(id="a", shown_at=at(4, 11), machine="M1")])


def test_stop_and_answer_counts():
    s = stops_daily(8, 10) + [WeekStop(id="open", start=at(11), end=None, machine="M9")]
    a = answers(8, 1, "right") + answers(9, 1, "partly") + answers(10, 1, "wrong") + answers(10, 2, None, prefix="u")
    p = check_in(inp(12, stops=s, answers=a))
    assert (p.stops.logged, p.stops.handled_with_racklore, p.stops.open_at_end) == (4, 3, 1)
    assert p.stops.not_handled_refs == ["incident:open"]
    assert (p.answers.shown, p.answers.confirmed, p.answers.partly, p.answers.rejected, p.answers.unanswered) == (5, 1, 1, 1, 2)
    assert p.answers.previous_week_shown == 0


# ---- each raise rule --------------------------------------------------------------------------------------------

def test_data_gap_no_stop_log_since_a_named_day():
    p = check_in(inp(12, stops=stops_daily(8, 9)))         # last stop Tuesday 12 Jan, today Friday 15 Jan
    g = [x for x in p.gaps if x.key == "stop_log"][0]
    assert g.message == "No stop log since Tuesday 12 Jan (3 days)." and g.ref == "incident:s9"
    f = [x for x in p.flags if x.rule == "data_gap"][0]
    assert f.severity == "amber" and f.ref == "incident:s9"


def test_a_week_without_stops_is_a_red_data_gap():
    p = check_in(inp(12, stops=stops_daily(1, 2)))
    f = [x for x in p.flags if x.rule == "data_gap"][0]
    assert f.severity == "red" and p.status == "red"


def test_one_day_without_a_stop_is_not_a_gap():
    assert not [g for g in check_in(inp(12, stops=stops_daily(8, 11))).gaps if g.key == "stop_log"]


def test_stale_criterion_evidence_is_a_gap():
    p = check_in(inp(19, criteria=[crit(MTTR, 20, (at(2), 5.0), (at(9), 10.0))], stops=stops_daily(17, 19)))
    g = [x for x in p.gaps if x.key == "criterion_evidence"][0]
    assert g.days == 10 and g.ref == f"criterion:{MTTR}"


def test_rejected_answers_above_the_threshold_point_at_the_last_rejected_answer():
    a = answers(8, 3, "right") + answers(9, 1, "wrong", prefix="w") + answers(10, 1, "wrong", prefix="x")
    p = check_in(inp(11, answers=a, stops=stops_daily(8, 11, ai=1)))
    f = [x for x in p.flags if x.rule == "rejected_answers"][0]
    assert f.ref == "answer:x10-0" and f.severity == "amber" and "2 of 5" in f.message


def test_rejected_below_the_threshold_is_not_raised():
    a = answers(8, 9, "right") + answers(9, 2, "wrong", prefix="w")
    assert not [x for x in check_in(inp(11, answers=a, stops=stops_daily(8, 11, ai=1))).flags if x.rule == "rejected_answers"]


def test_usage_dropped_against_last_week_pro_rata():
    a = answers(3, 10, "right")                               # 10 last week
    busy = check_in(inp(14, answers=a + answers(9, 6, "right", prefix="b"), stops=stops_daily(1, 14, ai=1)))
    assert not [x for x in busy.flags if x.rule == "usage_dropped"]
    quiet = check_in(inp(14, answers=a + answers(9, 2, "right", prefix="b"), stops=stops_daily(1, 14, ai=1)))
    f = [x for x in quiet.flags if x.rule == "usage_dropped"][0]
    assert f.ref == "line:line-1" and "2 answers this week against 10" in f.message
    early = check_in(inp(8, answers=a, stops=stops_daily(1, 8, ai=1)))   # day 1 of week 2: 10/7*1*0.5 = 0.7
    assert [x for x in early.flags if x.rule == "usage_dropped"]


def test_stops_none_handled_with_racklore_is_raised():
    p = check_in(inp(12, stops=stops_daily(8, 12)))
    f = [x for x in p.flags if x.rule == "usage_dropped"][0]
    assert f.message == "5 stops this week, none handled with Racklore." and f.ref == "incident:s8"


def test_at_most_three_things_to_raise_red_first():
    crits = [crit(MTTR, 20), crit(LIVE, 8), crit("stop_hours_avoided", 4)]
    p = check_in(inp(12, criteria=crits, stops=stops_daily(8, 9),
                     answers=answers(8, 1, "wrong") + answers(9, 1, "wrong", prefix="w")))
    assert len(p.flags) > 3 and len(p.to_raise) == 3
    assert all(f.rule == "criterion_off_track" for f in p.to_raise)
    assert [f.severity for f in p.flags] == sorted((f.severity for f in p.flags), key=lambda s: s != "red")


# ---- impact pass-through ----------------------------------------------------------------------------------------

def test_impact_is_passed_through_with_its_notes_and_too_few_stops_is_a_gap():
    im = PilotWeekImpact(status="too_few_stops", headline="Too few stops to compare: 4 in the pilot window (need 10).",
                    notes=["Windows differ: 30 days against 12 days."])
    p = check_in(inp(12, impact=im, stops=stops_daily(8, 12, ai=1)))
    assert p.impact == im
    g = [x for x in p.gaps if x.key == "impact_sample"][0]
    assert g.ref == "plan:plan-1" and g.message.startswith("Too few stops")
    assert not [f for f in p.flags if f.ref == "plan:plan-1"]       # a note, not a thing to raise
    assert "Note: Windows differ" in plain_text(p)


# ---- whole pilots -----------------------------------------------------------------------------------------------

def test_a_pilot_with_no_data():
    p0 = check_in(inp(1, criteria=[crit(MTTR, 20), crit(LIVE, 8)]))
    assert p0.status == "green" and not p0.flags and p0.stops.logged == 0 and p0.answers.shown == 0
    p = check_in(inp(10, criteria=[crit(MTTR, 20), crit(LIVE, 8)]))
    assert p.status == "red"
    assert {f.rule for f in p.flags} == {"criterion_off_track", "data_gap"}
    gap = [g for g in p.gaps if g.key == "stop_log"][0]
    assert gap.message == "No stop logged since the pilot started (Monday 4 Jan, 9 days)." and gap.ref == "line:line-1"
    text = plain_text(p)
    assert "pilot week 2 of 5" in text and "status RED" in text and "Impact so far: not computed yet" in text


def test_a_pilot_on_track():
    crits = [crit(MTTR, 20, (at(5), 9.0), (at(12), 16.0)), crit(LIVE, 8, (at(2), 6.0), (at(12), 6.0))]
    s = stops_daily(8, 14, ai=1)
    a = answers(3, 5, "right") + answers(10, 6, "right", prefix="b") + answers(12, 1, None, prefix="c")
    im = PilotWeekImpact(status="ok", headline="182 downtime minutes recovered per month so far.",
                    recovered_minutes_per_month=182.0, mttr_before_minutes=48.0, mttr_after_minutes=36.5,
                    repeat_stops_before=6, repeat_stops_after=2)
    p = check_in(inp(14, criteria=crits, stops=s, answers=a, impact=im))
    assert p.status == "green" and p.to_raise == [] and not p.gaps
    assert [c.state for c in p.criteria] == ["moving", "met"]
    assert (p.stops.logged, p.stops.handled_with_racklore) == (7, 7)
    text = plain_text(p)
    assert "Impact so far: 182 downtime minutes recovered" in text
    assert "Nothing flagged" in text and "7 logged, 7 handled with Racklore" in text


def test_the_same_inputs_give_the_same_page():
    kw = dict(criteria=[crit(MTTR, 20, (at(5), 9.0))], stops=stops_daily(8, 9), answers=answers(8, 2, "wrong"))
    assert check_in(inp(12, **kw)) == check_in(inp(12, **kw))
