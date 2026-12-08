"""E2E (brief 108): every part shows its stock, every fault finds its fix.

  * always (CI): the ranking rule over a synthetic fault (OEM entry first, then the plant's fixes, then manual
    pages, each saying why) and the bulletin matching rule.
  * with STORE_TEST_DATABASE_URL, on Postgres with RLS and over HTTP: an OEM publishes a fault-code set for the
    FX-200; a plant runs one, has fixed fault F214 before, keeps an approved SOP for it and one spare servo cable
    on the shelf. A service bulletin is imported and the nightly job matches it. When F214 happens, the machine's
    fix list puts the OEM entry first and the plant's own fix second, offers the SOP, shows the bulletin alert
    ("Bulletin: firmware 2.1 fixes fault F214"), and the part the fix names shows "1 on shelf" with its bin.
"""
from __future__ import annotations

import json
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

from test_oem_routes import SECRET, bearer, open_engine, token  # noqa: E402


def test_ranking_and_matching_rules_without_a_database():
    from rules import fault_rank as fr
    from store import bulletins as sb

    r = fr.rank("F-214", plant=[fr.PlantFix("i1", "Stop", "F214", "Replaced cable", datetime(2026, 11, 2, tzinfo=timezone.utc))],
                oem=[fr.OemEntry(ref="p", code="f214", origin="oem", source_label="Published by Krones", meaning="x")],
                manual=[fr.ManualHit("d", "Manual", 3, "F214")])
    assert [(i.tier, i.position) for i in r.items] == [("oem", 1), ("plant", 2), ("manual", 3)]
    assert all(i.reason for i in r.items)
    b = sb.Bulletin(id=uuid.uuid4(), source="import", oem_publication_id=None, oem="Krones", model="FX-200",
                    title="SB", summary=None, action=None, url=None, severity="urgent", published_on=None,
                    firmware_fix="2.1", part_numbers=(), fault_codes=("F214",), created_at=datetime.now(timezone.utc))
    got = sb.find_matches([b], [sb.MachineFact("m", "Filler", "KRONES", "fx-200")], [])
    assert [x.alert_text for x in got] == ["Bulletin: firmware 2.1 fixes fault F214"]


