from datetime import date, datetime, time, timedelta, timezone

from rules.ingest_guards import (CounterRule, GuardLog, Reading, Shift, ShiftCalendar, TagSpec, apply_spec, correct_drift,
                                 find_gaps, guard_counter, health_rows, local_to_utc, normalise_counter, order_and_dedupe,
                                 spans_with_unknown, unknown_minutes)
from rules.live_kpi import StateSpan

T0 = datetime(2026, 3, 10, 6, 0, tzinfo=timezone.utc)


def rd(values, step=60, start=T0):
    return [Reading(start + timedelta(seconds=i * step), v) for i, v in enumerate(values)]


def deltas(values, rule=CounterRule(), log=None):
    return [(s.kind, s.delta) for s in normalise_counter(rd(values), rule, tag="Good", log=log)]


# ---- counters
def test_normal_counting():
    assert deltas([0, 5, 9]) == [("normal", 5), ("normal", 4)]


def test_rollover_16_bit_is_counted_as_production():
    log = GuardLog()
    assert deltas([65_500, 65_535, 20], CounterRule(bits=16), log) == [("normal", 35), ("rollover", 21)]
    assert log.reasons("counter_rollover") == ["16_bit"]


def test_rollover_32_bit_inferred_from_the_value():
    big = 2**32 - 1
    assert deltas([big - 10, 5]) == [("rollover", 16)]


def test_a_16_bit_wrap_is_not_mistaken_when_the_counter_is_32_bit():
    # 70 000 is above any 16-bit counter, so a drop to 5 is a reset, not a 16-bit wrap
    assert deltas([70_000, 5]) == [("reset", 5)]


def test_reset_counts_only_what_came_after_and_names_the_reason():
    log = GuardLog()
    boundary = T0 + timedelta(seconds=2)
    steps = normalise_counter(rd([1000, 2000, 3]), CounterRule(shift_boundaries=[boundary]), tag="Good", log=log)
    assert steps[-1].kind == "reset" and steps[-1].delta == 3
    assert log.reasons("counter_reset") == ["shift_reset"]
    log2 = GuardLog()
    normalise_counter(rd([1000, 2000, 3]), CounterRule(), log=log2)
    assert log2.reasons("counter_reset") == ["restart"]


def test_backwards_jump_counts_nothing_and_is_a_problem():
    log = GuardLog()
    assert deltas([1000, 900, 800], log=log) == [("backwards", 0), ("backwards", 0)]
    assert [f.severity for f in log.fired] == ["problem", "problem"]


def test_a_huge_forward_jump_is_held_back():
    log = GuardLog()
    out = deltas([0, 100, 4_000_000_000, 4_000_000_100], CounterRule(max_per_second=2.0), log)
    assert out[1] == ("jump", 0) and out[0][1] == 100 and "counter_jump" in log.codes()


def test_no_step_is_ever_negative():
    import random
    rnd = random.Random(3)
    vals = [rnd.choice([0, 5, 65_535, 70, 2**32 - 1, 12, 900]) for _ in range(300)]
    assert all(d >= 0 for _k, d in deltas(vals))


def test_bad_readings_and_text_are_skipped_not_counted():
    steps = normalise_counter(rd([0, None, "x", float("nan"), 6]), tag="g")
    assert [s.delta for s in steps] == [6]


# ---- time
def test_drift_is_corrected_against_collector_time():
    rs = [Reading(T0 + timedelta(minutes=i) + timedelta(minutes=7), i, T0 + timedelta(minutes=i)) for i in range(10)]
    log = GuardLog()
    fixed = correct_drift(rs, tag="g", log=log)
    assert [r.ts for r in fixed] == [T0 + timedelta(minutes=i) for i in range(10)] and "clock_drift_corrected" in log.codes()


def test_small_offset_and_buffered_readings_are_left_alone():
    rs = [Reading(T0 + timedelta(seconds=i), i, T0 + timedelta(seconds=i + 1)) for i in range(5)]
    assert correct_drift(rs) == rs
    old = [Reading(T0, 1, T0 + timedelta(hours=2))]
    assert correct_drift(old) == old


def test_duplicates_and_out_of_order_are_idempotent():
    base = rd([1, 2, 3, 4])
    messy = [base[0], base[2], base[1], base[1], base[3], base[3]]
    log = GuardLog()
    once = order_and_dedupe(messy, log=log)
    assert [r.value for r in once] == [1, 2, 3, 4]
    assert order_and_dedupe(once) == once
    assert order_and_dedupe(messy + messy) == once
    assert {"out_of_order", "duplicate_dropped"} <= log.codes()


def test_same_time_other_value_keeps_first_and_flags_it():
    log = GuardLog()
    out = order_and_dedupe([Reading(T0, 1), Reading(T0, 2)], log=log)
    assert [r.value for r in out] == [1] and log.fired[0].severity == "problem"


CHI = "America/Chicago"
NIGHT = ShiftCalendar(CHI, [Shift("Night", time(22, 0), time(6, 0)), Shift("Day", time(6, 0), time(14, 0)),
                            Shift("Evening", time(14, 0), time(22, 0))])


def hours(w):
    return (w[2] - w[1]).total_seconds() / 3600


def test_night_shift_crosses_midnight():
    _n, a, b = NIGHT.windows(date(2026, 3, 3))[2]
    assert b - a == timedelta(hours=8)
    w = NIGHT.window_for(datetime(2026, 3, 4, 3, 0, tzinfo=timezone.utc) + timedelta(hours=6))
    assert w[0] == "Night"


