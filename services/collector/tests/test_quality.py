"""Brief 214: the collector keeps the evidence of a bad reading and never sends it as a number."""
from datetime import datetime, timedelta, timezone

from collector.mapping.buffer import SignalBuffer
from collector.quality import QualityTally, for_upload
from collector.sources.base import Value

NOW = datetime(2026, 3, 10, 6, 0, tzinfo=timezone.utc)


def test_a_good_value_passes_unchanged():
    v = Value("a", 5.0, NOW)
    assert for_upload(v, now=NOW) is v


def test_a_bad_reading_is_sent_with_no_value_and_counted():
    t = QualityTally()
    out = for_upload(Value("a", 999.0, NOW, good=False), tally=t, now=NOW)
    assert out is not None and out.value is None and out.address == "a" and out.ts == NOW
    assert t.snapshot()["bad"] == {"a": 1}


def test_not_finite_is_dropped_and_counted():
    t = QualityTally()
    assert for_upload(Value("a", float("nan"), NOW), tally=t, now=NOW) is None
    assert for_upload(Value("a", float("inf"), NOW), tally=t, now=NOW) is None
    assert t.not_finite["a"] == 2


def test_a_future_stamp_is_kept_and_counted():
    t = QualityTally()
    v = Value("a", 1.0, NOW + timedelta(minutes=5))
    assert for_upload(v, tally=t, now=NOW) is v
    assert t.future["a"] == 1 and t.total == 1


def test_a_none_value_survives_the_disk_buffer():
    out = for_upload(Value("a", 1.0, NOW, good=False), now=NOW)
    b = SignalBuffer(":memory:")
    b.add([out])
    _ids, items = b.batch(10)
    assert items[0]["value"] is None and items[0]["address"] == "a"
