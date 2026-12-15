"""Notifications (brief 109) against a real Postgres with RLS: preferences, channel settings, the delivery log
and inbox, recipients, and the window counts. Skipped without a database."""
from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta, timezone

import pytest
from sqlalchemy import text

from store import lines, plants, service_session, tenant_session
from store import notifications as n
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.tenants import TenantForbidden

UTC = timezone.utc
T0 = datetime(2026, 12, 8, 6, tzinfo=UTC)


def add_member(engine, tenant_id, role="member", email=None):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("alter table auth.users add column if not exists email text"))
        conn.execute(text("insert into auth.users (id, email) values (:u, :e)"), {"u": uid, "e": email})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                     {"t": tenant_id, "u": uid, "r": role})
    return uid


@pytest.fixture
def member(engine, tenants):
    t = tenants[0]
    uid = add_member(engine, t.tenant_id, email=f"tech-{uuid.uuid4().hex[:6]}@example.com")
    return uid, (lambda: tenant_session(engine, t.tenant_id, uid))


def a_line(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"Notify plant {tag}")
    return lines.create(s, p.id, f"Line {tag}")


def dlv(tenant_id, user_id, key, **kw):
    base = dict(kind="shift_end", channel="in_app", dedupe_key=key, subject="Shift report", body="Output 3600",
                data={"figures": [{"id": "output", "value": "3600"}]}, user_id=user_id, tenant_id=tenant_id)
    base.update(kw)
    return n.DeliveryIn(**base)


# ---- preferences --------------------------------------------------------------------------------------------

def test_prefs_default_from_persona_and_save(a, member, tenants):
    uid, as_member = member
    with as_member() as s:
        got = n.get_prefs(s)
        assert got.persona == "engineer" and all(p.source == "default" for p in got.items)
        saved = n.set_prefs(s, uid, [n.PrefIn("line_daily", True, ("email", "teams"), "daily 17:30")],
                            quiet=(time(22), time(6)), tz="Europe/Berlin")
        assert saved.get("line_daily") == n.Pref("line_daily", True, ("email", "teams"), "daily 17:30", "chosen")
        assert saved.get("shift_end").source == "chosen"            # every kind written, defaults kept
        assert saved.get("shift_end").channels == ("in_app", "email")
        assert (saved.quiet_start, saved.quiet_end, saved.tz) == (time(22), time(6), "Europe/Berlin")
        with pytest.raises(StoreInvalidInput):
            n.set_prefs(s, uid, [n.PrefIn("line_daily", True, ("email",), "weekly mon 07:00")])
        with pytest.raises(StoreInvalidInput):
            n.set_prefs(s, uid, [], quiet=(time(6), time(6)))
        with pytest.raises(TenantForbidden):
            n.get_prefs(s, tenants[0].user_id)                      # someone else's
        with pytest.raises(TenantForbidden):
            n.set_prefs(s, tenants[0].user_id, [])
    with a() as s:                                                  # the owner manages anyone's
        other = n.get_prefs(s, uid)
        assert other.get("line_daily").schedule == "daily 17:30"
        assert n.reset_prefs(s, uid).get("line_daily").source == "default"


def test_prefs_rls(engine, a, b, member, tenants):
    uid, as_member = member
    with as_member() as s:
        n.set_prefs(s, uid, [])
    with a() as s:
        n.set_prefs(s, tenants[0].user_id, [])
    with as_member() as s:                       # raw SQL: a member sees only their own rows
        got = {r.user_id for r in s.conn.execute(text("select user_id from notification_pref"))}
        assert got == {uid}
        with pytest.raises(Exception):
            s.conn.execute(text("insert into notification_pref (tenant_id, user_id, kind, schedule) "
                                "values (:t, :u, 'alert', 'immediate')"),
                           {"t": tenants[0].tenant_id, "u": tenants[0].user_id})
    with a() as s:
        got = {r.user_id for r in s.conn.execute(text("select user_id from notification_pref"))}
        assert {uid, tenants[0].user_id} <= got
    with b() as s:
        assert s.conn.execute(text("select count(*) from notification_pref")).scalar_one() == 0


# ---- channel settings ---------------------------------------------------------------------------------------

