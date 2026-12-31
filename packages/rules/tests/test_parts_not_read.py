"""Brief 383: parts made while a stretch was not read are kept for what they are. Synthetic counter values."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from rules import signals as sg

T0 = datetime(2026, 10, 5, 16, 0, tzinfo=timezone.utc)
M = sg.MachineConfig(machine_id="m1", line_id="l1", ideal_cycle_seconds=2)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def v(minutes: float, value: int, role: str = "good_count") -> sg.Signal:
    return sg.Signal(machine_id="m1", role=role, ts=at(minutes), value=value)


@dataclass
class Row:
    start: datetime
    end: datetime
    good: int
    reject: int = 0
    at_least: bool = False


GAP = [(at(60), at(72))]


def test_the_counter_moved_in_a_gap():
    readings = [v(0, 41_400), v(50, 41_480), v(72, 41_520), v(90, 41_530)]
    (got,) = sg.unread_parts(readings, [M], GAP)
    assert (got.machine_id, got.role, got.start, got.end, got.parts, got.at_least) == ("m1", "good", at(60), at(72), 40, False)
    hours = sum(c.good for c in sg.count_periods(readings, [M], [(at(0), at(120), None)], GAP))
    assert hours + got.parts == 41_530 - 41_400


def test_a_reset_in_the_gap_says_at_least():
    (got,) = sg.unread_parts([v(50, 500), v(72, 7)], [M], GAP)
    assert (got.parts, got.at_least) == (7, True)
    (none_since,) = sg.unread_parts([v(50, 500), v(72, 0)], [M], GAP)
    assert (none_since.parts, none_since.at_least) == (0, True)


def test_nothing_without_a_gap_or_a_change():
    assert sg.unread_parts([v(50, 1), v(72, 9)], [M], []) == []
    assert sg.unread_parts([v(50, 9), v(72, 9)], [M], GAP) == []


def test_rejects_are_kept_apart():
    got = sg.unread_parts([v(50, 1, "reject_count"), v(72, 4, "reject_count")], [M], GAP)
    assert [(x.role, x.parts) for x in got] == [("reject", 3)]


def test_inside_a_time_or_across_its_edge():
    rows = [Row(at(60), at(72), 40, 2), Row(at(61), at(72), 5, at_least=True)]
    got = sg.parts_not_read(rows, [(at(0), at(480))])
    assert (got["good"], got["reject"], got["at_least"], got["across"]) == (45, 2, True, [])
    assert got["stretches"] == [{"start": at(60).isoformat(), "end": at(72).isoformat(), "good": 45, "reject": 2,
                                 "at_least": True}]
    for window in [(at(0), at(66)), (at(66), at(480))]:           # a shift change inside the gap: neither side
        side = sg.parts_not_read(rows, [window])
        assert (side["good"], side["stretches"], side["across"][0]["good"]) == (0, [], 45)
    assert sg.parts_not_read(rows, [(at(100), at(200))]) is None
    assert sg.parts_not_read(rows, [(at(72), at(200))]) is None    # ended where the time begins


def test_does_it_add_up_with_a_gap_inside_and_one_across():
    readings = [v(0, 10), v(50, 20), v(72, 60), v(90, 65)]
    inside = sg.add_up(readings, at(0), at(120), GAP)
    assert (inside.counted, inside.not_read, inside.difference, inside.reasons) == (15, 40, 55, ())
    across = sg.add_up(readings, at(66), at(120), GAP)           # reading at 66 is the one of 50
    assert (across.counted, across.not_read, across.difference) == (5, 0, 45)
    assert [(r.kind, r.parts) for r in across.reasons] == [("not_read", -40)]
    assert across.difference + sum(r.parts for r in across.reasons) == across.counted + across.not_read
