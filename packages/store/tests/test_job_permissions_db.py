"""Brief 335 against a real Postgres: the role comes from the job, nobody gives themselves one, and the migration keeps
what members could already do. Sample data only."""
from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import permissions as perm
from store import personas, tenant_session, tenants

MIGRATION = Path(__file__).resolve().parents[3] / "db" / "migrations" / "0335_job_is_given.sql"


def _user(engine) -> uuid.UUID:
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
    return uid


def _company(engine, svc):
    owner = _user(engine)
    with svc() as s:
        t = tenants.create(s, "Sample jobs 335", owner)
    return t.id, owner


def _member(engine, tid, role="member", persona=None, job=None) -> uuid.UUID:
    uid = _user(engine)
    with engine.begin() as conn:
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                     {"t": tid, "u": uid, "r": role})
        if persona:
            conn.execute(text("insert into member_profile (tenant_id, user_id, persona, job) values (:t, :u, :p, :j)"),
                         {"t": tid, "u": uid, "p": persona, "j": job})
    return uid


def _allowed(engine, tid, uid) -> set[str]:
    with tenant_session(engine, tid, uid) as s:
        return set(perm.allowed_actions(s)[1])


def test_the_view_you_choose_changes_nothing(engine, svc):
    tid, _ = _company(engine, svc)
    me = _member(engine, tid)
    before = _allowed(engine, tid, me)
    assert "tickets.create" in before and "plant_settings.edit" not in before and "plant_settings.lines" not in before
    for persona in personas.PERSONAS:
        with tenant_session(engine, tid, me) as s:
            personas.set_profile(s, me, persona=persona)
        assert _allowed(engine, tid, me) == before, persona


def test_resetting_the_view_keeps_the_job(engine, svc):
    tid, _ = _company(engine, svc)
    me = _member(engine, tid, persona="manager", job="technician")
    before = _allowed(engine, tid, me)
    with tenant_session(engine, tid, me) as s:
        p = personas.reset_profile(s, me)
    assert (p.job, p.persona) == ("technician", "maintenance") and _allowed(engine, tid, me) == before


@pytest.mark.parametrize("sql", [
    "update member_profile set job = 'manager' where user_id = :u",
    "insert into member_profile (tenant_id, user_id, persona, job) values (:t, :u, 'manager', 'manager') "
    "on conflict (tenant_id, user_id) do update set job = excluded.job",
])
def test_a_member_cannot_write_their_own_job_even_past_the_api(engine, svc, sql):
    tid, _ = _company(engine, svc)
    me = _member(engine, tid, persona="maintenance", job="operator")
    with pytest.raises(DBAPIError, match="only an owner or admin gives a job"):
        with tenant_session(engine, tid, me) as s:
            s.conn.execute(text(sql), {"t": tid, "u": me})


def test_the_identity_provider_sets_the_job_and_leaves_the_view(engine, svc):
    tid, _ = _company(engine, svc)
    me = _member(engine, tid, persona="engineer")
    with svc() as s:
        assert tenants.set_job_from_idp(s, tid, me, "quality")
        assert not tenants.set_job_from_idp(s, tid, uuid.uuid4(), "quality")
    with tenant_session(engine, tid, me) as s:
        p = personas.get_profile(s)
    assert (p.job, p.persona) == ("quality", "engineer")
    assert "line_book.approve.safety" in _allowed(engine, tid, me)
    with svc() as s:
        assert tenants.set_job_from_idp(s, tid, me, None)
    assert "line_book.approve.safety" not in _allowed(engine, tid, me)


#: What the rule was before 0335: the persona was the role.
OLD_ROLE = {"engineer": "line_owner", "manager": "manager", "maintenance": "maintenance", "quality": "quality",
            "controls": "controls"}


def test_the_migration_keeps_what_every_member_could_do(engine, svc):
    """Every persona (and none) with every job (and none), on a floor-only line role or not."""
    tid, _ = _company(engine, svc)
    plant, line = uuid.uuid4(), uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into plant (id, tenant_id, name) values (:i, :t, 'Sample plant')"), {"i": plant, "t": tid})
        conn.execute(text("insert into line (id, tenant_id, plant_id, name) values (:i, :t, :p, 'Sample line')"),
                     {"i": line, "t": tid, "p": plant})
    people = {}
    for persona in (None, *OLD_ROLE):
        for job in (None,) if persona is None else (None, "operator", "technician", "supervisor", "engineer", "manager"):
            for floor in (False, True):
                uid = _member(engine, tid, persona=persona, job=job)
                if floor:
                    with engine.begin() as conn:
                        conn.execute(text("insert into line_member (tenant_id, line_id, user_id, role, display_name) "
                                          "values (:t, :l, :u, 'operator', 'Sample operator')"),
                                     {"t": tid, "l": line, "u": uid})
                people[uid] = (persona, job, floor)
    sql = MIGRATION.read_text(encoding="utf-8")
    backfill = sql[sql.index("-- backfill: begin"):sql.index("-- backfill: end")]
    with engine.begin() as conn:
        conn.connection.driver_connection.execute(backfill)
    for uid, (persona, job, floor) in people.items():
        old = {a for a in perm.ACTIONS if perm.is_allowed(a, role=OLD_ROLE[persona or "engineer"], floor_only=floor)}
        assert _allowed(engine, tid, uid) == old, (persona, job, floor)
    with engine.connect() as conn:
        kept = dict(conn.execute(text("select job, job_before from member_profile m where tenant_id = :t and user_id = :u"),
                                 {"t": tid, "u": next(u for u, v in people.items() if v == ("maintenance", "operator", True))})
                    .mappings().one())
    assert kept == {"job": "technician", "job_before": "operator"}