def test_channels_admin_only_masked_and_rls(a, b, member, svc, tenants):
    _, as_member = member
    url = "https://hooks.slack.com/services/T1/B1/topsecret42"
    with a() as s:
        got = n.set_channel(s, "slack", {"webhook_url": url})
        assert got.config == {"webhook_url": n.mask_url(url)}
        assert "topsecret" not in str(got.config)
        n.set_channel(s, "email", {"host": "smtp.example.com", "sender": "plant@example.com"})
        n.set_channel(s, "teams", {"webhook_url": "https://acme.webhook.office.com/x/y"}, enabled=False)
        chans = {c.channel: c for c in n.get_channels(s)}
        # brief 204: new settings are saved off and untested; nothing sends until a test succeeds
        assert not chans["slack"].enabled and not chans["slack"].live and not chans["teams"].enabled
        assert chans["email"].config["port"] == 587
        assert chans["slack"].tested_at is None
        with pytest.raises(StoreInvalidInput):
            n.set_channel(s, "slack", {"webhook_url": "https://internal.example/x"})
    with svc() as s:
        assert n.channel_configs(s, tenants[0].tenant_id) == {}                # saved but off and untested
        n.record_test(s, tenants[0].tenant_id, "slack", True)
    with a() as s:
        n.set_channel_enabled(s, "slack", True)
    with svc() as s:
        cfg = n.channel_configs(s, tenants[0].tenant_id)
        assert cfg["slack"]["webhook_url"] == url and "teams" not in cfg        # disabled channels left out
    with as_member() as s:
        with pytest.raises(TenantForbidden):
            n.get_channels(s)
        with pytest.raises(TenantForbidden):
            n.set_channel(s, "slack", {"webhook_url": url})
        assert s.conn.execute(text("select count(*) from notification_channel")).scalar_one() == 0
    with b() as s:
        assert s.conn.execute(text("select count(*) from notification_channel")).scalar_one() == 0
    with a() as s:
        n.delete_channel(s, "teams")
        with pytest.raises(StoreNotFound):
            n.delete_channel(s, "teams")


# ---- delivery log and inbox ---------------------------------------------------------------------------------

def test_claim_is_once_per_key_and_log_is_scoped(engine, a, b, member, svc, tenants):
    uid, as_member = member
    t = tenants[0].tenant_id
    key = f"shift_end:{uuid.uuid4()}"
    with svc() as s:
        first = n.claim(s, dlv(t, uid, key + ":in_app"))
        assert first is not None
        assert n.claim(s, dlv(t, uid, key + ":in_app")) is None                       # a retried job sends nothing
        failed = n.claim(s, dlv(t, None, key + ":teams", channel="teams", status="pending"))
        n.finish(s, failed, "failed", attempts=2, error="HTTP 500 from webhook")
        own = n.claim(s, dlv(t, tenants[0].user_id, key + ":owner"))
    with as_member() as s:
        box = n.inbox(s)
        assert [d.id for d in box] == [first] and box[0].data["figures"][0]["value"] == "3600"
        n.mark_read(s, first)
        assert n.inbox(s, unread_only=True) == []
        with pytest.raises(StoreNotFound):
            n.mark_read(s, own)                                                      # not mine
        mine = n.list_deliveries(s, mine=True)
        assert [d.id for d in mine.items] == [first]
        with pytest.raises(TenantForbidden):
            n.list_deliveries(s)
        # RLS: the raw table shows the member only their own rows
        assert {r.id for r in s.conn.execute(text("select id from notification_delivery"))} == {first}
        with pytest.raises(TenantForbidden):
            n.request_retry(s, failed)
    with a() as s:
        log = n.list_deliveries(s, limit=500)
        ids = [d.id for d in log.items]
        assert {first, failed, own} <= set(ids) and ids == sorted(ids, reverse=True)      # newest first
        assert [d.id for d in n.list_deliveries(s, status="failed").items][:1] == [failed]
        page1 = n.list_deliveries(s, limit=1)
        page2 = n.list_deliveries(s, limit=1, cursor=page1.next_cursor)
        assert page1.items[0].id != page2.items[0].id
        got = n.request_retry(s, failed)
        assert got.status == "pending" and got.error == "HTTP 500 from webhook"
        with pytest.raises(StoreInvalidTransition):
            n.request_retry(s, failed)
        with pytest.raises(StoreInvalidInput):
            n.list_deliveries(s, status="lost")
    with svc() as s:
        assert failed in [d.id for d in n.deliveries_with_status(s, t, "pending")]
    with b() as s:
        assert s.conn.execute(text("select count(*) from notification_delivery")).scalar_one() == 0
        with pytest.raises(Exception):
            s.conn.execute(text("insert into notification_delivery (id, tenant_id, kind, channel, dedupe_key, subject) "
                                "values (gen_random_uuid(), :t, 'alert', 'in_app', 'x', 'x')"), {"t": t})


def test_alerts_since_counts_distinct_alerts(member, svc, tenants):
    uid, _ = member
    t = tenants[0].tenant_id
    with svc() as s:
        since = s.conn.execute(text("select now() - interval '1 hour'")).scalar_one()
        for i in range(3):
            for ch in ("in_app", "email"):
                n.claim(s, dlv(t, uid, f"alert:{uid}:{i}:{ch}:{uuid.uuid4()}", kind="alert", channel=ch,
                               data={"group": f"g{i}"}))
        assert n.alerts_since(s, t, uid, since) == 3


# ---- recipients ---------------------------------------------------------------------------------------------

