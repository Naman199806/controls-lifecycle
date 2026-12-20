"""Alerts people trust, live (brief 290): the route on the in-memory store.

``gather`` (the only function that reads live data and the people tree) and ``store.inbox_state`` are stood in for, so the
flow runs without a database: stop -> alert -> ack -> resolved, routing to the right person, snooze, 'not useful'.
"""
from __future__ import annotations

import types
from datetime import datetime, timedelta, timezone

import pytest

import store
from api.routes import live_alerts as r
from rules import live_alerts as la
from v3_harness import FakeSession, install_fake_store, make_client, principal

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
ME = principal().user_id
OTHER = "00000000-0000-0000-0000-0000000000c3"


class Inbox:
    """In-memory stand-in for store.inbox_state (own rows only)."""
    def __init__(self):
        self.rows = {}

    def list_state(self, s, now=None):
        return [e for e in self.rows.values() if e.state != "snoozed" or e.until >= now]

    def put_state(self, s, entries, now=None):
        for e in entries:
            self.rows[e.item_id] = types.SimpleNamespace(item_id=e.item_id, state=e.state, until=e.until, snapshot=e.snapshot, at=now)
        return list(self.rows.values())



@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    s = FakeSession(tenant_id=principal().tenant_id, user_id=principal().user_id)
    ln = store.lines.create(s, store.plants.create(s, "Plant").id, "Line 1")
    facts = r.Facts(shift="A", shift_start=NOW - timedelta(hours=4),
                    people=[la.Person(ME, "Maya", "maintenance"), la.Person(OTHER, "Quinn", "quality")])
    facts.machine_names = {"m1": "Filler"}
    facts.stops = [la.StopFact("m1", "Filler", "Bottle jam", NOW - timedelta(minutes=30))]
    inbox = Inbox()
    from store import inbox_state
    monkeypatch.setattr(inbox_state, "list_state", inbox.list_state)
    monkeypatch.setattr(inbox_state, "put_state", inbox.put_state)
    monkeypatch.setattr(r, "gather", lambda s_, line_id, now: facts)
    monkeypatch.setattr(r, "_now", lambda: NOW)
    client, who = make_client(r.router)
    return client, facts, ln.id, inbox


def test_stop_alerts_then_ack_then_resolved(env):
    c, facts, line, _ = env
    a = c.get(f"/lines/{line}/live-alerts").json()
    assert len(a["alerts"]) == 1
    al = a["alerts"][0]
    assert al["state"] == "open" and al["kind"] == "long_stop" and al["sent_to"] == ["Maya"]
    assert al["value"] == 30 and al["threshold"] == 15 and "default" in al["source"] and "usual longest" in al["why"]

    assert c.post(f"/lines/{line}/live-alerts/act", json={"alert_id": al["id"], "action": "acknowledge"}).status_code == 200
    assert c.get(f"/lines/{line}/live-alerts").json()["alerts"][0]["state"] == "acknowledged"

    facts.stops = []                                                        # the machine started again
    assert c.get(f"/lines/{line}/live-alerts").json()["alerts"] == []       # nothing live: nothing to show


def test_not_routed_to_someone_in_another_department_or_off_shift(env):
    c, facts, line, _ = env
    facts.people = [la.Person(ME, "Maya", "maintenance", shift="B"), la.Person(OTHER, "Quinn", "maintenance", "A")]
    out = c.get(f"/lines/{line}/live-alerts").json()
    assert out["alerts"] == []                                              # Maya is off shift: Quinn gets it, not her
    facts.people = [la.Person(ME, "Maya", "quality")]
    out = c.get(f"/lines/{line}/live-alerts").json()
    assert out["alerts"] == [] and out["nobody_on_shift"] == ["maintenance"]


def test_snooze_and_not_useful_keep_it_quiet(env):
    c, _, line, _ = env
    aid = c.get(f"/lines/{line}/live-alerts").json()["alerts"][0]["id"]
    assert c.post(f"/lines/{line}/live-alerts/act", json={"alert_id": aid, "action": "snooze"}).status_code == 422
    out = c.post(f"/lines/{line}/live-alerts/act", json={"alert_id": aid, "action": "snooze", "snooze_hours": 2}).json()
    assert out["snoozed_until"]
    assert c.get(f"/lines/{line}/live-alerts").json()["alerts"] == []
    c.post(f"/lines/{line}/live-alerts/act", json={"alert_id": aid, "action": "not_useful"})
    assert c.get(f"/lines/{line}/live-alerts").json()["alerts"] == []
    w = c.get("/me/live-alerts/weekly").json()
    assert w["not_useful"] == 1 and w["handled"] == 1 and w["useful_pct"] == 0.0


def test_chattering_stop_is_one_alert_with_a_count(env):
    c, facts, line, _ = env
    facts.faults = [la.FaultFact("m1", "Filler", "E104", NOW - timedelta(minutes=m)) for m in (50, 30, 10)]
    out = c.get(f"/lines/{line}/live-alerts").json()
    assert sorted(a["kind"] for a in out["alerts"]) == ["long_stop", "repeat_fault"]


def test_act_on_another_lines_alert_is_refused(env):
    c, _, line, _ = env
    bad = c.post(f"/lines/{line}/live-alerts/act", json={"alert_id": "long_stop:other-line:m1|x", "action": "acknowledge"})
    assert bad.status_code == 422
    assert c.post(f"/lines/{line}/live-alerts/act", json={"alert_id": "x", "action": "dance"}).status_code == 422
