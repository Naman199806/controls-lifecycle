"""Input checks (brief 153): fixed rules that flag an entry that looks wrong before it bends MTTR or the impact
number. One test (or more) per rule on synthetic data, plus "no history"."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from rules import impact
from rules import input_checks as ic

UTC = timezone.utc
T0 = datetime(2026, 11, 2, 6, 0, tzinfo=UTC)


def hist(minutes, machine="filler", every_h=6, start=T0 - timedelta(days=40)):
    """A synthetic stop history: one stop every ``every_h`` hours, never overlapping."""
    out = []
    for i, m in enumerate(minutes):
        s = start + timedelta(hours=every_h * i)
        out.append(ic.HistoryStop(ref=f"h{i}", machine=machine, start=s, end=s + timedelta(minutes=m)))
    return out


def stop(ref="new", start=T0, minutes=30.0, machine="filler", **kw):
    end = None if minutes is None else start + timedelta(minutes=minutes)
    return ic.StopIn(ref=ref, start=start, end=end, machine=machine, **kw)


def rules_of(flags, ref=None):
    return sorted(f.rule for f in flags if ref is None or f.ref == ref)


# ---- stop longer than the line's 99th percentile or 8 hours ---------------------------------------

def test_900_minutes_typed_instead_of_90_is_longer_than_any_stop():
    h = hist([10, 20, 30, 45, 60, 90, 120, 150, 180, 210] * 3)
    r = ic.check_stops([stop(minutes=900)], line_id="L", history=h)
    [f] = [f for f in r.flags if f.rule == "stop_too_long"]
    assert f.message == ("900 min is longer than any stop on this line (max 210). It is also more than 8 hours "
                         "(480 min).")
    assert f.numbers["minutes"] == 900 and f.numbers["history_max"] == 210 and f.numbers["history_stops"] == 30
    assert f.numbers["p99"] == 210 and f.numbers["limit_minutes"] == 480
    assert f.kind == "stop" and f.source and "99th percentile" in f.source


def test_normal_stop_is_not_flagged():
    h = hist([10, 20, 30, 45, 60, 90, 120, 150, 180, 210] * 3)
    r = ic.check_stops([stop(minutes=90)], line_id="L", history=h)
    assert r.flags == []


def test_p99_not_max_when_history_is_big():
    mins = [10.0] * 297 + [100.0, 200.0, 300.0]                    # 300 stops: p99 is rank 297 = 10
    r = ic.check_stops([stop(minutes=150)], line_id="L", history=hist(mins, every_h=3))
    [f] = r.flags
    assert f.rule == "stop_too_long" and f.numbers["p99"] == 10 and f.numbers["history_max"] == 300
    assert f.message == "150 min is above the 99th percentile of this line's 300 stops (10 min)."


def test_eight_hours_applies_with_no_history():
    r = ic.check_stops([stop(minutes=600)], line_id="L", history=[])
    [f] = r.flags
    assert f.rule == "stop_too_long" and f.message == "600 min is more than 8 hours (480 min)."
    assert f.numbers["history_stops"] == 0 and "p99" not in f.numbers
    assert any("needs 20" in n for n in r.notes)


def test_no_history_short_stop_passes_with_a_note():
    r = ic.check_stops([stop(minutes=45)], line_id="L", history=[])
    assert r.flags == [] and r.notes and "99th-percentile" in r.notes[0]


def test_the_entry_is_not_its_own_history():
    """An imported row is in the line's history: it is compared with the other stops, not with itself."""
    h = hist([10, 20, 30, 45, 60, 90, 120, 150, 180, 210] * 3)
    big = ic.HistoryStop(ref="row9", machine="filler", start=T0, end=T0 + timedelta(minutes=900))
    r = ic.check_stops([stop(ref="row9", minutes=900)], line_id="L", history=[*h, big])
    f = next(f for f in r.flags if f.rule == "stop_too_long")
    assert f.numbers["history_max"] == 210 and f.numbers["history_stops"] == 30
    assert "stop_overlap" not in rules_of(r.flags)


