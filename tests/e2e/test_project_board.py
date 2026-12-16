"""E2E (brief 201): a planned-shutdown project across two lines is planned as a board. An engineer creates the project,
sets up the shutdown template's statuses (a WIP limit on one), adds tickets from two lines and draft items, moves cards,
dates the timeline, saves a view, posts a status update, then marks the project done: the measured result of brief 124
says "not enough data" instead of inventing a number (no MES rows here). A ticket shows the project it is in; deleting
the project leaves the ticket; another company sees none of it; a read-only key cannot change anything.

Real Postgres via STORE_TEST_DATABASE_URL or a testcontainer (skips otherwise). The routes are the real
``api.routes.project_board`` and ``api.routes.projects`` on a local app (the lead registers them in api.main).
No LLM, no network, synthetic data.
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
MIGRATIONS = ROOT / "db" / "migrations"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})
NOW = datetime(2027, 1, 12, 9, 0, tzinfo=timezone.utc)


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
        except Exception as e:  # docker missing, daemon down, image pull blocked...
            pytest.skip(f"Docker unavailable for Postgres testcontainer: {type(e).__name__}: {e}")
        url = container.get_connection_url()
    from store import make_engine

    eng = make_engine(_psycopg(url))
    with eng.begin() as conn:
        raw = conn.connection.driver_connection
        if raw.execute("select to_regclass('public.project_item')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted(MIGRATIONS.glob("0*_*.sql"))
            else:
                files = [MIGRATIONS / "0201_project_board.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()
    if container:
        container.stop()


@pytest.fixture
def plant(engine, monkeypatch):
    from api.routes import project_board as board_routes
    from api.routes import projects as project_routes
    from store import lines, plants, tenant_session
    from store import tickets as tk
    from v3_harness import make_client, principal

    ids: dict = {}
    with engine.begin() as conn:
        for key in ("a", "b"):
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                               {"n": f"Board E2E {key} {uuid.uuid4().hex[:6]}"}).scalar_one()
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"), {"t": tid, "u": uid})
            ids[key] = (str(tid), str(uid))
    with tenant_session(engine, *ids["a"]) as s:
        p = plants.create(s, "Lakeside")
        l1, l2 = lines.create(s, p.id, "Filler 1"), lines.create(s, p.id, "Packaging 2")
        me = (uuid.UUID(ids["a"][1]), "Erin Walsh")
        t1 = tk.create(s, p.id, title="Replace guard on filler", by=me, owner=me, line_id=l1.id, due_on=date(2027, 1, 13))
        t2 = tk.create(s, p.id, title="Re-torque case wrapper frame", by=me, owner=me, line_id=l2.id, due_on=date(2027, 1, 14))
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(board_routes.router, project_routes.router)
    c.app.dependency_overrides[project_routes.get_projects_now] = lambda: NOW
    who.current = principal(tenant=ids["a"][0], user=ids["a"][1], scopes=WRITE)
    return {"c": c, "who": who, "ids": ids, "l1": str(l1.id), "l2": str(l2.id), "t1": str(t1["id"]), "t2": str(t2["id"]), "principal": principal}


def test_plan_a_plant_wide_shutdown_as_a_board(plant):
    c = plant["c"]
    made = c.post(f"/lines/{plant['l1']}/projects", json={"title": "Annual shutdown 2027", "kind": "retrofit", "owner_name": "Erin Walsh",
                                                          "start_date": "2027-01-11", "due_date": "2027-01-17", "status": "planned"})
    assert made.status_code == 201, made.text
    pid = made.json()["id"]
    c.post(f"/projects/{pid}/milestones", json={"title": "Shutdown starts", "due_date": "2027-01-11"})
    c.post(f"/projects/{pid}/milestones", json={"title": "Restart", "due_date": "2027-01-17"})

    # the shutdown template's board: plant-wide on both lines, a WIP limit, a shaded window, a custom field
    put = c.put(f"/projects/{pid}/board", json={"goal": "Back up Monday the 18th", "board": {
        "template": "shutdown", "scope": "plant", "line_ids": [plant["l1"], plant["l2"]],
        "statuses": [{"key": "planned", "label": "Planned"}, {"key": "in_progress", "label": "In progress", "wip": 2},
                     {"key": "blocked", "label": "Blocked"}, {"key": "done", "label": "Done", "done": True}],
        "fields": [{"id": "contractor", "name": "Contractor", "type": "text"}],
        "windows": [{"start": "2027-01-11", "end": "2027-01-17", "label": "Shutdown window"}]}})
    assert put.status_code == 200 and put.json()["board"]["scope"] == "plant"

    # tickets from both lines and two drafts
    both = c.post(f"/projects/{pid}/items/tickets", json={"ticket_ids": [plant["t1"], plant["t2"]]}).json()
    assert [i["title"] for i in both] == ["Replace guard on filler", "Re-torque case wrapper frame"] and both[0]["due_on"] == "2027-01-13"
    lockout = c.post(f"/projects/{pid}/items", json={"title": "Lockout/tagout sign-off", "estimate_h": 2, "cost": 0, "start_on": "2027-01-08", "due_on": "2027-01-10"}).json()
    crane = c.post(f"/projects/{pid}/items", json={"title": "Book the crane", "cost": 2500, "custom": {"contractor": "Lift-Co"}}).json()

    # move on the board: the WIP limit is a signal, not a lock
    for item in (both[0], both[1], crane):
        assert c.post(f"/project-items/{item['id']}/move", json={"status": "in_progress"}).json()["status"] == "in_progress"
    board = c.get(f"/projects/{pid}/board").json()
    in_progress = [i for i in board["items"] if i["status"] == "in_progress"]
    assert len(in_progress) == 3 > board["board"]["statuses"][1]["wip"]
    c.post(f"/project-items/{crane['id']}/move", json={"status": "in_progress", "before_id": both[0]["id"]})
    assert [i["id"] for i in c.get(f"/projects/{pid}/board").json()["items"] if i["status"] == "in_progress"][0] == crane["id"]

    # timeline dates: drag a bar = both dates move by the same days
    moved = c.put(f"/project-items/{lockout['id']}", json={"start_on": "2027-01-09", "due_on": "2027-01-11"}).json()
    assert (moved["start_on"], moved["due_on"]) == ("2027-01-09", "2027-01-11")
    assert c.put(f"/project-items/{lockout['id']}", json={"due_on": "2027-01-01"}).status_code == 422     # before its start

    # a saved view and a status update; the ticket shows its project and its status in it
    v = c.post(f"/projects/{pid}/views", json={"name": "Plan by week", "layout": "timeline", "config": {"scale": "week"}}).json()
    assert c.get(f"/projects/{pid}/board").json()["views"][0]["id"] == v["id"]
    c.post(f"/projects/{pid}/status-posts", json={"health": "at_risk", "note": "Crane confirmed for the 12th only", "author_name": "Erin Walsh"})
    assert c.get(f"/tickets/{plant['t1']}/projects").json() == [{"project_id": pid, "title": "Annual shutdown 2027", "status": "in_progress", "status_label": "In progress"}]

    # done: brief 124's result check runs; with no MES data it says so instead of inventing a number
    done = c.post(f"/projects/{pid}/status", json={"status": "done", "completed_on": "2027-01-12",
                                                 "no_result_reason": "No MES data on these lines yet"})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "done" and done.json()["result"]["impact"]["label"] == "not_enough_data"
    assert c.get(f"/projects/{pid}/board").json()["posts"][0]["health"] == "at_risk"

    # deleting the project leaves the tickets; their project reference clears
    assert c.delete(f"/projects/{pid}").status_code == 204
    assert c.get(f"/tickets/{plant['t1']}/projects").json() == []
    from api.db import tenant_db
    with tenant_db(plant["who"].current) as s:
        assert s.conn.execute(text("select project_id from ticket where id = :t"), {"t": plant["t1"]}).scalar_one() is None


def test_other_company_and_read_only(plant):
    c, who, ids, principal = plant["c"], plant["who"], plant["ids"], plant["principal"]
    pid = c.post(f"/lines/{plant['l1']}/projects", json={"title": "Secret", "kind": "npi", "owner_name": "E"}).json()["id"]
    c.post(f"/projects/{pid}/items", json={"title": "Private work"})
    who.current = principal(tenant=ids["b"][0], user=ids["b"][1], scopes=WRITE)
    assert c.get(f"/projects/{pid}/board").status_code == 404
    assert c.post(f"/projects/{pid}/items/tickets", json={"ticket_ids": [plant["t1"]]}).status_code == 404
    assert c.post(f"/projects/{pid}/status-posts", json={"health": "on_track", "author_name": "X"}).status_code == 404
    who.current = principal(tenant=ids["a"][0], user=ids["a"][1], scopes=READ)
    assert len(c.get(f"/projects/{pid}/board").json()["items"]) == 1
    assert c.post(f"/projects/{pid}/items", json={"title": "x"}).status_code == 403
    assert c.post(f"/projects/{pid}/views", json={"name": "x", "layout": "board"}).status_code == 403
