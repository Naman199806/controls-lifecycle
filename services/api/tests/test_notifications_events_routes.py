"""Brief 204 routes on in-memory stores: channel test gate, SMS settings, plant setting, my modes, unsubscribe.
The DB-backed behaviour and RLS are in packages/store/tests/test_notification_events_db.py."""
from __future__ import annotations

from uuid import UUID, uuid4

import pytest
import store
from notifications_fake import FakeNotifications
from store import notification_events as real_ne
from store import notification_rules as R

from api.routes import notifications as routes

from v3_harness import TENANT_A, USER_A, install_fake_store, make_client, principal

TECH = "00000000-0000-0000-0000-00000000cccc"
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})
SLACK = "https://hooks.slack.com/services/T0/B0/verysecret99"
SMS = {"provider": "twilio", "account_sid": "AC12345678", "from_number": "+15550001111", "auth_token_env": "SMS_TOKEN"}
KEY = "api-test-key"


class FakeEvents:
    """store.notification_events for the routes: same checks (real functions), in-memory state."""

    def __init__(self, repo):
        self.repo = repo
        self.settings = {}
        self.modes_ = {}
        self.unsubscribed = []

    def _admin(self, s):
        self.repo._admin(s, "change notification settings")

    def get_settings(self, s):
        return real_ne.Settings(self.settings.get(str(s.tenant_id), False))

    def set_settings(self, s, *, safety_ignores_quiet):
        self._admin(s)
        self.settings[str(s.tenant_id)] = safety_ignores_quiet
        return real_ne.Settings(safety_ignores_quiet)

    def get_modes(self, s):
        got = self.modes_.get((str(s.tenant_id), str(s.user_id)))
        return real_ne.Modes({**R.DEFAULT_MODES, **got[0]}, got[1]) if got else real_ne.Modes()

    def set_modes(self, s, modes, phone=None):
        cur = self.get_modes(s)
        phone = cur.phone if phone is None else (phone.strip() or None)
        merged = {**cur.modes, **modes}
        real_ne.check_modes(merged, phone)
        self.modes_[(str(s.tenant_id), str(s.user_id))] = (merged, phone)
        return self.get_modes(s)

    def unsubscribe(self, ss, tenant_id, user_id, channel):
        self.unsubscribed.append((tenant_id, user_id, channel))
        return str(user_id) != str(UUID(int=0))


@pytest.fixture
def env(monkeypatch):
    install_fake_store(monkeypatch)
    repo = FakeNotifications()
    monkeypatch.setattr(store, "notifications", repo, raising=False)
    repo.add_member(TENANT_A, USER_A, "owner", email="owner@example.com")
    repo.add_member(TENANT_A, TECH, "member", persona="maintenance", email="tech@example.com")
    ev = FakeEvents(repo)
    monkeypatch.setattr(routes, "ne", ev)
    monkeypatch.setenv("NOTIFY_SIGNING_KEY", KEY)
    monkeypatch.setattr(store, "service_session", lambda engine: _Ctx(), raising=False)
    monkeypatch.setattr(routes, "get_engine", lambda: object())
    routes._bucket._buckets.clear()
    client, who = make_client(routes.router)
    who.current = principal(scopes=WRITE)
    from fastapi.testclient import TestClient
    from fastapi import FastAPI
    pub = FastAPI()
    pub.include_router(routes.public_router)
    return client, who, repo, ev, TestClient(pub)


class _Ctx:
    def __enter__(self):
        return object()

    def __exit__(self, *a):
        return False


def as_tech(who, scopes=READ):
    who.current = principal(user=TECH, scopes=scopes)


def test_channel_is_saved_off_then_tested_then_turned_on(env):
    client, who, repo, *_ = env
    r = client.put("/notifications/channels/slack", json={"enabled": True, "config": {"webhook_url": SLACK}})
    assert r.status_code == 200 and r.json()["enabled"] is False and r.json()["live"] is False and r.json()["tested_at"] is None
    r = client.put("/notifications/channels/slack/enabled", json={"enabled": True})
    assert r.status_code in (400, 409, 422), r.text                     # not tested yet
    t = client.post("/notifications/channels/slack/test")
    assert t.status_code == 202 and t.json()["kind"] == "test" and t.json()["status"] == "pending"
    repo.record_test(None, TENANT_A, "slack", True)                      # the worker sent it
    r = client.put("/notifications/channels/slack/enabled", json={"enabled": True})
    assert r.status_code == 200 and r.json()["live"] is True and r.json()["tested_at"] is not None
    assert "verysecret" not in client.get("/notifications/channels").text
    repo.record_test(None, TENANT_A, "slack", False, "slack: HTTP 404")
    got = {c["channel"]: c for c in client.get("/notifications/channels").json()["items"]}["slack"]
    assert got["live"] is False and got["last_test"]["ok"] is False and got["last_test"]["error"] == "slack: HTTP 404"
    assert client.post("/notifications/channels/teams/test").status_code == 404      # nothing saved to test
    as_tech(who, WRITE)
    assert client.post("/notifications/channels/slack/test").status_code == 403
    assert client.put("/notifications/channels/slack/enabled", json={"enabled": False}).status_code == 403


