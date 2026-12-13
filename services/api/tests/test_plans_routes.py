"""Plans, pilot criteria, quotes and referrals (brief 115) on in-memory stores. No network, no LLM.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app.
The DB-backed repository is covered in packages/store/tests/test_plans_db.py.
"""
from __future__ import annotations

import hashlib
from datetime import date

import pytest
import store
from plans_fake import FakePlans

from api.routes import plans as routes

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

SCOPES = frozenset({"plant:read", "plant:write"})
TODAY = date(2026, 12, 8)


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    repo = FakePlans(db)
    monkeypatch.setattr(store, "plans", repo, raising=False)
    monkeypatch.setattr(routes, "load_view", lambda *a, **k: None)   # the stop-log read needs a real database (brief 184)
    client, who = make_client(routes.router)
    client.app.dependency_overrides[routes.get_plans_today] = lambda: TODAY
    who.current = principal(scopes=SCOPES)
    s = FakeSession(TENANT_A, USER_A)
    plant = db.insert(s, "plant", name="Plant North")
    l1 = db.insert(s, "line", plant_id=plant.id, name="Filler line 1")
    for n in range(2, 6):
        db.insert(s, "line", plant_id=plant.id, name=f"Line {n}")
    return {"client": client, "who": who, "db": db, "repo": repo, "plant": plant, "line": l1}


def start_pilot(env, criteria=None, activate=True):
    """Starts a pilot (it begins as "proposed"); by default also activates it, as IT sign-off would."""
    c = env["client"]
    body = {"line_id": str(env["line"].id), "start_date": "2027-01-04", "fiscal_year_start_month": 1,
            "criteria": criteria or [{"key": "discontinued_no_spare", "target": 10}, {"key": "mttr_repeat_faults"}]}
    r = c.post(f"/plants/{env['plant'].id}/pilot", json=body)
    assert r.status_code == 201, r.text
    if not activate:
        return r.json()
    r = c.post(f"/plans/{r.json()['plan']['id']}/status", json={"status": "active"})
    assert r.status_code == 200, r.text
    return r.json()


def test_pilot_starts_as_proposed_until_it_signs_off(env):
    c = env["client"]
    p = start_pilot(env, activate=False)
    assert p["plan"]["status"] == "proposed"
    assert c.get(f"/plans/{p['plan']['id']}").json()["plan"]["status"] == "proposed"
    assert c.post(f"/plants/{env['plant'].id}/pilot", json={
        "line_id": str(env["line"].id), "criteria": [{"key": "discontinued_no_spare", "target": 10}, {"key": "mttr_repeat_faults"}],
        "start_date": "2027-01-04"}).status_code == 409  # a proposed pilot still counts as running
    assert c.post(f"/plans/{p['plan']['id']}/status", json={"status": "active"}).json()["plan"]["status"] == "active"


def test_pricing_shows_the_free_pilot_first_and_prices_for_n_lines(env):
    r = env["client"].get("/pricing", params={"lines": 5})
    assert r.status_code == 200
    j = r.json()
    assert j["messaging"][0] == "First line free for 30 days."
    assert (j["book"]["first_line"], j["book"]["extra_line"], j["book"]["plant_cap"]) == (6000, 3000, 12000)
    assert "to test with design partners" in j["book"]["status_note"]
    assert [(p["kind"], p["amount"]) for p in j["plans"]] == [("pilot", 0), ("line", 18000), ("plant", 12000)]
    assert j["recommended"] == "plant"
    assert {c["key"] for c in j["criteria"]} >= {"discontinued_no_spare", "mttr_repeat_faults", "cited_rungs_check_out"}
    assert env["client"].get("/pricing", params={"lines": 0}).status_code == 422


def test_start_pilot_with_criteria(env):
    p = start_pilot(env, activate=False)
    plan = p["plan"]
    assert (plan["kind"], plan["status"], plan["amount"], plan["start_date"], plan["end_date"]) == (
        "pilot", "proposed", 0, "2027-01-04", "2027-02-02")
    assert p["results_due"] == "2027-01-28"
    assert [(c["key"], c["target"], c["met"], c["suggested_met"]) for c in p["criteria"]] == [
        ("discontinued_no_spare", 10, None, None), ("mttr_repeat_faults", 20, None, None)]
    assert p["criteria"][0]["label"].startswith("Flags at least 10 discontinued")
    assert p["summary"]["headline"] == "0 of 2 success criteria met and confirmed; 2 still to confirm."


@pytest.mark.parametrize("criteria,msg", [
    ([{"key": "discontinued_no_spare"}], "2 to 3"),
    ([{"key": "discontinued_no_spare"}, {"key": "nope"}], "unknown"),
    ([{"key": "discontinued_no_spare"}, {"key": "mttr_repeat_faults", "target": 300}], "at most 100"),
])
def test_start_pilot_rejects_bad_criteria(env, criteria, msg):
    r = env["client"].post(f"/plants/{env['plant'].id}/pilot",
                           json={"line_id": str(env["line"].id), "start_date": "2027-01-04", "criteria": criteria})
    assert r.status_code == 422 and msg in r.text


