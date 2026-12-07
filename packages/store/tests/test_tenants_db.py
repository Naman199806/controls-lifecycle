"""tenants repository against a real Postgres with RLS. Skipped when no database is available.

The shared conftest applies every migration (0007 included) before these tests run.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import StoreNotFound
from store import tenants


def _user(engine) -> uuid.UUID:
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
    return uid


def test_create_makes_caller_owner_and_is_idempotent(engine, svc):
    owner = _user(engine)
    tid = uuid.uuid4()
    with svc() as s:
        t = tenants.create(s, "  Acme  ", owner, tenant_id=tid)
        again = tenants.create(s, "Acme", owner, tenant_id=tid)
    assert t.id == again.id == tid and t.name == "Acme"
    with svc() as s:
        assert tenants.get_role(s, tid, owner) == "owner"
        mine = tenants.list_for_user(s, owner)
    assert [(m.tenant_id, m.role) for m in mine] == [(tid, "owner")]


def test_invite_accept_once_and_token_stored_hashed(engine, svc):
    owner, joiner = _user(engine), _user(engine)
    with svc() as s:
        t = tenants.create(s, "Inv", owner)
        inv, token = tenants.create_invite(s, t.id, owner, "New@Example.com", "member")
    assert inv.email == "new@example.com"
    with engine.connect() as conn:
        dump = conn.execute(text("select row_to_json(i)::text from tenant_invite i where id = :i"),
                            {"i": inv.id}).scalar()
    assert token not in dump and tenants.hash_token(token) in dump
    with svc() as s:
        m = tenants.accept_invite(s, token, joiner)
    assert (m.tenant_id, m.role) == (t.id, "member")
    with svc() as s, pytest.raises(StoreNotFound):
        tenants.accept_invite(s, token, _user(engine))


def test_expired_invite_rejected(engine, svc):
    owner = _user(engine)
    past = datetime.now(timezone.utc) - timedelta(days=8)
    with svc() as s:
        t = tenants.create(s, "Exp", owner)
        _, token = tenants.create_invite(s, t.id, owner, "x@example.com", "admin", now=past)
    with svc() as s, pytest.raises(StoreNotFound):
        tenants.accept_invite(s, token, _user(engine))


def test_role_checks_and_last_owner(engine, svc):
    owner, member = _user(engine), _user(engine)
    with svc() as s:
        t = tenants.create(s, "Roles", owner)
        _, token = tenants.create_invite(s, t.id, owner, "m@example.com", "member")
        tenants.accept_invite(s, token, member)
    with svc() as s:
        with pytest.raises(tenants.TenantForbidden):
            tenants.create_invite(s, t.id, member, "z@example.com", "member")
        with pytest.raises(tenants.TenantForbidden):
            tenants.remove_member(s, t.id, member, owner)
    with svc() as s, pytest.raises(tenants.LastOwnerError):
        tenants.remove_member(s, t.id, owner, owner)
    with svc() as s:
        tenants.remove_member(s, t.id, owner, member)
        assert tenants.get_role(s, t.id, member) is None


def test_outsider_cannot_list_members(engine, svc):
    owner, outsider = _user(engine), _user(engine)
    with svc() as s:
        t = tenants.create(s, "Private", owner)
        assert [m.user_id for m in tenants.list_members(s, t.id, owner).items] == [owner]
        with pytest.raises(tenants.TenantForbidden):
            tenants.list_members(s, t.id, outsider)


def test_invites_hidden_from_other_tenants_by_rls(engine, svc, b):
    owner = _user(engine)
    with svc() as s:
        t = tenants.create(s, "Hidden", owner)
        tenants.create_invite(s, t.id, owner, "h@example.com", "member")
    with b() as s:
        n = s.conn.execute(text("select count(*) from tenant_invite where tenant_id = :t"), {"t": t.id}).scalar()
    assert n == 0
