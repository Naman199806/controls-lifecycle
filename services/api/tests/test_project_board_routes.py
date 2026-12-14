"""Project board routes (brief 201): validation without a database; the flow with RLS on a real Postgres (skips
without STORE_TEST_DATABASE_URL). The router is not registered in api.main yet (lead-owned)."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from api.routes import project_board as routes
from api.routes import projects as project_routes

REPO = Path(__file__).resolve().parents[3]
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})


def test_validation_without_a_database():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router)
    who.current = principal(scopes=WRITE)
    pid, iid = uuid.uuid4(), uuid.uuid4()
    assert c.post(f"/projects/{pid}/items", json={}).status_code == 422                     # no title, no ticket
    assert c.post(f"/projects/{pid}/items", json={"title": "x", "priority": "asap"}).status_code == 422
    assert c.post(f"/projects/{pid}/items", json={"title": "x", "cost": -1}).status_code == 422
    assert c.post(f"/projects/{pid}/items/tickets", json={"ticket_ids": []}).status_code == 422
    assert c.put(f"/project-items/{iid}", json={"title": None}).status_code == 422
    assert c.post(f"/project-items/{iid}/move", json={"status": ""}).status_code == 422
    assert c.post(f"/projects/{pid}/views", json={"name": "x", "layout": "gantt"}).status_code == 422
    assert c.post(f"/projects/{pid}/status-posts", json={"health": "great", "author_name": "E"}).status_code == 422
    assert c.put(f"/projects/{pid}/board", json={"board": {"statuses": []}}).status_code == 422
    who.current = principal(scopes=READ)
    assert c.post(f"/projects/{pid}/items", json={"title": "x"}).status_code == 403
    assert c.delete(f"/project-items/{iid}").status_code == 403
    assert c.post(f"/projects/{pid}/status-posts", json={"health": "on_track", "author_name": "E"}).status_code == 403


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
        if raw.execute("select to_regclass('public.project_item')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [REPO / "db" / "migrations" / "0201_project_board.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def world(engine, monkeypatch):
    from store import lines, plants, tenant_session
    from store import tickets as tk
    from v3_harness import make_client, principal

    ids = {}
    with engine.begin() as conn:
        for key in ("a", "b"):
            tid = conn.execute(text("insert into tenant (name) values (:n) returning id"),
                               {"n": f"Board routes {key} {uuid.uuid4().hex[:6]}"}).scalar_one()
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": tid, "u": uid})
            ids[key] = (str(tid), str(uid))
    from store import projects as pj
    with tenant_session(engine, *ids["a"]) as s:
        plant = plants.create(s, "Plant")
        line = lines.create(s, plant.id, "Line 1")
        me = (uuid.UUID(ids["a"][1]), "Erin")
        ticket = tk.create(s, plant.id, title="Replace guard", by=me, owner=me, line_id=line.id)
        project = pj.create(s, line.id, title="Shutdown", kind="retrofit", owner_name="Erin")
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router, project_routes.router)
    who.current = principal(tenant=ids["a"][0], user=ids["a"][1], scopes=WRITE)
    return c, who, ids, str(project.id), str(ticket["id"])


def test_board_flow(world):
    c, who, ids, pid, ticket = world
    first = c.get(f"/projects/{pid}/board").json()
    assert [s["key"] for s in first["board"]["statuses"]] == ["todo", "doing", "done"] and first["items"] == []
    put = c.put(f"/projects/{pid}/board", json={"goal": "Back up by Monday", "board": {
        "statuses": [{"key": "todo", "label": "To do"}, {"key": "doing", "label": "Doing", "wip": 2},
                     {"key": "done", "label": "Done", "done": True}],
        "fields": [{"id": "vendor", "name": "Vendor", "type": "text"}], "template": "shutdown"}})
    assert put.status_code == 200 and put.json()["goal"] == "Back up by Monday"
    a = c.post(f"/projects/{pid}/items", json={"title": "Order servo", "estimate_h": 3, "cost": 900,
                                               "custom": {"vendor": "Acme"}})
    assert a.status_code == 201 and a.json()["custom"] == {"vendor": "Acme"}
    t = c.post(f"/projects/{pid}/items", json={"ticket_id": ticket})
    assert t.status_code == 201 and t.json()["title"] == "Replace guard"
    assert c.post(f"/projects/{pid}/items", json={"ticket_id": ticket}).status_code == 422
    assert c.post(f"/projects/{pid}/items/tickets", json={"ticket_ids": [ticket]}).json() == []
    mv = c.post(f"/project-items/{a.json()['id']}/move", json={"status": "doing", "before_id": None})
    assert mv.json()["status"] == "doing"
    assert c.post(f"/project-items/{a.json()['id']}/move", json={"status": "nope"}).status_code == 422
    assert c.put(f"/project-items/{a.json()['id']}", json={"due_on": "2027-01-04", "priority": "high"}).json()["priority"] == "high"
    assert c.put(f"/project-items/{a.json()['id']}", json={"custom": {"nope": 1}}).status_code == 422
    v = c.post(f"/projects/{pid}/views", json={"name": "Timeline", "layout": "timeline", "config": {"scale": "week"}})
    assert v.status_code == 201
    assert c.put(f"/project-views/{v.json()['id']}", json={"name": "Weeks"}).json()["name"] == "Weeks"
    post = c.post(f"/projects/{pid}/status-posts", json={"health": "at_risk", "note": "Crane late", "author_name": "Erin"})
    assert post.status_code == 201
    full = c.get(f"/projects/{pid}/board").json()
    assert len(full["items"]) == 2 and len(full["views"]) == 1 and full["posts"][0]["health"] == "at_risk"
    assert c.get(f"/tickets/{ticket}/projects").json() == [
        {"project_id": pid, "title": "Shutdown", "status": "todo", "status_label": "To do"}]
    assert c.delete(f"/project-items/{t.json()['id']}").status_code == 204
    assert c.delete(f"/project-items/{t.json()['id']}").status_code == 404
    assert c.delete(f"/project-views/{v.json()['id']}").status_code == 204
    assert c.get(f"/projects/{pid}").status_code == 200           # the brief 124 routes still work next to these


def test_other_tenant_and_read_only(world):
    from v3_harness import principal
    c, who, ids, pid, ticket = world
    item = c.post(f"/projects/{pid}/items", json={"title": "Secret"}).json()
    who.current = principal(tenant=ids["a"][0], user=ids["a"][1], scopes=READ)
    assert c.get(f"/projects/{pid}/board").status_code == 200
    assert c.post(f"/projects/{pid}/items", json={"title": "x"}).status_code == 403
    who.current = principal(tenant=ids["b"][0], user=ids["b"][1], scopes=WRITE)
    assert c.get(f"/projects/{pid}/board").status_code == 404
    assert c.post(f"/projects/{pid}/items", json={"title": "x"}).status_code == 404
    assert c.put(f"/project-items/{item['id']}", json={"title": "y"}).status_code == 404
    assert c.get(f"/tickets/{ticket}/projects").json() == []