# ---- overlap on the same machine ------------------------------------------------------------------

def test_overlap_with_a_stop_on_the_same_machine():
    h = hist([10] * 25)
    other = ic.HistoryStop(ref="ev-7", machine="filler", start=T0 - timedelta(minutes=20),
                           end=T0 + timedelta(minutes=10), label="row 7")
    r = ic.check_stops([stop(minutes=30)], line_id="L", history=[*h, other])
    [f] = r.flags
    assert f.rule == "stop_overlap" and f.numbers["overlap_minutes"] == 10
    assert f.numbers["other_ref"] == "ev-7"
    assert f.message == ("It overlaps another stop on the same machine (row 7, 05:40 to 06:10 UTC) by 10 min.")


def test_no_overlap_on_another_machine_or_back_to_back():
    other = ic.HistoryStop(ref="x", machine="capper", start=T0, end=T0 + timedelta(minutes=30))
    before = ic.HistoryStop(ref="y", machine="filler", start=T0 - timedelta(minutes=30), end=T0)
    r = ic.check_stops([stop(minutes=30)], line_id="L", history=[other, before])
    assert "stop_overlap" not in rules_of(r.flags)


def test_overlap_inside_the_same_batch():
    a = stop(ref="a", minutes=30)
    b = stop(ref="b", start=T0 + timedelta(minutes=15), minutes=30)
    r = ic.check_stops([a, b], line_id="L", history=[])
    assert rules_of(r.flags, "a") == ["stop_overlap"] and rules_of(r.flags, "b") == ["stop_overlap"]


# ---- machine of another line ----------------------------------------------------------------------

def test_machine_of_another_line():
    s = stop(machine_name="Filler 1", machine_line_id="L2", machine_line="Line 2")
    r = ic.check_stops([s], line_id="L1", line="Line 3", history=[])
    [f] = r.flags
    assert f.rule == "stop_other_line"
    assert f.message == "Filler 1 is a machine of Line 2, not Line 3."
    assert f.numbers == {"machine": "Filler 1", "machine_line": "Line 2", "line": "Line 3"}


def test_machine_of_this_line_is_fine():
    s = stop(machine_name="Filler 1", machine_line_id="L1", machine_line="Line 3")
    assert ic.check_stops([s], line_id="L1", line="Line 3", history=[]).flags == []


# ---- end before start -----------------------------------------------------------------------------

def test_stop_end_before_start_skips_the_other_stop_rules():
    s = ic.StopIn(ref="x", start=T0, end=T0 - timedelta(minutes=5), machine="filler")
    r = ic.check_stops([s], line_id="L", history=[])
    [f] = r.flags
    assert f.rule == "end_before_start" and f.numbers["minutes"] == -5
    assert f.message == "It ends 5 min before it starts (start 2026-11-02 06:00, end 05:55 UTC)."


def test_count_end_before_start():
    c = ic.CountIn(ref="c", machine="filler", start=T0, end=T0 - timedelta(hours=1), count=100)
    [f] = ic.check_counts([c], rated_cycle_seconds={"filler": 1.0}).flags
    assert f.rule == "end_before_start" and f.kind == "count"


def test_stop_without_end_is_not_checked_for_length():
    r = ic.check_stops([stop(minutes=None)], line_id="L", history=hist([10] * 30))
    assert r.flags == []


# ---- process readings -----------------------------------------------------------------------------

def readings_hist(values, start=T0 - timedelta(days=30)):
    return [ic.HistoryReading(ts=start + timedelta(hours=i), value=v) for i, v in enumerate(values)]


def test_reading_outside_4_robust_sd():
    vals = [80.0, 81.0, 79.0, 80.5, 79.5] * 10                     # median 80, MAD 0.5, robust sd 0.7413
    p = ic.ParameterHistory(parameter="Bowl temp", unit="degC", values=readings_hist(vals))
    r = ic.check_readings([ic.ReadingIn(ref="r1", parameter="Bowl temp", ts=T0, value=8.0)], {"Bowl temp": p})
    [f] = r.flags
    assert f.rule == "reading_outlier" and f.kind == "reading"
    assert f.numbers["median"] == 80 and f.numbers["mad"] == 0.5 and f.numbers["robust_sd"] == 0.74
    assert f.numbers["robust_z"] == -97.1 and f.numbers["samples"] == 50
    assert f.message == ("8 degC is 97.1 robust standard deviations below the median of Bowl temp's last 90 days "
                         "(80 degC, 50 readings); the limit is 4.")
    assert "MAD" in f.source


