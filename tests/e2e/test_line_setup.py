"""E2E (brief 196): add a line step by step -> stations in flow order -> machines per station -> finish, then the rest
of the app sees the same machines (the existing machines API), and renaming or reordering stations keeps every
machine, so history, stops and work orders stay attached to them. A second tenant sees none of it.

Real Postgres via STORE_TEST_DATABASE_URL (one fresh database per module, see conftest.py); skips without it.
No network, no LLM. Nothing is written to a PLC, MES or CMMS."""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
WRITE = frozenset({"plant:read", "plant:write"})


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
    from store import make_engine

    eng = make_engine(url)
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
        for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
            raw.execute(f.read_text(encoding="utf-8"))
        raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
        tenants = {}
        for n in ("a", "b"):
            t = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"E2E setup {n}"}).scalar_one()
            u = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"), {"t": t, "u": u})
            tenants[n] = (str(t), str(u))
    eng.tenants = tenants
    yield eng
    eng.dispose()


def test_create_line_stations_machines_finish_then_the_app_sees_it(engine, monkeypatch):
    from api.routes import line_setup, machines
    from store import plants, tenant_session
    from v3_harness import make_client, principal

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(line_setup.router, machines.router)
    t, u = engine.tenants["a"]
    who.current = principal(tenant=t, user=u, scopes=WRITE)
    with tenant_session(engine, t, u) as s:
        plant = plants.create(s, "E2E plant")

    lid = c.post(f"/plants/{plant.id}/lines/setup", json={"name": "Line 9"}).json()["line_id"]
    c.put(f"/lines/{lid}/setup/basics", json={"products": ["Water"], "shift_pattern": "2x8", "ideal_rate_per_min": 500, "step": 2})
    st = c.put(f"/lines/{lid}/setup/stations", json={"stations": [{"name": "Filler", "is_bottleneck": True}, {"name": "Capper"}], "step": 3}).json()["stations"]
    filler, capper = st[0]["id"], st[1]["id"]
    ids = [c.post(f"/lines/{lid}/setup/machines", json={"name": n, "station_id": sid, "vendor": "Siemens", "model": "S7",
                                                        "criticality_class": "B"}).json()["id"]
           for n, sid in (("Filler 1", filler), ("Filler 2", filler), ("Capper 1", capper))]

    # the existing machines API (what every other page reads) sees the same machines
    listed = c.get(f"/lines/{lid}/machines").json()["items"]
    assert sorted(m["id"] for m in listed) == sorted(ids)
    assert {m["oem"] for m in listed} == {"Siemens"} and {m["criticality"] for m in listed} == {3}

    # renaming and reordering stations keeps every machine (history, stops and work orders hang on the machine id)
    c.put(f"/lines/{lid}/setup/stations", json={"stations": [{"id": capper, "name": "Capper (new)"}, {"id": filler, "name": "Filler", "is_bottleneck": True}]})
    again = c.get(f"/lines/{lid}/setup").json()
    assert [s["name"] for s in again["stations"]] == ["Capper (new)", "Filler"]
    assert sorted(m["id"] for s in again["stations"] for m in s["machines"]) == sorted(ids)
    assert sorted(m["id"] for m in c.get(f"/lines/{lid}/machines").json()["items"]) == sorted(ids)

    assert c.post(f"/lines/{lid}/setup/finish").json()["finished_at"] is not None

    # another company sees nothing
    tb, ub = engine.tenants["b"]
    who.current = principal(tenant=tb, user=ub, scopes=WRITE)
    assert c.get(f"/lines/{lid}/setup").status_code == 404
    assert c.get(f"/lines/{lid}/machines").status_code == 404
