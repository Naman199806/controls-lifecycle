"""E2E (brief 99): a line's L5X devices + cited lifecycle and successor data + storeroom prices + failure work orders
-> migration packages (rules.roadmap: grouped per rack, successor verdicts, cost, risk before/after) -> a person
enters an estimate -> two budget scenarios compared -> AI executive summary that cites the plan's numbers (one with an
invented number is dropped) -> approval -> one page PDF and a workbook -> plant roll-up across lines.

The real line loader runs on in-memory store stand-ins (services/api/tests); the real store is covered by
packages/store/tests/test_roadmaps_db.py and services/api/tests/test_roadmaps_db.py. FakeLLM-style script only.
"""
from __future__ import annotations

import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
FIX = ROOT / "packages" / "parser" / "tests" / "fixtures"
RA = "Rockwell Automation"
LIFECYCLE = "https://example.test/lifecycle"          # synthetic sources only
STOCK = (
    "Part Number,Description,Mfr,On Hand,Bin,Min,Unit Cost\n"
    "1756-L83E,ControlLogix 5580 controller,Rockwell Automation,0,A-01,0,\"9,800.00\"\n"
    "1756-EN2T,EtherNet/IP bridge,Rockwell Automation,0,A-02,0,1450.00\n"
    "1756-IB16,16pt DC input,Rockwell Automation,2,A-03,1,450.00\n"
).encode()


class BoardLLM:
    """Scripted, no network: the first reply cites the facts it uses; the second invents a number."""

    def __init__(self):
        self.prompts: list[str] = []
        self.invent = False

    def complete(self, messages, *, system="", tools=None, max_tokens=2048, temperature=0.0):
        from ai.core.llm import LLMResponse, Usage

        prompt = messages[0].text
        self.prompts.append(prompt)
        facts = {label: (fid, value) for fid, label, value in re.findall(r"\[(F\d+)\] ([^:\n]+): ([^\n]+)", prompt)}
        now_id, now = facts["Line risk now (points)"]
        hi_id, hi = facts["Total spend, high end"]
        years_id, years = facts["Years"]
        text = (f"Migrating the line's obsolete controls from {years} for up to {hi} brings line risk down from {now} "
                "points.")
        cites = [now_id, hi_id, years_id]
        if self.invent:
            text, cites = "A 40% saving on 1,000,000 of downtime.", [hi_id]
        return LLMResponse(text=json.dumps({"paragraph": text, "cites": cites}), model="fake-model-1",
                           usage=Usage(500, 90))


