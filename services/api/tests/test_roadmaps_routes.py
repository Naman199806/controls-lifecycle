"""Capex roadmap routes (brief 99) on in-memory stores, FakeLLM only.

The router is not registered in api.main yet (lead-owned); these tests mount it on a local app.
The DB-backed repository is covered in packages/store/tests/test_roadmaps_db.py; the real line loader in
test_roadmaps_db.py (here, next to this file).
"""
from __future__ import annotations

import io
import json
import re

import pytest
import store
from parser import Device
from roadmaps_fake import FakeRoadmaps

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from api.routes import roadmaps as routes
from rules import FailureHistory
from rules.roadmap import PartIn, PriceFact, SuccessorOption

from v3_harness import FakeSession, TENANT_A, TENANT_B, USER_A, USER_B, install_fake_store, make_client, principal

RA = "Rockwell Automation"
SCOPES = frozenset({"plant:read", "plant:write", "ai:use"})


def dev(name, cat, *, ctrl=False, slot=None, parent="Local"):
    return Device(name=name, catalog_number=cat, series=None, raw_catalog_number=cat, vendor=RA, firmware="20.11",
                  parent=parent, slot=slot, address=None, keying=None, is_controller=ctrl)


def part(machine, name, cat, status, *, succ=None, kind="needs_migration", price=None, ctrl=False, slot=None,
         failures=0, minutes=0, cites=()):
    return PartIn(
        device_id=f"dev-{name}", machine_id=str(machine.id), machine_name=machine.name, device=dev(name, cat, ctrl=ctrl, slot=slot),
        lifecycle_status=status, lifecycle_source="https://example.test/lifecycle",
        successor=SuccessorOption(catalog_number=succ, vendor=RA, kind=kind, source="https://example.test/successor")
        if succ else None,
        successor_price=PriceFact(amount=price, source="Storeroom MAIN unit cost") if price else None,
        criticality=4, downtime_cost_per_hour=1200,
        failure_history=FailureHistory(failures=failures, downtime_minutes=minutes, citations=list(cites)))


@pytest.fixture
def env(monkeypatch):
    db = install_fake_store(monkeypatch)
    repo = FakeRoadmaps(db)
    monkeypatch.setattr(store, "roadmaps", repo, raising=False)
    client, who = make_client(routes.router)
    who.current = principal(scopes=SCOPES)
    s = FakeSession(TENANT_A, USER_A)
    plant = db.insert(s, "plant", name="Plant North")
    l1 = db.insert(s, "line", plant_id=plant.id, name="Filler line 1")
    l2 = db.insert(s, "line", plant_id=plant.id, name="Line 2")
    filler = store.machines.create(s, l1.id, "Filler PLC cell", criticality=4, downtime_cost_per_hour=1200)
    press = store.machines.create(s, l1.id, "Cap press")
    robot = store.machines.create(s, l1.id, "Palletizer")
    pack = store.machines.create(s, l2.id, "Case packer")
    parts = {
        str(l1.id): [
            part(filler, "PLC", "1756-L61", "discontinued", succ="1756-L83E", price=9000, ctrl=True, slot=0,
                 failures=3, minutes=600, cites=["wo.csv row 4 (WO-11)"]),
            part(filler, "ENBT", "1756-ENBT", "discontinued", succ="1756-EN2T", kind="drop_in", price=1500, slot=1),
            part(filler, "IO1", "1756-IB16", "active", slot=2),
            part(press, "Press PLC", "1769-L32E", "end_of_life", succ="5069-L306ER", kind="needs_program_change",
                 price=4000, ctrl=True),
            part(robot, "Robot ctl", "XR-900", "end_of_life"),
        ],
        str(l2.id): [part(pack, "Packer PLC", "1769-L35E", "discontinued", succ="5069-L310ER", price=6000, ctrl=True)],
    }

    def loader(sess, line_id, as_of):
        line = store.lines.get(sess, line_id)
        return routes.LineFacts(line_id=line.id, line_name=line.name, plant_id=line.plant_id,
                                parts=list(parts.get(str(line_id), [])))

    state = {"llm": None}
    client.app.dependency_overrides[routes.get_parts_loader] = lambda: loader
    client.app.dependency_overrides[routes.get_roadmap_llm] = lambda: state["llm"]
    client.app.dependency_overrides[routes.get_this_year] = lambda: 2027
    return client, who, repo, state, {"plant": plant.id, "l1": l1.id, "l2": l2.id}


def pkg(body, machine):
    return next(p for p in body["packages"]["packages"] if p["machine_name"] == machine)


