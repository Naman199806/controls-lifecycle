"""Brief 316 without a database: the plant map and its live states over stand-in store reads (Postgres covers the real
ones in test_plant_map_routes.py)."""
from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
import store
import v3_harness
from store import live, plant_map as repo, portfolio as st

from api.routes import plant_map as routes

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
PLANT, OTHER, LINE, BARE, M1, M2 = (uuid4() for _ in range(6))


@pytest.fixture
def api(monkeypatch):
    client, _ = v3_harness.make_client(routes.router)
    who = {"plants": [(str(PLANT), "Sample plant"), (str(OTHER), "Second plant")], "is_admin": False,
           "is_operations": False, "team_plants": {str(PLANT)}}
    monkeypatch.setattr(routes.rollup_routes, "SqlSource", lambda: SimpleNamespace(access=lambda p: who))
    fact = SimpleNamespace(base=SimpleNamespace(line_id=str(LINE), oee=0.71, sample=True),
                           marks=[SimpleNamespace(reason="own definition")])
    monkeypatch.setattr(routes.portfolio_routes, "_source",
                        lambda: SimpleNamespace(lines=lambda *a: ([], None, "2026-W49")))
    monkeypatch.setattr(routes.portfolio_routes, "definition_id", lambda: "standard")
    monkeypatch.setattr(st, "compare", lambda *a, **kw: (None, [fact]))
    monkeypatch.setattr(routes, "tenant_db", lambda principal: nullcontext(object()))
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    monkeypatch.setattr(store.lines, "list", lambda s, **kw: SimpleNamespace(
        items=[SimpleNamespace(id=LINE, name="Juice line"), SimpleNamespace(id=BARE, name="Water line")]))
    plan = SimpleNamespace(places={str(LINE): [[0, 0], [1, 0], [1, 1]]}, width_mm=10.0, depth_mm=5.0,
                           background_svg="<svg/>", source_name="plan.dxf", updated_at=NOW)
    drawing = SimpleNamespace(width_mm=10.0, depth_mm=5.0,
                              shapes=[SimpleNamespace(kind="machine", footprint=[[0, 0], [1, 1], [0, 1]])])
    monkeypatch.setattr(repo, "get", lambda s, plant_id: plan)
    monkeypatch.setattr(repo, "line_drawings", lambda s, ids: {str(LINE): drawing})
    monkeypatch.setattr(repo, "machines_by_line", lambda s, ids: {str(LINE): [M1, M2]})
    monkeypatch.setattr(live, "machine_states", lambda s, ids: {
        M1: SimpleNamespace(state="faulted", since=NOW, last_seen=NOW),
        M2: SimpleNamespace(state="running", since=None, last_seen=NOW - timedelta(days=1))})
    return client


def test_the_map_places_each_line_with_its_oee_and_only_for_a_plant_you_may_open(api):
    d = api.get(f"/plants/{PLANT}/map").json()
    juice, water = d["lines"]
    assert juice["oee"] == 0.71 and juice["marks"] == ["own definition"] and juice["drawing"]["shapes"]
    assert water["footprint"] is None and water["oee"] is None and water["oee_band"] == "none"
    assert [p["id"] for p in d["plants"]] == [str(PLANT)] and d["plan"]["source_name"] == "plan.dxf"
    assert api.get(f"/plants/{OTHER}/map").status_code == 403
    assert api.get(f"/plants/{uuid4()}/map").status_code == 404


def test_live_counts_only_machines_that_reported_lately(api):
    juice, water = api.get(f"/plants/{PLANT}/map/live").json()["lines"]
    assert (juice["state"], juice["machines"], juice["reporting"]) == ("faulted", 2, 1)
    assert (water["state"], water["machines"]) == ("unknown", 0)


def test_a_plan_that_is_not_a_drawing_or_places_that_make_no_sense_are_refused(api):
    url = f"/plants/{PLANT}/map"
    assert api.post(f"{url}/preview", files={"file": ("plan.pdf", b"x")}).status_code == 422
    big = b"0" * (routes.MAX_PLAN_BYTES + 1)
    assert api.post(f"{url}/preview", files={"file": ("plan.dxf", big)}).status_code == 413
    assert api.post(f"{url}/preview", files={"file": ("plan.dxf", b"not a drawing")}).status_code == 422
    assert api.post(f"{url}/plan", files={"file": ("plan.dxf", b"x")}, data={"places": "{"}).status_code == 422
