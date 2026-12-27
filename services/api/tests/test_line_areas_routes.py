"""The area filter's routes (brief 346). No Postgres: the store reads are fakes; tests/e2e covers the real rows."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as N

import pytest
from store import line_areas as repo

from downtime_fake import line_stops
from api.routes import focus, line_areas, personas, rounds, shifts, stop_reasons
from cov267_api_helpers import READ, client_for, install_session

LINE, PLANT, REPORT = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
MACHINES = [str(uuid.UUID(int=n + 1)) for n in range(14)]
AREAS = [{"id": "a1", "name": "Filling", "machine_ids": MACHINES[:6]}, {"id": "a2", "name": "Packing", "machine_ids": MACHINES[6:13]}]
SINCE = datetime(2026, 12, 1, tzinfo=timezone.utc)


@pytest.fixture
def areas(monkeypatch):
    install_session(monkeypatch)
    mine: dict = {}
    state = {"areas": AREAS}
    monkeypatch.setattr(repo, "approved_areas", lambda s, line: N(areas=state["areas"], approved_at=SINCE))
    monkeypatch.setattr(repo, "machine_ids", lambda s, line: MACHINES)
    monkeypatch.setattr(repo, "my_area", lambda s, line: mine.get(line))
    monkeypatch.setattr(repo, "set_my_area", lambda s, line, area: mine.__setitem__(line, area))
    monkeypatch.setattr(repo, "lines_with_areas", lambda s: [N(line_id=LINE, name="Sample line")])
    monkeypatch.setattr(line_areas.downtime_read, "extents", lambda s, line, now=None: line_stops())
    monkeypatch.setattr(repo, "machine_totals", lambda s, line, a, b: {MACHINES[0]: (2, 600, 1), None: (0, 0, 4)})
    return state


def test_filter_numbers_and_my_area(areas):
    c, _ = client_for(line_areas.router, personas.router, scopes=READ)
    got = c.get(f"/lines/{LINE}/area-filter").json()
    assert got["offered"] and got["total"] == 14 and got["not_in_area"] == MACHINES[13:] and got["my_area"] is None
    table = c.get(f"/lines/{LINE}/area-numbers").json()
    assert [a["downtime_seconds"] for a in table["areas"]] == [600, 0, 0] and table["line"]["scrap"] == 5
    assert c.put("/me/profile", json={"my_area": {"line_id": str(LINE), "area_id": "nope"}}).status_code == 422
    repo.set_my_area(None, LINE, "a2")
    assert c.get("/me/areas").json()["lines"][0]["my_area"] == "a2"
    areas["areas"] = []
    assert c.get(f"/lines/{LINE}/area-filter").json()["offered"] is False
    assert c.get(f"/lines/{LINE}/area-numbers").json()["offered"] is False
    assert c.get("/me/areas").json() == {"lines": []}


def test_focus_home_keeps_only_the_area(areas, monkeypatch):
    stops = [N(id=uuid.uuid4(), title="Jam", severity=2, status="open", started_at=SINCE, machine_id=uuid.UUID(m),
               machine="Sample", fault_code=None) for m in (MACHINES[0], MACHINES[7])]
    monkeypatch.setattr(focus, "one_or_none", lambda *a, **kw: N(name="Sample line"))
    monkeypatch.setattr(focus.focus_store, "pilot_start", lambda s, line: None)
    from store.downtime import LineStops
    monkeypatch.setattr(focus.downtime_read, "line_records", lambda s, line, a, b, **kw: LineStops())
    monkeypatch.setattr(focus.cockpit_store, "open_incidents", lambda s, line: stops)
    c, _ = client_for(focus.router, scopes=READ)
    c.app.dependency_overrides[focus.get_focus_today] = lambda: date(2026, 12, 20)
    got = c.get("/focus/home", params={"line_id": str(LINE), "area": "a2"}).json()
    assert got["area_name"] == "Packing" and len(got["open_stops"]) == 1 and got["open_stops_elsewhere"] == 1


def test_rounds_take_the_area(areas, monkeypatch):
    seen: dict = {}
    fake = N(list_rounds=lambda s, plant, **kw: {"teams": [], "rounds": []},
             compliance=lambda s, plant, **kw: seen.update(kw) or {"days": 7, "rounds": [], "teams": [], "trends": []})
    monkeypatch.setattr(rounds, "_repo", lambda: fake)
    c, _ = client_for(rounds.router, scopes=READ)
    query = {"line_id": str(LINE), "area": "a1"}
    assert c.get(f"/plants/{PLANT}/rounds", params=query).status_code == 200
    assert c.get(f"/plants/{PLANT}/rounds/compliance", params=query).status_code == 200
    assert seen["holds"](MACHINES[0]) and not seen["holds"](MACHINES[7])


def test_stop_queue_and_coverage_take_the_area(areas, monkeypatch):
    source = N(line=lambda s, t, line: (PLANT,), stops=lambda s, t, **kw: [], usage=lambda *a: [],
               calendar=lambda s, t, line: None, records=lambda s, line, a, b: line_stops())
    tree = N(reasons=lambda s, t, plant: [], fault_map=lambda *a: {}, is_sample=lambda: True)
    monkeypatch.setattr(stop_reasons, "_source", lambda: source)
    monkeypatch.setattr(stop_reasons, "_loss_tree", lambda: tree)
    c, _ = client_for(stop_reasons.router, scopes=READ)
    queue = c.get(f"/lines/{LINE}/stop-reasons/queue", params={"area": "a1"}).json()
    assert queue["area_name"] == "Filling" and queue["waiting_elsewhere"] == 0
    assert c.get(f"/lines/{LINE}/stop-reasons/coverage", params={"area": "a1"}).status_code == 200


def test_a_shift_report_for_one_area(areas, monkeypatch):
    start = SINCE + timedelta(hours=6)
    report = N(line_id=LINE, start_at=start, end_at=start + timedelta(hours=8), shift_name="A", shift_day=start.date())
    stop = N(planned=False, start=start, end=start + timedelta(minutes=10), machine_id=MACHINES[0])
    monkeypatch.setattr(shifts, "_repo", lambda: N(get_report=lambda s, rid: report))
    monkeypatch.setattr(shifts, "_kpi_inputs", lambda s, line, a, b: ([], [stop], None, None))
    monkeypatch.setattr(shifts, "_load_calendar", lambda s, line: None)
    monkeypatch.setattr(shifts, "_build_facts", lambda *a: {"sections": [
        {"key": "stops", "title": "Stops", "facts": [{"id": "f1", "text": "One jam"}]}]})
    c, _ = client_for(shifts.router, scopes=READ)
    got = c.get(f"/shift-reports/{REPORT}/area", params={"area": "a1"}).json()
    assert got["stops"] == 1 and got["downtime_seconds"] == 600 and got["sections"][0]["facts"][0]["label"] == "F1"
    assert c.get(f"/shift-reports/{REPORT}/area", params={"area": "gone"}).status_code == 404
