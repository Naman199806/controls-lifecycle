"""Write the synthetic fixtures for brief 160 (same columns as the public files, invented values).

    python tests/public_proof/make_fixtures.py

Deterministic: no randomness, so the files in git are exactly what this writes. Numbers chosen so a person can
check them by hand (see the expectations in tests/public_proof/test_public_proof_*.py and tests/e2e).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent / "fixtures"

BEFORE_HEADER = ("Date,Productcode,StopGroup,Stop,StopType,StopLocation,ExtraText,StopStartTime,StopEndTime,"
                 "StopDuration(min)")
AFTER_HEADER = ("Date,Product code,Stop group,Stop,Stop type,Stop Location,Extra text,Stop start time,Stop end time,"
                "Stop duration (min) (TTR)")
OEE_BEFORE_HEADER = ("shiftDate,OEE,Availability,Performance,Quality,Sumof goodProductionTimeSec,"
                     "Sum of slowProductionTimeSec,Sumof plannedTime,Sumof idealProductionQuantity,"
                     "Sum of plannedStopsTimeSec,Sum of unplannedStopsTimeSec,Sum of goodQty,Sum of totalQty")
OEE_AFTER_HEADER = ("shiftDate,OEE,Availability,Performance,Quality,Sum of goodProdction,Sum of slowProduction,"
                    "Sum of plannedTime,Sum of idealQty,Sum of plannedStopsTimeSec,Sum of unplannedStopsTimeSec,"
                    "Sum of goodQty,Sum of totalQty")

# (group, stop, location, minutes) per working day, cycling. Before: the cutter wire is the big loss.
BEFORE_DAY = [("SETUPS-CHANGEOVERS", "WIRE ROLL REPLACEMENT", "CUTTER", 20),
              ("FAILURE", "MECHANICAL FAILURE", "HACKING STATION", 15),
              ("MATERIALS", "MANUAL BRICK HANDLING", "HACKING STATION", 5)]
AFTER_DAY = [("SETUPS-CHANGEOVERS", "WIRE ROLL REPLACEMENT", "CUTTER", 10),
             ("FAILURE", "MECHANICAL FAILURE", "HACKING STATION", 12)]
PLANNED = ("OPERATIONAL", "CLEANING", "EXTRUDER PRESS", 30, "Planned - Included in OEE")


def _us(d: date) -> str:
    return f"{d.month}/{d.day}/{d.strftime('%y')}"


def _working_days(first: date, n: int) -> list[date]:
    out, d = [], first
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def _stop_log(days: list[date], plan: list[tuple], trailing: str, header: str) -> tuple[str, dict[date, int]]:
    rows, unplanned = [header + trailing], {}
    for i, d in enumerate(days):
        t = datetime(d.year, d.month, d.day, 7, 15)
        events = [(PLANNED[0], PLANNED[1], PLANNED[2], PLANNED[3], PLANNED[4])] if i % 2 == 0 else []
        events += [(g, s, loc, m, "Unplanned") for g, s, loc, m in plan]
        unplanned[d] = 0
        for g, s, loc, m, kind in events:
            t += timedelta(minutes=25)
            end = t + timedelta(minutes=m)
            extra = "ΒΛΑΒΗ ΒΑΛΒΙΔΑΣ" if s == "MECHANICAL FAILURE" and i == 0 else "-"
            rows.append(f"{_us(d)},KK250,{g},{s},{kind},{loc},{extra},{t:%Y-%m-%d %H:%M},{end:%Y-%m-%d %H:%M},"
                        f"{m}{trailing}")
            if kind == "Unplanned":
                unplanned[d] += m * 60
            t = end
    return "\n".join(rows) + "\n", unplanned


def _oee(days: list[date], unplanned: dict[date, int], header: str) -> str:
    rows = [header]
    for d in days:
        u = unplanned[d]
        rows.append(f"{_us(d)},0.7,0.8,0.9,0.99,20000,1000,29700,30000,600,{u},28000,28300")
    return "\n".join(rows) + "\n"


def piade_rows() -> str:
    """Two machines. s_1: alarm A_065 stops of 2, 4, 6, 8, ... min cycling, alarm A_101 of 30 min.
    s_2: alarm A_005 stops of 3 min. Production and idle rows in between (not stops)."""
    rows = ["interval_start,equipment_ID,alarm,type,start,end,elapsed,pi,po,speed"]
    base = datetime(2020, 1, 1, 6, 0, tzinfo=timezone.utc)
    for machine, plan in (("s_1", [("A_065", m) for m in (2, 4, 6, 8)] + [("A_101", 30)]),
                          ("s_2", [("A_005", 3), ("A_005", 3), ("A_027", 1)])):
        t = base
        for k in range(10):
            for alarm, minutes in plan:
                for kind, mins, a in (("production", 20, "A_000"), ("downtime", minutes, alarm), ("idle", 5, "A_000")):
                    end = t + timedelta(minutes=mins)
                    s, e = t.timestamp(), end.timestamp()
                    rows.append(f"{t.isoformat(sep=' ', timespec='microseconds')},{machine},{a},{kind},{s:.3f},"
                                f"{e:.3f},{int(round((e - s) * 1000))},100,99,0")
                    t = end
            t += timedelta(hours=10)
    return "\n".join(rows) + "\n"


def main() -> None:
    hc = HERE / "heavy_clay"
    pi = HERE / "piade"
    hc.mkdir(parents=True, exist_ok=True)
    pi.mkdir(parents=True, exist_ok=True)
    before_days = _working_days(date(2025, 9, 22), 10)
    after_days = _working_days(date(2026, 1, 30), 10)
    before, ub = _stop_log(before_days, BEFORE_DAY, "", BEFORE_HEADER)
    after, ua = _stop_log(after_days, AFTER_DAY, ",,,,", AFTER_HEADER)
    after += ",,,,,,,,,,,,,,\n" * 3                                      # blank rows, as the real export has
    (hc / "DowntimeDataset.csv").write_bytes(("﻿" + before).encode("utf-8"))
    (hc / "DowntimeDataset_afterLSS.csv").write_bytes(("﻿" + after).encode("utf-8"))
    (hc / "OEEdataset.csv").write_bytes(("﻿" + _oee(before_days, ub, OEE_BEFORE_HEADER)).encode("utf-8"))
    (hc / "OEEdataset_afterLSS.csv").write_text(_oee(after_days, ua, OEE_AFTER_HEADER), encoding="utf-8")
    (hc / "README.md").write_text("# Synthetic heavy clay fixture (brief 160 tests). Invented values.\n",
                                  encoding="utf-8")
    (pi / "raw_data.csv").write_text(piade_rows(), encoding="utf-8")


if __name__ == "__main__":
    main()
