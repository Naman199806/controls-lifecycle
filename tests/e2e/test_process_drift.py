"""E2E (brief 77): plant -> machine -> historian CSV import -> spec CSV -> SPC status, control chart, events.

Flags come from rules.spc (deterministic, each citing its rule); the AI note is omitted while the assistant
has no manual / work-order tools. Read-only toward plant systems: the export is imported, never written
back. Uses the in-memory store stand-ins (services/api/tests); the real store is covered by
packages/store/tests/test_process_params_db.py and services/api/tests/test_process_db.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

SPECS = "Parameter,Unit,Target,LSL,USL\nHold pressure,bar,85,82,87\nBarrel temp,degC,210,205,215\n"


@pytest.fixture
def client(monkeypatch):
    from api.routes import machines, plants, process
    from process_fake import install_fake_process
    from v3_harness import install_fake_store, make_client

    db = install_fake_store(monkeypatch)
    install_fake_process(monkeypatch, db)
    c, _ = make_client(plants.router, machines.router, process.router)  # process: until main.py registers it
    c.app.dependency_overrides[process.llm_or_none] = lambda: None
    return c


def test_drifting_parameter_is_flagged_with_cited_rules(client):
    from process_fake import drift_csv

    c = client
    pid = c.post("/plants", json={"name": "Plant 1"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Line 4"}).json()["id"]
    mid = c.post(f"/lines/{lid}/machines", json={"name": "Injection press 2"}).json()["id"]

    # 1. Historian export (wide: timestamp + one column per parameter, units in the headers)
    imp = c.post(f"/machines/{mid}/process/import", files={"file": ("historian.csv", drift_csv(), "text/csv")})
    assert imp.status_code == 200, imp.text
    imp = imp.json()
    assert imp["imported_samples"] == 240 and imp["rejected_rows"] == 0
    status = {p["name"]: p["status"] for p in imp["parameters"]}
    assert status == {"Barrel temp": "in_control", "Hold pressure": "drifting"}

    # 2. Spec limits from a small CSV: the drift has crossed USL
    specs = c.post(f"/machines/{mid}/process/specs", files={"file": ("specs.csv", SPECS, "text/csv")}).json()
    assert len(specs["applied"]) == 2 and specs["rejected"] == []
    params = {p["name"]: p for p in c.get(f"/machines/{mid}/process/parameters").json()["items"]}
    press = params["Hold pressure"]
    assert press["status"] == "out_of_spec" and press["unit"] == "bar" and press["usl"] == 87
    assert params["Barrel temp"]["status"] == "in_control" and params["Barrel temp"]["cpk"] > 1.33

    # 3. Control chart: limits from the baseline, flags cite the rule and the samples
    chart = c.get(f"/process/parameters/{press['id']}/chart", params={"max_points": 60}).json()
    assert chart["trust_label"] == "Rule verdict" and chart["downsampled"]
    assert chart["limits"]["lcl"] < 85 < chart["limits"]["ucl"]
    first = min(chart["flags"], key=lambda f: f["start_ts"])
    assert "Nelson" in first["source"] and first["sample_count"] >= 1
    assert chart["spec_events"][0]["kind"] == "above_usl"
    assert first["start_ts"] < chart["spec_events"][0]["start_ts"]      # SPC warned before the spec was broken

    # 4. Events list for the machine, newest first, every event cited
    events = c.get(f"/machines/{mid}/process/events").json()["items"]
    assert events and all(e["citation"] for e in events)
    assert {"spc_rule", "out_of_spec"} <= {e["kind"] for e in events}

    # 5. AI note is optional: no assistant tools for manuals / work orders yet, so it is omitted
    note = c.post(f"/process/parameters/{press['id']}/explain").json()
    assert note["available"] is False and note["text"] is None
