"""E2E (brief 64): plant -> asset register (any vendor) preview -> mapping -> import -> machines on lines
-> AI proposals in the review queue -> a person accepts -> the machine carries the accepted values.

Read-only toward plant systems: the CMMS export is imported, never written back. AI proposes, a person
confirms, fixed rules map the clean rows. Uses the in-memory store stand-ins (services/api/tests); the
real store is covered by packages/store/tests/test_assets_db.py and services/api/tests/test_assets_db.py.
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))


@pytest.fixture
def flow(monkeypatch):
    from api.routes import assets, machines, plants
    from assets_fake import install_fake_assets
    from v3_harness import install_fake_store, make_client, principal

    db = install_fake_store(monkeypatch)
    _, calls = install_fake_assets(monkeypatch, db)
    client, who = make_client(plants.router, machines.router, assets.router)  # assets: until main.py registers it
    who.current = principal(scopes=who.current.scopes | {"ai:use"})     # AI clean-up needs it (brief 321)
    return client, calls


def _xlsx(rows) -> bytes:
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_asset_register_to_machines_with_reviewed_ai_proposals(flow):
    from ai.core.fake import FakeLLM
    from ai.core.llm import LLMResponse, Usage
    from api.deps import get_llm_dep

    c, calls = flow
    pid = c.post("/plants", json={"name": "Bedford"}).json()["id"]

    # A generic Excel equipment list from a plant's maintenance system (every vendor, not only PLCs).
    data = _xlsx([
        ["Tag", "What", "Brand", "Type", "Area", "Part of", "Crit", "Year"],
        ["C-1", "Air compressor 1", "Atlas Copco", "GA37", "Utilities", None, "A", 2015],
        ["C-2", "ATLAS GA37 COMP #2", None, None, "Utilities", None, "B", 2016],
        ["R-1", "Weld robot cell 1", "FANUC", "R-2000iC", "Body shop", None, 5, 2019],
        ["R-1-C", "Robot controller", "FANUC", "R-30iB Plus", None, "R-1", 5, 2019],
        ["G-7", "Bore gauge set", "Mitutoyo", "511-711", "QC lab", None, "C", 2021],
        ["S-4", "KEYENCE IV3 SENSOR STN4", None, None, "QC lab", None, None, None],
        [None, "row without an id", "Keyence", "IV3", "QC lab", None, None, None],
    ])
    up = {"file": ("equipment.xlsx", data, "application/octet-stream")}
    pv = c.post("/assets/preview", files=up).json()
    assert pv["needs_mapping"] and pv["detected_format"] is None and len(pv["rows"]) == 7
    mapping = pv["column_map"]                       # suggested from the headers
    assert mapping["external_id"] == "Tag" and mapping["manufacturer"] == "Brand"
    mapping["parent"] = "Part of"                    # the person completes the mapping
    pv = c.post("/assets/preview", files=up, data={"format": "generic", "column_map": json.dumps(mapping)}).json()
    assert not pv["needs_mapping"] and (pv["valid_rows"], pv["clean_rows"], pv["needs_review_rows"]) == (6, 4, 2)
    assert pv["rejected"] == [{"row": 8, "reason": "missing asset id"}]

    llm = FakeLLM([LLMResponse(model="fake-1", usage=Usage(400, 90), text=json.dumps({"items": [
        {"key": "C-2", "manufacturer": "ATLAS COPCO", "model": "GA37", "category": "compressor", "confidence": 0.85},
        {"key": "S-4", "manufacturer": "Keyence", "model": "IV3", "category": "vision_system", "confidence": 0.7,
         "notes": "IV3 is a vision sensor; compatible with the old IV2 mount"},
    ]}))])
    c.app.dependency_overrides[get_llm_dep] = lambda: llm
    imp = c.post("/assets/import", files=up, data={"format": "generic", "column_map": json.dumps(mapping),
                                                   "plant_id": pid})
    assert imp.status_code == 200, imp.text
    imp = imp.json()
    assert (imp["machines_created"], imp["lines_created"], imp["rejected_rows"]) == (6, 3, 1)
    assert (imp["needs_review_rows"], imp["proposals"], imp["ai_status"]) == (2, 2, "done")
    assert [r["feature"] for r in calls.rows] == ["asset_normalize"]          # logged in llm_call_log

    # Machines sit on lines named after the register's areas; the controller inherits its parent's line.
    lines = {ln["name"]: ln["id"] for ln in c.get(f"/plants/{pid}/lines").json()["items"]}
    assert set(lines) == {"Utilities", "Body shop", "QC lab"}
    body = {m["name"] for m in c.get(f"/lines/{lines['Body shop']}/machines").json()["items"]}
    assert body == {"Weld robot cell 1", "Robot controller"}
    ms = {m["external_id"]: m for m in c.get(f"/assets/imports/{imp['id']}/machines").json()["items"]}
    assert ms["R-1-C"]["parent_machine_id"] == ms["R-1"]["id"]
    assert (ms["C-1"]["manufacturer"], ms["C-1"]["category"], ms["C-1"]["criticality"]) == \
        ("Atlas Copco", "compressor", 5)
    assert ms["G-7"]["category"] == "test_measurement"

    # AI proposals wait for a person; nothing is applied yet. Compatibility talk never survives.
    assert {m["external_id"] for m in c.get("/assets/unmatched").json()["items"]} == {"C-2", "S-4"}
    props = {p["payload"]["external_id"]: p for p in c.get("/assets/proposals").json()["items"]}
    assert props["C-2"]["payload"]["manufacturer"] == "Atlas Copco"
    assert props["S-4"]["payload"]["notes"] is None
    assert "ATLAS GA37 COMP #2" in props["C-2"]["evidence"][0]["excerpt"]
    low = c.get("/assets/proposals", params={"max_confidence": 0.75}).json()["items"]
    assert [p["payload"]["external_id"] for p in low] == ["S-4"]

    acc = c.post(f"/assets/proposals/{props['C-2']['id']}/accept").json()
    assert acc["proposal"]["status"] == "confirmed"
    assert (acc["machine"]["manufacturer"], acc["machine"]["model"], acc["machine"]["category"]) == \
        ("Atlas Copco", "GA37", "compressor")
    assert [m["external_id"] for m in c.get("/assets/unmatched").json()["items"]] == ["S-4"]

    # Re-importing the same register updates the machines instead of duplicating them.
    c.app.dependency_overrides[get_llm_dep] = lambda: FakeLLM([])
    again = c.post("/assets/import", files=up, data={"format": "generic", "column_map": json.dumps(mapping),
                                                     "plant_id": pid}).json()
    assert (again["machines_created"], again["machines_updated"]) == (0, 6)
    assert ms["C-2"]["id"] in {m["id"] for m in c.get(f"/lines/{lines['Utilities']}/machines").json()["items"]}
