"""Coverage for api.routes.oem (brief 267): every OEM-side and plant-side route over a faked store.oem, with real signed
tokens for the auth split. No database. Cross-tenant: another OEM's org is 404, a plant's sharing is per tenant."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N
from unittest.mock import MagicMock

import pytest
import store
from fastapi import FastAPI
from fastapi.testclient import TestClient
from rules import anonymise
from store import oem as store_oem

from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
from api.core.errors import ErrorMiddleware, install_error_handlers
from api.routes import oem

SECRET = "oem-cov-secret-0123456789abcdef"
ADMIN_KEY = "oem-cov-admin-key"
NOW = datetime(2026, 12, 8, tzinfo=timezone.utc)
ORG, PUB, PROD, LINE, MACH = (uuid.uuid4() for _ in range(5))
OEM_USER, PLANT_USER, PLANT_TENANT = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())


def _b64(d: bytes) -> str:
    return base64.urlsafe_b64encode(d).decode().rstrip("=")


def token(sub, *, tenant=None, scopes=(), exp_in=600, meta=None):
    m = {"scopes": list(scopes)} if meta is None else meta
    if tenant:
        m = {**m, "tenant_id": tenant}
    claims = {"sub": sub, "aud": "authenticated", "exp": int(time.time()) + exp_in, "app_metadata": m}
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64(json.dumps(claims).encode())
    sig = hmac.new(SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64(sig)}"


def bearer(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global READER, WRITER, PLANT
    READER = bearer(token(OEM_USER, scopes=["oem:read"]))
    WRITER = bearer(token(OEM_USER, scopes=["oem:read", "oem:write"]))
    PLANT = bearer(token(PLANT_USER, tenant=PLANT_TENANT, scopes=["plant:read", "plant:write"]))


def org_row(**kw):
    return N(**{"id": ORG, "name": "Krones", "status": "active", "created_at": NOW, "activated_at": NOW, **kw})


def pub_row(**kw):
    d = dict(id=PUB, oem_org_id=ORG, oem_name="Krones", product_id=PROD, model="FX-200", kind="manual", title="Manual",
             status="published", severity=None, current_version=1, published_at=NOW, created_at=NOW, updated_at=NOW,
             body={"url": "https://x"}, versions=[N(version=1, body={"a": 1}, notes="n", created_at=NOW)])
    d.update(kw)
    return N(**d)


@pytest.fixture
def env(monkeypatch):
    keys = InMemoryKeyStore()
    keys.add(ADMIN_KEY, ApiKeyRecord(tenant_id=str(uuid.uuid4()), scopes=frozenset({"admin"}), name="operator"))
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(oem.router)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(
        AuthConfig(app_env="prod", jwt_secret=SECRET, jwt_audience="authenticated"), keys)
    fakes = {}
    for name in ("create_org", "redeem_invite", "my_orgs", "list_invites", "create_member_invite", "list_products", "create_product",
                 "list_publications", "create_publication", "get_publication", "add_version", "publish", "withdraw",
                 "bulletin_reach", "list_field_stats", "field_contributions", "replace_field_stats", "require_writer",
                 "list_shares", "set_share", "revoke_share", "line_publications", "machine_fault_codes"):
        fakes[name] = MagicMock(name=name)
        monkeypatch.setattr(store_oem, name, fakes[name])
    opened = []

    @contextmanager
    def oem_session(engine, user_id):
        opened.append(("oem", user_id))
        yield N(user_id=user_id)

    @contextmanager
    def ssession(engine):
        opened.append(("svc", None))
        yield N()

    @contextmanager
    def tsession(engine, tenant_id, user_id):
        opened.append(("tenant", tenant_id))
        yield N(tenant_id=tenant_id, user_id=user_id)

    monkeypatch.setattr(store_oem, "oem_session", oem_session)
    monkeypatch.setattr(store, "service_session", ssession)
    monkeypatch.setattr(store, "tenant_session", tsession)
    monkeypatch.setattr("api.db.get_engine", lambda: object())
    monkeypatch.setattr(oem, "get_engine", lambda: object())
    return N(c=TestClient(app, raise_server_exceptions=False), f=fakes, opened=opened, mp=monkeypatch)


# ---- who is calling -----------------------------------------------------------------------------------

def test_token_without_a_user_id_or_with_odd_metadata_is_refused_or_scoped(env):
    c = env.c
    env.f["my_orgs"].return_value = []
    assert c.get("/oem/me", headers=bearer(token("not-a-uuid", scopes=["oem:read"]))).status_code == 403
    no_meta = bearer(token(OEM_USER, meta={"scopes": "oem:read"}))          # scopes not a list: none
    assert c.get("/oem/me", headers=no_meta).status_code == 403
    assert c.get("/oem/me", headers=bearer(token(OEM_USER, meta={"scopes": ["oem:read", 5]}))).status_code == 200
    odd_meta = {"sub": OEM_USER, "aud": "authenticated", "exp": int(time.time()) + 60, "app_metadata": "nope"}
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64(json.dumps(odd_meta).encode())
    sig = _b64(hmac.new(SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    assert c.get("/oem/me", headers=bearer(f"{head}.{body}.{sig}")).status_code == 403
    assert c.get("/oem/me", headers={"Authorization": "Basic abc"}).status_code == 401
    assert c.get("/oem/me", headers={"Authorization": "Bearer "}).status_code == 401


def test_verified_claims_need_a_secret_or_jwks():
    authn = Authenticator(AuthConfig(app_env="prod"), InMemoryKeyStore())
    req = N(headers={"authorization": f"Bearer {token(OEM_USER)}"})
    assert oem._verified_claims_without_tenant(authn, req) is None
    assert oem._uuid(None) is None and oem._uuid("zzz") is None and oem._uuid(OEM_USER) == OEM_USER


def test_a_key_is_refused_even_with_admin(env):
    assert env.c.get("/oem/me", headers={"X-API-Key": ADMIN_KEY}).status_code == 403


# ---- operator + signup --------------------------------------------------------------------------------

def test_operator_creates_org_and_user_redeems_invite(env):
    env.f["create_org"].return_value = (org_row(status="invited", activated_at=None), "CODE-123456")
    r = env.c.post("/oem/orgs", json={"name": "Krones", "invite_days": 7}, headers={"X-API-Key": ADMIN_KEY})
    assert r.status_code == 201 and r.json()["invite_code"] == "CODE-123456" and r.json()["signup_path"] == "/oem/join"
    assert env.f["create_org"].call_args.kwargs == {"invite_days": 7}
    assert env.c.post("/oem/orgs", json={"name": "K"}, headers={"X-API-Key": ADMIN_KEY}).status_code == 422
    assert env.c.post("/oem/orgs", json={"name": "Krones", "extra": 1}, headers={"X-API-Key": ADMIN_KEY}).status_code == 422
    assert env.c.post("/oem/orgs", json={"name": "Krones", "invite_days": 91}, headers={"X-API-Key": ADMIN_KEY}).status_code == 422
    env.f["redeem_invite"].return_value = N(org=org_row(), role="owner")
    ok = env.c.post("/oem/invites/redeem", json={"code": "CODE-123456"}, headers=bearer(token(OEM_USER)))      # any user, no scope
    assert ok.status_code == 200 and ok.json()["role"] == "owner"
    assert env.f["redeem_invite"].call_args.args[2] == uuid.UUID(OEM_USER)
    assert env.c.post("/oem/invites/redeem", json={"code": "short"}, headers=bearer(token(OEM_USER))).status_code == 422
    env.f["redeem_invite"].side_effect = store.StoreNotFound("invite")
    assert env.c.post("/oem/invites/redeem", json={"code": "WRONG-CODE-1"}, headers=bearer(token(OEM_USER))).status_code == 404


def test_me_and_invites(env):
    env.f["my_orgs"].return_value = [N(org=org_row(), role="publisher")]
    me = env.c.get("/oem/me", headers=READER).json()
    assert me["can_write"] is False and me["orgs"][0]["org"]["name"] == "Krones"
    assert env.c.get("/oem/me", headers=WRITER).json()["can_write"] is True
    inv = N(id=uuid.uuid4(), role="viewer", label="Ana", expires_at=NOW, created_at=NOW, used_at=NOW)
    env.f["list_invites"].return_value = [inv, N(**{**inv.__dict__, "used_at": None})]
    assert [i["used"] for i in env.c.get(f"/oem/orgs/{ORG}/invites", headers=READER).json()["items"]] == [True, False]
    env.f["create_member_invite"].return_value = (inv, "MEMBER-CODE")
    made = env.c.post(f"/oem/orgs/{ORG}/invites", json={"role": "viewer", "label": "Ana", "days": 3}, headers=WRITER)
    assert made.status_code == 201 and made.json()["code"] == "MEMBER-CODE"
    assert env.f["create_member_invite"].call_args.args[3] == "viewer"
    assert env.c.post(f"/oem/orgs/{ORG}/invites", json={"role": "boss"}, headers=WRITER).status_code == 422
    assert env.c.post(f"/oem/orgs/{ORG}/invites", json={}, headers=READER).status_code == 403
    env.f["list_invites"].side_effect = store.StoreNotFound("org")                  # another OEM's org
    assert env.c.get(f"/oem/orgs/{uuid.uuid4()}/invites", headers=READER).status_code == 404


# ---- products and publications ------------------------------------------------------------------------

def test_products(env):
    p = N(id=PROD, model="FX-200", family="FX", category="filler", created_at=NOW)
    env.f["list_products"].return_value = [p]
    env.f["create_product"].return_value = p
    assert env.c.get(f"/oem/orgs/{ORG}/products", headers=READER).json()["items"][0]["model"] == "FX-200"
    made = env.c.post(f"/oem/orgs/{ORG}/products", json={"model": "FX-200", "family": "FX", "category": "filler"}, headers=WRITER)
    assert made.status_code == 201 and env.f["create_product"].call_args.kwargs == {"family": "FX", "category": "filler"}
    assert env.c.post(f"/oem/orgs/{ORG}/products", json={"model": ""}, headers=WRITER).status_code == 422
    assert env.c.post(f"/oem/orgs/{ORG}/products", json={"model": "x", "colour": "red"}, headers=WRITER).status_code == 422
    env.f["create_product"].side_effect = store.StoreNotFound("org")
    assert env.c.post(f"/oem/orgs/{uuid.uuid4()}/products", json={"model": "x"}, headers=WRITER).status_code == 404


def test_publications_lifecycle(env):
    env.f["list_publications"].return_value = N(items=[pub_row()], next_cursor="c2")
    page = env.c.get(f"/oem/orgs/{ORG}/publications", params={"kind": "manual", "product_id": str(PROD), "limit": 5}, headers=READER).json()
    assert page["next_cursor"] == "c2" and page["items"][0]["versions"] == [] and page["items"][0]["source_label"] == "Published by Krones"
    assert env.f["list_publications"].call_args.kwargs["kind"] == "manual"
    assert env.c.get(f"/oem/orgs/{ORG}/publications", params={"kind": "poster"}, headers=READER).status_code == 422
    assert env.c.get(f"/oem/orgs/{ORG}/publications", params={"limit": 0}, headers=READER).status_code == 422
    env.f["create_publication"].return_value = pub_row(status="draft")
    body = {"product_id": str(PROD), "kind": "service_bulletin", "title": "Bearing", "body": {"summary": "x"},
            "severity": "urgent", "notes": "n"}
    made = env.c.post(f"/oem/orgs/{ORG}/publications", json=body, headers=WRITER)
    assert made.status_code == 201 and made.json()["versions"][0]["version"] == 1
    assert env.c.post(f"/oem/orgs/{ORG}/publications", json={**body, "severity": "bad"}, headers=WRITER).status_code == 422
    env.f["get_publication"].return_value = pub_row()
    assert env.c.get(f"/oem/publications/{PUB}", headers=READER).json()["title"] == "Manual"
    env.f["add_version"].return_value = pub_row(current_version=2)
    v = env.c.post(f"/oem/publications/{PUB}/versions", json={"body": {"a": 2}, "notes": "fix", "title": "T2"}, headers=WRITER)
    assert v.status_code == 201 and v.json()["current_version"] == 2
    assert env.f["add_version"].call_args.kwargs == {"notes": "fix", "title": "T2"}
    env.f["withdraw"].return_value = pub_row(status="withdrawn")
    assert env.c.post(f"/oem/publications/{PUB}/withdraw", headers=WRITER).json()["status"] == "withdrawn"
    env.f["get_publication"].side_effect = store.StoreNotFound("publication")        # another OEM's publication
    assert env.c.get(f"/oem/publications/{uuid.uuid4()}", headers=READER).status_code == 404
    assert env.c.post(f"/oem/publications/{PUB}/withdraw", headers=READER).status_code == 403


def test_publish_reports_reach_only_from_three_plants(env):
    env.f["publish"].return_value = pub_row(kind="service_bulletin")
    env.f["bulletin_reach"].return_value = 2
    low = env.c.post(f"/oem/publications/{PUB}/publish", headers=WRITER).json()
    assert low["reach"] == {"k": anonymise.K_MIN_PLANTS, "plants": None, "fewer_than_k": True}
    env.f["bulletin_reach"].return_value = 5
    assert env.c.post(f"/oem/publications/{PUB}/publish", headers=WRITER).json()["reach"]["plants"] == 5
    env.f["publish"].return_value = pub_row(kind="manual")
    assert env.c.post(f"/oem/publications/{PUB}/publish", headers=WRITER).json()["reach"] is None
    env.f["publish"].side_effect = store.StoreInvalidTransition("already published")
    assert env.c.post(f"/oem/publications/{PUB}/publish", headers=WRITER).status_code in (409, 422)


# ---- field stats --------------------------------------------------------------------------------------

def test_field_stats_read(env):
    row = N(product_id=PROD, model="FX-200", kind="mtbf", key="all", category=None, plant_count=4, event_count=9, value=120.5,
            window_days=365, computed_at=NOW)
    env.f["list_field_stats"].return_value = [row]
    got = env.c.get(f"/oem/orgs/{ORG}/field-stats", params={"product_id": str(PROD), "kind": "mtbf"}, headers=READER).json()
    assert got["k"] == 3 and got["computed_at"] and got["items"][0]["plant_count"] == 4
    env.f["list_field_stats"].return_value = []
    assert env.c.get(f"/oem/orgs/{ORG}/field-stats", headers=READER).json()["computed_at"] is None
    assert env.c.get(f"/oem/orgs/{ORG}/field-stats", params={"kind": "gossip"}, headers=READER).status_code == 422


def _contribution(plant, **kw):
    d = dict(plant_key=plant, model="FX-200", product_id=PROD, fault_counts={"F1": 4}, part_intervals_days={"B1": [100.0, 120.0]},
             failures=2, operating_days=400.0, fix_categories={"F1": {"machine": 2}})
    d.update(kw)
    return N(**d)


def test_refresh_aggregates_only_with_enough_plants_and_checks_writer(env):
    env.f["field_contributions"].return_value = [_contribution(p) for p in "abcd"]
    env.f["replace_field_stats"].side_effect = lambda s, org, stats, window_days, product_ids: len(stats)
    got = env.c.post(f"/oem/orgs/{ORG}/field-stats/refresh", json={"window_days": 90}, headers=WRITER).json()
    assert got["enough_plants"] is True and got["written"] > 0 and got["window_days"] == 90 and got["k"] == 3
    assert env.f["replace_field_stats"].call_args.kwargs["product_ids"] == {"FX-200": PROD}
    env.f["field_contributions"].return_value = [_contribution("a"), _contribution("b")]
    few = env.c.post(f"/oem/orgs/{ORG}/field-stats/refresh", headers=WRITER).json()           # no body: default window
    assert few["enough_plants"] is False and few["written"] == 0 and few["window_days"] == 365
    assert few["suppressed"] >= 0
    assert env.c.post(f"/oem/orgs/{ORG}/field-stats/refresh", json={"window_days": 5}, headers=WRITER).status_code == 422
    env.f["require_writer"].side_effect = store.StoreNotFound("org")
    assert env.c.post(f"/oem/orgs/{uuid.uuid4()}/field-stats/refresh", headers=WRITER).status_code == 404


# ---- plant side ---------------------------------------------------------------------------------------

def _share(**kw):
    d = dict(oem_org_id=ORG, oem_name="Krones", opted_in=True, fault_counts=True, part_failures=False, mtbf=True, fixes=False,
             opted_in_at=NOW, revoked_at=None, updated_at=NOW)
    d.update(kw)
    return N(**d)


def test_plant_sharing_list_set_revoke_and_what_is_never_shared(env):
    env.f["list_shares"].return_value = [_share()]
    got = env.c.get("/oem-sharing", headers=PLANT).json()
    assert got["items"][0]["opted_in"] and "people" in got["items"][0]["never_shared"]
    assert env.opened[-1] == ("tenant", PLANT_TENANT)
    env.f["set_share"].return_value = _share(fixes=True)
    ok = env.c.put(f"/oem-sharing/{ORG}", json={"fault_counts": True, "mtbf": True, "fixes": True}, headers=PLANT)
    assert ok.status_code == 200 and env.f["set_share"].call_args.kwargs == {
        "fault_counts": True, "part_failures": False, "mtbf": True, "fixes": True}
    assert env.c.put(f"/oem-sharing/{ORG}", json={"salary": True}, headers=PLANT).status_code == 422
    env.f["revoke_share"].return_value = _share(opted_in=False, revoked_at=NOW)
    assert env.c.delete(f"/oem-sharing/{ORG}", headers=PLANT).json()["opted_in"] is False
    env.f["set_share"].side_effect = store.StoreNotFound("oem org")
    assert env.c.put(f"/oem-sharing/{uuid.uuid4()}", json={}, headers=PLANT).status_code == 404
    env.f["revoke_share"].side_effect = store.StoreNotFound("oem org")
    assert env.c.delete(f"/oem-sharing/{uuid.uuid4()}", headers=PLANT).status_code == 404
    read_only = bearer(token(PLANT_USER, tenant=PLANT_TENANT, scopes=["plant:read"]))
    assert env.c.put(f"/oem-sharing/{ORG}", json={}, headers=read_only).status_code == 403
    assert env.c.delete(f"/oem-sharing/{ORG}", headers=read_only).status_code == 403
    assert env.c.get("/oem-sharing", headers=read_only).status_code == 200


def test_line_publications_bulletins_and_fault_codes(env):
    lp = N(publication=pub_row(kind="service_bulletin"), machines=[N(id=MACH, name="Filler 1")])
    env.f["line_publications"].return_value = [lp]
    got = env.c.get(f"/lines/{LINE}/oem/publications", params={"kind": "manual"}, headers=PLANT).json()
    assert got["line_id"] == str(LINE) and got["items"][0]["machines"] == [{"id": str(MACH), "name": "Filler 1"}]
    assert got["items"][0]["publication"]["versions"] == []
    assert env.f["line_publications"].call_args.kwargs == {"kind": "manual"}
    env.c.get(f"/lines/{LINE}/oem/bulletins", headers=PLANT)
    assert env.f["line_publications"].call_args.kwargs == {"kind": "service_bulletin"}
    fc = N(code="F-12", code_key="f12", meaning="Overheat", causes=["fan", "dust"], remedy="Clean", rank=1, oem_name="Krones",
           model="FX-200", publication_id=PUB, publication_title="Codes", version=2)
    env.f["machine_fault_codes"].return_value = [fc]
    codes = env.c.get(f"/lines/{LINE}/oem/fault-codes", params={"machine_id": str(MACH), "code": "F-12"}, headers=PLANT).json()
    assert codes["items"][0]["origin"] == "oem" and codes["items"][0]["source_label"] == "Published by Krones"
    assert env.f["machine_fault_codes"].call_args.kwargs == {"code": "F-12", "line_id": LINE}
    assert env.c.get(f"/lines/{LINE}/oem/fault-codes", headers=PLANT).status_code == 422          # machine_id required
    assert env.c.get(f"/lines/{LINE}/oem/fault-codes", params={"machine_id": str(MACH), "code": "x" * 41}, headers=PLANT).status_code == 422
    env.f["machine_fault_codes"].side_effect = store.StoreNotFound("machine")                      # another company's machine
    assert env.c.get(f"/lines/{LINE}/oem/fault-codes", params={"machine_id": str(MACH)}, headers=PLANT).status_code == 404


def test_jwks_verified_tokens_without_a_tenant_are_accepted(monkeypatch):
    from api.core import auth as core_auth

    cfg = AuthConfig(app_env="prod", jwks_url="https://idp.example/jwks", jwt_audience="authenticated")
    authn = Authenticator(cfg, InMemoryKeyStore())
    req = N(headers={"authorization": "Bearer abc.def.ghi"})
    claims = {"sub": OEM_USER, "aud": "authenticated", "exp": int(time.time()) + 60, "app_metadata": {"scopes": ["oem:read"]}}
    monkeypatch.setattr(core_auth, "_decode_jwks", lambda t, url, aud, iss: claims)
    assert oem._verified_claims_without_tenant(authn, req)["sub"] == OEM_USER

    def bad(*a):
        raise core_auth._Invalid("bad")

    monkeypatch.setattr(core_auth, "_decode_jwks", bad)
    assert oem._verified_claims_without_tenant(authn, req) is None


def test_a_non_401_from_the_authenticator_is_passed_on(env):
    from fastapi import HTTPException

    class Broken(Authenticator):
        def authenticate(self, request):
            raise HTTPException(503, "auth service down")

    env.c.app.dependency_overrides[get_authenticator] = lambda: Broken(AuthConfig(app_env="prod", jwt_secret=SECRET), InMemoryKeyStore())
    assert env.c.get("/oem/me", headers=READER).status_code == 503
