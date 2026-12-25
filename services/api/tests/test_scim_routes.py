"""Brief 276: SCIM-style deprovisioning endpoints (Entra ID / Okta call these). A fake store, no database."""
from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import core
from api.core import deprovision
from api.core import auth
from api.core.settings import Settings
from api.routes import scim as scim_routes
from store import scim as store_scim
from store.errors import StoreInvalidTransition

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mock_idp import MockEnterpriseIdp  # noqa: E402
from sso_fake import SECRET  # noqa: E402

TENANT = "11111111-1111-1111-1111-111111111111"


@dataclass
class U:
    user_id: UUID
    email: str
    role: str = "member"
    active: bool = True


class Dir:
    def __init__(self):
        self.users = {u.user_id: u for u in (U(uuid4(), "ann@plant.example.com"), U(uuid4(), "own@plant.example.com",
                                                                                    "owner"))}

    def get(self, s, t, u):
        return self.users.get(u)

    def find_by_email(self, s, t, e):
        return [u for u in self.users.values() if u.email == e.lower()]

    def deactivate(self, s, t, u, source="scim"):
        x = self.users.get(u)
        if x is None:
            return False
        if x.role == "owner":
            raise StoreInvalidTransition("cannot deprovision the last owner of a company")
        x.active = False
        return True

    def reactivate(self, s, t, u):
        x = self.users.get(u)
        if x is None:
            return False
        x.active = True
        return True


@pytest.fixture
def env(monkeypatch):
    d = Dir()
    for n in ("get", "find_by_email", "deactivate", "reactivate"):
        monkeypatch.setattr(store_scim, n, getattr(d, n))
    from contextlib import nullcontext
    monkeypatch.setattr(scim_routes, "_session", lambda: nullcontext(None))
    forgotten = []
    monkeypatch.setattr(deprovision, "forget", lambda t, u: forgotten.append((t, u)))
    app = FastAPI()
    core.install(app, Settings(_env_file=None, APP_ENV="test", RATE_LIMIT_PER_MIN=0))
    app.include_router(scim_routes.router)
    keys = auth.InMemoryKeyStore()
    keys.add("scim-key", auth.ApiKeyRecord(tenant_id=TENANT, scopes=frozenset({"plant:write"})))
    authn = auth.Authenticator(auth.AuthConfig(app_env="test", jwt_secret=SECRET, jwt_audience="authenticated"), keys)
    app.dependency_overrides[auth.get_authenticator] = lambda: authn
    c = TestClient(app)
    c.headers["X-API-Key"] = "scim-key"
    return c, d, forgotten, MockEnterpriseIdp(TENANT)


def test_find_then_deactivate_with_entra_style_patch(env):
    c, d, forgotten, _ = env
    r = c.get("/scim/v2/Users", params={"filter": 'userName eq "Ann@plant.example.com"'}).json()
    assert r["totalResults"] == 1
    uid = r["Resources"][0]["id"]
    p = c.patch(f"/scim/v2/Users/{uid}", json={"schemas": [scim_routes.PATCH_SCHEMA],
                                              "Operations": [{"op": "Replace", "path": "active", "value": "False"}]})
    assert p.status_code == 200 and p.json()["active"] is False
    assert forgotten == [(TENANT, uid)]                       # this instance stops honouring her tokens at once


def test_okta_style_patch_and_reactivate(env):
    c, d, _, _ = env
    uid = next(iter(d.users))
    c.patch(f"/scim/v2/Users/{uid}", json={"Operations": [{"op": "replace", "value": {"active": False}}]})
    assert c.get(f"/scim/v2/Users/{uid}").json()["active"] is False
    c.patch(f"/scim/v2/Users/{uid}", json={"Operations": [{"op": "replace", "value": {"active": True}}]})
    assert c.get(f"/scim/v2/Users/{uid}").json()["active"] is True


