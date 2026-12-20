from datetime import datetime, timedelta, timezone

from collector.normalize import Normaliser, TagNorm

T0 = datetime(2026, 3, 10, 6, 0, tzinfo=timezone.utc)
at = lambda s: T0 + timedelta(seconds=s)  # noqa: E731


def run(tag, values, step=60, **kw):
    n = Normaliser({tag.address: tag})
    return n, [n.feed(tag.address, at(i * step), v, **kw) for i, v in enumerate(values)]


def deltas(outs):
    return [(o.kind, o.delta) for o in outs if o is not None]


def test_counter_rollover_reset_backwards_are_never_negative():
    c = TagNorm("Good", counter=True, bits=16)
    n, outs = run(c, [65_500, 65_535, 20, 40, 3, 500, 300])
    assert deltas(outs) == [("normal", 0), ("normal", 35), ("rollover", 21), ("normal", 20), ("reset", 3), ("normal", 497), ("backwards", 0)]
    assert n.snapshot() == {"counter_rollover": 1, "counter_restart": 1, "counter_backwards": 1}


def test_reset_at_shift_change_is_named():
    c = TagNorm("Good", counter=True, shift_boundaries=(at(120),))
    n, _ = run(c, [1000, 2000, 4])
    assert n.snapshot() == {"counter_shift_reset": 1}


def test_a_jump_above_top_speed_is_held():
    n, outs = run(TagNorm("Good", counter=True, max_per_second=2.0), [0, 100, 9_000_000])
    assert [o.kind for o in outs] == ["normal", "normal", "jump"] and outs[-1].delta == 0


def test_duplicates_and_late_readings_are_dropped_idempotently():
    n = Normaliser({"a": TagNorm("a", counter=True)})
    seq = [(0, 1), (60, 2), (60, 2), (30, 5), (120, 3)]
    out = [n.feed("a", at(s), v) for s, v in seq]
    assert [o is None for o in out] == [False, False, True, True, False]
    assert n.snapshot() == {"duplicate_dropped": 1, "out_of_order": 1}
    assert sum(o.delta for o in out if o) == 2


def test_clock_drift_is_corrected_from_collector_time():
    n = Normaliser({"a": TagNorm("a")})
    outs = [n.feed("a", at(i * 60) + timedelta(minutes=7), i, received_at=at(i * 60)) for i in range(5)]
    assert [o.ts for o in outs] == [at(i * 60) for i in range(5)]
    assert n.snapshot()["clock_drift_corrected"] == 5


def test_small_offsets_and_buffered_readings_do_not_move_time():
    n = Normaliser({"a": TagNorm("a")})
    o = n.feed("a", at(0), 1, received_at=at(1))
    old = n.feed("a", at(60), 1, received_at=at(60) + timedelta(hours=3))
    assert o.ts == at(0) and old.ts == at(60) and not n.snapshot()


def test_scale_range_suspect_and_bad():
    n = Normaliser({"t": TagNorm("t", unit="C", scale=0.1, physical_min=-20, physical_max=150)})
    a, b, c = n.feed("t", at(0), 250), n.feed("t", at(60), 9000), n.feed("t", at(120), None)
    assert (a.value, a.status) == (25.0, "ok") and (b.value, b.status) == (None, "suspect") and c.status == "bad"
    assert n.snapshot() == {"value_suspect": 1}


def test_unmapped_address_passes_through():
    assert Normaliser({}).feed("x", at(0), 7).value == 7


def test_one_stale_low_reading_adds_nothing_and_does_not_lose_the_count():
    _n, outs = run(TagNorm("g", counter=True), [1000, 900, 1100])
    assert deltas(outs) == [("normal", 0), ("backwards", 0), ("normal", 100)]


def test_a_counter_set_back_for_good_is_rebased():
    _n, outs = run(TagNorm("g", counter=True), [1000, 900, 950, 1000])
    assert [o.delta for o in outs] == [0, 0, 50, 50] and outs[2].reason == "rebased"
