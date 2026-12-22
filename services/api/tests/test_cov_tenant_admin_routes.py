"""Coverage for api.routes.tenant_admin (briefs 267, 303) over an in-memory tenant_admin store: SSO settings and lockout guard,
discovery, export queueing/download/expiry, approval, record retention, deletion requests, API keys refused, tenant isolation. No database."""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N
from urllib.parse import parse_qs, urlparse

import pytest
import store
from jobqueue import LocalDocumentStore, configure_documents
from store import tenant_admin as ta
from store.errors import StoreInvalidTransition

from api.core import sso as sso_core
from api.core.auth import Principal
from api.routes import tenant_admin as routes
from v3_harness import TENANT_A, TENANT_B, USER_A, USER_B, make_client


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW
    NOW = datetime.now(timezone.utc)


SCOPES = frozenset({"plant:read", "plant:write"})


class Mem:
    def __init__(self):
        self.sso, self.exports, self.deletions = {}, [], []
        self.completed, self.failed = [], []

    def get_sso(self, s):
        return self.sso.get(s.tenant_id)

    def put_sso(self, s, *, provider, domain, enforced):
        cfg = ta.SsoConfig(provider, domain, enforced, uuid.UUID(s.user_id), NOW)
        self.sso[s.tenant_id] = cfg
        return cfg

    def delete_sso(self, s):
        return self.sso.pop(s.tenant_id, None) is not None

    def discover(self, s, domain):
        for t, c in self.sso.items():
            if c.domain == domain:
                return ta.SsoDiscovery(c.provider, c.enforced)
        return None

    def _export(self, tenant, status="pending", **kw):
        d = dict(id=uuid.uuid4(), status=status, requested_by=uuid.UUID(USER_A), requested_at=NOW, ready_at=None,
                 expires_at=None, storage_ref=None, size_bytes=None, table_count=None, file_count=None, error=None,
                 downloads=0, tenant_id=uuid.UUID(tenant))
        d.update(kw)
        e = ta.ExportRequest(**d)
        self.exports.append(e)
        return e

    def request_export(self, s):
        return self._export(s.tenant_id)

    def list_exports(self, s, limit=20):
        return [e for e in self.exports if str(e.tenant_id) == s.tenant_id][:limit]

    def get_export(self, s, export_id):
        for e in self.list_exports(s, 100):
            if e.id == export_id:
                return e
        raise store.StoreNotFound("export not found")

    def complete_export(self, s, export_id, **kw):
        self.completed.append((export_id, kw))

    def fail_export(self, s, export_id, error):
        self.failed.append((export_id, error))

    def export_for_download(self, s, tenant_id, export_id):
        for e in self.exports:
            if e.id == export_id and str(e.tenant_id) == str(tenant_id):
                if e.status != "ready" or e.expired():
                    raise StoreInvalidTransition("not downloadable")
                return e
        raise store.StoreNotFound("export not found")

    def request_deletion(self, s, *, reason, confirm_name):
        if confirm_name != "Acme Co":
            raise store.errors.StoreInvalidInput("Type the organization name exactly")
        d = ta.DeletionRequest(uuid.uuid4(), "pending", uuid.UUID(s.user_id), reason, NOW, NOW + timedelta(days=7), None, None,
                               uuid.UUID(s.tenant_id))
        self.deletions.append(d)
        return d

    def list_deletions(self, s, limit=20):
        return [d for d in self.deletions if str(d.tenant_id) == s.tenant_id]

    def cancel_deletion(self, s, request_id):
        for d in self.list_deletions(s):
            if d.id == request_id:
                if d.status != "pending":
                    raise StoreInvalidTransition("only a pending request can be cancelled")
                new = ta.DeletionRequest(**{**d.__dict__, "status": "cancelled", "cancelled_by": uuid.UUID(s.user_id),
                                            "cancelled_at": NOW})
                self.deletions[self.deletions.index(d)] = new
                return new
        raise store.StoreNotFound("request not found")


