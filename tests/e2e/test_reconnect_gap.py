"""Brief 336, end to end: the PLC link drops, the server keeps no history and forgets the session, and the line's
KPIs name the stretch as not read. Real collector and OPC UA source, plantsim's server, the real /connections and
KPI routes on the in-memory store. Synthetic data only; read-only toward the (simulated) PLC."""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytest.importorskip("asyncua")

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "services" / "api" / "tests"), str(ROOT / "services" / "collector" / "tests" / "sources")]


def test_a_dropped_plc_link_shows_as_a_gap_on_the_lines_kpis(tmp_path, monkeypatch):
    import store
    from api.routes import connections as routes
    from api.routes import kpis as kpi_routes
    from collector.mapping.config import ConnectionConfig
    from collector.mapping.runner import run_connection
    from collector.sources import OpcuaSource
    from connections_fake import install_fake_connections
    from kpis_fake import FakeRiskScores
    from plantsim.servers.opcua import OpcuaPlc
    from test_reconnect import Relay, relay_url
    from v3_harness import FakeSession, install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    install_fake_connections(monkeypatch, db)
    monkeypatch.setattr(store, "risk_scores", FakeRiskScores(), raising=False)
    client, _who = make_client(routes.router, kpi_routes.router)
    s = FakeSession(tenant_id=principal().tenant_id, user_id=principal().user_id)
    line = store.lines.create(s, store.plants.create(s, "Sample plant").id, "Sample line")
    machine = store.machines.create(s, line.id, "Filler (simulated)")

    async def scenario() -> tuple[str, datetime, datetime]:
        plc = OpcuaPlc()
        await plc.put("State", 1, datetime.now(timezone.utc))
        await plc.put("GoodCount", 0, datetime.now(timezone.utc))
        await plc.start()
        relay = Relay(plc.port)
        await relay.start()
        state, good = plc.node_id("State"), plc.node_id("GoodCount")
        cid = client.post("/connections", json={"line_id": str(line.id), "kind": "opcua",
                                                "endpoint_label": "Simulated PLC"}).json()["id"]
        r = client.put(f"/connections/{cid}/map", json={"items": [
            {"address": state, "machine_id": str(machine.id), "role": "run_state",
             "params": {"running": [1], "stopped": [0]}},
            {"address": good, "machine_id": str(machine.id), "role": "good_count",
             "params": {"ideal_cycle_seconds": 1}}]})
        assert r.status_code == 200, r.text
        assert client.post(f"/connections/{cid}/status", json={"on": True}).status_code == 200
        cfg = ConnectionConfig(api_url="http://testserver", api_key_env="K", connection_id=cid, kind="opcua",
                               source={}, state_dir=tmp_path, period_ms=100, flush_interval_s=0.1,
                               health_interval_s=0.2, map_refresh_s=1.0, reconnect_max_s=0.5)
        source = OpcuaSource(relay_url(plc, relay), session_timeout_s=1, request_timeout_s=2.0)
        stop, stats = asyncio.Event(), {}
        task = asyncio.create_task(run_connection(cfg, source=source, http=client, stop=stop, stats_out=stats))
        count, running = 0, True

        async def publish() -> None:
            nonlocal count
            while running:
                count += 1
                await plc.put("GoodCount", count, datetime.now(timezone.utc))
                await asyncio.sleep(0.2)

        writer = asyncio.create_task(publish())
        await asyncio.sleep(3.0)
        cut = datetime.now(timezone.utc)
        relay.cut()
        await asyncio.sleep(12.0)
        restored = datetime.now(timezone.utc)
        relay.restore()
        await asyncio.sleep(6.0)
        running = False
        await writer
        stop.set()
        await task
        await relay.stop()
        await plc.stop()
        assert not plc.write_attempts                    # nothing was ever written to the PLC
        return cid, cut, restored

    _cid, cut, restored = asyncio.run(asyncio.wait_for(scenario(), 90))
    k = client.get(f"/lines/{line.id}/kpis", params={"days": 1}).json()
    assert k["gaps"], "the stretch nothing could read is named on the line's KPIs"
    start = datetime.fromisoformat(k["gaps"][0]["start"])
    end = datetime.fromisoformat(k["gaps"][-1]["end"])
    assert cut - timedelta(seconds=8) <= start and end <= restored + timedelta(seconds=8)
    assert end - start >= timedelta(seconds=10)
    assert "no longer holds" in k["gaps"][0]["reason"]