def test_line_roadmap_lists_packages_with_successors_cost_and_risk(env):
    client, *_, ids = env
    r = client.get(f"/lines/{ids['l1']}/roadmap")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["line_name"] == "Filler line 1" and b["roadmap_id"] is None and b["scenarios"] == []
    filler = pkg(b, "Filler PLC cell")
    assert [p["device_name"] for p in filler["parts"]] == ["PLC", "ENBT"]
    assert "1756-L61 → 1756-L83E" in filler["label"]
    assert filler["cost"] == {"low": 10500, "high": 10500} and filler["cost_basis"] == "catalog"
    assert filler["parts"][0]["verdict"]["label"] == "Rule verdict"
    assert filler["parts"][0]["verdict"]["result"] in ("needs_review", "not_compatible", "compatible")
    assert filler["risk_before"] > filler["risk_after"] and filler["prevents"] == ["wo.csv row 4 (WO-11)"]
    assert filler["value"] > 0
    robot = pkg(b, "Palletizer")
    assert robot["cost"] is None and robot["cost_basis"] == "missing"
    assert b["packages"]["risk_now"] > 0 and b["packages"]["assumptions"]
    assert b["calculator_version"] == "roadmap-1.0" and "Planning estimates" in b["source"]


def test_estimates_scenarios_compare_and_decisions(env):
    client, who, repo, _, ids = env
    line = ids["l1"]
    robot = pkg(client.get(f"/lines/{line}/roadmap").json(), "Palletizer")
    r = client.put(f"/lines/{line}/roadmap/packages/{robot['key']}/estimate",
                   json={"cost": {"low": 30000, "high": 40000}, "note": "OEM quote Q-17"})
    assert r.status_code == 200, r.text
    assert pkg(r.json(), "Palletizer")["cost_basis"] == "entered"
    assert client.put(f"/lines/{line}/roadmap/packages/pkg-000000000000/estimate",
                      json={"cost": {"low": 1, "high": 2}}).status_code == 422
    assert client.put(f"/lines/{line}/roadmap/packages/{robot['key']}/estimate",
                      json={"cost": {"low": 5, "high": 1}}).status_code == 422

    base = client.post(f"/lines/{line}/roadmap/scenarios",
                       json={"name": "Base", "start_year": 2027, "years": 3, "budgets": [12000, 12000, 40000]})
    assert base.status_code == 201, base.text
    sb = base.json()
    assert sb["status"] == "draft" and [y["year"] for y in sb["plan"]["years"]] == [2027, 2028, 2029]
    assert sb["plan"]["risk_curve"][0]["label"] == "Now" and sb["plan"]["unfunded"] == []
    fast = client.post(f"/lines/{line}/roadmap/scenarios",
                       json={"name": "Robot first", "start_year": 2027, "years": 2, "budgets": [20000, 5000],
                             "must_do": [robot["key"]]}).json()
    assert fast["plan"]["years"][0]["over_budget"] is True
    assert client.post(f"/lines/{line}/roadmap/scenarios",
                       json={"name": "Bad", "start_year": 2027, "years": 2, "budgets": [1]}).status_code == 422

    cmp = client.get(f"/lines/{line}/roadmap/compare", params={"ids": f"{sb['id']},{fast['id']}"}).json()
    assert [row["name"] for row in cmp["rows"]] == ["Base", "Robot first"]
    assert cmp["rows"][0]["funded"] == 3

    upd = client.put(f"/roadmap-scenarios/{sb['id']}",
                     json={"name": "Base v2", "start_year": 2027, "years": 3, "budgets": [60000, 0, 0]}).json()
    assert upd["name"] == "Base v2" and upd["plan"]["years"][0]["spend"]["high"] == 54500
    assert client.post(f"/roadmap-scenarios/{sb['id']}/decision", json={"decision": "rejected"}).status_code == 422
    ok = client.post(f"/roadmap-scenarios/{sb['id']}/decision", json={"decision": "approved", "note": "CFO sign-off"})
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    assert ok.json()["approvals"][0]["note"] == "CFO sign-off"
    assert client.put(f"/roadmap-scenarios/{sb['id']}",
                      json={"name": "x", "start_year": 2027, "years": 1, "budgets": [1]}).status_code == 409
    full = client.get(f"/lines/{line}/roadmap").json()
    assert [s["name"] for s in full["scenarios"]] == ["Base v2", "Robot first"]
    assert full["roadmap_id"] is not None

    who.current = principal(scopes=frozenset({"plant:read"}))
    assert client.post(f"/lines/{line}/roadmap/scenarios",
                       json={"name": "x", "start_year": 2027, "years": 1, "budgets": [1]}).status_code == 403


def test_new_estimate_recomputes_draft_plans(env):
    client, _, repo, _, ids = env
    line = ids["l1"]
    robot = pkg(client.get(f"/lines/{line}/roadmap").json(), "Palletizer")
    sc = client.post(f"/lines/{line}/roadmap/scenarios",
                     json={"name": "Base", "start_year": 2027, "years": 1, "budgets": [100000]}).json()
    assert [n["key"] for n in sc["plan"]["needs_estimate"]] == [robot["key"]]
    client.put(f"/lines/{line}/roadmap/packages/{robot['key']}/estimate", json={"cost": {"low": 30000, "high": 40000}})
    again = client.get(f"/roadmap-scenarios/{sc['id']}").json()
    assert again["plan"]["needs_estimate"] == [] and robot["key"] in again["plan"]["years"][0]["packages"]
    r = client.delete(f"/lines/{line}/roadmap/packages/{robot['key']}/estimate")
    assert r.status_code == 200 and pkg(r.json(), "Palletizer")["cost"] is None