@pytest.fixture
def env(monkeypatch, tmp_path):
    mem = Mem()
    for name in ("get_sso", "put_sso", "delete_sso", "discover", "request_export", "list_exports", "get_export",
                 "complete_export", "fail_export", "export_for_download", "request_deletion", "list_deletions", "cancel_deletion"):
        monkeypatch.setattr(ta, name, getattr(mem, name))

    @contextmanager
    def tsession(engine, tenant_id, user_id):
        yield N(tenant_id=str(tenant_id), user_id=str(user_id))

    @contextmanager
    def ssession(engine):
        yield N(tenant_id=None)

    monkeypatch.setattr(store, "tenant_session", tsession)
    monkeypatch.setattr(store, "service_session", ssession)
    monkeypatch.setattr("api.db.get_engine", lambda: object())
    monkeypatch.setattr(routes, "get_engine", lambda: object())
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.delenv("EXPORT_LINK_SECRET", raising=False)
    monkeypatch.delenv("SUPABASE_JWT_SECRET", raising=False)
    monkeypatch.setenv("SUPABASE_URL", "https://proj.supabase.co")
    docs = LocalDocumentStore(tmp_path)
    configure_documents(docs)
    c, who = make_client(routes.router)
    who.current = Principal("user", USER_A, TENANT_A, SCOPES)
    yield N(c=c, who=who, mem=mem, docs=docs, mp=monkeypatch)
    configure_documents(None)


def sso_user(env, email="ana@acme.com", sso=True, tenant=TENANT_A, user=USER_A):
    env.who.current = Principal("user", user, tenant, SCOPES, sso=sso, email=email)


# ---- SSO ---------------------------------------------------------------------------------------------

def test_sso_settings_get_put_delete_and_the_lockout_guard(env):
    c = env.c
    assert c.get("/settings/security/sso").json()["configured"] is False
    refused = c.put("/settings/security/sso", json={"provider": "azure", "domain": "@Acme.com", "enforced": True})
    assert refused.status_code == 409 and "@acme.com" in refused.text                         # not signed in through SSO
    sso_user(env, email="ana@other.com")
    assert c.put("/settings/security/sso", json={"provider": "azure", "domain": "acme.com", "enforced": True}).status_code == 409
    sso_user(env, email=None)
    assert c.put("/settings/security/sso", json={"provider": "azure", "domain": "acme.com", "enforced": True}).status_code == 409
    sso_user(env)
    ok = c.put("/settings/security/sso", json={"provider": "azure", "domain": " ACME.com ", "enforced": True})
    assert ok.status_code == 200 and ok.json()["domain"] == "acme.com" and ok.json()["enforced"] and ok.json()["session_sso"]
    assert ok.json()["provider_name"] == "Microsoft Entra ID" and {p["id"] for p in ok.json()["providers"]} == {"azure", "google", "saml", "oidc"}
    assert c.get("/settings/security/sso").json()["configured"] is True
    off = c.put("/settings/security/sso", json={"provider": "google", "domain": "acme.com"})          # not enforced: no guard
    assert off.json()["enforced"] is False
    assert c.delete("/settings/security/sso").status_code == 204
    assert c.get("/settings/security/sso").json()["configured"] is False


def test_sso_validation_and_other_tenants_settings_stay_private(env):
    c = env.c
    assert c.put("/settings/security/sso", json={"provider": "okta", "domain": "acme.com"}).status_code == 422
    assert c.put("/settings/security/sso", json={"provider": "azure", "domain": "a"}).status_code == 422
    assert c.put("/settings/security/sso", json={"provider": "azure", "domain": "not a domain"}).status_code in (400, 422)
    c.put("/settings/security/sso", json={"provider": "azure", "domain": "acme.com"})
    env.who.current = Principal("user", USER_B, TENANT_B, SCOPES)
    assert c.get("/settings/security/sso").json()["configured"] is False


