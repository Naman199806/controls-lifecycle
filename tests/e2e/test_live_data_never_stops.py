"""Brief 333, end to end: the real collector against plantsim's OPC UA server (SIMULATED line, sample data).

The API is a stand-in that keeps what it is sent. Clock jumps here move everything the collector reads the wall clock
for (``time.time`` and the API's Date header as this PC sees it); the real libfaketime run is
``tests/chaos/clock_stress.py`` in CI.
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

import httpx
import pytest

pytest.importorskip("asyncua")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "plantsim" / "src"))   # CI does not install it

from plantsim.servers.opcua import OpcuaPlc  # noqa: E402

from collector.mapping.config import ConnectionConfig  # noqa: E402
from collector.mapping.runner import run_connection  # noqa: E402
from collector.sources import OpcuaSource  # noqa: E402

CID = "0192e0aa-0000-7000-8000-000000000001"


class Api:
    def __init__(self, addresses: list[str]) -> None:
        self.addresses = addresses
        self.got: dict[str, list] = {a: [] for a in addresses}
        self.health: list[dict] = []
        self.ahead = 0.0                    # how far the collector PC's clock is from the server's

    def __call__(self, req: httpx.Request) -> httpx.Response:
        date = {"Date": format_datetime(datetime.now(timezone.utc) - timedelta(seconds=self.ahead), usegmt=True)}
        if req.url.path.endswith("/collector/map"):
            items = [{"address": a, "machine_id": "m1", "role": "good_count", "params": {}} for a in self.addresses]
            return httpx.Response(200, json={"status": "on", "items": items}, headers=date)
        body = json.loads(req.content)
        if req.url.path.endswith("/collector/signals"):
            for i in body["items"]:
                self.got[i["address"]].append(i["value"])
        if req.url.path.endswith("/collector/health"):
            self.health.append(body)
        return httpx.Response(200, json={}, headers=date)


async def until(what, seconds: float = 15.0) -> None:
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "not in time"
        await asyncio.sleep(0.05)


def drive(tmp_path, scenario) -> dict:
    """Start the simulated PLC and the collector, run ``scenario(plc, api, source, publish)``, stop both."""
    stats: dict = {}

    async def main() -> None:
        plc = OpcuaPlc()
        await plc.put("State", 1, datetime.now(timezone.utc))
        await plc.start()
        count, state = plc.node_id("GoodCount"), plc.node_id("State")
        api = Api([count, state])
        cfg = ConnectionConfig(api_url="https://api.example.test", api_key_env="", connection_id=CID, kind="opcua",
                               source={}, state_dir=tmp_path, flush_interval_s=0.1, health_interval_s=0.2,
                               map_refresh_s=0.2, period_ms=100, watch_every_s=0.2, watch_grace_s=1.0,
                               quiet_after_s=1.5)
        source, stop = OpcuaSource(plc.endpoint), asyncio.Event()
        http = httpx.Client(base_url=cfg.api_url, transport=httpx.MockTransport(api))
        task = asyncio.create_task(run_connection(cfg, source=source, http=http, stop=stop, stats_out=stats))
        k = 0

        async def publish(n: int) -> int:
            nonlocal k
            for _ in range(n):
                k += 1
                await plc.put("GoodCount", k, datetime.now(timezone.utc))
                await asyncio.sleep(0.15)
            return k

        try:
            await until(lambda: api.got[state])
            await scenario(plc, api, source, publish)
        finally:
            stop.set()
            await task
            await plc.stop()

    asyncio.run(asyncio.wait_for(main(), 90))
    return stats


async def kill_the_subscription(source: OpcuaSource) -> None:
    """The server forgets the monitored items; the subscription, its keep-alives and the link all stay."""
    for sub in source._session._subs:
        await sub.unsubscribe([item.server_handle for item in sub._monitored_items.values()])


def test_a_subscription_killed_on_a_live_link_recovers_with_the_value_the_server_holds(tmp_path):
    async def scenario(plc, api, source, publish):
        count = plc.node_id("GoodCount")
        k = await publish(5)
        await until(lambda: k in api.got[count])
        await kill_the_subscription(source)
        last = await publish(3)                              # then the line stops: only the server still holds it
        await until(lambda: last in api.got[count])
        last = await publish(5)                              # and the new subscription delivers again
        await until(lambda: set(range(last - 4, last + 1)) <= set(api.got[count]))
        assert any("newer values than were delivered" in h.get("resubscribed", {}).get("reason", "") for h in api.health)

    assert drive(tmp_path, scenario)["resubscribes"] == 1


def test_a_constant_tag_stays_quiet_and_is_not_reported_as_up(tmp_path):
    async def scenario(plc, api, source, publish):
        await asyncio.sleep(3.5)
        assert api.health[-1]["status"] == "quiet"

    assert drive(tmp_path, scenario)["resubscribes"] == 0


def test_the_pc_clock_jumping_back_and_forth_loses_nothing(tmp_path, monkeypatch):
    real = time.time

    async def scenario(plc, api, source, publish):
        count = plc.node_id("GoodCount")
        for jump in (600, 0, -600, 0, 3600, 0, -3600, 0):
            api.ahead = jump
            monkeypatch.setattr(time, "time", lambda ahead=jump: real() + ahead)
            k = await publish(8)
            await until(lambda: k in api.got[count])
        assert sorted(set(api.got[count]) - {0}) == list(range(1, k + 1))
        assert api.health[-1]["status"] == "up"

    assert drive(tmp_path, scenario)["resubscribes"] == 0


def test_one_slow_answer_from_the_server_does_not_drop_the_subscription(tmp_path):
    """asyncua's own probe gave up after 1 s and tore the session down, losing what was published until we were back."""
    async def scenario(plc, api, source, publish):
        count = plc.node_id("GoodCount")
        probe = source._session._c.nodes.server_state
        answer = probe.read_value

        async def slow():
            await asyncio.sleep(3)
            return await answer()

        probe.read_value = slow
        k = await publish(100)                               # 15 s: past the probe, however often it runs
        await until(lambda: k in api.got[count])
        assert sorted(set(api.got[count]) - {0}) == list(range(1, k + 1))

    stats = drive(tmp_path, scenario)
    assert stats.get("reconnects", 0) == 0 and stats["resubscribes"] == 0
