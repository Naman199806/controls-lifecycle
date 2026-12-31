"""A CMMS work-order export as it is: no cleanup asked of the plant (brief 118).

Reads any CSV / XLSX work-order history (``read_table``), finds the columns by name (``WORK_ORDER_FIELDS``)
and reads each cell with the tolerant readers in ``normalise``. A row is kept when it has an opened date;
every other problem (unreadable downtime, close before open, no asset) is listed per row and the row is
still used for what it does have. Only rows with no readable date are left out, and they are listed too.

Work type rules (fixed): SAP PM01 -> corrective, PM02 -> preventive, PM03 -> inspection; CM / EM / BRK / breakdown / corrective / emergency / repair / fault -> corrective;
PM / preventive / lube / planned -> preventive; INSP / inspection / check / round -> inspection; anything
else -> other. With no type at all, a row is corrective unless its description says PM, preventive, lube,
inspection or check: a CMMS export of a line's history is mostly breakdowns, and the report lists the rule.

Read-only: nothing is written to a CMMS.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from parser.core.reading import decide_numbers
from parser.core.catalog import normalize_catalog_number

from .columns import WORK_ORDER_FIELDS, header_hits, map_columns
from .normalise import clean_cell, column_unit, numeric_date_order, parse_date, parse_duration
from .table import MessyParseError, Table, read_table

MIN_HEADER_HITS = 3
MAX_TEXT = 500

_CORRECTIVE = {"cm", "em", "brk", "bd", "bkdn", "breakdown", "corrective", "emergency", "repair", "fault",
               "failure", "unplanned", "reactive", "cor", "corr", "urgent"}
_PREVENTIVE = {"pm", "prv", "prev", "preventive", "preventative", "planned", "lube", "lubrication", "pdm",
               "predictive", "scheduled"}
_INSPECTION = {"insp", "inspection", "check", "round", "rounds", "audit"}
#: SAP PM order types, as the existing importer reads them (parser.workorders.formats).
_SAP_TYPES = {"pm01": "corrective", "pm02": "preventive", "pm03": "inspection"}
_WORD = re.compile(r"[a-z]+")


@dataclass(frozen=True)
class MessyWorkOrder:
    source_row: int
    external_id: str                   # the CMMS number, or "row <n>" when the export has none
    asset: Optional[str]               # machine name as typed in the CMMS ("Rbt 4", "ROBOT-04")
    opened_at: datetime
    closed_at: Optional[datetime]
    description: Optional[str]
    failure_code: Optional[str]
    downtime_minutes: Optional[int]
    type: str                          # corrective | preventive | inspection | other
    part_refs: tuple[str, ...] = ()    # normalised catalog numbers from the part column

    @property
    def is_failure(self) -> bool:
        return self.type == "corrective" or (bool(self.failure_code) and self.type not in ("preventive",
                                                                                           "inspection"))


@dataclass(frozen=True)
class RowIssue:
    source_row: int
    field: str
    problem: str
    kept: bool                         # the row is still used (without that one value)


@dataclass
class MessyWorkOrders:
    filename: str
    file_type: str
    sheet: Optional[str]
    header_row: int
    columns: dict[str, str]                                  # field -> header used
    missing_fields: list[str]                                # fields the export has no column for
    orders: list[MessyWorkOrder] = field(default_factory=list)
    issues: list[RowIssue] = field(default_factory=list)
    junk_rows: list[int] = field(default_factory=list)
    duplicate_rows: list[int] = field(default_factory=list)
    merged_cells: int = 0
    date_order: str = "month_first"
    date_rules: dict[str, int] = field(default_factory=dict)        # how dates were read -> count
    downtime_unit: Optional[str] = None                              # the downtime column's unit
    downtime_rules: dict[str, int] = field(default_factory=dict)    # how downtimes were read -> count
    type_rule_rows: int = 0                                          # rows typed by the no-type rule

    @property
    def rows_read(self) -> int:
        return len(self.orders) + sum(1 for i in self.issues if not i.kept)

    def summary(self) -> dict[str, Any]:
        return {"filename": self.filename, "file_type": self.file_type, "sheet": self.sheet,
                "header_row": self.header_row, "columns": dict(self.columns), "missing_fields": list(self.missing_fields),
                "rows_read": self.rows_read, "rows_used": len(self.orders),
                "rows_left_out": sum(1 for i in self.issues if not i.kept), "junk_rows": len(self.junk_rows),
                "duplicate_rows": len(self.duplicate_rows), "merged_cells": self.merged_cells,
                "date_order": self.date_order, "date_rules": dict(self.date_rules),
                "downtime_unit": self.downtime_unit, "downtime_rules": dict(self.downtime_rules),
                "type_rule_rows": self.type_rule_rows}


def _text(v: Any) -> Optional[str]:
    t = clean_cell(v)
    return t[:MAX_TEXT] if t else None


def work_type(raw: Optional[str], description: Optional[str]) -> tuple[str, bool]:
    """(type, by_no_type_rule)."""
    sap = _SAP_TYPES.get(re.sub(r"[^a-z0-9]", "", (raw or "").lower()))
    if sap:
        return sap, False
    words = set(_WORD.findall((raw or "").lower()))
    if words & _CORRECTIVE:
        return "corrective", False
    if words & _PREVENTIVE:
        return "preventive", False
    if words & _INSPECTION:
        return "inspection", False
    if raw and raw.strip():
        return "other", False
    d = set(_WORD.findall((description or "").lower()))
    if d & {"pm", "preventive", "preventative", "lube", "lubrication"}:
        return "preventive", True
    if d & {"inspection", "inspect", "check", "rounds"}:
        return "inspection", True
    return "corrective", True


def _parts(v: Any) -> tuple[str, ...]:
    out = []
    for piece in re.split(r"[;,\n]+", clean_cell(v)):
        if piece.strip():
            base, _series = normalize_catalog_number(piece.strip())
            if base and base not in out:
                out.append(base)
    return tuple(out)


def _from_table(t: Table, filename: str) -> MessyWorkOrders:
    cols = map_columns(t.headers, WORK_ORDER_FIELDS)
    out = MessyWorkOrders(filename=filename, file_type=t.file_type, sheet=t.sheet, header_row=t.header_row,
                          columns=cols, missing_fields=[f for f in WORK_ORDER_FIELDS if f not in cols],
                          junk_rows=list(t.junk_rows), duplicate_rows=list(t.duplicate_rows),
                          merged_cells=t.merged_cells)
    if "opened_at" not in cols:
        raise MessyParseError("the export has no date column we recognise (for example 'Report date', 'Opened', "
                              "'Created')", details={"headers": t.headers[:50]})
    date_cells = [r.cells.get(cols[k]) for r in t.rows for k in ("opened_at", "closed_at") if k in cols]
    out.date_order = numeric_date_order(v for v in date_cells if isinstance(v, str))
    if "downtime" in cols:
        out.downtime_unit = column_unit(cols["downtime"])
    dates, durs = Counter(), Counter()
    mark = None
    if "downtime" in cols:
        cells = [clean_cell(r.cells.get(cols["downtime"])) for r in t.rows]
        reading = decide_numbers(cells)
        mark = None if reading.source == "mixed" else reading.decimal
    for r in t.rows:
        c = r.cells
        opened = parse_date(c.get(cols["opened_at"]), order=out.date_order)
        if opened.value is None:
            out.issues.append(RowIssue(r.source_row, "opened_at", opened.problem or "no opened date", kept=False))
            continue
        dates[opened.rule] += 1
        closed_at = None
        if "closed_at" in cols:
            closed = parse_date(c.get(cols["closed_at"]), order=out.date_order)
            if closed.value is not None and closed.value < opened.value:
                out.issues.append(RowIssue(r.source_row, "closed_at", "closed before it was opened; close ignored",
                                           kept=True))
            elif closed.value is not None:
                closed_at = closed.value
                dates[closed.rule] += 1
            elif closed.rule == "unreadable":
                out.issues.append(RowIssue(r.source_row, "closed_at", closed.problem or "unreadable", kept=True))
        minutes = None
        if "downtime" in cols:
            d = parse_duration(c.get(cols["downtime"]), unit=out.downtime_unit or "hours", decimal=mark)
            if d.minutes is not None:
                minutes = d.minutes
                durs[d.rule] += 1
            elif d.rule != "empty":
                out.issues.append(RowIssue(r.source_row, "downtime", d.problem or "unreadable", kept=True))
        desc = _text(c.get(cols["description"])) if "description" in cols else None
        typ, by_rule = work_type(_text(c.get(cols["type"])) if "type" in cols else None, desc)
        out.type_rule_rows += by_rule
        asset = _text(c.get(cols["asset"])) if "asset" in cols else None
        if asset is None:
            out.issues.append(RowIssue(r.source_row, "asset", "no machine named", kept=True))
        ext = _text(c.get(cols["external_id"])) if "external_id" in cols else None
        code = _text(c.get(cols["failure_code"])) if "failure_code" in cols else None
        out.orders.append(MessyWorkOrder(
            source_row=r.source_row, external_id=ext or f"row {r.source_row}", asset=asset, opened_at=opened.value,
            closed_at=closed_at, description=desc, failure_code=code.upper() if code else None,
            downtime_minutes=minutes, type=typ, part_refs=_parts(c.get(cols["part"])) if "part" in cols else ()))
    out.date_rules, out.downtime_rules = dict(sorted(dates.items())), dict(sorted(durs.items()))
    return out


def read_messy_work_orders(data: bytes, filename: str = "work-orders") -> MessyWorkOrders:
    """Read a CMMS work-order export (CSV or XLSX) without asking anyone to clean it first."""
    t = read_table(data, filename, hits=header_hits(WORK_ORDER_FIELDS), min_hits=MIN_HEADER_HITS)
    return _from_table(t, filename)


__all__ = ["MessyWorkOrder", "MessyWorkOrders", "RowIssue", "read_messy_work_orders", "work_type"]
