"""E2E (brief 114): an admin connects a (fake) Copia and a (fake) SPARETECH account -> "Sync now" queues a job ->
the worker reads both partners through the real adapters (fake servers answer the documented reads) ->
a person confirms the proposed Copia device -> a new Copia backup appears as a PLC change of the machine with
Copia's commit message and author and a "view in Copia" link -> SPARETECH lifecycle data shows on a storeroom
part with its source, while a conflicting part waits in review and is never overwritten.

Read-only toward both partners: every request is asserted to be a documented read. Real Postgres with RLS
(STORE_TEST_DATABASE_URL); skips without it. No network.
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
PFIX = ROOT / "packages" / "parser" / "tests" / "fixtures"
V1 = (PFIX / "plc_change_v1.L5X").read_bytes()
V2 = (PFIX / "plc_change_v2.L5X").read_bytes()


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
        if raw.execute("select to_regclass('public.partner_connection')").fetchone()[0] is None:
            raw.execute((ROOT / "db" / "migrations" / "0046_partner_links.sql").read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


class MemDocs:
    def __init__(self):
        self.blobs: dict[tuple[str, str], bytes] = {}

    def put(self, ref, tenant, data):
        self.blobs[(str(tenant), ref)] = data

    def get(self, ref, tenant):
        return self.blobs[(str(tenant), ref)]


@pytest.fixture
def flow(engine, monkeypatch):
    import jobqueue.client as jc
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from integrations.copia import FAKE_BASE_URL, FakeCopiaServer
    from integrations.sparetech import FAKE_CREDENTIALS, FakeSparetechServer
    from jobqueue import configure_documents
    from jobqueue.status import MemoryJobStore, set_store
    from worker.tasks import partner_sync

    from api.core.auth import AuthConfig, Authenticator, Principal, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.routes import partners, plc_versions

    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('E2E Partners') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})

    class Auth(Authenticator):
        def __init__(self):
            super().__init__(AuthConfig(), None)

        def authenticate(self, request):
            return Principal("user", str(uid), str(tid),
                             frozenset({"admin", "plant:read", "plant:write", "review:write"}))

    copia = FakeCopiaServer(org="acme")
    sparetech = FakeSparetechServer()
    docs = MemDocs()
    configure_documents(docs)
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr("api.routes.partners.get_engine", lambda: engine)
    monkeypatch.setattr(partner_sync, "_store_engine", lambda: engine)
    monkeypatch.setenv("PARTNER_COPIA_E2E", copia.token)
    monkeypatch.setenv("PARTNER_SPARETECH_E2E", FAKE_CREDENTIALS)
    real = partner_sync.sync_partner
    monkeypatch.setattr(partner_sync, "sync_partner", lambda *a, **k: real(
        *a, copia_transport=copia, sparetech_transport=sparetech, sleep=lambda _s: None, **k))
    monkeypatch.setattr(jc, "KINDS", (*jc.KINDS, "sync_partner"))      # registered by the lead at merge
    jobs = MemoryJobStore()
    set_store(jobs)
    jc.set_dispatcher(lambda kind, kwargs: partner_sync.sync_partner_task.apply(kwargs=kwargs))   # inline worker

    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    for r in (partners.router, plc_versions.router):                   # not in api.main yet
        app.include_router(r)
    app.dependency_overrides[get_authenticator] = lambda: Auth()
    yield SimpleNamespace(c=TestClient(app, raise_server_exceptions=False), copia=copia, sparetech=sparetech,
                          jobs=jobs, engine=engine, tenant=(tid, uid), base=FAKE_BASE_URL)
    jc.set_dispatcher(None)
    set_store(None)
    configure_documents(None)


def _sync(flow, cid):
    r = flow.c.post(f"/partners/{cid}/sync")
    assert r.status_code == 202, r.text
    job = flow.jobs.get(r.json()["job_id"])
    assert job.state == "succeeded", job
    return job.result


def test_copia_revision_becomes_a_plc_change_and_sparetech_lifecycle_shows_with_its_source(flow):
    import store
    from store import lines, machines, plants

    c = flow.c
    with store.tenant_session(flow.engine, *flow.tenant) as s:
        line = lines.create(s, plants.create(s, "North").id, "Line 1")
        filler = machines.create(s, line.id, "Filler 3")
        room = s.conn.execute(text("insert into storeroom (tenant_id, name) values (:t, 'Main') returning id"),
                              {"t": s.tenant_id}).scalar_one()
        cpu = s.conn.execute(text("insert into storeroom_item (tenant_id, storeroom_id, raw_part_number, manufacturer, "
                                  "quantity) values (:t, :r, '6ES7 214-1AG40-0XB0', 'Siemens', 2) returning id"),
                             {"t": s.tenant_id, "r": room}).scalar_one()
        en2t = s.conn.execute(text("insert into storeroom_item (tenant_id, storeroom_id, raw_part_number, manufacturer, "
                                   "quantity) values (:t, :r, '1756-EN2T', 'Rockwell Automation', 1) returning id"),
                              {"t": s.tenant_id, "r": room}).scalar_one()

    # Partner side (fake servers, documented shapes): a DeviceLink device with a first backup; cleaned materials.
    dev = flow.copia.add_device("North", "Filler 3 PLC")
    flow.copia.backup(dev, V1, message="Baseline", author="Dana Ortiz")
    flow.sparetech.add_intent("change", {"MANU": "Siemens", "ART_NUM": "6ES7214-1AG40-0XB0", "DESC": "S7-1200 CPU",
                                         "LIFECYCLE": "Phase-out announced"}, plant="1000")
    flow.sparetech.add_intent("extension", {"MANU": "Allen-Bradley", "ART_NUM": "1756-EN2T"})

    # 1. Admin connects both, with host secrets.
    cp = c.post("/partners", json={"partner": "copia", "secret_env": "PARTNER_COPIA_E2E", "org": "acme",
                                   "base_url": flow.base})
    assert cp.status_code == 201, cp.text
    st = c.post("/partners", json={"partner": "sparetech", "secret_env": "PARTNER_SPARETECH_E2E",
                                   "environment": "sandbox", "field_map": {"lifecycle": "LIFECYCLE"}})
    assert st.status_code == 201, st.text

    # 2. First Copia sync: the device is proposed for Filler 3 by name; nothing imported before a person confirms.
    first = _sync(flow, cp.json()["id"])
    assert first["proposed"] >= 1 and first["revisions"] == 0
    review = c.get(f"/partners/{cp.json()['id']}/links", params={"review": "true"}).json()["items"]
    device = next(x for x in review if x["object_kind"] == "device")
    assert device["machine_id"] == str(filler.id) and device["status"] == "proposed"
    assert c.post(f"/partner-links/{device['id']}/confirm").json()["status"] == "confirmed"

    # 3. Sync: the baseline backup becomes version 1. A new Copia revision -> version 2 + a PLC change.
    assert _sync(flow, cp.json()["id"])["versions"] == 1
    flow.copia.backup(dev, V2, message="Raise jam timer to 4 s after Tuesday's stops", author="Sam Lee")
    third = _sync(flow, cp.json()["id"])
    assert (third["versions"], third["changes"]) == (1, 1)

    versions = c.get(f"/machines/{filler.id}/plc-versions").json()["items"]
    assert [v["source"] for v in versions] == ["sync", "sync"]
    assert "Sam Lee: Raise jam timer to 4 s" in versions[0]["note"]
    diff = c.get(f"/machines/{filler.id}/plc-diff").json()
    assert diff["to_version"]["id"] == versions[0]["id"] and sum(diff["counts"].values()) > 0
    view = c.get(f"/plc-versions/{versions[0]['id']}/copia").json()
    assert view["author"] == "Sam Lee" and view["url"].startswith(flow.base) and view["plc_change_id"] == diff["change_id"]

    # 4. SPARETECH: lifecycle shows on the part with its source; the conflicting part waits for a person.
    sres = _sync(flow, st.json()["id"])
    assert sres["linked"] == 1 and sres["needs_review"] == 1
    [fact] = c.get(f"/storeroom-items/{cpu}/partner-facts").json()["items"]
    assert fact["lifecycle"] == "Phase-out announced" and fact["source"] == "SPARETECH"
    assert fact["citation"].startswith("SPARETECH Sync API, change intent") and fact["source_url"].startswith("https://docs.sparetech.io")
    assert c.get(f"/storeroom-items/{en2t}/partner-facts").json()["items"] == []
    [conflict] = c.get(f"/partners/{st.json()['id']}/links", params={"review": "true"}).json()["items"]
    assert "manufacturer differs" in conflict["match_reason"]
    with store.tenant_session(flow.engine, *flow.tenant) as s:
        assert s.conn.execute(text("select manufacturer from storeroom_item where id = :i"), {"i": en2t}).scalar_one() \
            == "Rockwell Automation"

    # 5. Settings shows status and counts; tokens never appear.
    page = c.get("/partners")
    assert {i["partner"]: i["status"] for i in page.json()["items"]} == {"copia": "ok", "sparetech": "ok"}
    assert flow.copia.token not in page.text and "fake-secret" not in page.text

    # Read-only toward both partners.
    assert {r.method for r in flow.copia.sent} == {"GET"}
    assert {(r.method, r.url.rsplit("/", 1)[-1]) for r in flow.sparetech.sent if r.method != "GET"} == {("POST", "token")}