def test_reading_inside_the_band_passes():
    vals = [80.0, 81.0, 79.0, 80.5, 79.5] * 10
    p = ic.ParameterHistory(parameter="T", unit="degC", values=readings_hist(vals))
    assert ic.check_readings([ic.ReadingIn("r", "T", T0, 82.5)], {"T": p}).flags == []


def test_only_the_last_90_days_count():
    old = readings_hist([500.0] * 40, start=T0 - timedelta(days=200))
    new = readings_hist([80.0, 81.0, 79.0] * 10)
    p = ic.ParameterHistory(parameter="T", unit="degC", values=[*old, *new])
    [f] = ic.check_readings([ic.ReadingIn("r", "T", T0, 500.0)], {"T": p}).flags
    assert f.numbers["samples"] == 30 and f.numbers["median"] == 80


def test_reading_physical_limit_absolute_zero_with_no_history():
    r = ic.check_readings([ic.ReadingIn("r", "T", T0, -300.0, unit="°C")], {})
    [f] = r.flags
    assert f.rule == "reading_physical" and f.numbers["limit"] == -273.15
    assert f.message == "-300 °C is below -273.15 °C, which is physically impossible (absolute zero)."
    assert any("no history" in n for n in r.notes)


def test_reading_percent_above_100_and_explicit_limits():
    [f] = ic.check_readings([ic.ReadingIn("r", "Fill level", T0, 140.0, unit="%")], {}).flags
    assert f.rule == "reading_physical" and f.numbers["limit"] == 100
    p = ic.ParameterHistory(parameter="Speed", unit="bpm", values=[], phys_min=0, phys_max=600,
                            limits_source="Filler 1 nameplate: 600 bpm max")
    [g] = ic.check_readings([ic.ReadingIn("r", "Speed", T0, 900.0)], {"Speed": p}).flags
    assert g.rule == "reading_physical" and g.source == "Filler 1 nameplate: 600 bpm max"


def test_flat_history_cannot_judge_spread():
    p = ic.ParameterHistory(parameter="SP", unit="bar", values=readings_hist([4.0] * 30))
    r = ic.check_readings([ic.ReadingIn("r", "SP", T0, 4.5)], {"SP": p})
    assert r.flags == [] and any("no spread" in n for n in r.notes)


def test_too_little_reading_history():
    p = ic.ParameterHistory(parameter="T", unit="degC", values=readings_hist([80.0, 81.0, 300.0]))
    r = ic.check_readings([ic.ReadingIn("r", "T", T0, 900.0)], {"T": p})
    assert r.flags == [] and any("needs 20" in n for n in r.notes)


# ---- production count above the rated rate --------------------------------------------------------

def test_count_above_rated_rate():
    c = ic.CountIn(ref="c", machine="filler", start=T0, end=T0 + timedelta(hours=1), count=4500)
    [f] = ic.check_counts([c], rated_cycle_seconds={"filler": 1.0}).flags   # 3600 parts/hour max
    assert f.rule == "count_above_rated" and f.numbers["max_parts"] == 3600 and f.numbers["rated_per_hour"] == 3600
    assert f.message == ("4500 parts in 60 min is more than the machine's rated rate allows (3600 per hour: at most "
                         "3600 in 60 min).")


def test_count_at_rated_rate_passes_and_own_cycle_wins():
    c = ic.CountIn(ref="c", machine="filler", start=T0, end=T0 + timedelta(hours=1), count=3600)
    assert ic.check_counts([c], rated_cycle_seconds={"filler": 1.0}).flags == []
    own = ic.CountIn(ref="d", machine="x", start=T0, end=T0 + timedelta(hours=1), count=2000,
                     ideal_cycle_seconds=2.0)
    [f] = ic.check_counts([own], rated_cycle_seconds={}).flags
    assert f.numbers["max_parts"] == 1800


