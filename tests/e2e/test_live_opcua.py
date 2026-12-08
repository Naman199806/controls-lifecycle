"""E2E (brief 85): OPC UA server -> read-only collector -> POST /collector/samples + /collector/events ->
process parameters (brief 77) and downtime events (brief 75).

An in-process asyncua server on 127.0.0.1 plays the filler's PLC. The collector subscribes as an
anonymous, read-only session, buffers to disk and uploads with an API key (`ingest:write`) through the
real authenticator. The API runs on the in-memory store stand-ins (services/api/tests); the real store
is covered by packages/store/tests/test_live_db.py. Nothing is ever written to the PLC by the collector:
the test itself changes values server-side, the way the machine would.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

pytest.importorskip("asyncua")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "collector" / "tests" / "opcua"))

KEY = "e2e-collector-key"


@pytest.fixture
def api(monkeypatch):
    from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
    from api.routes import collector_ingest, machines, plants, process
    from live_fake import install_fake_live
    from process_fake import install_fake_process
    from v3_harness import install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    proc = install_fake_process(monkeypatch, db)
    live = install_fake_live(monkeypatch, db, proc)
    c, _ = make_client(plants.router, machines.router, process.router)    # an engineer's session
    c.app.dependency_overrides[process.llm_or_none] = lambda: None
    pid = c.post("/plants", json={"name": "Plant 1"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Filler 3"}).json()["id"]

    # The collector's own app: collector routes behind the real API-key authenticator.
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.errors import ErrorMiddleware, install_error_handlers

    keys = InMemoryKeyStore()
    keys.add(KEY, ApiKeyRecord(tenant_id=principal().tenant_id, scopes=frozenset({"ingest:write"}),
                               name="line 1 OPC UA collector", created_by=principal().user_id))
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(collector_ingest.router)       # until main.py registers it (integration note)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="prod"), keys)
    collector_http = TestClient(app, base_url="https://api.example.test", headers={"X-API-Key": KEY},
                                raise_server_exceptions=False)
    return c, collector_http, live, mid


def test_opcua_values_and_states_reach_the_api(api, tmp_path):
    from collector.opcua import parse_opcua_config, run_collector
    from opcua_testserver import run, running_server

    engineer, collector_http, live, mid = api

    async def scenario():
        async with running_server() as plc:
            cfg = parse_opcua_config({
                "api_url": "https://api.example.test", "api_key_env": "COLLECTOR_API_KEY",
                "state_dir": str(tmp_path / "opcua-state"), "flush_interval_s": 0.2,
                "opcua": {
                    "endpoint": plc.endpoint, "mode": "subscribe", "interval_ms": 100,
                    "tags": [{"node_id": plc.node_id("FillWeight"), "machine_id": mid, "tag": "Fill weight",
                              "unit": "g"},
                             {"node_id": plc.node_id("LineSpeed"), "machine_id": mid, "tag": "Line speed",
                              "unit": "bpm"}],
                    "states": [{"node_id": plc.node_id("State"), "machine_id": mid, "running": [1],
                                "stopped": [0], "idle": [2], "faulted": [3],
                                "reason_node_id": plc.node_id("FaultCode"),
                                "reasons": {"F12": "Jam at infeed"}}]}})
            stop = asyncio.Event()
            stats: dict = {}
            task = asyncio.create_task(run_collector(cfg, http=collector_http, stop=stop, stats_out=stats))
            await asyncio.sleep(1.0)                                  # first values: running, 500 g
            for w in (500.4, 499.6, 500.9):
                await plc.set("FillWeight", w)
                await asyncio.sleep(0.25)
            await plc.set("FaultCode", "F12")                         # the filler jams
            await asyncio.sleep(0.3)
            await plc.set("State", 3)
            await asyncio.sleep(0.6)
            await plc.set("FaultCode", "")
            await plc.set("State", 1)                                 # cleared, running again
            for _ in range(80):
                if any(not d["is_open"] for d in live.downtime) and stats.get("sent_samples", 0) >= 5:
                    break
                await asyncio.sleep(0.1)
            stop.set()
            await task
            return stats

    stats = run(scenario(), timeout=60)
    assert stats["connected"] is False and stats.get("writable_nodes") == 0

    # Samples landed in process parameters (brief 77 evaluates them on its next run)
    params = {p["name"]: p for p in engineer.get(f"/machines/{mid}/process/parameters").json()["items"]}
    assert params["Fill weight"]["unit"] == "g" and params["Fill weight"]["sample_count"] >= 4
    assert params["Fill weight"]["last_value"] == pytest.approx(500.9)
    assert params["Line speed"]["sample_count"] >= 1

    # The fault became one closed downtime event with its reason (brief 75's KPIs read these)
    assert len(live.downtime) == 1
    ev = live.downtime[0]
    assert ev["machine_id"] == mid and ev["source"] == "opcua" and not ev["is_open"]
    assert ev["live_state"] == "faulted" and ev["reason_code"] == "F12" and ev["reason_text"] == "Jam at infeed"
    assert ev["ended_at"] > ev["started_at"]

    # The settings page sees the source alive
    src = collector_http.get("/collector/sources")
    assert src.status_code == 403                                     # the collector key cannot read
    sources = list(live.sources.values())
    assert len(sources) == 1 and sources[0][1].state == "running" and sources[0][1].last_seen is not None
    assert set(sources[0][1].tag_map) == {"Fill weight", "Line speed"}
