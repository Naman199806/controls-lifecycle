"""Webhook store (brief 296): RLS, one-time secret, event scan idempotency, fan-out, backoff and replay."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import webhooks
from store.errors import StoreInvalidInput, StoreNotFound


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


def test_secret_is_returned_once_and_never_listed(a):
    with a() as s:
        sub, secret = webhooks.create(s, "https://example.test/hook", ["stop.ended", "stop.started"], "bi")
        assert secret.startswith("whsec_") and len(secret) > 30
        assert sub.events == ("stop.ended", "stop.started")
        got = webhooks.get(s, sub.id)
        assert not hasattr(got, "secret") and secret not in repr(got)
        assert [x.id for x in webhooks.list(s).items] == [sub.id]


def test_input_is_checked(a):
    with a() as s:
        with pytest.raises(StoreInvalidInput):
            webhooks.create(s, "ftp://x", ["stop.ended"])
        with pytest.raises(StoreInvalidInput):
            webhooks.create(s, "https://x.test", ["stop.exploded"])
        with pytest.raises(StoreInvalidInput):
            webhooks.create(s, "https://x.test", [])


def test_other_tenant_cannot_see_or_delete(a, b):
    with a() as s:
        sub, _ = webhooks.create(s, "https://example.test/a", ["stop.ended"])
    with b() as s:
        assert webhooks.list(s).items == []
        with pytest.raises(StoreNotFound):
            webhooks.get(s, sub.id)
        with pytest.raises(StoreNotFound):
            webhooks.delete(s, sub.id)


def test_scan_fans_out_once_and_is_idempotent(a, svc, tenants):
    tid = tenants[0].tenant_id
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


def test_backoff_then_failed_then_replay(a, svc, tenants):
    tid = tenants[0].tenant_id
    with a() as s:
        sub, _ = webhooks.create(s, "https://example.test/retry", ["stop.started"])
    _seed_stop(svc, tid, minutes_ago=2)
    with svc() as s:
        webhooks.scan_tenant(s, tid)
    seen = []
    for i in range(webhooks.MAX_ATTEMPTS):
        with svc() as s:
            due = [d for d in webhooks.claim_due(s) if d.url.endswith("/retry")]
            assert len(due) == 1, i
            seen.append(webhooks.record_attempt(s, due[0], ok=False, status=500, error="boom"))
            s.conn.execute(text("update webhook_delivery set next_attempt_at = now() where id = :i"), {"i": due[0].delivery_id})
    assert seen[:-1] == ["pending"] * (webhooks.MAX_ATTEMPTS - 1) and seen[-1] == "failed"
    with a() as s:
        d = webhooks.list_deliveries(s, subscription_id=sub.id, status="failed").items[0]
        assert d.attempts == webhooks.MAX_ATTEMPTS and len(d.log) == webhooks.MAX_ATTEMPTS and d.last_status == 500
        assert webhooks.replay(s, d.id).status == "pending"
    with svc() as s:
        due = [x for x in webhooks.claim_due(s) if x.url.endswith("/retry")]
        assert webhooks.record_attempt(s, due[0], ok=True, status=200, error=None) == "delivered"


def test_paused_subscription_gets_nothing(b, svc, tenants):
    tid = tenants[1].tenant_id
    with b() as s:
        sub, _ = webhooks.create(s, "https://example.test/paused", ["stop.ended"])
        webhooks.set_active(s, sub.id, False)
    _seed_stop(svc, tid)
    with svc() as s:
        assert webhooks.tenants_with_subscriptions(s) == [] or tid not in webhooks.tenants_with_subscriptions(s)
        assert webhooks.scan_tenant(s, tid) == 0
