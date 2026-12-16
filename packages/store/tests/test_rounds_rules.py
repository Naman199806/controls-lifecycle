"""Operator round rules (brief 218): limits, abnormal answers, due/late/skipped. Pure, no database."""
from datetime import datetime, timedelta, timezone

import pytest

from store import rounds_rules as R

UTC = timezone.utc


def at(d, h=0, m=0):
    return datetime(2026, 12, d, h, m, tzinfo=UTC)


def content(*rows):
    return {"columns": [], "rows": [{"id": f"r{i}", "cells": c} for i, c in enumerate(rows, 1)]}


def test_checkpoints_keep_their_order_and_ignore_blank_rows():
    cps = R.checkpoints(content({"check": "Guard closed"}, {"check": ""},
                                {"check": "Air pressure", "type": "Reading", "min": "5.5", "max": "7", "unit": "bar"}))
    assert [c.label for c in cps] == ["Guard closed", "Air pressure"]
    assert cps[0].kind == "ok"
    assert (cps[1].kind, cps[1].min, cps[1].max, cps[1].unit) == ("reading", 5.5, 7.0, "bar")


@pytest.mark.parametrize("value,abnormal", [(5.4, True), (5.5, False), (7.0, False), (7.01, True)])
def test_reading_limits_are_inclusive(value, abnormal):
    cp = R.checkpoints(content({"check": "P", "type": "reading", "min": "5.5", "max": "7"}))[0]
    assert R.judge(cp, {"value": value}).abnormal is abnormal


def test_one_sided_limit_and_comma_decimal():
    cp = R.checkpoints(content({"check": "T", "type": "reading", "max": "60,5"}))[0]
    assert cp.min is None and cp.max == 60.5
    assert not R.judge(cp, {"value": -3}).abnormal
    assert R.judge(cp, {"value": 61}).abnormal


def test_choice_is_abnormal_unless_it_is_a_normal_one():
    cp = R.checkpoints(content({"check": "Oil", "type": "choice", "choices": "Full, Low, Empty"}))[0]
    assert cp.normal == ("Full",)          # none named: the first choice is the normal one
    assert not R.judge(cp, {"choice": "Full"}).abnormal
    assert R.judge(cp, {"choice": "Low"}).abnormal
    with pytest.raises(R.RoundAnswerError):
        R.judge(cp, {"choice": "Purple"})


def test_an_abnormal_answer_needs_a_note_or_a_photo():
    cp = R.checkpoints(content({"check": "Belt"}))[0]
    with pytest.raises(R.RoundAnswerError):
        R.check_answer(cp, {"result": "not_ok"})
    assert R.check_answer(cp, {"result": "not_ok", "note": "frayed"}).abnormal
    assert R.check_answer(cp, {"result": "not_ok", "photo_ref": "x"}).abnormal
    assert not R.check_answer(cp, {"result": "ok"}).abnormal


def test_a_photo_checkpoint_needs_a_photo_even_when_ok():
    cp = R.checkpoints(content({"check": "Label", "type": "photo"}))[0]
    with pytest.raises(R.RoundAnswerError):
        R.check_answer(cp, {"result": "ok"})
    assert not R.check_answer(cp, {"result": "ok", "photo_ref": "x"}).abnormal


def test_every_checkpoint_must_be_answered():
    cps = R.checkpoints(content({"check": "A"}, {"check": "B"}))
    with pytest.raises(R.RoundAnswerError, match="B"):
        R.check_round(cps, {"r1": {"result": "ok"}})


SHIFTS = [{"id": "day", "label": "day shift", "start": "06:00", "end": "14:00"},
          {"id": "night", "label": "night shift", "start": "22:00", "end": "06:00"}]


def test_shift_periods_include_a_shift_over_midnight():
    got = R.periods("shift", SHIFTS, "UTC", at(1, 7), at(2, 7))
    assert [(p.start, p.end) for p in got] == [(at(1, 6), at(1, 14)), (at(1, 22), at(2, 6)), (at(2, 6), at(2, 14))]


def test_periods_follow_the_plant_time_zone():
    got = R.periods("daily", SHIFTS, "America/New_York", at(2, 12), at(2, 13))
    assert [(p.start, p.end) for p in got] == [(at(2, 5), at(3, 5))]


def test_weekly_period_starts_monday():
    (p,) = R.periods("weekly", SHIFTS, "UTC", at(16), at(16, 1))       # Wednesday 16 Dec 2026
    assert (p.start, p.end) == (at(14), at(21))


def test_status_due_overdue_done_late_skipped():
    (p,) = R.periods("shift", SHIFTS[:1], "UTC", at(1, 7), at(1, 8))
    assert p.late_until == at(1, 16)
    assert R.status(p, None, at(1, 9)) == "due"
    assert R.status(p, None, at(1, 15)) == "overdue"
    assert R.status(p, None, at(1, 16)) == "skipped"
    assert R.status(p, at(1, 14), at(2, 9)) == "done"
    assert R.status(p, at(1, 14, 1), at(2, 9)) == "late"


def test_a_run_counts_for_the_period_the_phone_names_or_the_one_it_finished_in():
    ps = R.periods("shift", SHIFTS, "UTC", at(1, 7), at(2, 7))
    assert R.period_for(ps, at(1, 6), at(1, 15)) == ps[0]               # late, inside the grace
    assert R.period_for(ps, at(1, 6), at(1, 23)) == ps[1]               # too late for the day shift: counts for night
    assert R.period_for(ps, None, at(1, 9)) == ps[0]
    assert R.period_for(ps, at(2, 6), at(1, 23)) == ps[1]               # a period that had not started yet
    assert R.period_for(ps, None, at(1, 20)) is None


def test_totals():
    t = R.totals(["done", "done", "late", "skipped", "due", "overdue"])
    assert t == {"done": 2, "late": 1, "skipped": 1, "open": 2, "on_time_pct": 50}
    assert R.totals(["due"])["on_time_pct"] is None
    assert timedelta(0) < R.GRACE["weekly"]
