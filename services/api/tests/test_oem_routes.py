"""OEM portal routes (brief 100). Auth separation runs without a database (signed HS256 tokens); the flows run
on a real Postgres with RLS (STORE_TEST_DATABASE_URL, skipped otherwise). Synthetic data only."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
from api.core.errors import ErrorMiddleware, install_error_handlers
from api.routes import oem

REPO = Path(__file__).resolve().parents[3]
SECRET = "oem-test-secret-0123456789abcdef"
ADMIN_KEY = "oem-test-admin-key"
PLANT_SCOPES = ["plant:read", "plant:write"]
OEM_SCOPES = ["oem:read", "oem:write"]


def _b64(d: bytes) -> str:
    return base64.urlsafe_b64encode(d).decode().rstrip("=")


def token(sub: str, *, tenant: str | None = None, scopes=(), exp_in: int = 600) -> str:
    meta: dict = {"scopes": list(scopes)}
    if tenant:
        meta["tenant_id"] = tenant
    claims = {"sub": sub, "aud": "authenticated", "exp": int(time.time()) + exp_in, "app_metadata": meta}
    head = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64(json.dumps(claims).encode())
    sig = hmac.new(SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64(sig)}"


def bearer(t: str) -> dict:
    return {"Authorization": f"Bearer {t}"}


def make_app() -> TestClient:
    keys = InMemoryKeyStore()
    keys.add(ADMIN_KEY, ApiKeyRecord(tenant_id=str(uuid.uuid4()), scopes=frozenset({"admin"}), name="operator"))
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(oem.router)                          # until main.py registers it (integration note)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(
        AuthConfig(app_env="prod", jwt_secret=SECRET, jwt_audience="authenticated"), keys)
    return TestClient(app, raise_server_exceptions=False)


# ---- auth separation, no database --------------------------------------------------------------------------

def test_plant_users_get_403_on_every_oem_route():
    c = make_app()
    plant = bearer(token(str(uuid.uuid4()), tenant=str(uuid.uuid4()), scopes=PLANT_SCOPES))
    org = uuid.uuid4()
    for method, path in [("get", "/oem/me"), ("get", f"/oem/orgs/{org}/products"),
                         ("get", f"/oem/orgs/{org}/field-stats"), ("post", f"/oem/orgs/{org}/field-stats/refresh"),
                         ("get", f"/oem/publications/{uuid.uuid4()}")]:
        r = getattr(c, method)(path, headers=plant)
        assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN", path


def test_oem_users_cannot_reach_plant_routes():
    c = make_app()
    oem_user = bearer(token(str(uuid.uuid4()), scopes=OEM_SCOPES))          # no tenant claim
    for path in ["/oem-sharing", f"/lines/{uuid.uuid4()}/oem/publications", f"/lines/{uuid.uuid4()}/oem/bulletins"]:
        assert c.get(path, headers=oem_user).status_code == 401, path
    assert c.put(f"/oem-sharing/{uuid.uuid4()}", json={"mtbf": True}, headers=oem_user).status_code == 401


def test_read_scope_cannot_write_and_keys_are_refused():
    c = make_app()
    reader = bearer(token(str(uuid.uuid4()), scopes=["oem:read"]))
    org = uuid.uuid4()
    r = c.post(f"/oem/orgs/{org}/products", json={"model": "FX-200"}, headers=reader)
    assert r.status_code == 403
    assert c.get("/oem/me", headers={"X-API-Key": ADMIN_KEY}).status_code == 403   # a person, not a key
    assert c.get("/oem/me").status_code == 401
    assert c.get("/oem/me", headers=bearer(token("x", scopes=OEM_SCOPES, exp_in=-60))).status_code == 401
    forged = token(str(uuid.uuid4()), scopes=OEM_SCOPES)[:-4] + "AAAA"
    assert c.get("/oem/me", headers=bearer(forged)).status_code == 401


def test_only_an_admin_key_creates_oem_orgs():
    c = make_app()
    oem_user = bearer(token(str(uuid.uuid4()), scopes=OEM_SCOPES))
    assert c.post("/oem/orgs", json={"name": "Krones"}, headers=oem_user).status_code == 401  # no tenant: not a principal
    plant = bearer(token(str(uuid.uuid4()), tenant=str(uuid.uuid4()), scopes=PLANT_SCOPES))
    assert c.post("/oem/orgs", json={"name": "Krones"}, headers=plant).status_code == 403


def test_every_route_is_authenticated():
    for route in oem.router.routes:
        names = [d.call.__qualname__ for d in route.dependant.dependencies]
        assert any("dependency" in n or "require" in n for n in names), route.path


# ---- on a real database ------------------------------------------------------------------------------------

def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def open_engine():
    """Engine on STORE_TEST_DATABASE_URL with every migration applied once (skips the test when unset)."""
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.oem_org')").fetchone()[0] is None:
            has_pgcrypto = raw.execute("select 1 from pg_available_extensions where name = 'pgcrypto'").fetchone()
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0034_oem_portal.sql"]
            for f in files:
                sql = f.read_text(encoding="utf-8")
                if not has_pgcrypto:                 # local pgserver lacks it; gen_random_uuid() is core
                    sql = sql.replace('create extension if not exists "pgcrypto";', "")
                raw.execute(sql)
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    return eng


@pytest.fixture(scope="module")
def engine():
    eng = open_engine()
    yield eng
    eng.dispose()


@pytest.fixture
def client(engine, monkeypatch):
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr("api.routes.oem.get_engine", lambda: engine)
    return make_app()


def new_user(engine) -> str:
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
    return str(uid)


def new_plant(engine, oem_name: str, model: str, *, incidents=(), name="Plant"):
    """A tenant with one line and one machine of ``model``; incidents: (fault code, days ago, part, 6M category)."""
    uid = new_user(engine)
    now = datetime.now(timezone.utc)
    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
        pid = conn.execute(text("insert into plant (tenant_id, name) values (:t, :n) returning id"),
                           {"t": tid, "n": name}).scalar_one()
        lid = conn.execute(text("insert into line (tenant_id, plant_id, name) values (:t, :p, 'Line 1') returning id"),
                           {"t": tid, "p": pid}).scalar_one()
        mid = conn.execute(text("insert into machine (tenant_id, line_id, name, oem, model) "
                                "values (:t, :l, 'Filler 3', :o, :m) returning id"),
                           {"t": tid, "l": lid, "o": oem_name, "m": model}).scalar_one()
        for code, days, part, cat in incidents:
            iid = uuid.uuid4()
            ts = now - timedelta(days=days)
            conn.execute(text("insert into incident (id, tenant_id, machine_id, line_id, title, fault_code, started_at) "
                              "values (:i, :t, :m, :l, 'Stop', :c, :s)"),
                         {"i": iid, "t": tid, "m": mid, "l": lid, "c": code, "s": ts})
            if part:
                conn.execute(text("insert into incident_event (id, tenant_id, incident_id, ts, kind, data, backdate_reason) "
                                  "values (:e, :t, :i, :ts, 'part_used', cast(:d as jsonb), 'synthetic')"),
                             {"e": uuid.uuid4(), "t": tid, "i": iid, "ts": ts, "d": json.dumps({"catalog": part})})
            if cat:
                conn.execute(text("insert into problem_report (id, tenant_id, incident_id, machine_id, fault_code, kind, "
                                  "status, title, root_cause, root_cause_category, approved_at) values (:p, :t, :i, :m, "
                                  ":c, '3d', 'approved', 'RCA', 'Plant 7 operator Jim forgot the guard', :cat, :a)"),
                             {"p": uuid.uuid4(), "t": tid, "i": iid, "m": mid, "c": code, "cat": cat, "a": ts})
    plant_hdr = bearer(token(uid, tenant=str(tid), scopes=PLANT_SCOPES))
    return {"tenant": str(tid), "user": uid, "line": str(lid), "machine": str(mid), "h": plant_hdr}


def onboard_oem(client, engine, name: str):
    r = client.post("/oem/orgs", json={"name": name}, headers={"X-API-Key": ADMIN_KEY})
    assert r.status_code == 201, r.text
    code = r.json()["invite_code"]
    assert r.json()["org"]["status"] == "invited" and r.json()["signup_path"] == "/oem/join"
    uid = new_user(engine)
    h = bearer(token(uid, scopes=OEM_SCOPES))
    r = client.post("/oem/invites/redeem", json={"code": code}, headers=h)
    assert r.status_code == 200 and r.json()["role"] == "owner", r.text
    assert client.post("/oem/invites/redeem", json={"code": code}, headers=h).status_code == 404   # one time
    org_id = r.json()["org"]["id"]
    return org_id, uid, h


def test_publish_flow_reaches_plant_lines(client, engine):
    name = f"Krones Route {uuid.uuid4().hex[:6]}"
    org_id, _uid, h = onboard_oem(client, engine, name)
    me = client.get("/oem/me", headers=h).json()
    assert me["can_write"] and [o["org"]["id"] for o in me["orgs"]] == [org_id]
    prod = client.post(f"/oem/orgs/{org_id}/products", json={"model": "FX-200", "family": "Fillers"}, headers=h)
    assert prod.status_code == 201
    pid = prod.json()["id"]
    plant = new_plant(engine, name, "FX-200")
    other = new_plant(engine, "Someone Else", "FX-200")

    fc = client.post(f"/oem/orgs/{org_id}/publications", headers=h, json={
        "product_id": pid, "kind": "fault_code_set", "title": "FX-200 fault codes",
        "body": {"codes": [{"code": "E-101", "meaning": "Infeed jam", "causes": ["Bottle down"], "remedy": "Clear"}]}})
    assert fc.status_code == 201 and fc.json()["status"] == "draft"
    fc_id = fc.json()["id"]
    lines = client.get(f"/lines/{plant['line']}/oem/publications", headers=plant["h"])
    assert lines.status_code == 200 and lines.json()["items"] == []                    # draft: not yet
    r = client.post(f"/oem/publications/{fc_id}/publish", headers=h)
    assert r.status_code == 200 and r.json()["reach"] is None
    assert client.post(f"/oem/publications/{fc_id}/publish", headers=h).status_code == 409

    items = client.get(f"/lines/{plant['line']}/oem/publications", headers=plant["h"]).json()["items"]
    assert len(items) == 1 and items[0]["publication"]["source_label"] == f"Published by {name}"
    assert items[0]["machines"] == [{"id": plant["machine"], "name": "Filler 3"}]
    assert client.get(f"/lines/{other['line']}/oem/publications", headers=other["h"]).json()["items"] == []
    codes = client.get(f"/lines/{plant['line']}/oem/fault-codes", params={"machine_id": plant["machine"], "code": "e101"},
                       headers=plant["h"])
    assert codes.status_code == 200
    (c0,) = codes.json()["items"]
    assert c0["origin"] == "oem" and c0["rank"] == 0 and c0["remedy"] == "Clear"
    wrong_line = client.get(f"/lines/{other['line']}/oem/fault-codes", params={"machine_id": plant["machine"]},
                            headers=other["h"])
    assert wrong_line.status_code == 404                                            # another tenant's machine

    v2 = client.post(f"/oem/publications/{fc_id}/versions", headers=h, json={
        "body": {"codes": [{"code": "E-101", "meaning": "Infeed jam", "remedy": "Clear the star wheel"}]},
        "notes": "clearer remedy"})
    assert v2.status_code == 201 and v2.json()["current_version"] == 2 and len(v2.json()["versions"]) == 2
    c0 = client.get(f"/lines/{plant['line']}/oem/fault-codes", params={"machine_id": plant["machine"]},
                    headers=plant["h"]).json()["items"][0]
    assert c0["remedy"] == "Clear the star wheel" and c0["version"] == 2

    sb = client.post(f"/oem/orgs/{org_id}/publications", headers=h, json={
        "product_id": pid, "kind": "service_bulletin", "title": "SB-7 seal kit", "severity": "urgent",
        "body": {"summary": "Seal kit lot 42 may leak", "action": "Replace the seal kit"}})
    assert sb.status_code == 201
    pub = client.post(f"/oem/publications/{sb.json()['id']}/publish", headers=h).json()
    assert pub["reach"] == {"k": 3, "plants": None, "fewer_than_k": True}             # 1 plant: never the number
    bl = client.get(f"/lines/{plant['line']}/oem/bulletins", headers=plant["h"]).json()["items"]
    assert [b["publication"]["title"] for b in bl] == ["SB-7 seal kit"]
    assert bl[0]["publication"]["severity"] == "urgent"
    listed = client.get(f"/oem/orgs/{org_id}/publications", params={"kind": "service_bulletin"}, headers=h).json()
    assert [p["title"] for p in listed["items"]] == ["SB-7 seal kit"]

    assert client.post(f"/oem/publications/{fc_id}/withdraw", headers=h).status_code == 200
    kinds = [i["publication"]["kind"] for i in client.get(f"/lines/{plant['line']}/oem/publications",
                                                          headers=plant["h"]).json()["items"]]
    assert kinds == ["service_bulletin"]


def test_field_stats_only_aggregate_three_plants_and_respect_revocation(client, engine):
    name = f"Stats OEM {uuid.uuid4().hex[:6]}"
    org_id, _uid, h = onboard_oem(client, engine, name)
    pid = client.post(f"/oem/orgs/{org_id}/products", json={"model": "FX-200"}, headers=h).json()["id"]
    hist = [("E-101", 40, "1756-IF8", "machine"), ("E-101", 10, "1756-IF8", None), ("E-55", 5, None, None)]
    plants = [new_plant(engine, name, "FX-200", incidents=hist, name=f"Secret Plant {i}") for i in range(3)]
    plants.append(new_plant(engine, name, "FX-200", incidents=[("E-999", 3, None, None)], name="Unshared plant"))

    shares = client.get("/oem-sharing", headers=plants[0]["h"]).json()["items"]
    mine = [s for s in shares if s["oem_org_id"] == org_id]
    assert mine and mine[0]["opted_in"] is False and "people" in mine[0]["never_shared"]
    for p in plants[:2]:
        r = client.put(f"/oem-sharing/{org_id}", headers=p["h"],
                       json={"fault_counts": True, "part_failures": True, "mtbf": True, "fixes": True})
        assert r.status_code == 200 and r.json()["opted_in"]

    out = client.post(f"/oem/orgs/{org_id}/field-stats/refresh", headers=h, json={"window_days": 365}).json()
    assert out["written"] == 0 and out["enough_plants"] is False                  # 2 plants: nothing at all
    assert client.get(f"/oem/orgs/{org_id}/field-stats", headers=h).json()["items"] == []

    client.put(f"/oem-sharing/{org_id}", headers=plants[2]["h"],
               json={"fault_counts": True, "part_failures": True, "mtbf": True, "fixes": True})
    out = client.post(f"/oem/orgs/{org_id}/field-stats/refresh", headers=h).json()
    assert out["enough_plants"] and out["written"] >= 4
    stats = client.get(f"/oem/orgs/{org_id}/field-stats", params={"product_id": pid}, headers=h)
    body = stats.json()
    assert body["k"] == 3 and "k-anonymity" in body["source"]
    got = {(s["kind"], s["key"], s["category"]): s for s in body["items"]}
    assert got[("fault_code", "E101", None)]["event_count"] == 6 and got[("fault_code", "E101", None)]["plant_count"] == 3
    assert got[("fault_code", "E55", None)]["plant_count"] == 3
    assert ("fault_code", "E999", None) not in got                                  # the unshared plant's code
    assert got[("part_interval", "1756-IF8", None)]["value"] == 30.0
    assert got[("mtbf", "", None)]["plant_count"] == 3
    assert got[("common_fix", "E101", "machine")]["event_count"] == 3
    blob = stats.text
    for secret in ("Secret Plant", "Jim", "guard", "Filler 3", "Line 1", *[p["tenant"] for p in plants]):
        assert secret not in blob

    r = client.delete(f"/oem-sharing/{org_id}", headers=plants[1]["h"])
    assert r.status_code == 200 and r.json()["opted_in"] is False and r.json()["revoked_at"]
    client.post(f"/oem/orgs/{org_id}/field-stats/refresh", headers=h)
    assert client.get(f"/oem/orgs/{org_id}/field-stats", headers=h).json()["items"] == []   # back to 2 plants


def test_oem_cannot_read_another_oems_org(client, engine):
    a_org, _a, a_h = onboard_oem(client, engine, f"OEM A {uuid.uuid4().hex[:6]}")
    b_org, _b, b_h = onboard_oem(client, engine, f"OEM B {uuid.uuid4().hex[:6]}")
    client.post(f"/oem/orgs/{a_org}/products", json={"model": "FX-200"}, headers=a_h)
    for path in (f"/oem/orgs/{a_org}/products", f"/oem/orgs/{a_org}/field-stats", f"/oem/orgs/{a_org}/publications"):
        assert client.get(path, headers=b_h).status_code == 404, path
    assert client.post(f"/oem/orgs/{a_org}/field-stats/refresh", headers=b_h).status_code == 404


def test_plant_account_cannot_redeem_an_oem_invite(client, engine):
    code = client.post("/oem/orgs", json={"name": f"Join OEM {uuid.uuid4().hex[:6]}"},
                       headers={"X-API-Key": ADMIN_KEY}).json()["invite_code"]
    plant = new_plant(engine, "X", "Y")
    h = bearer(token(plant["user"], scopes=OEM_SCOPES))
    r = client.post("/oem/invites/redeem", json={"code": code}, headers=h)
    assert r.status_code == 403 and r.json()["error"]["code"] == "STORE_FORBIDDEN"


def test_owner_invites_a_viewer_who_cannot_publish(client, engine):
    org_id, _uid, h = onboard_oem(client, engine, f"Team OEM {uuid.uuid4().hex[:6]}")
    inv = client.post(f"/oem/orgs/{org_id}/invites", json={"role": "viewer", "label": "QA lead"}, headers=h)
    assert inv.status_code == 201 and inv.json()["code"].startswith("oem_")
    listed = client.get(f"/oem/orgs/{org_id}/invites", headers=h).json()["items"]
    assert inv.json()["code"] not in json.dumps(listed)
    vh = bearer(token(new_user(engine), scopes=OEM_SCOPES))
    assert client.post("/oem/invites/redeem", json={"code": inv.json()["code"]}, headers=vh).json()["role"] == "viewer"
    r = client.post(f"/oem/orgs/{org_id}/products", json={"model": "FX-9"}, headers=vh)
    assert r.status_code == 403 and r.json()["error"]["code"] == "STORE_FORBIDDEN"
