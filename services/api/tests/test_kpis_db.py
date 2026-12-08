"""KPI routes on a real Postgres (migrations through 0019, RLS): store.kpis + rules.kpi end to end.

Needs STORE_TEST_DATABASE_URL pointing at a throwaway database; skips otherwise.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[3]
FIX = REPO / "packages" / "parser" / "tests" / "fixtures"
END = "2026-12-01T00:00:00Z"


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
        if raw.execute("select to_regclass('public.downtime_event')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:  # a database another suite migrated before 0019 existed
                files = [REPO / "db" / "migrations" / "0019_production_events.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture(scope="module")
def tenants(engine):
    out = []
    with engine.begin() as conn:
        for name in ("KPI Tenant A", "KPI Tenant B"):
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": name}).scalar_one()
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            out.append((str(tid), str(uid)))
    return out


@pytest.fixture(scope="module")
def plant(engine, tenants):
    from store import lines, machines, plants, tenant_session

    tid, uid = tenants[0]
    with tenant_session(engine, tid, uid) as s:
        line = lines.create(s, plants.create(s, "Plant 1").id, "Filler line 1")
        filler = machines.create(s, line.id, "Filler PLC cell")
        press = machines.create(s, line.id, "Cap press")
        s.conn.execute(text("update machine set external_id = 'CAP-PRESS-01' where id = :id"), {"id": press.id})
    return {"line": line.id, "filler": filler.id, "press": press.id}


@pytest.fixture
def client(engine, tenants, monkeypatch):
    from v3_harness import make_client, principal

    from api.routes import kpis

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(kpis.router)
    who.current = principal(tenant=tenants[0][0], user=tenants[0][1])
    return c, who


def test_import_kpis_summary_and_rls(client, plant, tenants):
    c, who = client
    for name in ("mes_downtime_generic.csv", "mes_production_generic.csv"):
        r = c.post("/kpis/import", files={"file": (name, (FIX / name).read_bytes(), "text/csv")})
        assert r.status_code == 200, r.text
    k = c.get(f"/lines/{plant['line']}/kpis", params={"end": END, "days": 1})
    assert k.status_code == 200, k.text
    k = k.json()
    assert k["line"]["name"] == "Filler line 1"
    assert k["current"]["inputs"]["unplanned_downtime_minutes"] == 37
    assert k["current"]["oee"] == pytest.approx(21400 * 3 / 60 / 1410)
    assert [p["machine_name"] for p in k["pareto_machine"]] == ["Filler PLC cell", "Cap press"]
    assert k["top_losses"][0]["machine_id"] == str(plant["filler"]) and k["top_losses"][0]["risk_score"] is None
    s = c.get("/kpis/summary", params={"end": END}).json()
    assert s["has_data"] and s["top_loss"]["line_name"] == "Filler line 1"

    from v3_harness import principal
    who.current = principal(tenant=tenants[1][0], user=tenants[1][1])
    assert c.get(f"/lines/{plant['line']}/kpis", params={"end": END}).status_code == 404
    assert c.get("/kpis/summary", params={"end": END}).json()["has_data"] is False
