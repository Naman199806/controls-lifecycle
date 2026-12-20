"""Brief 291: the site heartbeat. Payload content, read-only buffer reads, a failing API never raises, the clock offset."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx

from collector.heartbeat import PATH, Heartbeat, Snapshot, TagClock, read_buffers
from collector.mapping.buffer import SignalBuffer
from collector.sources.base import Value

T0 = datetime(2026, 12, 20, 6, 0, tzinfo=timezone.utc)


def client(handler):
    return httpx.Client(base_url="https://api.example.test", transport=httpx.MockTransport(handler),
                        headers={"X-API-Key": "k"})


def make(handler, snap=Snapshot(10, 100, None), **kw):
    return Heartbeat(client(handler), site="Plant 1 / Line 3", snapshot=lambda: snap, wall=lambda: T0.timestamp(), **kw)


def test_the_payload_has_the_five_things_on_call_needs():
    hb = make(lambda r: httpx.Response(200), Snapshot(40, 100, T0 - timedelta(seconds=5)), version="1.2.3")
    p = hb.payload()
    assert p["site"] == "Plant 1 / Line 3" and p["version"] == "1.2.3"
    assert (p["buffer_depth"], p["buffer_capacity"]) == (40, 100)
    assert p["last_tag_time"] == (T0 - timedelta(seconds=5)).isoformat() and p["sent_at"] == T0.isoformat()
    assert "clock_offset_s" not in p                      # not measured yet: the API works it out from sent_at


def test_the_newest_of_the_buffer_and_the_runners_clock_is_the_last_tag_time():
    clk = TagClock()
    clk.note(T0)
    clk.note(T0 - timedelta(hours=1))                     # an older value never moves it back
    hb = make(lambda r: httpx.Response(200), Snapshot(0, 100, T0 - timedelta(seconds=30)), tag_clock=clk)
    assert hb.payload()["last_tag_time"] == T0.isoformat()


def test_a_heartbeat_posts_to_the_api_with_the_key_header_only():
    seen = {}

    def handler(r: httpx.Request):
        seen.update(path=r.url.path, key=r.headers["x-api-key"], body=json.loads(r.content))
        return httpx.Response(200, json={"ok": True})

    assert make(handler).send() is True
    assert seen["path"] == PATH and seen["key"] == "k" and seen["body"]["buffer_capacity"] == 100


def test_an_unreachable_or_failing_api_never_raises_and_the_next_beat_retries():
    calls = []

    def handler(r):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("down")
        if len(calls) == 2:
            return httpx.Response(503)
        return httpx.Response(200)

    hb = make(handler)
    assert [hb.send(), hb.send(), hb.send()] == [False, False, True]
    assert hb.last_error is None


def test_a_broken_snapshot_does_not_kill_the_loop():
    def boom():
        raise OSError("disk")

    hb = Heartbeat(client(lambda r: httpx.Response(200)), site="s", snapshot=boom)
    assert hb.send() is False and hb.last_error == "OSError"


def test_clock_offset_comes_from_the_apis_date_header():
    def handler(r):
        return httpx.Response(200, headers={"date": format_datetime(T0 + timedelta(seconds=10), usegmt=True)})

    hb = make(handler)
    hb.send()
    assert abs(hb.offset_s - 10.5) < 0.1     # +0.5 s: the centre of the header's whole second
    assert hb.payload()["clock_offset_s"] == hb.offset_s


def test_run_beats_now_and_stops_when_asked():
    stop = threading.Event()
    n = []

    def handler(r):
        n.append(1)
        stop.set()
        return httpx.Response(200)

    make(handler, interval_s=0.01).run(stop)
    assert len(n) == 1


def test_read_buffers_counts_rows_and_newest_value_time_without_writing(tmp_path):
    b = SignalBuffer(tmp_path / "connection-a.sqlite")
    b.add([Value("ns=2;s=A", 1.0, T0 - timedelta(seconds=9)), Value("ns=2;s=A", 2.0, T0 - timedelta(seconds=4))])
    before = (tmp_path / "connection-a.sqlite").stat().st_size
    snap = read_buffers(tmp_path, capacity_per_buffer=50)
    assert (snap.buffer_depth, snap.buffer_capacity) == (2, 50)
    assert snap.last_tag_time == T0 - timedelta(seconds=4)
    b.close()
    assert before <= (tmp_path / "connection-a.sqlite").stat().st_size


def test_read_buffers_with_no_buffers_is_empty_not_an_error(tmp_path):
    snap = read_buffers(tmp_path / "nothing", capacity_per_buffer=50)
    assert (snap.buffer_depth, snap.buffer_capacity, snap.last_tag_time) == (0, 50, None)
