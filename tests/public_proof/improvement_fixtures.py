"""Synthetic brick-plant files for brief 165 (same columns as the public files, invented values and notes).

``write(folder)`` writes the two stop logs and the two OEE exports into ``folder``; nothing is committed as data.
Before: 20 working days. After: 10, written with the after file's header spelling, a trailing empty column and
blank rows, like the published export. The story, checkable by hand:

* broken bricks at the hacking station, 10 min a day for 10 days; after, 3 stops and operators stop writing notes;
* the dryer exit transfer car slips every other day (5 min); after, gone;
* the cutter wire fails 5 times, logged as MECHANICAL FAILURE with the note "WIRE FAILURE"; after, 3 stops
  under a new stop name "WIRE FAILURE" (a relabel, not a fix);
* bent racks at the unloading elevator, 4 stops; after, 4 stops under "OTHER FAILURE", note kept;
* one silo stop (not a problem: once), one planned cleaning (never counted).
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

BEFORE_HEADER = ("Date,Productcode,StopGroup,Stop,StopType,StopLocation,ExtraText,StopStartTime,StopEndTime,"
                 "StopDuration(min)")
AFTER_HEADER = ("Date,Product code,Stop group,Stop,Stop type,Stop Location,Extra text,Stop start time,Stop end time,"
                "Stop duration (min) (TTR),")
OEE_HEADER = ("shiftDate,OEE,Availability,Performance,Quality,Sumof goodProductionTimeSec,Sum of slowProductionTimeSec,"
              "Sumof plannedTime,Sumof idealProductionQuantity,Sum of plannedStopsTimeSec,Sum of unplannedStopsTimeSec,"
              "Sum of goodQty,Sum of totalQty")

BRICKS = "ΣΠΑΣΜΕΝΑ ΤΟΥΒΛΑ"
SLIP = "ΠΑΤΙΝΑΡΕΙ Ο ΜΕΤΑΦ. ΕΞΟΔΟΥ ΣΤΗ ΓΡΑΜΜΗ 5-6"
BENT = "ΣΤΡΑΒΟ ΤΕΛΑΡΟ"
UNLOADING = "HYDRAULIC ELEVATOR (UNLOADING)"
BEFORE_START, AFTER_START = date(2025, 10, 1), date(2026, 2, 2)
BEFORE_DAYS, AFTER_DAYS = 20, 10


def _row(d: date, group: str, name: str, kind: str, where: str, note: str, hour: int, minutes: int,
         trailing: str = "") -> str:
    iso = d.isoformat()
    end = f"{hour:02d}:{minutes:02d}"
    return (f"{d.month}/{d.day}/{d.strftime('%y')},KK250,{group},{name},{kind},{where},{note},{iso} {hour:02d}:00,"
            f"{iso} {end},{minutes}{trailing}")


def before_rows() -> list[str]:
    d0, out = BEFORE_START, []
    for d in range(10):
        out.append(_row(d0 + timedelta(d), "MATERIALS", "MANUAL BRICK HANDLING", "Unplanned", "HACKING STATION",
                        BRICKS, 8, 10))
    for d in range(6):
        out.append(_row(d0 + timedelta(2 * d), "FAILURE", "AUTOMATION FAILURE", "Unplanned", "DRYER", SLIP, 9, 5))
    for d in range(5):
        out.append(_row(d0 + timedelta(3 * d), "FAILURE", "MECHANICAL FAILURE", "Unplanned", "CUTTER",
                        "WIRE FAILURE", 10, 6))
    for d in range(4):
        out.append(_row(d0 + timedelta(4 * d), "MATERIALS", "RACKS", "Unplanned", UNLOADING, BENT, 11, 5))
    out.append(_row(d0 + timedelta(5), "FAILURE", "AUTOMATION FAILURE", "Unplanned", "SILO",
                    "ΔΕΝ ΕΚΚΙΝΟΥΣΑΝ ΤΑ ΕΜΒΟΛΑ", 12, 40))
    out.append(_row(d0 + timedelta(1), "OPERATIONAL", "CLEANING", "Planned - Included in OEE", "EXTRUDER PRESS", "-",
                    13, 59))
    return out


def after_rows() -> list[str]:
    d0, out, t = AFTER_START, [], ","
    for d in range(3):
        out.append(_row(d0 + timedelta(d), "MATERIALS", "MANUAL BRICK HANDLING", "Unplanned", "HACKING STATION", "-",
                        8, 10, t))
    for d in range(3):
        out.append(_row(d0 + timedelta(2 * d), "FAILURE", "WIRE FAILURE", "Unplanned", "CUTTER", "", 9, 6, t))
    for d in range(4):
        out.append(_row(d0 + timedelta(2 * d), "FAILURE", "OTHER FAILURE", "Unplanned", UNLOADING, BENT, 10, 5, t))
    return out


def _oee(first: date, days: int) -> str:
    rows = [OEE_HEADER]
    d = first
    for _ in range(days):
        rows.append(f"{d.month}/{d.day}/{d.strftime('%y')},0.8,0.9,0.9,1,25000,1000,29700,9000,0,600,8000,8000")
        d += timedelta(days=1)
    return "\n".join(rows) + "\n"


def write(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "DowntimeDataset.csv").write_text("﻿" + "\n".join([BEFORE_HEADER, *before_rows()]) + "\n",
                                                encoding="utf-8")
    after = [AFTER_HEADER, *after_rows()[:5], ",,,,,,,,,,", *after_rows()[5:], ",,,,,,,,,,"]
    (folder / "DowntimeDataset_afterLSS.csv").write_text("﻿" + "\n".join(after) + "\n", encoding="utf-8")
    (folder / "OEEdataset.csv").write_text(_oee(BEFORE_START, BEFORE_DAYS), encoding="utf-8")
    (folder / "OEEdataset_afterLSS.csv").write_text(_oee(AFTER_START, AFTER_DAYS), encoding="utf-8")
    return folder
