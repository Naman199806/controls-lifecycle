"""PLC-module risk cases frozen before brief 65 added equipment scoring.

`python packages/rules/tests/risk_regression_cases.py` rewrites fixtures/risk_regression_plc.json from
the current code; only do that on purpose, when PLC weights change (and bump the weights version).
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path

from parser import Match
from parser.core.device import Device

from rules.risk import FailureHistory, score_device

SNAPSHOT = Path(__file__).parent / "fixtures" / "risk_regression_plc.json"


def cases():
    statuses = ["active", "active_mature", "end_of_life", "discontinued", None]
    spares = [None, ("exact", 2), ("exact", 0), ("series_mismatch", 0), ("no_spare", 0)]
    crits = [1, 3, 5]
    extras = [
        {},
        {"firmware_age_years": 12, "downtime_cost_per_hour": 60000},
        {"failure_history": {"failures": 4, "downtime_minutes": 600, "citations": ["wo.csv row 2 (WO-1)"]}},
        {"firmware_age_years": 6, "downtime_cost_per_hour": 12000,
         "failure_history": {"failures": 7, "downtime_minutes": 2000, "citations": []}},
    ]
    for i, (st, sp, cr, ex) in enumerate(itertools.product(statuses, spares, crits, extras)):
        yield {"id": i, "status": st, "spares": sp, "criticality": cr, "inhibited": i % 7 == 0, **ex}


def run(case: dict) -> dict:
    dev = Device(name=f"M{case['id']}", catalog_number="1756-ENBT", series="A", raw_catalog_number="1756-ENBT/A",
                 vendor="Rockwell Automation", firmware="6.001", parent="Local", slot=1, address=None,
                 keying="Disabled", inhibited=case["inhibited"])
    sp = case["spares"]
    m = None if sp is None else Match(device_name=dev.name, catalog_number="1756-ENBT", series="A",
                                      match_type=sp[0], qty_available=sp[1])
    fh = case.get("failure_history")
    s = score_device(dev, case["status"], m, case["criticality"], case.get("downtime_cost_per_hour"),
                     firmware_age_years=case.get("firmware_age_years"),
                     failure_history=FailureHistory(**fh) if fh else None)
    return {"id": case["id"], "score": s.score, "band": s.band,
            "factors": [[f.name, f.points, f.reason] for f in s.factors]}


if __name__ == "__main__":
    SNAPSHOT.write_text(json.dumps([run(c) for c in cases()], indent=0) + "\n", encoding="utf-8")
    print(f"wrote {SNAPSHOT}")
