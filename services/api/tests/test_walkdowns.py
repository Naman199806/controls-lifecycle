"""Walkdown routes over an in-memory store stand-in (the real store is covered by
packages/store/tests/test_walkdowns_db.py). The router is mounted on a local app here;
registration in api.main is an integration note for the lead."""
from __future__ import annotations

import uuid

import pytest

import store
import store.walkdowns as real
from api.routes import machines as machines_routes
from api.routes import plants as plants_routes
from api.routes import walkdowns as walkdown_routes
from v3_harness import TENANT_B, USER_B, install_fake_store, make_client, principal
from walkdown_fake import install_fake_walkdowns

NOW = "2026-12-07T09:30:00Z"


@pytest.fixture
def api(monkeypatch):
    db = install_fake_store(monkeypatch)
    install_fake_walkdowns(monkeypatch, db)
    client, who = make_client(plants_routes.router, machines_routes.router, walkdown_routes.router)
    return client, who, db


def machine(client, db):
    pid = client.post("/plants", json={"name": "Plant"}).json()["id"]
    lid = client.post(f"/plants/{pid}/lines", json={"name": "Line"}).json()["id"]
    mid = client.post(f"/lines/{lid}/machines", json={"name": "Servo press"}).json()["id"]
    from parser import Device
    from v3_harness import FakeSession
    s = FakeSession(tenant_id=principal().tenant_id, user_id=principal().user_id)
    devs = store.devices.upsert_from_ingest(s, mid, None, [
        Device(name="PLC", catalog_number="1756-L83E", series="B", raw_catalog_number="1756-L83E/B",
               vendor="Rockwell Automation", firmware=None, parent=None, slot=0, address=None, keying=None),
    ])
    return mid, str(devs[0].id)


def obs(kind, **kw):
    return {"id": str(uuid.uuid4()), "kind": kind, "observed_at": NOW, **kw}


def test_full_walkdown(api):
    client, _, db = api
    mid, did = machine(client, db)
    r = client.post(f"/machines/{mid}/walkdowns", json={})
    assert r.status_code == 201, r.text
    w = r.json()
    assert w["status"] == "open" and w["machine_id"] == mid and w["observation_count"] == 0
    batch = [obs("confirm", device_id=did),
             obs("wrong_part", device_id=did, seen_catalog_number="1756-l83e/c"),
             obs("add_device", seen_catalog_number="25B-D010N104", device_name="Drive 3", cabinet="MCC-1"),
             obs("nameplate", device_id=did, seen_catalog_number="1756-L83E", origin="nameplate_ai",
                 confidence=0.8)]
    r = client.post(f"/walkdowns/{w['id']}/observations", json={"observations": batch})
    assert r.status_code == 200, r.text
    assert sorted(r.json()["accepted"]) == sorted(o["id"] for o in batch) and r.json()["duplicates"] == []
    items = client.get(f"/walkdowns/{w['id']}/observations").json()["items"]
    wrong = next(x for x in items if x["kind"] == "wrong_part")
    assert wrong["seen_catalog_base"] == "1756-L83E" and wrong["seen_series"] == "C"
    assert wrong["observed_by"] == principal().user_id and wrong["walkdown_id"] == w["id"]
    seen = client.get(f"/devices/{did}/observations").json()["items"]
    assert {x["kind"] for x in seen} == {"confirm", "wrong_part", "nameplate"}
    r = client.post(f"/walkdowns/{w['id']}/finish")
    assert r.status_code == 200 and r.json()["status"] == "finished" and r.json()["finished_at"]
    listed = client.get("/walkdowns", params={"machine_id": mid}).json()
    assert [x["id"] for x in listed["items"]] == [w["id"]] and listed["items"][0]["observation_count"] == 4
    assert client.get(f"/walkdowns/{w['id']}").json()["status"] == "finished"


def test_retry_is_idempotent(api):
    client, _, db = api
    mid, did = machine(client, db)
    wid = str(uuid.uuid4())
    a = client.post(f"/machines/{mid}/walkdowns", json={"id": wid}).json()
    b = client.post(f"/machines/{mid}/walkdowns", json={"id": wid}).json()
    assert a["id"] == b["id"] == wid
    one = obs("confirm", device_id=did)
    client.post(f"/walkdowns/{wid}/observations", json={"observations": [one]})
    r = client.post(f"/walkdowns/{wid}/observations", json={"observations": [one]})
    assert r.json() == {"accepted": [], "duplicates": [one["id"]]}
    assert len(client.get(f"/walkdowns/{wid}/observations").json()["items"]) == 1