def test_delete_revokes_and_last_owner_is_protected(env):
    c, d, _, _ = env
    ann, owner = list(d.users)
    assert c.delete(f"/scim/v2/Users/{ann}").status_code == 204 and d.users[ann].active is False
    assert c.delete(f"/scim/v2/Users/{owner}").status_code == 409
    assert c.delete(f"/scim/v2/Users/{uuid4()}").status_code == 404
    assert c.delete("/scim/v2/Users/not-a-uuid").status_code == 404


def test_only_a_company_key_may_call_and_other_requests_are_refused(env):
    c, d, _, idp = env
    uid = next(iter(d.users))
    tok = idp.sign_in_saml("boss@plant.example.com")
    assert c.delete(f"/scim/v2/Users/{uid}", headers={"X-API-Key": "", "Authorization": f"Bearer {tok}"}
                    ).status_code == 403                    # a person's session, even an admin's, is not SCIM
    assert c.get("/scim/v2/Users", params={"filter": "userName co ann"}).status_code == 400
    assert c.patch(f"/scim/v2/Users/{uid}", json={"Operations": [{"op": "replace", "path": "displayName",
                                                                 "value": "x"}]}).status_code == 400
    assert c.post("/scim/v2/Users", json={}).status_code == 501
    assert c.get("/scim/v2/ServiceProviderConfig").json()["patch"]["supported"] is True


def test_metadata_preview_route(env, monkeypatch):
    from api.routes import sso_metadata
    from mock_idp import entra_oidc_discovery, okta_saml_metadata, FAKE_CERT_SHA256

    c, _, _, _ = env
    app = c.app
    app.include_router(sso_metadata.router)
    ok = c.post("/settings/security/sso/metadata/preview", json={"kind": "saml", "saml_xml": okta_saml_metadata()})
    assert ok.status_code == 200 and ok.json()["vendor"] == "okta" and ok.json()["cert_sha256"] == [FAKE_CERT_SHA256]
    o = c.post("/settings/security/sso/metadata/preview", json={"kind": "oidc", "oidc": entra_oidc_discovery()})
    assert o.json()["vendor"] == "entra"
    bad = c.post("/settings/security/sso/metadata/preview", json={"kind": "saml", "saml_xml": "<nope"})
    assert bad.status_code == 422 and "XML" in bad.json()["detail"]
    assert c.post("/settings/security/sso/metadata/preview", json={"kind": "oidc"}).status_code == 422
    monkeypatch.setenv("SUPABASE_URL", "https://proj.supabase.example")
    assert c.get("/settings/security/sso/service-provider").json()["acs_url"].endswith("/auth/v1/sso/saml/acs")


@pytest.mark.parametrize("operation, job", [
    ({"op": "replace", "path": "roles", "value": [{"value": "Plant-Quality"}]}, "quality"),
    ({"op": "Add", "value": {"roles": ["operator", "Line-Owners"]}}, "supervisor"),
    ({"op": "replace", "path": 'roles[primary eq "True"].value', "value": "controls"}, "controls"),
    ({"op": "remove", "path": "roles"}, None),
])
def test_roles_from_the_identity_provider_set_the_job(env, monkeypatch, operation, job):
    from store import tenants as store_tenants

    c, d, _, _ = env
    given = []
    monkeypatch.setattr(store_tenants, "set_job_from_idp", lambda s, t, u, j: given.append((u, j)) or True)
    uid = next(u for u, x in d.users.items() if x.role == "member")
    r = c.patch(f"/scim/v2/Users/{uid}", json={"Operations": [operation]})
    assert r.status_code == 200, r.text
    assert given == [(uid, job)] and d.users[uid].active


def test_a_role_that_names_no_job_is_refused(env, monkeypatch):
    from store import tenants as store_tenants

    c, d, _, _ = env
    monkeypatch.setattr(store_tenants, "set_job_from_idp", lambda *a: pytest.fail("nothing may be written"))
    uid = next(iter(d.users))
    r = c.patch(f"/scim/v2/Users/{uid}", json={"Operations": [{"op": "replace", "path": "roles", "value": "Plant-Admins"}]})
    assert r.status_code == 400 and "job" in r.json()["detail"]

