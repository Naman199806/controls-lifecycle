"""Engineering projects routes (brief 124): validation and mapping without a database; the flow with RLS on a real
Postgres (skips without STORE_TEST_DATABASE_URL). The router is not registered in api.main yet (lead-owned)."""
from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as N

import pytest
from sqlalchemy import text

from api.routes import projects as routes

REPO = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 12, 8, 9, tzinfo=timezone.utc)
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})


# ---- without a database -----------------------------------------------------------------------------

def test_validation():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=WRITE)
    lid = uuid.uuid4()
    ok = {"title": "Retrofit", "kind": "retrofit", "owner_name": "Erin"}
    assert c.post(f"/lines/{lid}/projects", json={**ok, "kind": "hobby"}).status_code == 422
    assert c.post(f"/lines/{lid}/projects", json={**ok, "title": ""}).status_code == 422
    assert c.post(f"/lines/{lid}/projects", json={**ok, "budget": -5}).status_code == 422
    assert c.post(f"/lines/{lid}/projects", json={**ok, "kpi": "mtbf"}).status_code == 422
    assert c.post(f"/lines/{lid}/projects", json={**ok, "status": "done"}).status_code == 422    # done has its own call
    assert c.post(f"/lines/{lid}/projects", json={**ok, "kpi_target": 500}).status_code == 422
    pid = uuid.uuid4()
    assert c.post(f"/projects/{pid}/status", json={"status": "finished"}).status_code == 422
    assert c.post(f"/projects/{pid}/links", json={"kind": "poem", "ref_id": str(uuid.uuid4())}).status_code == 422
    assert c.post(f"/projects/{pid}/updates", json={"kind": "status", "body": "x"}).status_code == 422
    assert c.put(f"/projects/{pid}", json={"title": None}).status_code == 422
    assert c.get(f"/lines/{lid}/projects", params={"limit": 0}).status_code == 422
    who.current = principal(scopes=READ)
    assert c.post(f"/lines/{lid}/projects", json=ok).status_code == 403
    assert c.delete(f"/projects/{pid}").status_code == 403


def test_project_out_flags_overdue_and_over_budget():
    base = dict(id=uuid.uuid4(), line_id=uuid.uuid4(), line_name="L", title="t", description="", kind="capex",
                owner_name="E", sponsor=None, status="in_progress", start_date=None, due_date=date(2026, 12, 1),
                budget=Decimal("100"), actual_cost=Decimal("120"), kpi="oee", kpi_baseline=None, kpi_target=None,
                machine_ids=[], completed_on=None, result=None, result_version=None, created_at=NOW, updated_at=NOW)
    out = routes.project_out(N(**base), date(2026, 12, 8))
    assert out.overdue and out.over_budget and out.result_headline is None
    done = routes.project_out(N(**{**base, "status": "done", "actual_cost": Decimal("90")}), date(2026, 12, 8))
    assert not done.overdue and not done.over_budget


# ---- on a real database -----------------------------------------------------------------------------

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
        if raw.execute("select to_regclass('public.project')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / n for n in ("0054_projects.sql", "0238_project_health.sql")]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def world(engine, monkeypatch):
    from store import lines, plants, tenant_session
    from v3_harness import make_client, principal

    ids = {}
    with engine.begin() as conn:
        for key in ("a", "b"):
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                               {"n": f"Projects routes {key} {uuid.uuid4().hex[:6]}"}).scalar_one()
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            ids[key] = (str(tid), str(uid))
    with tenant_session(engine, *ids["a"]) as s:
        line = lines.create(s, plants.create(s, "Plant").id, "Line 1")
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_projects_now] = lambda: NOW
    who.current = principal(tenant=ids["a"][0], user=ids["a"][1], scopes=WRITE)
    return c, who, ids, str(line.id)


def test_crud_milestones_overdue_and_delete(world):
    c, who, ids, line = world
    made = c.post(f"/lines/{line}/projects", json={"title": "Guard", "kind": "quick_fix", "owner_name": "Erin",
                                                   "due_date": "2026-12-01", "budget": 1000, "actual_cost": 1200})
    assert made.status_code == 201, made.text
    p = made.json()
    assert p["overdue"] is True and p["over_budget"] is True and p["status"] == "idea"
    m = c.post(f"/projects/{p['id']}/milestones", json={"title": "Order", "due_date": "2026-12-02"}).json()
    assert m["milestones"][0]["overdue"] is True
    assert c.put(f"/project-milestones/{m['milestones'][0]['id']}", json={"done_on": "2026-12-03"}).json()[
        "milestones"][0]["overdue"] is False
    assert c.put(f"/projects/{p['id']}", json={"due_date": "2026-11-01", "start_date": "2026-12-01"}).status_code == 422
    assert c.post(f"/projects/{p['id']}/status", json={"status": "done", "completed_on": "2026-12-20"}).status_code == 422
    planned = c.post(f"/projects/{p['id']}/status", json={"status": "planned"}).json()
    assert planned["status"] == "planned" and planned["updates"][0]["body"] == "Status set to planned."
    assert c.delete(f"/project-milestones/{m['milestones'][0]['id']}").json()["milestones"] == []
    assert c.delete(f"/project-milestones/{uuid.uuid4()}").status_code == 404
    assert c.delete(f"/projects/{p['id']}").status_code == 204
    assert c.get(f"/projects/{p['id']}").status_code == 404
    assert c.delete(f"/projects/{p['id']}").status_code == 404


def test_cursor_and_other_tenant(world):
    from v3_harness import principal
    c, who, ids, line = world
    for i in range(3):
        c.post(f"/lines/{line}/projects", json={"title": f"P{i}", "kind": "npi", "owner_name": "E"})
    first = c.get(f"/lines/{line}/projects", params={"limit": 2}).json()
    assert len(first["items"]) == 2 and first["next_cursor"] and first["totals"]["count"] == 3
    second = c.get(f"/lines/{line}/projects", params={"limit": 2, "cursor": first["next_cursor"]}).json()
    assert len(second["items"]) == 1 and second["next_cursor"] is None
    assert c.get(f"/lines/{line}/projects", params={"cursor": "junk"}).status_code == 400
    who.current = principal(tenant=ids["b"][0], user=ids["b"][1], scopes=WRITE)
    assert c.get(f"/lines/{line}/projects").status_code == 404
    assert c.post(f"/lines/{line}/projects", json={"title": "x", "kind": "npi", "owner_name": "E"}).status_code == 404