def test_one_live_pilot_per_plant(env):
    start_pilot(env)
    r = env["client"].post(f"/plants/{env['plant'].id}/pilot",
                           json={"line_id": str(env["line"].id), "start_date": "2027-01-04",
                                 "criteria": [{"key": "discontinued_no_spare"}, {"key": "mttr_repeat_faults"}]})
    assert r.status_code == 409


def test_evidence_suggests_and_a_person_confirms(env):
    c = env["client"]
    pid = start_pilot(env)["plan"]["id"]
    r = c.post(f"/plans/{pid}/criteria/discontinued_no_spare/evidence",
               json={"text": "Line health report: 14 discontinued parts with no spare", "value": 14,
                     "ref": "pilot_result:0001"})
    assert r.status_code == 200, r.text
    crit = r.json()
    assert (crit["observed"], crit["suggested_met"], crit["met"]) == (14, True, None)
    r = c.post(f"/plans/{pid}/criteria/discontinued_no_spare/confirm", json={"met": True})
    assert r.json()["met"] is True and r.json()["confirmed_at"]
    r = c.post(f"/plans/{pid}/criteria/mttr_repeat_faults/evidence", json={"text": "MTTR 50 to 45 min", "value": 10})
    assert r.json()["suggested_met"] is False
    c.post(f"/plans/{pid}/criteria/mttr_repeat_faults/confirm", json={"met": False})
    got = c.get(f"/plans/{pid}").json()
    assert got["summary"]["headline"] == "1 of 2 success criteria met and confirmed."
    assert c.delete(f"/plans/{pid}/criteria/mttr_repeat_faults/confirm").json()["met"] is None
    assert c.post(f"/plans/{pid}/criteria/line_live_hours/confirm", json={"met": True}).status_code == 404
    # criteria are agreed up front: they cannot change once one is confirmed
    r = c.put(f"/plans/{pid}/criteria", json={"criteria": [{"key": "line_live_hours"}, {"key": "stop_hours_avoided"}]})
    assert r.status_code == 409


def test_results_pdf_is_stable_and_cobranded_when_referred(env):
    c = env["client"]
    pid = start_pilot(env)["plan"]["id"]
    c.post(f"/plans/{pid}/criteria/discontinued_no_spare/evidence", json={"text": "14 parts", "value": 14})
    c.post(f"/plans/{pid}/criteria/discontinued_no_spare/confirm", json={"met": True})
    a = c.get(f"/plans/{pid}/results.pdf")
    b = c.get(f"/plans/{pid}/results.pdf")
    assert a.status_code == 200 and a.headers["content-type"] == "application/pdf"
    assert a.content.startswith(b"%PDF") and a.content == b.content
    assert c.get(f"/plans/{pid}/results.pdf", params={"cobrand": True}).status_code == 409   # no integrator yet
    assert c.put(f"/plants/{env['plant'].id}/referral",
                 json={"integrator": "Northwind Controls", "code": "NWC-2027"}).status_code == 200
    co = c.get(f"/plans/{pid}/results.pdf", params={"cobrand": True})
    assert co.status_code == 200 and co.content != a.content
    assert co.content == c.get(f"/plans/{pid}/results.pdf", params={"cobrand": True}).content


