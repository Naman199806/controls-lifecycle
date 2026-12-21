"""E2E (brief 111): what a plant's IT/OT security team signs off before a pilot. Synthetic data only.

Always (CI, no database): the security pack exists and every answer in the questionnaire cites a file that
exists in the repo; the authenticator refuses an email sign-in for a tenant that requires SSO.

With STORE_TEST_DATABASE_URL (or a testcontainer), through real JWT verification and a fake identity provider:
1. The owner signs in with Microsoft Entra ID (fake IdP), sets plant.example.com as the SSO domain, and only then
   makes SSO required. A colleague's password sign-in is refused (401 sso_required); the same colleague signs
   in through the authorize URL that discovery hands out and gets in.
2. The owner asks for a full export: a zip of CSV + JSON (+ uploaded files) behind a signed link that expires.
3. The owner downloads the audit trail as CSV for a date range; the SSO change and the export are in it.
4. The owner asks to delete the organization. Nothing happens for 7 days; a second admin approves it, afterwards the service role executes
   it: every tenant row is gone and the proof of deletion stays.
"""
from __future__ import annotations

import csv
import io
import os
import re
import sys
import uuid
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
DOMAIN = "plant.example.com"


# ---- always ------------------------------------------------------------------------------------------

def test_security_pack_cites_files_that_exist():
    pack = ROOT / "docs" / "security"
    for name in ("README.md", "data-flow.md", "data-inventory.md", "read-only.md", "sub-processors.md",
                 "encryption.md", "retention-and-deletion.md", "incident-response.md", "questionnaire.md", "sso.md"):
        assert (pack / name).exists(), name
    q = (pack / "questionnaire.md").read_text(encoding="utf-8")
    cited = set(re.findall(r"`((?:services|packages|db|deploy|infra|apps|docs|tests|\.github)/[^`\s:#]+)", q))
    assert len(cited) >= 25, "every answer points at code or config"
    missing = [c for c in sorted(cited) if not (ROOT / c.rstrip("/")).exists()]
    assert missing == [], missing


def test_sso_required_refuses_email_sign_in_without_a_database():
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient

    from api.core.auth import AuthConfig, Authenticator, Principal
    from api.core.errors import install_error_handlers
    from api.core.sso import SsoPolicy
    from sso_fake import SECRET, FakeIdentityProvider

    tenant = str(uuid.uuid4())
    authn = Authenticator(AuthConfig(app_env="prod", jwt_secret=SECRET),
                          sso_policies=lambda t: SsoPolicy("google", DOMAIN, True))
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/me")
    def me(p: Principal = Depends(authn.require("plant:read"))):
        return {"sso": p.sso}

    c, idp = TestClient(app), FakeIdentityProvider(tenant)
    assert c.get("/me", headers={"Authorization": f"Bearer {idp.sign_in_password('a@' + DOMAIN)}"}).status_code == 401
    ok = c.get("/me", headers={"Authorization": f"Bearer {idp.sign_in_sso('a@' + DOMAIN, 'google')}"})
    assert ok.status_code == 200 and ok.json() == {"sso": True}


# ---- full flow on Postgres ---------------------------------------------------------------------------

def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    container = None
    if not url:
        try:
            from testcontainers.postgres import PostgresContainer
        except ImportError:
            pytest.skip("testcontainers not installed and STORE_TEST_DATABASE_URL not set")
        try:
            container = PostgresContainer("pgvector/pgvector:pg16")
            container.start()
        except Exception as e:  # docker missing, daemon down, image pull blocked...
            pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    os.environ["STORE_TEST_DATABASE_URL"] = url
    from compliance_harness import migrated_engine

    try:
        eng = migrated_engine()
        with eng.begin() as conn:
            if conn.execute(text("select to_regclass('public.tenant_sso_config')")).scalar() is None:
                raw = conn.connection.driver_connection
                raw.execute((ROOT / "db" / "migrations" / "0044_tenant_admin.sql").read_text(encoding="utf-8"))
                raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
        yield eng
        eng.dispose()
    finally:
        if container is not None:
            container.stop()


