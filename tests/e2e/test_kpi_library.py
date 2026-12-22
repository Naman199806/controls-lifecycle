"""E2E (brief 224) on a real Postgres: imported counts, stops, tickets, a PLC-free plant and a launch project -> the
worker computes every KPI per owner -> the API shows definition, status and trend -> an admin builds a custom KPI.

A KPI without data says "no data yet"; running the worker again changes nothing; a plain member cannot create a custom
KPI; another company sees none of it. Real routes on a local app; no LLM, no network, synthetic data. Skips without a
database."""
from __future__ import annotations

import importlib.util
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

from store import kpi_values, lines, machines, plants, tenant_session
from worker import jobs_kpi_library as job

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
_spec = importlib.util.spec_from_file_location("store_db_fixtures", ROOT / "packages" / "store" / "tests" / "conftest.py")
_fx = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fx)

SCOPES = frozenset({"plant:read", "plant:write"})


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global NOW, YESTERDAY
    NOW = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    YESTERDAY = (NOW - timedelta(days=1)).replace(hour=6)


# module scoped: tests/e2e/conftest.py gives each module its own empty database
@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    yield from _fx.engine.__wrapped__(_fx._psycopg_url(url))


@pytest.fixture(scope="module")
def world(engine):
    a, b = _fx.tenants.__wrapped__(engine)
    member = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": member})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": a.tenant_id, "u": member})
    with tenant_session(engine, a.tenant_id, a.user_id) as s:
        p = plants.create(s, "North plant")
        ln = lines.create(s, p.id, "Line 1")
        m = machines.create(s, ln.id, "Filler", downtime_cost_per_hour=600)
    start = YESTERDAY
    with engine.begin() as conn:
        conn.execute(text("insert into production_run (tenant_id, line_id, natural_key, started_at, ended_at, "
                          "good_count, scrap_count, ideal_cycle_seconds) values (:t, :l, 'r1', :a, :b, 900, 100, 20)"),
                     {"t": a.tenant_id, "l": ln.id, "a": start, "b": start + timedelta(hours=8)})
        conn.execute(text("insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, "
                          "ended_at, reason_code, planned, source) values (:t, :l, :m, 's1', :a, :b, 'J', false, "
                          "'file')"),
                     {"t": a.tenant_id, "l": ln.id, "m": m.id, "a": start + timedelta(hours=1),
                      "b": start + timedelta(hours=1, minutes=48)})
    return {"a": a, "b": b, "member": member, "plant": p.id, "line": str(ln.id), "machine": str(m.id)}


@pytest.fixture
def client(engine, monkeypatch):
    from v3_harness import make_client

    from api.routes import kpi_library as routes

    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    return make_client(routes.router)


def _as(who, tenant_id, user_id):
    from v3_harness import principal

    who.current = principal(tenant=str(tenant_id), user=str(user_id), scopes=SCOPES)


def _week(values, key, kind):
    # yesterday may fall in last week: the newest week that has a value
    return [v for v in values if v["kpi_key"] == key and v["owner_kind"] == kind]


def test_worker_computes_and_the_library_shows_it(engine, world, client):
    c, who = client
    a = world["a"]
    first = job.refresh_all(engine, now=NOW)
    assert first["failed"] == 0 and first["values"] > 0
    assert job.refresh_all(engine, now=NOW)["values"] == first["values"]          # running again changes nothing

    _as(who, a.tenant_id, a.user_id)
    lib = c.get("/kpi-library").json()
    by = {k["key"]: k for k in lib["kpis"]}
    assert by["oee"]["counts"]["live"] >= 1 and by["units_per_labour_hour"]["counts"]["live"] == 0
    detail = c.get("/kpi-library/availability", params={"owner_id": world["line"]}).json()
    assert "ISO 22400-2" in detail["kpi"]["source"]
    got = [v for v in detail["trend"] if v["value"] is not None]
    assert got and got[-1]["value"] == pytest.approx((480 - 48) / 480 * 100, abs=0.01)
    empty = c.get("/kpi-library/customer_complaints").json()["owners"]
    assert empty and all(v["status"] == "no_data" and v["value"] is None and v["feed_hint"] for v in empty)
    cost = _week(c.get("/kpi-library/cost_of_downtime").json()["owners"], "cost_of_downtime", "department")
    assert any(v["value"] == pytest.approx(480) for v in cost)                    # 48 min x 600 per hour

    with tenant_session(engine, a.tenant_id, a.user_id) as s:
        series = kpi_values.kpi_series(s, "mttr", "machine", world["machine"])
    assert [v.value for v in series if v.value is not None] == [48]


def test_custom_kpi_preview_save_and_permissions(engine, world, client):
    c, who = client
    a = world["a"]
    body = {"name": "Scrap per good unit", "definition": "Scrapped units for each good unit.",
            "department_key": "quality", "direction": "down", "op": "ratio", "measures": ["scrap_count", "good_count"]}
    _as(who, a.tenant_id, world["member"])
    assert c.post("/kpi-library/custom", json=body).status_code == 403
    _as(who, a.tenant_id, a.user_id)
    assert c.post("/kpi-library/custom/preview", json=body).status_code == 200
    made = c.post("/kpi-library/custom", json=body)
    assert made.status_code == 201, made.text
    key = made.json()["key"]
    values = [v["value"] for v in c.get(f"/kpi-library/{key}").json()["trend"] if v["value"] is not None]
    assert values == [pytest.approx(100 / 900, abs=0.001)]
    assert c.delete(f"/kpi-library/custom/{key}").status_code == 204
    assert c.get(f"/kpi-library/{key}").status_code == 404


def test_another_company_sees_nothing(world, client):
    c, who = client
    b = world["b"]
    _as(who, b.tenant_id, b.user_id)
    assert c.get("/kpi-library/oee").json()["owners"] == []
    assert c.get("/me/kpis").json() == []
