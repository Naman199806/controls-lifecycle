"""E2E (brief 81): an admin connects MaintainX (key as a host secret) -> "Sync now" queues a job ->
the worker reads the CMMS (recorded synthetic JSON, GET only) -> machines and work orders appear through
the asset-register and work-order import paths -> Settings shows status, last sync and counts ->
the next sync is incremental -> disconnect.

Read-only toward the CMMS: every request the connector sends is asserted to be a GET. Runs against real
Postgres with RLS (STORE_TEST_DATABASE_URL); skips without it. No network: a replay transport answers.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
FIX = ROOT / "packages" / "parser" / "tests" / "cmms" / "fixtures"
KEY = "e2e-maintainx-key-never-shown"


def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
        if raw.execute("select to_regclass('public.integration')").fetchone()[0] is None:
            raw.execute((ROOT / "db" / "migrations" / "0022_integrations.sql").read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def flow(engine, monkeypatch):
    import jobqueue.client as jc
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from jobqueue.status import MemoryJobStore, set_store
    from parser.cmms.testing import RecordedTransport
    from worker import jobs_cmms

    from api.core.auth import AuthConfig, Authenticator, Principal, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.routes import assets, integrations, work_orders

    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('E2E CMMS') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})

    class Auth(Authenticator):
        def __init__(self):
            super().__init__(AuthConfig(), None)

        def authenticate(self, request):
            return Principal("user", str(uid), str(tid), frozenset({"admin", "plant:read", "ingest:write"}))

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr("api.routes.integrations.get_engine", lambda: engine)
    monkeypatch.setattr(jobs_cmms, "_store_engine", lambda: engine)
    monkeypatch.setenv("CMMS_MAINTAINX_E2E", KEY)

    recording = json.loads((FIX / "maintainx_recorded.json").read_text(encoding="utf-8"))
    transports: list = []
    real = jobs_cmms.sync_integration

    def with_replay(*a, **k):
        t = RecordedTransport(recording)
        transports.append(t)
        return real(*a, transport=t, llm_factory=lambda: None, **k)

    monkeypatch.setattr(jobs_cmms, "sync_integration", with_replay)
    monkeypatch.setattr(jc, "KINDS", (*jc.KINDS, "sync_cmms"))      # registered by the lead at merge
    jobs = MemoryJobStore()
    set_store(jobs)
    jc.set_dispatcher(lambda kind, kwargs: jobs_cmms.sync_cmms.apply(kwargs=kwargs))   # inline worker

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    for r in (integrations.router, assets.router, work_orders.router):   # not in api.main yet
        app.include_router(r)
    app.dependency_overrides[get_authenticator] = lambda: Auth()
    yield SimpleNamespace(c=TestClient(app, raise_server_exceptions=False), transports=transports, jobs=jobs,
                          recording=recording)
    jc.set_dispatcher(None)
    set_store(None)


def test_connect_sync_review_and_incremental_resync(flow):
    c = flow.c
    # 1. Admin connects MaintainX with the name of a host secret (the key itself stays on the server).
    r = c.post("/integrations", json={"kind": "maintainx", "secret_env": "CMMS_MAINTAINX_E2E"})
    assert r.status_code == 201, r.text
    iid = r.json()["id"]
    assert r.json()["status"] == "connected" and r.json()["last_sync_at"] is None

    # 2. Sync now -> job -> worker reads the CMMS, GET only.
    job = c.post(f"/integrations/{iid}/sync")
    assert job.status_code == 202, job.text
    st = flow.jobs.get(job.json()["job_id"])
    assert st.state == "succeeded", st
    assert KEY not in json.dumps(st.result, default=str)
    assert flow.transports[0].sent and {q.method for q in flow.transports[0].sent} == {"GET"}

    # 3. Settings shows status, last sync and counts.
    i = c.get(f"/integrations/{iid}").json()
    assert i["status"] == "ok" and i["last_sync_at"] and i["last_error_code"] is None
    assert (i["counts"]["machines_created"], i["counts"]["work_orders_imported"], i["counts"]["work_orders_matched"]) \
        == (3, 2, 2)
    assert i["synced_until"] == "2026-11-27T06:00:00+00:00"

    # 4. Machines came through the asset-register import path (same provenance, review queue).
    m = c.get(f"/assets/imports/{i['last_asset_import_id']}/machines").json()["items"]
    by_ext = {x["external_id"]: x for x in m}
    assert set(by_ext) == {"9001", "9002", "9003"}
    plc = by_ext["9002"]
    assert (plc["manufacturer"], plc["source_format"], plc["line_name"]) == \
        ("Rockwell Automation", "maintainx", "Packaging hall")
    assert plc["parent_machine_id"] == by_ext["9001"]["id"]
    assert i["counts"]["assets_rejected"] == 1                  # the record without an id
    # (GET /assets/imports/{id} needs 'maintainx' in that route's Format literal: PR integration note.)

    # 5. Work orders matched to those machines, through the work-order import path.
    wos = c.get(f"/machines/{plc['id']}/work-orders").json()["items"]
    assert [(w["external_id"], w["type"], w["part_ref"]) for w in wos] == [("30001", "corrective", "1769-PA4")]

    # 6. A new work order appears in the CMMS; the next sync reads from the cursor and adds only it.
    flow.recording["/workorders"][0]["workOrders"].append(
        {"id": 30005, "title": "Compressor overheating", "assetId": 9003, "categories": ["Corrective"],
         "createdAt": "2026-12-01T05:00:00Z", "updatedAt": "2026-12-01T05:00:00Z"})
    assert c.post(f"/integrations/{iid}/sync").status_code == 202
    assert flow.transports[1].sent[-1].params["updatedAt[gte]"] == "2026-11-27T06:00:00.000Z"   # MaintainX filter (OpenAPI)
    i2 = c.get(f"/integrations/{iid}").json()
    assert i2["counts"]["work_orders_read"] == 2            # the boundary record + the new one
    assert i2["counts"]["machines_created"] == 0 and i2["synced_until"] == "2026-12-01T05:00:00+00:00"
    comp = by_ext["9003"]["id"]
    assert {w["external_id"] for w in c.get(f"/machines/{comp}/work-orders").json()["items"]} == {"30002", "30005"}

    # 7. Disconnect: no more syncs; synced records stay.
    d = c.delete(f"/integrations/{iid}")
    assert d.json()["status"] == "disconnected"
    assert c.post(f"/integrations/{iid}/sync").status_code == 409
    assert len(c.get(f"/machines/{comp}/work-orders").json()["items"]) == 2
