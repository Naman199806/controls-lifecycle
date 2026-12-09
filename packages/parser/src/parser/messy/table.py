"""Read a sheet as the plant exported it: CSV or XLSX with junk rows, merged cells and duplicates (brief 118).

* Encoding: UTF-8 (with or without BOM), else Windows-1252 (what Excel "Save as CSV" writes).
* Delimiter: sniffed among ``,`` ``;`` tab and ``|`` from the most consistent column count.
* XLSX: openpyxl (optional ``parser[xlsx]``), which reads the workbook XML with defusedxml; we refuse to
  read XLSX without it. Merged cells are filled with the merged value (a machine name merged down five
  rows belongs to all five). Only the first sheet that has a header row is read.
* Header row: the first row in the top ``HEADER_SCAN`` rows that names at least ``min_hits`` of the
  expected columns. Rows above it (report titles, "Exported by", blank lines) are skipped and counted.
* Junk rows below the header: blank rows, rows with a single filled cell ("Total: 23", "End of report")
  and rows that repeat the header (page breaks in printed exports) are skipped and counted.
* Duplicates: a row identical to an earlier one is dropped and its row number kept.

Every kept row carries its ``source_row``: the 1-based row in the file (or sheet) so a report can cite it.
Nothing is ever written back to the file.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence

from parser.workorders.model import WorkOrderParseError

from .normalise import clean_cell

MAX_BYTES = 20 * 1024 * 1024
MAX_ROWS = 50_000
MAX_COLS = 200
HEADER_SCAN = 30
_DELIMS = (",", ";", "\t", "|")


class MessyParseError(WorkOrderParseError):
    """A file we cannot read at all (same documented code as the work-order importer: PARSER_WORKORDERS_INVALID).
    The spares reader re-raises these as ``MessySparesParseError`` (PARSER_STOREROOM_INVALID)."""


class MessyLimitError(MessyParseError):
    """Over the size or row limit (same code; ``details.limit`` / ``details.limit_bytes`` say which). The API
    answers 413."""


@dataclass(frozen=True)
class Row:
    source_row: int                     # 1-based row in the file / sheet
    cells: dict[str, Any]               # header -> raw value (text from CSV; typed values from XLSX)


@dataclass
class Table:
    file_type: str                      # csv | xlsx
    sheet: Optional[str]
    header_row: int                     # 1-based
    headers: list[str]
    rows: list[Row] = field(default_factory=list)
    junk_rows: list[int] = field(default_factory=list)       # skipped: titles, totals, blank, repeated headers
    duplicate_rows: list[int] = field(default_factory=list)  # dropped: same cells as an earlier row
    merged_cells: int = 0                                     # XLSX cells filled from a merged range
    delimiter: Optional[str] = None
    encoding: Optional[str] = None


def _decode(data: bytes) -> tuple[str, str]:
    try:
        return data.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace"), "cp1252"


def _sniff(text: str) -> str:
    lines = [ln for ln in text.splitlines()[:60] if ln.strip()]
    best, score = ",", -1.0
    for d in _DELIMS:
        counts = [len(next(csv.reader([ln], delimiter=d))) for ln in lines]
        wide = [c for c in counts if c > 1]
        if not wide:
            continue
        top = max(set(wide), key=lambda c: (wide.count(c), c))
        s = wide.count(top) * top
        if s > score:
            best, score = d, s
    return best


def _csv_grid(data: bytes) -> tuple[list[list[Any]], str, str]:
    text, enc = _decode(data)
    delim = _sniff(text)
    grid = []
    for i, r in enumerate(csv.reader(io.StringIO(text, newline=""), delimiter=delim)):
        if i > MAX_ROWS + HEADER_SCAN:
            raise MessyLimitError(f"more than {MAX_ROWS} rows; split the export", details={"limit": MAX_ROWS})
        grid.append(r[:MAX_COLS])
    return grid, delim, enc


def _xlsx_grids(data: bytes) -> list[tuple[str, list[list[Any]], int]]:
    try:
        import openpyxl
        from openpyxl.xml import DEFUSEDXML
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise MessyParseError("reading .xlsx needs openpyxl; save the sheet as .csv instead") from exc
    if not DEFUSEDXML:  # pragma: no cover - defusedxml is a parser dependency
        raise MessyParseError("reading .xlsx needs defusedxml; save the sheet as .csv instead")
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)  # not read-only: merged ranges are needed
    except Exception as exc:  # noqa: BLE001 - any damage to the zip / XML is "unreadable"
        raise MessyParseError("this .xlsx file could not be opened", details={"reason": type(exc).__name__}) from None
    out = []
    try:
        for ws in wb.worksheets:
            if ws.max_row > MAX_ROWS + HEADER_SCAN:
                raise MessyLimitError(f"more than {MAX_ROWS} rows; split the export", details={"limit": MAX_ROWS})
            grid = [list(r[:MAX_COLS]) for r in ws.iter_rows(values_only=True)]
            filled = 0
            for rng in ws.merged_cells.ranges:
                top = grid[rng.min_row - 1][rng.min_col - 1] if rng.min_row - 1 < len(grid) else None
                for r in range(rng.min_row - 1, min(rng.max_row, len(grid))):
                    for c in range(rng.min_col - 1, min(rng.max_col, MAX_COLS)):
                        row = grid[r]
                        while len(row) <= c:
                            row.append(None)
                        if (r, c) != (rng.min_row - 1, rng.min_col - 1):
                            row[c] = top
                            filled += 1
            out.append((ws.title, grid, filled))
    finally:
        wb.close()
    return out


def _filled(row: Sequence[Any]) -> list[str]:
    return [clean_cell(v) for v in row if clean_cell(v)]


def _find_header(grid: list[list[Any]], hits: Callable[[Sequence[str]], int], min_hits: int) -> Optional[int]:
    best, best_hits = None, 0
    for i, row in enumerate(grid[:HEADER_SCAN]):
        n = hits([clean_cell(v) for v in row])
        if n >= min_hits and n > best_hits:
            best, best_hits = i, n
    return best


def _unique_headers(row: Sequence[Any]) -> list[str]:
    out, seen = [], {}
    for i, v in enumerate(row):
        h = clean_cell(v) or f"Column {i + 1}"
        if h in seen:
            seen[h] += 1
            h = f"{h} ({seen[h]})"
        else:
            seen[h] = 1
        out.append(h)
    return out


def _table(grid: list[list[Any]], hdr: int, file_type: str, sheet: Optional[str]) -> Table:
    headers = _unique_headers(grid[hdr])
    header_cells = [clean_cell(v).lower() for v in grid[hdr]]
    t = Table(file_type=file_type, sheet=sheet, header_row=hdr + 1, headers=headers)
    t.junk_rows = list(range(1, hdr + 1))
    seen: dict[tuple, int] = {}
    for i in range(hdr + 1, len(grid)):
        raw = list(grid[i]) + [None] * max(0, len(headers) - len(grid[i]))
        filled = _filled(raw)
        if len(filled) <= 1 or [clean_cell(v).lower() for v in raw[:len(header_cells)]] == header_cells:
            if filled:
                t.junk_rows.append(i + 1)
            continue
        key = tuple(clean_cell(v).lower() for v in raw[:len(headers)])
        if key in seen:
            t.duplicate_rows.append(i + 1)
            continue
        seen[key] = i + 1
        t.rows.append(Row(source_row=i + 1, cells={h: raw[j] for j, h in enumerate(headers)}))
    return t


def read_table(data: bytes, filename: str, *, hits: Callable[[Sequence[str]], int], min_hits: int = 2) -> Table:
    """Read ``data`` (CSV or XLSX by content, not by name) and find its header row.

    ``hits(cells)`` counts how many of the expected columns a candidate header row names (the work-order
    and spares readers pass their own vocabulary). Raises ``MessyParseError`` when no row looks like a header.
    """
    if not isinstance(data, (bytes, bytearray)):
        raise MessyParseError("upload the file's bytes")
    if len(data) > MAX_BYTES:
        raise MessyLimitError(f"files above {MAX_BYTES // (1024 * 1024)} MB are not read; split the export",
                              details={"limit_bytes": MAX_BYTES})
    if not data.strip():
        raise MessyParseError("the file is empty")
    if data[:2] == b"PK":
        for title, grid, filled in _xlsx_grids(bytes(data)):
            hdr = _find_header(grid, hits, min_hits)
            if hdr is not None:
                t = _table(grid, hdr, "xlsx", title)
                t.merged_cells = filled
                return t
        raise MessyParseError(f"no sheet in {filename!r} has a header row we recognise",
                              details={"filename": filename})
    if data[:4] == b"\xd0\xcf\x11\xe0":
        raise MessyParseError("old .xls files are not read; save the sheet as .xlsx or .csv",
                              details={"filename": filename})
    grid, delim, enc = _csv_grid(bytes(data))
    hdr = _find_header(grid, hits, min_hits)
    if hdr is None:
        raise MessyParseError(f"no row in the first {HEADER_SCAN} rows of {filename!r} looks like a header",
                              details={"filename": filename})
    t = _table(grid, hdr, "csv", None)
    t.delimiter, t.encoding = delim, enc
    return t


__all__ = ["MAX_BYTES", "MAX_ROWS", "MessyLimitError", "MessyParseError", "Row", "Table", "read_table"]
