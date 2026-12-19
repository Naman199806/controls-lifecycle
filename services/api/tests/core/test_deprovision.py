"""Brief 276: SAML/OIDC sign-in with a mock IdP, and 'a removed person loses access within 5 minutes'."""
from __future__ import annotations

import sys
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from api import core
from api.core import auth, deprovision, sso
from api.core.auth import Principal
from api.core.settings import Settings

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mock_idp import MockEnterpriseIdp  # noqa: E402
from sso_fake import SECRET  # noqa: E402

TENANT = "11111111-1111-1111-1111-111111111111"


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def make(active, policy=None):
    app = FastAPI()
    core.install(app, Settings(_env_file=None, APP_ENV="test", RATE_LIMIT_PER_MIN=0))
    authn = auth.Authenticator(auth.AuthConfig(app_env="test", jwt_secret=SECRET, jwt_audience="authenticated"),
                               sso_policies=(lambda t: policy), active_members=active)

    @app.get("/me")
    def me(p: Principal = Depends(authn.require())):
        return {"email": p.email, "sso": p.sso}

    return TestClient(app)


def h(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_cache_is_well_inside_the_promise():
    assert deprovision.CACHE_SECONDS * 2 <= deprovision.MAX_LAG_SECONDS
    with pytest.raises(ValueError):
        deprovision.CachedActive(lambda t, u: True, ttl=deprovision.MAX_LAG_SECONDS + 1)


def test_removed_person_loses_access_within_five_minutes():
    clock, members = Clock(), {"ann"}
    cached = deprovision.CachedActive(lambda t, u: u in members, clock=clock)
    idp = MockEnterpriseIdp(TENANT)
    idp.users["ann@plant.example.com"] = "ann"
    c = make(cached)
    tok = idp.sign_in_saml("ann@plant.example.com")
    assert c.get("/me", headers=h(tok)).status_code == 200
    members.clear()                                   # the IdP deprovisions her (SCIM) on another instance
    clock.t += deprovision.MAX_LAG_SECONDS            # worst case: five minutes later
    r = c.get("/me", headers=h(tok))                  # her access token is still valid for an hour
    assert r.status_code == 401 and 'error="access_revoked"' in r.headers["www-authenticate"]


def test_instance_that_took_the_scim_call_applies_it_at_once():
    members, clock = {"ann"}, Clock()
    cached = deprovision.CachedActive(lambda t, u: u in members, clock=clock)
    idp = MockEnterpriseIdp(TENANT)
    idp.users["ann@plant.example.com"] = "ann"
    c = make(cached)
    tok = idp.sign_in_oidc("ann@plant.example.com")
    assert c.get("/me", headers=h(tok)).status_code == 200
    members.clear()
    cached.forget(TENANT, "ann")
    assert c.get("/me", headers=h(tok)).status_code == 401


def test_membership_failure_fails_closed():
    def boom(t, u):
        raise RuntimeError("db down")

    assert make(boom).get("/me", headers=h(MockEnterpriseIdp(TENANT).sign_in_saml("a@plant.example.com"))
                          ).status_code == 503


def test_saml_and_oidc_satisfy_an_enforced_enterprise_policy_but_passwords_do_not():
    idp = MockEnterpriseIdp(TENANT)
    for provider in ("saml", "oidc"):
        c = make(lambda t, u: True, sso.SsoPolicy(provider, "plant.example.com", True))
        assert c.get("/me", headers=h(idp.sign_in_saml("a@plant.example.com"))).json()["sso"] is True
        assert c.get("/me", headers=h(idp.sign_in_oidc("b@plant.example.com"))).status_code == 200
        assert c.get("/me", headers=h(idp.sign_in_password("c@plant.example.com"))).status_code == 401
        assert c.get("/me", headers=h(idp.sign_in_saml("d@contractor.example.net"))).status_code == 401  # domain


def test_enterprise_start_request_and_labels():
    url, body = sso.enterprise_start("https://proj.supabase.example/", "plant.example.com", redirect_to="https://x/y")
    assert url == "https://proj.supabase.example/auth/v1/sso" and body["domain"] == "plant.example.com"
    with pytest.raises(ValueError):
        sso.authorize_url("https://p", "saml", domain="plant.example.com")
    assert set(sso.PROVIDERS) == {"azure", "google", "saml", "oidc"}


def test_non_uuid_dev_principals_are_not_checked(monkeypatch):
    # store_loader treats ids that are not UUIDs (dev tenant) as active without touching the database
    assert deprovision.store_loader(None)("dev-tenant", "dev-user") is True
    assert uuid4()
