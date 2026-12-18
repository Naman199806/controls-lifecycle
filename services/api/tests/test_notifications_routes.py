"""Notification routes (brief 109) on in-memory stores. No database, no network.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app. The DB-backed
repository and its RLS are covered in packages/store/tests/test_notifications_db.py.
"""
from __future__ import annotations

from uuid import uuid4

import pytest
import store
from notifications_fake import FakeNotifications
from store.notifications import DeliveryIn

from api.routes import notifications as routes

from v3_harness import TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

TECH = "00000000-0000-0000-0000-00000000cccc"
READ = frozenset({"plant:read"})
WRITE = frozenset({"plant:read", "plant:write"})
SLACK = "https://hooks.slack.com/services/T0/B0/verysecret99"


@pytest.fixture
def env(monkeypatch):
    install_fake_store(monkeypatch)
    repo = FakeNotifications()
    monkeypatch.setattr(store, "notifications", repo, raising=False)
    repo.add_member(TENANT_A, USER_A, "owner", email="owner@example.com")
    repo.add_member(TENANT_A, TECH, "member", persona="maintenance", email="tech@example.com")
    repo.add_member(TENANT_B, USER_B, "owner")
    client, who = make_client(routes.router)
    who.current = principal(scopes=WRITE)
    return client, who, repo


def as_tech(who, scopes=READ):
    who.current = principal(user=TECH, scopes=scopes)


def test_my_settings_default_from_persona_then_save(env):
    client, who, _ = env
    as_tech(who)
    r = client.get("/me/notifications")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["persona"] == "maintenance" and b["quiet_hours"] is None and b["tz"] == "UTC"
    items = {x["kind"]: x for x in b["items"]}
    assert list(items) == ["shift_end", "line_daily", "plant_weekly", "my_work", "alert"]
    assert items["my_work"] == {"kind": "my_work", "enabled": True, "channels": ["in_app", "email"],
                                "schedule": "daily 06:00", "source": "default", "label": "My work today",
                                "who": "Maintenance", "when": "Daily, 06:00 by default"}
    r = client.put("/me/notifications", json={
        "items": [{"kind": "my_work", "enabled": True, "channels": ["email", "teams"], "schedule": "daily 05:30"}],
        "quiet_hours": {"start": "22:00", "end": "06:00"}, "tz": "Europe/Berlin"})
    assert r.status_code == 200, r.text
    b = r.json()
    items = {x["kind"]: x for x in b["items"]}
    assert items["my_work"]["schedule"] == "daily 05:30" and items["my_work"]["source"] == "chosen"
    assert items["alert"]["source"] == "chosen" and items["alert"]["channels"] == ["in_app", "email"]
    assert b["quiet_hours"] == {"start": "22:00", "end": "06:00"} and b["tz"] == "Europe/Berlin"
    r = client.delete("/me/notifications")
    assert r.status_code == 200 and all(x["source"] == "default" for x in r.json()["items"])


@pytest.mark.parametrize("body", [
    {"items": [{"kind": "my_work", "enabled": True, "channels": ["sms"], "schedule": "daily 06:00"}]},
    {"items": [{"kind": "my_work", "enabled": True, "channels": ["email"], "schedule": "weekly mon 06:00"}]},
    {"items": [{"kind": "oem_monthly", "enabled": True, "channels": ["email"], "schedule": "monthly 1 08:00"}]},
    {"quiet_hours": {"start": "25:00", "end": "06:00"}},
    {"quiet_hours": {"start": "06:00", "end": "06:00"}},
    {"tz": "Mars/Olympus"},
])
def test_bad_settings_are_refused(env, body):
    client, _, _ = env
    r = client.put("/me/notifications", json=body)
    assert r.status_code == 422, r.text


def test_admin_configures_channels_urls_are_masked(env):
    client, who, _ = env
    r = client.put("/notifications/channels/slack", json={"config": {"webhook_url": SLACK}})
    assert r.status_code == 200, r.text
    assert r.json()["config"] == {"webhook_url": "https://hooks.slack.com/…cret99"} and "verysecret" not in r.text
    r = client.put("/notifications/channels/email", json={"config": {"host": "smtp.example.com",
                                                                      "sender": "plant@example.com",
                                                                      "password_env": "SMTP_PASSWORD"}})
    assert r.status_code == 200 and r.json()["config"]["port"] == 587
    assert client.put("/notifications/channels/email", json={"config": {"host": "smtp.example.com",
                                                                         "sender": "plant@example.com",
                                                                         "password": "hunter2"}}).status_code == 422
    assert client.put("/notifications/channels/teams",
                      json={"config": {"webhook_url": "https://intranet.example/hook"}}).status_code == 422
    assert client.put("/notifications/channels/sms", json={"config": {}}).status_code == 422
    got = {c["channel"]: c for c in client.get("/notifications/channels").json()["items"]}
    assert got["slack"]["configured"] and not got["email"]["enabled"] and not got["teams"]["configured"]   # saved off until tested
    assert "verysecret" not in client.get("/notifications/channels").text
    assert client.delete("/notifications/channels/slack").status_code == 204
    assert client.delete("/notifications/channels/slack").status_code == 404
    as_tech(who, WRITE)                                     # plant:write, but a plain member
    assert client.get("/notifications/channels").status_code == 403
    assert client.put("/notifications/channels/slack", json={"config": {"webhook_url": SLACK}}).status_code == 403
    as_tech(who, READ)
    assert client.get("/notifications/channels").status_code == 403


