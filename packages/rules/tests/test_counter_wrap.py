"""Brief 382: a counter that rolls over is told from a reset by a fixed rule. Synthetic readings."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from rules import signals as sg

T0 = datetime(2026, 12, 1, 6, tzinfo=timezone.utc)
IDEAL = 0.3                                   # 200 a minute
PLAIN = sg.CounterRule()


def step(prev, cur, seconds=60.0, rule=PLAIN, ideal=IDEAL):
    return sg.counter_step(prev, cur, seconds, rule, ideal)


@pytest.mark.parametrize("limit", [999, 9_999, 32_767, 65_535, 99_999, 999_999, 2_147_483_647, 4_294_967_295])
def test_each_known_limit_is_found(limit):
    got = step(limit - 10, 5)
    assert (got.kind, got.parts, got.limit) == ("wrap", 16, limit)


@pytest.mark.parametrize("limit,data_type", [(32_767, "Int16"), (2_147_483_647, "DINT"), (32_767, None)])
def test_a_jump_to_a_negative_number_is_the_same_case(limit, data_type):
    got = step(limit - 10, -limit - 1 + 5, rule=sg.CounterRule(data_type=data_type))
    assert (got.kind, got.parts, got.limit) == ("wrap", 16, limit)


def test_the_data_type_narrows_the_limits():
    assert step(65_530, 5, rule=sg.CounterRule(data_type="UInt16")).limit == 65_535
    assert step(65_530, 5, rule=sg.CounterRule(data_type="Int16")).kind == "reset"
    assert step(32_760, -32_760, rule=sg.CounterRule(data_type="UInt16")).kind == "reset"


@pytest.mark.parametrize("kwargs,why", [
    (dict(prev=500, cur=3), "not_near"),
    (dict(prev=32_700, cur=5, ideal=None), "no_speed"),
    (dict(prev=32_000, cur=5, seconds=1.0), "too_fast"),
])
def test_anything_else_stays_a_reset_and_says_why(kwargs, why):
    got = step(**kwargs)
    assert (got.kind, got.parts, got.why) == ("reset", kwargs["cur"], why)


def test_a_reset_to_a_negative_number_counts_nothing():
    got = step(500, -5)
    assert (got.kind, got.parts) == ("reset", 0)


def test_what_a_person_set_wins():
    assert step(32_700, 5, rule=sg.CounterRule(reset_by_hand=True)).why == "by_hand"
    got = step(49_990, 5, rule=sg.CounterRule(limit=49_999))
    assert (got.kind, got.parts, got.limit) == ("wrap", 15, 49_999)
    # a limit they set needs no closeness, but the parts still have to fit the speed
    assert step(30_000, 5, seconds=7200, rule=sg.CounterRule(limit=49_999)).kind == "wrap"
    assert step(500, 0, seconds=10, rule=sg.CounterRule(limit=49_999)).why == "too_fast"
    assert step(49_990, 5, rule=sg.CounterRule(limit=49_999), ideal=None).kind == "wrap"


def test_a_signed_counter_reset_by_hand_while_negative_does_not_invent_parts():
    got = step(-30_000, 0, seconds=10)
    assert (got.kind, got.parts) == ("reset", 0)


def read(minutes, value):
    return sg.Signal(machine_id="m", role="good_count", ts=T0 + timedelta(minutes=minutes), value=value)


def test_counts_and_does_it_add_up_show_the_wrap():
    values = [read(0, 32_700), read(1, 32_760), read(2, 20), read(3, 30)]
    m = sg.MachineConfig(machine_id="m", ideal_cycle_seconds=IDEAL)
    (c,) = sg.count_periods(values, [m], [(T0, T0 + timedelta(hours=1), None)])
    assert (c.good, c.wraps, c.resets) == (60 + 28 + 10, 1, 0)
    got = sg.add_up(values, T0, T0 + timedelta(hours=1), ideal_cycle_seconds=IDEAL)
    (r,) = got.reasons
    assert (r.kind, r.before, r.after, r.gave, r.limit) == ("wrap", 32_760, 20, 28, 32_767)
    assert got.difference + r.parts == got.counted == c.good


def test_the_settings_of_a_mapped_counter_reach_the_rule():
    class Row:
        def __init__(self, role, params, **kw):
            self.address, self.machine_id, self.role, self.params = role, "00000000-0000-0000-0000-000000000001", role, params
            self.__dict__.update(kw)

    (m,), _ = sg.machine_configs([Row("good_count", {"ideal_cycle_seconds": 0.3}, data_type="Int16"),
                                  Row("reject_count", {}, counter_limit=99, counter_reset_by_hand=False)], "l")
    assert m.good_counter == sg.CounterRule(data_type="Int16")
    assert m.reject_counter == sg.CounterRule(limit=99)


def test_seen_counts_the_wraps_among_the_drops():
    drops = [(32_760, T0, 5, T0 + timedelta(minutes=1)), (300, T0, 2, T0 + timedelta(minutes=2)),
             (32_750, T0, 9, T0 + timedelta(minutes=3))]
    assert sg.wraps_seen(drops, PLAIN, IDEAL) == (32_767, 2, T0 + timedelta(minutes=3))
    assert sg.wraps_seen(drops[1:2], PLAIN, IDEAL) == (None, 0, None)


# every limit, hand resets in between, readings lost: never more parts than were made, all of them when the last
# reading before each wrap was near the limit
@settings(max_examples=400, deadline=None)
@given(st.sampled_from([(999, False), (9_999, False), (32_767, False), (32_767, True), (65_535, False),
                        (999_999, False), (2_147_483_647, True)]),
       st.lists(st.tuples(st.sampled_from(["run", "run", "run", "reset"]), st.integers(1, 90), st.booleans()),
                min_size=1, max_size=60), st.integers(0, 150))
def test_parts_never_exceed_the_true_history(kind, steps, below):
    limit, signed = kind
    modulus = 2 * (limit + 1) if signed else limit + 1
    value, made, t = limit - below, 0, T0
    seen = [(t, value, 0)]
    for what, parts, lost in steps:
        t += timedelta(minutes=1)
        if what == "reset" and 0 <= value < limit * 0.8:          # by hand, well away from the limit
            value = 0
        else:
            made += parts
            value += parts
            if value > limit:
                value -= modulus
        if not lost:
            seen.append((t, value, made))
    readings = [sg.Signal(machine_id="m", role="good_count", ts=ts, value=v) for ts, v, _made in seen]
    m = sg.MachineConfig(machine_id="m", ideal_cycle_seconds=IDEAL,
                         good_counter=sg.CounterRule(data_type="Int16" if signed and limit == 32_767 else None))
    got = sum(c.good for c in sg.count_periods(readings, [m], [(T0, t + timedelta(hours=1), None)]))
    truth = seen[-1][2]
    assert got <= truth
    resets = any(what == "reset" for what, _p, _l in steps)
    if not resets and not any(lost for _w, _p, lost in steps) and limit >= 9_999:
        assert got == truth
