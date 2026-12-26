"""Briefs 313 and 341 without a database: the replay and motion routes over stand-in store reads (Postgres covers the
real ones in test_replay_routes.py)."""
from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
import store
import v3_harness
from store import motion as motion_repo
from store import replay as repo

from api.routes import replay as routes

NOW = datetime(2026, 12, 7, 20, 0, tzinfo=timezone.utc)
LINE, FILLER, CAPPER, CONNECTION = uuid4(), uuid4(), uuid4(), uuid4()


def _calendar():
    shift = SimpleNamespace(name="A", start="06:00", end="22:00")
    return SimpleNamespace(tz="UTC", shifts=[shift], planned_output=None)


@pytest.fixture
def api(monkeypatch):
    client, _ = v3_harness.make_client(routes.router)
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    monkeypatch.setattr(routes, "tenant_db", lambda principal: nullcontext(object()))
    monkeypatch.setattr(routes, "_load_calendar", lambda s, line_id: _calendar())
    machines = [SimpleNamespace(id=FILLER, name="Filler"), SimpleNamespace(id=CAPPER, name="Capper")]
    monkeypatch.setattr(store.lines, "get", lambda s, line_id: None)
    monkeypatch.setattr(store.machines, "list", lambda s, **kw: SimpleNamespace(items=machines))
    monkeypatch.setattr(store.connections, "line_gaps", lambda s, *a: [])
    at = NOW - timedelta(minutes=30)
    monkeypatch.setattr(repo, "latest_record", lambda s, *a: at)
    monkeypatch.setattr(repo, "stops", lambda s, *a: [repo.Stop(FILLER, "faulted", at, None, "JAM", "Jam", False)])
    monkeypatch.setattr(repo, "seen", lambda s, *a, **kw: {CAPPER: [(at, NOW)]})
    monkeypatch.setattr(repo, "buffers", lambda s, *a: [repo.Buffer(CAPPER, "Buffer level", "units", [(at, 12.0)])])
    monkeypatch.setattr(repo, "unassigned_stops", lambda s, *a: 2)
    counter = motion_repo.Counter(FILLER, CONNECTION, "good", NOW, {"collector": "quiet", "quiet_since": at.isoformat()},
                                  "1", {})
    monkeypatch.setattr(motion_repo, "counters", lambda s, line_id: [counter])
    monkeypatch.setattr(motion_repo, "readings",
                        lambda s, *a: [(NOW - timedelta(minutes=2), 0.0), (NOW - timedelta(minutes=1), 90.0)])
    return client


def test_replay_gives_the_shift_its_stops_records_and_buffers(api):
    d = api.get(f"/lines/{LINE}/replay").json()
    assert d["shift"]["start"].startswith("2026-12-07T06:00") and d["unassigned_stops"] == 2
    by_id = {m["id"]: m for m in d["machines"]}
    assert by_id[str(FILLER)]["stops"][0]["state"] == "faulted"
    assert by_id[str(CAPPER)]["buffers"][0]["points"][0]["value"] == 12.0
    asked = api.get(f"/lines/{LINE}/replay", params={"start": "2026-12-06T10:00:00Z"}).json()
    assert asked["shift"]["start"].startswith("2026-12-06T06:00")
    assert api.get(f"/lines/{LINE}/replay", params={"start": "2027-01-01T10:00:00"}).status_code == 422


def test_motion_gives_rates_levels_and_why_a_live_counter_is_silent(api):
    by_id = {m["id"]: m for m in api.get(f"/lines/{LINE}/motion").json()["machines"]}
    filler, capper = by_id[str(FILLER)], by_id[str(CAPPER)]
    assert filler["steps"][0]["per_min"] == 90.0 and filler["silent"] == "quiet" and filler["running"] is True
    assert capper["counter"] is False and capper["levels"][0]["points"][0]["value"] == 12.0
    past = api.get(f"/lines/{LINE}/motion", params={"start": (NOW - timedelta(hours=1)).isoformat()}).json()
    assert [m["silent"] for m in past["machines"]] == [None, None]
    assert api.get(f"/lines/{LINE}/motion", params={"start": NOW.isoformat()}).status_code == 422