@pytest.fixture
def world(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.core.auth import AuthConfig, Authenticator, InMemoryKeyStore, get_authenticator
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.routes import availability, bulletins

    eng = open_engine()
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.service_bulletin')").fetchone()[0] is None:
            raw.execute((ROOT / "db" / "migrations" / "0041_service_bulletins.sql").read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    monkeypatch.setattr("api.db.get_engine", lambda: eng)
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    app.include_router(bulletins.router)
    app.include_router(availability.router)
    app.dependency_overrides[get_authenticator] = lambda: Authenticator(
        AuthConfig(app_env="prod", jwt_secret=SECRET, jwt_audience="authenticated"), InMemoryKeyStore())
    try:
        yield eng, TestClient(app, raise_server_exceptions=False)
    finally:
        eng.dispose()


def test_a_fault_on_a_machine_finds_its_fix(world):
    import store
    from parser import StoreroomItem
    from worker.tasks import bulletins as nightly

    eng, client = world
    tag = uuid.uuid4().hex[:6]
    oem_name, cable = f"Krones {tag}", f"2090-CF{tag[:4].upper()}"
    now = datetime.now(timezone.utc)

    # The OEM's published fault-code set for the FX-200 (brief 100 tables).
    with store.service_session(eng) as s:
        org, prod, pub = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        s.conn.execute(text("insert into oem_org (id, name, status) values (:o, :n, 'active')"), {"o": org, "n": oem_name})
        s.conn.execute(text("insert into oem_product (id, oem_org_id, model) values (:p, :o, 'FX-200')"), {"p": prod, "o": org})
        s.conn.execute(text("insert into oem_publication (id, oem_org_id, product_id, kind, title, status, published_at) "
                            "values (:i, :o, :p, 'fault_code_set', 'FX-200 alarms', 'published', now())"),
                       {"i": pub, "o": org, "p": prod})
        s.conn.execute(text("insert into oem_publication_version (id, oem_org_id, publication_id, version, body) "
                            "values (:v, :o, :i, 1, cast(:b as jsonb))"),
                       {"v": uuid.uuid4(), "o": org, "i": pub, "b": json.dumps({"codes": [
                           {"code": "F214", "meaning": "Servo following error", "causes": ["Encoder cable"],
                            "remedy": "Check the encoder cable and plug"}]})})

    # A plant with an FX-200, a past F214 fix, an approved SOP and a spare cable.
    uid = uuid.uuid4()
    with eng.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('Cohesion Co') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    with store.tenant_session(eng, tid, uid) as s:
        p = store.plants.create(s, "Akron")
        ln = store.lines.create(s, p.id, "Line 1")
        m = store.machines.create(s, ln.id, "Filler 3", oem=oem_name, model="FX-200")
        s.conn.execute(text("insert into incident (id, tenant_id, machine_id, line_id, title, status, fault_code, "
                            "started_at, resolved_at, fix_text) values (:i, :t, :m, :l, 'Servo stop', 'resolved', "
                            "'F-214', :st, :rs, :fx)"),
                       {"i": uuid.uuid4(), "t": tid, "m": m.id, "l": ln.id, "st": now - timedelta(days=9),
                        "rs": now - timedelta(days=9, hours=-2), "fx": f"Replaced encoder cable {cable}"})
        sop_id = uuid.uuid4()
        s.conn.execute(text("insert into sop (id, tenant_id, line_id, machine_id, fault_code, kind, status, title, "
                            "approved_at) values (:i, :t, :l, :m, 'F214', 'sop', 'approved', "
                            "'Replace servo encoder cable', now())"),
                       {"i": sop_id, "t": tid, "l": ln.id, "m": m.id})
        room = store.storeroom.create(s, "Main stores", plant_id=p.id)
        store.storeroom.replace_items(s, room.id, [StoreroomItem(
            catalog_number=cable, raw_catalog_number=cable, series=None, description="Encoder cable",
            manufacturer="Rockwell Automation", qty_on_hand=1, bin_location="B12", min_qty=None, unit_cost=None)])
    h = bearer(token(str(uid), tenant=str(tid), scopes=["plant:read", "plant:write"]))

    # A bulletin arrives by import; the nightly job matches it to the machine.
    r = client.post("/bulletins/import", headers=h, json={"rows": [{
        "oem": oem_name, "model": "FX-200", "title": "SB-12 servo firmware", "firmware_fix": "2.1",
        "fault_codes": "F214", "severity": "urgent", "url": "https://oem.example/sb-12"}]})
    assert r.status_code == 200 and r.json()["created"] == 1, r.text

    class T:
        tenant_id, user_id, tenant_name = tid, uid, "Cohesion Co"

    assert nightly.nightly_run(eng, targets=[T])["alerts_created"] == 1

    # F214 happens: the fix list.
    fx = client.get(f"/machines/{m.id}/fixes", params={"code": "F214"}, headers=h)
    assert fx.status_code == 200, fx.text
    body = fx.json()
    tiers = [i["tier"] for i in body["items"]]
    assert tiers[:2] == ["oem", "plant"]                                       # OEM fix first, then the plant's
    assert body["items"][0]["title"] == "Servo following error"
    assert body["items"][0]["reason"].startswith(f"OEM fault-code entry: published by {oem_name}")
    assert body["items"][1]["reason"].startswith("Plant fix: fixed F214 here 1 time")
    assert [s_["id"] for s_ in body["sops"]] == [str(sop_id)] and body["sops"][0]["same_code"]     # SOP button
    assert [b["alert_text"] for b in body["bulletins"]] == ["Bulletin: firmware 2.1 fixes fault F214"]

    # The part the plant's fix names: the spare badge reads the shelf.
    av = client.post("/parts/availability", headers=h, json={"catalog_numbers": [cable], "plant_id": str(p.id)})
    assert av.status_code == 200, av.text
    item = av.json()["items"][0]
    assert item["on_shelf_total"] == 1 and item["on_shelf"][0]["bin"] == "B12"