def test_quote_from_pilot_for_next_budget_year_with_stable_pdf(env):
    c = env["client"]
    pid = start_pilot(env)["plan"]["id"]
    r = c.post(f"/plans/{pid}/quotes", json={"kind": "line", "lines": 2})
    assert r.status_code == 201, r.text
    q = r.json()
    assert (q["kind"], q["lines"], q["amount"], q["start_date"], q["end_date"], q["valid_until"], q["status"]) == (
        "line", 2, 9000, "2027-01-01", "2027-12-31", "2027-02-06", "issued")
    assert q["plan_id"] == pid and q["number"].startswith("Q-20261208-")
    pdf = c.get(f"/quotes/{q['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert q["pdf_ref"] == "sha256:" + hashlib.sha256(pdf.content).hexdigest()
    assert pdf.headers["x-pdf-ref"] == q["pdf_ref"]
    assert c.get(f"/quotes/{q['id']}/pdf").content == pdf.content
    form = c.get(f"/quotes/{q['id']}/order-form.pdf")
    assert form.status_code == 200 and form.content.startswith(b"%PDF") and form.content != pdf.content
    assert form.content == c.get(f"/quotes/{q['id']}/order-form.pdf").content


def test_quote_defaults_to_the_plants_lines_and_cheapest_plan(env):
    c = env["client"]
    pid = start_pilot(env)["plan"]["id"]
    q = c.post(f"/plans/{pid}/quotes", json={}).json()
    assert (q["kind"], q["lines"], q["amount"]) == ("plant", 5, 12000)          # 5 lines: capped plant plan
    q2 = c.post(f"/plans/{pid}/quotes", json={"kind": "line", "lines": 1, "start_date": "2027-03-01"}).json()
    assert (q2["amount"], q2["start_date"], q2["end_date"]) == (6000, "2027-03-01", "2028-02-29")
    assert c.post(f"/plans/{pid}/quotes", json={"lines": 9}).status_code == 422        # more lines than the plant has
    assert c.post(f"/plans/{pid}/quotes", json={"start_date": "2026-11-01"}).status_code == 422
    assert c.post(f"/plans/{pid}/quotes", json={"kind": "pilot"}).status_code == 422
    listed = c.get(f"/plants/{env['plant'].id}/plan").json()
    assert [x["number"] for x in listed["quotes"]] == [q["number"], q2["number"]]


def test_sign_order_form_records_the_signer_and_no_payment_fields(env):
    c = env["client"]
    pid = start_pilot(env)["plan"]["id"]
    q = c.post(f"/plans/{pid}/quotes", json={"kind": "line", "lines": 1}).json()
    r = c.post(f"/quotes/{q['id']}/sign", json={"signed_by_name": "Pat Plant Manager", "signed_on": "2026-12-20"})
    assert r.status_code == 200 and r.json()["status"] == "signed"
    assert c.post(f"/quotes/{q['id']}/sign", json={"signed_by_name": "x", "signed_on": "2026-12-21"}).status_code == 409
    body = c.app.openapi()
    text = str(body).lower()
    for word in ("card_number", "cvv", "iban", "payment_method", "stripe"):
        assert word not in text


def test_plant_plan_page_shows_integrator_and_link(env):
    c = env["client"]
    pid = start_pilot(env)["plan"]["id"]
    c.put(f"/plants/{env['plant'].id}/referral", json={"integrator": "Northwind Controls", "code": "NWC-2027"})
    j = c.get(f"/plants/{env['plant'].id}/plan").json()
    assert j["current"]["id"] == pid
    assert j["referral"]["integrator"] == "Northwind Controls"
    assert j["integrator_link"].endswith("/integrators.html")
    assert j["referral_link"].endswith("/?ref=NWC-2027#waitlist")
    assert j["messaging"][0] == "First line free for 30 days."
    assert j["lines"] == 5
    assert c.delete(f"/plants/{env['plant'].id}/referral").status_code == 204
    assert c.get(f"/plants/{env['plant'].id}/plan").json()["referral"] is None
    assert c.put(f"/plants/{env['plant'].id}/referral", json={"integrator": "x", "code": "no spaces"}).status_code == 422


def test_plan_status_moves(env):
    c = env["client"]
    pid = start_pilot(env)["plan"]["id"]
    assert c.post(f"/plans/{pid}/status", json={"status": "ended"}).json()["plan"]["status"] == "ended"
    assert c.post(f"/plans/{pid}/status", json={"status": "active"}).status_code == 409


def test_scopes_and_tenants(env):
    c, who = env["client"], env["who"]
    pid = start_pilot(env)["plan"]["id"]
    who.current = principal(scopes=frozenset({"plant:read"}))
    assert c.get(f"/plans/{pid}").status_code == 200
    assert c.post(f"/plans/{pid}/quotes", json={}).status_code == 403
    assert c.post(f"/plans/{pid}/criteria/discontinued_no_spare/confirm", json={"met": True}).status_code == 403
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert c.get(f"/plans/{pid}").status_code == 404
    assert c.get(f"/plans/{pid}/results.pdf").status_code == 404
    assert c.get(f"/plants/{env['plant'].id}/plan").status_code == 404


def test_results_view_route_and_pdf_carry_the_answer(env, monkeypatch):
    """Brief 184: GET /plans/{id}/results serves the view; the PDF prints its answer, chart and fairness box."""
    import io
    from datetime import timedelta
    from datetime import datetime as dt, timezone as tz

    from rules import impact

    from api.reports import results_view as rv

    pid = start_pilot(env)["plan"]["id"]
    b, p = impact.ImpactWindow(date(2026, 12, 4), date(2027, 1, 2)), impact.ImpactWindow(date(2027, 1, 4), date(2027, 2, 2))
    st = [impact.ImpactStop(start=dt(d.year, d.month, d.day, 6, tzinfo=tz.utc), end=dt(d.year, d.month, d.day, 6, tzinfo=tz.utc) + timedelta(minutes=m),
                            machine="Filler", fault_code="JAM", ref=f"r{i}")
          for w, m in ((b, 50), (p, 30)) for i, d in enumerate(w.start + timedelta(days=2 * k) for k in range(12))]
    r = impact.compute(baseline=b, pilot=p, stops=st)
    view = rv.build_view(plan_id=pid, plant_name="Plant North", line_name="Filler line 1", sample=False, r=r, used=st)
    monkeypatch.setattr(routes, "load_view", lambda *a, **k: view)
    c = env["client"]
    j = c.get(f"/plans/{pid}/results").json()
    assert j["answer"].startswith("Filler line 1 lost 240 fewer minutes") and len(j["days"]) == 60 and len(j["stops"]) == 24
    assert [x["key"] for x in j["impact"]["checks"]][0] == "min_sample"
    pypdf = pytest.importorskip("pypdf")
    text = "\n".join(pg.extract_text() for pg in pypdf.PdfReader(io.BytesIO(c.get(f"/plans/{pid}/results.pdf").content)).pages)
    assert "Filler line 1 lost 240 fewer minutes" in text and "Is this fair?" in text
