"""Brief 363: "slow down" from the server paces the backlog; it is not a failure with a growing wait."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone

import httpx

from collector.mapping.buffer import SignalBuffer
from collector.mapping.uplink import Uplink
from collector.sources.base import Value


def test_a_429_waits_as_asked_and_does_not_back_off(tmp_path):
    answers = [429, 429, 429, 200]
    now = [1000.0]

    def server(request: httpx.Request) -> httpx.Response:
        code = answers.pop(0)
        return httpx.Response(code, json={}, headers={"Retry-After": "2"} if code == 429 else {})

    buffer = SignalBuffer(tmp_path / "connection-a.sqlite")
    buffer.add([Value("count", 1, datetime(2026, 12, 1, tzinfo=timezone.utc))])
    up = Uplink(httpx.Client(base_url="https://api.example.test", transport=httpx.MockTransport(server)), "c",
                clock=lambda: now[0])
    for _ in range(3):
        assert up.flush(buffer).error == "HTTP 429" and buffer.count() == 1
        assert up.flush(buffer).skipped
        now[0] += 2.1
    assert up.flush(buffer).sent == 1 and buffer.count() == 0
    buffer.close()


def test_when_the_link_is_back_the_live_lane_holds_what_is_read_now_not_two_hours(tmp_path):
    t0 = 1_000_000.0
    buffer = SignalBuffer(tmp_path / "connection-a.sqlite")
    for minute in range(5 * 60):                                  # five hours with no server, the last flush long ago
        buffer.add([Value("count", minute, datetime.fromtimestamp(t0 + 60 * minute, timezone.utc))], now=t0 + 60 * minute)
        if minute == 3 * 60:
            buffer.split_lanes(t0 + 60 * minute)
    buffer.split_lanes(t0 + 5 * 3600)
    live = buffer.next_batch(5_000, live=True)
    assert live is None or len(live["items"]) <= 2
    assert len(buffer.next_batch(5_000)["items"]) >= 298            # everything older goes in the backlog, in order
    buffer.close()


def test_a_slow_server_still_gets_the_backlog_while_live_values_go_beside_it(tmp_path):
    now = [1000.0]
    sent: list[int] = []

    def server(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/signals"):
            sent.append(len(json.loads(request.content)["items"]))
            now[0] += 6.0                                          # slower than the live lane's own five seconds
            buffer.add([Value("count", len(sent), datetime.now(timezone.utc))])      # the plant keeps talking
        return httpx.Response(200, json={})

    buffer = SignalBuffer(tmp_path / "connection-a.sqlite")
    old = time.time() - 3 * 3600
    buffer.add([Value("count", n, datetime.fromtimestamp(old + n / 100, timezone.utc)) for n in range(15_000)], now=old)
    buffer.add([Value("count", -1, datetime.now(timezone.utc))])
    up = Uplink(httpx.Client(base_url="https://api.example.test", transport=httpx.MockTransport(server)), "c",
                clock=lambda: now[0])
    up.flush(buffer)
    assert sent[:6].count(5_000) == 3, sent[:8]
    buffer.close()
