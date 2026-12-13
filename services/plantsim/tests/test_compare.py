from datetime import datetime, timedelta, timezone

from plantsim.compare import (StoredStop, TrueStop, availability, check_count, check_stops, compare_stops)

T0 = datetime(2026, 3, 10, 6, 0, tzinfo=timezone.utc)


def at(m):
    return T0 + timedelta(minutes=m)


def truth():
    return [TrueStop(at(10), at(15), "F12"), TrueStop(at(40), at(45), None), TrueStop(at(100), at(104), "S01")]


def stored(*rows):
    return [StoredStop(at(a), at(b), c) for a, b, c in rows]


def test_exact_match_is_ok():
    c = compare_stops(truth(), stored((10, 15, "F12"), (40, 45, None), (100, 104, "S01")))
    assert c.ok and c.matched == 3


def test_lost_stop_is_reported():
    c = compare_stops(truth(), stored((10, 15, "F12"), (100, 104, "S01")))
    assert not c.ok and len(c.lost) == 1 and "06:40" in c.lost[0]


def test_duplicate_stop_is_reported():
    c = compare_stops(truth(), stored((10, 15, "F12"), (10, 15, "F12"), (40, 45, None), (100, 104, "S01")))
    assert len(c.duplicates) == 1 and not c.ok


def test_extra_stop_is_reported():
    c = compare_stops(truth(), stored((10, 15, "F12"), (40, 45, None), (100, 104, "S01"), (200, 205, "F07")))
    assert len(c.extra) == 1 and not c.ok


def test_wrong_reason_and_wrong_time_deviate():
    c = compare_stops(truth(), stored((10, 15, "F99"), (40, 47, None), (100, 104, "S01")))
    assert len(c.deviating) == 2


def test_stop_inside_a_gap_is_missing_not_lost():
    gap = [(at(38), at(50))]
    c = compare_stops(truth(), stored((10, 15, "F12"), (100, 104, "S01")), gaps=gap)
    assert c.ok and len(c.missing_in_gap) == 1 and c.matched == 2


def test_stop_starting_in_a_gap_may_start_late_but_not_early_or_elsewhere():
    gap = [(at(8), at(12))]
    ok = compare_stops(truth(), stored((12, 15, None), (40, 45, None), (100, 104, "S01")), gaps=gap)
    assert ok.ok and len(ok.late_in_gap) == 1
    bad = compare_stops(truth(), stored((10, 15, "F12"), (41, 45, None), (100, 104, "S01")), gaps=gap)
    assert len(bad.deviating) == 1


def test_clock_shift_is_applied_exactly():
    c = compare_stops(truth(), stored((13, 18, "F12"), (43, 48, None), (103, 107, "S01")), shift_s=180)
    assert c.ok
    assert not compare_stops(truth(), stored((13, 18, "F12"), (43, 48, None), (103, 107, "S01"))).ok


def test_availability_leaves_gaps_out_of_both_sides():
    stops = [(at(10), at(20)), (at(40), at(50))]
    assert availability(stops, at(0), at(100)) == 0.8
    assert availability(stops, at(0), at(100), exclude=[(at(40), at(60))]) == 1 - 10 / 80


def test_count_within_one_point_or_documented_gap():
    assert check_count("good", 10000, 9950).ok
    assert not check_count("good", 10000, 9000).ok
    c = check_count("good", 10000, 9000, allowed_missing=1500)
    assert c.ok and c.expected_gap
    assert not check_count("good", 10000, 10300, allowed_missing=1500).ok     # more than made is never fine


def test_check_stops_names_the_expected_gap():
    c = check_stops("stops", truth(), stored((10, 15, "F12"), (100, 104, "S01")), gaps=[(at(38), at(50))])
    assert c.ok and "marked missing" in c.expected_gap
