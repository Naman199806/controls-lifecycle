"""E2E (brief 116): a plant and a line through the plants API -> start a pilot -> send the security pack link to IT
(the clock holds) -> the reviewer, with no login, reads the pack and asks a question -> the plant admin answers ->
the reviewer approves with their name -> the 30-day clock starts that day -> day 25: results stage and the results
PDF -> the quote from the pilot results offers the plant plan next to the per-line price. Before the pilot is over
no price the plant sees shows a plant cap (in the app or on the landing pricing page).

Runs on in-memory store stand-ins (services/api/tests); the real store is covered by
packages/store/tests/test_it_review_db.py and services/api/tests/test_it_review_db.py. No network, no LLM.
"""
from __future__ import annotations

import io
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
NOW = datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc)


def pdf_text(data: bytes) -> str:
    pypdf = pytest.importorskip("pypdf")
    return " ".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(data)).pages)


class Clock:
    now = NOW


@pytest.fixture
def env(monkeypatch):
    from api.routes import it_review, plans, plants
    from it_review_fake import install
    from v3_harness import install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    monkeypatch.setattr(plans, "load_view", lambda *a, **k: None)   # the stop-log read needs a real database (brief 184)
    install(monkeypatch, db)
    c, who = make_client(plants.router, plans.router, it_review.router)   # until main.py registers them
    clock = Clock()
    ov = c.app.dependency_overrides
    ov[plans.get_plans_today] = lambda: clock.now.date()
    ov[it_review.get_review_today] = lambda: clock.now.date()
    ov[it_review.get_review_now] = lambda: clock.now
    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    return c, clock


def test_pack_link_question_answer_approval_clock_and_day_25_report(env):
    c, clock = env
    pid = c.post("/plants", json={"name": "Plant North"}).json()["id"]
    line = c.post(f"/plants/{pid}/lines", json={"name": "Filler line 3"}).json()["id"]
    for n in range(2, 6):
        c.post(f"/plants/{pid}/lines", json={"name": f"Line {n}"})

    # before any pilot: per-line price only, plant pricing after the pilot
    page = c.get(f"/plants/{pid}/plan").json()
    assert page["messaging"][0] == "First line free for 30 days."
    assert "plant pricing after your pilot" in page["messaging"][1] and "$12,000" not in " ".join(page["messaging"])

    plan = c.post(f"/plants/{pid}/pilot", json={
        "line_id": line, "criteria": [{"key": "discontinued_no_spare", "target": 10},
                                      {"key": "mttr_repeat_faults", "target": 20}]}).json()
    plan_id = plan["plan"]["id"]

    # 1. the plant admin sends the security pack link to IT: the clock holds
    sent = c.post(f"/plans/{plan_id}/it-review/send", json={"reviewer_name": "Ida IT",
                                                            "reviewer_email": "ida@plant.example"}).json()
    assert sent["clock"]["stage"] == "it_review" and sent["clock"]["days_left"] is None
    token = sent["link"].removeprefix("/it-review/")

    # 2. IT opens the link (no login): pack, read-only proof per source, checklist
    pack = c.get(f"/public/it-review/{token}").json()
    assert pack["plant_name"] == "Plant North" and len(pack["permissions"]) == 4
    assert all(p["we_never"] for p in pack["permissions"]) and len(pack["checklist"]) == 6

    # 3. IT asks a question; the admin sees it and answers with a link to the pack
    assert c.post(f"/public/it-review/{token}/questions", json={
        "question": "Does the collector need an inbound firewall rule?", "name": "Ida IT"}).status_code == 201
    admin = c.get(f"/plans/{plan_id}/it-review").json()
    assert admin["review"]["status"] == "questions" and admin["open_questions"] == 1
    qid = admin["questions"][0]["id"]
    assert c.post(f"/plans/{plan_id}/it-review/questions/{qid}/answer", json={
        "answer": "No. It connects out over HTTPS 443 and listens on no port.", "answered_by": "Pat Admin",
        "doc_links": ["docs/security/read-only.md"]}).status_code == 200
    assert c.get(f"/public/it-review/{token}").json()["questions"][0]["answered_by"] == "Pat Admin"

    # 4. three days later IT approves: day 1 is today
    clock.now = NOW + timedelta(days=3)
    ok = c.post(f"/public/it-review/{token}/decision", json={
        "decision": "approved", "name": "Ida IT", "checklist": [i["key"] for i in pack["checklist"]]})
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    cl = c.get(f"/plans/{plan_id}/clock").json()
    assert (cl["stage"], cl["start"], cl["day"], cl["days_left"], cl["results_due"]) == (
        "active", "2027-01-07", 1, 30, "2027-01-31")

    # 5. day 25: the results stage and the results PDF for the budget holder
    clock.now = NOW + timedelta(days=3 + 24)
    cl = c.get(f"/plans/{plan_id}/clock").json()
    assert (cl["stage"], cl["day"]) == ("results", 25)
    for key, value in (("discontinued_no_spare", 14), ("mttr_repeat_faults", 27)):
        c.post(f"/plans/{plan_id}/criteria/{key}/evidence", json={"text": f"Observed {value}", "value": value})
        c.post(f"/plans/{plan_id}/criteria/{key}/confirm", json={"met": True})
    txt = pdf_text(c.get(f"/plans/{plan_id}/results.pdf").content)
    assert "All 2 success criteria met and confirmed." in txt and "07 Jan 2027" in txt

    # 6. after the pilot: decision, and the quote offers the plant plan next to the per-line price
    clock.now = NOW + timedelta(days=3 + 30)
    cl = c.get(f"/plans/{plan_id}/clock").json()
    assert (cl["stage"], cl["days_left"], cl["budget_year_start"]) == ("decision", 0, "2028-01-01")
    q = c.post(f"/plans/{plan_id}/quotes", json={"kind": "plant"}).json()
    assert (q["kind"], q["lines"], q["amount"]) == ("plant", 5, 12000)
    assert any("Per line, these 5 lines would be $18,000 a year." in n for n in q["notes"])
    assert "$18,000" in pdf_text(c.get(f"/quotes/{q['id']}/pdf").content)


def test_no_review_needed_starts_the_clock_at_once(env):
    c, clock = env
    pid = c.post("/plants", json={"name": "Plant South"}).json()["id"]
    line = c.post(f"/plants/{pid}/lines", json={"name": "Press line"}).json()["id"]
    plan_id = c.post(f"/plants/{pid}/pilot", json={
        "line_id": line, "criteria": [{"key": "line_live_hours"}, {"key": "stop_hours_avoided"}]}).json()["plan"]["id"]
    r = c.post(f"/plans/{plan_id}/it-review/not-needed", json={"by_name": "Pat Admin"}).json()
    assert r["review"]["not_needed"] and (r["clock"]["stage"], r["clock"]["start"]) == ("active", "2027-01-04")


def test_landing_pricing_page_has_no_plant_cap_before_a_pilot():
    page = (ROOT / "apps" / "landing" / "pricing.html").read_text(encoding="utf-8")
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))
    assert 'data-price="plant_cap"' not in page and "capped" not in text.lower() and "cap for" not in page
    assert "$" not in text                                   # no list prices; quoted after the pilot
    assert "first line free for 30 days" in text.lower()
    sec = (ROOT / "apps" / "landing" / "security.html").read_text(encoding="utf-8").lower()
    assert "before the first call" in sec and "clock" in sec and "read-only" in sec