def reply(paragraph, cites):
    return LLMResponse(text=json.dumps({"paragraph": paragraph, "cites": cites}), model="fake-model-1",
                       usage=Usage(300, 80))


def test_ai_summary_cites_the_plan_numbers_or_is_dropped(env):
    client, _, repo, state, ids = env
    line = ids["l1"]
    sc = client.post(f"/lines/{line}/roadmap/scenarios",
                     json={"name": "Base", "start_year": 2027, "years": 1, "budgets": [20000]}).json()
    r = client.post(f"/roadmap-scenarios/{sc['id']}/summary")
    assert r.status_code == 200 and r.json()["ai_status"] == "not_configured"
    facts = {f["id"]: f for f in r.json()["facts"]}
    spend = next(f for f in facts.values() if f["label"].startswith("Total spend"))
    risk_now = next(f for f in facts.values() if f["label"].startswith("Line risk now"))
    state["llm"] = FakeLLM([reply(f"Spending up to {spend['value']} cuts line risk from {risk_now['value']} points.",
                                  [spend["id"], risk_now["id"]]),
                            reply("Spending 999,999 fixes everything.", [spend["id"]])])
    ok = client.post(f"/roadmap-scenarios/{sc['id']}/summary").json()
    assert ok["ai_status"] == "ok" and ok["scenario"]["summary"].startswith("Spending up to")
    assert ok["scenario"]["summary_label"].startswith("AI suggestion")
    assert {c["id"] for c in ok["scenario"]["summary_cites"]} == {spend["id"], risk_now["id"]}
    bad = client.post(f"/roadmap-scenarios/{sc['id']}/summary").json()
    assert bad["ai_status"] == "failed" and "999,999" in bad["message"]
    assert bad["scenario"]["summary"].startswith("Spending up to")       # the kept paragraph is not replaced


def test_exports_are_one_page_pdf_and_xlsx(env):
    from openpyxl import load_workbook

    client, *_, ids = env
    sc = client.post(f"/lines/{ids['l1']}/roadmap/scenarios",
                     json={"name": "Base", "start_year": 2027, "years": 3, "budgets": [12000, 12000, 40000]}).json()
    pdf = client.get(f"/roadmap-scenarios/{sc['id']}/export", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF") and "roadmap" in pdf.headers["content-disposition"]
    assert len(re.findall(rb"/Type\s*/Page(?!s)", pdf.content)) == 1          # one page, board-ready
    x = client.get(f"/roadmap-scenarios/{sc['id']}/export", params={"format": "xlsx"})
    assert x.status_code == 200
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Summary", "Years", "Packages", "Assumptions"]
    assert wb["Years"]["A1"].value == "Year" and wb["Years"]["A2"].value == 2027


def test_plant_rollup_sums_each_lines_chosen_scenario(env):
    client, *_, ids = env
    a = client.post(f"/lines/{ids['l1']}/roadmap/scenarios",
                    json={"name": "L1", "start_year": 2027, "years": 2, "budgets": [20000, 20000]}).json()
    client.post(f"/roadmap-scenarios/{a['id']}/decision", json={"decision": "approved"})
    b = client.post(f"/lines/{ids['l2']}/roadmap/scenarios",
                    json={"name": "L2", "start_year": 2028, "years": 1, "budgets": [10000]}).json()
    r = client.get(f"/plants/{ids['plant']}/roadmap")
    assert r.status_code == 200, r.text
    body = r.json()
    assert [(x["line_name"], x["scenario_name"], x["status"]) for x in body["lines"]] == [
        ("Filler line 1", "L1", "approved"), ("Line 2", "L2", "draft")]
    roll = body["rollup"]
    assert [y["year"] for y in roll["years"]] == [2027, 2028]
    assert roll["risk_now"] == a["plan"]["risk_now"] + b["plan"]["risk_now"]
    assert body["lines"][0]["href"] == f"/lines/{ids['l1']}/roadmap"
    pdf = client.get(f"/plants/{ids['plant']}/roadmap/export", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    xl = client.get(f"/plants/{ids['plant']}/roadmap/export", params={"format": "xlsx"})
    assert xl.status_code == 200


def test_other_tenant_sees_nothing(env):
    client, who, *_, ids = env
    sc = client.post(f"/lines/{ids['l1']}/roadmap/scenarios",
                     json={"name": "Base", "start_year": 2027, "years": 1, "budgets": [20000]}).json()
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert client.get(f"/lines/{ids['l1']}/roadmap").status_code == 404
    assert client.get(f"/roadmap-scenarios/{sc['id']}").status_code == 404
    assert client.get(f"/roadmap-scenarios/{sc['id']}/export", params={"format": "pdf"}).status_code == 404
    assert client.get(f"/plants/{ids['plant']}/roadmap").status_code == 404
    assert client.post(f"/roadmap-scenarios/{sc['id']}/decision", json={"decision": "approved"}).status_code == 404
