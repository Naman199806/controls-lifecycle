"""Brief 204 against a real Postgres with RLS: channel test gate, events, modes, settings, unsubscribe, digest facts."""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import text

from store import notification_events as ne
from store import notifications as n
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.tenants import TenantForbidden

WEBHOOK = "https://hooks.slack.com/services/T1/B1/abc"
SMS = {"provider": "twilio", "account_sid": "AC12345678", "from_number": "+15550001111", "auth_token_env": "SMS_TOKEN"}


def add_member(engine, tenant_id, role="member"):
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("alter table auth.users add column if not exists email text"))
        conn.execute(text("insert into auth.users (id, email) values (:u, :e)"), {"u": uid, "e": f"{uid.hex[:6]}@x.com"})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, :r)"),
                     {"t": tenant_id, "u": uid, "r": role})
    return uid


@pytest.fixture
def member(engine, tenants):
    from store import tenant_session
    t = tenants[0]
    uid = add_member(engine, t.tenant_id)
    return uid, (lambda: tenant_session(engine, t.tenant_id, uid))


def test_channel_needs_a_successful_test_before_it_can_be_on(a, svc, tenants):
    t = tenants[0].tenant_id
    with a() as s:
        saved = n.set_channel(s, "slack", {"webhook_url": WEBHOOK}, enabled=True)
        assert not saved.enabled and saved.tested_at is None          # saved off even though asked on
        with pytest.raises(StoreInvalidTransition):
            n.set_channel_enabled(s, "slack", True)
        d = n.request_test(s, "slack")
        assert d.kind == "test" and d.status == "pending" and d.channel == "slack"
    with svc() as s:
        assert n.channel_configs(s, t) == {}
        assert n.saved_channel_config(s, t, "slack") == {"webhook_url": WEBHOOK}
        assert [x.id for x in n.due_deliveries(s, t, __import__("datetime").datetime.now(__import__("datetime").timezone.utc))] == [d.id]
        n.record_test(s, t, "slack", False, "slack: HTTP 404")
    with a() as s:
        ch = {c.channel: c for c in n.get_channels(s)}["slack"]
        assert ch.tested_at is None and ch.last_test["ok"] is False and "404" in ch.last_test["error"]
        with pytest.raises(StoreInvalidTransition):
            n.set_channel_enabled(s, "slack", True)
    with svc() as s:
        n.record_test(s, t, "slack", True)
    with a() as s:
        assert n.set_channel_enabled(s, "slack", True).live
        # same settings saved again: stays tested and on
        assert n.set_channel(s, "slack", {"webhook_url": WEBHOOK}, enabled=True).live
        # a changed URL must be tested again and is off until then
        again = n.set_channel(s, "slack", {"webhook_url": WEBHOOK + "2"}, enabled=True)
        assert not again.live and again.tested_at is None
    with svc() as s:
        n.record_test(s, t, "slack", True)
        n.record_test(s, t, "slack", False, "boom")          # a later failure switches the channel off
    with a() as s:
        c = {c.channel: c for c in n.get_channels(s)}["slack"]
        assert not c.enabled and not c.live


def test_sms_config_never_takes_a_secret_and_test_needs_saved_settings(a, member):
    _, as_member = member
    with a() as s:
        with pytest.raises(StoreInvalidInput):
            n.set_channel(s, "sms", {**SMS, "auth_token": "hunter2"})
        with pytest.raises(StoreInvalidInput):
            n.set_channel(s, "sms", {**SMS, "from_number": "555"})
        with pytest.raises(StoreNotFound):
            n.request_test(s, "sms")
        got = n.set_channel(s, "sms", SMS)
        assert got.config["auth_token_env"] == "SMS_TOKEN" and not got.enabled
    with as_member() as s:
        with pytest.raises(TenantForbidden):
            n.request_test(s, "sms")
        with pytest.raises(TenantForbidden):
            n.set_channel_enabled(s, "sms", False)


