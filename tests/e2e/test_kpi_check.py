"""E2E (brief 161): an Evocon-shaped stop log and per-shift OEE export (synthetic, same columns as the public
brick-plant files) -> the proof script's mapping -> POST /kpis/import -> GET /lines/{id}/kpi-check.

Checks the API shape, the importer's duration rule (the exact duration beats an end time cut to the minute; a
disagreeing row keeps its end), and the coverage warning on a double-shift day whose stops cover one shift.
Uses the in-memory store stand-ins (services/api/tests); the real store is covered by
packages/store/tests/test_input_checks_paging_db.py and the proof run itself.
"""
from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
sys.path.insert(0, str(ROOT / "scripts" / "public_proof"))

STOP_HEAD = ("Date,Productcode,StopGroup,Stop,StopType,StopLocation,ExtraText,StopStartTime,StopEndTime,"
             "StopDuration(min)")
OEE_HEAD = ("shiftDate,OEE,Availability,Performance,Quality,Sumof goodProductionTimeSec,Sum of slowProductionTimeSec,"
            "Sumof plannedTime,Sumof idealProductionQuantity,Sum of plannedStopsTimeSec,"
            "Sum of unplannedStopsTimeSec,Sumof goodQty,Sum of totalQty")


def stop(day: str, iso: str, start: str, end: str, minutes: str, kind: str = "Unplanned",
         where: str = "CUTTER") -> str:
    return f"{day},KK200,FAILURE,MECHANICAL FAILURE,{kind},{where},-,{iso} {start},{iso} {end},{minutes}"


STOPS = "\n".join([
    STOP_HEAD,
    # Day 1: end times cut to the minute; the exact durations are 3.8 and 20.0 minutes.
    stop("10/1/25", "2025-10-01", "08:00", "08:04", "3.8"),
    stop("10/1/25", "2025-10-01", "10:00", "10:20", "20", kind="Planned - Included in OEE"),
    # Day 2: one hour the plant leaves out of OEE, and a row whose duration disagrees with its end (30 vs 12.5).
    stop("10/2/25", "2025-10-02", "07:15", "08:15", "60", kind="Planned - Not included in OEE", where="EXTRUDER PRESS"),
    stop("10/2/25", "2025-10-02", "12:00", "12:30", "12.5"),
    # Day 4: a double shift (16.5 h planned) whose stop log covers only the first shift.
    stop("10/6/25", "2025-10-06", "07:15", "07:45", "30", where="HACKING STATION"),
    stop("10/6/25", "2025-10-06", "15:00", "15:30", "30", where="HACKING STATION"),
]) + "\n"


def oee_row(day: str, planned_s: int, run_s: int, ideal_qty: int, good: int, total: int) -> str:
    a, p, q = run_s / planned_s, total / ideal_qty, good / total
    return (f"{day},{a * p * q:.6f},{a:.6f},{p:.6f},{q:.6f},{run_s - 1000},1000,{planned_s},{ideal_qty},0,0,"
            f"{good},{total}")


OEE = "\n".join([
    OEE_HEAD,
    oee_row("10/1/25", 29700, 29700 - 1428, 9000, 8500, 8600),    # 23.8 min lost
    oee_row("10/2/25", 26100, 26100 - 1800, 8000, 7800, 7800),    # 30 min lost (the end time, not 12.5)
    oee_row("10/3/25", 29700, 29700, 9500, 9400, 9450),           # no stops
    oee_row("10/6/25", 59400, 24587, 9000, 7700, 7750),           # the plant saw no production on shift two
]) + "\n"


@pytest.fixture
def client(monkeypatch):
    import store

    from api.routes import kpi_check, kpis, machines, plants
    from kpis_fake import FakeKpis, FakeRiskScores, FakeRun
    from v3_harness import install_fake_store, make_client

    @dataclass(frozen=True)
    class PlantRun(FakeRun):
        plant_availability: Optional[float] = None
        plant_performance: Optional[float] = None
        plant_quality: Optional[float] = None
        plant_oee: Optional[float] = None
        ideal_cycle_basis: Optional[str] = None

    class PlantFakeKpis(FakeKpis):
        """Keeps the plant-reported KPIs, as migration 0072 does in Postgres."""

        def save_import(self, s, filename, result):
            imp = super().save_import(s, filename, result)
            plant = {(r.line_ref, r.machine_ref, r.start): r for r in result.runs}
            self.runs = [PlantRun(**asdict(r), **{f: getattr(src, f) for f in (
                "plant_availability", "plant_performance", "plant_quality", "plant_oee", "ideal_cycle_basis")})
                if (src := plant.get((r.line_ref, r.machine_ref, r.started_at))) else r for r in self.runs]
            return imp

    db = install_fake_store(monkeypatch)
    monkeypatch.setattr(store, "kpis", PlantFakeKpis(db), raising=False)
    monkeypatch.setattr(store, "risk_scores", FakeRiskScores(), raising=False)
    c, _ = make_client(plants.router, machines.router, kpis.router, kpi_check.router)  # until main.py registers it
    return c


