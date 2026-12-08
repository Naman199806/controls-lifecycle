"""Line health report + pilot report renderers (brief 107): stable bytes, every section present.

Plain inputs, no store, no clock, no LLM.
"""
from __future__ import annotations

import io
from datetime import date, datetime, timedelta, timezone

from openpyxl import load_workbook
from rules import line_health as lh

from api.reports.line_health import (
    PilotReport, ResultRow, build_pilot_report, health_filename, render_health_pdf, render_health_xlsx,
    render_pilot_pdf,
)

AS_OF = date(2026, 12, 8)
T0 = datetime(2026, 12, 8, tzinfo=timezone.utc)


def health():
    m = (lh.MachineIn("m1", "Filler", pm_tasks=0, manuals=1, fault_codes=0),
         lh.MachineIn("m2", "Capper", pm_tasks=2, manuals=1, fault_codes=5))
    parts = (lh.PartIn("d1", "m1", "Filler", "ENBT", "1756-ENBT", "discontinued", "https://example.test/lc/enbt", 0),
             lh.PartIn("d2", "m2", "Capper", "CPU", "1756-L61", "end_of_life", "https://example.test/lc/l61", 1))
    orders = tuple(lh.WorkOrderIn(f"w{i}", "m1", "Filler", T0 - timedelta(days=i), T0 - timedelta(days=i) + timedelta(hours=1),
                                  "E-101", "Jam", 90, "corrective") for i in (1, 2, 3))
    return lh.line_health(lh.LineHealthInputs(
        line="Filler line 1", machines=m, parts=parts, work_orders=orders, cost_per_hour=25_000.0,
        cost_source="Plant finance", as_of=AS_OF, provided=frozenset(lh.INPUTS) - {"robot_hmi"}))


LABELS = {"work_order:w1": "WO-1", "work_order:w2": "WO-2", "work_order:w3": "WO-3", "device:d1": "Filler / ENBT"}


def test_health_pdf_bytes_are_stable_and_say_the_headline():
    r = health()
    a = render_health_pdf(r, plant="Akron", company="Pilot Plastics", labels=LABELS)
    b = render_health_pdf(health(), plant="Akron", company="Pilot Plastics", labels=LABELS)
    assert a == b and a[:5] == b"%PDF-"
    assert b"Line health" in a
    assert b"Filler line 1" in a and b"Repeat faults" in a


def test_health_xlsx_bytes_are_stable_with_every_section():
    r = health()
    a = render_health_xlsx(r, plant="Akron", company="Pilot Plastics", labels=LABELS)
    assert a == render_health_xlsx(health(), plant="Akron", company="Pilot Plastics", labels=LABELS)
    wb = load_workbook(io.BytesIO(a))
    assert wb.sheetnames == ["Summary", "Obsolete parts", "Repeat faults", "PM gaps", "Knowledge gaps", "Method"]
    summary = {row[0]: row[1] for row in wb["Summary"].iter_rows(values_only=True) if row[0]}
    assert summary["Headline"] == r.headline.text
    assert summary["Missing inputs"] == "Robot / HMI backups"
    faults = list(wb["Repeat faults"].iter_rows(values_only=True))
    assert faults[1][:4] == ("Filler", "E101", 3, 4.5) and "WO-1" in faults[1][-1]
    parts = list(wb["Obsolete parts"].iter_rows(values_only=True))
    assert parts[1][0] == "Filler" and parts[1][-1] == "Filler / ENBT"


def test_pilot_report_baseline_vs_now_and_only_confirmed_results():
    now = lh.Kpis(since=date(2026, 9, 9), until=AS_OF, failures=4, downtime_hours=6.0, mttr_hours=1.0, repeat_faults=1)
    results = (ResultRow(kind="parts_found", value=14, unit="parts", summary="Found 14 parts", confirmed=True,
                         confirmed_on=date(2026, 12, 5), evidence=("device:d1",)),
               ResultRow(kind="stop_avoided", value=6, unit="hours", summary="Avoided a 6-hour stop", confirmed=False,
                         confirmed_on=None, evidence=()))
    rep = build_pilot_report(line="Filler line 1", plant="Akron", company="Pilot Plastics", start_date=date(2026, 11, 1),
                             goals=("Find parts with no spare",), cost_per_hour=25_000.0, cost_source="Plant finance",
                             baseline={"downtime_hours": 10.0, "mttr_hours": 2.0, "repeat_faults": 3}, now=now,
                             results=results, headline=health().headline.text, report_date=AS_OF)
    assert isinstance(rep, PilotReport)
    assert [r.summary for r in rep.results] == ["Found 14 parts"]
    assert [(k.label, k.baseline, k.now, k.change) for k in rep.kpis] == [
        ("Downtime hours (90 days)", 10.0, 6.0, -4.0), ("MTTR (hours)", 2.0, 1.0, -1.0), ("Repeat faults", 3, 1, -2)]
    assert rep.downtime_cost_change == -100_000
    a = render_pilot_pdf(rep)
    assert a == render_pilot_pdf(rep) and a[:5] == b"%PDF-"
    assert a.count(b"/Type /Page\n") + a.count(b"/Type /Page\r") + a.count(b"/Type /Page ") >= 1
    assert b"Found 14 parts" in a and b"Avoided a 6-hour stop" not in a


def test_missing_baseline_reads_not_captured():
    now = lh.Kpis(since=date(2026, 9, 9), until=AS_OF, failures=0, downtime_hours=0.0, mttr_hours=None, repeat_faults=0)
    rep = build_pilot_report(line="L", plant="P", company="C", start_date=AS_OF, goals=(), cost_per_hour=1.0,
                             cost_source="x", baseline={}, now=now, results=(), headline="h", report_date=AS_OF)
    assert all(k.baseline is None and k.change is None for k in rep.kpis)
    assert rep.downtime_cost_change is None
    assert render_pilot_pdf(rep)[:5] == b"%PDF-"


def test_health_filename_is_ascii():
    assert health_filename("Akron Plant", "Filler line 1", AS_OF, "pdf") == \
        "racklore-line-health-akron-plant-filler-line-1-2026-12-08.pdf"