def test_team_webhooks_validated_and_masked(a):
    team = str(uuid.uuid4())
    with a() as s:
        got = n.set_channel(s, "teams", {"webhook_url": "https://acme.webhook.office.com/x/y",
                                         "team_webhooks": [{"team_id": team, "webhook_url": "https://acme.webhook.office.com/q/secret99"}]})
        assert "secret99" not in str(got.config) and got.config["team_webhooks"][0]["team_id"] == team
        with pytest.raises(StoreInvalidInput):
            n.set_channel(s, "teams", {"webhook_url": "https://acme.webhook.office.com/x/y",
                                       "team_webhooks": [{"team_id": team, "webhook_url": "https://evil.example/x"}]})
        with pytest.raises(StoreInvalidInput):
            n.set_channel(s, "teams", {"webhook_url": "https://acme.webhook.office.com/x/y",
                                       "team_webhooks": [{"team_id": "nope", "webhook_url": "https://acme.webhook.office.com/q"}]})


def test_events_dedupe_and_rls(a, b, member, svc, tenants):
    uid, as_member = member
    t = tenants[0].tenant_id
    e = ne.EventIn("ticket_assigned", "Filler 2 jam", "ticket-1042-assigned-me", link="/tickets/1042", assigned_to=[uid])
    with as_member() as s:
        first = ne.emit(s, e)
        assert first is not None and ne.emit(s, e) is None                 # same key: once
        with pytest.raises(StoreInvalidInput):
            ne.emit(s, ne.EventIn("ticket_assigned", "x", "k2", link="https://evil.example"))
        with pytest.raises(StoreInvalidInput):
            ne.emit(s, ne.EventIn("nope", "x", "k3"))
        assert s.conn.execute(text("select count(*) from notification_event")).scalar_one() == 0   # members cannot read
    with as_member() as s:
        assert ne.emit(s, ne.EventIn("ticket_assigned", "Operator injured", "ticket-secret", restricted=True))
    with b() as s:
        assert s.conn.execute(text("select count(*) from notification_event")).scalar_one() == 0
    with a() as s:         # an admin reads the unrestricted events only; a restricted title never leaves the worker
        titles = {r[0] for r in s.conn.execute(text("select title from notification_event"))}
        assert "Filler 2 jam" in titles and "Operator injured" not in titles
    with svc() as s:
        every = ne.open_events(s, t)
        got = [e for e in every if not e.restricted]
        assert [(x.title, x.assigned_to) for x in got] == [("Filler 2 jam", (uid,))]
        assert [e.title for e in every if e.restricted] == ["Operator injured"]       # the worker sees all of them
        for e in every:
            ne.mark_processed(s, e.id)
        assert ne.open_events(s, t) == []


def test_modes_default_save_and_phone_rules(member, svc, tenants):
    uid, as_member = member
    t = tenants[0].tenant_id
    with as_member() as s:
        got = ne.get_modes(s)
        assert got.modes["email"] == "assigned" and got.modes["sms"] == "off" and got.phone is None
        with pytest.raises(StoreInvalidInput):
            ne.set_modes(s, {"sms": "everything"})                         # no number yet
        with pytest.raises(StoreInvalidInput):
            ne.set_modes(s, {"in_app": "off"})
        with pytest.raises(StoreInvalidInput):
            ne.set_modes(s, {"email": "sometimes"})
        saved = ne.set_modes(s, {"sms": "assigned", "email": "digest"}, "+15551234567")
        assert saved.modes["sms"] == "assigned" and saved.modes["email"] == "digest" and saved.phone == "+15551234567"
        assert ne.set_modes(s, {"teams": "off"}).phone == "+15551234567"      # number kept
    with svc() as s:
        assert ne.service_modes(s, t)[uid].modes["email"] == "digest"


