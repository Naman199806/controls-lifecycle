from datetime import timedelta

from plantsim import LineSpec, simulate


def test_same_seed_same_shift():
    a, b = simulate(LineSpec(seed=5)), simulate(LineSpec(seed=5))
    assert a.to_json() == b.to_json() and a.events == b.events
    assert simulate(LineSpec(seed=6)).to_json() != a.to_json()


def test_shift_is_covered_without_gaps_and_stops_are_long_enough():
    g = simulate(LineSpec(seed=2, hours=8))
    assert g.segments[0].start == g.start and g.segments[-1].end == g.end
    assert all(a.end == b.start for a, b in zip(g.segments, g.segments[1:]))
    assert all(s.seconds >= 150 for s in g.stops if s.end < g.end)
    assert 10 <= len(g.stops) <= 40 and 0.6 < g.availability < 0.95


def test_counts_follow_run_time_and_match_the_last_tick():
    g = simulate(LineSpec(seed=3))
    good, reject = g.totals["good"], g.totals["reject"]
    assert abs(reject / (good + reject) - 0.02) < 0.002
    last = [e for e in g.events if e.kind == "count" and e.good is not None][-1]
    assert (last.ts, last.good) == (g.end, good)
    goods = [e.good for e in g.events if e.kind == "count"]
    assert goods == sorted(goods)                      # a counter never goes down on its own


def test_state_events_carry_the_fault_code_and_the_run_clears_it():
    g = simulate(LineSpec(seed=4))
    states = [e for e in g.events if e.kind == "state"]
    assert states[0].state_code == 1 and states[0].fault_code == ""
    faults = [s for s in g.stops if s.state == "faulted"]
    assert faults and {e.fault_code for e in states if e.state_code == 3} == {s.reason_code for s in faults}
    assert all(e.fault_code == "" for e in states if e.state_code == 1)


def test_ticks_are_never_further_apart_than_the_tick_interval():
    g = simulate(LineSpec(seed=7, tick_minutes=4))
    ts = [e.ts for e in g.events if e.kind == "count"]
    assert max(b - a for a, b in zip(ts, ts[1:])) <= timedelta(minutes=4)


def test_faults_raise_alarms_that_clear_with_the_stop():
    g = simulate(LineSpec(seed=4))
    faults = [s for s in g.stops if s.state == "faulted"]
    assert len([a for a in g.alarms if a.code in {s.reason_code for s in faults}]) >= len(faults)
    assert g.alarms_active_at(g.end) == 0
