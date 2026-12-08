"""Notification preferences, schedules and channel settings (brief 109): the pure rules, no database."""
from __future__ import annotations

from datetime import time
from types import SimpleNamespace
from uuid import uuid4

import pytest

from store import notifications as n
from store.errors import StoreInvalidInput


@pytest.mark.parametrize("kind,text,want", [
    ("shift_end", "shift_end", "shift_end"),
    ("alert", " immediate ", "immediate"),
    ("line_daily", "daily 18:00", "daily 18:00"),
    ("my_work", "DAILY 06:00", "daily 06:00"),
    ("plant_weekly", "weekly mon 07:00", "weekly mon 07:00"),
    ("oem_monthly", "monthly 1 08:00", "monthly 1 08:00"),
])
def test_schedules_round_trip(kind, text, want):
    assert n.parse_schedule(kind, text).text() == want


@pytest.mark.parametrize("kind,text", [
    ("line_daily", "weekly mon 07:00"),   # wrong cadence for the kind
    ("line_daily", "daily 24:00"),
    ("line_daily", "daily 6:00"),
    ("plant_weekly", "weekly someday 07:00"),
    ("oem_monthly", "monthly 31 08:00"),  # 1-28 only, every month has it
    ("alert", "daily 08:00"),
    ("shift_end", "shift_end 06:00"),
    ("nope", "daily 06:00"),
    ("line_daily", ""),
])
def test_bad_schedules_are_refused(kind, text):
    with pytest.raises(StoreInvalidInput):
        n.parse_schedule(kind, text)


def test_defaults_by_persona():
    eng = {p.kind: p for p in n.default_prefs("engineer")}
    assert eng["shift_end"].enabled and eng["line_daily"].enabled and not eng["plant_weekly"].enabled
    mgr = {p.kind: p for p in n.default_prefs("manager")}
    assert mgr["plant_weekly"].enabled and mgr["plant_weekly"].schedule == "weekly mon 07:00"
    assert not mgr["shift_end"].enabled
    mnt = {p.kind: p for p in n.default_prefs("maintenance")}
    assert mnt["my_work"].enabled and mnt["my_work"].schedule == "daily 06:00"
    for persona in n.PERSONAS:
        prefs = n.default_prefs(persona)
        assert [p.kind for p in prefs] == list(n.KINDS)
        assert {p.kind: p for p in prefs}["alert"].enabled
        assert all("teams" not in p.channels and "slack" not in p.channels for p in prefs)   # team channels opt-in
        for p in prefs:
            n.parse_schedule(p.kind, p.schedule)


def test_effective_prefs_overlay_saved_rows():
    uid = uuid4()
    row = SimpleNamespace(kind="line_daily", enabled=False, channels=["slack"], schedule="daily 17:30",
                          quiet_start=time(22), quiet_end=time(6), tz="Europe/Berlin")
    got = n.effective_prefs(uid, "engineer", [row])
    assert got.get("line_daily") == n.Pref("line_daily", False, ("slack",), "daily 17:30", "chosen")
    assert got.get("shift_end").source == "default"
    assert (got.quiet_start, got.quiet_end, got.tz) == (time(22), time(6), "Europe/Berlin")
    assert n.effective_prefs(uid, "engineer", []).tz == "UTC"


def test_check_pref_normalises_and_refuses_unknown_channels():
    p = n.check_pref(n.PrefIn("line_daily", True, ("email", "email", "in_app"), "Daily 18:00"))
    assert p.channels == ("email", "in_app") and p.schedule == "daily 18:00"
    with pytest.raises(StoreInvalidInput):
        n.check_pref(n.PrefIn("line_daily", True, ("sms",), "daily 18:00"))
    with pytest.raises(StoreInvalidInput):
        n.check_pref(n.PrefIn("oem_monthly", True, ("email",), "monthly 1 08:00"))   # not a member preference


def test_email_settings_never_store_a_password():
    ok = n.check_channel_config("email", {"host": "smtp.example.com", "port": "587", "sender": "plant@example.com",
                                          "password_env": "SMTP_PASSWORD"})
    assert ok == {"host": "smtp.example.com", "port": 587, "sender": "plant@example.com", "username": None,
                  "password_env": "SMTP_PASSWORD", "starttls": True}
    for bad in ({"host": "smtp.example.com", "sender": "a@b.co", "password": "x"},
                {"host": "smtp example", "sender": "a@b.co"},
                {"host": "smtp.example.com", "sender": "not-an-email"},
                {"host": "smtp.example.com", "sender": "a@b.co", "port": 70000},
                {"host": "smtp.example.com", "sender": "a@b.co", "password_env": "lower-case"}):
        with pytest.raises(StoreInvalidInput):
            n.check_channel_config("email", bad)


def test_webhooks_only_on_vendor_hosts_over_https():
    assert n.check_channel_config("teams", {"webhook_url": "https://acme.webhook.office.com/webhookb2/abc"})
    assert n.check_channel_config("teams", {"webhook_url": "https://prod-1.westeurope.logic.azure.com/wf/x"})
    assert n.check_channel_config("slack", {"webhook_url": "https://hooks.slack.com/services/T/B/x"})
    for channel, url in (("slack", "http://hooks.slack.com/services/x"),
                         ("slack", "https://hooks.slack.com.evil.example/x"),
                         ("slack", "https://10.0.0.5/x"),
                         ("teams", "https://webhook.office.com.evil.example/x"),
                         ("teams", "https://user@acme.webhook.office.com/x"),
                         ("teams", "https://acme.webhook.office.com:8443/x"),
                         ("teams", "")):
        with pytest.raises(StoreInvalidInput):
            n.check_channel_config(channel, {"webhook_url": url})
    with pytest.raises(StoreInvalidInput):
        n.check_channel_config("sms", {})


def test_mask_url_hides_the_token():
    m = n.mask_url("https://hooks.slack.com/services/T000/B000/SECRETxyz123")
    assert m == "https://hooks.slack.com/…xyz123" and "SECRET" not in m


def test_check_tz():
    assert n.check_tz("UTC") == "UTC"
    assert n.check_tz("Europe/Berlin") == "Europe/Berlin"
    with pytest.raises(StoreInvalidInput):
        n.check_tz("Mars/Olympus")


def test_check_delivery_needs_exactly_one_owner():
    base = dict(kind="alert", channel="email", dedupe_key="k", subject="s")
    with pytest.raises(StoreInvalidInput):
        n.check_delivery(n.DeliveryIn(**base))
    with pytest.raises(StoreInvalidInput):
        n.check_delivery(n.DeliveryIn(**base, tenant_id=uuid4(), oem_org_id=uuid4()))
    with pytest.raises(StoreInvalidInput):
        n.check_delivery(n.DeliveryIn(**{**base, "kind": "gossip"}, tenant_id=uuid4()))
    ok = n.check_delivery(n.DeliveryIn(**{**base, "subject": "  "}, tenant_id=uuid4()))
    assert ok.subject == "alert"
