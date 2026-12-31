"""Coverage for api.routes.integrations (brief 267): connect/test/sync/disconnect over an in-memory store, no database,
no network (recorded transport). Admin only, members only, other tenants' connections are 404."""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as N

import pytest
import store
from fastapi import FastAPI
from fastapi.testclient import TestClient
from store import integrations as real

REAL_RESOLVE = real.resolve_secret

from api.core.auth import AuthConfig, Authenticator, Principal, get_authenticator
from api.core.permissions import get_permission_resolver
from api.core.errors import ErrorMiddleware, install_error_handlers
from api.routes import integrations as routes
from api.routes.jobs import JobAccepted
from v3_harness import TENANT_A, TENANT_B, USER_A, USER_B

REPO = Path(__file__).resolve().parents[3]
FIX = REPO / "packages" / "parser" / "tests" / "cmms" / "fixtures"
NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)
KEY = "mx-key-that-must-never-leak"


class FixedAuth(Authenticator):
    def __init__(self):
        super().__init__(AuthConfig(), None)
        self.principal = None

    def authenticate(self, request):
        return self.principal


def _integ(tenant=TENANT_A, kind="maintainx", status="ok", ref="env:CMMS_KEY", **kw):
    d = dict(id=uuid.uuid4(), tenant=tenant, kind=kind, status=status, config={"base_url": None, "organization_id": "12"},
             secret_source="env" if ref and ref.startswith("env:") else "vault", secret_env="CMMS_KEY", secret_ref=ref,
             last_sync_at=None, last_sync_started_at=None, last_error_code=None, last_error=None,
             counts={"assets": 3, "bad": "x"}, cursor={"work_orders": "2026-12-01"}, last_asset_import_id=None,
             last_work_order_import_id=None, created_at=NOW, updated_at=NOW)
    d.update(kw)
    return N(**d)


class Mem:
    """In-memory stand-in for the db-bound store.integrations functions, tenant aware."""

    def __init__(self):
        self.rows, self.secrets, self.dropped, self.vault = [], {}, [], True
        self.tenant = TENANT_A

    def list_integrations(self, s):
        return [r for r in self.rows if r.tenant == s.tenant_id]

    def get(self, s, id_):
        for r in self.rows:
            if r.id == id_ and r.tenant == s.tenant_id:
                return r
        raise store.StoreNotFound(f"integration {id_} not found")

    def connect(self, s, kind, *, secret_ref, config=None):
        old = next((r for r in self.rows if r.kind == kind and r.tenant == s.tenant_id), None)
        if old is not None:
            self.rows.remove(old)
        row = _integ(s.tenant_id, kind, "connected", secret_ref, config=dict(config or {}))
        self.rows.append(row)
        return row, old.secret_ref if old else None

    def disconnect(self, s, id_):
        row = self.get(s, id_)
        ref = row.secret_ref
        row.status, row.secret_ref = "disconnected", None
        return row, ref

    def vault_available(self, svc):
        return self.vault

    def put_secret(self, svc, tenant_id, kind, value):
        ref = f"vault:{uuid.uuid4()}"
        self.secrets[ref] = value
        return ref

    def drop_secret(self, svc, ref):
        self.dropped.append(ref)

    def resolve_secret(self, svc, ref, environ):
        if ref in self.secrets:
            return self.secrets[ref]
        return REAL_RESOLVE(svc, ref, environ)


@pytest.fixture
def env(monkeypatch):
    mem = Mem()
    for name in ("list_integrations", "get", "connect", "disconnect", "vault_available", "put_secret", "drop_secret"):
        monkeypatch.setattr(real, name, getattr(mem, name))
    monkeypatch.setattr(real, "resolve_secret", mem.resolve_secret)

    @contextmanager
    def tsession(engine, tenant_id, user_id):
        yield N(tenant_id=tenant_id, user_id=user_id)

    @contextmanager
    def ssession(engine):
        yield N(tenant_id=None)

    monkeypatch.setattr(store, "tenant_session", tsession)
    monkeypatch.setattr(store, "service_session", ssession)
    monkeypatch.setattr("api.db.get_engine", lambda: object())
    monkeypatch.setattr(routes, "get_engine", lambda: object())
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(routes.router)
    auth = FixedAuth()
    auth.principal = Principal("user", USER_A, TENANT_A, frozenset({"admin"}))
    app.dependency_overrides[get_authenticator] = lambda: auth
    return N(c=TestClient(app, raise_server_exceptions=False), auth=auth, mem=mem, mp=monkeypatch)


def as_(env, tenant=TENANT_A, user=USER_A, kind="user", scopes=("admin",)):
    env.auth.principal = Principal(kind, user if kind == "user" else None, tenant, frozenset(scopes))


