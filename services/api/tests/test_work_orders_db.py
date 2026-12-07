"""Work-order routes on a real Postgres (migrations 0001-0011, RLS): store.work_orders end to end.

Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
FIX = REPO / "packages" / "parser" / "tests" / "fixtures"
MAXIMO = (FIX / "workorders_maximo.csv").read_bytes()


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
        if raw.execute("select to_regclass('public.work_order_import')").fetchone()[0] is None:
            raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((REPO / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("WO Tenant A", "WO Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture(scope="module")
def plant(engine, tenants):
    from parser import Device, normalize_catalog_number
    from store import devices, lines, machines, plants, tenant_session

    def dev(name, raw):
        base, series = normalize_catalog_number(raw)
        return Device(name=name, catalog_number=base, series=series, raw_catalog_number=raw,
                      vendor="Rockwell Automation", firmware=None, parent=None, slot=None, address=None,
                      keying=None, inhibited=False)

    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        line = lines.create(s, plants.create(s, "Plant 1").id, "Line 1")
        press = machines.create(s, line.id, "Press Line 1")
        packer = machines.create(s, line.id, "Packer 3")
        enbt = devices.upsert_from_ingest(s, press.id, None, [dev("ENET1", "1756-ENBT/A")])[0]
        drive = devices.upsert_from_ingest(s, packer.id, None, [dev("VFD1", "25B-D010N104")])[0]
    return {"press": press.id, "packer": packer.id, "enbt": enbt.id, "drive": drive.id}


@pytest.fixture
def client(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import work_orders as wo_routes

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(wo_routes.router)
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1])
    return c, who


def test_import_store_match_rls_and_reimport(client, plant, tenants, engine):
    c, who = client
    r = c.post("/work-orders/import", files={"file": ("maximo.csv", MAXIMO, "text/csv")})
    assert r.status_code == 200, r.text
    imp = r.json()
    assert (imp["imported_rows"], imp["rejected_rows"], imp["matched_rows"]) == (4, 4, 3)

    dev_hist = c.get(f"/devices/{plant['enbt']}/work-orders").json()["items"]
    assert [w["external_id"] for w in dev_hist] == ["WO-1001"]
    assert dev_hist[0]["source_file"] == "maximo.csv" and dev_hist[0]["source_row"] == 2
    assert dev_hist[0]["opened_at"].startswith("2025-03-04T08:15:00")
    drive_hist = c.get(f"/devices/{plant['drive']}/work-orders").json()["items"]
    assert [w["external_id"] for w in drive_hist] == ["WO-1003"]  # "PACKER 3" -> Packer 3, then by catalog

    machine_hist = c.get(f"/machines/{plant['press']}/work-orders", params={"limit": 1}).json()
    assert machine_hist["items"][0]["external_id"] == "WO-1002"      # newest first
    nxt = c.get(f"/machines/{plant['press']}/work-orders",
                params={"limit": 1, "cursor": machine_hist["next_cursor"]}).json()
    assert nxt["items"][0]["external_id"] == "WO-1001" and nxt["next_cursor"] is None

    unmatched = c.get("/work-orders/unmatched").json()["items"]
    assert [w["external_id"] for w in unmatched] == ["WO-1007"]
    wid = unmatched[0]["id"]
    m = c.put(f"/work-orders/{wid}/match", json={"device_id": str(plant["enbt"])}).json()
    assert m["match_status"] == "manual" and m["machine_id"] == str(plant["press"])
    bad = c.put(f"/work-orders/{wid}/match", json={"device_id": str(plant["enbt"]),
                                                   "machine_id": str(plant["packer"])})
    assert bad.status_code == 422

    # re-import: same external ids update in place, the manual match survives
    again = c.post("/work-orders/import", files={"file": ("maximo-v2.csv", MAXIMO, "text/csv")}).json()
    assert again["imported_rows"] == 4
    with engine.begin() as conn:
        n = conn.execute(text("select count(*) from work_order where tenant_id = :t"), {"t": tenants[0][0]}).scalar()
    assert n == 4
    kept = c.get(f"/devices/{plant['enbt']}/work-orders").json()["items"]
    assert {w["external_id"]: w["match_status"] for w in kept} == {"WO-1001": "matched", "WO-1007": "manual"}
    assert {w["source_file"] for w in kept} == {"maximo-v2.csv"}

    # RLS: tenant B sees none of it
    from v3_harness import principal
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1])
    assert c.get("/work-orders/unmatched").json()["items"] == []
    assert c.get(f"/devices/{plant['enbt']}/work-orders").status_code == 404
    assert c.get(f"/work-orders/imports/{imp['id']}").status_code == 404
    assert c.put(f"/work-orders/{wid}/match", json={"machine_id": str(plant["press"])}).status_code == 404


def test_history_feeds_risk(engine, tenants, plant, client):
    from rules.risk import failure_history, score_device
    from store import devices, tenant_session, work_orders

    with tenant_session(engine, *tenants[0]) as s:
        hist = work_orders.history_for_devices(s, [plant["drive"]])[plant["drive"]]
        device = devices.get(s, plant["drive"]).device
    h = failure_history(hist, as_of=datetime(2026, 12, 1, tzinfo=timezone.utc))
    assert h.failures == 1 and h.downtime_minutes == 210
    s = score_device(device, "active", None, failure_history=h)
    reason = next(f.reason for f in s.factors if f.name == "failure_frequency")
    assert "row 4 (WO-1003)" in reason
