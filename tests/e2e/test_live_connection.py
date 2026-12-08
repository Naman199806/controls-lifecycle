"""E2E (brief 113): connect a fake OPC UA source for one line, map its tags, events flow, and the machine's
Performance data (GET /lines/{id}/kpis, which the Performance page reads) shows OEE and downtime with no file import.

An in-process asyncua server on 127.0.0.1 plays the filler's PLC (the test changes values server-side, the way the
machine would). The collector runs `collector.mapping.run_connection` with `collector.sources.OpcuaSource`, an
anonymous read-only session, and uploads through the real API-key authenticator (`ingest:write`). An engineer's
session walks the wizard: create, see the test result and suggestions, confirm the map, preview, turn on.
The API runs on the in-memory store stand-ins (services/api/tests); the real store and RLS are covered by
packages/store/tests/test_connections_db.py and services/api/tests/test_connections_db.py.
"""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytest.importorskip("asyncua")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "collector" / "tests" / "opcua"))

KEY = "e2e-connection-key"


@pytest.fixture
def api(monkeypatch):
    import store
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.routes import connections, kpis, machines, plants
    from connections_fake import install_fake_connections
    from kpis_fake import FakeRiskScores
    from v3_harness import install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    conns, kpi_store, incidents = install_fake_connections(monkeypatch, db)
    monkeypatch.setattr(store, "risk_scores", FakeRiskScores(), raising=False)
    engineer, _ = make_client(plants.router, machines.router, connections.router, kpis.router)
    pid = engineer.post("/plants", json={"name": "Plant 1"}).json()["id"]
    lid = engineer.post(f"/plants/{pid}/lines", json={"name": "Line 1"}).json()["id"]
    mid = engineer.post(f"/lines/{lid}/machines", json={"name": "Filler3"}).json()["id"]

    keys = InMemoryKeyStore()
    keys.add(KEY, ApiKeyRecord(tenant_id=principal().tenant_id, scopes=frozenset({"ingest:write"}),
                               name="line 1 live connection", created_by=principal().user_id))
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(connections.router)            # until main.py registers it (integration note)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="prod"), keys)
    collector_http = TestClient(app, base_url="https://api.example.test", headers={"X-API-Key": KEY},
                                raise_server_exceptions=False)
    return engineer, collector_http, kpi_store, lid, mid


