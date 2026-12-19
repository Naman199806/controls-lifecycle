"""Alarm rules: fold, first-out, text training, ISA-18.2 KPIs. Pure, no database."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from store.alarm_rules import (
    AlarmEventRec as E, Occurrence, compute_kpis, first_out, fold_occurrences, generalize_alarm_text,
    normalize_alarm_text, pick_reason, rate_band,
)

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)
at = lambda m, s=0: T0 + timedelta(minutes=m, seconds=s)  # noqa: E731


def occ(key, m, s=0, sev=None, text=None, cleared=None):
    return Occurrence(key, text or key, at(m, s), severity=sev, cleared_at=at(*cleared) if cleared else None)


def test_fold_pairs_raise_ack_clear_and_ignores_repeats_and_orphans():
    ev = [E("a", "cleared", at(0), "A"),                       # orphan clear: its raise is before our window
          E("a", "raised", at(1), "A"), E("a", "raised", at(1, 5), "A"), E("a", "acked", at(2), "A"),
          E("a", "cleared", at(3), "A"), E("a", "raised", at(9), "A"),
          E("b", "raised", at(4), "B", 5)]
    got = fold_occurrences(ev)
    assert [(o.key, o.raised_at.minute, o.acked_at and o.acked_at.minute, o.cleared_at and o.cleared_at.minute)
            for o in got] == [("a", 1, 2, 3), ("b", 4, None, None), ("a", 9, None, None)]
    assert got[1].severity == 5


def test_fold_separates_sources_with_the_same_key():
    got = fold_occurrences([E("1", "raised", at(0), source="x"), E("1", "raised", at(1), source="y")])
    assert len(got) == 2


def test_first_out_is_the_earliest_in_the_window():
    os_ = [occ("late", 10, 5), occ("cause", 9, 40), occ("effect", 10, 2), occ("old", 5), occ("after", 10, 30)]
    assert first_out(os_, at(10)).key == "cause"
    assert first_out(os_, at(10), before=timedelta(seconds=10)).key == "effect"
    assert first_out([occ("old", 5)], at(10)) is None
    assert first_out([], at(10)) is None


def test_first_out_ties_pick_higher_severity_then_text_regardless_of_order():
    a, b = occ("x", 9, 50, sev=1, text="Beta"), occ("y", 9, 50, sev=3, text="Alpha")
    assert first_out([a, b], at(10)).key == "y" == first_out([b, a], at(10)).key


def test_standing_alarm_is_not_a_first_out_cause():
    standing = occ("old", -60 * 30)
    assert first_out([standing], at(10)) is None


def test_text_normalization_and_generalization():
    assert normalize_alarm_text("  Guard Door  OPEN! ") == "guard door open"
    assert generalize_alarm_text("Jam at PE12") == generalize_alarm_text("jam at pe13") == "jam at pe#"
    assert normalize_alarm_text(None) == ""


@pytest.mark.parametrize("counts,expected", [
    ({}, None), ({"jam": 1}, None), ({"jam": 2}, "jam"), ({"jam": 3, "elec": 1}, "jam"),
    ({"jam": 2, "elec": 2}, None), ({"jam": 3, "elec": 2, "x": 1}, None), ({"jam": 3, "elec": 2}, "jam"), ({"jam": 6, "elec": 4}, "jam"),
    ({"jam": 0}, None),
])
def test_pick_reason_fixed_rules(counts, expected):
    assert pick_reason(counts) == expected


def test_rate_and_bands():
    os_ = [occ(f"a{i}", i * 10) for i in range(6)]            # 6 in one hour = 1 per 10 min
    k = compute_kpis(os_, T0, T0 + timedelta(hours=1))
    assert (k.activations, k.rate_per_hour, k.rate_per_10min, k.rate_band) == (6, 6.0, 1.0, "acceptable")
    assert rate_band(1.5, 3) == "manageable" and rate_band(2.1, 3) == "over_capacity" and rate_band(0, 0) == "no_data"
    assert compute_kpis([], T0, T0 + timedelta(hours=1)).rate_band == "no_data"
    with pytest.raises(ValueError):
        compute_kpis([], T0, T0)


def test_window_counts_only_activations_inside_it():
    os_ = [occ("in", 5), occ("before", -5), occ("after", 70)]
    assert compute_kpis(os_, T0, T0 + timedelta(hours=1)).activations == 1


def test_flood_starts_over_ten_in_ten_minutes_and_ends_at_five_or_fewer():
    burst = [occ(f"f{i}", 20, i * 20) for i in range(11)]       # 11 alarms in ~3.5 min
    k = compute_kpis(burst + [occ("calm", 50)], T0, T0 + timedelta(hours=1))
    assert len(k.flood_periods) == 1
    p = k.flood_periods[0]
    assert p.peak == 11 and p.start == at(20, 200) and p.end == at(31, 40)
    assert k.peak_10min == 11 and k.flood_minutes > 5 and k.pct_time_in_flood > 0


def test_ten_alarms_is_not_a_flood():
    k = compute_kpis([occ(f"f{i}", 20, i * 20) for i in range(10)], T0, T0 + timedelta(hours=1))
    assert k.flood_periods == () and k.flood_minutes == 0


def test_flood_still_running_at_window_end_is_cut_there():
    burst = [occ(f"f{i}", 55, i * 5) for i in range(12)]
    k = compute_kpis(burst, T0, T0 + timedelta(hours=1))
    assert k.flood_periods[0].end == T0 + timedelta(hours=1)


def test_standing_alarms_active_more_than_a_day_at_window_end():
    os_ = [occ("stuck", -60 * 30), occ("recent", -60 * 3), occ("cleared_old", -60 * 30, cleared=(-60 * 10, 0))]
    k = compute_kpis(os_, T0, T0 + timedelta(hours=1))
    assert [o.key for o in k.standing] == ["stuck"]


def test_chattering_three_in_a_minute_and_bad_actors():
    chat = [occ("flap", 10, s, text="Flapping") for s in (0, 20, 40)]
    slow = [occ("slow", 10 + i * 3) for i in range(3)]            # 3 minutes apart: not chattering
    k = compute_kpis(chat + slow + [occ("once", 40)], T0, T0 + timedelta(hours=1))
    assert [(c.key, c.count) for c in k.chattering] == [("flap", 3)]
    assert [c.key for c in k.top_alarms][:2] == ["flap", "slow"]
    assert k.top_share == 1.0 and k.top_alarms[0].share == pytest.approx(3 / 7)
