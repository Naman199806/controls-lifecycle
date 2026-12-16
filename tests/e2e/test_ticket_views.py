"""E2E (brief 237): a shift's tickets on the server.

Maria (admin) saves a team view and shares it; Wes (member) opens it by link and still sees only what he may open.
Maria changes three tickets in one batch (one is changed by Wes before the undo), undoes it once, and every ticket's
timeline says what happened. Wes is @mentioned: one mention and one notification event for that comment, none for a
restricted ticket he cannot open. Another tenant sees none of it.

Real Postgres with row-level security (skips without STORE_TEST_DATABASE_URL; one fresh database per module).
Read-only toward plant systems.
"""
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
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((ROOT / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_views_bulk_undo_and_mentions(engine, monkeypatch):
    from store import lines, plants, projects, tenant_session
    from v3_harness import make_client, principal

    from api.routes import ticket_views, tickets

    people: dict[str, str] = {}
    with engine.begin() as conn:
        tenant = str(conn.execute(text("insert into tenant (name) values ('E2E shift') returning id")).scalar_one())
        other_tenant = str(conn.execute(text("insert into tenant (name) values ('E2E other') returning id")).scalar_one())
        for key, role, t in (("maria", "owner", tenant), ("wes", "member", tenant), ("zed", "owner", other_tenant)):
            uid = str(uuid.uuid4())
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": t, "u": uid, "r": role})
            people[key] = uid
    with tenant_session(engine, tenant, people["maria"]) as s:
        plant = str(plants.create(s, "Plant 1").id)
        line = str(lines.create(s, plant, "Line 1").id)
        project = str(projects.create(s, uuid.UUID(line), title="Capper reliability", kind="improvement",
                                      owner_name="Maria", owner_id=uuid.UUID(people["maria"]), status="planned", description="").id)
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(tickets.router, ticket_views.router)

    def as_(key, tenant_id=tenant):
        who.current = principal(tenant=tenant_id, user=people[key], scopes=WRITE)
        return c

    me = lambda key, name: {"user_id": people[key], "name": name}

    def make(title, **extra):
        r = as_("maria").post(f"/plants/{plant}/tickets", json={"title": title, "your_name": "Maria", "owner": me("maria", "Maria"),
                                                               "line_id": line, "auto_route": False, **extra})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    ids = [make("Capper torque"), make("Label jam"), make("Guard switch")]
    secret = make("HR matter", restricted=True)

    # A team view, shared by link: Wes reads the view, and the restricted ticket is still not his to see.
    view = as_("maria").post(f"/plants/{plant}/ticket-views", json={"name": "Line 1", "scope": "team", "config": {"filters": {"line": line}}})
    assert view.status_code == 201, view.text
    assert as_("wes").get(f"/ticket-views/{view.json()['id']}").json()["mine"] is False
    assert [v["name"] for v in as_("wes").get(f"/plants/{plant}/ticket-views").json()] == ["Line 1"]
    assert secret not in [t["id"] for t in as_("wes").get(f"/plants/{plant}/tickets").json()["items"]]
    assert as_("wes").delete(f"/ticket-views/{view.json()['id']}").status_code == 404
    assert as_("zed", other_tenant).get(f"/ticket-views/{view.json()['id']}").status_code == 404

    # One batch closes three tickets; Wes's own batch cannot touch the restricted one.
    refused = as_("wes").post(f"/plants/{plant}/ticket-batches", json={"your_name": "Wes", "ticket_ids": [secret], "action": "due", "due_on": "2026-12-20"}).json()
    assert refused["changed"] == 0 and len(refused["skipped"]) == 1
    batch = as_("maria").post(f"/plants/{plant}/ticket-batches", json={"your_name": "Maria", "ticket_ids": ids, "action": "status",
                                                                       "status": "done", "close_reason": "not_a_problem"}).json()
    assert batch["changed"] == 3 and batch["skipped"] == []
    assert as_("wes").post(f"/ticket-batches/{batch['batch_id']}/undo", json={"your_name": "Wes"}).status_code == 404
    assert as_("wes").post(f"/tickets/{ids[2]}/status", json={"your_name": "Wes", "status": "in_progress"}).status_code == 200
    undone = as_("maria").post(f"/ticket-batches/{batch['batch_id']}/undo", json={"your_name": "Maria"}).json()
    assert undone["changed"] == 2 and [x["ticket_id"] for x in undone["skipped"]] == [ids[2]]
    first = as_("maria").get(f"/tickets/{ids[0]}").json()
    assert first["status"] == "new" and first["close_reason"] is None
    said = [e["text"] for e in first["events"]]
    assert "Status: New → Done" in said and "Status: Done → New" in said and "Bulk change undone" in said
    assert as_("maria").post(f"/ticket-batches/{batch['batch_id']}/undo", json={"your_name": "Maria"}).status_code == 409

    # Move to a project, and take it back.
    moved = as_("maria").post(f"/plants/{plant}/ticket-batches", json={"your_name": "Maria", "ticket_ids": ids[:2], "action": "project", "project_id": project}).json()
    assert moved["changed"] == 2, moved
    assert as_("maria").get(f"/tickets/{ids[0]}").json()["project_id"] == project
    back = as_("maria").post(f"/ticket-batches/{moved['batch_id']}/undo", json={"your_name": "Maria"}).json()
    assert back["changed"] == 2 and as_("maria").get(f"/tickets/{ids[0]}").json()["project_id"] is None

    # Wes is mentioned twice in one comment: told once. On the restricted ticket he is not told at all.
    said_to = {"your_name": "Maria", "text": "@Wes please check, @Wes", "people": [me("wes", "Wes")]}
    assert as_("maria").post(f"/tickets/{ids[0]}/comments", json=said_to).status_code == 201
    assert as_("maria").post(f"/tickets/{secret}/comments", json=said_to).status_code == 201
    mine = as_("wes").get("/me/ticket-mentions").json()
    assert [(m["ticket_id"], m["by_name"]) for m in mine] == [(ids[0], "Maria")]
    assert as_("zed", other_tenant).get("/me/ticket-mentions").json() == []
    with engine.begin() as conn:
        events = conn.execute(text("select assigned_to from notification_event where tenant_id = :t and dedupe_key like 'mention:%'"), {"t": tenant}).all()
    assert [[str(u) for u in e.assigned_to] for e in events] == [[people["wes"]]]