@pytest.fixture
def env(monkeypatch):
    import store
    from parser import import_storeroom_csv, parse_l5x

    from api.routes import machines, plants, roadmaps
    from risk_fake import install_fake_risk
    from roadmaps_fake import FakeRoadmaps
    from v3_harness import FakeSession, TENANT_A, USER_A, install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    fakes = install_fake_risk(monkeypatch, db)
    repo = FakeRoadmaps(db)
    monkeypatch.setattr(store, "roadmaps", repo, raising=False)
    c, who = make_client(plants.router, machines.router, roadmaps.router)       # until main.py has roadmaps
    who.current = principal(scopes=frozenset({"plant:read", "plant:write", "ai:use"}))
    llm = BoardLLM()
    c.app.dependency_overrides[roadmaps.get_roadmap_llm] = lambda: llm

    cat = fakes.catalog
    for base, status in (("1756-L61", "discontinued"), ("1756-ENBT", "discontinued"), ("1756-IB16", "active"),
                         ("1756-OB16E", "active"), ("1769-L32E", "end_of_life"),
                         ("1756-L83E", "active"), ("1756-EN2T", "active"), ("5069-L306ER", "active")):
        cat.record(RA, base, None, status, f"{LIFECYCLE}/{base}")
    for old, new, kind in (("1756-L61", "1756-L83E", "needs_migration"), ("1756-ENBT", "1756-EN2T", "drop_in"),
                           ("1769-L32E", "5069-L306ER", "needs_program_change")):
        repo.link(cat.part(RA, old), cat.part(RA, new), manufacturer=RA, catalog_number=new, kind=kind,
                  source_url=f"https://example.test/migration/{old}")

    def seed(plant_name):
        pid = c.post("/plants", json={"name": plant_name}).json()["id"]
        l1 = c.post(f"/plants/{pid}/lines", json={"name": "Filler line 3"}).json()["id"]
        l2 = c.post(f"/plants/{pid}/lines", json={"name": "Capper line"}).json()["id"]
        filler = c.post(f"/lines/{l1}/machines", json={"name": "Filler PLC cell", "criticality": 4,
                                                       "downtime_cost_per_hour": 1500}).json()
        capper = c.post(f"/lines/{l2}/machines", json={"name": "Capper", "criticality": 3}).json()
        s = FakeSession(TENANT_A, USER_A)
        res = parse_l5x((FIX / "sample_controller.L5X").read_bytes())
        store.devices.upsert_from_ingest(s, filler["id"], None, res.devices, source="l5x")
        from parser import Device
        store.devices.upsert_from_ingest(s, capper["id"], None, [Device(
            name="Capper_PLC", catalog_number="1769-L32E", series=None, raw_catalog_number="1769-L32E", vendor=RA,
            firmware="20.11", parent=None, slot=None, address=None, keying=None, is_controller=True)], source="manual")
        room = store.storeroom.create(s, "MAIN", plant_id=pid)
        store.storeroom.replace_items(s, room.id, import_storeroom_csv(STOCK).items)
        # two failure work orders on the old controller (CMMS import, matched to the device)
        plc = next(d for d in db.visible(s, "device") if d.device.name == "Filler_Line3")
        for i, day in enumerate((3, 20), start=1):
            fakes.work_orders.orders.append(SimpleNamespace(
                id=f"wo-{i}", tenant=TENANT_A, device_id=plc.id, machine_id=filler["id"], is_failure=True,
                opened_at=datetime(2026, 10, day, tzinfo=timezone.utc), downtime_minutes=180, source_row=i + 1,
                external_id=f"WO-9{i}", source_file="cmms.csv"))
        return pid, l1, l2

    c.app.dependency_overrides[roadmaps.get_roadmap_clock] = lambda: (lambda: datetime(2026, 12, 1, tzinfo=timezone.utc))
    return c, llm, seed


