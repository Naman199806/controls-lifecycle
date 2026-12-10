"""E2E (brief 140): one CMMS export, one impact number, the same in every place that shows it.

A Maximo work-order export goes through the real parser, then ``rules.impact`` (via the API's adapter) gives MTTR,
repeat stops and downtime minutes recovered. The pilot report PDF and the case study builder show exactly those
numbers, each with "how we got this number", and the web mirror's golden vectors agree with the Python rule.
Synthetic files only. No network, no LLM; nothing is written to a PLC, MES or CMMS.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api" / "tests"))

START = date(2026, 11, 1)            # pilot start: baseline 2-31 Oct, pilot 1-30 Nov
TODAY = date(2026, 12, 8)
MACHINE = "FILLER-01"


def maximo() -> bytes:
    """12 repairs in the baseline (60 min each; two comms faults 5 days apart = 1 repeat), 10 in the pilot (40 min)."""
    rows = ["WONUM,DESCRIPTION,ASSETNUM,LOCATION,WORKTYPE,STATUS,REPORTDATE,ACTFINISH,FAILURECODE,ITEMNUM,DOWNTIME"]
    for i in range(12):
        day = 3 + 2 * i
        code = "COMMLOSS" if i in (0, 2) else f"JAM{i}"
        rows.append(f"B{i},Stop {i},{MACHINE},L1,CM,CLOSE,2026-10-{day:02d} 08:00,2026-10-{day:02d} 09:00,{code},,1")
    for i in range(10):
        day = 2 + 3 * i
        rows.append(f"P{i},Stop {i},{MACHINE},L1,CM,CLOSE,2026-11-{day:02d} 08:00,2026-11-{day:02d} 08:40,JAM{i},,")
    rows.append(f"PM1,Lube,{MACHINE},L1,PM,CLOSE,2026-11-05 07:00,2026-11-05 11:00,,,4")      # not a stop
    return ("\n".join(rows) + "\n").encode()


@dataclass
class Order:
    """What ``store.pilot.line_work_orders`` gives the case study builder."""
    id: str
    machine_id: str | None
    machine: str | None
    opened_at: object
    closed_at: object
    failure_code: str | None
    downtime_minutes: float | None
    type: str


def test_cmms_export_to_one_impact_number_in_report_and_case_study():
    from parser.workorders import import_work_orders_csv
    from rules import impact
    from rules import line_health as lh
    from rules.case_study import metrics_from_facts

    from api.reports.impact import orders_from_work_orders, plant_cost
    from api.reports.line_health import build_pilot_report, render_pilot_pdf

    wo = import_work_orders_csv(maximo())
    assert wo.format == "maximo" and not wo.rejected
    orders = [lh.WorkOrderIn(id=o.external_id, machine_id="m1", machine=o.asset_ref, opened_at=o.opened_at,
                             closed_at=o.closed_at, failure_code=o.failure_code, description=o.description,
                             downtime_minutes=o.downtime_minutes, type=o.type) for o in wo.orders]

    # 1. the rule. Baseline 12 x 60 = 720 min / 30 d; pilot 10 x 40 = 400 min / 30 d.
    #    Recovered 720 - 400 = 320 min/month = faster fixes 10 x 20 = 200 + fewer stops 2 x 60 = 120.
    b, p = impact.pilot_windows(START, TODAY)
    cph, src = plant_cost(18_000, "Plant controller, 2026 budget")
    r = impact.compute(baseline=b, pilot=p, work_orders=orders_from_work_orders(orders), plant_cost_per_hour=cph,
                       plant_cost_source=src)
    assert r.status == "ok" and r.source == "work_orders"
    assert (r.mttr_before_minutes, r.mttr_after_minutes) == (60.0, 40.0)
    assert (r.repeat_stops_before, r.repeat_stops_after) == (1, 0)
    assert r.recovered_minutes_per_month == 320.0
    assert (r.recovered_from_faster_fixes, r.recovered_from_fewer_stops) == (200.0, 120.0)
    assert r.dollars_per_month == 96_000.0 and r.cost.basis == "plant"       # 320 x $300/min
    # the Racklore default cost is not the plant's figure: the public benchmark is used, labelled
    assert plant_cost(lh.DEFAULT_COST_PER_HOUR, lh.DEFAULT_COST_SOURCE) == (None, None)

    # 2. the pilot report: same rows, the money line, and how we got the number
    rep = build_pilot_report(line="Filler line 1", plant="Akron", company="Pilot Plastics", start_date=START,
                             goals=("Halve repeat comms faults",), cost_per_hour=18_000.0,
                             cost_source="Plant controller, 2026 budget", baseline={}, now=lh.compute_kpis(
                                 orders, since=b.start, until=TODAY), results=(), headline="", report_date=TODAY,
                             impact=r)
    assert [(k.key, k.baseline, k.now) for k in rep.kpis] == [
        ("mttr_minutes", 60.0, 40.0), ("repeat_stops", 1.0, 0.0), ("downtime_minutes_per_month", 720.0, 400.0)]
    assert rep.downtime_cost_change == -96_000
    pdf = render_pilot_pdf(rep)
    assert pdf[:5] == b"%PDF-" and pdf == render_pilot_pdf(rep)
    assert b"How we got this number" in pdf and b"320.0 downtime minutes recovered per month" in pdf

    # 3. the case study builder: the very same numbers, never the dollars
    facts = [Order(o.id, o.machine_id, o.machine, o.opened_at, o.closed_at, o.failure_code, o.downtime_minutes,
                   o.type) for o in orders]
    sel = metrics_from_facts(start=START, end=date(2026, 11, 30), baseline={}, orders=facts, results=[], projects=[],
                             line_ref="line:L1")
    shown = {m.key: m for m in sel.shown}
    assert (shown["mttr"].before, shown["mttr"].after) == (r.mttr_before_minutes, r.mttr_after_minutes)
    assert (shown["repeat_stops_measured"].before, shown["repeat_stops_measured"].after) == (1.0, 0.0)
    assert shown["downtime_recovered"].value == r.recovered_minutes_per_month
    assert not any(m.unit.startswith("usd") for m in sel.shown)

    # 4. the web mirror checks the same golden vectors
    vectors = json.loads((ROOT / "apps/web/features/impact/impact-vectors.json").read_text(encoding="utf-8"))
    assert vectors == impact.golden_vectors()
