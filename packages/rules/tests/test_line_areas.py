"""Line areas as a filter (brief 346): who is in which area, and numbers per area that add up to the line."""
from datetime import datetime, timedelta, timezone

from rules.kpi import Period, Stop
from rules.line_areas import NOT_IN_AN_AREA, area_numbers, area_scope, split_line

T0 = datetime(2026, 1, 5, tzinfo=timezone.utc)
MACHINES = [f"m{i:02d}" for i in range(14)]
SAVED = [{"id": "a1", "name": "Filling", "machine_ids": MACHINES[0:5]},
         {"id": "a2", "name": "Capping", "machine_ids": MACHINES[5:9]},
         {"id": "a3", "name": "Packing", "machine_ids": MACHINES[9:13]}]       # m13 is in no area


def stop(machine, at_min, minutes, planned=False):
    start = T0 + timedelta(minutes=at_min)
    return Stop(line_id="l", machine_id=machine, start=start, end=start + timedelta(minutes=minutes), planned=planned,
                reason_code=None, reason_text=None)


def run(machine, scrap):
    return Period(line_id="l", machine_id=machine, shift="A", start=T0, end=T0 + timedelta(hours=8),
                  good=100, scrap=scrap, ideal_cycle_seconds=1.0)


def test_split_puts_every_machine_in_exactly_one_group():
    split = split_line(SAVED, MACHINES)
    assert [a.name for a in split.areas] == ["Filling", "Capping", "Packing"]
    assert split.unassigned == ("m13",)
    assert sorted([m for a in split.areas for m in a.machine_ids] + list(split.unassigned)) == MACHINES
    assert split.total == 14


def test_nothing_is_offered_without_approved_areas_or_on_a_short_line():
    assert split_line([], MACHINES) is None
    assert split_line(SAVED, MACHINES[:12]) is None
    assert split_line(SAVED, MACHINES[:13]) is not None
    assert split_line([{"id": "x", "name": "Gone", "machine_ids": ["zz"]}], MACHINES) is None


def test_scope_of_an_area_and_of_the_machines_in_none():
    split = split_line(SAVED, MACHINES)
    packing = area_scope(split, "a3")
    assert (packing.name, len(packing.machine_ids), packing.total) == ("Packing", 4, 14)
    assert packing.holds("m09") and not packing.holds("m00") and not packing.holds(None)
    rest = area_scope(split, NOT_IN_AN_AREA)
    assert rest.holds("m13") and rest.holds(None) and not rest.holds("m09")
    assert area_scope(split, "nope") is None
    assert area_scope(None, "a1") is None


def test_areas_plus_not_in_an_area_add_up_to_the_line():
    stops = [stop("m00", 0, 10), stop("m00", 5, 10), stop("m06", 0, 7), stop("m10", 30, 3.5), stop("m13", 40, 4),
             stop(None, 50, 6), stop("m10", 60, 9, planned=True), stop("elsewhere", 70, 2)]
    periods = [run("m00", 3), run("m06", 2), run("m10", 5), run(None, 11)]
    out = area_numbers(split_line(SAVED, MACHINES), stops, periods, start=T0, end=T0 + timedelta(days=1))
    assert [r.area_id for r in out.areas] == ["a1", "a2", "a3", NOT_IN_AN_AREA]
    for field in ("stops", "downtime_seconds", "scrap", "machines"):
        assert sum(getattr(r, field) for r in out.areas) == getattr(out.line, field), field
    assert (out.line.stops, out.line.downtime_seconds, out.line.scrap) == (7, int((10 + 10 + 7 + 3.5 + 4 + 6 + 2) * 60), 21)
    filling = out.areas[0]
    assert filling.mttr_minutes == 10.0
    assert out.areas[-1].scrap == 11                       # counts kept for the whole line sit in "not in an area"


def test_stops_are_clipped_to_the_window_and_a_quiet_area_has_no_mttr():
    out = area_numbers(split_line(SAVED, MACHINES), [stop("m00", -30, 40)], [], start=T0, end=T0 + timedelta(days=1))
    assert out.areas[0].downtime_seconds == 600
    assert out.areas[1].mttr_minutes is None and out.areas[1].stops == 0