def test_line_packages_to_approved_board_pack_and_plant_rollup(env):
    from openpyxl import load_workbook

    c, llm, seed = env
    pid, l1, l2 = seed("Akron Bottling")

    # Packages: the L61 controller and its ENBT share the Local chassis; active I/O stays; the drive has no record.
    r = c.get(f"/lines/{l1}/roadmap")
    assert r.status_code == 200, r.text
    b = r.json()
    pk = b["packages"]["packages"]
    assert len(pk) == 1
    rack = pk[0]
    assert [p["device_name"] for p in rack["parts"]] == ["Filler_Line3", "ENET_1"]
    assert rack["label"].startswith("Filler PLC cell: 1756-L61 → 1756-L83E")
    plc, enbt = rack["parts"]
    assert plc["successor"]["source"] == "https://example.test/migration/1756-L61"
    assert plc["lifecycle_source"] == f"{LIFECYCLE}/1756-L61"
    assert plc["verdict"]["label"] == "Rule verdict" and plc["verdict"]["result"] != "compatible"  # no rule proves it
    assert enbt["successor"]["catalog_number"] == "1756-EN2T"
    assert rack["cost"] == {"low": 11250, "high": 11250} and rack["cost_basis"] == "catalog"
    assert rack["downtime_hours"] == {"low": 16, "high": 40}                     # worst part: needs migration
    assert rack["failures"] == 2 and rack["prevents"][0] == "cmms.csv row 2 (WO-91)"
    assert rack["risk_before"] > rack["risk_after"]
    risk_now = b["packages"]["risk_now"]

    # A person adds integrator labour; drafts recompute from the rules.
    r = c.put(f"/lines/{l1}/roadmap/packages/{rack['key']}/estimate",
              json={"extra_cost": {"low": 6000, "high": 9000}, "downtime_hours": {"low": 12, "high": 16},
                    "note": "Integrator quote IQ-2207"})
    assert r.status_code == 200, r.text
    rack = r.json()["packages"]["packages"][0]
    assert rack["cost"] == {"low": 17250, "high": 20250} and rack["downtime_basis"] == "entered"

    lean = c.post(f"/lines/{l1}/roadmap/scenarios",
                  json={"name": "Lean", "start_year": 2027, "years": 3, "budgets": [10000, 10000, 10000]}).json()
    fund = c.post(f"/lines/{l1}/roadmap/scenarios",
                  json={"name": "Fund 2028", "start_year": 2027, "years": 3, "budgets": [5000, 25000, 5000]}).json()
    assert lean["plan"]["unfunded"][0]["key"] == rack["key"] and lean["plan"]["risk_end"] == risk_now
    assert fund["plan"]["scheduled"][0]["year"] == 2028
    cmp = c.get(f"/lines/{l1}/roadmap/compare", params={"ids": f"{lean['id']},{fund['id']}"}).json()
    assert [(x["name"], x["funded"]) for x in cmp["rows"]] == [("Lean", 0), ("Fund 2028", 1)]
    assert cmp["rows"][1]["risk_reduction"] == rack["risk_reduction"]

    # AI writes the paragraph only, citing the plan's numbers; an invented number is dropped.
    s = c.post(f"/roadmap-scenarios/{fund['id']}/summary").json()
    assert s["ai_status"] == "ok", s
    assert "20,250" in s["scenario"]["summary"] and str(risk_now) in s["scenario"]["summary"]
    assert "[F" in llm.prompts[0] and "Total spend, high end: 20,250" in llm.prompts[0]
    llm.invent = True
    bad = c.post(f"/roadmap-scenarios/{fund['id']}/summary").json()
    assert bad["ai_status"] == "failed" and bad["scenario"]["summary"] == s["scenario"]["summary"]

    # A person approves; the plan is frozen and exported board-ready.
    ok = c.post(f"/roadmap-scenarios/{fund['id']}/decision", json={"decision": "approved", "note": "Capex board Dec"})
    assert ok.json()["status"] == "approved"
    assert c.put(f"/roadmap-scenarios/{fund['id']}",
                 json={"name": "x", "start_year": 2027, "years": 1, "budgets": [1]}).status_code == 409
    pdf = c.get(f"/roadmap-scenarios/{fund['id']}/export", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert len(re.findall(rb"/Type\s*/Page(?!s)", pdf.content)) == 1
    wb = load_workbook(io.BytesIO(c.get(f"/roadmap-scenarios/{fund['id']}/export", params={"format": "xlsx"}).content))
    assert wb["Packages"]["B2"].value.startswith("Filler PLC cell")
    assert any("Executive summary" in str(r[0].value) for r in wb["Summary"].iter_rows())

    # Second line, then the plant roll-up of each line's chosen scenario.
    cap = c.get(f"/lines/{l2}/roadmap").json()["packages"]["packages"][0]
    assert cap["cost"] is None and cap["cost_missing"] == ["1769-L32E"]
    c.put(f"/lines/{l2}/roadmap/packages/{cap['key']}/estimate", json={"cost": {"low": 7000, "high": 8000}})
    c.post(f"/lines/{l2}/roadmap/scenarios", json={"name": "Capper 2027", "start_year": 2027, "years": 1,
                                                   "budgets": [10000]})
    plant = c.get(f"/plants/{pid}/roadmap").json()
    assert [(x["line_name"], x["status"]) for x in plant["lines"]] == [("Filler line 3", "approved"),
                                                                     ("Capper line", "draft")]
    roll = plant["rollup"]
    assert [y["year"] for y in roll["years"]] == [2027, 2028, 2029]
    assert roll["years"][0]["spend"]["high"] == 8000 and roll["years"][1]["spend"]["high"] == 20250
    assert roll["total_spend"]["high"] == 28250
    assert c.get(f"/plants/{pid}/roadmap/export", params={"format": "pdf"}).content.startswith(b"%PDF")
