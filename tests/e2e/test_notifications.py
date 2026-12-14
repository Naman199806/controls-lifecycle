"""E2E (brief 109): a shift ends and the report reaches the right people on the right channels.

The plant owner (engineer, owns Filler line 1) configures the company's SMTP and Teams webhook through the API and
turns on Teams for their end-of-shift report; the maintenance technician on the line keeps their persona defaults.
The Early shift (06:00-14:00 UTC) made 3600 good units of 4000 planned, with two unplanned stops (40 min), two
incidents and three voice entries. At 14:05 the worker's tick (frozen clock) delivers the report: email to the
owner and one Teams post with the numbers fixed rules computed, in-app to the technician (the next shift). A
second tick sends nothing twice. When the Teams webhook is down, the email still goes out, the admin sees the
failure in the delivery log, asks for a retry, and the next tick posts it.

In-memory stand-ins (services/api/tests/notifications_fake.py, services/worker/tests/schedules_fakes.py) and fake
sinks: no database, no network. The real store and RLS: packages/store/tests/test_notifications_db.py; the real
tick over Postgres: services/worker/tests/test_schedules_db.py.
"""
from __future__ import annotations

import sys
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "services" / "worker" / "tests"))

UTC = timezone.utc
TECH = "00000000-0000-0000-0000-00000000cccc"
TEAMS = "https://acme.webhook.office.com/webhookb2/e2e-token"


@pytest.fixture
def world(monkeypatch):
    import store
    from notifications_fake import FakeNotifications
    from schedules_fakes import LINE1, FakeFacts, at
    from v3_harness import TENANT_A, USER_A, install_fake_store, make_client, principal

    from api.routes import notifications
    from worker.schedules import MemorySinks, StoreRepo, Tick, run_tick

    install_fake_store(monkeypatch)
    clock = {"now": at(6)}
    repo = FakeNotifications(clock=lambda: clock["now"])
    monkeypatch.setattr(store, "notifications", repo, raising=False)
    repo.add_member(TENANT_A, USER_A, "owner", persona="engineer", email="owner@plant.example", owned=[LINE1])
    repo.add_member(TENANT_A, TECH, "member", persona="maintenance", email="tech@plant.example", member=[LINE1])
    client, who = make_client(notifications.router)
    users = {"owner": principal(scopes=frozenset({"plant:read", "plant:write"})),
             "tech": principal(user=TECH, scopes=frozenset({"plant:read"}))}
    sinks = MemorySinks()

    def as_(name):
        who.current = users[name]
        return client

    def tick(when: datetime):
        clock["now"] = when
        return run_tick(Tick(tenant_id=TENANT_A, now=when, repo=StoreRepo(lambda: nullcontext(None), TENANT_A, module=repo),
                             facts=FakeFacts(), sink_factory=sinks, llm=None, app_url="https://app.example"))

    def go_live(channel):
        """Brief 204: a channel sends only after a successful test and the admin turning it on."""
        c = as_("owner")
        assert c.post(f"/notifications/channels/{channel}/test").status_code == 202
        repo.record_test(None, TENANT_A, channel, True)                      # the worker sent the test message
        assert c.put(f"/notifications/channels/{channel}/enabled", json={"enabled": True}).json()["live"] is True

    return as_, tick, sinks, at, go_live


def test_shift_end_report_delivered_to_email_and_teams(world):
    as_, tick, sinks, at, go_live = world
    owner = as_("owner")
    assert owner.put("/notifications/channels/email", json={"config": {
        "host": "smtp.plant.example", "port": 587, "sender": "reports@plant.example",
        "password_env": "SMTP_PASSWORD"}}).status_code == 200
    r = owner.put("/notifications/channels/teams", json={"config": {"webhook_url": TEAMS}})
    assert r.status_code == 200 and "e2e-token" not in r.text
    go_live("email")
    go_live("teams")
    r = owner.put("/me/notifications", json={"items": [
        {"kind": "shift_end", "enabled": True, "channels": ["in_app", "email", "teams"], "schedule": "shift_end"}]})
    assert r.status_code == 200, r.text

    assert tick(at(13, 55)).get("shift_end_reports", 0) == 0                   # the shift is still running
    out = tick(at(14, 5))
    assert out["shift_end_reports"] == 1 and out.get("failed", 0) == 0

    [mail] = sinks.by_channel["email"].sent
    [post] = sinks.by_channel["teams"].sent
    assert mail.to == "owner@plant.example" and mail.subject == "End of shift: Filler line 1, Early"
    assert post.subject == mail.subject
    for text in (mail.text, post.text):
        for want in ("Output 3600 good units of 4000 planned (90.0%)", "Unplanned downtime 40 min in 2 stops",
                     "Incidents opened 2, resolved 1, open now 1", "Voice entries 3"):
            assert want in text, want
    assert sinks.configs[0][1]["host"] == "smtp.plant.example"                 # the tenant's SMTP settings

    tech = as_("tech")
    inbox = tech.get("/me/inbox").json()
    assert inbox["unread"] == 1
    [item] = inbox["items"]
    figs = {f["id"]: f for f in item["figures"]}
    assert item["kind"] == "shift_end" and figs["output"]["value"] == 3600 and figs["voice"]["value"] == 3
    assert "rules.shift.rollup" in figs["output"]["source"]

    log = as_("owner").get("/notifications/deliveries").json()["items"]
    assert {(d["channel"], d["status"]) for d in log if d["kind"] == "shift_end"} == {("in_app", "sent"), ("email", "sent"), ("teams", "sent")}
    assert as_("tech").get("/notifications/deliveries").status_code == 403          # members: their own rows only

    again = tick(at(14, 10))                                                    # nothing is sent twice
    assert again.get("duplicate", 0) == 4 and len(sinks.by_channel["email"].sent) == 1


def test_teams_down_never_blocks_email_and_admin_retries(world):
    as_, tick, sinks, at, go_live = world
    owner = as_("owner")
    owner.put("/notifications/channels/email", json={"config": {"host": "smtp.plant.example",
                                                                 "sender": "reports@plant.example"}})
    owner.put("/notifications/channels/teams", json={"config": {"webhook_url": TEAMS}})
    go_live("email")
    go_live("teams")
    owner.put("/me/notifications", json={"items": [
        {"kind": "shift_end", "enabled": True, "channels": ["email", "teams"], "schedule": "shift_end"}]})
    sinks.by_channel["teams"].fail = "teams: HTTP 502"

    out = tick(at(14, 5))
    assert out["failed"] == 1 and len(sinks.by_channel["email"].sent) == 1
    [failed] = owner.get("/notifications/deliveries?status=failed").json()["items"]
    assert failed["channel"] == "teams" and failed["error"] == "teams: HTTP 502" and failed["attempts"] == 2

    assert owner.post(f"/notifications/deliveries/{failed['id']}/retry").json()["status"] == "pending"
    sinks.by_channel["teams"].fail = None
    assert tick(at(14, 10))["retried"] == 1
    [post] = sinks.by_channel["teams"].sent
    assert "Output 3600 good units of 4000 planned (90.0%)" in post.text
    assert owner.get("/notifications/deliveries?status=failed").json()["items"] == []
