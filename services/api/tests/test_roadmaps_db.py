"""Roadmap routes on a real Postgres (all migrations, RLS) with the real line loader: devices + catalog lifecycle +
catalog successor links + storeroom prices and stock + failure work orders -> rules.roadmap -> store.roadmaps.
Needs STORE_TEST_DATABASE_URL; skips otherwise."""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
RA = "Rockwell Automation"


def _url() -> str:
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    from store import make_engine

    eng = make_engine(_url())
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.roadmap')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0033 existed
                files = [REPO / "db" / "migrations" / "0033_roadmaps.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("Roadmap Tenant A", "Roadmap Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture(scope="module")
def seeded(engine, tenants):
    from parser import Device
    from parser.inventory.storeroom import StoreroomItem
    from store import catalog, devices, lines, machines, plants, service_session, storeroom, tenant_session

    tag = f"{uuid.uuid4().int % 9000 + 1000}"
    old, new = f"1756-L6{tag}", f"1756-L8{tag}"
    with service_session(engine) as svc:
        catalog.record_lifecycle(svc, manufacturer=RA, catalog_number=old, status="discontinued",
                                 source_url="https://example.test/lifecycle/old")
        catalog.record_lifecycle(svc, manufacturer=RA, catalog_number=new, status="active",
                                 source_url="https://example.test/lifecycle/new")
        catalog.link_successor(svc, from_part_id=catalog.find_part(svc, RA, old),
                               to_part_id=catalog.find_part(svc, RA, new), kind="needs_migration",
                               source_url="https://example.test/migration-guide")
    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        plant = plants.create(s, "Plant R")
        line = lines.create(s, plant.id, "Filler line 1")
        m = machines.create(s, line.id, "Filler PLC cell", criticality=4, downtime_cost_per_hour=1200)
        plc = Device(name="PLC", catalog_number=old, series=None, raw_catalog_number=old, vendor=RA, firmware="20.11",
                     parent="Local", slot=0, address=None, keying=None, is_controller=True)
        stored = devices.upsert_from_ingest(s, m.id, None, [plc], source="manual")
        room = storeroom.create(s, "MAIN", plant_id=plant.id)
        storeroom.replace_items(s, room.id, [StoreroomItem(
            catalog_number=new, raw_catalog_number=new, series=None, description="Successor controller",
            manufacturer=RA, qty_on_hand=0, bin_location="A1", min_qty=None, unit_cost=Decimal("9100.00"))])
        s.conn.execute(text(
            "insert into work_order (tenant_id, machine_id, device_id, description, source_format, external_id, "
            "opened_at, wo_type, match_status, downtime_minutes) values (:t, :m, :d, 'Controller major fault', "
            "'generic', 'WO-501', :at, 'corrective', 'manual', 240)"),
            {"t": tid, "m": m.id, "d": stored[0].id, "at": datetime(2026, 10, 1, tzinfo=timezone.utc)})
    return {"plant": plant.id, "line": line.id, "old": old, "new": new}


@pytest.fixture
def client(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import roadmaps

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(roadmaps.router)
    c.app.dependency_overrides[roadmaps.get_roadmap_clock] = lambda: (lambda: datetime(2026, 12, 1, tzinfo=timezone.utc))
    c.app.dependency_overrides[roadmaps.get_roadmap_llm] = lambda: None
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1],
                            scopes=frozenset({"plant:read", "plant:write", "ai:use"}))
    return c, who


def test_real_loader_scenario_rollup_and_rls(client, seeded, tenants):
    c, who = client
    r = c.get(f"/lines/{seeded['line']}/roadmap")
    assert r.status_code == 200, r.text
    pk = r.json()["packages"]["packages"]
    assert len(pk) == 1
    p = pk[0]
    part = p["parts"][0]
    assert part["lifecycle_status"] == "discontinued"
    assert part["lifecycle_source"] == "https://example.test/lifecycle/old"
    assert part["successor"]["catalog_number"] == seeded["new"]
    assert part["successor"]["source"] == "https://example.test/migration-guide"
    assert part["successor"]["kind"] == "needs_migration" and part["successor"]["lifecycle_status"] == "active"
    assert part["price"]["amount"] == 9100 and "MAIN" in part["price"]["source"]
    assert p["cost"] == {"low": 9100, "high": 9100} and p["failures"] == 1 and p["failure_downtime_minutes"] == 240
    assert p["risk_before"] > p["risk_after"]

    put = c.put(f"/lines/{seeded['line']}/roadmap/packages/{p['key']}/estimate",
                json={"extra_cost": {"low": 3000, "high": 5000}, "note": "Integrator labour"})
    assert put.status_code == 200, put.text
    assert put.json()["packages"]["packages"][0]["cost"] == {"low": 12100, "high": 14100}
    sc = c.post(f"/lines/{seeded['line']}/roadmap/scenarios",
                json={"name": "Base", "start_year": 2027, "years": 2, "budgets": [10000, 20000]})
    assert sc.status_code == 201, sc.text
    sid = sc.json()["id"]
    assert sc.json()["plan"]["scheduled"][0]["year"] == 2028
    ok = c.post(f"/roadmap-scenarios/{sid}/decision", json={"decision": "approved", "note": "Signed off"})
    assert ok.status_code == 200 and ok.json()["approvals"][0]["decision"] == "approved"
    plant = c.get(f"/plants/{seeded['plant']}/roadmap").json()
    assert plant["lines"][0]["status"] == "approved" and plant["rollup"]["total_spend"]["high"] == 14100
    assert c.get(f"/roadmap-scenarios/{sid}/export", params={"format": "pdf"}).content.startswith(b"%PDF")

    from v3_harness import principal
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1], scopes=who.current.scopes)
    assert c.get(f"/lines/{seeded['line']}/roadmap").status_code == 404
    assert c.get(f"/roadmap-scenarios/{sid}").status_code == 404
    assert c.get(f"/plants/{seeded['plant']}/roadmap").status_code == 404
