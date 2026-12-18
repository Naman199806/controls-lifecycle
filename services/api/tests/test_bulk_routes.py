"""Bulk routes (brief 261): validation without a database; the real flow with RLS and partial permission on a Postgres
(skips without STORE_TEST_DATABASE_URL; give each module a fresh database)."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from api.core.permissions import get_permission_resolver
from api.routes import bulk as routes
from api.routes import ticket_views as tv_routes

REPO = Path(__file__).resolve().parents[3]
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})


class Resolver:
    """A role that may do everything except what is in ``deny``."""

    def __init__(self, deny=()):
        self.deny = set(deny)

    def allowed(self, principal, action):
        return action not in self.deny


def person(name="Maria Gomez", uid=None):
    return {"user_id": str(uid or uuid.uuid4()), "name": name}


# ---- without a database -----------------------------------------------------------------------------

def test_validation_and_scopes():
    from v3_harness import make_client, principal
    c, who = make_client(routes.router, tv_routes.router)
    c.app.dependency_overrides[get_permission_resolver] = lambda: Resolver()
    who.current = principal(scopes=WRITE)
    line, a, b = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    pm = f"/lines/{line}/bulk/pm-tasks"
    assert c.post(pm, json={"ids": []}).status_code == 422
    assert c.post(pm, json={"ids": [str(a)] * 201}).status_code == 422
    assert c.post(pm, json={"ids": [str(a)], "interval_days": 0}).status_code == 422
    assert c.post(pm, json={"ids": [str(a)], "interval_days": 4000}).status_code == 422
    assert c.post(pm, json={"ids": [str(a)], "owner": {"user_id": str(b), "name": ""}}).status_code == 422
    mc = f"/lines/{line}/bulk/machines"
    assert c.post(mc, json={"ids": [str(a)]}).status_code == 422
    assert c.post(mc, json={"ids": [str(a)], "criticality": 6}).status_code == 422
    assert c.post("/bulk/copy-line", json={"kind": "recipes", "from_line_id": str(a), "to_line_id": str(b)}).status_code == 422
    assert c.post("/bulk/paste", json={"target": "colours", "scope_id": str(a), "text": "x"}).status_code == 422
    r = c.post("/bulk/paste", json={"target": "pm", "scope_id": str(a), "text": "   "})
    assert r.status_code == 422 and "Paste the rows" in r.json()["detail"]
    r = c.post("/bulk/paste", json={"target": "pm", "scope_id": str(a), "text": "Machine\tTitle\nCapper\tLube", "mapping": {"Machine": "machine", "Title": "machine"}})
    assert r.status_code == 200 and r.json()["problems"] and r.json()["written"] == 0       # nothing is tried while a column is unclear
    assert c.post(f"/plants/{line}/ticket-batches/preview", json={"your_name": "E", "ticket_ids": [str(a)], "action": "priority", "priority": "asap"}).status_code == 422
    who.current = principal(scopes=READ)
    assert c.post(pm, json={"ids": [str(a)], "interval_days": 7}).status_code == 403
    assert c.post(mc, json={"ids": [str(a)], "criticality": 3}).status_code == 403
    assert c.post(f"/bulk/{a}/undo").status_code == 403
    assert c.post("/bulk/copy-line", json={"kind": "pm_plan", "from_line_id": str(a), "to_line_id": str(b)}).status_code == 403
    assert c.post("/bulk/paste", json={"target": "pm", "scope_id": str(a), "text": "Machine\tTitle\nCapper\tLube"}).status_code == 403


def test_a_denied_action_refuses_the_ticket_preview_as_it_refuses_the_change():
    from v3_harness import make_client, principal
    c, who = make_client(tv_routes.router)
    c.app.dependency_overrides[get_permission_resolver] = lambda: Resolver(deny={"tickets.assign"})
    who.current = principal(scopes=WRITE)
    body = {"your_name": "E", "ticket_ids": [str(uuid.uuid4())], "action": "assign"}
    for url in (f"/plants/{uuid.uuid4()}/ticket-batches", f"/plants/{uuid.uuid4()}/ticket-batches/preview"):
        r = c.post(url, json=body)
        assert r.status_code == 403 and "assign" in r.json()["detail"].lower()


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
        if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
            raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
            for f in sorted((REPO / "db" / "migrations").glob("0*_*.sql")):
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


@pytest.fixture
def world(engine, monkeypatch):
    """Tenant A: an owner and a second user; tenant B: one owner. A plant with two lines, a capper on each."""
    from store import lines, machines, plants, tenant_session
    from v3_harness import make_client, principal

    users: dict[str, tuple[str, str]] = {}
    with engine.begin() as conn:
        for key, tkey in (("boss", "a"), ("member", "a"), ("other", "b")):
            if tkey not in users:
                users[tkey] = (str(conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"Bulk {tkey} {uuid.uuid4().hex[:6]}"}).scalar_one()), "")
            uid = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"), {"t": users[tkey][0], "u": uid, "r": "owner" if key != "member" else "member"})
            users[key] = (users[tkey][0], str(uid))
    with tenant_session(engine, *users["boss"]) as s:
        plant = plants.create(s, "Plant 1")
        l1, l2 = lines.create(s, plant.id, "Line 1"), lines.create(s, plant.id, "Line 2")
        m1, m2 = machines.create(s, l1.id, "Capper", criticality=2), machines.create(s, l2.id, "Capper", criticality=2)
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router, tv_routes.router)
    state = {"deny": ()}
    c.app.dependency_overrides[get_permission_resolver] = lambda: Resolver(state["deny"])

    def as_(key, scopes=WRITE, deny=()):
        state["deny"] = deny
        who.current = principal(tenant=users[key][0], user=users[key][1], scopes=scopes)
        return c

    return as_, users, dict(plant=plant.id, l1=l1.id, l2=l2.id, m1=m1.id, m2=m2.id), engine


def _task(engine, users, machine, title, days=30):
    from store import pm_plans, tenant_session
    with tenant_session(engine, *users["boss"]) as s:
        return pm_plans.create_task(s, pm_plans.TaskIn(machine_id=machine, title=title, source="person", kind="inspection", interval_days=days)).id


def test_pm_bulk_with_partial_permission_preview_apply_undo(world):
    as_, users, w, engine = world
    t1, t2 = _task(engine, users, w["m1"], "Lubricate"), _task(engine, users, w["m1"], "Check belt", 7)
    body = {"ids": [str(t1), str(t2)], "interval_days": 14, "owner": person("Maria", users["member"][1])}
    url = f"/lines/{w['l1']}/bulk/pm-tasks"
    c = as_("boss", deny=("tickets.assign",))                       # may edit intervals, may not hand out owners
    pv = c.post(url, json={**body, "preview": True}).json()
    assert pv["preview"] and pv["summary"] == {"will_change": 2, "already": 0, "skipped": 0}
    assert "owner" in pv["blocked_fields"] and [ch["field"] for ch in pv["rows"][0]["changes"]] == ["interval_days"]
    assert c.get(f"/lines/{w['l1']}/pm/owners").json() == {}
    done = c.post(url, json=body).json()
    assert done["changed"] == 2 and done["batch_id"] and "owner" in done["blocked_fields"]
    assert c.get(f"/lines/{w['l1']}/pm/owners").json() == {}        # the owner was left out, the interval went in
    # now a role that may assign: both fields go in; undo puts the interval and owner back
    c = as_("boss")
    again = c.post(url, json={**body, "interval_days": 21}).json()
    assert again["changed"] == 2 and not again["blocked_fields"]
    assert len(c.get(f"/lines/{w['l1']}/pm/owners").json()) == 2
    back = c.post(f"/bulk/{again['batch_id']}/undo").json()
    assert back["changed"] == 2 and c.get(f"/lines/{w['l1']}/pm/owners").json() == {}
    twice = c.post(f"/bulk/{again['batch_id']}/undo")
    assert twice.status_code == 409 and "already undone" in twice.json()["detail"]


def test_rows_you_cannot_open_are_skipped_and_listed_not_changed(world):
    as_, users, w, engine = world
    mine, elsewhere = _task(engine, users, w["m1"], "Lubricate"), _task(engine, users, w["m2"], "On line 2")
    c = as_("boss")
    r = c.post(f"/lines/{w['l1']}/bulk/pm-tasks", json={"ids": [str(mine), str(elsewhere), str(uuid.uuid4())], "interval_days": 5}).json()
    assert r["changed"] == 1 and len(r["skipped"]) == 2 and all("cannot open" in x["message"] for x in r["skipped"])
    c = as_("other")                                                  # another tenant: the line is not even there
    assert c.post(f"/lines/{w['l1']}/bulk/pm-tasks", json={"ids": [str(mine)], "interval_days": 3}).status_code == 404
    assert c.post(f"/bulk/{r['batch_id']}/undo").status_code == 404
    from store import pm_plans, tenant_session
    with tenant_session(engine, *users["boss"]) as s:
        assert pm_plans.get_task(s, mine).interval_days == 5 and pm_plans.get_task(s, elsewhere).interval_days == 30


def test_machine_criticality(world):
    as_, users, w, engine = world
    c = as_("boss")
    r = c.post(f"/lines/{w['l1']}/bulk/machines", json={"ids": [str(w["m1"]), str(w["m2"])], "criticality": 5}).json()
    assert r["changed"] == 1 and len(r["skipped"]) == 1                # m2 is on line 2
    assert c.post(f"/bulk/{r['batch_id']}/undo").json()["changed"] == 1


def test_copy_line_preview_then_copy_and_the_round_permission(world):
    as_, users, w, engine = world
    _task(engine, users, w["m1"], "Lubricate", 30)
    c = as_("boss")
    body = {"kind": "pm_plan", "from_line_id": str(w["l1"]), "to_line_id": str(w["l2"])}
    pv = c.post("/bulk/copy-line", json=body).json()
    assert pv["preview"] and pv["summary"]["new"] == 1 and pv["items"][0]["status"] == "new"
    done = c.post("/bulk/copy-line", json={**body, "preview": False, "keys": [pv["items"][0]["key"]]}).json()
    assert done["copied"] == 1 and not done["preview"]
    assert c.post("/bulk/copy-line", json={**body, "preview": False}).status_code == 422          # nothing left to copy
    rounds = {"kind": "round_checklist", "from_line_id": str(w["l1"]), "to_line_id": str(w["l2"])}
    assert c.post("/bulk/copy-line", json=rounds).status_code == 422                          # no operator round on either line yet


def test_paste_preview_stores_nothing_then_import(world):
    as_, users, w, engine = world
    c = as_("boss")
    sheet = "Machine\tTask\tDays\nCapper\tLubricate\t30\nCapper\tCheck belt\tabc\nNope\tX\t5"
    pv = c.post("/bulk/paste", json={"target": "pm", "scope_id": str(w["l1"]), "text": sheet}).json()
    assert pv["preview"] and pv["would_add"] == 1 and [r["row"] for r in pv["rejected"]] == [2, 3] and pv["written"] == 0
    assert pv["mapping"] == {"Machine": "machine", "Task": "title", "Days": "interval_days"}
    done = c.post("/bulk/paste", json={"target": "pm", "scope_id": str(w["l1"]), "text": sheet, "preview": False}).json()
    assert done["written"] == 1 and len(done["rejected"]) == 2
    spares = c.post("/bulk/paste", json={"target": "spares", "scope_id": str(w["plant"]), "text": "Part number,Qty\n6ES7 214-1AG40-0XB0,4\n", "preview": False}).json()
    assert spares["written"] == 1
    machines = c.post("/bulk/paste", json={"target": "machines", "scope_id": str(w["l1"]), "text": "Name\tCriticality\nFiller\t3", "preview": False}).json()
    assert machines["written"] == 1
    assert as_("other").post("/bulk/paste", json={"target": "machines", "scope_id": str(w["l1"]), "text": "Name\nX\n"}).status_code == 404


def test_ticket_batch_priority_and_preview(world):
    from store import tenant_session, tickets
    as_, users, w, engine = world
    me = (uuid.UUID(users["boss"][1]), "Boss")
    with tenant_session(engine, *users["boss"]) as s:
        ids = [str(tickets.create(s, w["plant"], title=f"T{i}", by=me, owner=me, priority="low")["id"]) for i in range(2)]
    c = as_("boss")
    body = {"your_name": "Boss", "ticket_ids": ids, "action": "priority", "priority": "urgent"}
    pv = c.post(f"/plants/{w['plant']}/ticket-batches/preview", json=body).json()
    assert pv["changed"] == 2 and pv["items"][0]["before"]["priority"] == "low" and pv["items"][0]["after"]["priority"] == "urgent"
    with tenant_session(engine, *users["boss"]) as s:
        assert tickets.get(s, uuid.UUID(ids[0]))["priority"] == "low"
    done = c.post(f"/plants/{w['plant']}/ticket-batches", json=body).json()
    assert done["changed"] == 2
    assert c.post(f"/ticket-batches/{done['batch_id']}/undo", json={"your_name": "Boss"}).json()["changed"] == 2
    c = as_("boss", deny=("tickets.create",))                         # priority needs the ticket-editing action
    assert c.post(f"/plants/{w['plant']}/ticket-batches", json=body).status_code == 403
    assert c.post(f"/plants/{w['plant']}/ticket-batches/preview", json=body).status_code == 403
