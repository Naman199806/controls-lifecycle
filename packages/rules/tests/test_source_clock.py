"""Brief 366: is a source's clock wrong? Fixed rule, synthetic measurements."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from rules import source_clock as sc

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)


def m(low, typical=None, *, method="subscription", buckets=40, span=600.0, values=400):
    return {"method": method, "values": values, "buckets": buckets, "span_s": span,
            "low_s": low, "typical_s": low if typical is None else typical}


def run(*steps, start=NOW):
    """Each step is (minutes after start, measurement); the state after the last one."""
    state = None
    for minutes, measured in steps:
        state = sc.judge(state, measured, start + timedelta(minutes=minutes))
    return state


@pytest.mark.parametrize("low, verdict", [(1.5, "ok"), (119, "ok"), (-60, "ok"), (420, "behind"), (-420, "ahead"),
                                          (3600, "behind"), (-3600, "ahead")])
def test_a_steady_difference_is_the_clock(low, verdict):
    state = run((0, m(low, low + 2)))
    assert state["verdict"] == verdict
    if verdict in ("behind", "ahead"):
        assert state["offset_s"] == pytest.approx(low, abs=5)


def test_seven_minutes_behind_is_said_as_about_seven_minutes():
    state = run((0, m(421.0, 422.0)))
    assert (state["verdict"], round(state["offset_s"] / 60)) == ("behind", 7)
    assert state["hint"] is None


def test_an_hour_off_hints_at_the_time_zone():
    assert run((0, m(3601.0)))["hint"] == "zone_or_dst"
    assert run((0, m(-7199.0)))["hint"] == "zone_or_dst"


@pytest.mark.parametrize("measured, reason", [
    (None, "older_collector"),
    (m(420, buckets=3), "too_few"),
    (m(420, span=60.0), "too_few"),                    # a burst of late values is not five minutes of listening
    (m(None, buckets=0, values=0, span=0.0), "too_few"),
    (m(30, 400), "uneven"),                            # values arrive in batches: the delay, not the clock
    (m(420, method="query"), "history"),               # a historian read: old values are expected
    (m(0, method="none"), "collector_time"),
])
def test_cannot_tell_is_never_fine(measured, reason):
    state = run((0, measured))
    assert (state["verdict"], state["reason"], state["offset_s"]) == ("cannot_tell", reason, None)


def test_a_time_from_the_future_is_ahead_however_late_it_came():
    assert run((0, m(-900, -600, method="query")))["verdict"] == "ahead"
    assert run((0, m(-900, -300)))["verdict"] == "ahead"                 # uneven, but never earlier than it happened


def test_an_hour_that_changes_while_we_watch_is_jumping():
    state = run((0, m(1)), (10, m(3601)))
    assert (state["verdict"], state["hint"]) == ("jumping", "zone_or_dst")


def test_a_clock_that_keeps_moving_is_jumping():
    assert run((0, m(200)), (30, m(400)), (60, m(600)))["verdict"] == "jumping"


def test_a_clock_that_started_being_wrong_once_is_named_behind():
    assert run((0, m(1)), (10, m(420)))["verdict"] == "behind"


def test_a_clock_that_was_set_right_is_ok_again():
    assert run((0, m(420)), (10, m(1)))["verdict"] == "ok"


def test_changes_older_than_a_day_are_forgotten():
    assert run((0, m(200)), (30, m(400)), (60, m(600)), (26 * 60, m(600)))["verdict"] == "behind"


def test_the_last_reading_stands_for_a_day_while_nothing_can_be_told():
    quiet = m(None, buckets=0, values=0, span=0.0)
    state = run((0, m(420)), (60, quiet))
    assert (state["verdict"], state["offset_s"], state["measured_at"]) == ("behind", 420, NOW.isoformat())
    assert run((0, m(420)), (25 * 60, quiet))["verdict"] == "cannot_tell"


def test_an_older_collector_after_a_newer_one_forgets_the_old_verdict():
    assert run((0, m(420)), (1, None))["verdict"] == "cannot_tell"


def test_wrong_means_flagged():
    assert [sc.wrong(v) for v in ("behind", "ahead", "jumping", "ok", "cannot_tell")] == [True, True, True, False, False]


# ---- the order of two machines in time ----------------------------------------------------------

def test_order_is_not_certain_when_clocks_differ_by_more_than_the_gap():
    a, b = NOW, NOW + timedelta(seconds=100)
    assert sc.order_uncertain(a, 0.0, b, 420.0)
    assert not sc.order_uncertain(a, 0.0, a + timedelta(minutes=10), 420.0)
    assert not sc.order_uncertain(a, 420.0, b, 420.0)              # the same clock: the order between them holds
    assert not sc.order_uncertain(a, None, b, None)


def test_data_health_says_it_on_the_machines_state_and_marks_the_kpis():
    from rules import data_quality as dq

    state = dq.SignalSpec("plc/State", "m1", "run_state", "Filler")
    data = {state.address: [dq.Sample(NOW - timedelta(minutes=5), 1)]}
    said = dq._wrong_clocks([_fact("behind", 420)])
    got = dq.assess([state], data, start=NOW - timedelta(hours=1), end=NOW, now=NOW, wrong_clocks=said)
    finding = next(f for f in got.findings if f.code == "source_clock")
    assert finding.severity == "problem" and "behind by about 7 min" in finding.detail and "NTP" in finding.detail
    assert got.machine_kpis["m1"]["availability"].status == "check"


def test_a_corrected_clock_is_a_note_and_a_right_one_is_not_said():
    from rules import data_quality as dq

    assert dq._wrong_clocks([_fact("behind", 421, corrected=420)])[0][2] == "note"
    assert dq._wrong_clocks([_fact("ok", 1), _fact("cannot_tell", None)]) == []


def _fact(verdict, offset, corrected=None):
    from types import SimpleNamespace

    return SimpleNamespace(label="Wrapper PLC", addresses=("plc/State",), verdict=verdict, offset_s=offset,
                           hint=None, corrected_s=corrected)


# ---- the correction --------------------------------------------------------------------------------

def test_a_correction_moves_times_from_its_date_only():
    fix = sc.Correction(seconds=420, from_ts=NOW)
    assert fix.apply(NOW - timedelta(seconds=1)) == NOW - timedelta(seconds=1)
    assert fix.apply(NOW) == NOW + timedelta(minutes=7)
    ahead = sc.Correction(seconds=-420, from_ts=NOW)
    assert ahead.apply(NOW + timedelta(minutes=10)) == NOW + timedelta(minutes=3)


def test_a_correction_that_ended_leaves_later_times_alone_and_can_be_read_back():
    fix = sc.Correction(seconds=420, from_ts=NOW, until_ts=NOW + timedelta(hours=1))
    for own in (NOW - timedelta(hours=1), NOW, NOW + timedelta(minutes=30), NOW + timedelta(hours=2)):
        assert fix.invert(fix.apply(own)) == own
    assert fix.apply(NOW + timedelta(hours=1)) == NOW + timedelta(hours=1)


@pytest.mark.parametrize("seconds", [0, 30, 27 * 3600, -27 * 3600])
def test_a_correction_has_limits(seconds):
    with pytest.raises(ValueError):
        sc.check_correction(seconds, NOW, now=NOW)


def test_a_correction_cannot_start_long_ago_or_in_the_future():
    with pytest.raises(ValueError):
        sc.check_correction(420, NOW - timedelta(days=15), now=NOW)
    with pytest.raises(ValueError):
        sc.check_correction(420, NOW + timedelta(hours=2), now=NOW)
    sc.check_correction(420, NOW - timedelta(days=13), now=NOW)
