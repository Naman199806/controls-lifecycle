"""E2E (brief 198): spares for each line, ready before the stop.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). Synthetic data only. The router is
mounted on a local app (api.main is lead-owned; see the PR's integration notes).

1. A maintenance lead lists the parts of Capper 1 (critical yes/no), imports Labeler 1's list from a CSV and accepts a
   recommendation; where-used shows every machine and line using a part.
2. The storeroom CSV lands: on hand, min, max, bin. A manual count changes one row.
3. Line coverage reads "covered 0 of 3", gaps riskiest first (A machine, discontinued with its source, lead time).
4. Low stock lists what is below minimum with the quantity to reach max; the CSV is what purchasing picks up.
5. A work order reserves a part; it cannot over-reserve; closing the order uses it up once and keeps the history.
6. Another tenant sees none of it.
"""
from __future__ import annotations

import csv
import io
import os
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
SCOPES = frozenset({"plant:read", "plant:write", "inventory:write"})
SRC = "https://vendor.example/lifecycle/PN-OLD"


def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    container = None
    if not url:
        try:
            from testcontainers.postgres import PostgresContainer
        except ImportError:
            pytest.skip("testcontainers not installed and STORE_TEST_DATABASE_URL not set")
        try:
            container = PostgresContainer("pgvector/pgvector:pg16")
            container.start()
        except Exception as e:
            pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.spare_stock')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:
                files = [MIGRATIONS / "0198_spares_per_line.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container is not None:
        container.stop()


def test_spares_for_each_line(engine, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from store import lines, machines, plants, tenant_session

    from api.core.auth import Principal
    from api.core.errors import ErrorMiddleware, install_error_handlers
    from api.routes import spares_book

    with engine.begin() as conn:
        tenants, users = [], []
        for name in ("Spares Co (synthetic)", "Other Co (synthetic)"):
            t = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            u = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"), {"t": t, "u": u})
            tenants.append(t), users.append(u)
        # a confirmed lifecycle record: PN-OLD is discontinued
        mf = conn.execute(text("insert into manufacturer (name) values ('Rockwell Automation') returning id")).scalar_one()
        cp = conn.execute(text("insert into catalog_part (manufacturer_id, catalog_number) values (:m, 'PN-OLD') returning id"),
                          {"m": mf}).scalar_one()
        conn.execute(text("insert into lifecycle_record (catalog_part_id, status, source_url) values (:c, 'discontinued', :u)"),
                     {"c": cp, "u": SRC})

    with tenant_session(engine, tenants[0], users[0]) as s:
        plant = plants.create(s, "Plant 1")
        line = lines.create(s, plant.id, "Capping line")
        capper = machines.create(s, line.id, "Capper 1", criticality=5)
        labeler = machines.create(s, line.id, "Labeler 1", criticality=2)

    who = {"p": None}
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(ErrorMiddleware)
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    for route in spares_book.router.routes:
        for dep in getattr(getattr(route, "dependant", None), "dependencies", []):
            if dep.name == "principal":
                app.dependency_overrides[dep.call] = lambda: who["p"]
    app.include_router(spares_book.router)
    c = TestClient(app, raise_server_exceptions=False)

    def as_(i):
        who["p"] = Principal(kind="user", user_id=str(users[i]), tenant_id=str(tenants[i]), scopes=SCOPES)
        return c

    me = as_(0)
    # 1. parts lists
    r = me.post(f"/machines/{capper.id}/parts", json={"catalog_number": "PN-OLD", "vendor": "Rockwell Automation",
                                                      "qty_installed": 2, "critical": True})
    assert r.status_code == 201 and r.json()["critical"] is True
    me.post(f"/machines/{capper.id}/parts", json={"catalog_number": "1756-L61/B", "critical": True})
    # accepting a recommendation is the same call with its source named
    rec = me.post(f"/machines/{capper.id}/parts", json={"catalog_number": "BRG-6204", "source": "recommendation"})
    assert rec.json()["source"] == "recommendation" and rec.json()["critical"] is False
    parts_csv = b"part_number,vendor,qty,critical\nBRG-6204,SKF,4,yes\n,SKF,1,no\nSENSOR-9,Pepperl+Fuchs,x,no\n"
    imp = me.post(f"/machines/{labeler.id}/parts/import", files={"file": ("labeler.csv", parts_csv, "text/csv")}).json()
    assert imp["written"] == 1 and [x["row"] for x in imp["rejected"]] == [3, 4]
    assert me.post(f"/machines/{labeler.id}/parts/import", files={"file": ("x.txt", b"a", "text/plain")}).status_code == 415
    used = me.get(f"/plants/{plant.id}/spares/where-used", params={"catalog_number": "brg-6204"}).json()
    assert {(u["machine_name"], u["line_name"], u["qty_installed"]) for u in used} == {
        ("Capper 1", "Capping line", 1), ("Labeler 1", "Capping line", 4)}

    # 2. stock
    stock_csv = (b"Part Number,On Hand,Min,Max,Bin,Unit Cost,Lead Time Days\n"
                 b"BRG-6204,1,3,8,B-12,14.50,5\n1756-L61/B,0,1,2,A-01,,120\n=EVIL(),1,0,0,Z,,\n")
    got = me.post(f"/plants/{plant.id}/spares/stock/import", files={"file": ("stock.csv", stock_csv, "text/csv")}).json()
    assert got["written"] == 3 and got["rejected"] == []
    st = {x["catalog_number"]: x for x in me.get(f"/plants/{plant.id}/spares/stock").json()}
    assert st["BRG-6204"]["bin"] == "B-12" and st["BRG-6204"]["low"] and st["BRG-6204"]["reorder_qty"] == 7
    counted = me.put(f"/plants/{plant.id}/spares/stock", json={"catalog_number": "BRG-6204", "on_hand": 2}).json()
    assert counted["on_hand"] == 2 and counted["min_qty"] == 3 and counted["reorder_qty"] == 6
    assert me.put(f"/plants/{plant.id}/spares/stock", json={"catalog_number": "BRG-6204", "max_qty": 1}).status_code == 422

    # 3. coverage: critical parts are PN-OLD, 1756-L61/B (capper, A machine) and BRG-6204 (labeler, critical yes)
    cov = me.get(f"/lines/{line.id}/spares/coverage").json()
    assert (cov["covered"], cov["total"]) == (0, 3)
    names = [g["catalog_number"] for g in cov["gaps"]]
    assert names[0] == "PN-OLD"                                   # criticality 5 and discontinued ranks first
    first = cov["gaps"][0]
    assert first["lifecycle_status"] == "discontinued" and any(SRC in x for x in first["reasons"])
    assert all("(source:" in x for g in cov["gaps"] for x in g["reasons"])
    lead = next(g for g in cov["gaps"] if g["catalog_number"] == "1756-L61/B")
    assert lead["lead_time_days"] == 120

    # 4. low stock + CSV for purchasing
    low = me.get(f"/plants/{plant.id}/spares/low-stock").json()
    assert {x["catalog_number"] for x in low} == {"1756-L61/B", "BRG-6204"}   # PN-OLD has no stock row, so no minimum
    body = me.get(f"/plants/{plant.id}/spares/low-stock.csv")
    assert body.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(body.text)))
    bearing = next(r for r in rows if r["catalog_number"] == "BRG-6204")
    assert bearing["reorder_qty"] == "6" and bearing["bin"] == "B-12"

    # 5. reserve on a work order
    sid = st["BRG-6204"]["id"]
    ok = me.post(f"/spares/stock/{sid}/reserve", json={"work_order_ref": "WO-1048", "qty": 2})
    assert ok.status_code == 201 and ok.json()["status"] == "reserved"
    over = me.post(f"/spares/stock/{sid}/reserve", json={"work_order_ref": "WO-1049", "qty": 1})
    assert over.status_code == 422 and "only 0 available" in over.text
    assert next(x for x in me.get(f"/plants/{plant.id}/spares/stock").json() if x["id"] == sid)["available"] == 0
    assert len(me.get("/work-orders/WO-1048/spares").json()) == 1
    closed = me.post("/work-orders/WO-1048/spares/close").json()
    assert [x["status"] for x in closed] == ["consumed"]
    assert me.post("/work-orders/WO-1048/spares/close").json() == []              # twice takes nothing more
    after = next(x for x in me.get(f"/plants/{plant.id}/spares/stock").json() if x["id"] == sid)
    assert (after["on_hand"], after["reserved"]) == (0, 0)
    kinds = [m["kind"] for m in me.get(f"/spares/stock/{sid}/movements").json()]
    assert kinds[:2] == ["consume", "reserve"] and "import" in kinds and "count" in kinds   # history kept
    rel = me.post(f"/spares/stock/{st['1756-L61/B']['id']}/reserve", json={"work_order_ref": "WO-7", "qty": 1})
    assert rel.status_code == 422                                                 # none on hand to reserve

    # 6. another tenant sees none of it
    other = as_(1)
    assert other.get(f"/machines/{capper.id}/parts").status_code == 404
    assert other.get(f"/plants/{plant.id}/spares/stock").status_code == 404
    assert other.get("/work-orders/WO-1048/spares").json() == []
    assert other.post(f"/spares/stock/{sid}/reserve", json={"work_order_ref": "WO-1", "qty": 1}).status_code == 404
