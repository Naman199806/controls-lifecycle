"""Design-partner program, reference stories and reference calls (brief 119) on in-memory stores. FakeLLM, no network.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app with the plans router.
The DB-backed repository is covered in packages/store/tests/test_references_db.py and tests/test_references_db.py.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
import store
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from plans_fake import FakePlans
from references_fake import FakePilots, FakeReferences

from api.routes import plans as plan_routes
from api.routes import references as routes

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

SCOPES = frozenset({"plant:read", "plant:write", "ai:use"})
ROOT = Path(__file__).resolve().parents[3]


def reply(title, problem, found, cites):
    return LLMResponse(text=json.dumps({"title": title, "problem": problem, "found": found, "cites": cites}),
                       model="fake-model-1", usage=Usage(0, 0))


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    plans = FakePlans(db)
    pilots = FakePilots()
    refs = FakeReferences(plans, pilots)
    monkeypatch.setattr(store, "plans", plans, raising=False)
    monkeypatch.setattr(store, "references", refs, raising=False)
    client, who = make_client(plan_routes.router, routes.router)
    client.app.dependency_overrides[plan_routes.get_plans_today] = lambda: date(2026, 12, 8)
    client.app.dependency_overrides[routes.get_public_stories] = lambda: refs.public_stories
    llm = {"fake": None}
    client.app.dependency_overrides[routes.get_story_llm] = lambda: llm["fake"]
    who.current = principal(scopes=SCOPES)
    s = FakeSession(TENANT_A, USER_A)
    plant = db.insert(s, "plant", name="Plant North")
    line = db.insert(s, "line", plant_id=plant.id, name="Filler line 1")
    return {"client": client, "who": who, "db": db, "refs": refs, "pilots": pilots, "plant": plant, "line": line,
            "llm": llm}


def ended_pilot(env, *, confirm=True, end=True):
    c = env["client"]
    r = c.post(f"/plants/{env['plant'].id}/pilot", json={
        "line_id": str(env["line"].id), "start_date": "2027-01-04",
        "criteria": [{"key": "discontinued_no_spare", "target": 10}, {"key": "stop_hours_avoided", "target": 4}]})
    assert r.status_code == 201, r.text
    plan_id = r.json()["plan"]["id"]
    assert c.post(f"/plans/{plan_id}/status", json={"status": "active"}).status_code == 200  # IT signed off
    s = FakeSession(TENANT_A, USER_A)
    p = env["pilots"].start(env["line"].id, goals=["Find parts with no spare before they stop the line"])
    res = env["pilots"].add_result(s, p.id, kind="parts_found", value=14, unit="parts",
                                   summary="Found 14 discontinued parts with no spare", evidence_ids=["device:abc"])
    env["pilots"].add_result(s, p.id, kind="stop_avoided", value=99, unit="hours", summary="Not confirmed")
    if confirm:
        env["pilots"].confirm_result(s, res.id)
        c.post(f"/plans/{plan_id}/criteria/discontinued_no_spare/evidence", json={"text": "Line health", "value": 14})
        assert c.post(f"/plans/{plan_id}/criteria/discontinued_no_spare/confirm", json={"met": True}).status_code == 200
    if end:
        assert c.post(f"/plans/{plan_id}/status", json={"status": "ended"}).status_code == 200
    return plan_id


def test_program_terms_match_the_design_partner_doc(env):
    j = env["client"].get("/references").json()
    doc = (ROOT / "docs" / "commercial" / "design-partners.md").read_text(encoding="utf-8")
    for line in j["program"]["you_get"] + j["program"]["we_ask"] + j["program"]["promises"]:
        assert line in doc, line
    assert j["program"]["you_get"][0] == "A free 30-day pilot on one line."
    assert j["stories"] == [] and j["call"] is None and j["ended_pilots"] == []


def test_draft_needs_an_ended_pilot_with_a_confirmed_result(env):
    c = env["client"]
    plan_id = ended_pilot(env, end=False)
    r = c.post(f"/plans/{plan_id}/reference-story")
    assert r.status_code == 409 and "ended" in r.json()["error"]["message"]


def test_draft_without_confirmed_results_is_refused(env):
    plan_id = ended_pilot(env, confirm=False)
    r = env["client"].post(f"/plans/{plan_id}/reference-story")
    assert r.status_code == 409 and "confirmed" in r.json()["error"]["message"]


def test_ai_words_the_story_and_every_metric_is_a_confirmed_fact(env):
    c = env["client"]
    plan_id = ended_pilot(env)
    env["llm"]["fake"] = FakeLLM([reply("14 parts with no spare in a 30 day pilot",
                                        "The plant wanted to find parts with no spare before they stopped the line.",
                                        "Racklore found 14 discontinued parts with no spare.", ["F1", "F2", "F3", "G1"])])
    r = c.post(f"/plans/{plan_id}/reference-story")
    assert r.status_code == 201, r.text
    j = r.json()
    st = j["story"]
    assert j["ai_status"] == "ok" and st["ai_model"] == "fake-model-1" and st["status"] == "draft"
    assert st["title"].startswith("14 parts") and st["public"] is False and st["anonymised"] is True
    sources = sorted(m["source"].split(":")[0] for m in st["metrics"])
    assert sources == ["pilot_criteria", "pilot_result", "plan"]
    assert not any(m["value"] == 99 for m in st["metrics"])                       # the unconfirmed result is absent
    crit = next(m for m in st["metrics"] if m["source"] == "pilot_criteria:discontinued_no_spare")
    assert crit["label"].startswith("Flags at least 10 ") and crit["target"] == 10 and crit["met"] is True
    prompt = env["llm"]["fake"].calls[0]["messages"][0].text
    assert "Plant North" not in prompt and "Filler line 1" not in prompt           # the AI never gets names
    listed = c.get("/references").json()
    assert [x["id"] for x in listed["stories"]] == [st["id"]]
    assert listed["ended_pilots"][0]["plan_id"] == plan_id and listed["ended_pilots"][0]["stories"] == 1


def test_a_failed_ai_draft_falls_back_to_the_template_and_no_ai_scope_skips_it(env):
    c = env["client"]
    plan_id = ended_pilot(env)
    env["llm"]["fake"] = FakeLLM([reply("Saved 40 hours", "p", "Found 14 parts at Plant North.", ["F1"])])
    j = c.post(f"/plans/{plan_id}/reference-story").json()
    assert j["ai_status"] == "failed" and "name" in j["ai_message"]               # the plant's name, refused
    assert j["story"]["ai_model"] is None and j["story"]["title"] == "What a 30-day pilot found on one line"
    assert "Found 14 discontinued parts with no spare: 14 parts" in j["story"]["found"]
    env["who"].current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    j = c.post(f"/plans/{plan_id}/reference-story").json()
    assert j["ai_status"] == "skipped" and j["story"]["title"].startswith("What a 30-day pilot")
    env["llm"]["fake"] = None
    env["who"].current = principal(scopes=SCOPES)
    assert c.post(f"/plans/{plan_id}/reference-story").json()["ai_status"] == "not_configured"


def test_plant_edits_approves_anonymised_and_nothing_is_public_before(env):
    c = env["client"]
    plan_id = ended_pilot(env)
    sid = c.post(f"/plans/{plan_id}/reference-story").json()["story"]["id"]
    pub = lambda: [x["id"] for x in c.get("/public/references").json()["stories"]]   # noqa: E731
    assert pub() == []
    r = c.patch(f"/reference-stories/{sid}", json={"found": "Racklore found 14 parts and saved 8 hours."})
    assert r.status_code == 200
    r = c.post(f"/reference-stories/{sid}/submit")
    assert r.status_code == 422 and "8" in r.json()["error"]["message"]           # 8 is not a confirmed number
    c.patch(f"/reference-stories/{sid}", json={"found": "Racklore found 14 discontinued parts with no spare."})
    assert c.post(f"/reference-stories/{sid}/approve", json={"approved_by_name": "Dana"}).status_code == 409
    assert c.post(f"/reference-stories/{sid}/submit").json()["status"] == "plant_review"
    assert pub() == []
    r = c.post(f"/reference-stories/{sid}/approve", json={"approved_by_name": "Dana"})
    assert r.status_code == 422 and "anonymised" in r.json()["error"]["message"]  # choose how to be named first
    c.patch(f"/reference-stories/{sid}", json={"anonymised_label": "Tier 1 automotive supplier, Ohio",
                                               "quote": "It found what we had missed.", "quote_by": "Maintenance manager"})
    r = c.post(f"/reference-stories/{sid}/approve", json={"approved_by_name": "Dana Plant"})
    assert r.status_code == 200 and r.json()["public"] is True and r.json()["approved_by_name"] == "Dana Plant"
    got = c.get("/public/references")
    assert got.headers["cache-control"] == "public, max-age=60" and got.headers["access-control-allow-origin"] == "*"
    story = got.json()["stories"][0]
    assert story["who"] == "Tier 1 automotive supplier, Ohio" and story["quote_by"] == "Maintenance manager"
    text = got.text
    assert "Dana" not in text and "Plant North" not in text and "device:abc" not in text and "evidence" not in text
    assert c.patch(f"/reference-stories/{sid}", json={"title": "x"}).status_code == 409
    assert c.post(f"/reference-stories/{sid}/withdraw").json()["status"] == "withdrawn"
    assert pub() == []


def test_named_story_and_send_back(env):
    c = env["client"]
    plan_id = ended_pilot(env)
    sid = c.post(f"/plans/{plan_id}/reference-story").json()["story"]["id"]
    c.post(f"/reference-stories/{sid}/submit")
    assert c.post(f"/reference-stories/{sid}/send-back").json()["status"] == "draft"
    c.patch(f"/reference-stories/{sid}", json={"anonymised": False, "display_name": "Acme Stamping"})
    c.post(f"/reference-stories/{sid}/submit")
    assert c.post(f"/reference-stories/{sid}/approve", json={"approved_by_name": "Dana"}).json()["who"] == "Acme Stamping"
    assert c.get("/public/references").json()["stories"][0]["who"] == "Acme Stamping"


def test_reference_call_consent_and_public_flag_without_contact_details(env):
    c = env["client"]
    plan_id = ended_pilot(env)
    sid = c.post(f"/plans/{plan_id}/reference-story").json()["story"]["id"]
    body = {"contact_name": "Pat Lee", "contact_role": "Maintenance manager", "contact_email": "pat@example.com",
            "consent": True, "consent_by_name": "Pat Lee", "availability": "Tuesdays 2-4 pm Eastern", "story_id": sid}
    assert c.put("/references/call", json={**body, "consent": False}).status_code == 422   # consent is required
    r = c.put("/references/call", json=body)
    assert r.status_code == 200 and r.json()["status"] == "active" and r.json()["max_calls_per_quarter"] == 2
    assert c.get("/references/call").json()["contact_name"] == "Pat Lee"
    c.post(f"/reference-stories/{sid}/submit")
    c.patch(f"/reference-stories/{sid}", json={"anonymised_label": "Food plant, Wisconsin"})
    c.post(f"/reference-stories/{sid}/approve", json={"approved_by_name": "Dana"})
    got = c.get("/public/references")
    assert got.json()["stories"][0]["call_available"] is True
    assert "Pat" not in got.text and "example.com" not in got.text                    # never the plant's contact
    assert c.post("/references/call/status", json={"status": "paused"}).json()["status"] == "paused"
    assert c.get("/public/references").json()["stories"][0]["call_available"] is False
    assert c.post("/references/call/status", json={"status": "gone"}).status_code == 422


def test_other_tenant_sees_nothing(env):
    c = env["client"]
    plan_id = ended_pilot(env)
    sid = c.post(f"/plans/{plan_id}/reference-story").json()["story"]["id"]
    env["who"].current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert c.get(f"/reference-stories/{sid}").status_code == 404
    assert c.post(f"/reference-stories/{sid}/withdraw").status_code == 404
    assert c.post(f"/plans/{plan_id}/reference-story").status_code == 404
    assert c.get("/references").json()["stories"] == []
    env["who"].current = principal(scopes=SCOPES)
    assert c.get(f"/reference-stories/{sid}").status_code == 200


def test_customers_section_renders_escaped_and_empty_state(env):
    from store.references import PublicMetric, PublicStory

    st = PublicStory(id=__import__("uuid").uuid4(), who="Tier 1 <b>supplier</b>", title="t & co", problem="",
                     found="Found 14 parts.", quote=None, quote_by=None, approved_on=date(2027, 2, 10),
                     call_available=True, metrics=(PublicMetric("Parts found", 14000.0, "parts", None, None),))
    html = routes.render_customers_section([routes._public_out(st)])
    assert "Tier 1 &lt;b&gt;supplier&lt;/b&gt;" in html and "t &amp; co" in html and "14,000 parts" in html
    assert "Reference call available" in html and "February 10, 2027" in html
    assert "No published stories yet" in routes.render_customers_section([])
    page = "<main><!-- references:start -->\nold\n<!-- references:end --></main>"
    assert "old" not in routes.write_customers_page(page, [])
