"""E2E (briefs 107 + 115): the pilot tracker fills in the pilot plan's success criteria.

Plant and line through the plants API -> free pilot plan with 2 criteria -> the line's pilot on the tracker ->
a result recorded ("found 12 parts") -> nothing on the plan until a person confirms it -> confirmed: the
matching criterion shows the evidence and the rule check says met -> a person confirms the criterion.

Runs on in-memory store stand-ins (services/api/tests). No network, no LLM.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path
from uuid import UUID, uuid4

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))


@pytest.fixture
def env(monkeypatch):
    import store

    from api.routes import pilot, plans, plants
    from plans_fake import FakePlans
    from test_pilot_plan_links import FakePilotStore
    from v3_harness import install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    monkeypatch.setattr(store, "plans", FakePlans(db), raising=False)
    pst = FakePilotStore()
    monkeypatch.setattr(pilot, "_store", lambda: pst)
    c, who = make_client(plants.router, plans.router, pilot.router)
    c.app.dependency_overrides[plans.get_plans_today] = lambda: date(2026, 12, 8)
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "review:write"}))
    return c, pst


def test_confirmed_tracker_result_becomes_plan_evidence(env):
    from test_pilot_plan_links import _Pilot

    c, pst = env
    pid = c.post("/plants", json={"name": "Plant North"}).json()["id"]
    line = c.post(f"/plants/{pid}/lines", json={"name": "Filler line 3"}).json()["id"]
    plan = c.post(f"/plants/{pid}/pilot", json={
        "line_id": line, "start_date": "2027-01-04", "fiscal_year_start_month": 1,
        "criteria": [{"key": "discontinued_no_spare", "target": 10}, {"key": "stop_hours_avoided", "target": 4}]})
    assert plan.status_code == 201, plan.text
    plan_id = plan.json()["plan"]["id"]
    assert c.post(f"/plans/{plan_id}/status", json={"status": "active"}).status_code == 200  # IT signed off
    p = _Pilot(id=uuid4(), line_id=UUID(line))
    pst.pilots[p.id] = p

    r = c.post(f"/pilots/{p.id}/results", json={"kind": "parts_found", "value": 12, "unit": "parts",
                                                "summary": "Found 12 discontinued parts with no spare"})
    assert r.status_code == 201, r.text
    crit = {x["key"]: x for x in c.get(f"/plans/{plan_id}").json()["criteria"]}
    assert crit["discontinued_no_spare"]["evidence"] == []          # waits for a person

    assert c.post(f"/pilot-results/{r.json()['id']}/confirm").json()["confirmed"] is True
    crit = {x["key"]: x for x in c.get(f"/plans/{plan_id}").json()["criteria"]}
    d = crit["discontinued_no_spare"]
    assert [e["text"] for e in d["evidence"]] == ["Pilot tracker, confirmed result: Found 12 discontinued parts with no spare"]
    assert d["observed"] == 12 and d["suggested_met"] is True and d["met"] is None
    assert crit["stop_hours_avoided"]["evidence"] == []

    # the criterion itself is still a person's call
    ok = c.post(f"/plans/{plan_id}/criteria/discontinued_no_spare/confirm", json={"met": True}).json()
    assert ok["met"] is True
