"""E2E (brief 290): a machine stops -> one alert goes to the maintenance person on shift (not to quality, not to someone on
another shift) -> they acknowledge it -> the machine runs again -> resolved. A noisy tag and a chattering stop never page twice.

Uses the in-memory store stand-ins (v3_harness) and a stand-in for ``store.inbox_state``, so it runs without Postgres; the
live reads (``gather``) are replaced by synthetic facts.
"""
from __future__ import annotations

import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

import store  # noqa: E402
from api.routes import live_alerts as routes  # noqa: E402
from rules import live_alerts as la  # noqa: E402
from v3_harness import FakeSession, install_fake_store, make_client, principal  # noqa: E402

NOW = datetime(2026, 12, 9, 9, 0, tzinfo=timezone.utc)
ME = principal().user_id
QUALITY, NIGHT = "00000000-0000-0000-0000-0000000000c1", "00000000-0000-0000-0000-0000000000c2"


@pytest.fixture
def flow(monkeypatch):
    install_fake_store(monkeypatch)
    s = FakeSession(tenant_id=principal().tenant_id, user_id=principal().user_id)
    line = store.lines.create(s, store.plants.create(s, "Sample plant").id, "Sample line")
    rows: dict = {}

    def put(_s, entries, now=None):
        for e in entries:
            rows[e.item_id] = types.SimpleNamespace(item_id=e.item_id, state=e.state, until=e.until, snapshot=e.snapshot, at=now)
        return list(rows.values())

    from store import inbox_state
    monkeypatch.setattr(inbox_state, "put_state", put)
    monkeypatch.setattr(inbox_state, "list_state", lambda _s, now=None: list(rows.values()))
    facts = routes.Facts(shift="A", shift_start=NOW - timedelta(hours=2), people=[
        la.Person(ME, "Maya", "maintenance", "A"), la.Person(QUALITY, "Quinn", "quality", "A"), la.Person(NIGHT, "Nate", "maintenance", "C")])
    facts.machine_names = {"m1": "Filler"}
    facts.stops = [la.StopFact("m1", "Filler", "Bottle jam", NOW - timedelta(minutes=40))]
    facts.history = {"m1|Bottle jam": [4, 5, 6, 6, 7, 8, 9, 10, 11, 12]}          # p90 = 11
    monkeypatch.setattr(routes, "gather", lambda *_: facts)
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    client, _ = make_client(routes.router)
    return client, facts, line.id


def test_stop_alert_ack_resolved(flow):
    c, facts, line = flow
    got = c.get(f"/lines/{line}/live-alerts").json()["alerts"]
    assert len(got) == 1 and got[0]["state"] == "open"
    assert got[0]["sent_to"] == ["Maya"]                        # not Quinn (quality), not Nate (night shift)
    assert got[0]["threshold"] == 11 and "90th percentile of 10 stops" in got[0]["source"]
    assert c.post(f"/lines/{line}/live-alerts/act", json={"alert_id": got[0]["id"], "action": "acknowledge"}).status_code == 200
    assert c.get(f"/lines/{line}/live-alerts").json()["alerts"][0]["state"] == "acknowledged"
    facts.stops = []                                            # running again: the cause is gone
    assert c.get(f"/lines/{line}/live-alerts").json()["alerts"] == []
    assert c.get("/me/live-alerts/weekly").json()["acknowledged"] == 1


def test_noisy_tag_does_not_page(flow):
    c, facts, line = flow
    facts.stops = []
    facts.tags = [la.TagFact("t1", "Level", "m1", NOW - timedelta(seconds=2), True, reports_every_seconds=1)]
    assert c.get(f"/lines/{line}/live-alerts").json()["alerts"] == []


def test_quiet_tag_pages_maintenance_once(flow):
    c, facts, line = flow
    facts.stops = []
    facts.tags = [la.TagFact("t2", "Temp", "m1", NOW - timedelta(minutes=25), True)]
    got = c.get(f"/lines/{line}/live-alerts").json()["alerts"]
    assert [a["kind"] for a in got] == ["tag_quiet"] and got[0]["department"] == "maintenance"
