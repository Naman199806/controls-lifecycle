"""Live upload: disk buffer (survives restarts and offline periods), batches of at most 5000, backoff on
failure, permanent rejects dropped and counted, buffer cap. No network: httpx.MockTransport."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from uuid import UUID

import httpx
import pytest

from collector.upload import LiveBuffer, LiveUploader, http_client

M1 = UUID("0190d0a8-6a1e-7c2b-9a3e-000000000001")
M2 = UUID("0190d0a8-6a1e-7c2b-9a3e-000000000002")
T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


class FakeApi:
    def __init__(self, statuses=None):
        self.calls: list[tuple[str, dict]] = []
        self.statuses = list(statuses or [])

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.calls.append((request.url.path, body))
        status = self.statuses.pop(0) if self.statuses else 200
        if status == "down":
            raise httpx.ConnectError("no route to host")
        return httpx.Response(status, json={"ok": True})

    def client(self):
        return httpx.Client(base_url="https://api.example.test", transport=httpx.MockTransport(self),
                            headers={"X-API-Key": "k"})


@pytest.fixture
def buf(tmp_path):
    b = LiveBuffer(tmp_path / "live.sqlite3")
    yield b
    b.close()


def add_samples(buf, n, machine=M1, tag="T"):
    for i in range(n):
        buf.add_sample("opcua", machine, tag, T0 + timedelta(seconds=i), float(i), "bar")


def test_buffer_survives_restart(tmp_path):
    b = LiveBuffer(tmp_path / "live.sqlite3")
    add_samples(b, 3)
    b.add_event("opcua", M1, "stopped", T0, "F1", "Jam")
    b.close()
    b = LiveBuffer(tmp_path / "live.sqlite3")
    assert b.pending() == {"samples": 3, "events": 1}
    b.close()


def test_flush_posts_events_then_samples_grouped_by_machine(buf):
    add_samples(buf, 2, M1)
    add_samples(buf, 1, M2, tag="Speed")
    buf.add_event("opcua", M1, "faulted", T0, "F12", "Jam at infeed")
    api = FakeApi()
    up = LiveUploader(api.client(), buf)
    res = up.flush(now=0)
    assert res.sent_events == 1 and res.sent_samples == 3 and res.error is None
    paths = [p for p, _ in api.calls]
    assert paths == ["/collector/events", "/collector/samples", "/collector/samples"]
    ev = api.calls[0][1]
    assert ev == {"source": "opcua", "machine_id": str(M1), "events": [{
        "kind": "state", "state": "faulted", "ts": "2026-12-01T06:00:00+00:00", "reason_code": "F12",
        "reason_text": "Jam at infeed"}]}
    by_machine = {b["machine_id"]: b["samples"] for _, b in api.calls[1:]}
    assert by_machine[str(M1)] == [{"tag": "T", "ts": "2026-12-01T06:00:00+00:00", "value": 0.0, "unit": "bar"},
                                   {"tag": "T", "ts": "2026-12-01T06:00:01+00:00", "value": 1.0, "unit": "bar"}]
    assert buf.pending() == {"samples": 0, "events": 0}


def test_batches_are_capped_at_5000(buf):
    add_samples(buf, 5_003)
    api = FakeApi()
    LiveUploader(api.client(), buf).flush(now=0)
    assert [len(b["samples"]) for _, b in api.calls] == [5_000, 3]


def test_offline_keeps_data_and_backs_off(buf):
    add_samples(buf, 4)
    api = FakeApi(statuses=["down", "down", 503])
    up = LiveUploader(api.client(), buf)
    r1 = up.flush(now=100)
    assert r1.sent_samples == 0 and r1.retry_at == 105 and "unreachable" in r1.error
    assert up.flush(now=101).skipped                        # still backing off: no request
    assert len(api.calls) == 1
    r2 = up.flush(now=105)
    assert r2.retry_at == 115                               # 5 s, 10 s, 20 s ... capped
    r3 = up.flush(now=115)
    assert r3.retry_at == 135 and "503" in r3.error
    r4 = up.flush(now=135)
    assert r4.sent_samples == 4 and r4.error is None and buf.pending()["samples"] == 0
    assert up.flush(now=136).sent_samples == 0              # backoff reset after success


def test_auth_errors_keep_data(buf):
    add_samples(buf, 1)
    api = FakeApi(statuses=[401])
    r = LiveUploader(api.client(), buf).flush(now=0)
    assert r.retry_at is not None and buf.pending()["samples"] == 1


def test_permanent_rejects_are_dropped_and_counted(buf):
    add_samples(buf, 2, M1)
    add_samples(buf, 1, M2)
    api = FakeApi(statuses=[404, 200])                      # M1 unknown to the API (wrong machine_id)
    r = LiveUploader(api.client(), buf).flush(now=0)
    assert r.rejected_samples == 2 and r.sent_samples == 1 and buf.pending()["samples"] == 0
    assert buf.stats()["rejected"] == 2


def test_buffer_cap_drops_oldest_samples_not_events(tmp_path):
    b = LiveBuffer(tmp_path / "live.sqlite3", max_rows=10)
    b.add_event("opcua", M1, "stopped", T0)
    add_samples(b, 15)
    assert b.pending() == {"samples": 10, "events": 1}
    assert b.stats()["dropped"] == 5
    first = b.next_samples(limit=1)[0][1][0]
    assert first["value"] == 5.0
    b.close()


def test_http_client_sets_key_and_agent():
    c = http_client("https://api.example.test", "secret-key")
    assert c.headers["X-API-Key"] == "secret-key" and "collector" in c.headers["User-Agent"]
    assert str(c.base_url) == "https://api.example.test"
    c.close()