@pytest.fixture
def world(engine, monkeypatch, tmp_path):
    """The API with real JWT checks + the tenant's SSO policy from the database, a fake IdP, one tenant."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core import sso
    from api.core.auth import AuthConfig, Authenticator, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.routes import audit as audit_routes
    from api.routes import tenant_admin
    from jobqueue import LocalDocumentStore, configure_documents
    from sso_fake import SECRET, FakeIdentityProvider

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr("api.routes.tenant_admin.get_engine", lambda: engine)
    monkeypatch.setenv("SUPABASE_URL", "https://proj.supabase.co")
    monkeypatch.setenv("EXPORT_LINK_SECRET", "e2e-link-secret")
    configure_documents(LocalDocumentStore(tmp_path))

    name = f"Acme Foods {uuid.uuid4().hex[:6]}"
    owner, colleague = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        for uid, role in ((owner, "owner"), (colleague, "member")):
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": uid, "r": role})
    idp = FakeIdentityProvider(str(tid))
    idp.users[f"owner@{DOMAIN}"] = str(owner)
    idp.users[f"ana@{DOMAIN}"] = str(colleague)

    from jobqueue import set_dispatcher
    from worker.jobs_tenant_export import run_export

    set_dispatcher(lambda kind, kw: run_export(engine, LocalDocumentStore(tmp_path), tenant_id=kw["tenant_id"],
                                               user_id=kw["user_id"], export_id=kw["export_id"]))
    lookup = sso.CachedPolicyLookup(sso.store_policy_loader(engine), ttl=0)   # no caching inside the test
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(tenant_admin.router)
    app.include_router(audit_routes.router)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(
        AuthConfig(app_env="prod", jwt_secret=SECRET), sso_policies=lookup)
    yield TestClient(app, raise_server_exceptions=False), idp, str(tid), name
    set_dispatcher(None)
    configure_documents(None)


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_pilot_security_signoff(world, engine):
    c, idp, tid, name = world

    # 1. SSO for the plant's domain, then required
    owner = idp.sign_in_sso(f"owner@{DOMAIN}", "azure")
    r = c.put("/settings/security/sso", headers=_h(owner), json={"provider": "azure", "domain": DOMAIN})
    assert r.status_code == 200 and r.json()["enforced"] is False
    pw = idp.sign_in_password(f"ana@{DOMAIN}")
    assert c.get("/settings/security/sso", headers=_h(pw)).status_code == 200      # optional: email still works
    r = c.put("/settings/security/sso", headers=_h(owner), json={"provider": "azure", "domain": DOMAIN, "enforced": True})
    assert r.status_code == 200 and r.json()["enforced"] is True

    refused = c.get("/settings/security/sso", headers=_h(pw))
    assert refused.status_code == 401 and refused.headers["www-authenticate"] == 'Bearer error="sso_required"'
    disc = c.get("/auth/sso/discover", params={"email": f"ana@{DOMAIN}"}).json()
    assert disc["sso"] and disc["enforced"] and disc["provider_name"] == "Microsoft Entra ID"
    ana = idp.follow(disc["authorize_url"], f"ana@{DOMAIN}")
    me = c.get("/settings/security/sso", headers=_h(ana))
    assert me.status_code == 200 and me.json()["session_sso"] is True
    assert c.put("/settings/security/sso", headers=_h(ana),                       # a member cannot turn it off
                 json={"provider": "azure", "domain": DOMAIN}).status_code == 403

    # 2. full export behind a signed, expiring link
    r = c.post("/tenant/exports", headers=_h(owner))
    assert r.status_code == 202
    exp = c.get(f"/tenant/exports/{r.json()['id']}", headers=_h(owner)).json()
    assert exp["status"] == "ready" and exp["download_url"].startswith(f"/tenant/exports/{exp['id']}/download?")
    expires = datetime.fromisoformat(exp["expires_at"]) - datetime.fromisoformat(exp["ready_at"])
    assert timedelta(hours=1) <= expires <= timedelta(days=7)
    z = c.get(exp["download_url"])                                                # no session: the link is enough
    assert z.status_code == 200
    with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
        names = set(zf.namelist())
    assert {"tables/tenant_sso_config.json", "tables/tenant_sso_config.csv", "manifest.json"} <= names
    assert c.get(exp["download_url"].replace("s=", "s=0")).status_code in (403, 422)

    # 3. audit trail by date range
    today = date.today()
    r = c.get("/audit/export.csv", headers=_h(owner), params={"since": str(today), "until": str(today)})
    assert r.status_code == 200
    actions = {row["action"] for row in csv.DictReader(io.StringIO(r.text))}
    assert {"tenant_sso_config.created", "export_request.created", "export_request.ready",
            "export_request.downloaded"} <= actions
    old = c.get("/audit/export.csv", headers=_h(owner),
                params={"since": str(today - timedelta(days=30)), "until": str(today - timedelta(days=20))})
    assert list(csv.DictReader(io.StringIO(old.text))) == []

    # 4. deletion: one admin asks, a SECOND approves, then a 7-day hold
    r = c.post("/tenant/deletion-requests", headers=_h(owner), json={"reason": "Pilot finished", "confirm_name": name})
    assert r.status_code == 201
    req = r.json()
    assert c.post(f"/tenant/deletion-requests/{req['id']}/approve", headers=_h(owner)).status_code == 409
    with engine.begin() as conn:
        conn.execute(text("update tenant_member set role = 'admin' where tenant_id = :t and role = 'member'"), {"t": tid})
    r = c.post(f"/tenant/deletion-requests/{req['id']}/approve", headers=_h(ana))
    assert r.status_code == 200 and r.json()["approved_at"]
    from store import service_session, tenant_admin, tenant_delete

    with service_session(engine) as s:
        assert req["id"] not in [str(d.id) for d in tenant_delete.due(s)]            # on hold
    later = datetime.now(timezone.utc) + timedelta(days=7, minutes=1)
    with service_session(engine) as s:
        due = [d for d in tenant_delete.due(s, later) if str(d.id) == req["id"]]
        assert len(due) == 1
        res = tenant_delete.execute(s, due[0].id, remove_files=lambda t: 0, sign=lambda b: ("sig", "key"),
                                    backup_days=30, now=later)
    assert res.certificate["tenant_name"] == name
    with engine.begin() as conn:
        left = conn.execute(text("select count(*) from tenant where id = :t"), {"t": tid}).scalar_one()
        audit_left = conn.execute(text("select count(*) from audit_log where tenant_id = :t"), {"t": tid}).scalar_one()
    assert (left, audit_left) == (0, 0)
    with service_session(engine) as s:
        proof = tenant_admin.deletion_log(s, tid)
    assert len(proof) == 1 and proof[0]["row_counts"]["tenant_member"] == 2
    after = c.get("/settings/security/sso", headers=_h(owner))          # a stale token now sees nothing
    assert after.status_code != 200 or after.json()["configured"] is False
