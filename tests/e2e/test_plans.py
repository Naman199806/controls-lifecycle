"""E2E (brief 115): a plant and its lines through the plants API -> start a free 30-day pilot on one line with
two agreed success criteria -> evidence filled in (as brief 107's tracker would) -> a person confirms each ->
one-page pilot results PDF (and the integrator's co-branded copy) -> a quote for the next budget year -> quote PDF
whose sha256 matches the stored pdf_ref -> order form to sign -> signer recorded. No payment anywhere.

Runs on in-memory store stand-ins (services/api/tests); the real store is covered by
packages/store/tests/test_plans_db.py and services/api/tests/test_plans_db.py. No network, no LLM.
"""
from __future__ import annotations

import hashlib
import io
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))


def pdf_text(data: bytes) -> str:
    pypdf = pytest.importorskip("pypdf")
    return " ".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(data)).pages)


@pytest.fixture
def env(monkeypatch):
    import store

    from api.routes import plans, plants
    from plans_fake import FakePlans
    from v3_harness import install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    monkeypatch.setattr(store, "plans", FakePlans(db), raising=False)
    monkeypatch.setattr(plans, "load_view", lambda *a, **k: None)   # the stop-log read needs a real database (brief 184)
    c, who = make_client(plants.router, plans.router)          # until main.py registers the plans router
    c.app.dependency_overrides[plans.get_plans_today] = lambda: date(2026, 12, 8)
    who.current = principal(scopes=frozenset({"plant:read", "plant:write"}))
    return c


def test_pilot_criteria_evidence_results_quote_order_form(env):
    c = env
    pid = c.post("/plants", json={"name": "Plant North"}).json()["id"]
    line = c.post(f"/plants/{pid}/lines", json={"name": "Filler line 3"}).json()["id"]
    c.post(f"/plants/{pid}/lines", json={"name": "Capper line"})

    # every price shown leads with the free pilot and says it works alongside the CMMS
    page = c.get(f"/plants/{pid}/plan").json()
    assert page["messaging"][0] == "First line free for 30 days." and "CMMS" in page["messaging"][2]
    assert page["current"] is None and page["lines"] == 2

    # 1. start a pilot with 2 criteria agreed up front
    r = c.post(f"/plants/{pid}/pilot", json={
        "line_id": line, "start_date": "2027-01-04", "fiscal_year_start_month": 1,
        "criteria": [{"key": "discontinued_no_spare", "target": 10}, {"key": "mttr_repeat_faults", "target": 20}]})
    assert r.status_code == 201, r.text
    plan = r.json()
    plan_id = plan["plan"]["id"]
    assert (plan["plan"]["status"], plan["plan"]["amount"], plan["results_due"]) == ("proposed", 0, "2027-01-28")
    assert c.post(f"/plans/{plan_id}/status", json={"status": "active"}).status_code == 200  # IT signed off

    # 2. evidence comes in; the rules suggest, a person confirms
    for key, text, value in (("discontinued_no_spare", "Line health report: 14 discontinued parts with no spare", 14),
                             ("mttr_repeat_faults", "Repeat-fault MTTR 48 min -> 35 min (27% lower)", 27)):
        ev = c.post(f"/plans/{plan_id}/criteria/{key}/evidence", json={"text": text, "value": value,
                                                                       "ref": "pilot_result:synthetic"})
        assert ev.status_code == 200 and ev.json()["suggested_met"] is True and ev.json()["met"] is None
        ok = c.post(f"/plans/{plan_id}/criteria/{key}/confirm", json={"met": True})
        assert ok.status_code == 200 and ok.json()["met"] is True
    d = c.get(f"/plans/{plan_id}").json()
    assert d["summary"]["all_met"] and d["summary"]["headline"] == "All 2 success criteria met and confirmed."

    # 3. day 25: one-page results PDF for the budget holder, stable bytes
    res = c.get(f"/plans/{plan_id}/results.pdf")
    assert res.status_code == 200 and res.content == c.get(f"/plans/{plan_id}/results.pdf").content
    txt = pdf_text(res.content)
    assert "All 2 success criteria met and confirmed." in txt and "14 discontinued parts" in txt
    assert "Filler line 3" in txt and "CMMS" in txt

    # the integrator who referred the plant gets a co-branded copy
    assert c.put(f"/plants/{pid}/referral", json={"integrator": "Northwind Controls", "code": "NWC-2027"}).status_code == 200
    co = c.get(f"/plans/{plan_id}/results.pdf", params={"cobrand": True})
    assert "Prepared with Northwind Controls" in pdf_text(co.content)
    page = c.get(f"/plants/{pid}/plan").json()
    assert page["referral"]["integrator"] == "Northwind Controls" and page["referral_link"].endswith("?ref=NWC-2027#waitlist")

    # 4. quote from the results: both lines, per line, starting in next year's budget, valid 60 days
    q = c.post(f"/plans/{plan_id}/quotes", json={"kind": "line"}).json()
    assert (q["lines"], q["amount"], q["start_date"], q["valid_until"]) == (2, 9000, "2027-01-01", "2027-02-06")
    qpdf = c.get(f"/quotes/{q['id']}/pdf")
    assert q["pdf_ref"] == "sha256:" + hashlib.sha256(qpdf.content).hexdigest()
    qt = pdf_text(qpdf.content)
    assert q["number"] in qt and "$9,000" in qt and "First line free for 30 days." in qt
    assert "All 2 success criteria met and confirmed." in qt
    form = pdf_text(c.get(f"/quotes/{q['id']}/order-form.pdf").content)
    assert "Signature" in form and "No payment details are collected" in form
    for word in ("card number", "cvv", "iban", "expiry"):
        assert word not in form.lower()

    # 5. the signed order form is recorded by a person
    s = c.post(f"/quotes/{q['id']}/sign", json={"signed_by_name": "Pat Plant Manager", "signed_on": "2026-12-20"})
    assert s.status_code == 200 and s.json()["status"] == "signed"
