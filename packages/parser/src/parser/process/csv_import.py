"""Read historian / MES / PLC-log CSV exports of process parameters, and small spec-limit CSVs.

Two layouts:
  * wide: one timestamp column plus one column per parameter (unit in the header, "Temp [degC]")
  * long: one row per reading with tag, value, time and optionally unit columns

Read-only: we import exports, we never write to a historian, MES or PLC. Every bad cell ends up in
`rejected` with its row number and column; nothing is dropped silently. Blank cells are no data.
"""
from __future__ import annotations

import csv
import io
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from parser.core.reading import (
    COMMA, DAY_FIRST, MONTH_FIRST, POINT, NumberReading, date_note, decide_dates, decide_numbers, file_hint, number_note,
    read_numeric_date,
)

from .model import (
    Layout, ParameterSeries, ProcessImport, ProcessLimitError, ProcessParseError, RejectedCell, RejectedRow,
    Sample, SpecImport, SpecLimit, check_limits,
)

MAX_ROWS = 200_000                    # data rows per import
MAX_PARAMETERS = 200                  # distinct parameters per import
MAX_SAMPLES_PER_PARAMETER = 100_000   # samples of one parameter per import
MAX_SPEC_ROWS = 1_000

_TS_KEYS = ("timestamp", "time", "ts", "tstamp", "datetime", "date", "datetimeutc", "timeutc", "timestamputc",
            "sampletime", "eventtime", "localtime", "time_stamp")
_TAG_KEYS = ("tagname", "tag", "tagpath", "parameter", "name", "signal", "point", "pointname", "variable", "item")
_VALUE_KEYS = ("value", "val", "reading", "pv", "measurement")
_UNIT_KEYS = ("unit", "units", "uom", "engunits", "engineeringunits")


def header_key(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.lower())


_UNIT_RE = re.compile(r"^(?P<name>.*?)\s*[\[(]\s*(?P<unit>[^\[\]()]{1,24}?)\s*[\])]\s*$")


def split_unit(header: str) -> tuple[str, Optional[str]]:
    """"Barrel temp [degC]" -> ("Barrel temp", "degC"); a header without a trailing unit keeps None."""
    h = header.strip()
    m = _UNIT_RE.match(h)
    if m and m.group("name").strip():
        return m.group("name").strip(), m.group("unit").strip()
    return h, None


def read_text(source: str | Path | bytes) -> str:
    if isinstance(source, bytes):
        data = source
    elif isinstance(source, Path) or (isinstance(source, str) and source and "\n" not in source
                                      and "\r" not in source and len(source) < 1024 and Path(source).is_file()):
        try:
            data = Path(source).read_bytes()
        except OSError as exc:
            raise ProcessParseError(f"cannot read {source}: {exc}") from exc
    elif isinstance(source, str):
        return source.lstrip("﻿")
    else:
        raise ProcessParseError("source must be a path, CSV text or bytes")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _reader(text: str) -> tuple[csv.reader, str]:
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        delim = dialect.delimiter
    except csv.Error:
        dialect, delim = csv.excel, ","
    return csv.reader(io.StringIO(text, newline=""), dialect), delim


# ---- cells -----------------------------------------------------------------------------------

_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?)?\s*(Z|[+-]\d{2}:?\d{2})?$")
_EPOCH = re.compile(r"^\d{9,13}(\.\d+)?$")


def parse_timestamp(text: str, *, day_first: bool = False) -> datetime:
    """ISO 8601, dd.mm.yyyy, a/b/yyyy (month first unless day_first) or Unix epoch seconds /
    milliseconds. A time without an offset is taken as UTC. Raises ValueError in plain words."""
    t = text.strip()
    try:
        if _EPOCH.match(t):
            secs = float(t) / (1000.0 if len(t.split(".")[0]) == 13 else 1.0)
            return datetime.fromtimestamp(secs, tz=timezone.utc)
        if _ISO.match(t):
            dt = datetime.fromisoformat(t.replace(" Z", "Z").replace("Z", "+00:00"))
        else:
            got = read_numeric_date(t, DAY_FIRST if day_first else MONTH_FIRST)
            if got is None:
                raise ValueError
            dt = got
    except (ValueError, OverflowError, OSError):
        raise ValueError(f"time is not a date: {t!r}") from None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_value(text: str, *, what: str, decimal_comma: bool = False,
                reading: Optional[NumberReading] = None) -> float:
    reading = reading or NumberReading(COMMA if decimal_comma else POINT)
    v = float(reading.read(text.strip(), what=what))
    if not math.isfinite(v):
        raise ValueError(f"{what} is not a number: {text.strip()!r}")
    return v


