"""Backfill against a fake in-memory historian: paging, resume, rate limit, guards, buffer pressure. No network."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from collector.mapping.buffer import SignalBuffer
from collector.sources.base import Value
from collector.sources.historian import Backfill, BackfillError, HistoryReader, HistorianTag

UTC = timezone.utc
T0 = datetime(2026, 3, 1, tzinfo=UTC)


class Fake(HistoryReader):
    kind = "fake"

    def __init__(self, data: dict[str, list[Value]]) -> None:
        self.data, self.calls, self.fail_after = data, [], None

    def tags(self):
        return [HistorianTag(a, a) for a in self.data]

    def read_page(self, address, start, end, limit):
        self.calls.append((address, start, end, limit))
        if self.fail_after is not None and len(self.calls) > self.fail_after:
            raise ConnectionError("historian went away")
        return [v for v in self.data[address] if start <= v.ts < end][:limit]


def series(addr, n, step=60, bad=()):
    return [Value(addr, i, T0 + timedelta(seconds=i * step), good=i not in bad) for i in range(n)]


def make(tmp_path, data, **kw):
    buf = SignalBuffer(tmp_path / "buf.sqlite")
    reader = Fake(data)
    return reader, buf, Backfill(reader, buf, tmp_path / "bf.json", connection_id="c1", page_size=kw.pop("page_size", 10),
                                 sleep=lambda s: None, **kw)


def rows(buf):
    out = []
    while (b := buf.next_batch(10_000)) is not None:
        out += [(i["address"], i["ts"]) for i in b["items"]]
        buf.ack(b["batch_id"])
    return out


def test_pages_through_a_range_once_each_and_in_order(tmp_path):
    data = {"a": series("a", 35), "b": series("b", 12)}
    reader, buf, bf = make(tmp_path, data)
    r = bf.run(["a", "b"], T0, T0 + timedelta(days=1))
    assert r.status == "done" and r.added == 47 and r.tags_done == 2 and r.pages == 4 + 2
    got = rows(buf)
    assert len(got) == len(set(got)) == 47
    assert [t for a, t in got if a == "a"] == sorted(t for a, t in got if a == "a")


def test_range_end_is_exclusive_and_start_inclusive(tmp_path):
    reader, buf, bf = make(tmp_path, {"a": series("a", 10)})
    bf.run(["a"], T0 + timedelta(minutes=2), T0 + timedelta(minutes=5))
    assert [t for _a, t in rows(buf)] == [(T0 + timedelta(minutes=m)).isoformat() for m in (2, 3, 4)]


def test_resume_after_a_stop_continues_without_repeats(tmp_path):
    data = {"a": series("a", 95)}
    reader, buf, bf = make(tmp_path, data)
    first = bf.run(["a"], T0, T0 + timedelta(days=1), max_pages=3)
    assert first.status == "paused" and first.added == 30
    reader2, buf2, bf2 = make(tmp_path, data)         # a restart: new objects, same state file and buffer file
    buf2.close()
    buf2 = SignalBuffer(tmp_path / "buf.sqlite")
    bf2.buffer = buf2
    second = bf2.run(["a"], T0, T0 + timedelta(days=1))
    assert second.status == "done" and second.added == 65
    assert reader2.calls[0][1] == T0 + timedelta(minutes=29, microseconds=1)       # started after the cursor
    got = rows(buf2)
    assert len(got) == len(set(got)) == 95


def test_a_finished_job_does_nothing_when_run_again(tmp_path):
    reader, buf, bf = make(tmp_path, {"a": series("a", 15)})
    bf.run(["a"], T0, T0 + timedelta(days=1))
    again = bf.run(["a"], T0, T0 + timedelta(days=1))
    assert again.status == "done" and again.pages == 0 and again.added == 0


def test_a_different_range_is_a_new_job(tmp_path):
    reader, buf, bf = make(tmp_path, {"a": series("a", 15)})
    bf.run(["a"], T0, T0 + timedelta(minutes=5))
    r = bf.run(["a"], T0, T0 + timedelta(minutes=10))
    assert r.added == 10 and rows(buf).count(("a", T0.isoformat())) == 2      # a new range is a new job (the API dedupes)


def test_historian_outage_stops_the_run_and_keeps_progress(tmp_path):
    reader, buf, bf = make(tmp_path, {"a": series("a", 50)})
    reader.fail_after = 2
    r = bf.run(["a"], T0, T0 + timedelta(days=1))
    assert r.status == "failed" and "ConnectionError" in r.error and r.added == 20
    reader.fail_after = None
    r2 = bf.run(["a"], T0, T0 + timedelta(days=1))
    assert r2.status == "done" and r2.added == 30 and len(set(rows(buf))) == 50


def test_requests_are_rate_limited(tmp_path):
    clock = {"t": 0.0}
    slept = []

    def sleep(s):
        slept.append(s)
        clock["t"] += s
    buf = SignalBuffer(tmp_path / "b.sqlite")
    reader = Fake({"a": series("a", 100)})
    bf = Backfill(reader, buf, tmp_path / "s.json", page_size=10, requests_per_second=2.0, clock=lambda: clock["t"], sleep=sleep)
    bf.run(["a"], T0, T0 + timedelta(days=1))
    assert bf.requests == 11 and len(slept) == 10 and all(abs(s - 0.5) < 1e-9 for s in slept)


def test_bad_quality_and_non_finite_values_are_skipped_not_invented(tmp_path):
    data = {"a": series("a", 10, bad={3, 4})}
    data["a"][6] = Value("a", float("nan"), data["a"][6].ts)
    data["a"][7] = Value("a", None, data["a"][7].ts)
    reader, buf, bf = make(tmp_path, data)
    r = bf.run(["a"], T0, T0 + timedelta(days=1))
    assert r.skipped_bad == 4 and r.added == 6


def test_guards_drop_repeated_and_out_of_order_readings(tmp_path):
    base = series("a", 6)
    messy = base[:3] + [base[2]] + [Value("a", 99, base[1].ts)] + base[3:]       # a repeat and a late one inside one page
    reader, buf, bf = make(tmp_path, {"a": messy}, page_size=100)
    r = bf.run(["a"], T0, T0 + timedelta(days=1))
    assert r.added == 6 and r.dropped_by_guards == {"duplicate_dropped": 1, "out_of_order": 1}


def test_history_never_pushes_out_live_values(tmp_path):
    drained = []
    buf = SignalBuffer(tmp_path / "b.sqlite", max_rows=100)

    def drain():
        drained.append(buf.count())
        while (b := buf.next_batch(1000)) is not None:
            buf.ack(b["batch_id"])
    reader = Fake({"a": series("a", 400)})
    bf = Backfill(reader, buf, tmp_path / "s.json", page_size=20, sleep=lambda s: None, drain=drain)
    r = bf.run(["a"], T0, T0 + timedelta(days=1))
    assert r.status == "done" and buf.dropped == 0 and drained and max(drained) <= 50


def test_a_full_buffer_pauses_instead_of_evicting(tmp_path):
    buf = SignalBuffer(tmp_path / "b.sqlite", max_rows=100)
    reader = Fake({"a": series("a", 400)})
    bf = Backfill(reader, buf, tmp_path / "s.json", page_size=20, sleep=lambda s: None)       # nothing drains it
    r = bf.run(["a"], T0, T0 + timedelta(days=1))
    assert r.status == "paused" and buf.dropped == 0 and buf.count() <= 50


def test_stop_request_is_honoured(tmp_path):
    reader, buf, bf = make(tmp_path, {"a": series("a", 50)})
    r = bf.run(["a"], T0, T0 + timedelta(days=1), should_stop=lambda: True)
    assert r.status == "paused" and r.pages == 0


@pytest.mark.parametrize("kw", [{"page_size": 0}, {"page_size": 10**6}, {"requests_per_second": 0}])
def test_bad_settings_are_refused(tmp_path, kw):
    with pytest.raises(BackfillError):
        Backfill(Fake({}), SignalBuffer(tmp_path / "b.sqlite"), tmp_path / "s.json", **kw)


def test_bad_ranges_are_refused(tmp_path):
    reader, buf, bf = make(tmp_path, {"a": []})
    with pytest.raises(BackfillError):
        bf.run(["a"], T0, T0)
    with pytest.raises(BackfillError):
        bf.run(["a"], T0, T0 + timedelta(days=900))


def test_a_historian_that_ignores_the_start_time_is_caught(tmp_path):
    class Stuck(Fake):
        def read_page(self, address, start, end, limit):
            return self.data[address][:limit]
    buf = SignalBuffer(tmp_path / "b.sqlite")
    bf = Backfill(Stuck({"a": series("a", 50)}), buf, tmp_path / "s.json", page_size=10, sleep=lambda s: None)
    r = bf.run(["a"], T0 + timedelta(minutes=0), T0 + timedelta(days=1))
    assert r.status == "done" or r.status == "failed"            # rows before `start` are filtered; never an endless loop


def test_tags_are_read_window_by_window_so_batches_carry_every_role_in_time_order(tmp_path):
    day = 24 * 60                                                    # one value a minute for 3 days
    data = {"a": series("a", 3 * day), "b": series("b", 3 * day)}
    buf = SignalBuffer(tmp_path / "b.sqlite")
    bf = Backfill(Fake(data), buf, tmp_path / "s.json", page_size=5000, window=timedelta(days=1), sleep=lambda s: None)
    r = bf.run(["a", "b"], T0, T0 + timedelta(days=3))
    assert r.status == "done" and r.added == 6 * day
    order = [t for _a, t in rows(buf)]
    days = [t[:10] for t in order]
    assert days == sorted(days)                                       # all of day 1 (both tags) before any of day 2
    assert r.pages == 6


def test_resume_in_the_middle_of_a_window_and_between_windows(tmp_path):
    day = 24 * 60
    data = {"a": series("a", 2 * day)}
    reader, buf, bf = make(tmp_path, data, page_size=500, window=timedelta(days=1))
    first = bf.run(["a"], T0, T0 + timedelta(days=2), max_pages=4)             # 4 pages: mid first day
    assert first.status == "paused" and first.tags_done == 0
    rest = bf.run(["a"], T0, T0 + timedelta(days=2))
    assert rest.status == "done" and first.added + rest.added == 2 * day and len(set(rows(buf))) == 2 * day


@pytest.mark.parametrize("w", [timedelta(seconds=10), timedelta(days=60)])
def test_window_must_be_sane(tmp_path, w):
    with pytest.raises(BackfillError):
        Backfill(Fake({}), SignalBuffer(tmp_path / "b.sqlite"), tmp_path / "s.json", window=w)
