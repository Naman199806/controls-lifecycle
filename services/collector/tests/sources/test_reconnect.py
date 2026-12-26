"""Brief 336: a dropped OPC UA link loses nothing it can get back, and names what it cannot.

The real collector runner and OPC UA source against plantsim's server (127.0.0.1, synthetic values). The link is
cut by a small TCP relay between them, so the server keeps running, as a PLC does when a cable is pulled."""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

pytest.importorskip("asyncua")
# test-only, from source: not every job that runs these tests installs the simulator
sys.path.append(str(Path(__file__).resolve().parents[3] / "plantsim" / "src"))

from collector.mapping.config import ConnectionConfig  # noqa: E402
from collector.mapping.runner import run_connection  # noqa: E402
from collector.opcua.readonly import OpcuaUnavailable  # noqa: E402
from collector.sources import OpcuaSource  # noqa: E402
from plantsim.servers.opcua import OpcuaPlc, free_port  # noqa: E402

CID = "0192aaaa-bbbb-7ccc-8ddd-000000000336"


class Relay:
    """TCP relay in front of the server. `cut()` drops every byte and refuses new connections until `restore()`."""

    def __init__(self, target_port: int) -> None:
        self.target, self.port, self.up = target_port, free_port(), True
        self._writers: list = []
        self._server = None

    async def start(self):
        self._server = await asyncio.start_server(self._accept, "127.0.0.1", self.port)

    async def _accept(self, reader, writer):
        if not self.up:
            writer.close()
            return
        r2, w2 = await asyncio.open_connection("127.0.0.1", self.target)
        self._writers += [writer, w2]

        async def pump(src, dst):
            try:
                while data := await src.read(65536):
                    if not self.up:
                        break
                    dst.write(data)
                    await dst.drain()
            except (ConnectionError, OSError):
                pass
            dst.close()

        await asyncio.gather(pump(reader, w2), pump(r2, writer))

    def cut(self):
        self.up = False
        for w in self._writers:
            w.transport.abort()
        self._writers = []

    def restore(self):
        self.up = True

    async def stop(self):
        self.cut()
        self._server.close()


class Api:
    def __init__(self, items):
        self.items = items
        self.stored: dict[tuple[str, str], object] = {}
        self.gaps: list[dict] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        body = json.loads(req.content) if req.content else {}
        if path.endswith("/collector/map"):
            return httpx.Response(200, json={"status": "on", "items": self.items})
        if path.endswith("/collector/signals"):
            for i in body["items"]:
                self.stored[(i["address"], i["ts"])] = i["value"]
        if path.endswith("/collector/gaps"):
            self.gaps += body["items"]
        return httpx.Response(200, json={})


def drop(tmp_path, *, history: bool, down_s: float, session_timeout_s: float, queue_size: int = 1000,
         source_class=OpcuaSource):
    """Publish a counter at 20/s, cut the link for `down_s`, restore. (published, api)."""
    published: dict[int, datetime] = {}

    async def scenario():
        plc = OpcuaPlc(history=history)
        await plc.put("GoodCount", 0, datetime.now(timezone.utc))
        await plc.start()
        relay = Relay(plc.port)
        await relay.start()
        address = plc.node_id("GoodCount")
        api = Api([{"address": address, "machine_id": "m1", "role": "good_count", "params": {}}])
        cfg = ConnectionConfig(api_url="https://api.example.test", api_key_env="K", connection_id=CID, kind="opcua",
                               source={}, state_dir=tmp_path, period_ms=100, flush_interval_s=0.1,
                               health_interval_s=0.2, map_refresh_s=1.0, reconnect_max_s=0.5)
        src = source_class(relay_url(plc, relay), session_timeout_s=session_timeout_s, queue_size=queue_size,
                          request_timeout_s=2.0)
        http = httpx.Client(base_url=cfg.api_url, transport=httpx.MockTransport(api))
        stop, stats = asyncio.Event(), {}
        task = asyncio.create_task(run_connection(cfg, source=src, http=http, stop=stop, stats_out=stats))
        running = True

        async def publish():
            k = 0
            while running:
                k += 1
                ts = datetime.now(timezone.utc)
                published[k] = ts
                await plc.put("GoodCount", k, ts)
                await asyncio.sleep(0.05)

        for _ in range(200):
            if stats.get("values"):
                break
            await asyncio.sleep(0.05)
        writer = asyncio.create_task(publish())
        await asyncio.sleep(1.5)
        relay.cut()
        await asyncio.sleep(down_s)
        relay.restore()
        await asyncio.sleep(6.0)
        running = False
        await writer
        await asyncio.sleep(1.5)
        stop.set()
        await task
        await relay.stop()
        await plc.stop()
        assert not plc.write_attempts
        return api

    return published, asyncio.run(asyncio.wait_for(scenario(), 90))