def test_sso_discover_is_public_and_gives_no_tenant(env):
    env.mem.sso[TENANT_A] = ta.SsoConfig("azure", "acme.com", True, None, NOW)
    got = env.c.get("/auth/sso/discover", params={"email": "ana@acme.com", "redirect_to": "https://app.example/cb"}).json()
    assert got["sso"] and got["provider"] == "azure" and got["enforced"] and got["provider_name"] == "Microsoft Entra ID"
    q = parse_qs(urlparse(got["authorize_url"]).query)
    assert urlparse(got["authorize_url"]).netloc == "proj.supabase.co" and q["provider"] == ["azure"]
    assert TENANT_A not in str(got)
    assert env.c.get("/auth/sso/discover", params={"email": "ana@nobody.com"}).json() == {
        "sso": False, "provider": None, "provider_name": None, "enforced": False, "authorize_url": None}
    assert env.c.get("/auth/sso/discover", params={"email": "no-at-sign"}).json()["sso"] is False
    assert env.c.get("/auth/sso/discover", params={"email": "x"}).status_code == 422
    env.mp.delenv("SUPABASE_URL")
    env.mp.delenv("NEXT_PUBLIC_SUPABASE_URL", raising=False)
    assert env.c.get("/auth/sso/discover", params={"email": "ana@acme.com"}).json()["authorize_url"] is None


def test_sso_discover_without_a_database_is_email_only(env):
    from fastapi import HTTPException

    def nodb():
        raise HTTPException(503, "no database")

    env.mp.setattr(routes, "get_engine", nodb)
    assert env.c.get("/auth/sso/discover", params={"email": "ana@acme.com"}).json()["sso"] is False


# ---- export ------------------------------------------------------------------------------------------

def test_request_export_queues_a_job_for_the_worker(env):
    sent = []
    from jobqueue import set_dispatcher

    set_dispatcher(lambda kind, kwargs: sent.append((kind, kwargs)))
    try:
        env.who.current = Principal("user", USER_A, TENANT_A, SCOPES, email="ana@acme.com")
        got = env.c.post("/tenant/exports")
    finally:
        set_dispatcher(None)
    assert got.status_code == 202 and got.json()["status"] == "pending" and got.json()["download_url"] is None
    kind, kwargs = sent[0]
    assert kind == "tenant_export" and kwargs["export_id"] == got.json()["id"] and kwargs["email"] == "ana@acme.com"
    assert kwargs["user_id"] == USER_A and kwargs["tenant_id"] == TENANT_A
    ready = env.mem._export(TENANT_A, "ready", ready_at=NOW, expires_at=NOW + timedelta(days=7), storage_ref="x")
    expired = env.mem._export(TENANT_A, "ready", ready_at=NOW - timedelta(days=9), expires_at=NOW - timedelta(days=2))
    other = env.mem._export(TENANT_B, "ready", ready_at=NOW, expires_at=NOW + timedelta(days=7))
    items = {i["id"]: i for i in env.c.get("/tenant/exports", params={"limit": 50}).json()["items"]}
    assert str(other.id) not in items
    assert items[str(ready.id)]["download_url"].startswith(f"/tenant/exports/{ready.id}/download?t={TENANT_A}")
    assert items[str(expired.id)]["download_url"] is None and items[str(expired.id)]["expired"] is True
    assert env.c.get(f"/tenant/exports/{ready.id}").json()["id"] == str(ready.id)
    assert env.c.get(f"/tenant/exports/{other.id}").status_code == 404                # another company's export
    assert env.c.get("/tenant/exports", params={"limit": 0}).status_code == 422
    env.mp.setenv("APP_ENV", "prod")
    assert env.c.get(f"/tenant/exports/{ready.id}").json()["download_url"] is None    # no secret configured: no link


