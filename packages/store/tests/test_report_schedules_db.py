"""Brief 244 on a real database: RLS on the three new tables, subscribe/pause/unsubscribe, admin defaults, claim-once and the
send log with its retry."""
from __future__ import annotations

import uuid
from datetime import datetime, time, timezone

import pytest
from sqlalchemy import text

from store import report_schedules as rs
from store import tenant_session
from store.errors import StoreInvalidInput, StoreNotFound
from store.permissions import TenantForbidden

NOW = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)


@pytest.fixture
def member(engine, tenants):
    """A plain member of tenant A (not an admin)."""
    t = tenants[0]
    uid = uuid.uuid4()
    with engine.begin() as c:
        c.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        c.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"), {"t": t.tenant_id, "u": uid})
    return lambda: tenant_session(engine, t.tenant_id, uid), uid


@pytest.fixture(autouse=True)
def clean(engine):
    yield
    with engine.begin() as c:
        for t in ("report_send", "report_default", "report_subscription"):
            c.execute(text(f"delete from {t}"))


def sub_in(**kw):
    return rs.SubscriptionIn(**{"pack_key": "line_owner_weekly", "channel": "email", "weekday": 0, "send_at": time(7, 0),
                                "tz": "UTC", **kw})


def test_subscribe_is_one_row_per_pack_and_channel_and_changing_it_turns_it_back_on(a):
    with a() as s:
        first = rs.subscribe(s, sub_in(weekday=2, tz="Europe/Berlin"))
        rs.set_status(s, first.id, "paused")
        again = rs.subscribe(s, sub_in(weekday=4, send_at=time(6, 30)))
        assert again.id == first.id and again.status == "active" and again.weekday == 4 and again.send_at == time(6, 30)
        assert len(rs.my_subscriptions(s)) == 1
        rs.subscribe(s, sub_in(channel="slack"))
        assert [x.channel for x in rs.my_subscriptions(s)] == ["email", "slack"]


def test_monthly_pack_keeps_a_day_and_no_weekday_and_bad_values_are_refused(a):
    with a() as s:
        m = rs.subscribe(s, sub_in(pack_key="plant_monthly", weekday=3, month_day=5))
        assert (m.weekday, m.month_day) == (None, 5) and m.schedule.every == "monthly"
        for bad in (sub_in(pack_key="x"), sub_in(channel="sms"), sub_in(weekday=9), sub_in(tz="Mars/Base"),
                    sub_in(pack_key="plant_monthly", month_day=30)):
            with pytest.raises(StoreInvalidInput):
                rs.subscribe(s, bad)


def test_one_person_cannot_pause_another_persons_subscription(a, member):
    with a() as s:
        mine = rs.subscribe(s, sub_in())
    with member[0]() as s:
        with pytest.raises(StoreNotFound):
            rs.set_status(s, mine.id, "paused")


def test_tenants_never_see_each_others_rows(a, b, svc, tenants):
    with a() as s:
        sub = rs.subscribe(s, sub_in())
    with svc() as ss:
        rs.claim_send(ss, tenants[0].tenant_id, sub, "2026-W52", NOW)
    with b() as s:
        assert rs.my_subscriptions(s) == [] and rs.list_sends(s) == [] and rs.list_defaults(s) == []
        with pytest.raises(StoreNotFound):
            rs.set_status(s, sub.id, "paused")
        assert s.conn.execute(text("select count(*) from report_subscription")).scalar() == 0
        assert s.conn.execute(text("select count(*) from report_send")).scalar() == 0