def relay_url(plc, relay):
    return plc.endpoint.replace(f":{plc.port}/", f":{relay.port}/")


def missing(published, api):
    stored = {v for v in api.stored.values()}
    return {k: ts for k, ts in published.items() if k not in stored}


def covered(ts, gaps):
    return any(datetime.fromisoformat(g["start"]) <= ts <= datetime.fromisoformat(g["end"]) for g in gaps)


def test_a_short_drop_loses_nothing_without_history(tmp_path):
    published, api = drop(tmp_path, history=False, down_s=3.0, session_timeout_s=60)
    assert missing(published, api) == {}
    assert api.gaps == []


def test_a_forgotten_session_is_filled_from_history_with_the_values_own_times(tmp_path):
    published, api = drop(tmp_path, history=True, down_s=6.0, session_timeout_s=1)
    assert missing(published, api) == {}
    assert api.gaps == []
    times = {v: datetime.fromisoformat(ts) for (_a, ts), v in api.stored.items()}
    assert all(abs((times[k] - ts).total_seconds()) < 0.002 for k, ts in published.items())


def test_a_forgotten_session_without_history_is_a_named_gap(tmp_path):
    published, api = drop(tmp_path, history=False, down_s=6.0, session_timeout_s=1)
    lost = missing(published, api)
    assert lost, "the server keeps no history, so the drop cannot be filled"
    assert api.gaps and all(covered(ts, api.gaps) for ts in lost.values())


def test_a_queue_that_overflowed_is_a_named_gap(tmp_path):
    published, api = drop(tmp_path, history=False, down_s=4.0, session_timeout_s=60, queue_size=10)
    lost = missing(published, api)
    assert lost and api.gaps and all(covered(ts, api.gaps) for ts in lost.values())


class _LostAgain(OpcuaSource):
    """The link comes back, the server's queue drains, and the link is lost again before the catch-up is done."""

    again = False

    async def catch_up(self, addresses, anchors, heard, *, resumed):
        if resumed and not self.again:
            self.again = True
            await asyncio.sleep(1.0)
            raise OpcuaUnavailable("the link was lost again")
        return await super().catch_up(addresses, anchors, heard, resumed=resumed)


def test_an_overflow_is_still_a_named_gap_when_the_link_is_lost_again_before_the_catch_up(tmp_path):
    published, api = drop(tmp_path, history=False, down_s=4.0, session_timeout_s=60, queue_size=10,
                          source_class=_LostAgain)
    lost = missing(published, api)
    assert lost and api.gaps and all(covered(ts, api.gaps) for ts in lost.values())


def test_a_link_lost_twice_with_a_queue_that_held_is_not_a_gap(tmp_path):
    published, api = drop(tmp_path, history=False, down_s=3.0, session_timeout_s=60, source_class=_LostAgain)
    assert missing(published, api) == {}
    assert api.gaps == []


@pytest.mark.parametrize("queue_size, down_s", [(10, 4.0), (1000, 3.0)])
def test_a_slow_take_over_does_not_hide_an_overflow_or_invent_one(tmp_path, monkeypatch, queue_size, down_s):
    """Values made between "what time is it" and the server emptying its queue push older ones out. The queue then
    holds few values from before the resume, and once looked as if it had room (84 lost values, no gap)."""
    from asyncua.client.ua_session import UaSession

    real = UaSession.transfer_subscriptions

    async def slow(self, params):
        await asyncio.sleep(0.35)
        return await real(self, params)

    monkeypatch.setattr(UaSession, "transfer_subscriptions", slow)
    published, api = drop(tmp_path, history=False, down_s=down_s, session_timeout_s=60, queue_size=queue_size)
    lost = missing(published, api)
    assert bool(lost) == bool(api.gaps) == (queue_size == 10)
    assert all(covered(ts, api.gaps) for ts in lost.values())
