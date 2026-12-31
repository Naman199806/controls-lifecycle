"""Read an MES export (CSV or XLSX): a downtime log or production counts per shift.

Read-only: we import exports, we never write to an MES. Every non-blank data row ends up either as
an event / run or as a `RejectedRow` with its row number and reason; nothing is dropped silently.

Times: ISO 8601, dd.mm.yyyy or a/b/yyyy with an optional time. a/b/yyyy is read month first unless
the file has a date whose first part is above 12 (then day first), or `day_first` says otherwise.
A time without an offset is taken as UTC.

Stop end vs duration (brief 161): exports such as Evocon give end times cut to the whole minute and the exact
duration in its own column. When both are mapped and agree within DURATION_TOLERANCE_MINUTES, the stop ends at
start + duration. When they disagree by more, the end time is kept and the row gets a warning naming both values.

Stop class (brief 163): the planned column's label gives `planned` and `oee_loss` (`formats.stop_class`):
"Planned - Included in OEE" is planned and still an OEE loss.

Plant-reported KPIs (brief 161): a production export may carry the plant's own availability, performance, quality
and OEE per period, as 0 to 1 or in percent. They are kept beside the counts, never used to compute ours. A value
that cannot be read is left out with a row warning; the counts still import.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Callable, Optional

from parser.core.reading import (
    COMMA, DAY_FIRST, MONTH_FIRST, POINT, NumberReading, date_note, decide_dates, decide_numbers, file_hint, number_note,
    read_numeric_date,
)

from .formats import FIELDS, SYNONYMS, detect_kind, header_key, stop_class
from .model import (
    KINDS, DowntimeEvent, Kind, MesLimitError, MesParseError, MesResult, ProductionRun, RejectedRow, RowWarning,
)
from .reader import iter_rows

MAX_ROWS = 100_000
MAX_EVENT_DAYS = 31        # a stop longer than this is almost always a wrong end date
MAX_RUN_HOURS = 24 * 7     # one production row covers at most a week
DURATION_TOLERANCE_MINUTES = 1    # an end time and a duration this close agree; the exact duration wins
PLANT_KPI_MAX = 2.0        # 200%: performance can pass 100%; anything above is not a KPI
PERCENT_ABOVE = 1.5        # a plant-KPI column with a plain value above this is in percent
PLANT_KPIS = {"plant_availability": "availability", "plant_performance": "performance",
              "plant_quality": "quality", "plant_oee": "OEE"}
IDEAL_CYCLE_BASES = ("rated", "derived")
_NUMERIC_FIELDS = ("duration_minutes", "shift_minutes", "good", "scrap", "total", "ideal_cycle_seconds",
                   "ideal_rate_per_hour", *PLANT_KPIS)

_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?)?(Z|[+-]\d{2}:?\d{2})?$")
_TIME = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp][Mm])?$")


# ---- cell parsers (raise ValueError with a plain-words reason) ------------------------------

def _hour(hh: str | None, ampm: str | None) -> int:
    hour = int(hh or 0)
    if ampm:
        if not 1 <= hour <= 12:
            raise ValueError
        hour = hour % 12 + (12 if ampm.lower() == "pm" else 0)
    return hour


def parse_datetime(text: str, *, day_first: bool, what: str) -> datetime:
    """An aware UTC datetime from ISO 8601, dd.mm.yyyy or a/b/yyyy (+ optional time)."""
    t = text.strip()
    try:
        if _ISO.match(t):
            dt = datetime.fromisoformat(t.replace("Z", "+00:00"))
        else:
            got = read_numeric_date(t, DAY_FIRST if day_first else MONTH_FIRST)
            if got is None:
                raise ValueError
            dt = got
    except ValueError:
        raise ValueError(f"{what} is not a date and time: {t!r}") from None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_time(text: str, *, what: str) -> Optional[time]:
    """A time of day ("06:00", "2:30 PM"), or None when the cell is a full date instead."""
    m = _TIME.match(text.strip())
    if not m:
        return None
    hh, mm, ss, ampm = m.groups()
    try:
        return time(_hour(hh, ampm), int(mm), int(ss or 0))
    except ValueError:
        raise ValueError(f"{what} is not a time: {text.strip()!r}") from None


def parse_number(text: str, *, what: str, decimal_comma: bool = False,
                 reading: Optional[NumberReading] = None) -> Decimal:
    """A non-negative number, read the way its column is (`reading`)."""
    reading = reading or NumberReading(COMMA if decimal_comma else POINT)
    value = reading.read(text.strip(), what=what)
    if value < 0:
        raise ValueError(f"{what} is negative: {text.strip()!r}")
    return value


def parse_count(text: str, *, what: str, decimal_comma: bool = False,
                reading: Optional[NumberReading] = None) -> int:
    value = parse_number(text, decimal_comma=decimal_comma, reading=reading, what=what)
    if value != value.to_integral_value():
        raise ValueError(f"{what} is not a whole number: {text.strip()!r}")
    return int(value)


# ---- columns ------------------------------------------------------------------------------

def _resolve_columns(kind: Kind, headers: list[str], column_map: Optional[dict[str, str]]) -> dict[str, str]:
    by_key: dict[str, str] = {}
    for h in headers:
        if h and header_key(h) not in by_key:
            by_key[header_key(h)] = h
    chosen: dict[str, str] = {}
    for fld, keys in SYNONYMS[kind].items():
        for k in keys:
            if k in by_key and by_key[k] not in chosen.values():
                chosen[fld] = by_key[k]
                break
    for fld, header in (column_map or {}).items():
        if fld not in FIELDS[kind]:
            raise MesParseError(f"unknown {kind} field in column mapping: {fld!r}",
                                details={"allowed": list(FIELDS[kind])})
        if not header:
            chosen.pop(fld, None)
            continue
        match = header if header in headers else by_key.get(header_key(header))
        if match is None:
            raise MesParseError(f"column mapping header {header!r} not found in file", details={"headers": headers})
        for other, h in list(chosen.items()):
            if h == match and other != fld:
                chosen.pop(other)
        chosen[fld] = match

    def need(cond: bool, message: str, missing: list[str]) -> None:
        if not cond:
            raise MesParseError(message, details={"headers": headers, "missing": missing, "kind": kind})

    need("machine_ref" in chosen or "line_ref" in chosen,
         "map a machine or line column so rows can be matched", ["machine_ref", "line_ref"])
    if kind == "downtime":
        need("start" in chosen, "no column for the stop start; set it in the column mapping", ["start"])
        need("end" in chosen or "duration_minutes" in chosen,
             "map the stop end or its duration in minutes", ["end", "duration_minutes"])
    else:
        need("start" in chosen or "date" in chosen, "map the shift date or start", ["date", "start"])
        need("good" in chosen or "total" in chosen, "map the good count (or total and scrap)", ["good"])
        need("ideal_cycle_seconds" in chosen or "ideal_rate_per_hour" in chosen,
             "map the ideal cycle time (seconds per unit) or the rated speed per hour",
             ["ideal_cycle_seconds", "ideal_rate_per_hour"])
    return chosen


def preview_mes(source: str | Path | bytes, n: int = 20) -> tuple[list[str], list[dict[str, str | int]]]:
    """Headers and the first `n` non-blank data rows as read (no mapping needed), for a preview."""
    headers, it, _, _ = iter_rows(source)
    out: list[dict[str, str | int]] = []
    for row_number, row in enumerate(it, start=2):
        if len(out) >= n:
            break
        if any(c.strip() for c in row):
            out.append({"row_number": row_number,
                        **{h: (row[i] if i < len(row) else "") for i, h in enumerate(headers) if h}})
    return headers, out


# ---- import -------------------------------------------------------------------------------

def import_mes(
    source: str | Path | bytes,
    *,
    kind: Optional[str] = None,
    column_map: Optional[dict[str, str]] = None,
    day_first: Optional[bool] = None,
    decimal: Optional[str] = None,
    max_rows: int = MAX_ROWS,
) -> MesResult:
    """Parse an MES export. The kind (downtime / production) is detected from the headers unless given.

    `column_map` maps fields (DOWNTIME_FIELDS / PRODUCTION_FIELDS) to header names and overrides the
    header synonyms. `day_first` and `decimal` ("." or ",") are what a person chose; without them each column
    is read as a whole (`parser.core.reading`).
    """
    headers, it, file_type, delim = iter_rows(source)
    if kind is not None and kind not in KINDS:
        raise MesParseError(f"unknown kind {kind!r}", details={"allowed": list(KINDS)})
    k: Optional[Kind] = kind or detect_kind(headers)  # type: ignore[assignment]
    if k is None:
        raise MesParseError("could not tell whether this is a downtime log or production counts; "
                            "pick the kind and map the columns", details={"headers": headers})
    cols = _resolve_columns(k, headers, column_map)
    index = {fld: headers.index(h) for fld, h in cols.items()}

    data: list[tuple[int, list[str]]] = []
    for row_number, row in enumerate(it, start=2):
        if not any(c.strip() for c in row):
            continue
        if len(data) >= max_rows:
            raise MesLimitError(f"file has more than {max_rows} rows; split the export",
                                details={"max_rows": max_rows})
        data.append((row_number, row))

    def cell(row: list[str], fld: str) -> str:
        i = index.get(fld)
        return row[i].strip() if i is not None and i < len(row) else ""

    dates = decide_dates([cell(r, f) for _, r in data for f in ("start", "end", "date")],
                         choice=None if day_first is None else DAY_FIRST if day_first else MONTH_FIRST)
    day_first = dates.order == DAY_FIRST
    columns = {f: [cell(r, f).rstrip("%") for _, r in data] for f in _NUMERIC_FIELDS if f in index}
    hint = file_hint(columns.values()) or (COMMA if delim not in (",", "") else None)
    nums = {f: decide_numbers(columns.get(f, ()), choice=decimal, hint=hint) for f in _NUMERIC_FIELDS}
    percent = {f: _guess_percent([cell(r, f) for _, r in data], nums[f]) for f in PLANT_KPIS if f in index}
    result = MesResult(kind=k, file_type=file_type, format="generic", headers=headers, column_map=cols,
                       day_first=day_first)
    if note := date_note(cols.get("start") or cols.get("date", ""), dates):
        result.readings.append(note)
    result.readings += [n for f in columns if (n := number_note(cols[f], nums[f]))]
    seen: dict[tuple, int] = {}
    for row_number, row in data:
        raw = {h: (row[i] if i < len(row) else "") for i, h in enumerate(headers) if h}
        result.raw_rows.append((row_number, raw))
        get: Callable[[str], str] = lambda f, r=row: cell(r, f)  # noqa: E731
        notes: list[str] = []
        try:
            if k == "downtime":
                ev = _row_to_event(get, row_number, day_first, nums, notes)
                key: tuple = ("d", ev.machine_ref, ev.line_ref, ev.start)
                item: DowntimeEvent | ProductionRun = ev
            else:
                run = _row_to_run(get, row_number, day_first, nums, notes, percent)
                key = ("p", run.machine_ref, run.line_ref, run.start)
                item = run
            if key in seen:
                raise ValueError(f"duplicate row: same {'machine' if key[1] else 'line'} and start as row {seen[key]}")
            seen[key] = row_number
            (result.events if k == "downtime" else result.runs).append(item)  # type: ignore[arg-type]
            result.warnings.extend(RowWarning(row_number, n) for n in notes)
        except ValueError as exc:
            result.rejected.append(RejectedRow(row_number, str(exc), raw))
    return result


def _refs(get) -> tuple[Optional[str], Optional[str]]:
    machine, line = get("machine_ref") or None, get("line_ref") or None
    if machine is None and line is None:
        raise ValueError("no machine or line to match on")
    return machine, line


def _row_to_event(get, row_number: int, day_first: bool, nums: dict[str, NumberReading],
                  notes: Optional[list[str]] = None) -> DowntimeEvent:
    notes = [] if notes is None else notes
    if not get("start"):
        raise ValueError("missing stop start")
    start = parse_datetime(get("start"), day_first=day_first, what="stop start")
    if get("end"):
        end = parse_datetime(get("end"), day_first=day_first, what="stop end")
        if end < start:
            raise ValueError(f"stop end {get('end')!r} is before its start {get('start')!r}")
        if get("duration_minutes"):
            end = _prefer_exact_duration(get, start, end, nums, notes)
    elif get("duration_minutes"):
        minutes = parse_number(get("duration_minutes"), reading=nums["duration_minutes"], what="duration")
        end = start + timedelta(minutes=float(minutes))
    else:
        raise ValueError("missing stop end and duration")
    if end - start > timedelta(days=MAX_EVENT_DAYS):
        raise ValueError(f"stop is longer than {MAX_EVENT_DAYS} days; check the end date")
    machine, line = _refs(get)
    planned, oee_loss = stop_class(get("planned"))
    return DowntimeEvent(start=start, end=end, machine_ref=machine, line_ref=line,
                         reason_code=get("reason_code") or None, reason_text=get("reason_text") or None,
                         planned=planned, oee_loss=oee_loss, source_row=row_number,
                         reason_group=get("reason_group")[:200] or None, product=get("product")[:200] or None)


def _prefer_exact_duration(get, start: datetime, end: datetime, nums: dict[str, NumberReading],
                           notes: list[str]) -> datetime:
    """Both an end time and a duration: start + duration when they agree within the tolerance, else the end time
    with a note naming both values."""
    try:
        minutes = float(parse_number(get("duration_minutes"), reading=nums["duration_minutes"], what="duration"))
    except ValueError as exc:
        notes.append(f"{exc}; kept the end time {get('end')!r}")
        return end
    by_end = (end - start).total_seconds() / 60
    if abs(by_end - minutes) <= DURATION_TOLERANCE_MINUTES:
        return start + timedelta(minutes=minutes)
    notes.append(f"end time {get('end')!r} gives {_fmt(by_end)} min but the duration column says {get('duration_minutes')!r} "
                 f"min (more than {DURATION_TOLERANCE_MINUTES} min apart); kept the end time")
    return end


def _fmt(x: float) -> str:
    return str(int(x)) if x == int(x) else f"{x:.2f}".rstrip("0")


def _guess_percent(cells: list[str], reading: NumberReading) -> bool:
    """A plant-KPI column is in percent when any cell says % or a plain value is above PERCENT_ABOVE."""
    for c in cells:
        if not c:
            continue
        if c.endswith("%"):
            return True
        try:
            if parse_number(c, reading=reading, what="value") > Decimal(str(PERCENT_ABOVE)):
                return True
        except ValueError:
            continue
    return False


def _plant_kpi(get, fld: str, percent: bool, reading: NumberReading, notes: list[str]) -> Optional[float]:
    text = get(fld)
    if not text:
        return None
    name = PLANT_KPIS[fld]
    try:
        value = parse_number(text.rstrip("%"), reading=reading, what=f"plant {name}")
    except ValueError as exc:
        notes.append(f"{exc}; left out")
        return None
    fraction = float(value / 100) if percent or text.endswith("%") else float(value)
    if fraction > PLANT_KPI_MAX:
        notes.append(f"plant {name} {text!r} is above {PLANT_KPI_MAX:.0%}; left out")
        return None
    return round(fraction, 6)


def _ideal_cycle_basis(get, notes: list[str]) -> Optional[str]:
    text = get("ideal_cycle_basis").strip().lower()
    if not text:
        return None
    if text in IDEAL_CYCLE_BASES:
        return text
    notes.append(f"ideal cycle basis {get('ideal_cycle_basis')!r} is not rated or derived; left out")
    return None


def _at(get, fld: str, base: Optional[date], day_first: bool, what: str) -> Optional[datetime]:
    """A start/end cell: a full date-time, or a time of day on the row's date."""
    text = get(fld)
    if not text:
        return None
    t = parse_time(text, what=what)
    if t is None:
        return parse_datetime(text, day_first=day_first, what=what)
    if base is None:
        raise ValueError(f"{what} {text!r} is a time without a date; map the date column")
    return datetime.combine(base, t, tzinfo=timezone.utc)


