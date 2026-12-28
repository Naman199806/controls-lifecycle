"""E2E (brief 365): three machines on one OPC UA source are approved in groups. The real collector reads the waiting
tags while someone looks, their values show before anyone says yes, a tag spelled differently is asked about once,
four approvals cover eight signals and the log names each one. Sample data; the API runs on the in-memory stand-ins."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("asyncua")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "collector" / "tests" / "opcua"))

KEY = "e2e-signal-groups-key"


@pytest.fixture
def api(monkeypatch):
    import store
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.routes import connections, machines, plants, signal_groups
    from connections_fake import install_fake_connections
    from v3_harness import install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    install_fake_connections(monkeypatch, db)
    said: dict[str, str] = {}
    audit: list[str] = []
    monkeypatch.setattr(store, "known_names", SimpleNamespace(
        aliases=lambda s: SimpleNamespace(machine=lambda name, line_id=None: said.get(name))), raising=False)
    monkeypatch.setattr(store, "audit", SimpleNamespace(
        record=lambda s, action, **kw: audit.append(f"{action} {kw['detail']['address']}")), raising=False)
    person, _ = make_client(plants.router, machines.router, connections.router, signal_groups.router)
    pid = person.post("/plants", json={"name": "Sample plant"}).json()["id"]
    lid = person.post(f"/plants/{pid}/lines", json={"name": "Sample line"}).json()["id"]
    ids = {n: person.post(f"/lines/{lid}/machines", json={"name": n}).json()["id"]
           for n in ("Filler3", "Capper", "Labeler")}

    keys = InMemoryKeyStore()
    keys.add(KEY, ApiKeyRecord(tenant_id=principal().tenant_id, scopes=frozenset({"ingest:write"}),
                               name="sample plant PC", created_by=principal().user_id))
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(connections.router)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="prod"), keys)
    collector = TestClient(app, base_url="https://api.example.test", headers={"X-API-Key": KEY},
                           raise_server_exceptions=False)
    return SimpleNamespace(person=person, collector=collector, line=lid, ids=ids, said=said, audit=audit)


def test_values_show_before_approval_and_four_approvals_map_three_machines(api, tmp_path):
    from asyncua import ua

    from collector.mapping import ConnectionConfig, run_connection
    from collector.sources import OpcuaSource
    from opcua_testserver import run, running_server

    person, base = api.person, f"/lines/{api.line}/signal-groups"
    cid = person.post("/connections", json={"line_id": api.line, "kind": "opcua",
                                            "endpoint_label": "Sample PLC"}).json()["id"]

    async def until(what, why):
        for _ in range(200):
            got = what()
            if got:
                return got
            await asyncio.sleep(0.05)
        raise AssertionError(why)

    async def scenario():
        async with running_server() as plc:
            # The Filler3 of the test server is stopped; a capper and a mislabelled labeller beside it, also stopped.
            await plc.set("State", 0)
            objects = plc.server.nodes.objects
            filler = await objects.get_child(f"{plc.ns}:Filler3")
            await filler.add_variable(ua.NodeId("Filler3.GoodCount", plc.ns), "GoodCount", 7, ua.VariantType.Int32)
            for folder in ("Capper", "Labeller"):
                obj = await objects.add_object(plc.ns, folder)
                await obj.add_variable(ua.NodeId(f"{folder}.State", plc.ns), "State", 0, ua.VariantType.Int32)
                await obj.add_variable(ua.NodeId(f"{folder}.GoodCount", plc.ns), "GoodCount", 3, ua.VariantType.Int32)
            cfg = ConnectionConfig(api_url="https://api.example.test", api_key_env="COLLECTOR_API_KEY",
                                   connection_id=cid, kind="opcua", source={}, state_dir=tmp_path / "conn",
                                   flush_interval_s=0.1, health_interval_s=0.2, map_refresh_s=0.2, period_ms=50)
            stop, stats = asyncio.Event(), {}
            task = asyncio.create_task(run_connection(cfg, source=OpcuaSource(plc.endpoint), http=api.collector,
                                                      stop=stop, stats_out=stats))
            try:
                await until(lambda: person.get(f"/connections/{cid}").json()["status"] == "tested", "no browse")
                first = person.get(base).json()
                assert [q["name"] for q in first["names"]] == ["Labeller"]
                assert all(i["value"] is None for g in first["groups"] for i in g["items"])
                assert all(g["held"] for g in first["groups"])                 # nothing to approve on trust

                assert person.post(f"{base}/read").status_code == 200          # someone is looking

                def read_all():
                    got = person.get(base).json()
                    items = [i for g in got["groups"] for i in g["items"]] + got["names"][0]["items"]
                    return got if all(i["value"] is not None for i in items) else None

                plan = await until(read_all, "no values before approval")
                assert not person.get(f"/connections/{cid}/map").json()["items"] and not api.audit

                api.said["Labeller"] = api.ids["Labeler"]                       # the person answers
                plan = person.get(base).json()
                assert not plan["names"] and not plan["singles"]
                assert [(g["role"], len(g["items"]), g["held"]) for g in plan["groups"]] == [
                    ("run_state", 3, []), ("good_count", 3, []), ("fault_code", 1, []), ("speed", 1, [])]
                for g in plan["groups"]:
                    items = [{"connection_id": cid, "address": i["address"], "machine_id": i["machine_id"],
                              **({"ideal_cycle_seconds": 2} if g["role"] == "good_count" else {})} for i in g["items"]]
                    r = person.post(f"{base}/approve", json={"group_key": g["key"], "items": items})
                    assert r.status_code == 200, r.text
                assert len(api.audit) == 8 and len(set(api.audit)) == 8
                await until(lambda: stats.get("subscribed") == 8, "the collector reads what was approved")
                assert person.post(f"/connections/{cid}/status", json={"on": True}).json()["status"] == "on"
            finally:
                stop.set()
                await task

    run(scenario(), timeout=90)
