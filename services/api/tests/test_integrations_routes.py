"""/integrations routes (brief 81) on a real Postgres (RLS): admin-only, keys never returned or logged.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app with
a fixed authenticator. Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise.
"""
from __future__ import annotations

import json
import logging
import os
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.core.auth import AuthConfig, Authenticator, Principal, get_authenticator
from api.core.errors import ErrorMiddleware, install_error_handlers
from api.routes import integrations as routes

REPO = Path(__file__).resolve().parents[3]
KEY = "mx-live-key-that-must-never-leak"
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
        if raw.execute("select to_regclass('public.integration')").fetchone()[0] is None:
            raw.execute((REPO / "db" / "migrations" / "0022_integrations.sql").read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Int A", "Int B"):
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
    monkeypatch.setattr("api.routes.integrations.get_engine", lambda: engine)
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(routes.router)
    auth = FixedAuth()
    auth.principal = Principal("user", tenants[0][1], tenants[0][0], frozenset({"admin"}))
    app.dependency_overrides[get_authenticator] = lambda: auth
    return SimpleNamespace(client=TestClient(app, raise_server_exceptions=False), auth=auth, tenants=tenants)


@pytest.fixture
def vault(engine):
    with engine.begin() as conn:
        conn.connection.driver_connection.execute(VAULT_SHIM)
    yield
    with engine.begin() as conn:
        conn.execute(text("drop schema vault cascade"))


def _as(env, i=0, kind="user", scopes=("admin",)):
    t, u = env.tenants[i]
    env.auth.principal = Principal(kind, u if kind == "user" else None, t, frozenset(scopes))


def test_connect_with_host_secret_and_list(env):
    r = env.client.post("/integrations", json={"kind": "maintainx", "secret_env": "CMMS_MAINTAINX_ACME"})
    assert r.status_code == 201, r.text
    b = r.json()
    assert (b["kind"], b["label"], b["status"], b["secret_source"], b["secret_env"]) == \
        ("maintainx", "MaintainX", "connected", "env", "CMMS_MAINTAINX_ACME")
    page = env.client.get("/integrations").json()
    assert [i["id"] for i in page["items"]] == [b["id"]] and page["next_cursor"] is None
    assert {k["kind"] for k in page["kinds"]} == {"maintainx", "fiix"} and page["vault_available"] is False
    assert env.client.get(f"/integrations/{b['id']}").json()["status"] == "connected"


def test_pasted_key_needs_vault(env):
    r = env.client.post("/integrations", json={"kind": "maintainx", "api_key": KEY})
    assert r.status_code == 422 and r.json()["error"]["code"] == "STORE_INVALID_INPUT"
    assert KEY not in r.text and "CMMS_" in r.text           # tells the admin what to do instead


def test_pasted_key_goes_to_vault_and_is_never_returned_or_logged(env, engine, vault, caplog):
    caplog.set_level(logging.DEBUG)
    r = env.client.post("/integrations", json={"kind": "maintainx", "api_key": KEY})
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["secret_source"] == "vault" and b["secret_env"] is None and KEY not in r.text
    for path in ("/integrations", f"/integrations/{b['id']}"):
        assert KEY not in env.client.get(path).text
    assert all(KEY not in rec.getMessage() and KEY not in str(rec.__dict__) for rec in caplog.records)
    with engine.begin() as conn:
        row = conn.execute(text("select secret_ref::text, config::text, counts::text from integration "
                                "where id = :id"), {"id": b["id"]}).one()
        assert KEY not in " ".join(row) and row[0].startswith("vault:")
        assert conn.execute(text("select count(*) from vault.secrets where secret = :k"), {"k": KEY}).scalar_one() == 1
    # Reconnect with a host secret: the old Vault secret is deleted.
    assert env.client.post("/integrations", json={"kind": "maintainx", "secret_env": "CMMS_MX"}).status_code == 201
    with engine.begin() as conn:
        assert conn.execute(text("select count(*) from vault.secrets where secret = :k"), {"k": KEY}).scalar_one() == 0
    # Disconnect with a Vault key deletes it too.
    b2 = env.client.post("/integrations", json={"kind": "maintainx", "api_key": KEY + "2"}).json()
    d = env.client.delete(f"/integrations/{b2['id']}")
    assert d.status_code == 200 and d.json()["status"] == "disconnected" and d.json()["secret_source"] is None
    with engine.begin() as conn:
        assert conn.execute(text("select count(*) from vault.secrets")).scalar_one() == 0


@pytest.mark.parametrize("body,code", [
    ({"kind": "maintainx"}, "REQUEST_INVALID"),
    ({"kind": "maintainx", "api_key": KEY, "secret_env": "CMMS_X"}, "REQUEST_INVALID"),
    ({"kind": "maintainx", "secret_env": "DATABASE_URL"}, "STORE_INVALID_INPUT"),
    ({"kind": "maintainx", "secret_env": "CMMS_X", "base_url": "https://evil.example.com"},
     "PARSER_CMMS_REQUEST_REFUSED"),
    ({"kind": "fiix", "secret_env": "CMMS_F"}, "PARSER_CMMS_REQUEST_REFUSED"),
    ({"kind": "fiix", "secret_env": "CMMS_F", "base_url": "https://acme.macmms.com.evil.io"},
     "PARSER_CMMS_REQUEST_REFUSED"),
    ({"kind": "maximo", "secret_env": "CMMS_X"}, "REQUEST_INVALID"),
])
def test_connect_validation(env, body, code):
    r = env.client.post("/integrations", json=body)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == code
    assert KEY not in r.text


def test_fiix_connect_normalises_address(env):
    r = env.client.post("/integrations", json={"kind": "fiix", "secret_env": "CMMS_FIIX_ACME",
                                               "base_url": "Acme.macmms.com/api/"})
    assert r.status_code == 201 and r.json()["base_url"] == "https://acme.macmms.com"


def test_admin_scope_and_user_principal_required(env):
    _as(env, scopes=("read", "plant:write", "ingest:write"))
    assert env.client.get("/integrations").status_code == 403
    assert env.client.post("/integrations", json={"kind": "maintainx", "secret_env": "CMMS_X"}).status_code == 403
    _as(env, kind="service", scopes=("admin",))
    assert env.client.get("/integrations").status_code == 403


def test_tenants_are_isolated(env):
    iid = env.client.post("/integrations", json={"kind": "maintainx", "secret_env": "CMMS_A"}).json()["id"]
    _as(env, 1)
    assert env.client.get("/integrations").json()["items"] == []
    assert env.client.get(f"/integrations/{iid}").status_code == 404
    assert env.client.delete(f"/integrations/{iid}").status_code == 404
    assert env.client.post(f"/integrations/{iid}/sync").status_code == 404


def test_sync_now_queues_a_job(env, monkeypatch):
    import jobqueue.client as jc
    from jobqueue.status import MemoryJobStore, set_store

    sent = []
    monkeypatch.setattr(jc, "KINDS", (*jc.KINDS, "sync_cmms"))   # lead registers the kind at merge
    set_store(MemoryJobStore())
    jc.set_dispatcher(lambda kind, kwargs: sent.append((kind, kwargs)))
    try:
        iid = env.client.post("/integrations", json={"kind": "maintainx", "secret_env": "CMMS_A"}).json()["id"]
        r = env.client.post(f"/integrations/{iid}/sync", headers={"Idempotency-Key": "k1"})
        assert r.status_code == 202, r.text
        assert r.json()["state"] == "queued"
        (kind, kwargs), = sent
        assert kind == "sync_cmms" and kwargs["integration_id"] == iid and kwargs["user_id"] == env.tenants[0][1]
        assert "CMMS_A" not in json.dumps(kwargs) and "secret" not in json.dumps(kwargs)
        again = env.client.post(f"/integrations/{iid}/sync", headers={"Idempotency-Key": "k1"})
        assert again.json()["job_id"] == r.json()["job_id"] and len(sent) == 1
        env.client.delete(f"/integrations/{iid}")
        assert env.client.post(f"/integrations/{iid}/sync").status_code == 409
    finally:
        jc.set_dispatcher(None)
        set_store(None)


def test_sync_without_registered_job_kind_is_503(env, monkeypatch):
    import jobqueue.client as jc
    from jobqueue.status import MemoryJobStore, set_store

    monkeypatch.setattr(jc, "KINDS", tuple(k for k in jc.KINDS if k != "sync_cmms"))
    set_store(MemoryJobStore())
    try:
        iid = env.client.post("/integrations", json={"kind": "maintainx", "secret_env": "CMMS_A"}).json()["id"]
        assert env.client.post(f"/integrations/{iid}/sync").status_code == 503
    finally:
        set_store(None)


# ---- test connection (brief 146) ------------------------------------------------------------

FIX = REPO / "packages" / "parser" / "tests" / "cmms" / "fixtures"


@pytest.fixture
def replay(monkeypatch):
    from parser.cmms.testing import RecordedTransport

    made: list = []

    def use(recording=None, fail=None):
        def factory():
            t = RecordedTransport(recording or (FIX / "maintainx_recorded.json"), fail=fail)
            made.append(t)
            return t
        monkeypatch.setattr(routes, "check_transport", factory)
        return made
    return use


def test_test_connection_with_a_pasted_key_reads_only_and_never_stores_it(env, engine, replay, caplog):
    caplog.set_level(logging.DEBUG)
    made = replay()
    r = env.client.post("/integrations/test", json={"kind": "maintainx", "api_key": KEY})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["ok"] and b["mapping_ok"] and b["reason"] is None and KEY not in r.text
    counts = {x["resource"]: x["count"] for x in b["resources"]}
    assert counts["assets"] == 2 and counts["work_orders"] == 4          # one page per resource
    assert "manufacturer" in next(x for x in b["resources"] if x["resource"] == "assets")["fields"]
    assert "Case packer" not in r.text                                    # field names, never values
    assert {q.method for q in made[0].sent} == {"GET"}
    assert all(KEY not in rec.getMessage() and KEY not in str(rec.__dict__) for rec in caplog.records)
    with engine.begin() as conn:                                          # a test connects nothing
        assert conn.execute(text("select count(*) from integration where tenant_id = :t"),
                            {"t": env.tenants[0][0]}).scalar_one() == 0


def test_test_connection_failure_is_a_reason_and_a_fix(env, replay):
    replay(fail=[401])
    b = env.client.post("/integrations/test", json={"kind": "maintainx", "api_key": KEY}).json()
    assert (b["ok"], b["reason"], b["status"]) == (False, "wrong_key", 401) and "API Keys" in b["message"]
    b = env.client.post("/integrations/test", json={"kind": "fiix", "api_key": "a:b:c",
                                                    "base_url": "https://acme.example.com"}).json()
    assert (b["ok"], b["reason"]) == (False, "wrong_address") and "macmms.com" in b["message"]
    b = env.client.post("/integrations/test", json={"kind": "fiix", "api_key": "only-one",
                                                    "base_url": "acme.macmms.com"}).json()
    assert b["reason"] == "wrong_key" and "appKey:accessKey:secretKey" in b["message"]


def test_test_connection_input_rules(env, replay, monkeypatch):
    replay()
    assert env.client.post("/integrations/test", json={"kind": "maintainx"}).status_code == 422
    assert env.client.post("/integrations/test", json={"api_key": KEY}).status_code == 422
    r = env.client.post("/integrations/test", json={"kind": "maintainx", "secret_env": "DATABASE_URL"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "STORE_INVALID_INPUT"
    r = env.client.post("/integrations/test", json={"kind": "maintainx", "secret_env": "CMMS_NOT_SET_HERE"})
    assert r.status_code == 422 and "not set on this server" in r.text
    monkeypatch.setenv("CMMS_MX_TEST", KEY)
    r = env.client.post("/integrations/test", json={"kind": "maintainx", "secret_env": "CMMS_MX_TEST"})
    assert r.status_code == 200 and r.json()["ok"] and KEY not in r.text
    _as(env, scopes=("read",))
    assert env.client.post("/integrations/test", json={"kind": "maintainx", "api_key": KEY}).status_code == 403


def test_test_an_existing_connection_and_organization_id(env, replay, monkeypatch):
    made = replay()
    monkeypatch.setenv("CMMS_MX_ORG", KEY)
    c = env.client.post("/integrations", json={"kind": "maintainx", "secret_env": "CMMS_MX_ORG",
                                               "organization_id": "4242"})
    assert c.status_code == 201 and c.json()["organization_id"] == "4242"
    b = env.client.post("/integrations/test", json={"integration_id": c.json()["id"]}).json()
    assert b["ok"] and b["kind"] == "maintainx"
    assert made[-1].sent[0].headers["x-organization-id"] == "4242"
    bad = env.client.post("/integrations", json={"kind": "maintainx", "secret_env": "CMMS_MX_ORG",
                                                 "organization_id": "acme"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "PARSER_CMMS_REQUEST_REFUSED"