def test_settings_admin_only_default_off(a, member):
    _, as_member = member
    with a() as s:
        assert ne.get_settings(s).safety_ignores_quiet is False
        assert ne.set_settings(s, safety_ignores_quiet=True).safety_ignores_quiet is True
        assert ne.get_settings(s).safety_ignores_quiet is True
    with as_member() as s:
        assert ne.get_settings(s).safety_ignores_quiet is True              # every member reads it
        with pytest.raises(TenantForbidden):
            ne.set_settings(s, safety_ignores_quiet=False)


def test_unsubscribe_turns_one_channel_off_for_members_only(member, svc, tenants):
    uid, as_member = member
    t = tenants[0].tenant_id
    with svc() as s:
        assert ne.unsubscribe(s, t, uid, "email") is True
        assert ne.unsubscribe(s, t, uuid.uuid4(), "email") is False          # not a member: nothing written
        with pytest.raises(StoreInvalidInput):
            ne.unsubscribe(s, t, uid, "in_app")
    with as_member() as s:
        assert ne.get_modes(s).modes["email"] == "off"


def test_retry_by_admin_resets_attempts_and_makes_it_due(a, svc, tenants):
    t = tenants[0].tenant_id
    from datetime import datetime, timezone
    with a() as s:
        n.set_channel(s, "slack", {"webhook_url": WEBHOOK})
        d = n.request_test(s, "slack")
    with svc() as s:
        n.finish(s, d.id, "failed", attempts=5, error="slack: HTTP 500")
        assert d.id not in [x.id for x in n.due_deliveries(s, t, datetime.now(timezone.utc))]
    with a() as s:
        got = n.request_retry(s, d.id)
        assert got.status == "pending" and got.attempts == 0
    with svc() as s:
        assert d.id in [x.id for x in n.due_deliveries(s, t, datetime.now(timezone.utc))]


@pytest.fixture
def own_tenant(engine):
    """A tenant and owner made for one test. The session-wide tenants are shared with every other DB test, which add teams,
    members and tickets to them (and the CI run order differs from a local one), so a digest read of "everything in the tenant"
    cannot be asserted there."""
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values (:n) returning id"), {"n": f"Digest {uid.hex[:8]}"}).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"), {"t": tid, "u": uid})
    return tid, uid


def test_digest_facts_read_open_tickets_teams_and_signoffs(svc, own_tenant, engine):
    t, owner = own_tenant
    with engine.begin() as c:
        plant = uuid.uuid4()
        c.execute(text("insert into plant (id, tenant_id, name) values (:p, :t, 'P')"), {"p": plant, "t": t})
        team = uuid.uuid4()
        c.execute(text("insert into team (id, tenant_id, plant_id, name) values (:i, :t, :p, 'Maintenance')"),
                  {"i": team, "t": t, "p": plant})
        c.execute(text("insert into team_member (team_id, tenant_id, user_id, user_name) values (:i, :t, :u, 'Ann')"),
                  {"i": team, "t": t, "u": owner})
        for num, status, due in ((1001, "new", date(2026, 12, 1)), (1002, "done", None)):
            tid = uuid.uuid4()
            c.execute(text("insert into ticket (id, tenant_id, plant_id, number, title, status, owner_id, owner_name, "
                           "created_by_name, team_id, due_on, close_reason) values (:i, :t, :p, :n, 'Job', :s, :o, 'Ann', 'Ann', "
                           ":team, :d, :cr)"),
                      {"i": tid, "t": t, "p": plant, "n": num, "s": status, "o": owner, "team": team, "d": due,
                       "cr": "fixed" if status == "done" else None})
    with svc() as s:
        tickets = ne.open_tickets(s, t)
        assert [(x.number, x.status, x.assignees) for x in tickets] == [(1001, "new", (owner,))]
        teams = ne.teams_with_shifts(s, t)
        assert [(x.name, x.members, len(x.shifts)) for x in teams] == [("Maintenance", (owner,), 3)]
        assert ne.member_teams(s, t)[owner] == (teams[0].id,)
        assert ne.open_signoffs_by_team(s, t) == {}
