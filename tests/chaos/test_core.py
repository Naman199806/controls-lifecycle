"""The drills' own logic (brief 305), with no Docker and no network: counting against the plant's truth, verdicts, report."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import core

T0 = datetime(2027, 1, 1, tzinfo=timezone.utc)


def at(s: float) -> datetime:
    return T0 + timedelta(seconds=s)


def truth(n: int) -> list:
    return [(k, at(k)) for k in range(1, n + 1)]


def test_every_reading_once_is_clean():
    c = core.compare(truth(5), truth(5))
    assert (c.published, c.stored, c.lost, c.duplicated, c.wrong_time) == (5, 5, [], [], [])
    assert c.data_lost == 0


def test_missing_and_repeated_readings_are_named():
    stored = [(1, at(1)), (2, at(2)), (2, at(2.5)), (4, at(4)), (5, at(9))]
    c = core.compare(truth(5), stored)
    assert c.lost == [3]
    assert c.duplicated == [2]
    assert c.wrong_time == [5]
    assert c.data_lost == 1


def test_readings_while_the_pc_was_off_are_counted_apart_not_as_lost():
    stored = [r for r in truth(10) if r[0] not in (4, 5, 6)]
    c = core.compare(truth(10), stored, unobserved=(at(3.5), at(6.5)))
    assert c.unobserved == [4, 5, 6] and c.lost == []


def test_a_gap_outside_the_off_window_is_still_lost():
    stored = [r for r in truth(10) if r[0] not in (2, 5)]
    c = core.compare(truth(10), stored, unobserved=(at(3.5), at(6.5)))
    assert c.unobserved == [5] and c.lost == [2]


def test_a_reading_nobody_published_is_reported():
    c = core.compare(truth(2), truth(2) + [(99, at(99))])
    assert c.unknown == [99] and c.data_lost == 0 and not c.exactly_once


def test_recovery_over_two_minutes_fails_unless_it_is_a_recorded_gap():
    r = core.DrillResult("api_restart", "API restart")
    r.check(core.RECOVER, False, "240 s")
    assert r.status(r.checks[0]) == "fail" and r.failed

    r = core.DrillResult("network_drop", "Network drop")
    r.check(core.RECOVER, False, "240 s")
    assert r.status(r.checks[0]) == "known gap" and not r.failed


def test_a_known_gap_never_excuses_lost_data():
    assert all(name != core.NO_LOSS for _, name in core.KNOWN_GAPS)


def test_a_drill_that_ran_no_checks_has_not_passed():
    assert core.DrillResult("x", "x").failed


def test_report_has_one_row_per_drill_with_times_and_loss():
    a = core.DrillResult("api_restart", "API restart", detect_s=12.4, recover_s=31.0, published=900, lost=0, duplicated=0)
    a.check(core.NO_LOSS, True, "900 of 900")
    b = core.DrillResult("network_drop", "Network drop", detect_s=305, recover_s=250, published=4000, lost=0, duplicated=0)
    b.check(core.RECOVER, False, "250 s")
    md = core.markdown([a, b])
    assert "| API restart | 12 s | 31 s | 0 | 0 |" in md
    assert "| Network drop | 5 min 5 s | 4 min 10 s | 0 | 0 |" in md
    assert "KNOWN GAP" in md and core.KNOWN_GAPS[("network_drop", core.RECOVER)] in md
    assert "SIMULATED" in md


def test_result_survives_a_round_trip_to_json():
    r = core.DrillResult("clock_skew", "Clock skew", detect_s=70)
    r.check(core.NO_LOSS, True, "all")
    assert core.DrillResult.from_json(r.to_json()) == r


def test_caught_up_after_a_power_cut_counts_from_the_first_reading_the_pc_took():
    # power back at 3.5; the PC needs until 6 to boot and connect, so 4 and 5 can never be read
    stored = [r for r in truth(10) if r[0] not in (4, 5)]
    assert core.caught_up(truth(10), stored, at(10), at(3.5), booted=True)
    assert not core.caught_up(truth(10), stored, at(10), at(3.5))          # any other drill: 4 and 5 are missing


def test_caught_up_after_a_power_cut_still_sees_a_gap_once_the_pc_is_back():
    stored = [r for r in truth(10) if r[0] not in (4, 5, 8)]
    assert not core.caught_up(truth(10), stored, at(10), at(3.5), booted=True)


def test_not_caught_up_while_nothing_new_arrives():
    assert not core.caught_up(truth(10), truth(3), at(10), at(3.5), booted=True)


def test_the_clock_file_is_replaced_not_written_in_place(tmp_path, monkeypatch):
    """libfaketime reads it on every clock call, and can end the process when it changes under the read."""
    f = tmp_path / "faketime"
    f.write_text("+0\n")
    seen, real = [], os.replace

    def replace(src, dst):
        seen.append((f.read_text(), Path(src).read_text()))
        real(src, dst)

    monkeypatch.setattr(core.os, "replace", replace)
    core.set_clock(f, "+600s")
    assert seen == [("+0\n", "+600s\n")]          # the old file stood complete until the new one was
    assert f.read_text() == "+600s\n"


def test_readings_inside_a_recorded_gap_are_named_not_lost_and_outside_it_still_lost():
    stored = [r for r in truth(10) if r[0] not in (2, 5, 6)]
    c = core.compare(truth(10), stored, gaps=[(at(4.5), at(6.5))])
    assert c.gapped == [5, 6] and c.lost == [2] and not c.exactly_once
    assert core.compare(truth(10), [r for r in truth(10) if r[0] not in (5, 6)], gaps=[(at(4.5), at(6.5))]).exactly_once

