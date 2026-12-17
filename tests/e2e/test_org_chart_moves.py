"""E2E (brief 247): move preview, move, 10-minute undo and dotted lines to a person, on real Postgres.

An admin previews a move (who moves, from whom to whom, refused on a loop), moves a branch, undoes it, and cannot undo twice;
adds and removes a dotted line to another manager; a member cannot do any of it. Every change is in the audit trail.
Read-only toward plant systems. Skips without STORE_TEST_DATABASE_URL (one fresh database per module).
"""
from __future__ import annotations

import os
import sys
import uuid
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))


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
        if raw.execute("select to_regclass('public.org_position')").fetchone()[0] is None:
            if raw.execute("select to_regclass('public.tenant')").fetchone()[0] is None:
                raw.execute((ROOT / "infra" / "migrate" / "supabase_shim.sql").read_text(encoding="utf-8"))
                files = sorted((ROOT / "db" / "migrations").glob("0*_*.sql"))
            else:
                files = [ROOT / "db" / "migrations" / "0223_org.sql"]
            for f in files:
                raw.execute(f.read_text(encoding="utf-8"))
            raw.execute((ROOT / "infra" / "migrate" / "grants.sql").read_text(encoding="utf-8"))
    yield eng
    eng.dispose()


CSV = """email,title,department,plant,manager_email,dotted_line,name
boss@x.example,Plant manager,plant_leadership,,,,Boss
a@x.example,Maintenance manager,maintenance,,boss@x.example,,Avery
b@x.example,Quality manager,quality,,boss@x.example,,Blake
c@x.example,Technician,maintenance,,a@x.example,,Casey
"""


def test_preview_move_undo_and_dotted_lines_to_a_person(engine, monkeypatch):
    from api.routes import org as routes
    from v3_harness import make_client, principal

    tenant, admin_id, member_id = (str(uuid.uuid4()) for _ in range(3))
    with engine.begin() as c:
        c.execute(text("insert into tenant (id, name) values (:t, 'moves')"), {"t": tenant})
        for u, role in ((admin_id, "owner"), (member_id, "member")):
            c.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
            c.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                      {"t": tenant, "u": u, "r": role})
    monkeypatch.setattr("api.db.get_engine", lambda: engine)
    monkeypatch.setattr(routes, "get_engine", lambda: engine)
    client, who = make_client(routes.router)

    def as_(user: str):
        who.current = replace(principal(tenant=tenant, user=user), email=None)
        return client

    admin = as_(admin_id)
    assert admin.post("/org/import/apply", json={"csv": CSV}).status_code == 200
    pos = {p["email"].split("@")[0]: p for p in admin.get("/org").json()["positions"]}
    ids = {k: v["id"] for k, v in pos.items()}

    plan = admin.get(f"/org/positions/{ids['c']}/move-preview", params={"to": ids["b"]}).json()
    assert plan["ok"] and plan["sentence"] == "Casey moves from Avery to Blake."
    assert [x["name"] for x in plan["chain"]] == ["Boss", "Blake"]
    branch = admin.get(f"/org/positions/{ids['a']}/move-preview", params={"to": ids["b"]}).json()
    assert branch["sentence"] == "Avery and 1 report move from Boss to Blake."
    assert admin.get(f"/org/positions/{ids['boss']}/move-preview", params={"to": ids['c']}).json()["ok"] is False
    assert next(p for p in admin.get("/org").json()["positions"] if p["id"] == ids["c"])["reports_to_position_id"] == ids["a"]  # a preview writes nothing

    # move, then undo: back under Avery; a second undo has nothing to undo
    assert admin.post(f"/org/positions/{ids['c']}/move", json={"reports_to_position_id": ids["b"]}).status_code == 204
    now_under = {p["id"]: p["reports_to_position_id"] for p in admin.get("/org").json()["positions"]}
    assert now_under[ids["c"]] == ids["b"]
    assert admin.post(f"/org/positions/{ids['c']}/move/undo").status_code == 204
    back = {p["id"]: p["reports_to_position_id"] for p in admin.get("/org").json()["positions"]}
    assert back[ids["c"]] == ids["a"]
    assert admin.post(f"/org/positions/{ids['c']}/move/undo").status_code == 422
    assert admin.post(f"/org/positions/{ids['b']}/move/undo").status_code == 422          # never moved

    # a dotted line to another manager: named, added once, removed
    ref = {"target_kind": "area", "target_id": f"position:{ids['b']}"}
    assert admin.post(f"/org/positions/{ids['c']}/dotted-lines/add", json=ref).status_code == 204
    assert admin.post(f"/org/positions/{ids['c']}/dotted-lines/add", json=ref).status_code == 204
    lines = next(p for p in admin.get("/org").json()["positions"] if p["id"] == ids["c"])["dotted_lines"]
    assert lines == [{"kind": "area", "target_id": f"position:{ids['b']}", "label": "Blake"}]
    to_self = {"target_kind": "area", "target_id": f"position:{ids['c']}"}
    assert admin.post(f"/org/positions/{ids['c']}/dotted-lines/add", json=to_self).status_code == 422
    assert admin.post(f"/org/positions/{ids['c']}/dotted-lines/remove", json=ref).status_code == 204
    assert next(p for p in admin.get("/org").json()["positions"] if p["id"] == ids["c"])["dotted_lines"] == []

    # the trail has the move (from, to), the undo and the dotted lines
    with engine.begin() as c:
        actions = [r[0] for r in c.execute(text(
            "select action from audit_log where tenant_id = :t and action like 'org.%' order by id"), {"t": tenant})]
    for wanted in ("org.position_moved", "org.position_move_undone", "org.dotted_line_added", "org.dotted_line_removed"):
        assert wanted in actions

    # a member can do none of it
    member = as_(member_id)
    assert member.post(f"/org/positions/{ids['c']}/move/undo").status_code == 403
    assert member.post(f"/org/positions/{ids['c']}/dotted-lines/add", json=ref).status_code == 403
    assert member.get(f"/org/positions/{ids['c']}/move-preview").status_code == 403
