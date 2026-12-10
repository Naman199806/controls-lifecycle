"""Read any table the plant has: CSV, TSV, Excel (every sheet) or a SQL query result (saved as CSV or pasted
as text), as it is (brief 145).

Safe readers only: Python's ``csv`` module for text, openpyxl for .xlsx, which reads the workbook XML with
defusedxml (we refuse .xlsx without it). Nothing in a file is ever executed: formulas are read as their saved
values (``data_only``), macros are never opened (.xlsm is read as data, .xls is refused).

* Text: UTF-8 (BOM or not), UTF-16 with BOM (what SSMS "Save Results As" can write), else Windows-1252.
  Layout: SSMS "results to text" (fixed-width columns under a dashed line), psql / MySQL tables with ``|``
  borders, or a delimiter sniffed among tab, comma, semicolon and pipe.
* Excel: every sheet; merged cells filled with the merged value.
* Header row: the row in the first ``HEADER_SCAN`` rows naming the most known header words in any language
  (``vocabulary``); a merged two-row header (a group row such as "Stop" over "Start | End") is combined into
  "Stop Start", "Stop End".
* Rows that are not data are skipped and counted, each with its code (``SKIP_REASONS``): titles above the
  header, blank lines, single-value lines (footers, "(4 rows affected)"), separators, repeated headers,
  totals and subtotal rows, duplicates of an earlier row.

Limits are the existing upload limits of the tolerant readers (``parser.messy``): 20 MB, 50,000 rows.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, time
from typing import Any, Callable, Optional, Sequence

from parser.messy.normalise import clean_cell
from parser.messy.table import MAX_BYTES, MAX_ROWS

from .model import AnyTable, AnyTableFile, DataRow, SkippedRow, TableLimitError, TableParseError
from .values import is_blank, read_datetime, read_number, read_time_of_day
from .vocabulary import fold_header, header_hits

MAX_COLS = 200
MAX_SHEETS = 20
HEADER_SCAN = 30
_DELIMS = ("\t", ",", ";", "|")
_DELIM_NAMES = {"\t": "tab", ",": "comma", ";": "semicolon", "|": "pipe"}
_DASH_LINE = re.compile(r"^\s*-{2,}(\s+-{2,})+\s*$")
_SEPARATOR = re.compile(r"^[-=+_|:\s]+$")
_TOTALS = re.compile(r"^(grand\s+|sub-?\s*)?(total|totals|totales|totale|totaux|summe|gesamt|insgesamt|suma|sum|"
                     r"subtotal|average|avg|mean|promedio|media|durchschnitt|moyenne)\b", re.IGNORECASE)

Grid = list[list[Any]]
Merged = list[tuple[int, int, int, int]]          # (min_row, max_row, min_col, max_col), 0-based


# ---- grids ---------------------------------------------------------------------------------------------

def _decode(data: bytes) -> tuple[str, str]:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16"), "utf-16"
    try:
        return data.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace"), "cp1252"


def _sniff(lines: list[str], hint: Optional[str]) -> str:
    if hint:
        return hint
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


def _fixed_width(lines: list[str]) -> Optional[Grid]:
    """SSMS "results to text": a header line, a dashed line whose dash groups give the columns, then rows."""
    for i, ln in enumerate(lines[:10]):
        if i >= 1 and _DASH_LINE.match(ln):
            starts = [m.start() for m in re.finditer(r"-+", ln)]
            grid: Grid = []
            for row in lines:
                gaps = [row[s - 1] for s in starts[1:] if s - 1 < len(row)]
                if any(g != " " for g in gaps):                           # not aligned: a footer or a note
                    grid.append([row.strip()] + [""] * (len(starts) - 1))
                    continue
                grid.append([row[a:b].strip() if a < len(row) else "" for a, b in zip(starts, starts[1:] + [None])])
            return grid
    return None


def _text_grid(data: bytes, filename: str) -> tuple[Grid, str, str]:
    text, enc = _decode(data)
    lines = text.splitlines()
    if len(lines) > MAX_ROWS + HEADER_SCAN:
        raise TableLimitError(f"more than {MAX_ROWS} rows; split the export", details={"limit": MAX_ROWS})
    fixed = _fixed_width(lines)
    if fixed is not None:
        return [r[:MAX_COLS] for r in fixed], "fixed width", enc
    hint = "\t" if filename.lower().endswith((".tsv", ".tab")) else None
    sample = [ln for ln in lines[:60] if ln.strip()]
    delim = _sniff(sample, hint)
    grid = [[c.strip() for c in r[:MAX_COLS]] for r in csv.reader(io.StringIO(text, newline=""), delimiter=delim)]
    return grid, _DELIM_NAMES[delim], enc


def _xlsx_sheets(data: bytes) -> list[tuple[str, Grid, Merged, int]]:
    try:
        import openpyxl
        from openpyxl.xml import DEFUSEDXML
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise TableParseError("reading .xlsx needs openpyxl; save the sheet as .csv instead") from exc
    if not DEFUSEDXML:  # pragma: no cover - defusedxml is a parser dependency
        raise TableParseError("reading .xlsx needs defusedxml; save the sheet as .csv instead")
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True)   # saved values, never formulas or macros
    except Exception as exc:  # noqa: BLE001 - any damage to the zip / XML is "unreadable"
        raise TableParseError("this .xlsx file could not be opened", details={"reason": type(exc).__name__}) from None
    out = []
    try:
        for ws in wb.worksheets[:MAX_SHEETS]:
            if ws.max_row > MAX_ROWS + HEADER_SCAN:
                raise TableLimitError(f"sheet {ws.title!r} has more than {MAX_ROWS} rows; split the export",
                                      details={"limit": MAX_ROWS, "sheet": ws.title})
            grid = [list(r[:MAX_COLS]) for r in ws.iter_rows(values_only=True)]
            merged: Merged = []
            filled = 0
            for rng in ws.merged_cells.ranges:
                r0, r1, c0, c1 = rng.min_row - 1, rng.max_row - 1, rng.min_col - 1, rng.max_col - 1
                merged.append((r0, r1, c0, c1))
                top = grid[r0][c0] if r0 < len(grid) and c0 < len(grid[r0]) else None
                for r in range(r0, min(r1 + 1, len(grid))):
                    for c in range(c0, min(c1 + 1, MAX_COLS)):
                        row = grid[r]
                        while len(row) <= c:
                            row.append(None)
                        if (r, c) != (r0, c0):
                            row[c] = top
                            filled += 1
            out.append((ws.title, grid, merged, filled))
        extra = len(wb.worksheets) - MAX_SHEETS
    finally:
        wb.close()
    if extra > 0:
        out.append((f"(+{extra} more sheets)", [], [], -1))
    return out


# ---- layout --------------------------------------------------------------------------------------------

def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not clean_cell(v))


def _texty(v: Any) -> bool:
    """A header-like cell: text that is not a number, a date or a time."""
    if isinstance(v, (int, float, datetime, date, time)) or isinstance(v, bool):
        return False
    t = clean_cell(v)
    if not t or is_blank(t):
        return False
    if read_number(t) is not None or read_time_of_day(t) is not None:
        return False
    return read_datetime(t).value is None


def _filled(row: Sequence[Any]) -> list[int]:
    return [i for i, v in enumerate(row) if not _blank(v)]


def _key(row: Sequence[Any]) -> tuple[str, ...]:
    out = [clean_cell(v.isoformat() if isinstance(v, (datetime, date, time)) else v).lower() for v in row]
    while out and not out[-1]:
        out.pop()
    return tuple(out)


def _header_candidates(grid: Grid) -> list[int]:
    return [i for i, row in enumerate(grid[:HEADER_SCAN])
            if len({clean_cell(row[j]).lower() for j in _filled(row)}) >= 2 and all(_texty(row[j]) for j in _filled(row))]


def _data_like(row: Sequence[Any]) -> bool:
    return any(not _texty(row[j]) for j in _filled(row))


def _find_header(grid: Grid, hits: Callable[[Sequence[str]], int]) -> Optional[int]:
    cands = _header_candidates(grid)
    if not cands:
        return None
    scored = [(hits([clean_cell(v) for v in grid[i]]), len(_filled(grid[i])), -i) for i in cands]
    best = max(scored)
    if best[0] >= 2:
        return -best[2]
    # no known words: the widest text row that has a data row under it
    width = max(len(_filled(r)) for r in grid[:HEADER_SCAN + 50]) if grid else 0
    for i in cands:
        nxt = next((r for r in grid[i + 1:i + 6] if _filled(r)), None)
        if len(_filled(grid[i])) >= max(2, int(width * 0.6)) and nxt is not None and _data_like(nxt):
            return i
    return None


def _spans_full_width(merged: Merged, r: int, c: int, width: int) -> bool:
    for r0, r1, c0, c1 in merged:
        if r0 <= r <= r1 and c0 <= c <= c1:
            return (c1 - c0 + 1) >= max(2, int(width * 0.8))
    return False


def _group_row(grid: Grid, g: int, h: int, merged: Merged) -> bool:
    """Row ``g`` is a group header for header row ``h`` (above it or below it)."""
    if g < 0 or g >= len(grid):
        return False
    row, hdr = grid[g], grid[h]
    f = _filled(row)
    if not f or not all(_texty(row[j]) for j in f) or _key(row) == _key(hdr):
        return False
    if any(":" in clean_cell(row[j]) for j in f):
        return False                                        # "Site: Plant 2" is a title, not a group
    width = max(len(_filled(hdr)), (max(_filled(hdr)) + 1) if _filled(hdr) else 0)
    if len(f) == 1 and (f[0] == 0 or _spans_full_width(merged, g, f[0], width)):
        return False                                        # a report title
    return len(f) < len(_filled(hdr)) or any(r0 == g and c1 > c0 for r0, _r1, c0, c1 in merged)


def _combine(top: Sequence[Any], sub: Sequence[Any], width: int, fill_right: bool) -> list[str]:
    """One header per column from a group row and a sub row. With ``fill_right`` (a CSV whose group label sits
    in the top row and its sub labels in the row below), a group label also covers the blank group cells to
    its right that have a sub label: "Stop,," over ",Start,End" gives "Stop Start", "Stop End"."""
    out, last = [], ""
    for c in range(width):
        g = clean_cell(top[c]) if c < len(top) else ""
        s = clean_cell(sub[c]) if c < len(sub) else ""
        if g:
            last = g if s else ""
        elif fill_right and s and last:
            g = last
        else:
            last = ""
        out.append(s if (not g or g.lower() == s.lower()) else (f"{g} {s}" if s else g))
    return out


def _unique(headers: list[str]) -> list[str]:
    out, seen = [], {}
    for i, h in enumerate(headers):
        h = h or f"Column {i + 1}"
        if h in seen:
            seen[h] += 1
            h = f"{h} ({seen[h]})"
        else:
            seen[h] = 1
        out.append(h)
    return out


def _is_totals(row: Sequence[Any]) -> Optional[str]:
    f = _filled(row)
    for j in f[:3]:
        t = clean_cell(row[j])
        if isinstance(row[j], str) and len(t) <= 60 and _TOTALS.match(t):
            others = [row[k] for k in f if k != j]
            if not any(isinstance(v, (datetime, date)) or (isinstance(v, str) and read_datetime(v).value)
                       for v in others):
                return t[:40]
    return None


def _layout(grid: Grid, *, source: str, sheet: Optional[str], merged: Merged, hits,
            layout: Optional[str], encoding: Optional[str]) -> Optional[AnyTable]:
    h = _find_header(grid, hits)
    if h is None:
        return None
    header_rows = [h]
    hdr_width = (max(_filled(grid[h])) + 1)
    data_start = h + 1
    below = h + 1
    if (_group_row(grid, below, h, merged) and below + 1 < len(grid)
            and hits([clean_cell(v) for v in grid[below]]) >= 1
            and any(_data_like(r) for r in grid[below + 1:below + 4] if _filled(r))):
        names = _combine(grid[h], grid[below], hdr_width, fill_right=True)
        header_rows, data_start = [h, below], below + 1
    elif _group_row(grid, h - 1, h, merged):
        names = _combine(grid[h - 1], grid[h], hdr_width, fill_right=False)
        header_rows = [h - 1, h]
    else:
        names = [clean_cell(v) for v in grid[h][:hdr_width]]
    # data may run wider than the header
    width = max([hdr_width] + [max(_filled(r)) + 1 for r in grid[data_start:] if _filled(r)])
    names += [""] * (width - len(names))
    keep = [c for c in range(width)
            if names[c] or any(c < len(r) and not _blank(r[c]) for r in grid[data_start:])]
    headers = _unique([names[c] for c in keep])
    t = AnyTable(source=source, sheet=sheet, header_rows=tuple(r + 1 for r in header_rows), headers=headers,
                 layout=layout, encoding=encoding)
    for i in range(0, header_rows[0]):
        if _filled(grid[i]):
            t.skipped.append(SkippedRow(i + 1, "above_header"))
    header_keys = {_key([grid[r][c] if c < len(grid[r]) else None for c in keep]) for r in header_rows}
    last = max((i for i in range(data_start, len(grid)) if _filled(grid[i])), default=data_start - 1)
    seen: dict[tuple, int] = {}
    for i in range(data_start, last + 1):
        raw = list(grid[i]) + [None] * max(0, width - len(grid[i]))
        cells = tuple(None if _blank(raw[c]) else raw[c] for c in keep)
        f = _filled(cells)
        row_no = i + 1
        if not f:
            t.skipped.append(SkippedRow(row_no, "blank"))
        elif all(isinstance(cells[j], str) and _SEPARATOR.match(cells[j]) for j in f):
            t.skipped.append(SkippedRow(row_no, "separator"))
        elif _key(cells) in header_keys:
            t.skipped.append(SkippedRow(row_no, "repeated_header"))
        elif len(f) == 1:
            t.skipped.append(SkippedRow(row_no, "note", clean_cell(cells[f[0]])[:40]))
        elif (label := _is_totals(cells)) is not None:
            t.skipped.append(SkippedRow(row_no, "totals", label))
        else:
            k = _key(cells)
            if k in seen:
                t.skipped.append(SkippedRow(row_no, "duplicate", f"same as row {seen[k]}"))
                continue
            seen[k] = row_no
            t.rows.append(DataRow(row_no, cells))
    return t


# ---- entry points --------------------------------------------------------------------------------------

def read_tables(data: bytes, filename: str, *, hits: Callable[[Sequence[str]], int] = header_hits,
                pasted: bool = False) -> AnyTableFile:
    """Every table in an upload (CSV / TSV / XLSX, by content, not by name) or pasted text.

    Raises ``TableParseError`` when nothing in it looks like a table, ``TableLimitError`` over a limit.
    """
    if not isinstance(data, (bytes, bytearray)):
        raise TableParseError("upload the file's bytes")
    if len(data) > MAX_BYTES:
        raise TableLimitError(f"files above {MAX_BYTES // (1024 * 1024)} MB are not read; split the export",
                              details={"limit_bytes": MAX_BYTES})
    if not bytes(data).strip():
        raise TableParseError("the file is empty")
    name = (filename or "upload")[:200]
    if data[:2] == b"PK":
        out = AnyTableFile(name, "xlsx")
        for title, grid, merged, filled in _xlsx_sheets(bytes(data)):
            if filled < 0:
                out.unreadable_sheets.append((title, f"only the first {MAX_SHEETS} sheets are read"))
                continue
            t = _layout(grid, source="xlsx", sheet=title, merged=merged, hits=hits, layout="xlsx", encoding=None)
            if t is None or not t.rows:
                out.unreadable_sheets.append((title, "no header row with data under it"))
                continue
            t.merged_cells = filled
            out.tables.append(t)
        if not out.tables:
            raise TableParseError(f"no sheet in {name!r} has a header row with data under it",
                                  details={"filename": name, "sheets": [s for s, _ in out.unreadable_sheets]})
        return out
    if data[:4] == b"\xd0\xcf\x11\xe0":
        raise TableParseError("old .xls files are not read; save the sheet as .xlsx or .csv",
                              details={"filename": name})
    grid, layout, enc = _text_grid(bytes(data), name)
    kind = "text" if pasted else "csv"
    t = _layout(grid, source=kind, sheet=None, merged=[], hits=hits, layout=layout, encoding=enc)
    if t is None or not t.rows:
        raise TableParseError(f"no row in the first {HEADER_SCAN} rows of {name!r} looks like a header with "
                              "data under it", details={"filename": name})
    return AnyTableFile(name, kind, [t])


def read_pasted(text: str, name: str = "pasted text") -> AnyTableFile:
    """A query result or sheet pasted as text (SSMS grid copy is tab separated; results-to-text is fixed width)."""
    if not isinstance(text, str):
        raise TableParseError("paste the rows as text")
    return read_tables(text.encode("utf-8"), name, pasted=True)


__all__ = ["HEADER_SCAN", "MAX_BYTES", "MAX_COLS", "MAX_ROWS", "MAX_SHEETS", "read_pasted", "read_tables"]
