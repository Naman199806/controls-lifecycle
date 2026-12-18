"""E2E (brief 261): bulk without pain. An engineer pastes PM tasks from Excel (previewed, then imported), changes the interval
of all of them at once with a preview and one Undo, copies the plan to a second line, and sets criticality for two machines.
Real API on real Postgres with row-level security (skips without STORE_TEST_DATABASE_URL; one fresh database per module).
A second company sees none of it.
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "services" / "api" / "tests"))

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
        if raw.execute("select to_regclass('public.bulk_batch')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((REPO / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((REPO / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = list((REPO / "db" / "migrations").glob("*_bulk_edit.sql"))
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((REPO / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


def test_paste_edit_undo_copy_and_machines(engine, monkeypatch):
    from api.core.permissions import get_permission_resolver
    from api.routes import bulk as routes
    from store import lines, machines, pm_plans, plants, tenant_session
    from v3_harness import make_client, principal

    class AllowAll:
        def allowed(self, principal, action):
            return True

    users = {}
    with engine.begin() as conn:
        for key in ("eng", "rival"):
            t = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"Bulk e2e {key} {uuid.uuid4().hex[:6]}"}).scalar_one()
            u = uuid.uuid4()
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"), {"t": t, "u": u})
            users[key] = (str(t), str(u))
    with tenant_session(engine, *users["eng"]) as s:
        plant = plants.create(s, "Plant")
        l1, l2 = lines.create(s, plant.id, "Line 1"), lines.create(s, plant.id, "Line 2")
        m1, m1b = machines.create(s, l1.id, "Capper", criticality=2), machines.create(s, l1.id, "Filler", criticality=2)
        machines.create(s, l2.id, "Capper", criticality=2)
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[get_permission_resolver] = lambda: AllowAll()

    def as_(key):
        who.current = principal(tenant=users[key][0], user=users[key][1], scopes=WRITE)

    # 1. paste from Excel: previewed first (nothing stored), then imported
    as_("eng")
    sheet = "Machine\tTask\tEvery (days)\nCapper\tLubricate chain\t30\nCapper\tCheck belt\t7\nFiller\tClean nozzles\tabc"
    body = {"target": "pm", "scope_id": str(l1.id), "text": sheet}
    pv = c.post("/bulk/paste", json={**body, "preview": True}).json()
    assert pv["would_add"] == 2 and len(pv["rejected"]) == 1 and pv["written"] == 0
    with tenant_session(engine, *users["eng"]) as s:
        assert len(pm_plans.list_tasks(s, line_id=l1.id).items) == 0
    done = c.post("/bulk/paste", json={**body, "preview": False}).json()
    assert done["written"] == 2
    with tenant_session(engine, *users["eng"]) as s:
        tasks = pm_plans.list_tasks(s, line_id=l1.id).items
    assert sorted(t.interval_days for t in tasks) == [7, 30]

    # 2. change the interval of both at once: preview, apply, one Undo
    ids = [str(t.id) for t in tasks]
    url = f"/lines/{l1.id}/bulk/pm-tasks"
    assert c.post(url, json={"ids": ids, "interval_days": 14, "preview": True}).json()["summary"]["will_change"] == 2
    applied = c.post(url, json={"ids": ids, "interval_days": 14}).json()
    assert applied["changed"] == 2
    with tenant_session(engine, *users["eng"]) as s:
        assert {t.interval_days for t in pm_plans.list_tasks(s, line_id=l1.id).items} == {14}
    assert c.post(f"/bulk/{applied['batch_id']}/undo").json()["changed"] == 2
    with tenant_session(engine, *users["eng"]) as s:
        assert sorted(t.interval_days for t in pm_plans.list_tasks(s, line_id=l1.id).items) == [7, 30]

    # 3. copy the plan to line 2: only the capper has a namesake there, so the filler task is listed as not possible
    cp = {"kind": "pm_plan", "from_line_id": str(l1.id), "to_line_id": str(l2.id)}
    plan = c.post("/bulk/copy-line", json=cp).json()
    assert plan["summary"]["new"] == 2 and plan["summary"].get("blocked", 0) == 0
    copied = c.post("/bulk/copy-line", json={**cp, "preview": False, "keys": [i["key"] for i in plan["items"]]}).json()
    assert copied["copied"] == 2
    with tenant_session(engine, *users["eng"]) as s:
        assert len(pm_plans.list_tasks(s, line_id=l2.id).items) == 2

    # 4. criticality for the two machines of line 1, then Undo
    r = c.post(f"/lines/{l1.id}/bulk/machines", json={"ids": [str(m1.id), str(m1b.id)], "criticality": 5}).json()
    assert r["changed"] == 2
    assert c.post(f"/bulk/{r['batch_id']}/undo").json()["changed"] == 2

    # 5. another company cannot see or undo any of it
    as_("rival")
    assert c.post(f"/lines/{l1.id}/bulk/pm-tasks", json={"ids": ids, "interval_days": 3}).status_code == 404
    assert c.post(f"/bulk/{applied['batch_id']}/undo").status_code == 404
