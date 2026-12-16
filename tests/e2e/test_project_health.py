"""E2E (brief 238): a project reports itself. A waiting ticket on a milestone makes it at risk with a written reason; the
Monday job drafts the week from facts; a person edits and posts it; closing without a measured result needs a reason.

Real Postgres via STORE_TEST_DATABASE_URL (skips otherwise). No LLM, no network, synthetic data.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
WRITE = frozenset({"plant:read", "plant:write"})
NOW = datetime(2027, 1, 11, 9, 0, tzinfo=timezone.utc)      # a Monday


def _psycopg(url: str) -> str:
    for prefix in ("postgresql+psycopg2://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get("STORE_TEST_DATABASE_URL")
    if not url:
        pytest.skip("STORE_TEST_DATABASE_URL not set")
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_a_project_reports_itself(engine, monkeypatch):
    from api.routes import project_board, project_health, projects
    from store import lines, plants, tenant_session
    from store import tickets as tk
    from v3_harness import make_client, principal
    from worker.jobs_project_health import draft_all

    with engine.begin() as conn:
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                           {"n": f"Health {uuid.uuid4().hex[:6]}"}).scalar_one()
        uid = uuid.uuid4()
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    me = (uid, "Erin Walsh")
    with tenant_session(engine, str(tid), str(uid)) as s:
        plant = plants.create(s, "Lakeside")
        line = lines.create(s, plant.id, "Filler 1")
        ticket = tk.create(s, plant.id, title="Fit the new guide rail", by=me, owner=me, line_id=line.id,
                           due_on=date(2027, 1, 20))
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(project_board.router, projects.router, project_health.router)
    c.app.dependency_overrides[projects.get_projects_now] = lambda: NOW
    who.current = principal(tenant=str(tid), user=str(uid), scopes=WRITE)

    pid = c.post(f"/lines/{line.id}/projects", json={
        "title": "Rail change", "kind": "improvement", "owner_name": "Erin Walsh", "status": "planned",
        "due_date": "2027-02-28"}).json()["id"]
    ms = c.post(f"/projects/{pid}/milestones", json={"title": "Trial starts", "due_date": "2027-01-15"}).json()
    item = c.post(f"/projects/{pid}/items", json={"ticket_id": str(ticket["id"])}).json()
    assert c.put(f"/project-items/{item['id']}", json={"milestone_id": ms["milestones"][0]["id"]}).status_code == 200

    got = c.get("/project-health", params={"ids": [pid]}).json()["items"][0]
    assert got["health"] == "at_risk" and "blocks \"Trial starts\"" in got["reason"]
    assert got["next_milestone"]["title"] == "Trial starts" and got["kpi"] is None

    draft_all(engine, at=NOW)
    update = c.get(f"/projects/{pid}/weekly-update").json()["update"]
    assert update["week_start"] == "2027-01-11" and update["posted_at"] is None
    assert "Week of 2027-01-04: at risk." in update["body"] and "Next milestone: Trial starts" in update["body"]
    edited = c.put(f"/projects/{pid}/weekly-update", json={
        "week_start": "2027-01-11", "health": "at_risk", "body": update["body"] + "\nRail due Friday."})
    assert edited.status_code == 200 and edited.json()["edited"]
    post = {"week_start": "2027-01-11", "author_name": "Erin Walsh"}
    assert c.post(f"/projects/{pid}/weekly-update/post", json=post).json()["posted_at"]
    assert c.post(f"/projects/{pid}/weekly-update/post", json=post).status_code == 422      # once
    assert "Rail due Friday." in c.get(f"/projects/{pid}/board").json()["posts"][0]["note"]

    refused = c.post(f"/projects/{pid}/status", json={"status": "done"})
    assert refused.status_code == 409 and c.get(f"/projects/{pid}").json()["status"] == "planned"
    closed = c.post(f"/projects/{pid}/status", json={"status": "done",
                                                     "no_result_reason": "No production data on this line yet"})
    assert closed.status_code == 200
    assert "No measurable result: No production data" in closed.json()["updates"][0]["body"]
    assert c.get("/project-health", params={"ids": [pid]}).json()["items"][0]["health"] is None