def test_admin_only_and_never_a_key(env):
    env.c.app.dependency_overrides[get_permission_resolver] = lambda: N(allowed=lambda principal, action: False)
    as_(env, scopes=("plant:read", "plant:write"))                  # not the company's owner or admin
    assert env.c.get("/integrations").status_code == 403
    assert env.c.post("/integrations", json={"kind": "maintainx", "secret_env": "CMMS_KEY"}).status_code == 403
    as_(env, kind="service", scopes=("admin",))                    # an admin API key passes the scope, not _member
    for method, path in (("GET", "/integrations"), ("POST", "/integrations/test"), ("GET", f"/integrations/{uuid.uuid4()}"),
                         ("POST", f"/integrations/{uuid.uuid4()}/sync"), ("DELETE", f"/integrations/{uuid.uuid4()}")):
        kw = {"json": {"kind": "maintainx"}} if method == "POST" and path.endswith("test") else {}
        assert env.c.request(method, path, **kw).status_code == 403, path


def test_list_shows_only_my_tenants_connections(env):
    env.mem.rows += [_integ(TENANT_A), _integ(TENANT_B, "fiix")]
    got = env.c.get("/integrations").json()
    assert [i["kind"] for i in got["items"]] == ["maintainx"] and got["vault_available"] is True
    assert got["items"][0]["counts"] == {"assets": 3} and got["items"][0]["synced_until"] == "2026-12-01"
    assert [k["kind"] for k in got["kinds"]] == ["maintainx", "fiix"]
    as_(env, TENANT_B, USER_B)
    assert [i["kind"] for i in env.c.get("/integrations").json()["items"]] == ["fiix"]


def test_connect_with_env_name_pasted_key_and_replacement(env):
    ok = env.c.post("/integrations", json={"kind": "maintainx", "secret_env": " CMMS_MX_KEY ", "organization_id": "42"})
    assert ok.status_code == 201, ok.text
    assert ok.json()["secret_source"] == "env" and ok.json()["organization_id"] == "42"
    pasted = env.c.post("/integrations", json={"kind": "maintainx", "api_key": f"  {KEY} "})
    assert pasted.status_code == 201 and KEY not in pasted.text and pasted.json()["secret_source"] == "vault"
    assert len(env.mem.secrets) == 1 and next(iter(env.mem.secrets.values())) == KEY
    again = env.c.post("/integrations", json={"kind": "maintainx", "api_key": "second-key"})      # replaces the vault one
    assert again.status_code == 201 and env.mem.dropped[-1].startswith("vault:")
    fiix = env.c.post("/integrations", json={"kind": "fiix", "api_key": "app:acc:sec", "base_url": "https://acme.macmms.com",
                                              "plant_id": str(uuid.uuid4())})
    assert fiix.status_code == 201 and fiix.json()["plant_id"]


def test_connect_validation_and_orphan_cleanup(env):
    both = {"kind": "maintainx", "api_key": "k", "secret_env": "CMMS_X"}
    assert env.c.post("/integrations", json=both).status_code == 422
    assert env.c.post("/integrations", json={"kind": "maintainx"}).status_code == 422
    assert env.c.post("/integrations", json={"kind": "salesforce", "api_key": "k"}).status_code == 422
    assert env.c.post("/integrations", json={"kind": "maintainx", "secret_env": "PATH"}).status_code == 422
    assert env.c.post("/integrations", json={"kind": "maintainx", "api_key": "k", "base_url": "https://evil.example"}).status_code == 422
    assert env.c.post("/integrations", json={"kind": "maintainx", "api_key": "k", "organization_id": "abc"}).status_code == 422
    assert env.c.post("/integrations", json={"kind": "fiix", "api_key": "k", "base_url": "https://acme.macmms.com"}).status_code == 422  # malformed
    assert env.c.post("/integrations", json={"kind": "fiix", "api_key": "a:b:c"}).status_code == 422                       # no address
    assert not env.mem.secrets
    env.mp.setattr(real, "connect", lambda *a, **k: (_ for _ in ()).throw(store.StoreNotFound("boom")))
    assert env.c.post("/integrations", json={"kind": "maintainx", "api_key": "k"}).status_code == 404
    assert len(env.mem.dropped) == 1                                      # the secret stored a moment ago is removed again


def test_get_and_disconnect_and_tenant_isolation(env):
    mine, theirs = _integ(TENANT_A, ref="vault:" + str(uuid.uuid4())), _integ(TENANT_B, "fiix")
    env.mem.rows += [mine, theirs]
    held = mine.secret_ref
    assert env.c.get(f"/integrations/{mine.id}").json()["kind"] == "maintainx"
    assert env.c.get(f"/integrations/{theirs.id}").status_code == 404
    assert env.c.delete(f"/integrations/{theirs.id}").status_code == 404
    gone = env.c.delete(f"/integrations/{mine.id}")
    assert gone.status_code == 200 and gone.json()["status"] == "disconnected"
    assert env.mem.dropped == [held]
    env_backed = _integ(TENANT_A, "fiix", ref="env:CMMS_KEY")
    env.mem.rows.append(env_backed)
    assert env.c.delete(f"/integrations/{env_backed.id}").status_code == 200
    assert env.c.get("/integrations/not-a-uuid").status_code == 422