def test_finished_walkdown_409_for_new_observations(api):
    client, _, db = api
    mid, did = machine(client, db)
    wid = client.post(f"/machines/{mid}/walkdowns", json={}).json()["id"]
    client.post(f"/walkdowns/{wid}/finish")
    r = client.post(f"/walkdowns/{wid}/observations", json={"observations": [obs("missing", device_id=did)]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "STORE_INVALID_TRANSITION"


def test_validation(api):
    client, _, db = api
    mid, did = machine(client, db)
    wid = client.post(f"/machines/{mid}/walkdowns", json={}).json()["id"]
    url = f"/walkdowns/{wid}/observations"
    assert client.post(url, json={"observations": [obs("teleport", device_id=did)]}).status_code == 422
    r = client.post(url, json={"observations": [obs("wrong_part", device_id=did)]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "STORE_INVALID_INPUT"
    too_many = [obs("confirm", device_id=did) for _ in range(201)]
    assert client.post(url, json={"observations": too_many}).status_code == 422
    assert client.post(url, json={"observations": [obs("spares", device_id=did, spares_on_shelf=-1)]}).status_code == 422


SECRET = "walkdown-secret-walkdown-secret-0123456789"
AUD, ISS = "authenticated", "https://synthetic.supabase.co/auth/v1"


def _jwt(scopes):
    import base64, hashlib, hmac, json, time
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()  # noqa: E731
    claims = {"sub": principal().user_id, "aud": AUD, "iss": ISS, "exp": int(time.time()) + 600,
              "app_metadata": {"tenant_id": principal().tenant_id, "scopes": list(scopes)}}
    head, body = b64(b'{"alg":"HS256","typ":"JWT"}'), b64(json.dumps(claims).encode())
    sig = hmac.new(SECRET.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return {"Authorization": f"Bearer {head}.{body}.{b64(sig)}"}


@pytest.mark.parametrize("method,path,scope", [
    ("POST", "/machines/00000000-0000-0000-0000-000000000001/walkdowns", "plant:write"),
    ("GET", "/walkdowns", "plant:read"),
    ("GET", "/walkdowns/00000000-0000-0000-0000-000000000001", "plant:read"),
    ("POST", "/walkdowns/00000000-0000-0000-0000-000000000001/observations", "plant:write"),
    ("GET", "/walkdowns/00000000-0000-0000-0000-000000000001/observations", "plant:read"),
    ("POST", "/walkdowns/00000000-0000-0000-0000-000000000001/finish", "plant:write"),
    ("GET", "/devices/00000000-0000-0000-0000-000000000001/observations", "plant:read"),
])
def test_scopes_with_real_auth(monkeypatch, method, path, scope):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from api.core.errors import ErrorMiddleware, install_error_handlers

    for k in ("APP_ENV", "API_KEYS_JSON", "DEFAULT_TENANT_ID", "INGEST_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SUPABASE_JWT_SECRET", SECRET)
    monkeypatch.setenv("SUPABASE_JWT_AUD", AUD)
    monkeypatch.setenv("SUPABASE_JWT_ISS", ISS)
    db = install_fake_store(monkeypatch)
    install_fake_walkdowns(monkeypatch, db)
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(walkdown_routes.router)
    c = TestClient(app, raise_server_exceptions=False)
    assert c.request(method, path).status_code == 401
    others = {"plant:read", "plant:write", "ingest:write"} - {scope}
    if scope == "plant:read":
        others.discard("plant:write")
    assert c.request(method, path, headers=_jwt(others)).status_code == 403
    assert c.request(method, path, headers=_jwt([scope])).status_code not in (401, 403)


def test_tenant_isolation(api):
    client, who, db = api
    mid, did = machine(client, db)
    wid = client.post(f"/machines/{mid}/walkdowns", json={}).json()["id"]
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert client.get(f"/walkdowns/{wid}").status_code == 404
    assert client.post(f"/machines/{mid}/walkdowns", json={}).status_code == 404
    assert client.post(f"/walkdowns/{wid}/finish").status_code == 404
    assert client.get("/walkdowns").json()["items"] == []
    assert client.get(f"/devices/{did}/observations").json()["items"] == []


def test_store_validate_is_the_rule(api):
    # The fake reuses the real validator, so the route and the store agree on what is valid.
    from walkdown_fake import FakeWalkdowns
    assert FakeWalkdowns.validate is real.validate
