"""Read the two public datasets as published (brief 160). Plain CSV reading, no app code: these readers give the
independent side of every comparison (the OEE number, the campaign dates, the stop types) and the stop table the
app imports for PIADE.

* Heavy clay (Zenodo 10.5281/zenodo.24553268): stop logs before and after a Lean Six Sigma project, and daily OEE
  exports. The two stop logs spell their headers differently ("StopStartTime" / "Stop start time"); the after file
  carries ~1,000 empty columns and blank rows from a spreadsheet export.
* PIADE (Zenodo 10.5281/zenodo.7071747): machine state intervals of five packaging machines. Only ``downtime``
  intervals are stops; ``idle``, ``production``, ``performance_loss`` and ``scheduled_downtime`` are not.
"""
from __future__ import annotations

import csv
import io
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Mapping, Optional, Sequence

DAYS_PER_MONTH = 30            # the same normalisation as rules.impact


def _open(path: Path) -> io.StringIO:
    return io.StringIO(path.read_bytes().decode("utf-8-sig"), newline="")


def _key(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.lower())


def _round(x: float, digits: int = 1) -> float:
    """Half away from zero, like rules.impact.round_half, so the two sides round the same way."""
    from decimal import ROUND_HALF_UP, Decimal

    return float(Decimal(repr(x)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


# ---- PIADE ----------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class PiadeStop:
    row: int
    machine: str
    alarm: str
    start: datetime
    end: datetime
    elapsed_ms: int

    @property
    def minutes(self) -> float:
        return self.elapsed_ms / 60000.0


@dataclass(frozen=True)
class PiadeRead:
    stops: tuple[PiadeStop, ...]
    rows: int
    type_counts: dict[str, int]
    skipped: int                    # downtime rows without a readable start / end, or ending before they start


def _epoch(v: str) -> Optional[datetime]:
    try:
        return datetime.fromtimestamp(float(v), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def read_piade(path: Path) -> PiadeRead:
    stops: list[PiadeStop] = []
    types: Counter[str] = Counter()
    skipped = rows = 0
    for i, r in enumerate(csv.DictReader(_open(path)), start=2):
        rows += 1
        kind = (r.get("type") or "").strip()
        types[kind] += 1
        if kind != "downtime":
            continue
        start, end = _epoch(r.get("start") or ""), _epoch(r.get("end") or "")
        if start is None or end is None or end < start:
            skipped += 1
            continue
        try:
            elapsed = int(float(r.get("elapsed") or ""))
        except ValueError:
            elapsed = int(round((end - start).total_seconds() * 1000))
        stops.append(PiadeStop(i, (r.get("equipment_ID") or "").strip(), (r.get("alarm") or "").strip(), start, end,
                               elapsed))
    stops.sort(key=lambda s: (s.machine, s.start, s.row))
    return PiadeRead(tuple(stops), rows, dict(types), skipped)


def piade_stop_table(stops: Sequence[PiadeStop]) -> bytes:
    """The stop table a plant would export: one row per downtime interval (seconds kept, milliseconds dropped)."""
    out = io.StringIO(newline="")
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["Machine", "Alarm", "Start", "End"])
    for s in stops:
        w.writerow([s.machine, s.alarm, s.start.strftime("%Y-%m-%d %H:%M:%S"), s.end.strftime("%Y-%m-%d %H:%M:%S")])
    return out.getvalue().encode("utf-8")


PIADE_MAPPING = {"Machine": "machine", "Alarm": "fault_code", "Start": "start", "End": "end"}


# ---- heavy clay stop logs -------------------------------------------------------------------------------

_FIELDS = {"date": "date", "productcode": "product", "stopgroup": "group", "stop": "stop", "stoptype": "stop_type",
           "stoplocation": "location", "extratext": "extra_text", "stopstarttime": "start", "stopendtime": "end"}


@dataclass(frozen=True)
class StopLog:
    headers: tuple[str, ...]
    rows: tuple[dict[str, str], ...]          # non-blank rows, keys from _FIELDS (+ minutes)
    first_day: date
    last_day: date
    stop_types: dict[str, int]
    unplanned_minutes: float
    locations: tuple[str, ...]


def _field(h: str) -> Optional[str]:
    k = _key(h)
    if k.startswith("stopduration"):
        return "minutes"
    return _FIELDS.get(k)


def read_stop_log(path: Path) -> StopLog:
    reader = csv.reader(_open(path))
    headers = next(reader)
    fields = [_field(h) for h in headers]
    rows = []
    for raw in reader:
        if not any(c.strip() for c in raw):
            continue
        rows.append({f: (raw[i].strip() if i < len(raw) else "") for i, f in enumerate(fields) if f})
    starts = [datetime.strptime(r["start"], "%Y-%m-%d %H:%M") for r in rows]
    types = Counter(r["stop_type"] for r in rows)
    unplanned = sum(float(r["minutes"]) for r in rows if r["stop_type"].lower() == "unplanned")
    return StopLog(tuple(headers), tuple(rows), min(starts).date(), max(starts).date(), dict(sorted(types.items())),
                   unplanned, tuple(sorted({r["location"] for r in rows if r["location"]})))


def heavy_clay_mapping(headers: Sequence[str], proposed: Mapping[str, Optional[str]]) -> dict[str, str]:
    """What a person confirms in the import preview: the fixed rules' fields, plus the three columns the rules leave
    unplaced (the stop reason is the fault code, the stop location is the machine, the stop group is the reason
    text), and the product code, which the value rules can take for a fault code, kept as a note. Everything else is kept as notes; empty spreadsheet columns are skipped."""
    out = {}
    for h in headers:
        k = _key(h)
        if not h.strip():
            out[h] = "skip"
        elif k == "stop":
            out[h] = "fault_code"
        elif k == "stoplocation":
            out[h] = "machine"
        elif k == "stopgroup":
            out[h] = "reason"
        elif k == "productcode":
            out[h] = "notes"          # a product code looks like a fault code to the value rules; it is not one
        else:
            out[h] = proposed.get(h) or "notes"
    return out


def relabels(before: StopLog, after: StopLog) -> list[dict]:
    """Stop names that are new in the after log at a location, and the before log's unplanned stops at that location
    whose free text already says that name: a reason that 'vanished' may only have been renamed (the dataset's
    README says codes were refined between the campaigns)."""
    def unplanned(log: StopLog) -> list[dict[str, str]]:
        return [r for r in log.rows if r["stop_type"].lower() == "unplanned"]

    seen = {(r["location"], r["stop"].upper()) for r in before.rows}
    out = []
    for loc, name in sorted({(r["location"], r["stop"].upper()) for r in unplanned(after)} - seen):
        was = [r for r in unplanned(before) if r["location"] == loc and r["extra_text"].strip().upper() == name]
        if not was:
            continue
        now = [r for r in unplanned(after) if r["location"] == loc and r["stop"].upper() == name]
        codes = Counter(r["stop"] for r in was)
        out.append({"location": loc, "after_stop": name, "before_logged_as": dict(sorted(codes.items())),
                    "before_stops": len(was), "before_minutes": _round(sum(float(r["minutes"]) for r in was)),
                    "after_stops": len(now), "after_minutes": _round(sum(float(r["minutes"]) for r in now))})
    return out


# ---- heavy clay OEE (the independent number) ------------------------------------------------------------

@dataclass(frozen=True)
class OeeRead:
    days: int
    first_day: date
    last_day: date
    unplanned_seconds: float


def read_oee(path: Path) -> OeeRead:
    """Sum of the 'Sum of unplannedStopsTimeSec' column (one row per working day), as exported by the monitoring
    system. Nothing from the stop log, nothing from the app."""
    reader = csv.reader(_open(path))
    headers = next(reader)
    keys = [_key(h) for h in headers]
    col = keys.index("sumofunplannedstopstimesec")
    day = keys.index("shiftdate")
    total, days = 0.0, []
    for raw in reader:
        if not any(c.strip() for c in raw):
            continue
        total += float(raw[col])
        days.append(datetime.strptime(raw[day].strip(), "%m/%d/%y").date())
    return OeeRead(len(days), min(days), max(days), total)


def per_month(minutes: float, days: int) -> float:
    return minutes / days * DAYS_PER_MONTH


def independent_recovered(before: OeeRead, after: OeeRead, *, before_days: int, after_days: int) -> dict[str, float]:
    """The impact rule's quantity from the OEE exports: unplanned stop minutes per 30 calendar days of each
    campaign window, before minus after."""
    b = per_month(before.unplanned_seconds / 60.0, before_days)
    a = per_month(after.unplanned_seconds / 60.0, after_days)
    return {"before_minutes_per_month": _round(b), "after_minutes_per_month": _round(a),
            "recovered_minutes_per_month": _round(b - a)}
