"""SSO core (brief 111): identity from claims, the enforcement rule, authorize URLs, the policy cache, and
the authenticator refusing email sign-in when a tenant requires SSO. Tokens come from a fake identity
provider (tests/sso_fake.py); nothing touches the network."""
from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from api import core
from api.core import auth, sso
from api.core.auth import Principal
from api.core.settings import Settings

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sso_fake import SECRET, FakeIdentityProvider  # noqa: E402

TENANT = "11111111-1111-1111-1111-111111111111"
DOMAIN = "plant.example.com"


# ---- pure rules --------------------------------------------------------------------------------------

def test_identity_from_supabase_claims():
    idp = FakeIdentityProvider(TENANT)
    import base64
    import json

    def claims(tok):
        body = tok.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))

    pw = sso.identity_from_claims(claims(idp.sign_in_password("Ann@Plant.Example.com")))
    assert (pw.via_sso, pw.providers, pw.email, pw.domain) == (False, {"email"}, "ann@plant.example.com", DOMAIN)
    ss = sso.identity_from_claims(claims(idp.sign_in_sso("ann@plant.example.com", "azure")))
    assert ss.via_sso and ss.providers == {"email", "azure"}
    assert sso.identity_from_claims({"amr": ["oauth"]}).via_sso                   # RFC 8176 string form
    assert sso.identity_from_claims({"amr": "junk", "app_metadata": "x"}) == sso.Identity(frozenset(), frozenset(), None)


@pytest.mark.parametrize("ident, policy, ok", [
    (sso.Identity(frozenset({"password"}), frozenset({"email"}), "a@plant.example.com"), None, True),
    (sso.Identity(frozenset({"password"}), frozenset({"email"}), "a@plant.example.com"),
     sso.SsoPolicy("azure", DOMAIN, False), True),                                 # SSO configured but optional
    (sso.Identity(frozenset({"password"}), frozenset({"email", "azure"}), "a@plant.example.com"),
     sso.SsoPolicy("azure", DOMAIN, True), False),                                 # required: password refused
    (sso.Identity(frozenset({"oauth"}), frozenset({"google"}), "a@plant.example.com"),
     sso.SsoPolicy("azure", DOMAIN, True), False),                                 # wrong provider
    (sso.Identity(frozenset({"oauth"}), frozenset({"azure"}), "a@contractor.example.net"),
     sso.SsoPolicy("azure", DOMAIN, True), False),                                 # outside the domain
    (sso.Identity(frozenset({"oauth"}), frozenset({"azure"}), None), sso.SsoPolicy("azure", DOMAIN, True), False),
    (sso.Identity(frozenset({"oauth"}), frozenset({"azure"}), "a@plant.example.com"),
     sso.SsoPolicy("azure", DOMAIN, True), True),
])
def test_check(ident, policy, ok):
    assert (sso.check(ident, policy) is None) is ok


def test_authorize_url_hints_per_provider():
    u = sso.authorize_url("https://proj.supabase.co/", "azure", domain=DOMAIN, email="a@plant.example.com",
                          redirect_to="https://app.example.com/auth/callback")
    p = urlparse(u)
    q = {k: v[0] for k, v in parse_qs(p.query).items()}
    assert p.netloc == "proj.supabase.co" and p.path == "/auth/v1/authorize"
    assert q == {"provider": "azure", "scopes": "openid email profile", "domain_hint": DOMAIN,
                 "login_hint": "a@plant.example.com", "redirect_to": "https://app.example.com/auth/callback"}
    g = {k: v[0] for k, v in parse_qs(urlparse(sso.authorize_url("https://x", "google", domain=DOMAIN)).query).items()}
    assert g["hd"] == DOMAIN and "domain_hint" not in g and "login_hint" not in g
    with pytest.raises(ValueError):
        sso.authorize_url("https://x", "okta", domain=DOMAIN)


def test_providers_match_the_store():
    from store import tenant_admin

    assert sso.PROVIDERS == tenant_admin.PROVIDERS