def _row(repo, user, *, channel="in_app", status="sent", kind="shift_end", tenant=TENANT_A):
    did = repo.claim(None, DeliveryIn(kind=kind, channel=channel, dedupe_key=str(uuid4()), subject="End of shift: L1",
                                      body="Output 3600", tenant_id=tenant, user_id=user, status=status,
                                      data={"figures": [{"id": "output", "label": "Output", "text": "Output 3600",
                                                         "value": 3600, "source": "rules.shift.rollup"}],
                                            "summary": [], "ai_label": None, "link": "/lines/x/shifts"}))
    if status == "failed":
        repo.finish(None, did, "failed", attempts=2, error="slack: HTTP 500")
    return did


def test_inbox_and_read(env):
    client, who, repo = env
    mine = _row(repo, TECH)
    _row(repo, USER_A)
    _row(repo, TECH, channel="email")                     # not in-app
    as_tech(who)
    b = client.get("/me/inbox").json()
    assert [x["id"] for x in b["items"]] == [str(mine)] and b["unread"] == 1
    assert b["items"][0]["figures"][0] == {"id": "output", "label": "Output", "text": "Output 3600", "value": 3600,
                                           "source": "rules.shift.rollup"}
    assert client.post(f"/me/inbox/{mine}/read").status_code == 204
    assert client.get("/me/inbox?unread=true").json() == {"items": [], "unread": 0}
    other = next(r.id for r in repo.rows if str(r.user_id) == USER_A)
    assert client.post(f"/me/inbox/{other}/read").status_code == 404
    assert [x["id"] for x in client.get("/me/deliveries").json()["items"]] == [str(r.id) for r in reversed(repo.rows)
                                                                                if str(r.user_id) == TECH]


def test_delivery_log_and_retry_for_admins(env):
    client, who, repo = env
    ok = _row(repo, TECH)
    bad = _row(repo, None, channel="slack", status="failed")
    _row(repo, USER_B, tenant=TENANT_B)
    r = client.get("/notifications/deliveries")
    assert r.status_code == 200
    items = r.json()["items"]
    assert [x["id"] for x in items] == [str(bad), str(ok)]                              # newest first, tenant only
    assert items[0]["error"] == "slack: HTTP 500" and items[0]["user_id"] is None
    assert [x["id"] for x in client.get("/notifications/deliveries?status=failed").json()["items"]] == [str(bad)]
    page = client.get("/notifications/deliveries?limit=1").json()
    assert len(page["items"]) == 1 and page["next_cursor"]
    assert client.get("/notifications/deliveries?status=lost").status_code == 422
    r = client.post(f"/notifications/deliveries/{bad}/retry")
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert client.post(f"/notifications/deliveries/{bad}/retry").status_code == 409
    assert client.post(f"/notifications/deliveries/{ok}/retry").status_code == 409
    assert client.post(f"/notifications/deliveries/{uuid4()}/retry").status_code == 404
    as_tech(who, WRITE)
    assert client.get("/notifications/deliveries").status_code == 403
    assert client.post(f"/notifications/deliveries/{bad}/retry").status_code == 403
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=WRITE)
    assert [x["id"] for x in client.get("/notifications/deliveries").json()["items"]] != [str(bad), str(ok)]


def _scope(route):
    """The scope a route's ``require(...)`` dependency checks (the harness bypasses the check itself)."""
    for dep in route.dependant.dependencies:
        if dep.name == "principal":
            cells = [c.cell_contents for c in (dep.call.__closure__ or ()) if isinstance(c.cell_contents, str)]
            return cells[0] if cells else None
    return None


def test_scopes():
    got = {(sorted(r.methods)[0], r.path): _scope(r) for r in routes.router.routes}
    mine = {k: v for k, v in got.items() if k[1].startswith("/me/")}
    shared = {("GET", "/notifications/settings")}                         # every member may read the plant setting
    admin = {k: v for k, v in got.items() if k[1].startswith("/notifications/") and k not in shared}
    assert set(mine.values()) == {"plant:read"} and len(mine) == 10       # own settings, modes, inbox and its done/snooze state: a preference
    assert set(admin.values()) == {"plant:write"} and len(admin) == 8     # channels, tests, plant setting, the log
    assert got[("GET", "/notifications/settings")] == "plant:read"
