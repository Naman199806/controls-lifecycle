""""Does it add up" (brief 379): the route without a database. The real flow is tests/e2e/test_zz_counted_once.py.
Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as N

import store

from api.routes import kpi_check as kc
from cov267_api_helpers import client_for, install_session

LID, MID, CID = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
T0 = datetime(2026, 12, 1, 6, tzinfo=timezone.utc)
NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def _setup(monkeypatch, *, readings=((0, 100), (60, 160)), parts=60, counters=1, removed=None, line=LID):
    install_session(monkeypatch)
    cal = N(tz="UTC", shifts=[{"name": "A", "start": "06:00", "end": "14:00"}])
    values = [N(address="Good", ts=at(m), value=v) for m, v in readings]
    conn = N(id=CID, line_id=LID, raw_removed_before=removed)
    monkeypatch.setattr(store, "lines", N(get=lambda s, i: N(name="Line 4")), raising=False)
    monkeypatch.setattr(store, "machines", N(get=lambda s, i: N(name="Filler", line_id=line)), raising=False)
    monkeypatch.setattr(store, "shifts", N(get_calendar=lambda s, i: cal), raising=False)
    monkeypatch.setattr(store, "kpi_check", N(live_counts=lambda s, l, a, b: [
        N(machine_id=str(MID), started_at=at(0), good=parts)] if parts is not None else []), raising=False)
    monkeypatch.setattr(store, "connections", N(
        list_connections=lambda s, **kw: N(items=[conn] * counters),
        get_map=lambda s, c: [N(address="Good", machine_id=MID, role="good_count",
                              params={"ideal_cycle_seconds": 2})],
        last_before=lambda s, c, a, addr: [v for v in values if v.ts < a][-1:],
        signals_between=lambda s, c, a, b, addresses=None: [v for v in values if a <= v.ts < b],
        gaps_between=lambda s, c, a, b: []), raising=False)
    monkeypatch.setattr(store, "source_clock", N(active=lambda s, c: None), raising=False)
    c, _ = client_for(kc.router)
    c.app.dependency_overrides[kc.get_now] = lambda: NOW
    return c


def _get(c, start=T0):
    return c.get(f"/lines/{LID}/kpi-check/adds-up", params={"machine_id": str(MID), "shift_start": start.isoformat()})


def test_it_says_whether_the_parts_are_the_counters_difference(monkeypatch):
    body = _get(_setup(monkeypatch)).json()
    assert (body["status"], body["difference"], body["parts"], body["reasons"]) == ("adds_up", 60, 60, [])
    body = _get(_setup(monkeypatch, readings=((0, 100), (30, 5), (60, 9)), parts=9)).json()
    assert (body["status"], body["difference"], body["parts"]) == ("explained", -91, 9)
    body = _get(_setup(monkeypatch, parts=40)).json()
    assert (body["status"], body["reasons"][-1]["kind"], body["reasons"][-1]["parts"]) == ("differs", "hours_differ", -20)


def test_it_says_when_it_cannot_say(monkeypatch):
    for kwargs, why in (({"counters": 0}, "no_counter"), ({"counters": 2}, "two_counters"),
                        ({"removed": at(60)}, "readings_removed"), ({"readings": ()}, "no_reading")):
        body = _get(_setup(monkeypatch, **kwargs)).json()
        assert (body["status"], body["cannot_say"]) == ("cannot_say", why)


def test_only_an_ended_shift_of_a_machine_on_the_line(monkeypatch):
    assert _get(_setup(monkeypatch), at(1)).status_code == 422
    assert _get(_setup(monkeypatch), at(5 * 24 * 60)).status_code == 422
    assert _get(_setup(monkeypatch, line=uuid.uuid4())).status_code == 404