def test_an_export_that_cannot_be_queued_is_recorded_not_left_preparing(env):
    def down(kind, params, **kw):
        raise ConnectionError("no queue")

    env.mp.setattr("jobqueue.submit", down)
    got = env.c.post("/tenant/exports")
    assert got.status_code == 503
    assert [e for _, e in env.mem.failed] == ["export could not be queued; try again"]


def test_signed_download_checks_signature_expiry_and_tenant(env):
    data = b"PK-zip-bytes"
    ref = "exports/ready.zip"
    env.docs.put(ref, TENANT_A, data)
    e = env.mem._export(TENANT_A, "ready", ready_at=NOW, expires_at=NOW + timedelta(hours=1), storage_ref=ref)
    url = routes.sign_link(TENANT_A, str(e.id), e.expires_at, routes.DEV_LINK_SECRET)
    ok = env.c.get(url)
    assert ok.status_code == 200 and ok.content == data and ok.headers["content-type"] == "application/zip"
    assert ok.headers["cache-control"] == "no-store" and "tenant-export-" in ok.headers["content-disposition"]
    q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
    path = f"/tenant/exports/{e.id}/download"
    assert env.c.get(path, params={**q, "s": "0" * 64}).status_code == 403
    assert env.c.get(path, params={**q, "s": "short"}).status_code == 422
    assert env.c.get(path, params={**q, "t": TENANT_B}).status_code == 403            # signature belongs to tenant A
    env.mp.setenv("APP_ENV", "prod")
    assert env.c.get(url).status_code == 403                                          # no secret configured: nothing validates
    env.mp.setenv("APP_ENV", "test")
    past = NOW - timedelta(minutes=1)
    old = routes.sign_link(TENANT_A, str(e.id), past, routes.DEV_LINK_SECRET)
    assert env.c.get(old).status_code == 410
    expired = env.mem._export(TENANT_A, "ready", ready_at=NOW, expires_at=NOW - timedelta(seconds=1), storage_ref=ref)
    link = routes.sign_link(TENANT_A, str(expired.id), NOW + timedelta(hours=1), routes.DEV_LINK_SECRET)
    assert env.c.get(link).status_code == 410                                         # signed in time, export itself expired
    gone = env.mem._export(TENANT_A, "ready", ready_at=NOW, expires_at=NOW + timedelta(hours=1), storage_ref="exports/gone.zip")
    missing = routes.sign_link(TENANT_A, str(gone.id), gone.expires_at, routes.DEV_LINK_SECRET)
    assert env.c.get(missing).status_code == 404
    no_ready_at = env.mem._export(TENANT_A, "ready", ready_at=None, expires_at=NOW + timedelta(hours=1), storage_ref=ref)
    assert "tenant-export-export.zip" in env.c.get(routes.sign_link(TENANT_A, str(no_ready_at.id), no_ready_at.expires_at,
                                                                   routes.DEV_LINK_SECRET)).headers["content-disposition"]


# ---- deletion ----------------------------------------------------------------------------------------

def test_approval_is_passed_to_the_store_and_tells_you_who_asked(env):
    from store import tenant_delete

    made = env.c.post("/tenant/deletion-requests", json={"reason": "closing", "confirm_name": "Acme Co"}).json()
    assert made["you_requested"] is True and made["approved_at"] is None

    def approve(s, rid):
        d = env.mem.deletions[0]
        return ta.DeletionRequest(**{**d.__dict__, "approved_by": uuid.UUID(s.user_id), "approved_at": NOW})

    env.mp.setattr(tenant_delete, "approve", approve)
    env.who.current = Principal("user", USER_B, TENANT_A, SCOPES)
    got = env.c.post(f"/tenant/deletion-requests/{made['id']}/approve")
    assert got.status_code == 200 and got.json()["approved_by"] == USER_B and got.json()["you_requested"] is False
    env.who.current = Principal("service", None, TENANT_A, SCOPES)
    assert env.c.post(f"/tenant/deletion-requests/{made['id']}/approve").status_code == 403