def _find(headers: list[str], keys: tuple[str, ...], explicit: Optional[str], what: str) -> Optional[int]:
    if explicit:
        for i, h in enumerate(headers):
            if h == explicit or header_key(h) == header_key(explicit):
                return i
        raise ProcessParseError(f"{what} column {explicit!r} not found in file", details={"headers": headers})
    by_key = {header_key(h): i for i, h in reversed(list(enumerate(headers))) if h}
    for k in keys:
        if k in by_key:
            return by_key[k]
    return None


# ---- import ----------------------------------------------------------------------------------

def import_process_csv(
    source: str | Path | bytes,
    *,
    layout: Optional[str] = None,
    timestamp_column: Optional[str] = None,
    tag_column: Optional[str] = None,
    value_column: Optional[str] = None,
    unit_column: Optional[str] = None,
    day_first: Optional[bool] = None,
    decimal: Optional[str] = None,
    max_rows: int = MAX_ROWS,
    max_parameters: int = MAX_PARAMETERS,
    max_samples_per_parameter: int = MAX_SAMPLES_PER_PARAMETER,
) -> ProcessImport:
    """Parse a process-data export. The layout is detected from the headers unless given:
    a tag column plus a value column means long, otherwise wide. Samples come back sorted by time."""
    text = read_text(source)
    if not text.strip():
        raise ProcessParseError("file is empty")
    reader, delim = _reader(text)
    try:
        headers = [h.strip() for h in next(reader)]
    except (StopIteration, csv.Error) as exc:
        raise ProcessParseError("no header row") from exc

    if layout not in (None, "wide", "long"):
        raise ProcessParseError(f"unknown layout {layout!r}", details={"allowed": ["wide", "long"]})
    ts_i = _find(headers, _TS_KEYS, timestamp_column, "timestamp")
    if ts_i is None:
        raise ProcessParseError("no timestamp column found; name it in timestamp_column",
                                details={"headers": headers})
    tag_i = _find(headers, _TAG_KEYS, tag_column, "tag")
    val_i = _find(headers, _VALUE_KEYS, value_column, "value")
    chosen: Layout = layout or ("long" if tag_i is not None and val_i is not None else "wide")  # type: ignore[assignment]

    result = ProcessImport(layout=chosen, headers=headers, timestamp_column=headers[ts_i])
    if chosen == "long":
        if tag_i is None or val_i is None:
            raise ProcessParseError("long layout needs a tag column and a value column",
                                    details={"headers": headers})
        unit_i = _find(headers, _UNIT_KEYS, unit_column, "unit")
        rows = list(reader)
        day_first = _order(result, rows, ts_i, day_first)
        reading = _numbers(result, rows, {headers[val_i]: val_i}, delim, decimal)[val_i]
        _read_long(rows, result, ts_i, tag_i, val_i, unit_i, day_first, reading,
                   max_rows, max_parameters, max_samples_per_parameter)
    else:
        cols = [i for i, h in enumerate(headers) if h and i != ts_i]
        if not cols:
            raise ProcessParseError("no parameter columns next to the timestamp", details={"headers": headers})
        if len(cols) > max_parameters:
            raise ProcessLimitError(f"file has more than {max_parameters} parameters; split the export",
                                    details={"max_parameters": max_parameters})
        rows = list(reader)
        day_first = _order(result, rows, ts_i, day_first)
        readings = _numbers(result, rows, {headers[i]: i for i in cols}, delim, decimal)
        _read_wide(rows, result, ts_i, cols, day_first, readings, max_rows, max_samples_per_parameter)

    if not result.parameters:
        raise ProcessParseError("no parameters found in file", details={"headers": headers})
    for p in result.parameters.values():
        p.samples.sort(key=lambda s: s.ts)
    return result