def test_defaults_are_admin_only_audited_and_never_resubscribe_someone_who_left(a, member, svc, tenants, engine):
    t = tenants[0].tenant_id
    with member[0]() as s:
        with pytest.raises(TenantForbidden):
            rs.set_default(s, "production", sub_in())
    with a() as s:
        d = rs.set_default(s, "production", sub_in())
        rs.set_default(s, "*", sub_in(pack_key="plant_monthly", month_day=1, weekday=None))
        with pytest.raises(StoreInvalidInput):
            rs.set_default(s, "astrology", sub_in())
        assert s.conn.execute(text("select count(*) from audit_log where action = 'report_default.set'")).scalar() >= 2
    p, q, r = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with engine.begin() as c:
        for u in (p, q, r):
            c.execute(text("insert into auth.users (id) values (:u)"), {"u": u})
            c.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'member')"), {"t": t, "u": u})
    with svc() as ss:
        added = rs.apply_defaults(ss, t, [(p, "production", "Asia/Tokyo"), (q, "maintenance", "UTC"), (r, "production", "UTC")])
    assert added == 5                                  # p and r: the production pack and the monthly; q: only the monthly (*)
    with svc() as ss:
        ss.conn.execute(text("update report_subscription set status = 'unsubscribed' where user_id = :u"), {"u": r})
        assert rs.apply_defaults(ss, t, [(p, "production", "Asia/Tokyo"), (r, "production", "UTC")]) == 0
        mine = [x for x in rs.active(ss, t) if x.user_id == p and x.pack_key == "line_owner_weekly"]
        assert len(mine) == 1 and mine[0].tz == "Asia/Tokyo" and mine[0].source == "default"
        assert not [x for x in rs.active(ss, t) if x.user_id == r]
    with a() as s:
        rs.delete_default(s, d.id)
        assert [x.role_key for x in rs.list_defaults(s)] == ["*"]
        assert s.conn.execute(text("select count(*) from audit_log where action = 'report_default.delete'")).scalar() == 1


def test_a_period_is_claimed_once_however_many_ticks_run(a, svc, tenants):
    t = tenants[0].tenant_id
    with a() as s:
        sub = rs.subscribe(s, sub_in())
    with svc() as ss:
        first = rs.claim_send(ss, t, sub, "2026-W52", NOW)
        assert first is not None and rs.claim_send(ss, t, sub, "2026-W52", NOW) is None
        assert rs.claim_send(ss, t, sub, "2027-W01", NOW) is not None
        assert sorted(p.period_key for p in rs.pending(ss, t)) == ["2026-W52", "2027-W01"]   # same scheduled_for: id breaks the tie


def test_the_send_log_and_retry(a, member, svc, tenants):
    t = tenants[0].tenant_id
    with a() as s:
        sub = rs.subscribe(s, sub_in())
    with svc() as ss:
        sid = rs.claim_send(ss, t, sub, "2026-W52", NOW)
        rs.finish_send(ss, sid, "failed", attempts=2, subject="Line owner weekly: Dec 14 to Dec 20", error="SMTP: SMTPServerDisconnected")
    with a() as s:
        (row,) = rs.list_sends(s)
        assert (row.status, row.attempts, row.error) == ("failed", 2, "SMTP: SMTPServerDisconnected")
        assert row.subject.startswith("Line owner weekly")
    with member[0]() as s:
        assert rs.list_sends(s) == []                                  # someone else's send is not yours
        with pytest.raises(StoreNotFound):
            rs.request_retry(s, sid)
        with pytest.raises(TenantForbidden):
            rs.list_sends(s, everyone=True)
    with a() as s:
        assert [x.id for x in rs.list_sends(s, everyone=True)] == [sid]
        again = rs.request_retry(s, sid)
        assert again.status == "pending" and again.error is None and again.attempts == 0
        with pytest.raises(StoreInvalidInput):
            rs.request_retry(s, sid)                                   # only a failed send can be retried
        assert s.conn.execute(text("select count(*) from audit_log where action = 'report_send.retry'")).scalar() == 1
    with svc() as ss:
        assert [p.id for p in rs.pending(ss, t)] == [sid]
        rs.finish_send(ss, sid, "sent", attempts=1, size_bytes=4200)
    with a() as s:
        (row,) = rs.list_sends(s)
        assert row.status == "sent" and row.sent_at is not None and row.size_bytes == 4200


def test_pause_and_unsubscribe_links_work_without_a_login(a, svc, tenants):
    t = tenants[0].tenant_id
    with a() as s:
        sub = rs.subscribe(s, sub_in())
    with svc() as ss:
        got = rs.apply_link(ss, t, sub.id, "pause")
        assert got.status == "paused" and rs.active(ss, t) == []
        assert rs.apply_link(ss, t, sub.id, "unsubscribe").status == "unsubscribed"
        assert rs.apply_link(ss, t, uuid.uuid4(), "pause") is None
    with a() as s:
        assert rs.my_subscriptions(s)[0].status == "unsubscribed"
        assert rs.subscribe(s, sub_in()).status == "active"             # a person can come back from the page
