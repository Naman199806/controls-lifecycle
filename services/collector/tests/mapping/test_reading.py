"""Brief 368: the collector keeps, on its own disk, when each connection was really being read, and sends it."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx

from collector.mapping.buffer import SignalBuffer
from collector.mapping.config import ConnectionConfig
from collector.mapping.runner import run_connection
from collector.mapping.uplink import Uplink
from collector.sources.base import Node, Source, Value

CID = "0192e0aa-0000-7000-8000-000000000001"
T0 = datetime(2026, 12, 1, 6, 0, tzinfo=timezone.utc)


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def stretches(buffer):
    return [(r["start"], r["until"], r["ended"]) for r in buffer.reading_unsent()]


def test_a_stretch_grows_and_is_written_at_most_a_minute_late(tmp_path):
    b = SignalBuffer(tmp_path / "c.sqlite")
    for s in range(0, 301, 5):
        b.reading_good(at(s))
    b.close()                                                 # the power goes: nothing ends the stretch
    b = SignalBuffer(tmp_path / "c.sqlite")
    b.reading_recover()
    [(start, until, ended)] = stretches(b)
    assert start == at(0).isoformat() and ended == "power_off"
    assert at(240) <= datetime.fromisoformat(until) <= at(300)          # at most a minute early, never late
    b.close()


def test_ending_writes_the_last_good_moment_and_the_next_one_is_new(tmp_path):
    b = SignalBuffer(tmp_path / "c.sqlite")
    b.reading_good(at(0))
    b.reading_good(at(7))
    b.reading_end("source_down")
    b.reading_end("stopped")                                  # nothing is open: nothing changes
    b.reading_good(at(100))
    assert stretches(b) == [(at(0).isoformat(), at(7).isoformat(), "source_down"),
                            (at(100).isoformat(), at(100).isoformat(), None)]
    b.close()


def test_history_that_came_back_starts_the_new_stretch_where_the_old_one_ended(tmp_path):
    b = SignalBuffer(tmp_path / "c.sqlite")
    b.reading_good(at(0))
    b.reading_end("source_down")
    last = b.reading_last_end()
    b.reading_good(at(100), since=last)
    assert stretches(b)[1][0] == at(0).isoformat()
    b.close()


class Api:
    """The API as the collector sees it: keeps each stretch once by its id, like the server."""

    def __init__(self, *, old: bool = False) -> None:
        self.old, self.down, self.reading, self.bodies, self.orders = old, False, {}, [], []

    def handler(self, r: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("no internet")
        if r.url.path.endswith("/map"):
            return httpx.Response(200, json={"status": "on", "items": [{"address": "state", "role": "run_state"}]})
        body = json.loads(r.content or b"{}")
        if self.old and "reading" in body:
            return httpx.Response(422, json={"detail": "extra field"})
        self.bodies.append((r.url.path.rsplit("/", 1)[-1], body))
        for s in body.get("reading") or []:
            self.orders.append(s["start"])
            self.reading[s["id"]] = (s["start"], s["until"], s["ended"])
        return httpx.Response(200, json={})

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler), base_url="https://api.test")


def test_stretches_go_with_heartbeats_and_uploads_after_an_outage_in_order_and_only_once(tmp_path):
    api = Api()
    b = SignalBuffer(tmp_path / "c.sqlite")
    up = Uplink(api.client(), CID, clock=lambda: 0.0, wall=lambda: at(500).timestamp())
    api.down = True
    for start in (0, 100, 200):
        b.reading_good(at(start))
        b.reading_good(at(start + 50))
        b.reading_end("source_down")
    up.send_health("up", buffered=0, buffer=b)
    assert api.reading == {} and len(b.reading_unsent()) == 3
    api.down = False
    b.add([Value("state", 1, at(210))])
    assert up.flush(b).error is None
    assert api.orders == sorted(api.orders) and len(api.reading) == 3 and b.reading_unsent() == []
    up.send_health("up", buffered=0, buffer=b)
    assert api.bodies[-1][1]["reading"] == []                 # nothing to say, but it still says it keeps them
    b.close()


def test_an_older_api_still_takes_values_and_heartbeats(tmp_path):
    api = Api(old=True)
    b = SignalBuffer(tmp_path / "c.sqlite")
    b.reading_good(at(0))
    up = Uplink(api.client(), CID, clock=lambda: 0.0, wall=lambda: at(10).timestamp())
    b.add([Value("state", 1, at(1))])
    r = up.flush(b)
    assert (r.sent, r.dropped, r.error) == (1, 0, None)
    up.send_health("up", buffered=0, buffer=b)
    assert [k for k, _ in api.bodies] == ["signals", "health"] and len(b.reading_unsent()) == 1
    b.close()


class Fake(Source):
    kind = "sql"

    def __init__(self) -> None:
        super().__init__()
        self.dead = False

    async def connect(self):
        if self.dead:
            raise OSError("gone")

    async def check(self):
        if self.dead:
            raise OSError("gone")

    async def close(self):
        await self.unsubscribe()

    async def browse(self, path=None):
        return [Node("state", "state")]

    async def read(self, addresses):
        if self.dead:
            raise OSError("gone")
        return [Value("state", 0, at(0))]


def cfg(tmp_path):
    return ConnectionConfig(api_url="https://api.test", api_key_env="K", connection_id=CID, state_dir=tmp_path, kind="sql",
                            source={}, flush_interval_s=0.05, health_interval_s=0.05, map_refresh_s=0.05,
                            reconnect_max_s=0.05)


def test_the_running_loop_records_reading_ends_it_on_a_lost_source_and_on_a_stop(tmp_path, monkeypatch):
    from collector.mapping import runner

    monkeypatch.setattr(runner, "CHECK_EVERY_S", 0.02)
    api, source = Api(), Fake()

    async def main():
        stop = asyncio.Event()
        http = api.client()
        task = asyncio.create_task(run_connection(cfg(tmp_path), source=source, http=http, stop=stop))

        async def until(want):
            for _ in range(300):
                if want():
                    return
                await asyncio.sleep(0.02)
            raise AssertionError(api.reading)

        await until(lambda: any(e is None for _, _, e in api.reading.values()))
        source.dead = True
        await until(lambda: any(e == "source_down" for _, _, e in api.reading.values()))
        source.dead = False
        await until(lambda: len(api.reading) == 2)
        stop.set()
        await task

    asyncio.run(main())
    b = SignalBuffer(tmp_path / f"connection-{CID}.sqlite")
    assert b.reading_last_end() is not None and all(r["ended"] for r in b.reading_unsent())
    b.close()
    assert sorted(e for _, _, e in api.reading.values()) == ["source_down", "stopped"]