def _column(rows: list[list[str]], i: int) -> list[str]:
    return [r[i] for r in rows if i < len(r)]


def _order(result: ProcessImport, rows: list[list[str]], ts_i: int, day_first: Optional[bool]) -> bool:
    reading = decide_dates(_column(rows, ts_i),
                           choice=None if day_first is None else DAY_FIRST if day_first else MONTH_FIRST)
    if note := date_note(result.timestamp_column, reading):
        result.readings.append(note)
    return reading.order == DAY_FIRST


def _numbers(result: ProcessImport, rows: list[list[str]], cols: dict[str, int], delim: str,
             choice: Optional[str]) -> dict[int, NumberReading]:
    values = {i: _column(rows, i) for i in cols.values()}
    hint = file_hint(values.values()) or (COMMA if delim != "," else None)
    out = {i: decide_numbers(v, choice=choice, hint=hint) for i, v in values.items()}
    result.readings += [n for name, i in cols.items() if (n := number_note(name, out[i]))]
    return out


def _check_rows(result: ProcessImport, max_rows: int) -> None:
    if result.total_rows > max_rows:
        raise ProcessLimitError(f"file has more than {max_rows} data rows; split the export",
                                details={"max_rows": max_rows})


def _add(series: ParameterSeries, sample: Sample, cap: int) -> None:
    if len(series.samples) >= cap:
        raise ProcessLimitError(
            f"parameter {series.name!r} has more than {cap} samples in one file; split the export",
            details={"max_samples_per_parameter": cap, "parameter": series.name})
    series.samples.append(sample)


def _read_wide(rows, result: ProcessImport, ts_i: int, cols: list[int], day_first: bool,
               readings: dict[int, NumberReading], max_rows: int, cap: int) -> None:
    headers = result.headers
    series: dict[int, ParameterSeries] = {}
    for i in cols:
        name, unit = split_unit(headers[i])
        if name in result.parameters:
            raise ProcessParseError(f"parameter {name!r} appears in two columns", details={"headers": headers})
        series[i] = result.parameters[name] = ParameterSeries(name=name, unit=unit, column=headers[i])
    for row_number, row in enumerate(rows, start=2):
        if not any(c.strip() for c in row):
            continue
        result.total_rows += 1
        _check_rows(result, max_rows)
        raw_ts = row[ts_i] if ts_i < len(row) else ""
        try:
            ts = parse_timestamp(raw_ts, day_first=day_first)
        except ValueError as exc:
            result.rejected.append(RejectedCell(row_number, headers[ts_i], str(exc)))
            continue
        for i, s in series.items():
            cell = row[i].strip() if i < len(row) else ""
            if not cell:
                continue
            try:
                _add(s, Sample(ts, parse_value(cell, reading=readings[i], what=s.name), row_number), cap)
            except ValueError as exc:
                if isinstance(exc, ProcessLimitError):
                    raise
                result.rejected.append(RejectedCell(row_number, headers[i], str(exc)))


def _read_long(rows, result: ProcessImport, ts_i: int, tag_i: int, val_i: int, unit_i: Optional[int],
               day_first: bool, reading: NumberReading, max_rows: int, max_parameters: int, cap: int) -> None:
    headers = result.headers

    def cell(row: list[str], i: Optional[int]) -> str:
        return row[i].strip() if i is not None and i < len(row) else ""

    for row_number, row in enumerate(rows, start=2):
        if not any(c.strip() for c in row):
            continue
        result.total_rows += 1
        _check_rows(result, max_rows)
        tag = cell(row, tag_i)
        if not tag:
            result.rejected.append(RejectedCell(row_number, headers[tag_i], "missing tag name"))
            continue
        name, unit = split_unit(tag)
        unit = cell(row, unit_i) or unit
        value_text = cell(row, val_i)
        if not value_text:
            result.rejected.append(RejectedCell(row_number, headers[val_i], f"{name} has no value"))
            continue
        try:
            ts = parse_timestamp(cell(row, ts_i), day_first=day_first)
        except ValueError as exc:
            result.rejected.append(RejectedCell(row_number, headers[ts_i], str(exc)))
            continue
        try:
            value = parse_value(value_text, reading=reading, what=name)
        except ValueError as exc:
            result.rejected.append(RejectedCell(row_number, headers[val_i], str(exc)))
            continue
        s = result.parameters.get(name)
        if s is None:
            if len(result.parameters) >= max_parameters:
                raise ProcessLimitError(f"file has more than {max_parameters} parameters; split the export",
                                        details={"max_parameters": max_parameters})
            s = result.parameters[name] = ParameterSeries(name=name, unit=unit, column=tag)
        elif unit and s.unit and unit != s.unit:
            result.rejected.append(RejectedCell(
                row_number, headers[unit_i] if unit_i is not None else headers[tag_i],
                f"{name} unit {unit!r} differs from {s.unit!r} earlier in the file"))
            continue
        elif unit and not s.unit:
            s.unit = unit
        _add(s, Sample(ts, value, row_number), cap)