def test_record_retention_get_and_put(env):
    from api.routes import data_lifecycle
    from store import tenant_delete

    state = {"v": tenant_delete.RecordRetention(2555, None)}
    env.mp.setattr(tenant_delete, "get_record_retention", lambda s: state["v"])

    def put(s, *, audit_days, photo_days):
        state["v"] = tenant_delete.RecordRetention(audit_days, photo_days)
        return state["v"]

    env.mp.setattr(tenant_delete, "put_record_retention", put)
    c, who = make_client(data_lifecycle.router)
    who.current = Principal("user", USER_A, TENANT_A, SCOPES)
    got = c.get("/settings/record-retention").json()
    assert got["audit_days"] == 2555 and got["photo_days"] is None and [x["data"] for x in got["lines"]] == ["Photos", "Audit log"]
    r = c.put("/settings/record-retention", json={"audit_days": 400, "photo_days": 90})
    assert r.status_code == 200 and r.json()["photo_days"] == 90
    assert c.put("/settings/record-retention", json={"audit_days": 30}).status_code == 422
    who.current = Principal("service", None, TENANT_A, SCOPES)
    assert c.put("/settings/record-retention", json={"audit_days": 400}).status_code == 403


def test_deletion_request_list_cancel_and_isolation(env):
    c = env.c
    bad = c.post("/tenant/deletion-requests", json={"reason": "closing", "confirm_name": "Wrong"})
    assert bad.status_code in (400, 422)
    made = c.post("/tenant/deletion-requests", json={"reason": "closing", "confirm_name": "Acme Co"})
    assert made.status_code == 201 and made.json()["status"] == "pending"
    rid = made.json()["id"]
    assert [d["id"] for d in c.get("/tenant/deletion-requests").json()["items"]] == [rid]
    assert c.post("/tenant/deletion-requests", json={"reason": "", "confirm_name": "Acme Co"}).status_code == 422
    assert c.post("/tenant/deletion-requests", json={"reason": "x", "confirm_name": ""}).status_code == 422
    env.who.current = Principal("user", USER_B, TENANT_B, SCOPES)
    assert c.get("/tenant/deletion-requests").json()["items"] == []
    assert c.post(f"/tenant/deletion-requests/{rid}/cancel").status_code == 404
    env.who.current = Principal("user", USER_A, TENANT_A, SCOPES)
    assert c.post(f"/tenant/deletion-requests/{rid}/cancel").json()["status"] == "cancelled"
    assert c.post(f"/tenant/deletion-requests/{rid}/cancel").status_code in (409, 422)      # only while pending


def test_api_keys_cannot_manage_security_export_or_deletion(env):
    env.who.current = Principal("service", None, TENANT_A, SCOPES)
    rid, eid = uuid.uuid4(), uuid.uuid4()
    calls = [("GET", "/settings/security/sso", None), ("PUT", "/settings/security/sso", {"provider": "azure", "domain": "acme.com"}),
             ("DELETE", "/settings/security/sso", None), ("POST", "/tenant/exports", None), ("GET", "/tenant/exports", None),
             ("GET", f"/tenant/exports/{eid}", None), ("POST", "/tenant/deletion-requests", {"reason": "x", "confirm_name": "Acme Co"}),
             ("GET", "/tenant/deletion-requests", None), ("POST", f"/tenant/deletion-requests/{rid}/cancel", None)]
    for method, path, body in calls:
        r = env.c.request(method, path, **({"json": body} if body else {}))
        assert r.status_code == 403, (method, path)


def test_link_secret_prefers_explicit_then_jwt_then_dev():
    assert routes.link_secret({"EXPORT_LINK_SECRET": " a ", "SUPABASE_JWT_SECRET": "b"}) == "a"
    assert routes.link_secret({"SUPABASE_JWT_SECRET": "b"}) == "b"
    assert routes.link_secret({"APP_ENV": "dev"}) == routes.DEV_LINK_SECRET
    assert routes.link_secret({}) is None
    assert sso_core.PROVIDERS
