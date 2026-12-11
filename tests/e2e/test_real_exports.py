"""E2E (brief 163): a plant's own messy stop log, shaped like the public brick-plant (Evocon) export, goes in with
no column mapping, no AI and no hand edits. Synthetic rows only.

  * MES import (POST /kpis/import): "Stop", "Stop Location", "Stop group", "Product code" and the "Stop ... time"
    headers are placed by fixed synonyms; a Greek-named location matches its machine (the brief-160 miss).
  * Line KPIs (GET /lines/{id}/kpis): a double-shift day whose stops cover only its first hours carries the
    coverage warning on the OEE result itself, not only on the KPI check page.
  * Table import preview (brief 145's build_preview): the same columns placed by header words, the Greek machine
    applied, and each row's stop class ("Planned - Included in OEE" is planned and an OEE loss).
  * Stop class through the rules: OEE availability counts cleaning as lost time; unplanned downtime and what to
    fix first do not move.
Uses the in-memory store stand-ins (services/api/tests); the real store is covered by
packages/store/tests/test_kpis_stop_class_db.py. Read-only toward the plant; no network, no LLM.
"""
from __future__ import annotations

import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))
UTC = timezone.utc

HEAD = ("Date,Product code,Stop group,Stop,Stop type,Stop Location,Extra text,Stop start time,Stop end time,"
        "Stop duration (min)")


def stop(day: int, start: str, end: str, minutes: str, kind: str = "Unplanned", where: str = "CUTTER",
         reason: str = "MECHANICAL FAILURE", group: str = "FAILURE") -> str:
    d = f"2025-10-{day:02d}"
    return f"{d},KK200,{group},{reason},{kind},{where},-,{d} {start},{d} {end},{minutes}"


STOPS = "\n".join([
    HEAD,
    stop(1, "08:00", "08:04", "3.8"),
    stop(1, "09:00", "09:20", "20", kind="Planned - Included in OEE", reason="CLEANING", group="OPERATIONAL"),
    stop(1, "10:00", "11:00", "60", kind="Planned - Not included in OEE", reason="NO ORDERS", group="OPERATIONAL"),
    stop(2, "12:00", "12:30", "30", where="ΞΗΡΑΝΤΗΡΙΟ", reason="TRANSFER CAR"),
    # Day 6: a double shift (16.5 h) whose stop log covers only the first hours.
    stop(6, "07:15", "07:45", "30", where="Ξηραντήριο", reason="TRANSFER CAR"),
    stop(6, "09:00", "09:30", "30"),
]) + "\n"

COUNTS = "\n".join([
    "Date,Shift,Line,Shift start,Shift end,Good,Scrap,Ideal cycle time (s)",
    *[f"2025-10-{d:02d},A,Heavy clay line,07:00,15:00,8000,100,3" for d in (1, 2, 3, 4, 5)],
    "2025-10-06,A,Heavy clay line,07:00,23:30,15000,200,3",
]) + "\n"


@pytest.fixture
def client(monkeypatch):
    import store

    from api.routes import kpis, machines, plants
    from kpis_fake import FakeKpis, FakeRiskScores
    from v3_harness import install_fake_store, make_client

    db = install_fake_store(monkeypatch)
    monkeypatch.setattr(store, "kpis", FakeKpis(db), raising=False)
    monkeypatch.setattr(store, "risk_scores", FakeRiskScores(), raising=False)
    c, _ = make_client(plants.router, machines.router, kpis.router)
    return c


