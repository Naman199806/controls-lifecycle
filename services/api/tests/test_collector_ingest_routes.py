"""Collector upload routes (brief 85) on the in-memory store: samples, machine states, caps, validation,
dedupe, last_seen, scopes and tenant isolation. The router is mounted on a local app here; registration
in api.main is an integration note for the lead."""
from __future__ import annotations

from uuid import uuid4

import pytest

import store
from api.routes import collector_ingest
from live_fake import install_fake_live
from process_fake import install_fake_process
from v3_harness import TENANT_B, USER_B, FakeSession, install_fake_store, make_client, principal


@pytest.fixture
def api(monkeypatch):
    db = install_fake_store(monkeypatch)
    proc = install_fake_process(monkeypatch, db)
    fake = install_fake_live(monkeypatch, db, proc)
    client, who = make_client(collector_ingest.router)
    s = FakeSession(tenant_id=principal().tenant_id, user_id=principal().user_id)
    p = store.plants.create(s, "Plant")
    ln = store.lines.create(s, p.id, "Line 1")
    m = store.machines.create(s, ln.id, "Filler 3")
    return client, who, fake, proc, str(m.id)


def samples(mid, items, source="opcua"):
    return {"source": source, "machine_id": mid, "samples": items}


def events(mid, items, source="opcua"):
    return {"source": source, "machine_id": mid, "events": items}


def sm(tag, minute, value, unit=None):
    return {"tag": tag, "ts": f"2026-12-01T06:{minute:02d}:00Z", "value": value, "unit": unit}


def ev(state, minute, code=None, text=None):
    return {"kind": "state", "state": state, "ts": f"2026-12-01T06:{minute:02d}:00Z",
            "reason_code": code, "reason_text": text}


