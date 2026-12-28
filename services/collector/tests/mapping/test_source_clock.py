"""Brief 366: what the collector measures about a source's clock, and that no value is changed by it."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from collector.mapping.clock import SETTLE_S, ClockMeter
from collector.sources.base import Value

T0 = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc).timestamp()


def value(address: str, at: float, *, behind: float = 0.0, live: bool = True) -> Value:
    return Value(address=address, value=1, ts=datetime.fromtimestamp(at - behind, tz=timezone.utc), live=live)


def listen(meter: ClockMeter, seconds: int, *, behind: float = 0.0, start: float = 0.0, live: bool = True,
           addresses=("a", "b")) -> None:
    for s in range(seconds):
        at = T0 + start + s
        for a in addresses:
            meter.note(value(a, at, behind=behind, live=live), at, start + s)


def started() -> ClockMeter:
    meter = ClockMeter("subscription")
    meter.hold(-SETTLE_S)
    return meter


def test_a_source_seven_minutes_behind():
    meter = started()
    listen(meter, 400, behind=420)
    got = meter.report(400)
    assert got["method"] == "subscription" and got["buckets"] >= 30 and got["span_s"] >= 300
    assert got["low_s"] == got["typical_s"] == 420.0


def test_the_first_value_of_an_address_is_a_snapshot_and_not_measured():
    meter = started()
    meter.note(value("a", T0, behind=86_400), T0, 0)            # unchanged since yesterday
    assert meter.report(1)["values"] == 0


def test_nothing_is_measured_while_a_queue_is_handed_over():
    meter = ClockMeter("subscription")
    meter.hold(0)
    listen(meter, int(SETTLE_S), behind=600)
    assert meter.report(SETTLE_S)["values"] == 0


def test_after_a_dropped_link_the_queued_values_are_left_out():
    meter = started()
    listen(meter, 100, behind=0)
    meter.hold(400)
    listen(meter, 5, start=400, behind=300)                       # what was queued while we were away
    assert meter.report(406)["low_s"] == 0.0


def test_values_marked_old_by_the_source_are_left_out():
    meter = started()
    listen(meter, 100, behind=900, live=False)
    assert meter.report(100)["values"] == 0


def test_a_batch_every_minute_shows_the_freshest_value_of_each():
    """A late uploader with a right clock: the newest value of each batch is fresh."""
    meter = started()
    meter.note(value("a", T0, behind=0), T0, 0)
    for batch in range(1, 11):
        at = batch * 60.0
        for s in range(60):
            meter.note(value("a", T0 + at, behind=s), T0 + at, at)
    got = meter.report(600)
    assert got["low_s"] == 0.0 and got["typical_s"] == 0.0


def test_old_measurements_leave_the_window():
    meter = started()
    listen(meter, 400, behind=420)
    listen(meter, 1000, start=400, behind=0)
    assert meter.report(1400)["low_s"] == 0.0


def test_the_value_is_never_changed():
    meter = started()
    v = value("a", T0, behind=420)
    before = (v.address, v.value, v.ts, v.good)
    meter.note(v, T0, 0)
    assert (v.address, v.value, v.ts, v.good) == before


def test_a_polled_source_says_how_it_was_measured():
    assert ClockMeter("query").report(0) == {"method": "query", "values": 0, "buckets": 0, "span_s": 0.0,
                                             "low_s": None, "typical_s": None}


def test_doctor_says_the_pc_clock_in_the_fleet_pages_words():
    import json
    from pathlib import Path
    from types import SimpleNamespace

    from collector import doctor

    words = json.loads((Path(__file__).parents[4] / "apps/web/messages/connect/en.json").read_text(encoding="utf-8"))
    assert doctor.pc_clock_text(None) == words["clock.pc_unknown"]
    assert doctor.pc_clock_text(1.0) == words["clock.pc_ok"].replace("{n}", "2")
    assert doctor.pc_clock_text(420.0) == words["clock.pc_behind"].replace("{amount}", "7 minutes")
    assert doctor.pc_clock_text(-3900.0) == words["clock.pc_ahead"].replace("{amount}", "1 hour 5 minutes")
    cfg = SimpleNamespace(api_url="https://api.invalid", proxy=None)
    assert [doctor.check_clock(cfg, lambda *_: s)[0].ok for s in (None, 5.0, -61.0)] == [True, True, False]
