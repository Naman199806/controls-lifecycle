"""moc_link.project_id is a real foreign key to project(id) (brief 137, migration 0063). Real Postgres; skipped
without a DB. Synthetic data."""
from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import lines, machines, plants, projects, tenant_session
from store import moc

MIGRATION = Path(__file__).resolve().parents[3] / "db" / "migrations" / "0063_moc_project_fk.sql"


@pytest.fixture
def eng(engine, tenants):
    """A second member of tenant A: requests the change; the owner approves it (nobody approves their own)."""
    t = tenants[0]
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": t.tenant_id, "u": uid})
    return lambda: tenant_session(engine, t.tenant_id, uid)


def _approved(eng, owner, ln, m):
    with eng() as s:
        r = moc.create_request(s, moc.MocIn(line_id=ln.id, machine_ids=[m.id], kind="mechanical",
                                            title="New guide rail", reason="Fewer jams", requester_name="Erin Eng",
                                            rollback_plan="Refit the old rail"))
        r = moc.submit(s, r.id, routing={"state": "routed"}, safety=False, safety_matched=[])
    with owner() as s:
        return moc.record_decision(s, r.id, "approve", approver_name="Olga Owner", comment=None, covering_for=None,
                                   new_status="approved")


def _setup(s):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"FK plant {tag}")
    ln = lines.create(s, p.id, f"Line {tag}")
    m = machines.create(s, ln.id, "Filler 1")
    return ln, m


def test_migration_file_names_the_constraint():
    sql = MIGRATION.read_text(encoding="utf-8").lower()
    assert "references project(id) on delete cascade" in sql
    assert "validate constraint moc_link_project_fk" in sql


def test_constraint_exists(engine):
    with engine.connect() as c:
        got = c.execute(text("select confdeltype from pg_constraint where conname = 'moc_link_project_fk'")).scalar()
    assert got == "c"                                       # on delete cascade


def test_link_to_missing_project_is_refused(a, eng):
    with a() as s:
        ln, m = _setup(s)
    r = _approved(eng, a, ln, m)
    with a() as s:
        with pytest.raises(DBAPIError):
            with s.conn.begin_nested():
                moc.add_link(s, r.id, project_id=uuid.uuid4())


def test_link_to_project_then_project_deleted_removes_link_only(a, eng):
    with a() as s:
        ln, m = _setup(s)
    r = _approved(eng, a, ln, m)
    with a() as s:
        pr = projects.create(s, ln.id, title="Guide rail retrofit", kind="retrofit", owner_name="Olga Owner")
        moc.add_link(s, r.id, project_id=pr.id, note="the retrofit project")
        assert [k.project_id for k in moc.get_request(s, r.id).links] == [pr.id]
        projects.delete(s, pr.id)
        after = moc.get_request(s, r.id)
        assert after.links == [] and after.id == r.id       # the request stays, the dangling link goes
