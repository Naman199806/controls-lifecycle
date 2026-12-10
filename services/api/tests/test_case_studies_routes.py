"""Case study routes (brief 136) on in-memory store stand-ins. The metric rule is the real rules.case_study."""
from __future__ import annotations

import re
from datetime import date
from uuid import uuid4

import pytest

PLANT, LINE = "Acme Foods Dayton", "Bottling line 3"


@pytest.fixture
def env(monkeypatch):
    import store

    from api.routes import case_studies as routes
    from api.routes import plans, plants
    from case_studies_fake import FakeCaseStudies, no_session, orders_for
    from plans_fake import FakePlans
    from references_fake import FakePilots
    from v3_harness import install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    fplans = FakePlans(db)
    pilots = FakePilots()
    cs = FakeCaseStudies(fplans, pilots)
    monkeypatch.setattr(store, "plans", fplans, raising=False)
    monkeypatch.setattr(store, "case_studies", cs, raising=False)
    c, who = make_client(plants.router, plans.router, routes.router)
    c.app.dependency_overrides[plans.get_plans_today] = lambda: date(2026, 12, 8)
    c.app.dependency_overrides[routes.get_approval_db] = lambda: no_session
    c.app.dependency_overrides[routes.get_public_case_studies] = lambda: cs.public_studies
    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))

    def ended_pilot(*, end=True, results=True, orders=True):
        pid = c.post("/plants", json={"name": PLANT}).json()["id"]
        line = c.post(f"/plants/{pid}/lines", json={"name": LINE}).json()["id"]
        plan = c.post(f"/plants/{pid}/pilot", json={"line_id": line, "start_date": "2027-01-04",
                                                     "criteria": [{"key": "discontinued_no_spare", "target": 3}, {"key": "stop_hours_avoided", "target": 4}]})
        assert plan.status_code == 201, plan.text
        plan_id = plan.json()["plan"]["id"]
        c.post(f"/plans/{plan_id}/status", json={"status": "active"})
        p = pilots.start(line)
        s = type("S", (), {"tenant_id": who.current.tenant_id, "user_id": str(who.current.user_id)})()
        if results:
            r = pilots.add_result(s, p.id, kind="parts_found", value=14, unit="parts",
                                  summary="Found 14 discontinued parts", evidence_ids=["device:a"])
            pilots.confirm_result(s, r.id)
            est = pilots.add_result(s, p.id, kind="stop_avoided", value=6, unit="hours", summary="Avoided a stop")
            pilots.confirm_result(s, est.id)                # confirmed, but an avoided stop is still an estimate
            pilots.add_result(s, p.id, kind="parts_found", value=99, unit="parts", summary="Unconfirmed")
        if orders:
            cs.orders[line] = orders_for(date(2027, 1, 4), before_hours=[6] * 10, after_hours=[2] * 10)
        if end:
            c.post(f"/plans/{plan_id}/status", json={"status": "ended"})
        return plan_id

    return c, who, cs, ended_pilot