def test_samples_land_in_process_parameters(api):
    client, _, _, proc, mid = api
    r = client.post("/collector/samples", json=samples(mid, [sm("Fill weight", 0, 500.2, "g"),
                                                             sm("Fill weight", 1, 499.8, "g"),
                                                             sm("Line speed", 0, 120, "bpm")]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["received"] == 3 and body["accepted"] == 3 and body["duplicates"] == 0
    assert {p["tag"] for p in body["parameters"]} == {"Fill weight", "Line speed"}
    assert body["last_seen"]
    by = {p.name: p for t, p in proc.params.values()}
    assert by["Fill weight"].unit == "g" and by["Fill weight"].sample_count == 2


def test_duplicate_samples_are_counted_not_stored_twice(api):
    client, _, _, _, mid = api
    client.post("/collector/samples", json=samples(mid, [sm("T", 0, 1.0)]))
    r = client.post("/collector/samples", json=samples(mid, [sm("T", 0, 2.0), sm("T", 1, 3.0), sm("T", 1, 4.0)]))
    assert r.json()["accepted"] == 1 and r.json()["duplicates"] == 2


def test_empty_upload_is_a_heartbeat(api):
    client, _, _, _, mid = api
    r = client.post("/collector/samples", json=samples(mid, []))
    assert r.status_code == 200 and r.json()["received"] == 0
    src = client.get("/collector/sources", params={"machine_id": mid}).json()["items"]
    assert src[0]["last_seen"] and src[0]["kind"] == "opcua"


@pytest.mark.parametrize("body_fn", [
    lambda mid: samples(mid, [sm("T", 0, 1.0)], source="modbus"),
    lambda mid: samples(mid, [{"tag": "T", "ts": "2026-12-01T06:00:00", "value": 1.0}]),   # no offset
    lambda mid: samples(mid, [{"tag": "", "ts": "2026-12-01T06:00:00Z", "value": 1.0}]),
    lambda mid: samples(mid, [{"tag": "T", "ts": "2026-12-01T06:00:00Z", "value": "high"}]),
    lambda mid: samples(mid, [{"tag": "T", "ts": "2026-12-01T06:00:00Z", "value": 1.0, "unit": "u" * 41}]),
    lambda mid: samples("not-a-uuid", [sm("T", 0, 1.0)]),
    lambda mid: events(mid, [ev("paused", 0)]),
    lambda mid: events(mid, [{"kind": "alarm", "state": "stopped", "ts": "2026-12-01T06:00:00Z"}]),
])
def test_invalid_bodies_are_422(api, body_fn):
    client, _, _, _, mid = api
    path = "/collector/events" if "events" in body_fn(mid) else "/collector/samples"
    r = client.post(path, json=body_fn(mid))
    assert r.status_code == 422, r.text


def test_non_finite_values_are_rejected(api):
    client, _, _, _, mid = api
    raw = '{"source":"opcua","machine_id":"%s","samples":[{"tag":"T","ts":"2026-12-01T06:00:00Z","value":NaN}]}'
    r = client.post("/collector/samples", content=raw % mid, headers={"content-type": "application/json"})
    assert r.status_code == 422


def test_sample_cap(api):
    client, _, _, _, mid = api
    many = [sm("T", 0, 1.0)] * (collector_ingest.MAX_SAMPLES + 1)
    r = client.post("/collector/samples", json=samples(mid, many))
    assert r.status_code == 422
    assert collector_ingest.MAX_SAMPLES == 5000


def test_unknown_machine_is_404(api):
    client, _, _, _, _ = api
    r = client.post("/collector/samples", json=samples(str(uuid4()), [sm("T", 0, 1.0)]))
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "STORE_NOT_FOUND"


def test_states_open_and_close_downtime(api):
    client, _, fake, _, mid = api
    r = client.post("/collector/events", json=events(mid, [ev("running", 0), ev("faulted", 5, "F12", "Jam")]))
    assert r.status_code == 200, r.text
    assert r.json() | {"source_id": None, "last_seen": None} == {
        "source_id": None, "received": 2, "opened": 1, "closed": 0, "ignored": 0, "state": "faulted",
        "last_seen": None}
    assert fake.downtime[0]["is_open"] and fake.downtime[0]["reason_code"] == "F12"
    r = client.post("/collector/events", json=events(mid, [ev("running", 20)]))
    assert r.json()["closed"] == 1
    assert not fake.downtime[0]["is_open"]
    src = client.get("/collector/sources", params={"machine_id": mid}).json()["items"][0]
    assert src["state"] == "running" and src["state_since"].startswith("2026-12-01T06:20")
    assert src["event_count"] == 3


def test_sources_list_tags_and_counts(api):
    client, _, _, _, mid = api
    client.post("/collector/samples", json=samples(mid, [sm("Fill weight", 0, 500.0, "g")]))
    client.post("/collector/samples", json=samples(mid, [sm("Level", 0, 40.0, "%")], source="mqtt"))
    items = client.get("/collector/sources").json()["items"]
    by = {i["kind"]: i for i in items}
    assert by["opcua"]["tags"] == [{"tag": "Fill weight", "unit": "g"}] and by["opcua"]["sample_count"] == 1
    assert by["mqtt"]["machine_id"] == mid


def test_api_key_scopes(api):
    """Real authenticator: a collector key with `ingest:write` uploads; without it, 403; no key, 401."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.auth import ApiKeyRecord, AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers

    _, _, _, _, mid = api
    keys = InMemoryKeyStore()
    keys.add("collector-key", ApiKeyRecord(tenant_id=principal().tenant_id, scopes=frozenset({"ingest:write"}),
                                           name="line 1 collector", created_by=principal().user_id))
    keys.add("viewer-key", ApiKeyRecord(tenant_id=principal().tenant_id, scopes=frozenset({"plant:read"}),
                                        created_by=principal().user_id))
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(collector_ingest.router)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(AuthConfig(app_env="prod"), keys)
    c = TestClient(app, raise_server_exceptions=False)
    body = samples(mid, [sm("T", 0, 1.0)])
    assert c.post("/collector/samples", json=body).status_code == 401
    assert c.post("/collector/samples", json=body, headers={"X-API-Key": "wrong"}).status_code == 401
    assert c.post("/collector/samples", json=body, headers={"X-API-Key": "viewer-key"}).status_code == 403
    assert c.post("/collector/events", json=events(mid, [ev("running", 0)]),
                  headers={"X-API-Key": "viewer-key"}).status_code == 403
    assert c.get("/collector/sources", headers={"X-API-Key": "collector-key"}).status_code == 403
    assert c.post("/collector/samples", json=body, headers={"X-API-Key": "collector-key"}).status_code == 200
    assert c.get("/collector/sources", headers={"X-API-Key": "viewer-key"}).status_code == 200


def test_other_tenant_cannot_write_to_the_machine(api):
    client, who, _, _, mid = api
    client.post("/collector/samples", json=samples(mid, [sm("T", 0, 1.0)]))
    who.current = principal(tenant=TENANT_B, user=USER_B)
    assert client.post("/collector/samples", json=samples(mid, [sm("T", 1, 1.0)])).status_code == 404
    assert client.post("/collector/events", json=events(mid, [ev("stopped", 1)])).status_code == 404
    assert client.get("/collector/sources").json()["items"] == []


def test_ownerless_key_is_forbidden(api):
    client, who, _, _, mid = api
    who.current = principal(user=None)
    r = client.post("/collector/samples", json=samples(mid, [sm("T", 0, 1.0)]))
    assert r.status_code == 403