def test_connect_map_events_flow_and_performance_shows_oee(api, tmp_path):
    from asyncua import ua

    from collector.mapping import ConnectionConfig, run_connection
    from collector.sources import OpcuaSource
    from opcua_testserver import run, running_server

    engineer, collector_http, kpi_store, lid, mid = api

    # 1. Pick the source and name the endpoint: no secrets go to the API
    r = engineer.post("/connections", json={"line_id": lid, "kind": "opcua", "endpoint_label": "Line 1 PLC"})
    assert r.status_code == 201, r.text
    conn = r.json()
    cid = conn["id"]
    assert "password_env" in conn["collector_config"]
    state: dict = {}

    async def scenario():
        async with running_server() as plc:
            parent = await plc.nodes["State"].get_parent()
            plc.nodes["GoodCount"] = await parent.add_variable(ua.NodeId("Filler3.GoodCount", plc.ns), "GoodCount",
                                                               0, ua.VariantType.Int32)
            cfg = ConnectionConfig(api_url="https://api.example.test", api_key_env="COLLECTOR_API_KEY",
                                   connection_id=cid, kind="opcua", source={}, state_dir=tmp_path / "conn",
                                   flush_interval_s=0.1, health_interval_s=0.2, map_refresh_s=0.2, period_ms=50)
            stop = asyncio.Event()
            stats: dict = {}
            task = asyncio.create_task(run_connection(cfg, source=OpcuaSource(plc.endpoint), http=collector_http,
                                                      stop=stop, stats_out=stats))

            # 2. Test connection + browse: the collector reports what it can see
            for _ in range(100):
                if engineer.get(f"/connections/{cid}").json()["status"] == "tested":
                    break
                await asyncio.sleep(0.05)
            b = engineer.get(f"/connections/{cid}/browse").json()
            sug = {x["name"]: x for x in b["suggestions"]}
            assert sug["Filler3/State"]["role"] == "run_state" and sug["Filler3/State"]["machine_id"] == mid
            assert sug["Filler3/GoodCount"]["role"] == "good_count"
            assert sug["Filler3/FaultCode"]["role"] == "fault_code"

            # 3. A person confirms the suggestions (adding the ideal cycle time and fault texts)
            params = {"good_count": {"ideal_cycle_seconds": 0.01}, "fault_code": {"reasons": {"F12": "Jam at infeed"}},
                      "run_state": {"running": [1], "stopped": [0], "idle": [2], "faulted": [3]}}
            items = [{"address": sug[n]["address"], "machine_id": mid, "role": sug[n]["role"],
                      "params": params.get(sug[n]["role"], {})}
                     for n in ("Filler3/State", "Filler3/GoodCount", "Filler3/FaultCode")]
            r = engineer.put(f"/connections/{cid}/map", json={"items": items})
            assert r.status_code == 200, r.text

            # 4. The machine runs, jams (F12), recovers; counts go up
            for _ in range(100):
                if stats.get("subscribed") == 3:
                    break
                await asyncio.sleep(0.05)
            for n in (100, 200, 300):
                await plc.set("GoodCount", n)
                await asyncio.sleep(0.15)
            await plc.set("FaultCode", "F12")
            await asyncio.sleep(0.2)
            await plc.set("State", 3)
            await asyncio.sleep(1.2)
            await plc.set("FaultCode", "")
            await plc.set("State", 1)
            for n in (400, 500):
                await plc.set("GoodCount", n)
                await asyncio.sleep(0.15)
            await asyncio.sleep(0.5)

            # 5. Preview before turning on: events are there, nothing is saved yet
            p = engineer.get(f"/connections/{cid}/preview", params={"minutes": 10}).json()
            state["preview"] = p
            state["rows_before_on"] = (len(kpi_store.events), len(kpi_store.runs))

            # 6. Turn on: KPI rows are built; later values keep them current
            r = engineer.post(f"/connections/{cid}/status", json={"on": True})
            assert r.status_code == 200 and r.json()["status"] == "on"
            await plc.set("GoodCount", 600)
            await asyncio.sleep(0.6)
            stop.set()
            await task
            state["stats"] = stats

    run(scenario(), timeout=60)

    p = state["preview"]
    assert [(e["state"], e["reason_code"]) for e in p["events"]] == [
        ("running", None), ("faulted", "F12"), ("running", None)]
    assert p["events"][1]["reason_text"] == "Jam at infeed" and p["events"][1]["refs"]
    (pm,) = p["machines"]
    assert pm["good"] == 500 and pm["failures"] == 1 and pm["availability"] < 1
    assert state["rows_before_on"] == (0, 0)
    assert state["stats"]["sent"] >= 8 and state["stats"]["buffered"] == 0

    # 7. The machine Performance page's data: OEE, downtime by reason and MTBF/MTTR, with no file import
    end = (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()
    k = engineer.get(f"/lines/{lid}/kpis", params={"days": 1, "end": end}).json()
    (m,) = [x for x in k["by_machine"] if x["key"] == mid]
    assert m["oee"] is not None and 0 < m["availability"] < 1 and m["inputs"]["good_count"] == 600
    (loss,) = [x for x in k["pareto_machine"] if x["machine_id"] == mid]
    assert loss["minutes"] > 0
    assert k["top_losses"][0]["reason_code"] == "F12"
    (rel,) = [x for x in k["reliability"] if x["machine_id"] == mid]
    assert rel["failures"] == 1 and rel["mttr_minutes"] > 0
    assert all(e.source_file == f"conn:{cid}" for e in kpi_store.events)          # from the connection, not a file
    assert engineer.get(f"/connections/{cid}/health").json()["status"] in ("ok", "degraded")
