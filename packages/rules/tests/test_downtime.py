"""Brief 357: one rule picks a line's downtime source and counts it. Synthetic (sample) data only."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

from hypothesis import given, strategies as st

from rules import downtime as dt

T0 = datetime(2026, 11, 2, tzinfo=timezone.utc)      # a Monday
START, END = T0, T0 + timedelta(days=7)


def at(day: float, minutes: float = 0) -> datetime:
    return T0 + timedelta(days=day, minutes=minutes)


def ev(i, machine, start, minutes, planned=False, reason="Jam"):
    return NS(id=f"e{i}", line_id="L", machine_id=machine, machine_name=machine, started_at=start,
              ended_at=start + timedelta(minutes=minutes), planned=planned, reason_code=None, reason_text=reason)


def wo(i, machine, opened, downtime=None, closed=None):
    return NS(id=f"w{i}", machine_id=machine, machine=machine, opened_at=opened, closed_at=closed,
              downtime_minutes=downtime, failure_code=None, description="jammed", type="corrective")


def records(events=(), orders=(), **kw):
    ends = [e.ended_at for e in events]
    opened = [o.opened_at for o in orders]
    base = dict(events=list(events), orders=list(orders),
                log_first=min((e.started_at for e in events), default=None), log_until=max(ends, default=None),
                orders_first=min(opened, default=None), orders_until=max(opened, default=None))
    base.update(kw)
    return dt.LineRecords(**base)


def test_the_stop_log_wins_when_it_covers_the_window_and_is_never_added_to_work_orders():
    d = dt.choose(records([ev(1, "Filler", at(1), 40)], [wo(1, "Filler", at(1), 250)]), START, END)
    assert (d.source, d.minutes, d.stops) == ("stop_log", 40, 1)
    assert (d.other.source, d.other.minutes, d.other.stops) == ("work_orders", 250, 1)
    assert d.difference_minutes == 210


def test_work_orders_when_there_is_no_stop_log():
    d = dt.choose(records(orders=[wo(1, "Filler", at(1), 30), wo(2, "Capper", at(2), 20)]), START, END)
    assert (d.source, d.minutes, d.stops, d.other) == ("work_orders", 50, 2, None)
    assert d.mttr_minutes == 25


def test_covers_means_the_log_runs_into_the_window():
    old = ev(1, "Filler", at(-20), 10)
    # the log stopped before the window: work orders
    assert dt.choose(records([old], [wo(1, "Filler", at(1), 30)]), START, END).source == "work_orders"
    # still being kept (a later record): a quiet week is zero stops, not a reason to switch
    quiet = records([old], [wo(1, "Filler", at(1), 30)], log_until=at(9))
    d = dt.choose(quiet, START, END)
    assert (d.source, d.minutes, d.stops) == ("stop_log", 0, 0)
    assert d.other.minutes == 30


def test_a_log_that_starts_inside_the_window_is_used_and_says_from_when():
    d = dt.choose(records([ev(1, "Filler", at(3), 15)]), START, END)
    assert d.source == "stop_log" and d.log_from == at(3)
    assert dt.choose(records([ev(1, "Filler", at(-1), 15)], log_until=at(8)), START, END).log_from is None


def test_no_records_at_all():
    d = dt.choose(records(), START, END)
    assert (d.source, d.minutes, d.stops, d.mttr_minutes, d.other) == ("none", 0, 0, None, None)


def test_downtime_adds_machine_minutes_and_time_stopped_does_not():
    d = dt.choose(records([ev(1, "Filler", at(1), 60), ev(2, "Capper", at(1, 30), 60)]), START, END)
    assert d.minutes == 120 and d.stopped_minutes == 90


def test_overlaps_on_one_machine_count_once_and_the_stops_add_up_to_the_total():
    d = dt.choose(records([ev(1, "Filler", at(1), 60), ev(2, "Filler", at(1, 30), 60),
                           ev(3, "Filler", at(1, 10), 5)]), START, END)
    assert d.minutes == 90 and d.stops == 2
    assert sum(dt.minutes_in(s, START, END) for s in d.records) == 90


def test_planned_stops_are_left_out_and_stops_are_cut_to_the_window():
    d = dt.choose(records([ev(1, "Filler", at(0, -10), 30), ev(2, "Filler", at(2), 45, planned=True),
                           ev(3, "Filler", at(7, -5), 30)]), START, END)
    assert (d.minutes, d.stops) == (25, 2)


def test_a_work_order_with_no_downtime_field_runs_to_closed_capped_at_one_shift():
    d = dt.choose(records(orders=[wo(1, "Filler", at(1), closed=at(1, 50)),
                                  wo(2, "Capper", at(2), closed=at(4)), wo(3, "Capper", at(5))]), START, END)
    assert d.minutes == 50 + 480 and d.stops == 2     # the open order has no end: no time to count


def test_a_preventive_order_is_not_downtime():
    pm = wo(1, "Filler", at(1), 30)
    pm.type = "preventive"
    assert dt.choose(records(orders=[pm]), START, END).minutes == 0


def test_stops_in_only_one_source():
    events = [ev(1, "Filler", at(1), 30), ev(2, "Capper", at(2), 10)]
    orders = [wo(1, "Filler", at(1, 12), 30), wo(2, "Labeller", at(3), 45)]
    d = dt.choose(records(events, orders), START, END)
    assert [s.id for s in d.only_here] == ["e2"]
    assert [s.id for s in d.only_there] == ["w2"]


def test_the_same_total_from_both_sources_has_no_difference_to_say():
    d = dt.choose(records([ev(1, "Filler", at(1), 30)], [wo(1, "Filler", at(1), 30)]), START, END)
    assert d.difference_minutes == 0


def test_results_keep_the_baseline_source_when_it_still_covers():
    orders = [wo(1, "Filler", at(-10), 60), wo(2, "Filler", at(3), 20)]
    r = records([ev(1, "Filler", at(2), 90)], orders)
    before, after, changed = dt.choose_pair(r, (at(-14), at(-7)), (START, END))
    assert (before.source, after.source, changed) == ("work_orders", "work_orders", False)
    assert after.minutes == 20 and after.other.source == "stop_log"


def test_a_changed_source_is_said_and_nothing_is_converted():
    r = records([ev(1, "Filler", at(2), 90)], [wo(1, "Filler", at(-10), 60)])
    before, after, changed = dt.choose_pair(r, (at(-14), at(-7)), (START, END))
    assert (before.source, after.source, changed) == ("work_orders", "stop_log", True)
    assert (before.minutes, after.minutes) == (60, 90)


def test_orders_with_only_a_date_add_up_and_a_real_overlap_still_counts_once():
    midnight = datetime(2026, 8, 20, tzinfo=timezone.utc)
    two = [wo("a", "m1", midnight, downtime=300), wo("b", "m1", midnight, downtime=300), wo("c", "m2", midnight, downtime=60)]
    window = (midnight - timedelta(days=1), midnight + timedelta(days=2))
    d = dt.choose(records(orders=two), *window)
    assert (d.source, d.minutes, d.stops) == ("work_orders", 660, 3)
    timed = midnight + timedelta(hours=6)                     # a time was given: the same ten minutes are one stop
    d = dt.choose(records(orders=[wo("a", "m1", timed, downtime=300), wo("b", "m1", timed, downtime=300)]), *window)
    assert (d.minutes, d.stops) == (300, 1)


@given(st.lists(st.tuples(st.sampled_from(["m1", "m2"]), st.integers(0, 3), st.integers(1, 200)), max_size=7))
def test_date_only_orders_always_add_up_to_their_own_minutes(rows):
    midnight = datetime(2026, 8, 20, tzinfo=timezone.utc)
    orders = [wo(str(i), m, midnight + timedelta(days=d), downtime=n) for i, (m, d, n) in enumerate(rows)]
    got = dt.order_stops(orders)
    assert sum((s.ended_at - s.started_at).total_seconds() for s in got) == 60 * sum(n for _, _, n in rows)
    assert len(got) == len(rows)
