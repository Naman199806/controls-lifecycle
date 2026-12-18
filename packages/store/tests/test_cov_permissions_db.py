"""Coverage for store.permissions database functions: context, overrides, security, links."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import permissions as perm
from store import plants, routing, tenant_session
from store.errors import StoreInvalidInput, StoreNotFound
from store.tenants import TenantForbidden


@pytest.fixture
def member(engine, tenants):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"),
                     {"t": tenants[0].tenant_id, "u": uid})
    return uid


def test_context_and_check_for_admin_and_member(engine, tenants, a, member):
    with a() as s:
        c = perm.context(s)
        assert c.tenant_admin and c.team_ids == frozenset()
        assert perm.check(s, "no_such_action") is False
        some = next(iter(perm.ACTIONS))
        assert perm.check(s, some) is True
        perm.require_admin(s)
    with tenant_session(engine, tenants[0].tenant_id, member) as s:
        c = perm.context(s)
        assert not c.tenant_admin
        assert perm.check(s, "no_such_action") is False
        with pytest.raises(TenantForbidden):
            perm.require_admin(s, "do a thing")


def test_overrides_replace_and_errors(engine, tenants, a, b, member):
    action = next(k for k, v in perm.ACTIONS.items() if v.default - v.floor and len(v.default) > 1)
    spec = perm.ACTIONS[action]
    role = sorted(spec.default - spec.floor)[0]
    with a() as s:
        stored = perm.replace_overrides(s, [perm.Override(action, role, None), perm.Override(action, role, None)])
        assert stored == [perm.Override(action, role, None)]
        with pytest.raises(StoreNotFound):
            perm.replace_overrides(s, [perm.Override(action, role, uuid.uuid4())])
        with pytest.raises(StoreInvalidInput):
            perm.replace_overrides(s, [perm.Override("bogus", role, None)])
        assert perm.overrides(s) == stored                            # failed replace left the set alone
    with tenant_session(engine, tenants[0].tenant_id, member) as s:
        with pytest.raises(TenantForbidden):
            perm.replace_overrides(s, [])
        assert perm.overrides(s) == stored                            # members may read the deny rows
    with b() as s:
        assert perm.overrides(s) == []                                # cross-tenant
    with a() as s:
        assert perm.replace_overrides(s, []) == []


def test_plant_security(engine, tenants, a, b, member):
    with a() as s:
        p = plants.create(s, f"Sec {uuid.uuid4().hex[:6]}")
        assert perm.get_security(s, p.id)["session_timeout_minutes"] == perm.SESSION_DEFAULT
        out = perm.set_security(s, p.id, session_timeout_minutes=perm.SESSION_MIN)
        assert out["session_timeout_minutes"] == perm.SESSION_MIN and out["updated_at"] is not None
        out = perm.set_security(s, p.id, session_timeout_minutes=perm.SESSION_MAX)
        assert out["session_timeout_minutes"] == perm.SESSION_MAX
        with pytest.raises(StoreInvalidInput):
            perm.set_security(s, p.id, session_timeout_minutes=perm.SESSION_MAX + 1)
        with pytest.raises(StoreNotFound):
            perm.set_security(s, uuid.uuid4(), session_timeout_minutes=perm.SESSION_MIN)
    with tenant_session(engine, tenants[0].tenant_id, member) as s:
        with pytest.raises(TenantForbidden):
            perm.set_security(s, p.id, session_timeout_minutes=perm.SESSION_MIN)
    with b() as s:
        assert perm.get_security(s, p.id)["updated_at"] is None
        with pytest.raises(StoreNotFound):
            perm.set_security(s, p.id, session_timeout_minutes=perm.SESSION_MIN)


def test_links_list_revoke_expiry_touch(engine, tenants, a, b, svc, member):
    with a() as s:
        p = plants.create(s, f"Lnk {uuid.uuid4().hex[:6]}")
        board = routing.create_link(s, p.id, kind="board", by=(s.user_id, "Admin"), label="wall")
        guest = routing.create_link(s, p.id, kind="guest", by=(s.user_id, "Admin"), label="g",
                                    ticket_id=None) if False else None
        lid = board["id"] if isinstance(board, dict) else board
        now = datetime.now(timezone.utc)
        when = perm.apply_default_expiry(s, lid, "board", days=3, now=now)
        assert when == now + timedelta(days=3)
        assert perm.apply_default_expiry(s, lid, "guest") is None
        active = perm.list_links(s)
        assert any(str(x["id"]) == str(lid) and x["status"] == "active" for x in active)
        assert perm.list_links(s, now=now + timedelta(days=4), include_inactive=False) == [
            x for x in perm.list_links(s, now=now + timedelta(days=4)) if x["status"] == "active"]
        late = perm.list_links(s, include_inactive=True, now=now + timedelta(days=10), limit=0)
        assert [x["status"] for x in late if str(x["id"]) == str(lid)] == ["expired"]
        r = perm.revoke_link(s, lid)
        assert r["kind"] == "board"
        assert [x["status"] for x in perm.list_links(s, include_inactive=True) if str(x["id"]) == str(lid)] == ["revoked"]
        with pytest.raises(StoreNotFound):
            perm.revoke_link(s, uuid.uuid4())
    with svc() as ss:
        perm.touch_link(ss, lid)
        perm.touch_link(ss, lid)
    with a() as s:
        row = next(x for x in perm.list_links(s, include_inactive=True) if str(x["id"]) == str(lid))
        assert row["open_count"] == 2 and row["last_opened_at"] is not None
    with tenant_session(engine, tenants[0].tenant_id, member) as s:
        with pytest.raises(TenantForbidden):
            perm.list_links(s)
        with pytest.raises(TenantForbidden):
            perm.revoke_link(s, lid)
    with b() as s:
        assert perm.list_links(s, include_inactive=True) == []
        with pytest.raises(StoreNotFound):
            perm.revoke_link(s, lid)
