"""Test on one machine (brief 374): a good run, one run per fault, an unseen stop, an outage, no stop. Synthetic data."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

from rules.machine_test import Limits, Observed, Tap, judge, limits_for

T0 = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
END = T0 + timedelta(minutes=120)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


STOPS = [(at(20), at(25)), (at(70), at(73))]
# 60 parts a minute while running, one counter reading every 5 s
COUNTS = []
_n = 0
for _i in range(1, 1441):
    _t = T0 + timedelta(seconds=5 * _i)
    if not any(a < _t <= b for a, b in STOPS):
        _n += 5
    COUNTS.append((_t, float(_n)))


def _count_at(t):
    return int([v for ts, v in COUNTS if ts <= t][-1])


STATES = [(T0, "running")] + [x for a, b in STOPS for x in ((a, "stopped"), (b, "running"))]
ARRIVALS = [(ts, ts + timedelta(seconds=1)) for ts, _ in COUNTS]
GOOD = Observed(stops=STOPS, states=STATES, counts=COUNTS, reading=[(T0, END)], arrivals=ARRIVALS)


def taps(stops=STOPS, *, start=at(1), end=at(110)):
    out = [Tap("counter_start", start, _count_at(start))]
    for a, b in stops:
        out += [Tap("stopped", a + timedelta(seconds=3)), Tap("running", b + timedelta(seconds=4))]
    return out + [Tap("counter_end", end, _count_at(end))]


def run(obs=GOOD, t=None, limits=Limits(), end=END):
    return judge(limits, T0, end, taps() if t is None else t, obs)


def line(r, key):
    return next(x for x in r.lines if x.key == key)


def test_a_good_run_passes_and_a_skipped_cable_is_not_tried():
    r = run()
    assert r.overall == "pass", r.lines
    assert line(r, "outage").verdict == "not_tried"
    assert (line(r, "stops_seen").theirs, line(r, "stops_seen").ours) == (2, 2)
    assert line(r, "parts").theirs == line(r, "parts").ours
    assert [p.ok for p in r.stops] == [True, True]


def test_the_limit_is_the_plc_cycle_when_it_is_slower_than_ten_seconds():
    assert limits_for(120, 1).stop_s == 10 and limits_for(120, 30).stop_s == 30
    late = [Tap("stopped", at(20) + timedelta(seconds=25)), Tap("running", at(25) + timedelta(seconds=25))]
    obs = replace(GOOD, stops=STOPS[:1])
    assert line(run(obs, late), "stops_seen").verdict == "fail"
    assert line(run(obs, late, limits_for(120, 30)), "stops_seen").verdict == "pass"


def test_wrong_state_value():
    states = [(T0, "running")] + [(t, None) for a, b in STOPS for t in (a, b)]
    r = run(replace(GOOD, stops=[], states=states))
    assert (line(r, "stops_seen").verdict, line(r, "stops_seen").cause) == ("fail", "state_value")
    assert r.overall == "fail"


def test_wrong_machine():
    other = [(at(40), at(48))]
    r = run(replace(GOOD, stops=other, states=[(T0, "running"), (at(40), "stopped"), (at(48), "running")]))
    assert line(r, "stops_seen").cause == "wrong_machine"
    assert line(r, "stops_unseen").cause == "wrong_machine"


def test_slow_clock():
    off = timedelta(seconds=-90)
    obs = replace(GOOD, stops=[(a + off, b + off) for a, b in STOPS], arrivals=[(ts + off, got) for ts, got in ARRIVALS])
    r = run(obs)
    assert line(r, "stops_seen").cause == "slow_clock"
    assert (line(r, "clock").verdict, line(r, "clock").ours) == ("fail", 91.0)


def test_counter_that_resets():
    counts = [(ts, v if ts < at(60) else v - _count_at(at(60))) for ts, v in COUNTS]
    t = taps()
    t[-1] = Tap("counter_end", at(110), _count_at(at(110)) - _count_at(at(60)))     # the machine's counter restarted too
    r = run(replace(GOOD, counts=counts), t)
    assert (line(r, "parts").verdict, line(r, "parts").cause) == ("fail", "counter_reset")


def test_a_stop_they_did_not_see_fails_that_line_only():
    obs = replace(GOOD, stops=[*STOPS, (at(90), at(92))])
    r = run(obs)
    assert line(r, "stops_unseen").verdict == "fail" and line(r, "stops_seen").verdict == "pass"
    assert (line(r, "stops_unseen").theirs, line(r, "stops_unseen").ours) == (2, 3)
    assert r.overall == "fail"


def test_no_stop_at_all_cannot_say():
    r = run(replace(GOOD, stops=[]), taps([]))
    assert line(r, "stops_seen").verdict == line(r, "stops_unseen").verdict == "cannot_say"
    assert r.overall == "cannot_say"


def test_the_cable_pulled_and_nothing_lost_then_something_lost():
    cable = [Tap("cable_out", at(40)), Tap("cable_in", at(45))]
    late = [(ts, max(got, at(45.2)) if at(40) <= ts < at(45) else got) for ts, got in ARRIVALS]
    r = run(replace(GOOD, arrivals=late), taps() + cable)
    assert (line(r, "outage").verdict, line(r, "outage").theirs, line(r, "outage").ours) == ("pass", 5.0, 0.0)
    assert r.overall == "pass", r.lines
    r = run(replace(GOOD, gaps=[(at(40), at(45))], arrivals=late), taps() + cable)
    assert (line(r, "outage").verdict, line(r, "outage").ours, line(r, "outage").cause) == ("fail", 5.0, "lost_values")
    # a pull that changed nothing we can see proves nothing
    assert line(run(t=taps() + cable), "outage").reason == "no_effect"


def test_too_short_a_run_never_passes_and_an_undo_takes_a_tap_back():
    r = judge(Limits(), T0, at(20), [], GOOD)
    assert r.overall != "pass" and all(x.verdict != "pass" for x in r.lines)
    t = taps() + [Tap("stopped", at(100)), Tap("undo", at(100.1))]
    assert line(run(t=sorted(t, key=lambda x: x.at)), "stops_seen").theirs == 2


def test_nothing_is_changed_to_make_it_pass():
    obs = replace(GOOD, stops=[])
    before = (list(obs.states), list(obs.counts))
    run(obs)
    assert (list(obs.states), list(obs.counts)) == before