# ---- spec limits -----------------------------------------------------------------------------

_SPEC_COLS = {
    "parameter": ("parameter", "tag", "tagname", "name", "signal", "variable"),
    "unit": _UNIT_KEYS,
    "target": ("target", "nominal", "setpoint", "sp"),
    "lsl": ("lsl", "lowerspec", "lowerspeclimit", "low", "min", "lowerlimit"),
    "usl": ("usl", "upperspec", "upperspeclimit", "high", "max", "upperlimit"),
}


def import_spec_csv(source: str | Path | bytes, *, max_rows: int = MAX_SPEC_ROWS) -> SpecImport:
    """Spec limits per parameter: parameter, unit, target, LSL, USL (aliases accepted)."""
    text = read_text(source)
    if not text.strip():
        raise ProcessParseError("file is empty")
    reader, delim = _reader(text)
    try:
        headers = [h.strip() for h in next(reader)]
    except (StopIteration, csv.Error) as exc:
        raise ProcessParseError("no header row") from exc
    idx = {f: _find(headers, keys, None, f) for f, keys in _SPEC_COLS.items()}
    if idx["parameter"] is None:
        raise ProcessParseError("no parameter column in the spec file", details={"headers": headers})
    if idx["lsl"] is None and idx["usl"] is None:
        raise ProcessParseError("no LSL or USL column in the spec file", details={"headers": headers})
    body = list(reader)
    columns = {f: _column(body, idx[f]) for f in ("target", "lsl", "usl") if idx[f] is not None}
    hint = file_hint(columns.values()) or (COMMA if delim != "," else None)
    readings = {f: decide_numbers(v, hint=hint) for f, v in columns.items()}
    out = SpecImport()
    seen: set[str] = set()
    n = 0
    for row_number, row in enumerate(body, start=2):
        if not any(c.strip() for c in row):
            continue
        n += 1
        if n > max_rows:
            raise ProcessLimitError(f"spec file has more than {max_rows} rows", details={"max_rows": max_rows})

        def cell(f: str) -> str:
            i = idx[f]
            return row[i].strip() if i is not None and i < len(row) else ""

        def num(f: str) -> Optional[float]:
            return parse_value(cell(f), reading=readings[f], what=f.upper()) if cell(f) else None

        try:
            name, unit_in_name = split_unit(cell("parameter"))
            if not name:
                raise ValueError("missing parameter name")
            if name in seen:
                raise ValueError(f"parameter {name!r} is listed twice")
            lsl, usl, target = num("lsl"), num("usl"), num("target")
            check_limits(lsl, usl, target)
            seen.add(name)
            out.specs.append(SpecLimit(parameter=name, unit=cell("unit") or unit_in_name, target=target,
                                       lsl=lsl, usl=usl, source_row=row_number))
        except ValueError as exc:
            out.rejected.append(RejectedRow(row_number, str(exc)))
    return out


__all__ = [
    "MAX_PARAMETERS", "MAX_ROWS", "MAX_SAMPLES_PER_PARAMETER", "MAX_SPEC_ROWS", "import_process_csv",
    "import_spec_csv", "parse_timestamp", "parse_value", "split_unit",
]
