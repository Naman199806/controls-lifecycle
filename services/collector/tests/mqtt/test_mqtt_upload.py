"""Batching and upload to POST /collector/samples and /collector/events (shape owned by brief 85)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import httpx
import pytest

from collector.mqtt.mapper import Output, StateEvent, Sample
from collector.mqtt.upload import HttpLiveUploader, LiveBatcher

M1 = "0193a000-0000-7000-8000-000000000001"
M2 = "0193a000-0000-7000-8000-000000000002"
TS = datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc)


class Recorder:
    def __init__(self, fail: int = 0, status: int = 200):
        self.calls: list[tuple[str, dict]] = []
        self.fail, self.status = fail, status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.fail:
            self.fail -= 1
            return httpx.Response(503, json={"detail": "busy"})
        self.calls.append((request.url.path, json.loads(request.content)))
        assert request.headers["X-API-Key"] == "k-test"
        return httpx.Response(self.status, json={"accepted": 1})


def uploader(rec: Recorder) -> HttpLiveUploader:
    return HttpLiveUploader("https://api.example.test", "k-test", transport=httpx.MockTransport(rec))


def sample(i: int, machine=M1) -> Output:
    return Output(machine, "sample", Sample(tag="T", ts=TS, value=float(i), unit="degC"))


def event(state: str, machine=M1) -> Output:
    return Output(machine, "event", StateEvent(state=state, ts=TS, reason_code=None, reason_text=None))


def test_flush_groups_by_machine_and_kind():
    rec = Recorder()
    b = LiveBatcher(uploader(rec))
    b.add([sample(1), sample(2), sample(3, M2), event("stopped"), event("running")])
    assert b.flush() == 5 and b.pending == 0
    paths = sorted((p, body["machine_id"], len(body.get("samples", body.get("events", [])))) for p, body in rec.calls)
    assert paths == [("/collector/events", M1, 2), ("/collector/samples", M1, 2), ("/collector/samples", M2, 1)]
    body = next(b for p, b in rec.calls if p == "/collector/events")
    assert body["source"] == "mqtt" and [e["state"] for e in body["events"]] == ["stopped", "running"]


def test_chunks_at_5000_samples():
    rec = Recorder()
    b = LiveBatcher(uploader(rec))
    b.add([sample(i) for i in range(12_001)])
    b.flush()
    assert [len(body["samples"]) for _, body in rec.calls] == [5000, 5000, 2001]


def test_failed_upload_keeps_items_for_retry():
    rec = Recorder(fail=1)
    b = LiveBatcher(uploader(rec))
    b.add([sample(1)])
    assert b.flush() == 0 and b.pending == 1 and b.failures == 1
    assert b.flush() == 1 and b.pending == 0


def test_permanent_rejection_drops_batch():
    rec = Recorder(status=422)
    b = LiveBatcher(uploader(rec))
    b.add([sample(1)])
    assert b.flush() == 0 and b.pending == 0 and b.rejected == 1


def test_buffer_is_bounded_oldest_dropped():
    b = LiveBatcher(uploader(Recorder()), max_buffer=10)
    b.add([sample(i) for i in range(15)])
    assert b.pending == 10 and b.dropped == 5


def test_uploader_refuses_more_than_5000():
    with pytest.raises(ValueError):
        uploader(Recorder()).post_samples(M1, [Sample("T", TS, 1.0, None)] * 5001)


def test_the_values_are_on_disk_and_a_drop_reaches_the_server(tmp_path):
    """Brief 362: the same rule as the other buffers."""
    from collector.upload import LiveBuffer

    b = LiveBatcher(uploader(Recorder(fail=99)), buffer=LiveBuffer(tmp_path / "live.sqlite3", max_rows=10))
    b.add([sample(i) for i in range(15)])
    assert b.flush() == 0
    b.buffer.close()                                             # the process is gone; a new one opens the file
    rec = Recorder()
    again = LiveBatcher(uploader(rec), buffer=LiveBuffer(tmp_path / "live.sqlite3"))
    assert again.flush() == 10
    mark, values = [body["samples"] for _, body in rec.calls]
    assert [(m["tag"], m["value"]) for m in mark] == [("collector_dropped_values", 5.0)]
    assert [v["value"] for v in values] == [float(i) for i in range(5, 15)]