def test_march_switch_makes_the_night_shift_7_hours_and_november_9():
    night = lambda d: [w for w in NIGHT.windows(d) if w[0] == "Night"][0]   # noqa: E731
    assert hours(night(date(2026, 3, 7))) == 7        # 2026-03-08 02:00 does not exist
    assert hours(night(date(2026, 10, 31))) == 9      # 2026-11-01 01:00 happens twice
    assert hours(night(date(2026, 3, 3))) == 8 and hours(night(date(2026, 11, 7))) == 8


def test_the_three_shifts_of_the_switch_days_tile_the_real_day():
    for d, total in ((date(2026, 3, 8), 23), (date(2026, 11, 1), 25)):
        # shifts that start on the switch day, plus the night that started the evening before, cover the real day
        ws = [w for w in NIGHT.windows(d) if w[0] != "Night"] + [w for w in NIGHT.windows(d - timedelta(days=1)) if w[0] == "Night"]
        ws.sort(key=lambda w: w[1])
        assert all(x[2] == y[1] for x, y in zip(ws, ws[1:]))


def test_window_for_finds_the_shift_across_the_change():
    inst = datetime(2026, 3, 8, 9, 0, tzinfo=timezone.utc)      # 03:00 CDT, after the jump
    w = NIGHT.window_for(inst)
    assert w[0] == "Night" and hours(w) == 7


def test_local_stamps_in_the_repeated_hour_are_resolved_in_order():
    stamps = [datetime(2026, 11, 1, 0, 30), datetime(2026, 11, 1, 1, 30), datetime(2026, 11, 1, 1, 10), datetime(2026, 11, 1, 1, 50),
              datetime(2026, 11, 1, 2, 10)]
    log = GuardLog()
    utc = local_to_utc(stamps, CHI, log=log)
    assert utc == sorted(utc) and len(set(utc)) == 5
    assert utc[-1] - utc[0] == timedelta(hours=2, minutes=40)
    assert "local_time_ambiguous" in log.codes()


def test_local_stamp_in_the_skipped_hour_moves_forward():
    log = GuardLog()
    [u] = local_to_utc([datetime(2026, 3, 8, 2, 30)], CHI, log=log)
    assert u == datetime(2026, 3, 8, 8, 30, tzinfo=timezone.utc) and "local_time_missing" in log.codes()


# ---- units
def test_scale_and_range():
    spec = TagSpec("Temp", "C", scale=0.1, physical_min=-20, physical_max=150)
    out = apply_spec(spec, rd([200, 300, 5000, 6000, 250]), log := GuardLog())
    assert [r.value for r in out.used] == [20.0, 30.0, 25.0] and [r.value for r in out.suspect] == [500.0, 600.0]
    assert log.counts() == {"value_suspect": 1} and log.fired[0].amount == 2


def test_open_ended_range_and_bad_readings_pass():
    out = apply_spec(TagSpec("x", physical_min=0), rd([None, -1, 3]))
    assert [r.value for r in out.used] == [None, 3] and len(out.suspect) == 1


# ---- gaps
def test_a_gap_is_unknown_not_stopped_or_running():
    rs = rd([0, 1, 2, 3, 4, 5, 6], step=240)
    rs = rs[:3] + rs[6:]                                         # 12 minutes missing... (readings 3-5)
    gaps = find_gaps(rs, interval_s=240)
    assert len(gaps) == 1 and gaps[0].seconds == 960
    spans = [StateSpan("m", "running", T0, T0 + timedelta(hours=1))]
    cut = spans_with_unknown(spans, gaps, T0 + timedelta(hours=1))
    assert {s.state for s in cut} == {"running", "unknown"} and unknown_minutes(cut, "m") == 16
    unk = [s for s in cut if s.state == "unknown"][0]
    assert unk.planned and unk.reason_code == "UNKNOWN_DATA"
    assert sum((s.end - s.start).total_seconds() for s in cut) == 3600


def test_tail_with_no_readings_is_unknown_too():
    gaps = find_gaps(rd([0, 1, 2], step=240), interval_s=240, window_end=T0 + timedelta(hours=1))
    assert len(gaps) == 1 and gaps[0].end == T0 + timedelta(hours=1)


def test_counts_across_a_gap_are_reported_not_added():
    rs = rd([0, 10, 20], step=240) + [Reading(T0 + timedelta(seconds=3000), 500), Reading(T0 + timedelta(seconds=3240), 510)]
    g = guard_counter(rs, tag="Good", interval_s=240)
    assert g.counted == 30 and g.unattributed == 480 and "counts_in_gap" in g.log.codes()


def test_health_rows_list_every_guard_that_fired():
    log = GuardLog()
    normalise_counter(rd([65_500, 3]), CounterRule(bits=16), tag="Good", log=log)
    normalise_counter(rd([100, 900, 800]), tag="Reject", log=log)
    rows = health_rows(log)
    assert [r["code"] for r in rows] == ["counter_rollover", "counter_backwards"]
    assert rows[1]["severity"] == "problem" and rows[0]["rule"] and rows[0]["tags"] == ["Good"]


def test_one_stale_low_reading_adds_nothing_and_the_next_good_one_is_counted_from_the_baseline():
    assert deltas([1000, 900, 1100]) == [("backwards", 0), ("normal", 100)]


def test_a_counter_set_back_for_good_is_rebased_and_counts_what_it_rose_since():
    log = GuardLog()
    assert deltas([1000, 900, 950, 1000], log=log) == [("backwards", 0), ("backwards", 50), ("normal", 50)]
    assert log.reasons("counter_backwards") == ["not_reset_or_rollover", "rebased"]