def test_recipients_have_email_persona_prefs_and_lines(engine, a, member, svc, tenants):
    from store import personas

    uid, as_member = member
    with a() as s:
        l1 = a_line(s)
        personas.assign_line(s, l1.id, uid, "owner")
        personas.set_profile(s, uid, persona="maintenance")
    with as_member() as s:
        n.set_prefs(s, uid, [n.PrefIn("my_work", True, ("email",), "daily 05:30")])
    with svc() as s:
        got = {r.user_id: r for r in n.recipients(s, tenants[0].tenant_id)}
    me = got[uid]
    assert me.email and me.email.startswith("tech-") and me.role == "member"
    assert me.prefs.persona == "maintenance" and me.prefs.get("my_work").schedule == "daily 05:30"
    assert me.owned_lines == (l1.id,) and me.lines == (l1.id,)
    assert got[tenants[0].user_id].prefs.persona == "manager"                 # owner, no profile row


# ---- window counts ------------------------------------------------------------------------------------------

def _incident(s, line_id, *, started, severity=2, status="open", resolved=None, title="Jam"):
    iid = uuid.uuid4()
    s.conn.execute(text("insert into incident (id, tenant_id, line_id, title, status, severity, started_at, resolved_at, fix_text) "
                        "values (:i, :t, :l, :ti, :st, :sev, :sa, :ra, case when cast(:ra as timestamptz) is null then null else 'fixed' end)"),
                   {"i": iid, "t": s.tenant_id, "l": line_id, "ti": title, "st": status, "sev": severity,
                    "sa": started, "ra": resolved})
    return iid


def _event(s, iid, ts, data):
    import json

    s.conn.execute(text("insert into incident_event (id, tenant_id, incident_id, ts, kind, text, data, created_at) "
                        "values (:i, :t, :inc, :ts, 'note', 'x', cast(:d as jsonb), :ts)"),
                   {"i": uuid.uuid4(), "t": s.tenant_id, "inc": iid, "ts": ts, "d": json.dumps(data)})


def test_window_counts(a, b):
    with a() as s:
        line = a_line(s)
        other = a_line(s)
        i1 = _incident(s, line.id, started=T0 + timedelta(hours=1), severity=1, title="Filler down")
        _incident(s, line.id, started=T0 + timedelta(hours=2), status="resolved", resolved=T0 + timedelta(hours=3))
        _incident(s, line.id, started=T0 - timedelta(days=1))                        # open from before
        _incident(s, other.id, started=T0 + timedelta(hours=1), severity=1)          # another line
        _event(s, i1, T0 + timedelta(hours=1, minutes=5), {"via": "voice"})
        _event(s, i1, T0 + timedelta(hours=1, minutes=6), {"via": "voice"})
        _event(s, i1, T0 + timedelta(hours=1, minutes=7), {})
        _event(s, i1, T0 + timedelta(hours=9), {"via": "voice"})                      # after the window
        end = T0 + timedelta(hours=8)
        c = n.incident_counts(s, [line.id], T0, end)
        assert c == n.IncidentCounts(opened=2, resolved=1, open_now=2, critical_opened=1)
        assert n.voice_entries(s, [line.id], T0, end) == 2
        assert n.voice_entries(s, [other.id], T0, end) == 0
        crit = n.critical_faults(s, T0, end)
        assert {x.title for x in crit if x.line_id == line.id} == {"Filler down"}
        s.conn.execute(text("insert into incident_action (id, tenant_id, incident_id, kind, title, due_on) values "
                            "(:a, :t, :i, 'corrective', 'Replace cam', :d), (:b, :t, :i, 'corrective', 'Check', :y)"),
                       {"a": uuid.uuid4(), "b": uuid.uuid4(), "t": s.tenant_id, "i": i1, "d": date(2026, 12, 8),
                        "y": date(2026, 12, 7)})
        w = n.work_today(s, [line.id], date(2026, 12, 8))
        assert (w.open_incidents, w.actions_due_today, w.actions_overdue) == (2, 1, 1)
        s.conn.execute(text("insert into storeroom_item (tenant_id, raw_part_number, quantity, min_qty) values "
                            "(:t, '1756-L73/B', 1, 2), (:t, '1756-IB16', 5, 2), (:t, '22B-D010N104', 0, null)"),
                       {"t": s.tenant_id})
        low = n.spares_below_min(s)
        mine = {"1756-L73/B", "1756-IB16", "22B-D010N104"}                            # other tests share the tenant
        assert [(x.part, x.quantity, x.min_qty) for x in low if x.part in mine] == [("1756-L73/B", 1, 2)]
        assert [c.line_name for c in n.calendars(s) if c.line_id == line.id] == []
    with b() as s:
        assert n.incident_counts(s, [line.id], T0, end).opened == 0                   # RLS
        assert n.spares_below_min(s) == []