def test_count_with_no_rated_rate_is_noted_not_flagged():
    c = ic.CountIn(ref="c", machine="filler", start=T0, end=T0 + timedelta(hours=1), count=10**6)
    r = ic.check_counts([c], rated_cycle_seconds={})
    assert r.flags == [] and any("rated rate" in n for n in r.notes)


# ---- the report and the before-save sentence --------------------------------------------------------

def test_every_flag_names_its_rule_and_numbers():
    s = ic.StopIn(ref="x", start=T0, end=T0 + timedelta(minutes=900), machine="filler")
    for f in ic.check_stops([s], line_id="L", history=[]).flags:
        assert f.rule in ic.RULES and f.numbers and f.source and f.rule_label == ic.RULES[f.rule]


def test_before_save_sentence():
    h = hist([10, 20, 30, 45, 60, 90, 120, 150, 180, 210] * 3)
    f = next(f for f in ic.check_stops([stop(minutes=900)], line_id="L", history=h).flags)
    assert ic.before_save_text(f) == (
        "This looks unusual: 900 min is longer than any stop on this line (max 210). It is also more than 8 hours "
        "(480 min). Save anyway or fix it.")
    over = ic.InputFlag("x", "stop", "stop_overlap", "It overlaps another stop.", {"overlap_minutes": 1}, "s")
    assert ic.before_save_text(over) == "This looks unusual: it overlaps another stop. Save anyway or fix it."


def test_report_counts_rows_and_is_deterministic():
    h = hist([10] * 30)
    a = ic.check_stops([stop(ref="a", minutes=900), stop(ref="b", start=T0 + timedelta(days=1), minutes=5)],
                       line_id="L", history=h)
    b = ic.check_stops([stop(ref="a", minutes=900), stop(ref="b", start=T0 + timedelta(days=1), minutes=5)],
                       line_id="L", history=h)
    assert a == b and a.checked == 2 and a.flagged_refs == ["a"] and a.method == ic.METHOD_VERSION


# ---- brief 140's impact rule counts the excluded rows ------------------------------------------------

def test_impact_check_counts_excluded_rows():
    base = impact.ImpactWindow(date(2026, 10, 1), date(2026, 10, 30))
    pilot = impact.ImpactWindow(date(2026, 10, 31), date(2026, 11, 29))
    res = impact.compute(baseline=base, pilot=pilot, stops=[])
    starts = [datetime(2026, 10, 5, tzinfo=UTC), datetime(2026, 11, 3, tzinfo=UTC),
              datetime(2026, 11, 4, tzinfo=UTC), datetime(2025, 1, 1, tzinfo=UTC)]
    out = ic.with_exclusions(res, excluded_starts=starts)
    chk = out.checks[-1]
    assert chk.key == "input_checks" and chk.ok is False and chk.blocking is False
    assert chk.message == ("1 stop(s) in the baseline and 2 in the pilot were excluded by a person after input "
                           "checks and are left out of every number.")
    assert ic.with_exclusions(res, excluded_starts=[]).checks[-1].ok is True
    assert len(out.checks) == len(res.checks) + 1


def test_rules_cite_a_source():
    assert set(ic.RULES) == {"stop_too_long", "stop_overlap", "stop_other_line", "reading_outlier",
                             "reading_physical", "count_above_rated", "end_before_start"}
    assert all(ic.SOURCES[k] for k in ic.RULES)


@pytest.mark.parametrize("unit,low,high", [("°C", -273.15, None), ("degF", -459.67, None), ("K", 0, None),
                                           ("%", 0, 100), ("psia", 0, None), ("s", 0, None), ("bar", None, None)])
def test_unit_limits(unit, low, high):
    lo, hi, _ = ic.physical_limits(unit)
    assert (lo, hi) == (low, high)
