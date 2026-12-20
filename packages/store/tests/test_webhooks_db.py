"""Webhook store (brief 296): RLS, one-time secret, event scan idempotency, fan-out, backoff and replay."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import tenant_session, webhooks
from store.errors import StoreInvalidInput, StoreNotFound


class Fresh:
    """A tenant of its own: the store suite shares one database across modules, so nothing here may assume an empty one."""

    def __init__(self, engine, name):
        self.tenant_id, self.user_id = uuid.uuid4(), uuid.uuid4()
        with engine.begin() as conn:
            conn.execute(text("insert into auth.users (id) values (:u)"), {"u": self.user_id})
            conn.execute(text("insert into tenant (id, name) values (:t, :n)"), {"t": self.tenant_id, "n": name})
            conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                         {"t": self.tenant_id, "u": self.user_id})
        self._engine = engine

    def __call__(self):
        return tenant_session(self._engine, self.tenant_id, self.user_id)


@pytest.fixture
def ta(engine):
    return Fresh(engine, "WH store A")


@pytest.fixture
def tb(engine):
    return Fresh(engine, "WH store B")


def _seed_stop(svc, tenant_id, minutes_ago=5):
    with svc() as s:
        pid = s.conn.execute(text("insert into plant (tenant_id, name) values (:t, 'P') returning id"), {"t": tenant_id}).scalar_one()
        lid = s.conn.execute(text("insert into line (tenant_id, plant_id, name) values (:t, :p, 'L1') returning id"), {"t": tenant_id, "p": pid}).scalar_one()
        mid = s.conn.execute(text("insert into machine (tenant_id, line_id, name) values (:t, :l, 'M1') returning id"), {"t": tenant_id, "l": lid}).scalar_one()
        now = datetime.now(timezone.utc)
        sid = s.conn.execute(text(
            "insert into downtime_event (tenant_id, line_id, machine_id, natural_key, started_at, ended_at, reason_text) "
            "values (:t, :l, :m, :k, :a, :b, 'jam') returning id"),
            {"t": tenant_id, "l": lid, "m": mid, "k": str(uuid.uuid4()), "a": now - timedelta(minutes=minutes_ago + 3),
             "b": now - timedelta(minutes=minutes_ago)}).scalar_one()
    return lid, mid, sid


def test_secret_is_returned_once_and_never_listed(ta):
    a = ta
    with a() as s:
        sub, secret = webhooks.create(s, "https://example.test/hook", ["stop.ended", "stop.started"], "bi")
        assert secret.startswith("whsec_") and len(secret) > 30
        assert sub.events == ("stop.ended", "stop.started")
        got = webhooks.get(s, sub.id)
        assert not hasattr(got, "secret") and secret not in repr(got)
        assert [x.id for x in webhooks.list(s).items] == [sub.id]


def test_input_is_checked(ta):
    a = ta
    with a() as s:
        with pytest.raises(StoreInvalidInput):
            webhooks.create(s, "ftp://x", ["stop.ended"])
        with pytest.raises(StoreInvalidInput):
            webhooks.create(s, "https://x.test", ["stop.exploded"])
        with pytest.raises(StoreInvalidInput):
            webhooks.create(s, "https://x.test", [])


def test_other_tenant_cannot_see_or_delete(ta, tb):
    a, b = ta, tb
    with a() as s:
        sub, _ = webhooks.create(s, "https://example.test/a", ["stop.ended"])
    with b() as s:
        assert webhooks.list(s).items == []
        with pytest.raises(StoreNotFound):
            webhooks.get(s, sub.id)
        with pytest.raises(StoreNotFound):
            webhooks.delete(s, sub.id)


def test_scan_fans_out_once_and_is_idempotent(ta, svc):
    a, tid = ta, ta.tenant_id
    with a() as s:
        sub, _ = webhooks.create(s, "https://example.test/stops", ["stop.ended"])
    _seed_stop(svc, tid)
    with svc() as s:
        assert webhooks.scan_tenant(s, tid) >= 1
    with svc() as s:
        assert webhooks.scan_tenant(s, tid) == 0          # same facts, no new events
    with a() as s:
        ds = webhooks.list_deliveries(s, subscription_id=sub.id).items
        assert len(ds) == 1 and ds[0].event_type == "stop.ended" and ds[0].status == "pending"


def test_backoff_then_failed_then_replay(ta, svc):
    a, tid = ta, ta.tenant_id
    with a() as s:
        sub, _ = webhooks.create(s, "https://example.test/retry", ["stop.started"])
    _seed_stop(svc, tid, minutes_ago=2)
    with svc() as s:
        webhooks.scan_tenant(s, tid)
    seen = []
    for i in range(webhooks.MAX_ATTEMPTS):
        with svc() as s:
            due = [d for d in webhooks.claim_due(s, 500) if d.tenant_id == tid]
            assert len(due) == 1, i
            seen.append(webhooks.record_attempt(s, due[0], ok=False, status=500, error="boom"))
            s.conn.execute(text("update webhook_delivery set next_attempt_at = now() where id = :i"), {"i": due[0].delivery_id})
    assert seen[:-1] == ["pending"] * (webhooks.MAX_ATTEMPTS - 1) and seen[-1] == "failed"
    with a() as s:
        d = webhooks.list_deliveries(s, subscription_id=sub.id, status="failed").items[0]
        assert d.attempts == webhooks.MAX_ATTEMPTS and len(d.log) == webhooks.MAX_ATTEMPTS and d.last_status == 500
        assert webhooks.replay(s, d.id).status == "pending"
    with svc() as s:
        due = [x for x in webhooks.claim_due(s, 500) if x.tenant_id == tid]
        assert webhooks.record_attempt(s, due[0], ok=True, status=200, error=None) == "delivered"


def test_paused_subscription_gets_nothing(tb, svc):
    b, tid = tb, tb.tenant_id
    with b() as s:
        sub, _ = webhooks.create(s, "https://example.test/paused", ["stop.ended"])
        webhooks.set_active(s, sub.id, False)
    _seed_stop(svc, tid)
    with svc() as s:
        assert tid not in webhooks.tenants_with_subscriptions(s)
        assert webhooks.scan_tenant(s, tid) == 0