def draft(c, plan_id, **kw):
    body = {"title": "14 discontinued parts found; MTTR from 360 to 120 minutes",
            "summary": "In a 30 day pilot the line solved 10 faults.", **kw}
    r = c.post(f"/plans/{plan_id}/case-studies", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_preview_shows_measured_results_and_explains_estimates(env):
    c, _, _, ended_pilot = env
    plan_id = ended_pilot()
    pv = c.get(f"/plans/{plan_id}/case-study/preview").json()
    keys = [m["key"] for m in pv["shown"]]
    assert keys == ["faults_solved", "mttr", "repeat_stops_measured", "downtime_recovered", "discontinued_parts"]
    ttf = pv["shown"][1]
    assert (ttf["before"], ttf["after"]) == (360.0, 120.0) and ttf["window"] and ttf["before_window"]
    assert pv["shown"][3]["value"] == 2400.0          # 3600 - 1200 minutes a month (rules.impact)
    assert all(m["window"] and m["source"] for m in pv["shown"])
    assert [e["key"] for e in pv["excluded"]] == ["result_stop_avoided"]
    assert "estimate" in pv["excluded"][0]["reason"]
    assert "measured" in pv["source"]


def test_no_study_before_the_pilot_ends_or_without_measured_results(env):
    c, _, _, ended_pilot = env
    plan_id = ended_pilot(end=False)
    assert c.post(f"/plans/{plan_id}/case-studies", json={"title": "x"}).status_code == 409
    bare = ended_pilot(results=False, orders=False)
    r = c.post(f"/plans/{bare}/case-studies", json={"title": "x"})
    assert r.status_code == 409 and "measured" in r.json()["error"]["message"]


def test_the_body_cannot_carry_numbers_in(env):
    c, _, _, ended_pilot = env
    plan_id = ended_pilot()
    st = draft(c, plan_id, metrics=[{"key": "x", "value": 999}])
    assert all(m["value"] != 999 for m in st["metrics"])
    assert st["anonymized"] is True and st["who"] == "A manufacturing plant" and st["quote_text"] is None


def test_send_refuses_invented_numbers_and_plant_names(env):
    c, _, _, ended_pilot = env
    plan_id = ended_pilot()
    sid = draft(c, plan_id)["id"]
    c.patch(f"/case-studies/{sid}", json={"summary": "Downtime fell 40% in a 30 day pilot."})
    r = c.post(f"/case-studies/{sid}/send", json={"contact_name": "Dana Ruiz"})
    assert r.status_code == 422 and "40" in r.json()["error"]["message"]
    c.patch(f"/case-studies/{sid}", json={"summary": "Acme Foods Dayton solved 10 faults."})
    r = c.post(f"/case-studies/{sid}/send", json={"contact_name": "Dana Ruiz"})
    assert r.status_code == 422 and "names the plant" in r.json()["error"]["message"]


def test_signed_link_approve_with_own_quote_then_publish_and_withdraw(env):
    c, _, _, ended_pilot = env
    plan_id = ended_pilot()
    sid = draft(c, plan_id, anonymized_label="A packaging plant in the Southeast")["id"]
    sent = c.post(f"/case-studies/{sid}/send", json={"contact_name": "Dana Ruiz", "contact_email": "dana@example.com"})
    assert sent.status_code == 200, sent.text
    token = sent.json()["token"]
    assert sent.json()["approval_path"].endswith(token) and sent.json()["study"]["status"] == "sent_for_approval"
    assert c.patch(f"/case-studies/{sid}", json={"title": "changed"}).status_code == 409     # frozen once sent

    view = c.get(f"/public/case-study-approvals/{token}")
    assert view.status_code == 200 and view.headers["cache-control"] == "no-store"
    assert view.json()["who"] == "A packaging plant in the Southeast"
    assert c.post(f"/case-studies/{sid}/publish").status_code == 409                       # not approved yet

    ok = c.post(f"/public/case-study-approvals/{token}/approve", json={
        "approver_name": "Dana Ruiz", "approver_role": "Maintenance manager",
        "quote_text": "We stopped guessing which spares we were missing."})
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    assert c.get(f"/public/case-study-approvals/{token}").status_code == 404               # used once
    st = c.get(f"/case-studies/{sid}").json()
    assert st["quote_text"] == "We stopped guessing which spares we were missing."
    assert st["quote_by"] == "Maintenance manager"                                         # no name when anonymized
    assert st["quote_approved_at"] and st["approval"]["approver_name"] == "Dana Ruiz"
    assert c.get("/public/case-studies").json()["studies"] == []                           # approved is not public

    pub = c.post(f"/case-studies/{sid}/publish")
    assert pub.status_code == 200 and pub.json()["public"] is True
    lst = c.get("/public/case-studies")
    assert lst.headers["cache-control"] == "public, max-age=60"
    [p] = lst.json()["studies"]
    assert p["who"] == "A packaging plant in the Southeast" and PLANT not in str(p) and "Dana" not in str(p)
    assert all("source" not in m for m in p["metrics"]) and all(m["window"] for m in p["metrics"])

    assert c.post(f"/case-studies/{sid}/withdraw").json()["status"] == "withdrawn"
    assert c.get("/public/case-studies").json()["studies"] == []


def test_the_plant_name_only_with_explicit_approval(env):
    c, _, _, ended_pilot = env
    plan_id = ended_pilot()
    sid = draft(c, plan_id)["id"]
    c.patch(f"/case-studies/{sid}", json={"anonymized": False})
    assert c.post(f"/case-studies/{sid}/send", json={"contact_name": "Dana"}).status_code == 422   # no display name
    c.patch(f"/case-studies/{sid}", json={"plant_display_name": "Acme Foods"})
    token = c.post(f"/case-studies/{sid}/send", json={"contact_name": "Dana"}).json()["token"]
    body = {"approver_name": "Dana Ruiz", "approver_role": "Plant manager"}
    r = c.post(f"/public/case-study-approvals/{token}/approve", json=body)
    assert r.status_code == 422 and "name" in r.json()["error"]["message"]
    r = c.post(f"/public/case-study-approvals/{token}/approve", json={**body, "plant_name_approved": True})
    assert r.status_code == 200
    st = c.get(f"/case-studies/{sid}").json()
    assert st["who"] == "Acme Foods" and st["approval"]["plant_name_approved"] is True


def test_request_changes_returns_to_draft_with_the_note(env):
    c, _, _, ended_pilot = env
    sid = draft(c, ended_pilot())["id"]
    token = c.post(f"/case-studies/{sid}/send", json={"contact_name": "Dana"}).json()["token"]
    r = c.post(f"/public/case-study-approvals/{token}/request-changes",
               json={"approver_name": "Dana", "note": "Say bottling, not packaging."})
    assert r.status_code == 200 and r.json()["status"] == "draft"
    st = c.get(f"/case-studies/{sid}").json()
    assert st["status"] == "draft" and "bottling" in st["change_request"]
    assert c.get(f"/public/case-study-approvals/{token}").status_code == 404


def test_unknown_and_malformed_links_are_404(env):
    c, *_ = env
    assert c.get("/public/case-study-approvals/csa_nope").status_code == 404
    assert c.get("/public/case-study-approvals/sbx_other").status_code == 404


def test_demo_data_cannot_publish(env):
    c, who, cs, ended_pilot = env
    cs.demo_tenants.add(str(who.current.tenant_id))
    sid = draft(c, ended_pilot())["id"]
    assert c.get("/case-studies").json()["demo_data"] is True
    token = c.post(f"/case-studies/{sid}/send", json={"contact_name": "Dana"}).json()["token"]
    c.post(f"/public/case-study-approvals/{token}/approve", json={"approver_name": "D", "approver_role": "R"})
    r = c.post(f"/case-studies/{sid}/publish")
    assert r.status_code == 409 and "demo" in r.json()["error"]["message"]


def test_list_shows_ended_pilots_and_studies(env):
    c, _, _, ended_pilot = env
    plan_id = ended_pilot()
    draft(c, plan_id)
    out = c.get("/case-studies").json()
    assert [p["plan_id"] for p in out["ended_pilots"]] == [plan_id] and out["ended_pilots"][0]["studies"] == 1
    assert len(out["studies"]) == 1 and out["demo_data"] is False


def test_pdf_is_one_page(env):
    c, _, _, ended_pilot = env
    sid = draft(c, ended_pilot())["id"]
    r = c.get(f"/case-studies/{sid}/pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    assert len(re.findall(rb"/Type\s*/Page(?!s)", r.content)) == 1                       # one page
    assert b"Not published" in r.content or b"FlateDecode" in r.content


def test_unknown_study_is_404_and_unconfirmed_results_never_appear(env):
    c, _, _, ended_pilot = env
    plan_id = ended_pilot()
    assert c.get(f"/case-studies/{uuid4()}").status_code == 404
    pv = c.get(f"/plans/{plan_id}/case-study/preview").json()
    assert all(m["value"] != 99 for m in pv["shown"]) and all("99" not in e["label"] for e in pv["excluded"])
