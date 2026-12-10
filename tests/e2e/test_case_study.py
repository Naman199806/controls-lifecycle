"""E2E (brief 136, with 107 + 115 + 124): an ended pilot's measured results -> a one-page case study -> the plant approves
on a signed link with its own quote -> published -> withdrawn -> gone from the site.

Plant and line through the plants API -> free pilot plan -> the line's pilot with a result a person confirmed and an
unconfirmed "avoided stop" -> CMMS work orders before and during the pilot -> a done project's OEE result -> the pilot
ends -> preview: measured results with their data windows shown, the estimate left out with its reason -> draft
(anonymized by default) -> an invented number is refused -> sent: the plant contact opens the signed link, approves and
adds a quote in their own words -> published: on /public/case-studies (the references library and the landing customers
page read it) -> the one-page PDF -> withdrawn: gone. A demo tenant can build a study but never publish it. Runs on
in-memory store stand-ins (services/api/tests) and the real rules.case_study. No network, no LLM.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
LABEL = "A packaging plant in the Southeast"


@pytest.fixture
def env(monkeypatch):
    import store

    from api.routes import case_studies, pilot, plans, plants
    from case_studies_fake import FakeCaseStudies, no_session
    from plans_fake import FakePlans
    from references_fake import FakePilots
    from v3_harness import install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    fplans = FakePlans(db)
    pilots = FakePilots()
    cs = FakeCaseStudies(fplans, pilots)
    monkeypatch.setattr(store, "plans", fplans, raising=False)
    monkeypatch.setattr(store, "case_studies", cs, raising=False)
    monkeypatch.setattr(pilot, "_store", lambda: pilots)
    c, who = make_client(plants.router, plans.router, pilot.router, case_studies.router)
    c.app.dependency_overrides[plans.get_plans_today] = lambda: date(2026, 12, 8)
    c.app.dependency_overrides[case_studies.get_approval_db] = lambda: no_session
    c.app.dependency_overrides[case_studies.get_public_case_studies] = lambda: cs.public_studies
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "review:write"}))
    return c, who, cs, pilots


def ended_pilot(c, cs, pilots):
    from case_studies_fake import orders_for

    pid = c.post("/plants", json={"name": "Plant North"}).json()["id"]
    line = c.post(f"/plants/{pid}/lines", json={"name": "Press line 3"}).json()["id"]
    plan = c.post(f"/plants/{pid}/pilot", json={"line_id": line, "start_date": "2027-01-04",
                                                 "criteria": [{"key": "discontinued_no_spare", "target": 10}, {"key": "stop_hours_avoided", "target": 4}]})
    assert plan.status_code == 201, plan.text
    plan_id = plan.json()["plan"]["id"]
    assert c.post(f"/plans/{plan_id}/status", json={"status": "active"}).status_code == 200
    p = pilots.start(line, goals=["Find parts with no spare"])
    r = c.post(f"/pilots/{p.id}/results", json={"kind": "parts_found", "value": 14, "unit": "parts",
                                                "summary": "Found 14 discontinued parts with no spare"})
    assert r.status_code == 201, r.text
    assert c.post(f"/pilot-results/{r.json()['id']}/confirm").json()["confirmed"] is True
    est = c.post(f"/pilots/{p.id}/results", json={"kind": "stop_avoided", "value": 9, "unit": "hours",
                                                  "summary": "Avoided a 9 hour stop"})
    assert c.post(f"/pilot-results/{est.json()['id']}/confirm").status_code == 200    # confirmed, still an estimate
    c.post(f"/pilots/{p.id}/results", json={"kind": "parts_found", "value": 77, "unit": "parts",
                                            "summary": "Not confirmed"})
    cs.orders[line] = orders_for(date(2027, 1, 4), before_hours=[6] * 10, after_hours=[2] * 10)
    cs.projects[line] = [("project-1", {
        "kpi": "oee", "label": "improved", "delta_points": 4.5,
        "before": {"start": "2026-12-01", "end": "2027-01-04", "value": 61.0},
        "after": {"start": "2027-01-04", "end": "2027-02-03", "value": 65.5}})]
    return plan_id


def test_measured_results_to_an_approved_published_case_study_then_withdrawn(env):
    c, _, cs, pilots = env
    plan_id = ended_pilot(c, cs, pilots)
    assert c.post(f"/plans/{plan_id}/case-studies", json={"title": "x"}).status_code == 409   # pilot still running
    assert c.post(f"/plans/{plan_id}/status", json={"status": "ended"}).status_code == 200

    # preview: measured only, each with a data window and a source; the avoided stop is an estimate
    pv = c.get(f"/plans/{plan_id}/case-study/preview").json()
    shown = {m["key"]: m for m in pv["shown"]}
    assert list(shown) == ["faults_solved", "mttr", "repeat_stops_measured", "downtime_recovered", "discontinued_parts",
                           "oee_change"]
    assert shown["faults_solved"]["value"] == 10
    assert (shown["mttr"]["before"], shown["mttr"]["after"]) == (360.0, 120.0)        # rules.impact, minutes
    assert shown["downtime_recovered"]["value"] == 2400.0
    assert (shown["oee_change"]["before"], shown["oee_change"]["after"], shown["oee_change"]["value"]) == (61, 65.5, 4.5)
    assert shown["oee_change"]["window"] == {"start": "2027-01-04", "end": "2027-02-02"}
    assert all(m["window"] and m["source"] for m in pv["shown"])
    assert [(e["key"], "estimate" in e["reason"]) for e in pv["excluded"]] == [("result_stop_avoided", True)]

    # draft: anonymized by default, words only from the client
    d = c.post(f"/plans/{plan_id}/case-studies", json={
        "title": "MTTR fell from 360 to 120 minutes", "anonymized_label": LABEL,
        "summary": "Racklore found 14 discontinued parts and OEE rose 4.5 points in a 30 day pilot."})
    assert d.status_code == 201, d.text
    st = d.json()
    sid = st["id"]
    assert st["anonymized"] is True and st["who"] == LABEL and st["status"] == "draft" and st["public"] is False
    assert not any(m["value"] in (9, 77) for m in st["metrics"])

    # an invented number is refused before the plant sees it
    c.patch(f"/case-studies/{sid}", json={"summary": "Saved 9 hours of downtime."})
    bad = c.post(f"/case-studies/{sid}/send", json={"contact_name": "Dana Ruiz"})
    assert bad.status_code == 422 and "9" in bad.json()["error"]["message"]
    c.patch(f"/case-studies/{sid}", json={"summary": "Racklore found 14 discontinued parts in a 30 day pilot."})

    # sent: the plant contact approves on the signed link with a quote in their own words
    sent = c.post(f"/case-studies/{sid}/send", json={"contact_name": "Dana Ruiz", "contact_email": "dana@example.com"})
    assert sent.status_code == 200, sent.text
    token = sent.json()["token"]
    view = c.get(f"/public/case-study-approvals/{token}").json()
    assert view["who"] == LABEL and [m["key"] for m in view["metrics"]] == list(shown)
    assert c.get("/public/case-studies").json()["studies"] == []                    # nothing public before approval
    ok = c.post(f"/public/case-study-approvals/{token}/approve", json={
        "approver_name": "Dana Ruiz", "approver_role": "Maintenance manager",
        "quote_text": "We finally know which parts could stop us."})
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    st = c.get(f"/case-studies/{sid}").json()
    assert st["approval"]["approver_name"] == "Dana Ruiz" and st["quote_approved_at"]

    # published: on the public list the references library and the landing customers page read
    assert c.post(f"/case-studies/{sid}/publish").json()["status"] == "published"
    [pub] = c.get("/public/case-studies").json()["studies"]
    assert pub["who"] == LABEL and pub["quote"] == "We finally know which parts could stop us."
    assert pub["quote_by"] == "Maintenance manager"
    text = str(pub)
    assert "Plant North" not in text and "Press line 3" not in text and "Dana" not in text

    # the one-page PDF
    pdf = c.get(f"/case-studies/{sid}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    # withdrawn: gone from the site at once
    assert c.post(f"/case-studies/{sid}/withdraw").json()["status"] == "withdrawn"
    assert c.get("/public/case-studies").json()["studies"] == []


def test_a_demo_tenant_can_build_but_never_publish(env):
    c, who, cs, pilots = env
    cs.demo_tenants.add(str(who.current.tenant_id))
    plan_id = ended_pilot(c, cs, pilots)
    c.post(f"/plans/{plan_id}/status", json={"status": "ended"})
    sid = c.post(f"/plans/{plan_id}/case-studies", json={"title": "Demo study"}).json()["id"]
    token = c.post(f"/case-studies/{sid}/send", json={"contact_name": "Sam"}).json()["token"]
    c.post(f"/public/case-study-approvals/{token}/approve", json={"approver_name": "Sam", "approver_role": "Lead"})
    r = c.post(f"/case-studies/{sid}/publish")
    assert r.status_code == 409 and "demo" in r.json()["error"]["message"]
    assert c.get("/public/case-studies").json()["studies"] == []
