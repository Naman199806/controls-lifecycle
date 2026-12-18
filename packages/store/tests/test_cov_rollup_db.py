"""Coverage for store.rollup: plant reads, team plants, the operations grant (403, 404, cross-tenant)."""
from __future__ import annotations

import uuid
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from store import lines, plants, rollup, tenant_session, tickets
from store.errors import StoreNotFound
from store.tenants import TenantForbidden


@pytest.fixture
def member(engine, tenants):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": tenants[0].tenant_id, "u": uid})
    return uid


def test_plants_and_ticket_counts(a, b):
    with a() as s:
        p = plants.create(s, f"Roll {uuid.uuid4().hex[:6]}")
        ln = lines.create(s, p.id, "L1")
        today = date.today()
        tickets.create(s, p.id, title="open late", by=(s.user_id, "A"), owner=(s.user_id, "A"), line_id=ln.id,
                       due_on=today - timedelta(days=2))
        tickets.create(s, p.id, title="open", by=(s.user_id, "A"), owner=(s.user_id, "A"), line_id=ln.id)
        tickets.create(s, p.id, title="secret", by=(s.user_id, "A"), owner=(s.user_id, "A"), line_id=ln.id,
                       restricted=True)
        assert (str(p.id), p.name) in rollup.plants(s)
        assert rollup.ticket_counts(s, ln.id, today) == (2, 1)
        assert rollup.machine_models(s, ln.id) == {}
        assert rollup.ticket_counts(s, uuid.uuid4(), today) == (0, 0)
    with b() as s:
        assert str(p.id) not in {pid for pid, _ in rollup.plants(s)}
        assert rollup.ticket_counts(s, ln.id, today) == (0, 0)


def test_team_plants_and_operations_flag(a, tenants):
    with a() as s:
        assert rollup.team_plants(s) == set()
        assert rollup.is_operations(s) is False


def test_operations_grant_roundtrip_and_errors(engine, tenants, a, b, member):
    with a() as s:
        people = rollup.operations_people(s)
        assert {p["user_id"] for p in people} >= {str(member), str(tenants[0].user_id)}
        assert all(p["operations"] is False for p in people)
        rollup.set_operations(s, member, True)
        rollup.set_operations(s, member, True)                       # idempotent
        assert {p["user_id"]: p["operations"] for p in rollup.operations_people(s)}[str(member)] is True
    with tenant_session(engine, tenants[0].tenant_id, member) as s:
        assert rollup.is_operations(s) is True
        with pytest.raises(TenantForbidden):                         # 403: members cannot read or grant
            rollup.operations_people(s)
        with pytest.raises(TenantForbidden):
            rollup.set_operations(s, member, False)
    with a() as s:
        rollup.set_operations(s, member, False)
        assert {p["user_id"]: p["operations"] for p in rollup.operations_people(s)}[str(member)] is False
        with pytest.raises(StoreNotFound):                           # 404
            rollup.set_operations(s, uuid.uuid4(), True)
    with b() as s:                                                   # tenant A's member is not tenant B's
        with pytest.raises(StoreNotFound):
            rollup.set_operations(s, member, True)
        assert str(member) not in {p["user_id"] for p in rollup.operations_people(s)}