def test_evocon_stop_log_imports_with_no_mapping_and_greek_names_match(client):
    from rules.kpi_check import COVERAGE_WARNING

    c = client
    pid = c.post("/plants", json={"name": "Brick plant"}).json()["id"]
    lid = c.post(f"/plants/{pid}/lines", json={"name": "Heavy clay line"}).json()["id"]
    for name in ("CUTTER", "Ξηραντήριο"):
        assert c.post(f"/lines/{lid}/machines", json={"name": name}).status_code in (200, 201)

    pv = c.post("/kpis/preview", files={"file": ("stops.csv", STOPS.encode(), "text/csv")}).json()
    assert pv["kind"] == "downtime" and not pv["needs_mapping"]
    imp = c.post("/kpis/import", files={"file": ("stops.csv", STOPS.encode(), "text/csv")})
    assert imp.status_code == 200, imp.text
    imp = imp.json()
    assert (imp["imported_rows"], imp["rejected_rows"], imp["matched_rows"], imp["unmatched"]) == (6, 0, 6, [])

    imp = c.post("/kpis/import", files={"file": ("counts.csv", COUNTS.encode(), "text/csv")})
    assert imp.status_code == 200, imp.text
    assert imp.json()["matched_rows"] == 6

    k = c.get(f"/lines/{lid}/kpis", params={"end": "2025-10-07T00:00:00Z", "days": 7})
    assert k.status_code == 200, k.text
    k = k.json()
    assert COVERAGE_WARNING in k["current"]["warnings"]
    by_day = {o["key"]: o for o in k["trend"]}
    assert COVERAGE_WARNING in by_day["2025-10-06"]["warnings"]
    assert COVERAGE_WARNING not in by_day["2025-10-01"]["warnings"]


def test_table_import_preview_places_the_columns_and_reads_the_stop_class():
    from parser.tables import read_pasted

    from api.routes.table_import import build_preview

    machines = [("m1", "CUTTER"), ("m2", "Ξηραντήριο")]
    p = build_preview(f=read_pasted(STOPS.replace(",", "\t")), sheet=None, line_id=uuid.uuid4(),
                      line="Heavy clay line", machines=machines, aliases={}, source_name="stops.txt", target=None,
                      locale="en-US", saved=None, person=None, llm=None, use_ai=False, ideal_cycle_seconds=None,
                      duration_units={})[0]
    assert p.target == "stops" and p.ready
    fields = {c.header: c.field for c in p.columns}
    assert (fields["Stop"], fields["Stop Location"], fields["Stop group"], fields["Product code"]) == \
        ("reason", "machine", "notes", "notes")
    rows = p.preview_rows
    assert [(r["planned"], r["oee_loss"]) for r in rows[:3]] == [(False, True), (True, True), (True, False)]
    greek = [r for r in rows if r["machine_raw"] in ("ΞΗΡΑΝΤΗΡΙΟ", "Ξηραντήριο")]
    assert len(greek) == 2 and {(r["machine"], r["machine_status"]) for r in greek} == {("Ξηραντήριο", "auto")}


def test_stop_class_counts_in_oee_but_not_in_unplanned_downtime():
    from parser.mes import import_mes
    from rules.kpi import Period, Stop, oee, pareto

    events = import_mes(STOPS.encode()).events
    day1 = [e for e in events if e.start.day == 1]
    stops = [Stop(line_id="L", machine_id=e.machine_ref, start=e.start, end=e.end, planned=e.planned,
                  oee_loss=e.oee_loss, reason_code=None, reason_text=e.reason_text) for e in day1]
    shift = Period(line_id="L", machine_id=None, shift="A", start=datetime(2025, 10, 1, 7, tzinfo=UTC),
                   end=datetime(2025, 10, 1, 15, tzinfo=UTC), good=8000, scrap=100, ideal_cycle_seconds=3)
    i = oee([shift], stops).inputs
    # 480 min; 60 min "not included in OEE" leaves 420 planned; 3.8 unplanned + 20 cleaning are lost.
    assert (i.planned_production_minutes, i.unplanned_downtime_minutes, i.planned_loss_minutes) == (420, 3.8, 20)
    assert i.run_minutes == pytest.approx(396.2)
    assert [r.key for r in pareto(stops, "reason")] == ["MECHANICAL FAILURE"]
