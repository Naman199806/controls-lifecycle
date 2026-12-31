"""/partners routes (brief 114) on a real Postgres (RLS): admin-only connections, tokens never returned or logged,
links reviewed by a person, cited SPARETECH facts, "view in Copia".

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app with a fixed
authenticator. Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise.
"""
from __future__ import annotations

import hashlib
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.core.auth import AuthConfig, Authenticator, Principal, get_authenticator
from api.core.permissions import get_permission_resolver
from api.core.errors import ErrorMiddleware, install_error_handlers
from api.routes import partners as routes

REPO = Path(__file__).resolve().parents[3]
TOKEN = "copia-live-token-that-must-never-leak"
VAULT_SHIM = """
create schema if not exists vault;
create table if not exists vault.secrets (id uuid primary key default gen_random_uuid(), name text unique,
  description text, secret text not null);
create or replace view vault.decrypted_secrets as select id, name, secret as decrypted_secret from vault.secrets;
create or replace function vault.create_secret(new_secret text, new_name text, new_description text)
  returns uuid language sql as $$
  insert into vault.secrets (secret, name, description) values (new_secret, new_name, new_description) returning id
$$;
grant usage on schema vault to service_role;
grant all on all tables in schema vault to service_role;
grant execute on all functions in schema vault to service_role;
"""
ALL = frozenset({"admin", "plant:read", "review:write"})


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
            raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((REPO / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
        if raw.execute("select to_regclass('public.partner_connection')").fetchone()[0] is None:
            raw.execute((REPO / "db" / "migrations" / "0046_partner_links.sql").read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Partner A", "Partner B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


class FixedAuth(Authenticator):
    def __init__(self):
        super().__init__(AuthConfig(), None)
        self.principal: Principal | None = None

    def authenticate(self, request):
        return self.principal


@pytest.fixture
def env(engine, tenants, monkeypatch):
    monkeypatch.setattr("api.routes.partners.get_engine", lambda: engine)
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(routes.router)
    auth = FixedAuth()
    auth.principal = Principal("user", tenants[0][1], tenants[0][0], ALL)
    app.dependency_overrides[get_authenticator] = lambda: auth
    return SimpleNamespace(client=TestClient(app, raise_server_exceptions=False), auth=auth, tenants=tenants,
                           engine=engine)


@pytest.fixture
def vault(engine):
    with engine.begin() as conn:
        conn.connection.driver_connection.execute(VAULT_SHIM)
    yield
    with engine.begin() as conn:
        conn.execute(text("drop schema vault cascade"))


def _as(env, i=0, scopes=ALL, kind="user"):
    t, u = env.tenants[i]
    env.auth.principal = Principal(kind, u, t, frozenset(scopes))


def _session(env, i=0):
    import store
    t, u = env.tenants[i]
    return store.tenant_session(env.engine, t, u)


def test_connect_copia_with_vault_token_never_returned_or_logged(env, vault, caplog):
    caplog.set_level(logging.DEBUG)
    r = env.client.post("/partners", json={"partner": "copia", "api_key": TOKEN, "org": "acme"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["partner"], body["label"], body["account_label"], body["secret_source"]) == ("copia", "Copia", "acme", "vault")
    assert body["scope"] == {"org": "acme", "base_url": "https://app.copia.io"}
    listed = env.client.get("/partners")
    assert listed.status_code == 200
    page = listed.json()
    assert page["vault_available"] and [p["partner"] for p in page["partners"]] == ["copia", "sparetech"]
    assert any("spec.json" in s["url"] for s in page["partners"][0]["sources"])
    assert page["partners"][1]["not_available"]
    for blob in (r.text, listed.text, env.client.get(f"/partners/{body['id']}").text, caplog.text):
        assert TOKEN not in blob
    off = env.client.delete(f"/partners/{body['id']}")
    assert off.json()["status"] == "disconnected" and off.json()["secret_source"] is None
    with env.engine.begin() as conn:
        assert conn.execute(text("select count(*) from vault.secrets")).scalar_one() == 0


def test_connect_sparetech_with_host_secret_and_settings_checked(env):
    ok = env.client.post("/partners", json={"partner": "sparetech", "secret_env": "PARTNER_SPARETECH_ACME",
                                            "environment": "sandbox", "field_map": {"lifecycle": "LIFECYCLE"},
                                            "plants": ["1000"]})
    assert ok.status_code == 201, ok.text
    sc = ok.json()["scope"]
    assert sc["environment"] == "sandbox" and sc["field_map"]["lifecycle"] == "LIFECYCLE" and sc["plants"] == ["1000"]
    assert ok.json()["secret_env"] == "PARTNER_SPARETECH_ACME"
    bad = [
        {"partner": "copia", "secret_env": "PARTNER_X"},                                         # no org
        {"partner": "copia", "secret_env": "PARTNER_X", "org": "acme", "base_url": "https://10.0.0.1"},
        {"partner": "copia", "secret_env": "DATABASE_URL", "org": "acme"},
        {"partner": "copia", "api_key": "a", "secret_env": "PARTNER_X", "org": "acme"},
        {"partner": "sparetech", "api_key": "no-colon"},
        {"partner": "sparetech", "secret_env": "PARTNER_X", "field_map": {"price": "NETPR"}},
        {"partner": "github", "secret_env": "PARTNER_X"},
    ]
    for b in bad:
        r = env.client.post("/partners", json=b)
        assert r.status_code == 422, (b, r.text)


def test_admin_only_and_members_only(env):
    env.client.app.dependency_overrides[get_permission_resolver] = lambda: SimpleNamespace(allowed=lambda principal, action: False)
    _as(env, scopes={"plant:read"})                                 # not the company's owner or admin
    assert env.client.get("/partners").status_code == 403
    _as(env, kind="api_key")
    assert env.client.get("/partners").status_code == 403


def test_sync_queues_a_job_or_says_not_enabled(env, monkeypatch):
    import jobqueue.client as jc
    from jobqueue.status import MemoryJobStore, set_store

    cid = env.client.post("/partners", json={"partner": "copia", "secret_env": "PARTNER_C", "org": "acme"}).json()["id"]
    monkeypatch.setattr(jc, "KINDS", tuple(k for k in jc.KINDS if k != "sync_partner"))
    assert env.client.post(f"/partners/{cid}/sync").status_code == 503
    monkeypatch.setattr(jc, "KINDS", (*jc.KINDS, "sync_partner"))
    set_store(MemoryJobStore())
    sent = []
    jc.set_dispatcher(lambda kind, kwargs: sent.append((kind, kwargs)))
    try:
        r = env.client.post(f"/partners/{cid}/sync")
        assert r.status_code == 202 and r.json()["state"] == "queued"
        assert sent[0][0] == "sync_partner" and sent[0][1]["connection_id"] == cid
    finally:
        jc.set_dispatcher(None)
        set_store(None)
    env.client.delete(f"/partners/{cid}")
    assert env.client.post(f"/partners/{cid}/sync").status_code == 409


def _seed_links(env):
    """A Copia proposal and a SPARETECH conflict + fact, through the store as a sync would."""
    from store import documents, lines, machines, plants
    from store import partner_links as pl
    from store import plc_versions as pv

    copia = env.client.post("/partners", json={"partner": "copia", "secret_env": "PARTNER_C", "org": "acme"}).json()
    st = env.client.post("/partners", json={"partner": "sparetech", "secret_env": "PARTNER_S"}).json()
    with _session(env) as s:
        m = machines.create(s, lines.create(s, plants.create(s, f"P{uuid.uuid4().hex[:4]}").id, "L1").id, "Filler 3")
        other = machines.create(s, m.line_id, "Capper 2")
        pl.upsert_objects(s, UUID(copia["id"]), [pl.ObjectIn("device", "device:N/1", "Filler 3 PLC", {}, m.id, 0.8, "contains")])
        room = s.conn.execute(text("insert into storeroom (tenant_id, name) values (:t, 'Main') returning id"),
                              {"t": s.tenant_id}).scalar_one()
        item = s.conn.execute(text("insert into storeroom_item (tenant_id, storeroom_id, raw_part_number, manufacturer) "
                                   "values (:t, :r, '6ES7214-1AG40-0XB0', 'Siemens') returning id"),
                              {"t": s.tenant_id, "r": room}).scalar_one()
        attrs = {"manufacturer": "Siemens", "part_number": "6ES7214-1AG40-0XB0", "catalog_number": "6ES7214-1AG40-0XB0",
                 "lifecycle": "Phase-out announced", "citation": "SPARETECH Sync API, change intent 904136 (2026-12-04)",
                 "source_url": "https://docs.sparetech.io/v1/"}
        pl.apply_matches(s, UUID(st["id"]), [pl.PartMatchIn("6ES7214-1AG40-0XB0|siemens", "S7-1200", item, "linked", (), attrs)])
        d = documents.create(s, "l5x", "F.L5X", hashlib.sha256(uuid.uuid4().bytes).hexdigest(), 3, f"t/{uuid.uuid4().hex}")
        v = pv.record_version(s, m.id, sha256=d.sha256, document_id=d.id, source="sync").version
    return SimpleNamespace(copia=copia, st=st, machine=m.id, other=other.id, item=item, version=v.id)


from uuid import UUID  # noqa: E402


def test_review_links_confirm_pick_and_reject(env):
    seed = _seed_links(env)
    r = env.client.get(f"/partners/{seed.copia['id']}/links", params={"review": "true"})
    assert r.status_code == 200
    [prop] = r.json()["items"]
    assert prop["status"] == "proposed" and prop["label"] == "Rule proposal · needs a person"
    assert prop["machine_name"] == "Filler 3"
    opts = env.client.get("/partner-machine-options").json()["items"]
    assert {o["name"] for o in opts} >= {"Filler 3", "Capper 2"}
    assert env.client.get(f"/partners/{seed.copia['id']}").json()["waiting_for_review"] == 1
    _as(env, scopes={"plant:read"})
    assert env.client.post(f"/partner-links/{prop['id']}/confirm").status_code == 403       # review:write needed
    _as(env)
    picked = env.client.post(f"/partner-links/{prop['id']}/confirm", json={"machine_id": str(seed.other)})
    assert picked.status_code == 200 and picked.json()["machine_id"] == str(seed.other)
    assert picked.json()["machine_name"] == "Capper 2"
    assert picked.json()["status"] == "confirmed"
    rej = env.client.post(f"/partner-links/{prop['id']}/reject")
    assert rej.json()["status"] == "rejected"
    assert env.client.post(f"/partner-links/{uuid.uuid4()}/confirm").status_code == 404
    bad = env.client.get(f"/partners/{seed.copia['id']}/links", params={"status": "bogus"})
    assert bad.status_code == 422


def test_cited_facts_and_view_in_copia(env):
    from store import partner_links as pl

    seed = _seed_links(env)
    facts = env.client.get(f"/storeroom-items/{seed.item}/partner-facts")
    assert facts.status_code == 200
    [f] = facts.json()["items"]
    assert f["lifecycle"] == "Phase-out announced" and f["source"] == "SPARETECH"
    assert "904136" in f["citation"] and f["source_url"] == "https://docs.sparetech.io/v1/"
    assert "our own rules decide" in f["note"]
    by_cat = env.client.get("/partner-facts", params={"catalog_number": "6es7 214-1ag40-0xb0"}).json()["items"]
    assert [x["storeroom_item_id"] for x in by_cat] == [str(seed.item)]
    assert env.client.get(f"/plc-versions/{seed.version}/copia").status_code == 404
    with _session(env) as s:
        link = pl.confirm_link(s, pl.list_links(s, UUID(seed.copia["id"])).items[0].id)
        pl.record_revision(s, link.id, revision="3f2a9c1e", status="imported", message="Raise jam timer",
                           author="Dana Ortiz", committed_at=datetime(2026, 12, 4, tzinfo=timezone.utc),
                           url="https://app.copia.io/acme/filler-3/commit/3f2a9c1e", plc_version_id=seed.version)
    view = env.client.get(f"/plc-versions/{seed.version}/copia")
    assert view.status_code == 200 and view.json()["url"].endswith("3f2a9c1e") and view.json()["author"] == "Dana Ortiz"
    revs = env.client.get(f"/machines/{seed.machine}/copia-revisions").json()["items"]
    assert [x["message"] for x in revs] == ["Raise jam timer"]


def test_other_tenant_sees_nothing(env):
    seed = _seed_links(env)
    _as(env, 1)
    assert env.client.get("/partners").json()["items"] == []
    assert env.client.get(f"/partners/{seed.copia['id']}").status_code == 404
    assert env.client.get(f"/partners/{seed.copia['id']}/links").status_code == 404
    assert env.client.get(f"/storeroom-items/{seed.item}/partner-facts").status_code == 404
    assert env.client.get("/partner-facts", params={"catalog_number": "6ES7214-1AG40-0XB0"}).json()["items"] == []
    assert env.client.get(f"/machines/{seed.machine}/copia-revisions").status_code == 404
