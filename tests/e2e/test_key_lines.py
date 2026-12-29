"""E2E (brief 371): a plant PC key opens its own lines. Everything here is SAMPLE data.

The real app on a real Postgres (all migrations, RLS), real sign-in tokens and real database keys.
1. a tied key works for its line and gets, for another line, the answer an id nobody has gets;
2. lines added to or taken from a key hold on the next request and are audited with the person;
3. a key made before keeps working everywhere, is marked, and is tied to what it really sent for;
4. a plant PC in the fleet is marked, a key of another line cannot speak for it, and config is cut to the key's lines.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests" / "stack"))
SECRET = "-".join(["sample", "signing", "secret"]) * 3
COLLECTOR_SCOPES = ["ingest:write", "jobs:read"]


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    from store import make_engine

    eng = make_engine("postgresql+psycopg://" + url.split("://", 1)[1])
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
        for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
            raw.execute(f.read_text(encoding="utf-8"))
        raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


class World:
    pass


@pytest.fixture
def world(engine, monkeypatch, tmp_path):
    from fake_auth import sign_hs256
    from fastapi.testclient import TestClient
    from jobqueue import LocalDocumentStore, configure_documents, set_dispatcher

    from api.core.auth import AuthConfig, Authenticator, get_authenticator
    from api.core.auth_store_keys import StoreKeyStore
    from api.main import app
    from api.routes import api_keys as key_routes, collector_fleet
    from store import connections, lines, machines, plants, tenant_session

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(collector_fleet, "get_engine", lambda: engine)
    configure_documents(LocalDocumentStore(tmp_path / "docs"))
    set_dispatcher(lambda *a, **k: None)
    keys = Authenticator(AuthConfig(app_env="prod", jwt_secret=SECRET), StoreKeyStore.from_engine(engine))
    app.dependency_overrides[get_authenticator] = lambda: keys
    app.dependency_overrides[key_routes.get_api_key_repo] = lambda: key_routes.StoreApiKeyRepo(engine)

    w = World()
    w.engine = engine
    w.user = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": w.user})
        w.tenant = conn.execute(text("insert into tenant (name) values ('Sample Lines Co') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": w.tenant, "u": w.user})
    w.line, w.machine, w.connection = {}, {}, {}
    with tenant_session(engine, w.tenant, w.user) as s:
        plant = plants.create(s, "Sample plant")
        for name in ("a", "b"):
            w.line[name] = str(lines.create(s, plant.id, f"Sample line {name}").id)
            w.machine[name] = str(machines.create(s, uuid.UUID(w.line[name]), f"Filler {name}").id)
            w.connection[name] = str(connections.create(s, uuid.UUID(w.line[name]), "opcua", f"Sample PLC {name}").id)

    token = sign_hs256({"sub": str(w.user), "aud": "authenticated", "exp": 4102444800,
                        "app_metadata": {"tenant_id": str(w.tenant), "scopes": ["admin", "plant:read", "plant:write"]}},
                       SECRET)

    def client(headers):
        return TestClient(app, base_url="https://api.example.test", headers=headers, raise_server_exceptions=False)

    w.owner = client({"Authorization": f"Bearer {token}"})
    w.collector = lambda key: client({"X-API-Key": key})
    yield w
    app.dependency_overrides.pop(get_authenticator, None)
    app.dependency_overrides.pop(key_routes.get_api_key_repo, None)
    set_dispatcher(None)


def made(response):
    assert response.status_code in (200, 201), f"{response.status_code} {response.text[:300]}"
    return response.json()


def key_for(w, *names, label="sample collector"):
    got = made(w.owner.post("/api-keys", json={"name": label, "scopes": COLLECTOR_SCOPES,
                                               "line_ids": [w.line[n] for n in names]}))
    return got["key"], got["record"]["id"]


def old_key(w, label="sample old collector"):
    """A key as they were made before this brief: no lines."""
    from store import api_keys, tenant_session

    with tenant_session(w.engine, w.tenant, w.user) as s:
        record, key = api_keys.create(s, label, COLLECTOR_SCOPES)
    return key, str(record.id)


def calls(c, connection, machine):
    """Every collector route that names a connection or a machine."""
    now = datetime.now(timezone.utc).isoformat()
    at = f"/connections/{connection}/collector"
    return {
        "samples": c.post("/collector/samples", json={"source": "opcua", "machine_id": machine,
                                                      "samples": [{"tag": "sample", "ts": now, "value": 1}]}),
        "late samples": c.post("/collector/samples", json={"source": "opcua", "machine_id": machine, "late": True,
                                                           "samples": [{"tag": "sample", "ts": now, "value": 2}]}),
        "events": c.post("/collector/events", json={"source": "opcua", "machine_id": machine,
                                                    "events": [{"state": "running", "ts": now}]}),
        "map": c.get(f"{at}/map"),
        "browse": c.post(f"{at}/browse", json={"items": [], "ok": True}),
        "signals": c.post(f"{at}/signals", json={"items": []}),
        "gaps": c.post(f"{at}/gaps", json={"items": [{"start": "2026-01-01T00:00:00Z", "end": "2026-01-01T00:01:00Z",
                                                     "reason": "sample gap"}]}),
        "health": c.post(f"{at}/health", json={"status": "up", "buffered": 0}),
        "watchlist": c.get(f"/collector/watchlist?machine_id={machine}"),
        "alarm map": c.get(f"/collector/alarm-map?machine_id={machine}"),
    }


def shape(response, *ids):
    """An answer with the ids taken out, to compare "another line" with "nobody"."""
    body = response.text
    for i in ids:
        body = body.replace(i, "<id>")
    doc = json.loads(body)
    doc.get("error", {}).pop("request_id", None)
    return response.status_code, doc


def test_a_tied_key_works_for_its_line_and_finds_nothing_else(world):
    w = world
    assert w.owner.post("/api-keys", json={"name": "no lines", "scopes": COLLECTOR_SCOPES}).status_code == 422
    assert w.owner.post("/api-keys", json={"name": "not ours", "scopes": COLLECTOR_SCOPES,
                                           "line_ids": [str(uuid.uuid4())]}).status_code == 404
    key, _ = key_for(w, "a")
    c = w.collector(key)
    mine = calls(c, w.connection["a"], w.machine["a"])
    assert {n: r.status_code for n, r in mine.items() if r.status_code != 200} == {}
    theirs = calls(c, w.connection["b"], w.machine["b"])
    nobody_c, nobody_m = str(uuid.uuid4()), str(uuid.uuid4())
    nothing = calls(c, nobody_c, nobody_m)
    for name, r in theirs.items():
        assert r.status_code == 404, f"{name}: {r.status_code} {r.text[:200]}"
        assert shape(r, w.connection["b"], w.machine["b"]) == shape(nothing[name], nobody_c, nobody_m), name
    assert [x["id"] for x in made(c.get("/collector/connections"))["items"]] == [w.connection["a"]]
    assert c.post("/ingest/file", files={"file": ("sample.csv", b"a,b\n", "text/csv")}).status_code == 403
    with w.engine.begin() as conn:
        assert conn.execute(text("select count(*) from live_source where machine_id = :m"),
                            {"m": w.machine["b"]}).scalar_one() == 0

    job = c.post("/jobs/ingest", files={"file": ("sample.csv", b"a,b\n", "text/csv")})
    assert job.status_code == 202, job.text
    assert c.get(f"/jobs/{job.json()['job_id']}").status_code == 200
    other, _ = key_for(w, "b", label="sample line b collector")
    assert w.collector(other).get(f"/jobs/{job.json()['job_id']}").status_code == 404


def test_lines_change_on_the_next_request_and_are_audited(world):
    w = world
    key, key_id = key_for(w, "a")
    c = w.collector(key)
    at = f"/connections/{w.connection['b']}/collector/map"
    assert c.get(at).status_code == 404
    made(w.owner.patch(f"/api-keys/{key_id}", json={"line_ids": [w.line["a"], w.line["b"]]}))
    assert c.get(at).status_code == 200
    made(w.owner.patch(f"/api-keys/{key_id}", json={"line_ids": [w.line["a"]]}))
    assert c.get(at).status_code == 404
    assert w.owner.patch(f"/api-keys/{key_id}", json={"line_ids": []}).status_code == 422
    assert c.patch(f"/api-keys/{key_id}", json={"line_ids": [w.line["b"]]}).status_code == 403
    with w.engine.begin() as conn:
        rows = conn.execute(text("select user_id, detail from audit_log where action = 'api_key.lines_changed' "
                                 "and target_id = :k order by id"), {"k": key_id}).all()
    assert [r.user_id for r in rows] == [w.user, w.user]
    assert rows[0].detail == {"from": [w.line["a"]], "to": [w.line["a"], w.line["b"]]}


def test_an_old_key_keeps_working_and_is_tied_to_what_it_sent_for(world):
    w = world
    key, key_id = old_key(w)
    c = w.collector(key)
    for name in ("a", "b"):
        got = calls(c, w.connection[name], w.machine[name])
        assert {n: r.status_code for n, r in got.items() if r.status_code != 200} == {}
    record = next(k for k in made(w.owner.get("/api-keys"))["items"] if k["id"] == key_id)
    assert record["opens_every_line"] is True and record["line_ids"] is None
    assert sorted(record["sent_line_ids"]) == sorted(w.line.values())
    tied = made(w.owner.patch(f"/api-keys/{key_id}", json={"line_ids": [w.line["b"]]}))
    assert tied["opens_every_line"] is False and tied["line_ids"] == [w.line["b"]]
    assert c.get(f"/connections/{w.connection['a']}/collector/map").status_code == 404


def checkin(c, site):
    return c.post("/collector/fleet/checkin", json={"site": site, "version": "1.0.0"})


def beat(c, site):
    return c.post("/collector/heartbeat", json={"site": site, "version": "1.0.0", "buffer_depth": 0,
                                                "buffer_capacity": 10, "sent_at": datetime.now(timezone.utc).isoformat()})


def test_a_plant_pc_is_marked_and_another_lines_key_cannot_speak_for_it(world):
    from store import collector_fleet, tenant_session

    w = world
    old, old_id = old_key(w)
    pc = w.collector(old)
    collector_id = made(checkin(pc, "sample-pc-a"))["collector_id"]

    def row():
        got = made(w.owner.get("/collector-fleet"))["items"]
        return next(x for x in got if x["id"] == collector_id)

    assert row()["opens_every_line"] is True and row()["key_id"] == old_id
    with tenant_session(w.engine, w.tenant, w.user) as s:
        collector_fleet.publish_config(s, uuid.UUID(collector_id), {"signals": {
            w.connection[n]: [{"address": f"sample.{n}", "machine_id": w.machine[n], "role": "run_state"}]
            for n in ("a", "b")}}, user_id=w.user)

    other, _ = key_for(w, "b", label="sample other line")
    thief = w.collector(other)
    assert checkin(thief, "sample-pc-a").status_code == 404
    assert beat(thief, "sample-pc-a").status_code == 404
    assert thief.get("/collector/releases/latest?site=sample-pc-a").status_code == 204
    assert checkin(thief, "sample-pc-b").status_code == 200

    made(w.owner.patch(f"/api-keys/{old_id}", json={"line_ids": [w.line["a"]]}))
    answer = made(checkin(pc, "sample-pc-a"))
    assert list(answer["config"]["document"]["signals"]) == [w.connection["a"]]
    assert beat(pc, "sample-pc-a").status_code == 200
    assert row()["opens_every_line"] is False
