"""Bulletin and fault-fix routes (brief 108). Auth and the ranking run without a database (signed HS256 tokens and
an injected loader); the flows run on a real Postgres with RLS (STORE_TEST_DATABASE_URL, skipped otherwise)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.core.auth import AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
from api.core.errors import ErrorMiddleware, install_error_handlers
from api.routes import bulletins

from test_oem_routes import SECRET, bearer, open_engine, token

READ = ["plant:read"]
WRITE = ["plant:read", "plant:write"]


def make_app(loader=None) -> TestClient:
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(bulletins.router)                     # until main.py registers it (integration note)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(
        AuthConfig(app_env="prod", jwt_secret=SECRET, jwt_audience="authenticated"), InMemoryKeyStore())
    if loader is not None:
        app.dependency_overrides[bulletins.get_fix_loader] = lambda: loader
    return TestClient(app, raise_server_exceptions=False)


def hdr(scopes, tenant=None, user=None):
    return bearer(token(user or str(uuid.uuid4()), tenant=tenant or str(uuid.uuid4()), scopes=scopes))


# ---- without a database -------------------------------------------------------------------------------------------

def test_every_route_is_authenticated():
    for route in bulletins.router.routes:
        names = [d.call.__qualname__ for d in route.dependant.dependencies]
        assert any("require" in n or "dependency" in n for n in names), route.path


def test_scopes_are_enforced():
    c = make_app()
    assert c.get("/bulletins").status_code == 401
    r = c.post("/bulletins", json={"oem": "Krones", "model": "FX", "title": "x"}, headers=hdr(READ))
    assert r.status_code == 403
    assert c.post("/bulletins/match", headers=hdr(READ)).status_code == 403
    assert c.post(f"/bulletin-alerts/{uuid.uuid4()}/decision", json={"status": "dismissed"},
                  headers=hdr(READ)).status_code == 403


def test_bad_bodies_are_422():
    c = make_app()
    h = hdr(WRITE)
    assert c.post("/bulletins/import", json={}, headers=h).status_code == 422
    assert c.post("/bulletins/import", json={"rows": [], "csv": "a"}, headers=h).status_code == 422
    assert c.post("/bulletins", json={"oem": "K", "title": "x", "severity": "panic"}, headers=h).status_code == 422
    loader = lambda p, m, code: bulletins.FixInputs()  # noqa: E731
    assert make_app(loader).get(f"/machines/{uuid.uuid4()}/fixes", params={"code": "--"},
                                headers=hdr(READ)).status_code == 422


def test_fixes_rank_oem_then_plant_then_manual_with_reasons():
    from rules import fault_rank as fr

    seen = {}

    def loader(principal, machine_id, code):
        seen["code"] = code
        return bulletins.FixInputs(
            manual=[fr.ManualHit("doc-2", "Electrical manual", 12, "F214 see p. 80")],
            plant=[fr.PlantFix("i1", "Stop", "F214", "Replaced encoder cable",
                               datetime(2026, 11, 3, tzinfo=timezone.utc))],
            oem=[fr.OemEntry(ref="pub-1", code="F214", origin="oem", source_label="Published by Krones",
                             meaning="Servo following error", remedy="Check encoder cable", model="FX-200")])

    r = make_app(loader).get(f"/machines/{uuid.uuid4()}/fixes", params={"code": " F214 "}, headers=hdr(READ))
    assert r.status_code == 200, r.text
    body = r.json()
    assert seen["code"] == "F214" and body["code"] == "F214"
    assert [i["tier"] for i in body["items"]] == ["oem", "plant", "manual"]
    assert body["items"][0]["reason"] == "OEM fault-code entry: published by Krones for FX-200, ranked first"
    assert body["counts"] == {"oem": 1, "plant": 1, "manual": 1}
    assert body["label"] == bulletins.RANK_LABEL and body["policy_version"] == fr.POLICY_VERSION
    assert "compatible" not in r.text.lower()


# ---- on a real database -------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def engine():
    eng = open_engine()
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.service_bulletin')").fetchone()[0] is None:
            from pathlib import Path
            root = Path(__file__).resolve().parents[3]
            raw.execute((root / "db" / "migrations" / "0041_service_bulletins.sql").read_text(encoding="utf-8"))
            raw.execute((root / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def client(engine, monkeypatch):
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    return make_app()


def plant(engine, *, model="FX-200", oem="Krones"):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('SB Co') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
        pid = conn.execute(text("insert into plant (tenant_id, name) values (:t, 'P') returning id"), {"t": tid}).scalar_one()
        lid = conn.execute(text("insert into line (tenant_id, plant_id, name) values (:t, :p, 'L') returning id"),
                           {"t": tid, "p": pid}).scalar_one()
        mid = conn.execute(text("insert into machine (tenant_id, line_id, name, oem, model) values "
                                "(:t, :l, 'Filler 3', :o, :m) returning id"),
                           {"t": tid, "l": lid, "o": oem, "m": model}).scalar_one()
    return {"tenant": str(tid), "machine": str(mid), "h": hdr(WRITE, tenant=str(tid), user=str(uid))}


def test_import_match_and_acknowledge_flow(client, engine):
    p = plant(engine)
    other = plant(engine)
    csv = "oem,model,title,firmware_fix,fault_codes\nKrones,FX-200,SB-12 servo,2.1,F214\n"
    r = client.post("/bulletins/import", json={"csv": csv}, headers=p["h"])
    assert r.status_code == 200 and r.json()["created"] == 1, r.text
    bad = client.post("/bulletins/import", json={"rows": [{"oem": "Krones", "title": "no target"}]}, headers=p["h"])
    assert bad.json()["created"] == 0 and bad.json()["errors"][0]["row"] == 1
    assert client.post("/bulletins/match", headers=p["h"]).json()["alerts_created"] == 1
    assert client.post("/bulletins/match", headers=p["h"]).json()["alerts_created"] == 0
    got = client.get(f"/machines/{p['machine']}/bulletins", params={"fault_code": "f-214"}, headers=p["h"]).json()
    assert [a["alert_text"] for a in got["items"]] == ["Bulletin: firmware 2.1 fixes fault F214"]
    alert_id = got["items"][0]["id"]
    fixes = client.get(f"/machines/{p['machine']}/fixes", params={"code": "F214"}, headers=p["h"]).json()
    assert [b["id"] for b in fixes["bulletins"]] == [alert_id]
    # another company sees none of it
    assert client.get("/bulletin-alerts", headers=other["h"]).json()["items"] == []
    assert client.get(f"/machines/{p['machine']}/bulletins", headers=other["h"]).status_code == 404
    assert client.post(f"/bulletin-alerts/{alert_id}/decision", json={"status": "dismissed"},
                       headers=other["h"]).status_code == 404
    done = client.post(f"/bulletin-alerts/{alert_id}/decision", json={"status": "acknowledged"}, headers=p["h"])
    assert done.status_code == 200 and done.json()["status"] == "acknowledged"
    again = client.post(f"/bulletin-alerts/{alert_id}/decision", json={"status": "dismissed"}, headers=p["h"])
    assert again.status_code == 409
    assert client.get("/bulletin-alerts", headers=p["h"]).json()["items"] == []
    listed = client.get("/bulletins", headers=p["h"]).json()["items"]
    assert [b["title"] for b in listed] == ["SB-12 servo"] and listed[0]["source"] == "import"
