"""E2E (brief 302): a collector nobody visits. Everything here is SAMPLE data.

The real API routes on a real Postgres (all migrations, RLS), the real collector (``RemoteAgent``, ``run_connection``
over OPC UA, ``run_apply``) and plantsim's PLC on 127.0.0.1. Only the plant PC's service manager and the release
download are stand-ins (services/collector/tests/updates/fleet_host.py).

1. a tag map pushed from the cloud is applied by the running collector, and a second push during an internet outage
   loses nothing already read;
2. a bad release is rolled back by the collector itself, reported, never offered again and not promotable; a good one
   installs on the canary and can then go to every site;
3. diagnostics come back redacted; every change is in the plant's audit trail; nothing was ever written to the PLC.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

pytest.importorskip("asyncua")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "plantsim" / "src"))       # the CI e2e job does not install plantsim
sys.path.insert(0, str(ROOT / "services" / "collector" / "tests" / "updates"))

STAFF_KEY, COLLECTOR_KEY = "e2e-fleet-staff-key", "e2e-fleet-collector-key"


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    from store import make_engine

    eng = make_engine("postgresql+psycopg://" + url.split("://", 1)[1])
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
        for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
            raw.execute(f.read_text(encoding="utf-8"))
        raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def plant(engine, monkeypatch):
    """A sample company with one line, one machine and one OPC UA connection, and the app that serves it."""
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse

    from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.routes import collector_fleet, connections
    from store import connections as store_connections
    from store import lines, machines, plants, tenant_session

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(collector_fleet, "get_engine", lambda: engine)
    user = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": user})
        tenant = conn.execute(text("insert into tenant (name) values ('Sample Fleet Co') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tenant, "u": user})
    with tenant_session(engine, tenant, user) as s:
        line = lines.create(s, plants.create(s, "Sample plant").id, "Sample line")
        machine = machines.create(s, line.id, "Filler3")
        connection = store_connections.create(s, line.id, "opcua", "Sample PLC")

    keys = InMemoryKeyStore()
    keys.add(COLLECTOR_KEY, ApiKeyRecord(tenant_id=str(tenant), scopes=frozenset({"ingest:write"}),
                                         name="sample collector", created_by=str(user)))
    keys.add(STAFF_KEY, ApiKeyRecord(tenant_id=str(tenant), scopes=frozenset({"admin"}), name="sample staff",
                                     created_by=str(user)))
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(collector_fleet.router)
    app.include_router(connections.router)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="prod"), keys)
    internet = {"up": True}

    @app.middleware("http")
    async def outage(request: Request, call_next):
        if not internet["up"] and request.url.path.endswith("/collector/signals"):
            return JSONResponse({"detail": "sample outage"}, status_code=503)
        return await call_next(request)

    return app, internet, str(connection.id), str(machine.id)


def clients(app):
    from fastapi.testclient import TestClient

    def client(key):
        return TestClient(app, base_url="https://api.example.test", headers={"X-API-Key": key},
                          raise_server_exceptions=False)

    return client(STAFF_KEY), client(COLLECTOR_KEY)


def signals(machine_id, *names):
    roles = {"State": "run_state", "GoodCount": "good_count", "FaultCode": "fault_code"}
    return [{"address": f"ns=2;s=Filler3.{n}", "machine_id": machine_id, "role": roles[n],
             "params": {"ideal_cycle_seconds": 1} if n == "GoodCount" else {}} for n in names]


def stored(engine, address):
    with engine.begin() as conn:
        return [r[0] for r in conn.execute(text("select value_num from connection_signal_all where address = :a "
                                                "order by ts"), {"a": address})]


async def until(predicate, what, seconds=20.0):
    for _ in range(int(seconds / 0.05)):
        if predicate():
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


def test_a_pushed_tag_map_is_applied_without_losing_data(engine, plant, tmp_path):
    from collector.mapping import ConnectionConfig, run_connection
    from collector.sources import OpcuaSource
    from collector.updates import RemoteAgent, apply_settings
    from plantsim.servers.opcua import OpcuaPlc

    app, internet, cid, mid = plant
    staff, collector_http = clients(app)
    state = tmp_path / "state"
    agent = RemoteAgent(collector_http, site="Sample line", state_dir=state, version="1.0.0")
    assert agent.run_once(), agent.last_error
    (row,) = staff.get("/collector-fleet").json()["items"]
    r = staff.put(f"/collector-fleet/{row['id']}/config",
                  json={"document": {"signals": {cid: signals(mid, "State", "GoodCount")}}, "note": "first map"})
    assert r.status_code == 200, r.text
    assert r.json()["collector"]["pending_config"] is True
    assert agent.run_once() and agent.run_once()
    assert staff.get("/collector-fleet").json()["items"][0]["pending_config"] is False

    stats: dict = {}

    async def scenario():
        plc = OpcuaPlc()
        await plc.start()
        try:
            base = ConnectionConfig(api_url="https://api.example.test", api_key_env="K", connection_id=cid,
                                    kind="opcua", source={}, state_dir=state, flush_interval_s=0.1,
                                    health_interval_s=0.5, map_refresh_s=0.2, period_ms=100)
            cfg = apply_settings(base, state)
            stop = asyncio.Event()
            task = asyncio.create_task(run_connection(cfg, source=OpcuaSource(plc.endpoint), http=collector_http,
                                                      stop=stop, stats_out=stats))
            await until(lambda: stats.get("subscribed") == 2, "the pushed map")

            async def count(n):
                before = stats["values"]
                await plc.put("GoodCount", n, datetime.now(timezone.utc))
                await until(lambda: stats["values"] > before, f"count {n}")

            await count(1)
            internet["up"] = False                                     # the plant's internet drops
            for n in (2, 3, 4):
                await count(n)
            staff.put(f"/collector-fleet/{row['id']}/config", json={"document": {
                "signals": {cid: signals(mid, "State", "GoodCount", "FaultCode")}}, "note": "add the fault code"})
            assert agent.run_once()
            await until(lambda: stats.get("subscribed") == 3, "the second map")
            await count(5)
            before = stats["values"]
            await plc.put("FaultCode", "F12", datetime.now(timezone.utc))
            await until(lambda: stats["values"] > before, "the fault code to be read")
            internet["up"] = True
            await until(lambda: stats.get("buffered") == 0 and stored(engine, "ns=2;s=Filler3.GoodCount")[-1:] == [5],
                        "the buffer to empty")
            stop.set()
            await task
            assert plc.write_attempts == []                           # read-only toward the PLC, always
        finally:
            await plc.stop()

    asyncio.run(asyncio.wait_for(scenario(), 90))
    counts = stored(engine, "ns=2;s=Filler3.GoodCount")
    assert [n for n in (1, 2, 3, 4, 5) if n not in counts] == []
    assert stats["dropped"] == 0 and stats["evicted"] == 0
    with engine.begin() as conn:
        assert conn.execute(text("select count(*) from connection_signal_all where value_text = 'F12'")).scalar_one() == 1

    r = staff.post(f"/collector-fleet/{row['id']}/config/1/revert")     # and back again
    assert r.status_code == 200 and r.json()["configs"][0]["reverted_from"] == 1
    assert agent.run_once()
    assert "FaultCode" not in (state / "remote-config" / f"{cid}.signals.toml").read_text()


def test_bad_release_rolls_back_good_one_promotes_and_diagnostics_are_redacted(engine, plant, tmp_path):
    from fleet_host import API, SampleHost, signed

    from collector.diagnostics import collect
    from collector.doctor import Check
    from collector.updates import RemoteAgent, manifest, run_apply

    app, _, _, _ = plant
    staff, collector_http = clients(app)
    pem, public = manifest.generate_key()
    program, data = tmp_path / "program", tmp_path / "data"
    state = data / "state"
    state.mkdir(parents=True)
    host = SampleHost(program, state, {"9.9.0": "silent", "9.9.1": "healthy"})
    host.clock = datetime.now(timezone.utc)
    (program / manifest.KEY_FILE).write_text(public)
    (state / "audit.jsonl").write_text('{"event":"upload","plc":"10.4.4.4","password":"hunter2"}\n')

    class Cfg:
        state_dir, api_url, proxy, folders = state, API, None, ()

    def agent(version):
        return RemoteAgent(collector_http, site="Sample canary", state_dir=state, version=version,
                           diagnostics=lambda: collect(Cfg, secrets=[COLLECTOR_KEY], offset=lambda u, p: 0.2,
                                                       network_check=lambda c: [Check("DNS", True, "10.9.9.9")]))

    def mine():
        return next(c for c in staff.get("/collector-fleet").json()["items"] if c["site"] == "Sample canary")

    assert agent("1.0.0").run_once()
    cid = mine()["id"]
    assert staff.put(f"/collector-fleet/{cid}/ring", json={"ring": "canary"}).status_code == 200

    # the bad version
    assert staff.post("/collector-fleet/releases", json=signed(pem, "9.9.0")).status_code == 201
    assert agent("1.0.0").run_once()
    res = run_apply(program, data, host, api_url=API, current="1.0.0")
    assert res.status == "rolled_back", res.detail
    assert host.current == host.exe and host.running
    assert agent("1.0.0").run_once()
    after = mine()
    assert (after["update_status"], after["update_version"], after["version"]) == ("rolled_back", "9.9.0", "1.0.0")
    assert not (state / "release-offer.json").exists()
    r = staff.post("/collector-fleet/releases/9.9.0/promote")
    assert r.status_code == 409 and "rolled it back" in r.json()["error"]["message"]

    # the good one
    assert staff.post("/collector-fleet/releases", json=signed(pem, "9.9.1")).status_code == 201
    assert agent("1.0.0").run_once()
    res = run_apply(program, data, host, api_url=API, current="1.0.0")
    assert res.status == "updated", res.detail
    assert agent("9.9.1").run_once()
    assert mine()["version"] == "9.9.1"
    assert staff.post("/collector-fleet/releases/9.9.1/promote").status_code == 200

    # diagnostics, one button
    assert staff.post(f"/collector-fleet/{cid}/diagnostics").status_code == 201
    assert agent("9.9.1").run_once()
    done = staff.get(f"/collector-fleet/{cid}").json()["diagnostics"][0]
    assert done["received_at"]
    bundle = staff.get(f"/collector-fleet/{cid}/diagnostics/{done['id']}").json()["bundle"]
    text_ = json.dumps(bundle)
    for leak in ("10.4.4.4", "10.9.9.9", "hunter2", COLLECTOR_KEY):
        assert leak not in text_
    assert bundle["versions"]["collector"] and bundle["clock_offset_s"] == 0.2

    with engine.begin() as conn:
        actions = {r[0] for r in conn.execute(text("select action from audit_log where target_table = "
                                                   "'fleet_collector' and target_id = :i"), {"i": cid})}
    assert {"collector.ring.changed", "collector.diagnostics.requested"} <= actions


def test_a_release_we_did_not_sign_is_refused_and_the_fleet_page_says_why(engine, plant, tmp_path):
    """Brief 326: somebody who controls the server can offer anything; the installed updater only takes our signature."""
    from fleet_host import API, SampleHost, signed

    from collector import signing
    from collector.updater import run_update
    from collector.updates import RemoteAgent

    class PlantPc(SampleHost):
        def local_hour(self):
            return 3

    app, _, _, _ = plant
    staff, collector_http = clients(app)
    pem, public = signing.generate_key()
    stolen_server_pem, _ = signing.generate_key()
    program, data = tmp_path / "program", tmp_path / "data"
    state = data / "state"
    state.mkdir(parents=True)
    host = PlantPc(program, state)
    (program / signing.KEY_FILE).write_text(public)
    (data / "collector.toml").write_text(f'api_url = "{API}"\n')
    agent = RemoteAgent(collector_http, site="Sample refused", state_dir=state, version="1.0.0")
    assert agent.run_once()

    def mine():
        return next(c for c in staff.get("/collector-fleet").json()["items"] if c["site"] == "Sample refused")

    assert staff.put(f"/collector-fleet/{mine()['id']}/ring", json={"ring": "canary"}).status_code == 200
    assert staff.post("/collector-fleet/releases", json=signed(stolen_server_pem, "19.8.0")).status_code == 201
    assert agent.run_once()                                                # the offer reaches the plant PC
    res = run_update(program, data, host)
    assert res.status == "failed" and "signature does not match" in res.detail
    assert host.exe.read_bytes() == b"SAMPLE-EXE 1.0.0" and "download" not in host.calls
    assert agent.run_once()
    row = mine()
    assert (row["version"], row["update_status"], row["update_version"]) == ("1.0.0", "failed", None)
    assert row["update_detail"].startswith("refused:") and "signature does not match" in row["update_detail"]
