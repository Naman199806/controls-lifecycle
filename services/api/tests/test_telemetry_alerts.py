"""Brief 291: alert delivery. One notification per cause, a pluggable sink, secrets only from the environment."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from api.core.telemetry_alerts import AlertManager, LogSink, WebhookSink, repeat_after, sinks_from_env
from api.core.telemetry_rules import Alert

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


class Rec:
    name = "rec"

    def __init__(self):
        self.events = []

    def send(self, event):
        self.events.append(event)


class Broken:
    name = "broken"

    def send(self, event):
        raise RuntimeError("down")


def alert(key="site_silent:t:L1", sev="page"):
    return Alert(key, "site_silent", sev, "Site L1 is silent", tenant_id="t", site="L1")


def test_a_cause_notifies_once_then_once_when_it_clears():
    rec = Rec()
    m = AlertManager([rec], repeat=None)
    m.update([alert()], NOW)
    m.update([alert()], NOW + timedelta(minutes=1))
    m.update([alert()], NOW + timedelta(minutes=2))
    assert [e["state"] for e in rec.events] == ["firing"]
    m.update([], NOW + timedelta(minutes=3))
    assert [e["state"] for e in rec.events] == ["firing", "resolved"]


def test_a_long_lasting_cause_repeats_after_the_repeat_interval_not_before():
    rec = Rec()
    m = AlertManager([rec], repeat=timedelta(hours=1))
    m.update([alert()], NOW)
    m.update([alert()], NOW + timedelta(minutes=59))
    assert len(rec.events) == 1
    m.update([alert()], NOW + timedelta(minutes=61))
    assert [e["state"] for e in rec.events] == ["firing", "firing"]


def test_two_causes_notify_separately():
    rec = Rec()
    m = AlertManager([rec], repeat=None)
    m.update([alert("a"), alert("b")], NOW)
    assert sorted(e["key"] for e in rec.events) == ["a", "b"]


def test_a_broken_sink_never_stops_the_others_or_raises():
    rec = Rec()
    m = AlertManager([Broken(), rec], repeat=None)
    m.update([alert()], NOW)
    assert len(rec.events) == 1


def test_payload_has_no_free_text_beyond_the_sentence():
    rec = Rec()
    AlertManager([rec]).update([alert()], NOW)
    assert set(rec.events[0]) == {"state", "kind", "severity", "message", "tenant_id", "site", "key", "at"}


def test_log_sink_writes_a_structured_line(caplog):
    with caplog.at_level(logging.WARNING, logger="api.ops.alert"):
        LogSink().send({"state": "firing", "kind": "site_silent", "severity": "page", "message": "m", "key": "k"})
    assert any(r.name == "api.ops.alert" and r.levelno == logging.ERROR for r in caplog.records)


def test_webhook_sink_posts_json_with_a_bearer_token_from_env():
    seen = {}

    class Client:
        def post(self, url, json, headers, timeout):
            seen.update(url=url, json=json, headers=headers)

            class R:
                def raise_for_status(self):
                    pass
            return R()

    sinks = sinks_from_env({"OPS_ALERT_WEBHOOK_URL": "https://hooks.example.test/x", "OPS_ALERT_WEBHOOK_TOKEN": "s3cret"})
    assert [s.name for s in sinks] == ["log", "webhook"]
    hook = sinks[1]
    hook._client = Client()
    hook.send({"state": "firing"})
    assert seen["url"] == "https://hooks.example.test/x" and seen["headers"] == {"Authorization": "Bearer s3cret"}


def test_no_webhook_without_the_env_and_the_token_is_optional():
    assert [s.name for s in sinks_from_env({})] == ["log"]
    assert WebhookSink("https://x.test").token is None


def test_repeat_setting_from_env():
    assert repeat_after({}) == timedelta(hours=1)
    assert repeat_after({"OPS_ALERT_REPEAT_MIN": "0"}) is None
    assert repeat_after({"OPS_ALERT_REPEAT_MIN": "x"}) == timedelta(hours=1)