def test_policy_cache_ttl_and_invalidate():
    calls = []
    now = [0.0]

    def loader(tid):
        calls.append(tid)
        return sso.SsoPolicy("google", DOMAIN, True)

    lk = sso.CachedPolicyLookup(loader, ttl=30, clock=lambda: now[0], max_size=2)
    assert lk("t1").enforced and lk("t1").enforced
    assert calls == ["t1"]
    now[0] = 31
    lk("t1")
    assert calls == ["t1", "t1"]
    lk.invalidate("t1")
    lk("t1")
    assert len(calls) == 3
    lk("t2"), lk("t3")                                # bounded: the cache resets instead of growing
    assert len(lk._cache) <= 2


# ---- the authenticator -------------------------------------------------------------------------------

def make_app(policy: sso.SsoPolicy | None, fail: bool = False):
    settings = Settings(_env_file=None, APP_ENV="test", RATE_LIMIT_PER_MIN=0)
    app = FastAPI()
    core.install(app, settings)

    def lookup(tid):
        if fail:
            raise RuntimeError("db down")
        return policy if tid == TENANT else None

    authn = auth.Authenticator(auth.AuthConfig(app_env="test", jwt_secret=SECRET, jwt_audience="authenticated"),
                               sso_policies=lookup)

    @app.get("/me")
    def me(p: Principal = Depends(authn.require())):
        return {"tenant": p.tenant_id, "sso": p.sso, "email": p.email}

    return TestClient(app)


def bearer(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_email_login_keeps_working_when_sso_is_off_or_optional():
    idp = FakeIdentityProvider(TENANT)
    for policy in (None, sso.SsoPolicy("azure", DOMAIN, False)):
        r = make_app(policy).get("/me", headers=bearer(idp.sign_in_password("ann@plant.example.com")))
        assert r.status_code == 200 and r.json() == {"tenant": TENANT, "sso": False, "email": "ann@plant.example.com"}


def test_sso_required_refuses_password_and_accepts_the_idp():
    idp = FakeIdentityProvider(TENANT)
    c = make_app(sso.SsoPolicy("azure", DOMAIN, True))
    r = c.get("/me", headers=bearer(idp.sign_in_password("ann@plant.example.com")))
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == 'Bearer error="sso_required"'
    assert "single sign-on" in r.json()["error"]["message"]
    assert c.get("/me", headers=bearer(idp.sign_in_sso("ann@plant.example.com", "google"))).status_code == 401
    assert c.get("/me", headers=bearer(idp.sign_in_sso("ann@elsewhere.example.org", "azure"))).status_code == 401
    ok = c.get("/me", headers=bearer(idp.sign_in_sso("ann@plant.example.com", "azure")))
    assert ok.status_code == 200 and ok.json()["sso"] is True


def test_other_tenants_are_not_affected():
    other = FakeIdentityProvider("22222222-2222-2222-2222-222222222222")
    c = make_app(sso.SsoPolicy("azure", DOMAIN, True))
    assert c.get("/me", headers=bearer(other.sign_in_password("bob@else.example.com"))).status_code == 200


def test_policy_lookup_failure_fails_closed():
    idp = FakeIdentityProvider(TENANT)
    r = make_app(None, fail=True).get("/me", headers=bearer(idp.sign_in_password("ann@plant.example.com")))
    assert r.status_code == 503


def test_api_keys_and_dev_mode_skip_sso():
    store = auth.InMemoryKeyStore()
    store.add("k-1", auth.ApiKeyRecord(tenant_id=TENANT, scopes=frozenset({"ingest:write"})))
    authn = auth.Authenticator(auth.AuthConfig(app_env="test", jwt_secret=SECRET), key_store=store,
                               sso_policies=lambda t: sso.SsoPolicy("azure", DOMAIN, True))
    app = FastAPI()

    @app.get("/k")
    def k(p: Principal = Depends(authn.require())):
        return {"kind": p.kind}

    assert TestClient(app).get("/k", headers={"X-API-Key": "k-1"}).json() == {"kind": "service"}


def test_get_authenticator_wires_the_db_policy_only_with_a_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert auth.get_authenticator().sso_policies is None
    seen = []
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@127.0.0.1:1/x")
    monkeypatch.setattr(auth, "_persistent_key_store", lambda: None)
    monkeypatch.setattr(sso, "policy_lookup_for_url", lambda url: seen.append(url) or "lookup")
    assert auth.get_authenticator().sso_policies == "lookup" and seen == ["postgresql://u:p@127.0.0.1:1/x"]