def test_sms_settings_hold_no_secret(env):
    client, *_ = env
    r = client.put("/notifications/channels/sms", json={"config": SMS})
    assert r.status_code == 200 and r.json()["config"]["auth_token_env"] == "SMS_TOKEN" and r.json()["enabled"] is False
    assert client.put("/notifications/channels/sms", json={"config": {**SMS, "auth_token": "hunter2"}}).status_code == 422
    assert client.put("/notifications/channels/sms", json={"config": {**SMS, "from_number": "123"}}).status_code == 422
    assert "hunter2" not in client.get("/notifications/channels").text


def test_plant_setting_default_off_admin_writes_everyone_reads(env):
    client, who, *_ = env
    assert client.get("/notifications/settings").json() == {"safety_ignores_quiet": False}
    assert client.put("/notifications/settings", json={"safety_ignores_quiet": True}).json() == {"safety_ignores_quiet": True}
    as_tech(who)
    assert client.get("/notifications/settings").json() == {"safety_ignores_quiet": True}
    assert client.put("/notifications/settings", json={"safety_ignores_quiet": False}).status_code == 403
    as_tech(who, WRITE)
    assert client.put("/notifications/settings", json={"safety_ignores_quiet": False}).status_code == 403   # a plain member


def test_my_modes_default_save_and_rules(env):
    client, who, *_ = env
    as_tech(who)
    b = client.get("/me/notification-modes").json()
    assert b["modes"]["email"] == "assigned" and b["modes"]["sms"] == "off" and b["phone"] is None
    assert b["labels"]["assigned"].startswith("Only what is assigned")
    assert client.put("/me/notification-modes", json={"modes": {"sms": "everything"}}).status_code == 422     # no number yet
    assert client.put("/me/notification-modes", json={"modes": {"in_app": "off"}}).status_code == 422
    assert client.put("/me/notification-modes", json={"modes": {"email": "sometimes"}}).status_code == 422
    r = client.put("/me/notification-modes", json={"modes": {"email": "digest", "sms": "assigned"}, "phone": "+15551230000"})
    assert r.status_code == 200 and r.json()["modes"]["email"] == "digest" and r.json()["phone"] == "+15551230000"
    assert client.put("/me/notification-modes", json={"modes": {"teams": "off"}}).json()["phone"] == "+15551230000"


def test_unsubscribe_needs_a_valid_signed_token_and_works_without_login(env):
    client, who, repo, ev, pub = env
    token = R.sign_unsubscribe(KEY, UUID(str(TENANT_A)), UUID(TECH), "email")
    r = pub.get("/public/unsubscribe", params={"token": token})
    assert r.status_code == 200 and r.json() == {"channel": "email", "done": False} and ev.unsubscribed == []   # preview changes nothing
    r = pub.post("/public/unsubscribe", json={"token": token})
    assert r.status_code == 200 and r.json() == {"channel": "email", "done": True}
    assert ev.unsubscribed == [(UUID(str(TENANT_A)), UUID(TECH), "email")]
    for bad in (token[:-3] + "AAA", "x" * 40, R.sign_unsubscribe("other-key", UUID(str(TENANT_A)), UUID(TECH))):
        assert pub.post("/public/unsubscribe", json={"token": bad}).status_code == 404
    assert pub.get("/public/unsubscribe", params={"token": "nonsense-token"}).status_code == 404
    inapp = R.sign_unsubscribe(KEY, UUID(str(TENANT_A)), UUID(TECH), "in_app")
    assert pub.post("/public/unsubscribe", json={"token": inapp}).status_code == 404       # the inbox cannot be unsubscribed
    assert len(ev.unsubscribed) == 1


def test_unsubscribe_is_rate_limited(env):
    *_, pub = env
    codes = {pub.get("/public/unsubscribe", params={"token": "x" * 20}).status_code for _ in range(40)}
    assert 429 in codes


def test_unsubscribe_without_a_server_key_refuses_everything(env, monkeypatch):
    *_, pub = env
    monkeypatch.delenv("NOTIFY_SIGNING_KEY")
    token = R.sign_unsubscribe(KEY, UUID(str(TENANT_A)), UUID(TECH), "email")
    assert pub.post("/public/unsubscribe", json={"token": token}).status_code == 404
