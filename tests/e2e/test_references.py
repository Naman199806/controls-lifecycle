"""E2E (brief 119, with 107 + 115): pilot results -> draft story -> plant edits and approves anonymised -> on the
Customers page -> withdrawn -> gone.

Plant and line through the plants API -> free pilot plan with 2 criteria -> the line's pilot on the tracker -> a
result recorded and confirmed by a person (it becomes plan evidence) -> the criterion confirmed -> the pilot ends ->
the AI words a story from the confirmed facts only (FakeLLM) -> the plant edits, adds its own quote, picks an
anonymised label and approves with a name -> GET /public/references lists it and the Customers page renders it ->
withdrawn -> gone from both. Runs on in-memory store stand-ins (services/api/tests). No network.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
LABEL = "Tier 1 automotive supplier, Ohio"


@pytest.fixture
def env(monkeypatch):
    import store
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse, Usage

    from api.routes import pilot, plans, plants, references
    from plans_fake import FakePlans
    from references_fake import FakePilots, FakeReferences
    from v3_harness import install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    fplans = FakePlans(db)
    pilots = FakePilots()
    refs = FakeReferences(fplans, pilots)
    monkeypatch.setattr(store, "plans", fplans, raising=False)
    monkeypatch.setattr(store, "references", refs, raising=False)
    monkeypatch.setattr(pilot, "_store", lambda: pilots)
    c, who = make_client(plants.router, plans.router, pilot.router, references.router)
    c.app.dependency_overrides[plans.get_plans_today] = lambda: date(2026, 12, 8)
    c.app.dependency_overrides[references.get_public_stories] = lambda: refs.public_stories
    words = {"title": "14 parts with no spare, found in a 30 day pilot",
             "problem": "The plant wanted to find parts with no spare before they stopped the line.",
             "found": "Racklore found 14 discontinued parts with no spare; the plant confirmed each one.",
             "cites": ["F1", "F2", "F3", "G1"]}
    llm = FakeLLM([LLMResponse(text=json.dumps(words), model="fake-model-1", usage=Usage(0, 0))])
    c.app.dependency_overrides[references.get_story_llm] = lambda: llm
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "review:write", "ai:use"}))
    return c, pilots, llm


def customers_page(c) -> str:
    from api.routes.references import PublicReferencesOut, write_customers_page

    page = (ROOT / "apps" / "landing" / "customers.html").read_text(encoding="utf-8")
    return write_customers_page(page, PublicReferencesOut(**c.get("/public/references").json()).stories)


def test_pilot_results_to_approved_story_on_the_customers_page_then_withdrawn(env):
    c, pilots, llm = env
    pid = c.post("/plants", json={"name": "Plant North"}).json()["id"]
    line = c.post(f"/plants/{pid}/lines", json={"name": "Press line 3"}).json()["id"]
    plan = c.post(f"/plants/{pid}/pilot", json={
        "line_id": line, "start_date": "2027-01-04",
        "criteria": [{"key": "discontinued_no_spare", "target": 10}, {"key": "stop_hours_avoided", "target": 4}]})
    assert plan.status_code == 201, plan.text
    plan_id = plan.json()["plan"]["id"]
    assert c.post(f"/plans/{plan_id}/status", json={"status": "active"}).status_code == 200  # IT signed off
    p = pilots.start(line, goals=["Find parts with no spare before they stop the line"])

    # the tracker: one result confirmed by a person (it becomes plan evidence), one left unconfirmed
    r = c.post(f"/pilots/{p.id}/results", json={"kind": "parts_found", "value": 14, "unit": "parts",
                                                "summary": "Found 14 discontinued parts with no spare"})
    assert r.status_code == 201, r.text
    c.post(f"/pilots/{p.id}/results", json={"kind": "stop_avoided", "value": 9, "unit": "hours",
                                            "summary": "Maybe avoided a stop"})
    assert c.post(f"/pilot-results/{r.json()['id']}/confirm").json()["confirmed"] is True
    assert c.post(f"/plans/{plan_id}/criteria/discontinued_no_spare/confirm", json={"met": True}).status_code == 200
    assert c.post(f"/plans/{plan_id}/reference-story").status_code == 409          # not before the pilot ends
    assert c.post(f"/plans/{plan_id}/status", json={"status": "ended"}).status_code == 200

    # draft: the AI words it from confirmed facts only, never sees the plant's name
    d = c.post(f"/plans/{plan_id}/reference-story")
    assert d.status_code == 201, d.text
    st = d.json()["story"]
    assert d.json()["ai_status"] == "ok" and st["status"] == "draft" and st["public"] is False
    assert {m["source"].split(":")[0] for m in st["metrics"]} == {"pilot_result", "pilot_criteria", "plan"}
    assert not any(m["value"] == 9 for m in st["metrics"])
    prompt = llm.calls[0]["messages"][0].text
    assert "Plant North" not in prompt and "Press line 3" not in prompt
    sid = st["id"]
    assert "data-story" not in customers_page(c)

    # the plant edits, reviews, picks anonymised and approves with a name
    assert c.patch(f"/reference-stories/{sid}", json={"found": "Racklore found 14 parts and saved 9 hours."}).status_code == 200
    bad = c.post(f"/reference-stories/{sid}/submit")
    assert bad.status_code == 422 and "9" in bad.json()["error"]["message"]        # 9 was never confirmed
    c.patch(f"/reference-stories/{sid}", json={"found": "Racklore found 14 discontinued parts with no spare."})
    assert c.post(f"/reference-stories/{sid}/submit").json()["status"] == "plant_review"
    c.patch(f"/reference-stories/{sid}", json={"anonymised": True, "anonymised_label": LABEL,
                                               "quote": "It found what our spares list had missed.",
                                               "quote_by": "Maintenance manager"})
    assert "data-story" not in customers_page(c)                                   # nothing public before approval
    ok = c.post(f"/reference-stories/{sid}/approve", json={"approved_by_name": "Dana Ruiz"})
    assert ok.status_code == 200 and ok.json()["public"] is True

    page = customers_page(c)
    assert f'data-story="{sid}"' in page and LABEL in page and "14 discontinued parts" in page
    assert "It found what our spares list had missed." in page and "Maintenance manager" in page
    assert "Plant North" not in page and "Dana Ruiz" not in page and "data-ref-empty" not in page

    # withdrawn: gone from the API and the page
    assert c.post(f"/reference-stories/{sid}/withdraw").json()["status"] == "withdrawn"
    assert c.get("/public/references").json()["stories"] == []
    page = customers_page(c)
    assert sid not in page and LABEL not in page and "data-ref-empty" in page