def _line(c, name: str) -> str:
    pid = c.post("/plants", json={"name": "Brick plant"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": name}).json()["id"]
    for m in ("CUTTER", "EXTRUDER PRESS", "HACKING STATION"):
        c.post(f"/lines/{lid}/machines", json={"name": m})
    return lid


def _import(c, name: str, data: bytes, kind: str, mapping: dict) -> dict:
    r = c.post("/kpis/import", files={"file": (name, data, "text/csv")},
               data={"kind": kind, "column_map": json.dumps(mapping)})
    assert r.status_code == 200, r.text
    return r.json()


def test_plant_kpis_next_to_racklore_per_shift(client):
    import kpi_check as proof

    c = client
    lid = _line(c, "Brick line")
    log = proof.read_stop_log(STOPS.encode())
    data, mapping = proof.stops_csv(log, "Brick line")
    imp = _import(c, "DowntimeDataset.csv", data, "downtime", mapping)
    assert (imp["imported_rows"], imp["matched_rows"], imp["rejected_rows"]) == (6, 6, 0)
    data, mapping, skipped = proof.counts_csv(OEE.encode(), log, "Brick line")
    assert skipped == []
    imp = _import(c, "OEEdataset.csv", data, "production", mapping)
    assert (imp["imported_rows"], imp["matched_rows"]) == (4, 4)

    k = c.get(f"/lines/{lid}/kpi-check", params={"from": "2025-10-01T00:00:00Z", "to": "2025-10-07T00:00:00Z"})
    assert k.status_code == 200, k.text
    k = k.json()
    assert k["has_plant_values"] is True and k["tolerance_points"] == 2.0
    assert [t["kpi"] for t in k["tiles"]] == ["availability", "performance", "quality", "oee"]
    assert [s["label"] for s in k["shifts"]] == ["2025-10-01", "2025-10-02", "2025-10-03", "2025-10-06"]
    d1, d2, d3, d4 = k["shifts"]
    assert set(d1) >= {"values", "misses", "stops_logged", "coverage_warning", "inputs", "formula", "ref"}
    assert [v["kpi"] for v in d1["values"]] == ["availability", "performance", "quality", "oee"]

    # Duration rule: day 1 loses exactly 3.8 + 20 minutes (the end times alone would say 4 + 20).
    assert d1["inputs"]["unplanned_downtime_minutes"] == 23.8
    assert d1["misses"] == [] and d1["stops_logged"] == 2
    # Day 2: the disagreeing row keeps its end time (30 min); the "not included in OEE" hour is planned, so
    # planned production time equals the plant's planned time (26,100 s = 435 min).
    assert d2["inputs"]["unplanned_downtime_minutes"] == 30
    assert (d2["inputs"]["planned_downtime_minutes"], d2["inputs"]["planned_production_minutes"]) == (60, 435)
    assert d2["misses"] == []
    assert d3["stops_logged"] == 0 and d3["values"][0]["racklore"] == 1.0

    # Coverage warning: 16.5 h planned, stops from 07:15 to 15:30 only. Availability misses by far.
    assert "stops may be missing for part of this period" in d4["coverage_warning"]
    assert "availability" in d4["misses"]
    av = next(v for v in d4["values"] if v["kpi"] == "availability")
    assert av["racklore"] == pytest.approx(930 / 990) and av["difference_points"] > 50
    tiles = {t["kpi"]: t for t in k["tiles"]}
    assert (tiles["availability"]["compared"], tiles["availability"]["within"]) == (4, 3)
    assert tiles["availability"]["coverage_warnings"] == 1
    # OEE = good x ideal cycle / planned production time: with a derived ideal cycle it matches every day.
    assert (tiles["oee"]["within"], tiles["quality"]["within"]) == (4, 4)
    assert k["ideal_cycle_basis"] == "derived"
    assert "not independent" in k["independence"]["performance"]
    assert k["independence"]["availability"].startswith("Independent")
    assert any("coverage warning" in n for n in k["notes"])
    assert d1["formula"]["availability"].startswith("Availability = run time / planned production time")


def test_an_import_without_plant_kpis_says_so(client):
    c = client
    lid = _line(c, "Line 2")
    counts = ("Date,Line,Shift start,Shift minutes,Good,Total,Ideal cycle (s)\n"
              "2025-10-01,Line 2,07:15,480,900,900,20\n").encode()
    mapping = {"date": "Date", "line_ref": "Line", "start": "Shift start", "shift_minutes": "Shift minutes",
               "good": "Good", "total": "Total", "ideal_cycle_seconds": "Ideal cycle (s)"}
    _import(c, "counts.csv", counts, "production", mapping)
    k = c.get(f"/lines/{lid}/kpi-check", params={"from": "2025-10-01T00:00:00Z", "to": "2025-10-02T00:00:00Z"}).json()
    assert k["has_plant_values"] is False
    assert any("no plant-reported KPIs" in n for n in k["notes"])
    [s] = k["shifts"]
    assert s["values"][0]["racklore"] == 1.0 and s["values"][0]["plant"] is None and s["misses"] == []
    assert k["ideal_cycle_basis"] == "unknown" and "does not say" in k["independence"]["performance"]


def test_bad_ranges_are_refused(client):
    c = client
    lid = _line(c, "Line 3")
    assert c.get(f"/lines/{lid}/kpi-check", params={"from": "nope"}).status_code == 422
    assert c.get(f"/lines/{lid}/kpi-check", params={"from": "2025-10-02", "to": "2025-10-01"}).status_code == 422
    assert c.get(f"/lines/{lid}/kpi-check", params={"from": "2024-01-01", "to": "2025-10-01"}).status_code == 422
    empty = c.get(f"/lines/{lid}/kpi-check").json()
    assert empty["shifts"] == [] and "No production counts" in empty["notes"][0]