def test_sync_queues_a_job_and_refuses_busy_disconnected_or_unregistered(env):
    row = _integ(TENANT_A)
    env.mem.rows.append(row)
    calls = []

    async def accept(kind, params, idem, tenant):
        calls.append((kind, params, idem, tenant))
        return JobAccepted(job_id="job-1", state="queued")

    env.mp.setattr(routes, "_accept", accept)
    got = env.c.post(f"/integrations/{row.id}/sync", headers={"Idempotency-Key": "abc"})
    assert got.status_code == 202 and got.json()["job_id"] == "job-1"
    assert calls[0][0] == "sync_cmms" and calls[0][2] == "abc" and calls[0][1]["user_id"] == USER_A
    assert env.c.post(f"/integrations/{row.id}/sync", headers={"Idempotency-Key": "x" * 201}).status_code == 400
    row.status = "syncing"
    assert env.c.post(f"/integrations/{row.id}/sync").status_code == 409
    row.status = "disconnected"
    assert env.c.post(f"/integrations/{row.id}/sync").status_code == 409
    row.status = "ok"

    async def unregistered(*a):
        raise ValueError("unknown job kind")

    env.mp.setattr(routes, "_accept", unregistered)
    assert env.c.post(f"/integrations/{row.id}/sync").status_code == 503
    as_(env, TENANT_B, USER_B)
    assert env.c.post(f"/integrations/{row.id}/sync").status_code == 404


@pytest.fixture
def replay(env):
    from parser.cmms.testing import RecordedTransport

    made = []

    def use(recording=None, fail=None):
        def factory():
            t = RecordedTransport(recording or (FIX / "maintainx_recorded.json"), fail=fail)
            made.append(t)
            return t

        env.mp.setattr(routes, "check_transport", factory)
        return made
    return use


def test_test_connection_with_a_pasted_key_env_secret_and_existing_connection(env, replay):
    made = replay()
    r = env.c.post("/integrations/test", json={"kind": "maintainx", "api_key": KEY})
    assert r.status_code == 200, r.text
    assert r.json()["ok"] and KEY not in r.text and made[0].sent
    assert all(x.method == "GET" or x.json is not None for x in made[0].sent)            # read-only calls
    env.mp.setenv("CMMS_TEST_KEY", "from-host")
    assert env.c.post("/integrations/test", json={"kind": "maintainx", "secret_env": "CMMS_TEST_KEY"}).json()["ok"]
    host = _integ(TENANT_A, ref="env:CMMS_TEST_KEY")
    vault_ref = "vault:" + str(uuid.uuid4())
    env.mem.secrets[vault_ref] = KEY
    vaulted = _integ(TENANT_A, "maintainx", ref=vault_ref)
    env.mem.rows += [host]
    assert env.c.post("/integrations/test", json={"integration_id": str(host.id)}).json()["kind"] == "maintainx"
    env.mem.rows[:] = [vaulted]
    assert env.c.post("/integrations/test", json={"integration_id": str(vaulted.id)}).json()["ok"]


def test_test_connection_failures_are_a_200_with_a_reason(env, replay):
    replay(fail=[401, 401])
    got = env.c.post("/integrations/test", json={"kind": "maintainx", "api_key": KEY}).json()
    assert got["ok"] is False and got["reason"] == "wrong_key" and got["message"] and KEY not in str(got)
    bad = env.c.post("/integrations/test", json={"kind": "fiix", "api_key": "not-three-parts", "base_url": "https://acme.macmms.com"})
    assert bad.status_code == 200 and bad.json()["ok"] is False and bad.json()["resources"] == []


def test_test_connection_input_errors_and_other_tenants_connection(env):
    for body in ({}, {"kind": "maintainx"}, {"kind": "maintainx", "api_key": "k", "secret_env": "CMMS_X"},
                 {"kind": "maintainx", "api_key": "k", "integration_id": str(uuid.uuid4())}):
        assert env.c.post("/integrations/test", json=body).status_code == 422, body
    assert env.c.post("/integrations/test", json={"api_key": "k"}).status_code == 422                # which CMMS?
    assert env.c.post("/integrations/test", json={"kind": "maintainx", "secret_env": "PATH"}).status_code == 422
    other = _integ(TENANT_B)
    gone = _integ(TENANT_A, status="disconnected")
    env.mem.rows += [other, gone]
    assert env.c.post("/integrations/test", json={"integration_id": str(other.id)}).status_code == 404
    assert env.c.post("/integrations/test", json={"integration_id": str(gone.id)}).status_code == 409
    nokey = _integ(TENANT_A, ref=None)
    env.mem.rows.append(nokey)
    assert env.c.post("/integrations/test", json={"integration_id": str(nokey.id)}).status_code == 422
