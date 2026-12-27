"""E2E (brief 75): plant -> line -> machines -> MES downtime + production exports -> line KPIs -> dashboard.

Read-only toward the MES: exports are imported, nothing is written back. Uses the in-memory store
stand-ins (services/api/tests); the real store is covered by packages/store/tests/test_kpis_db.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))


@pytest.fixture
def client(monkeypatch):
    import store

    from api.routes import kpis, machines, plants
    from kpis_fake import FakeKpis, FakeRiskScores
    from v3_harness import install_fake_store, make_client

    db = install_fake_store(monkeypatch)
    monkeypatch.setattr(store, "kpis", FakeKpis(db), raising=False)
    monkeypatch.setattr(store, "risk_scores", FakeRiskScores(), raising=False)
    c, _ = make_client(plants.router, machines.router, kpis.router)  # kpis: until main.py registers it
    return c


def test_mes_exports_to_line_oee_pareto_and_dashboard(client):
    c = client
    pid = c.post("/plants", json={"name": "Akron Assembly"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Filler line 1"}).json()["id"]
    filler = c.post(f"/lines/{lid}/machines", json={"name": "Filler PLC cell"}).json()["id"]
    c.post(f"/lines/{lid}/machines", json={"name": "Palletizing robot"})

    # Downtime log: preview detects the kind and flags bad rows, import matches machines by name.
    stops = (FIXTURES / "mes_downtime_generic.csv").read_bytes()
    pv = c.post("/kpis/preview", files={"file": ("stops.csv", stops, "text/csv")}).json()
    assert pv["kind"] == "downtime" and pv["valid_rows"] == 4 and len(pv["rejected"]) == 3
    imp = c.post("/kpis/import", files={"file": ("stops.csv", stops, "text/csv")}).json()
    assert (imp["imported_rows"], imp["rejected_rows"]) == (4, 3)
    # The bakery oven is on no line here: reported, not guessed. CAP-PRESS-01 is not a machine here but its line
    # is: the stop stays on the line, and the name waits for a person (brief 358).
    assert [(u["machine_ref"], u["waiting"]) for u in imp["unmatched"]] == [("CAP-PRESS-01", True), ("Bakery oven", True)]
    assert imp["waiting_rows"] == 2

    # Production counts in a generic export with unfamiliar headers: map the columns.
    counts = ("Day;Crew;Area;From;Until;OK parts;NOK;Std cycle\n"
              "30.11.2026;A;Filler line 1;06:00;14:00;7600;150;3\n"
              "30.11.2026;B;Filler line 1;14:00;22:00;7000;300;3\n").encode()
    mapping = ('{"date":"Day","shift":"Crew","line_ref":"Area","start":"From","end":"Until",'
               '"good":"OK parts","scrap":"NOK","ideal_cycle_seconds":"Std cycle"}')
    pv = c.post("/kpis/preview", files={"file": ("counts.csv", counts, "text/csv")}).json()
    assert pv["needs_mapping"]
    imp = c.post("/kpis/import", files={"file": ("counts.csv", counts, "text/csv")},
                 data={"kind": "production", "column_map": mapping})
    assert imp.status_code == 200, imp.text
    assert (imp.json()["imported_rows"], imp.json()["matched_rows"]) == (2, 2)

    # Line KPIs: OEE with the formula and inputs, planned downtime excluded from availability.
    k = c.get(f"/lines/{lid}/kpis", params={"end": "2026-12-01T00:00:00Z", "days": 1}).json()
    i = k["current"]["inputs"]
    assert (i["period_minutes"], i["planned_downtime_minutes"], i["unplanned_downtime_minutes"]) == (960, 30, 37)
    assert k["current"]["availability"] == pytest.approx((930 - 37) / 930)
    assert k["current"]["oee"] == pytest.approx(14600 * 3 / 60 / 930)
    assert "Planned downtime is excluded" in k["current"]["source"]
    top = k["top_losses"][0]
    assert (top["machine_id"], top["reason_code"], top["minutes"]) == (filler, "JAM", 25)
    assert top["machine_href"] == f"/machines/{filler}"
    assert [s["key"] for s in k["by_shift"]] == ["A", "B"]
    assert [p["label"] for p in k["pareto_machine"]] == ["Filler PLC cell", "Line (no machine matched)"]

    # Dashboard tiles: OEE this week and the top loss, linked to the line page.
    summary = c.get("/kpis/summary", params={"end": "2026-12-01T00:00:00Z"}).json()
    assert summary["current"]["oee"] == pytest.approx(k["current"]["oee"])
    assert summary["top_loss"]["machine_name"] == "Filler PLC cell"
    assert summary["lines"][0]["href"] == f"/lines/{lid}/kpis"
