"""E2E (brief 276): the pass-the-plant-IT-review flow on a real database. Synthetic data only; no network.

1. The owner signs in over SAML (mock enterprise IdP, Okta flavoured metadata), previews the IdP metadata, and makes
   SSO required with provider `saml`; a colleague's password sign-in is refused, her SAML sign-in works.
2. The IdP's SCIM client (a company API key) finds her by email and sets active=false. Her access token is still
   valid, but the API refuses it: at once on the instance that took the call, and on a second instance no later than
   its 60 second cache (the promise is 5 minutes). Setting active=true brings her back; the last owner is protected.
3. The live self-check reads the real catalog: row-level security on every company table, audit append-only.
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
DOMAIN = "plant.example.com"


@pytest.fixture(scope="module")
def engine():
    if not os.environ.get("STORE_TEST_DATABASE_URL"):
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    from compliance_harness import migrated_engine

    eng = migrated_engine()
    with eng.begin() as conn:
        conn.execute(text("alter table auth.users add column if not exists email text"))
        conn.execute(text("grant select on auth.users to service_role"))
    yield eng
    eng.dispose()


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def world(engine, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core import auth, deprovision, sso
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.routes import it_self_check, scim, sso_metadata, tenant_admin
    from mock_idp import MockEnterpriseIdp
    from sso_fake import SECRET

    for mod in ("api.db.get_engine", "api.routes.tenant_admin.get_engine", "api.routes.scim.get_engine",
                "api.routes.it_self_check.get_engine"):
        monkeypatch.setattr(mod, lambda: engine)
    monkeypatch.setenv("SUPABASE_URL", "https://proj.supabase.co")

    owner, ana, bob = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                           {"n": f"Acme {uuid.uuid4().hex[:6]}"}).scalar_one()
        for uid, role, mail in ((owner, "owner", "owner"), (ana, "member", "ana"), (bob, "member", "bob")):
            conn.execute(text("insert into auth.users (id, email) values (:u, :e)"), {"u": uid, "e": f"{mail}@{DOMAIN}"})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                         {"t": tid, "u": uid, "r": role})
    idp = MockEnterpriseIdp(str(tid))
    idp.users.update({f"owner@{DOMAIN}": str(owner), f"ana@{DOMAIN}": str(ana), f"bob@{DOMAIN}": str(bob)})

    clock = Clock()
    keys = auth.InMemoryKeyStore()
    keys.add("scim-key", auth.ApiKeyRecord(tenant_id=str(tid), scopes=frozenset({"plant:write"}), created_by=str(owner)))

    monkeypatch.setattr(deprovision, "_lookups", {})

    def instance(takes_scim_calls=False):               # one API instance: its own policy and membership caches
        active = deprovision.CachedActive(deprovision.store_loader(engine), clock=clock)
        if takes_scim_calls:                            # in production the process-wide lookup is registered like this
            deprovision._lookups["this-instance"] = active
        return auth.Authenticator(
            auth.AuthConfig(app_env="prod", jwt_secret=SECRET), keys,
            sso_policies=sso.CachedPolicyLookup(sso.store_policy_loader(engine), ttl=0), active_members=active)

    def client(authn):
        app = FastAPI()
        install_error_handlers(app)
        app.add_middleware(ErrorMiddleware)
        for r in (tenant_admin.router, scim.router, sso_metadata.router, it_self_check.router):
            app.include_router(r)
        app.dependency_overrides[auth.get_authenticator] = lambda: authn
        return TestClient(app, raise_server_exceptions=False)

    yield client(instance(True)), client(instance()), idp, clock, str(tid), (owner, ana, bob)


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


KEY = {"X-API-Key": "scim-key"}


def test_saml_sso_scim_deprovisioning_and_self_check(world):
    c1, c2, idp, clock, tid, (owner, ana, bob) = world
    from mock_idp import okta_saml_metadata

    # 1. metadata preview, then SAML as the required provider
    prev = c1.post("/settings/security/sso/metadata/preview", headers=_h(idp.sign_in_saml(f"owner@{DOMAIN}")),
                   json={"kind": "saml", "saml_xml": okta_saml_metadata()})
    assert prev.status_code == 200 and prev.json()["vendor"] == "okta"
    owner_tok = idp.sign_in_saml(f"owner@{DOMAIN}")
    r = c1.put("/settings/security/sso", headers=_h(owner_tok),
               json={"provider": "saml", "domain": DOMAIN, "enforced": True})
    assert r.status_code == 200 and r.json()["provider"] == "saml" and r.json()["enforced"] is True
    assert c1.get("/settings/security/sso", headers=_h(idp.sign_in_password(f"ana@{DOMAIN}"))).status_code == 401
    ana_tok = idp.sign_in_saml(f"ana@{DOMAIN}")
    assert c1.get("/settings/security/sso", headers=_h(ana_tok)).status_code == 200
    assert c2.get("/settings/security/sso", headers=_h(ana_tok)).status_code == 200     # second instance caches her

    # 2. the IdP deprovisions her over SCIM
    found = c1.get("/scim/v2/Users", headers=KEY, params={"filter": f'userName eq "ana@{DOMAIN}"'}).json()
    assert found["totalResults"] == 1 and found["Resources"][0]["id"] == str(ana)
    p = c1.patch(f"/scim/v2/Users/{ana}", headers=KEY,
                 json={"Operations": [{"op": "Replace", "path": "active", "value": "False"}]})
    assert p.status_code == 200 and p.json()["active"] is False
    gone = c1.get("/settings/security/sso", headers=_h(ana_tok))
    assert gone.status_code == 401 and 'error="access_revoked"' in gone.headers["www-authenticate"]
    # the other instance still holds its cached answer, then refuses within the cache lifetime (<< 5 minutes)
    from api.core import deprovision
    assert c2.get("/settings/security/sso", headers=_h(ana_tok)).status_code == 200
    clock.t += deprovision.CACHE_SECONDS + 1
    assert c2.get("/settings/security/sso", headers=_h(ana_tok)).status_code == 401
    assert deprovision.CACHE_SECONDS + 1 < deprovision.MAX_LAG_SECONDS
    assert c1.get("/settings/security/sso", headers=_h(idp.sign_in_saml(f"bob@{DOMAIN}"))).status_code == 200  # others fine

    # reactivation, a person's session cannot use SCIM, the last owner is protected, creating is refused
    assert c1.patch(f"/scim/v2/Users/{ana}", headers=KEY,
                    json={"Operations": [{"op": "replace", "value": {"active": True}}]}).json()["active"] is True
    assert c1.get("/settings/security/sso", headers=_h(ana_tok)).status_code == 200
    assert c1.delete(f"/scim/v2/Users/{bob}", headers=_h(owner_tok)).status_code == 403
    assert c1.delete(f"/scim/v2/Users/{owner}", headers=KEY).status_code == 409
    assert c1.post("/scim/v2/Users", headers=KEY, json={}).status_code == 501
    assert c1.delete(f"/scim/v2/Users/{bob}", headers=KEY).status_code == 204
    with_engine = c1  # noqa: F841

    # 3. the live self-check, against the real catalog
    sc = c1.get("/security/self-check", headers=_h(owner_tok), params={}).json()
    by = {x["key"]: x for x in sc["checks"]}
    assert by["rls"]["status"] == "ok" and by["audit"]["status"] in ("ok", "warn")
    assert by["audit"]["status"] == "ok" or "no entries" in by["audit"]["detail"]
    assert by["backups"]["status"] == "unknown" and by["collector"]["status"] == "ok"
    assert by["tls"]["status"] == "fail"                                   # plain http in a test client: said so