def _row_to_run(get, row_number: int, day_first: bool, nums: dict[str, NumberReading], notes: Optional[list[str]] = None,
                percent: Optional[dict[str, bool]] = None) -> ProductionRun:
    notes = [] if notes is None else notes
    day = parse_datetime(get("date"), day_first=day_first, what="date").date() if get("date") else None
    start = _at(get, "start", day, day_first, "shift start")
    if start is None:
        if day is None:
            raise ValueError("missing shift date or start")
        start = datetime.combine(day, time(), tzinfo=timezone.utc)
    end = _at(get, "end", start.date(), day_first, "shift end")
    if end is not None and end <= start and parse_time(get("end"), what="shift end") is not None:
        end += timedelta(days=1)  # a night shift ends the next morning
    if end is None:
        if not get("shift_minutes"):
            raise ValueError("no shift length: map the shift start and end, or the shift minutes")
        minutes = parse_number(get("shift_minutes"), reading=nums["shift_minutes"], what="shift minutes")
        end = start + timedelta(minutes=float(minutes))
    if end <= start:
        raise ValueError("shift end is not after its start")
    if end - start > timedelta(hours=MAX_RUN_HOURS):
        raise ValueError("one production row covers more than a week; check the shift end")

    count = lambda f, what: parse_count(get(f), reading=nums[f], what=what)  # noqa: E731
    good = count("good", "good count") if get("good") else None
    scrap = count("scrap", "scrap count") if get("scrap") else None
    total = count("total", "total count") if get("total") else None
    if good is None and total is None:
        raise ValueError("missing good count")
    if good is None:
        good = total - (scrap or 0)  # type: ignore[operator]
        if good < 0:
            raise ValueError(f"scrap {scrap} is more than the total {total}")
    if scrap is None:
        scrap = 0 if total is None else total - good
        if scrap < 0:
            raise ValueError(f"total {total} is less than the good count {good}")
    elif total is not None and total != good + scrap:
        raise ValueError(f"total {total} is not good {good} + scrap {scrap}")

    if get("ideal_cycle_seconds"):
        ideal = float(parse_number(get("ideal_cycle_seconds"), reading=nums["ideal_cycle_seconds"], what="ideal cycle time"))
    elif get("ideal_rate_per_hour"):
        rate = parse_number(get("ideal_rate_per_hour"), reading=nums["ideal_rate_per_hour"], what="rated speed")
        if rate == 0:
            raise ValueError("rated speed is zero")
        ideal = float(Decimal(3600) / rate)
    else:
        raise ValueError("missing ideal cycle time")
    if ideal <= 0:
        raise ValueError("ideal cycle time must be above zero")
    machine, line = _refs(get)
    plant = {f: _plant_kpi(get, f, (percent or {}).get(f, False), nums[f], notes) for f in PLANT_KPIS}
    return ProductionRun(start=start, end=end, shift=get("shift") or None, line_ref=line, machine_ref=machine,
                         good=good, scrap=scrap, ideal_cycle_seconds=round(ideal, 6), source_row=row_number,
                         ideal_cycle_basis=_ideal_cycle_basis(get, notes), **plant)


__all__ = ["MAX_ROWS", "import_mes", "parse_datetime", "parse_number", "preview_mes"]
