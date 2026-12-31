"""Read a CMMS work-order CSV export (Maximo, SAP PM, Fiix, or generic with a column mapping).

Read-only: we import exports, we never write to a CMMS. Every non-blank data row ends up either
as a `WorkOrder` or as a `RejectedRow` with its row number and reason; nothing is dropped.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional

from parser.core.catalog import normalize_catalog_number
from parser.core.reading import (
    COMMA, DAY_FIRST, MONTH_FIRST, POINT, NumberReading, date_note, decide_dates, decide_numbers, file_hint, number_note,
    read_numeric_date,
)
from .formats import GENERIC_FIELDS, PROFILES, REQUIRED_FIELDS, Profile, detect_format, fits, header_key, normalise_type
from .model import RejectedRow, WorkOrder, WorkOrderLimitError, WorkOrderParseError, WorkOrderResult

MAX_ROWS = 50_000


def _read_text(source: str | Path | bytes) -> str:
    if isinstance(source, bytes):
        data = source
    elif isinstance(source, Path) or (isinstance(source, str) and source and "\n" not in source
                                      and "\r" not in source and len(source) < 1024 and Path(source).is_file()):
        try:
            data = Path(source).read_bytes()
        except OSError as exc:
            raise WorkOrderParseError(f"cannot read {source}: {exc}") from exc
    elif isinstance(source, str):
        return source.lstrip("﻿")
    else:
        raise WorkOrderParseError("source must be a path, CSV text or bytes")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # typical Excel "CSV" export


# ---- cell parsers (raise ValueError with a plain-words reason) ------------------------------

_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?)?(Z|[+-]\d{2}:?\d{2})?$")


def parse_datetime(text: str, *, day_first: bool, what: str) -> datetime:
    """ISO 8601 or a/b/year (also dotted, read by `day_first`), with optional time.
    A time without an offset is taken as UTC. Always returns an aware UTC datetime."""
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
        hint = f"; set day_first for day/month/year files" if not day_first and _day_first_reads(t) else ""
        raise ValueError(f"{what} is not a date: {t!r}{hint}") from None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _day_first_reads(t: str) -> bool:
    try:
        return read_numeric_date(t, DAY_FIRST) is not None
    except ValueError:
        return False


def parse_number(text: str, *, what: str, decimal_comma: bool = False,
                 reading: Optional[NumberReading] = None) -> Decimal:
    """A non-negative number, read the way its column is (`reading`)."""
    reading = reading or NumberReading(COMMA if decimal_comma else POINT)
    value = reading.read(text.strip(), what=what)
    if value < 0:
        raise ValueError(f"{what} is negative: {text!r}")
    return value


# ---- columns ------------------------------------------------------------------------------

def _resolve_columns(profile: Profile, headers: list[str], column_map: Optional[dict[str, str]]) -> dict[str, str]:
    by_key: dict[str, str] = {}
    for h in headers:
        if h and header_key(h) not in by_key:
            by_key[header_key(h)] = h
    chosen: dict[str, str] = {}
    for fld, keys in profile.columns.items():
        for k in keys:
            if k in by_key and by_key[k] not in chosen.values():
                chosen[fld] = by_key[k]
                break
    for fld, header in (column_map or {}).items():
        if fld not in GENERIC_FIELDS:
            raise WorkOrderParseError(f"unknown field in column mapping: {fld!r}",
                                      details={"allowed": list(GENERIC_FIELDS)})
        if not header:
            chosen.pop(fld, None)
            continue
        match = header if header in headers else by_key.get(header_key(header))
        if match is None:
            raise WorkOrderParseError(f"column mapping header {header!r} not found in file",
                                      details={"headers": headers})
        if fld in ("downtime_minutes", "downtime_hours"):
            chosen.pop("downtime", None)
        chosen[fld] = match
    missing = [f for f in REQUIRED_FIELDS if f not in chosen]
    if missing:
        raise WorkOrderParseError(
            f"no column for {', '.join(missing)}; set it in the column mapping",
            details={"headers": headers, "missing": missing})
    if "asset_ref" not in chosen and "part_ref" not in chosen:
        raise WorkOrderParseError("map at least one of asset_ref or part_ref so orders can be matched",
                                  details={"headers": headers, "missing": ["asset_ref", "part_ref"]})
    return chosen


def _reader(text: str):
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;	|")
    except csv.Error:
        dialect = csv.excel
    return csv.reader(io.StringIO(text, newline=""), dialect)


def preview_csv(source: str | Path | bytes, n: int = 20) -> tuple[list[str], list[dict[str, str | int]]]:
    """Headers and the first `n` non-blank data rows as read (no mapping needed), for a preview."""
    text = _read_text(source)
    if not text.strip():
        raise WorkOrderParseError("file is empty")
    reader = _reader(text)
    try:
        headers = [h.strip() for h in next(reader)]
    except (StopIteration, csv.Error) as exc:
        raise WorkOrderParseError("no header row") from exc
    out: list[dict[str, str | int]] = []
    for row_number, row in enumerate(reader, start=2):
        if len(out) >= n:
            break
        if any(c.strip() for c in row):
            out.append({"row_number": row_number,
                        **{h: (row[i] if i < len(row) else "") for i, h in enumerate(headers) if h}})
    return headers, out


def import_work_orders_csv(
    source: str | Path | bytes,
    *,
    format: Optional[str] = None,  # noqa: A002  (matches the API field)
    column_map: Optional[dict[str, str]] = None,
    day_first: Optional[bool] = None,
    decimal: Optional[str] = None,
    max_rows: int = MAX_ROWS,
) -> WorkOrderResult:
    """Parse a work-order CSV. The format is detected from the headers unless given.

    `day_first` and `decimal` are what a person chose; without them each column is read as a whole
    (`parser.core.reading`), with the format's convention as the default.

    `column_map` maps fields (see GENERIC_FIELDS) to header names; required for `generic` and
    overrides a detected profile's choice otherwise. `day_first` reads a/b/yyyy dates as
    day/month/year (default: the profile's convention, month first for generic).
    """
    text = _read_text(source)
    if not text.strip():
        raise WorkOrderParseError("file is empty")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text, newline=""), dialect)
    try:
        headers = [h.strip() for h in next(reader)]
    except (StopIteration, csv.Error) as exc:
        raise WorkOrderParseError("no header row") from exc

    if format is not None:
        if format not in PROFILES:
            raise WorkOrderParseError(f"unknown format {format!r}", details={"allowed": sorted(PROFILES)})
        if format != "generic" and not fits(format, headers):
            raise WorkOrderParseError(f"headers do not look like a {format} export",
                                      details={"headers": headers, "format": format})
        fmt = format
    else:
        fmt = detect_format(headers) or "generic"
    profile = PROFILES[fmt]
    if fmt == "generic" and not column_map:
        raise WorkOrderParseError(
            "could not detect the CMMS format from the headers; supply a column mapping",
            details={"headers": headers})
    cols = _resolve_columns(profile, headers, column_map)
    index = {fld: headers.index(h) for fld, h in cols.items()}
    result = WorkOrderResult(format=fmt, headers=headers, column_map=cols)
    body = list(reader)

    def column(fld: str) -> list[str]:
        i = index.get(fld)
        return [r[i] for r in body if i is not None and i < len(r)]

    dates = decide_dates(column("opened_at") + column("closed_at"),
                         choice=None if day_first is None else DAY_FIRST if day_first else MONTH_FIRST,
                         default=DAY_FIRST if profile.day_first else MONTH_FIRST)
    timed = [f for f in ("downtime_minutes", "downtime_hours", "downtime") if f in index]
    hint = file_hint(column(f) for f in timed) or (
        COMMA if profile.decimal_comma or getattr(dialect, "delimiter", ",") == ";" else None)
    numbers = {f: decide_numbers(column(f), choice=decimal, hint=hint) for f in timed}
    if note := date_note(cols["opened_at"], dates):
        result.readings.append(note)
    result.readings += [n for f, r in numbers.items() if (n := number_note(cols[f], r))]
    dayfirst = dates.order == DAY_FIRST
    first_seen: dict[str, int] = {}
    for row_number, row in enumerate(body, start=2):
        if not any(c.strip() for c in row):
            continue
        if len(result.raw_rows) >= max_rows:
            raise WorkOrderLimitError(f"file has more than {max_rows} work orders; split the export",
                                      details={"max_rows": max_rows})
        raw = {h: (row[i] if i < len(row) else "") for i, h in enumerate(headers) if h}
        result.raw_rows.append((row_number, raw))

        def cell(fld: str) -> str:
            i = index.get(fld)
            return row[i].strip() if i is not None and i < len(row) else ""

        try:
            order = _row_to_order(cell, row_number, profile, dayfirst, numbers)
            if order.external_id in first_seen:
                raise ValueError(f"duplicate work order id {order.external_id!r} "
                                 f"(first seen on row {first_seen[order.external_id]})")
            first_seen[order.external_id] = row_number
            result.orders.append(order)
        except ValueError as exc:
            result.rejected.append(RejectedRow(row_number, str(exc), raw))
    return result


def _row_to_order(cell, row_number: int, profile: Profile, day_first: bool,
                  numbers: dict[str, NumberReading]) -> WorkOrder:
    ext = cell("external_id")
    if not ext:
        raise ValueError("missing work order id")
    if not cell("opened_at"):
        raise ValueError("missing open date")
    opened = parse_datetime(cell("opened_at"), day_first=day_first, what="open date")
    closed = (parse_datetime(cell("closed_at"), day_first=day_first, what="close date")
              if cell("closed_at") else None)
    if closed is not None and closed < opened:
        raise ValueError(f"close date {cell('closed_at')!r} is before open date {cell('opened_at')!r}")

    downtime: Optional[int] = None
    for fld, per_unit in (("downtime_minutes", 1), ("downtime_hours", 60),
                          ("downtime", 60 if profile.downtime_unit == "hours" else 1)):
        if cell(fld):
            value = parse_number(cell(fld), reading=numbers[fld], what="downtime")
            downtime = int((value * per_unit).to_integral_value())
            break

    asset = cell("asset_ref") or None
    raw_part = cell("part_ref") or None
    if asset is None and raw_part is None:
        raise ValueError("no asset or part reference to match on")
    base, series = normalize_catalog_number(raw_part) if raw_part else (None, None)
    return WorkOrder(
        external_id=ext, opened_at=opened, closed_at=closed, asset_ref=asset,
        part_ref=base or None, part_series=series, raw_part_ref=raw_part,
        description=cell("description") or None, failure_code=cell("failure_code") or None,
        downtime_minutes=downtime, type=normalise_type(cell("type")),  # type: ignore[arg-type]
        source_row=row_number,
    )


__all__ = ["MAX_ROWS", "import_work_orders_csv", "preview_csv", "parse_datetime", "parse_number"]
