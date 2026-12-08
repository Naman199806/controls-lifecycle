"""Shared helpers: read CSV / XLSX into rows, normalize headers, split bit addresses."""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, time
from typing import Optional

from .model import HmiParseError, MAX_BIT

_ZIP = b"PK\x03\x04"
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
HEADER_SCAN_ROWS = 20
# "Word.5", "Word/5", "D-200.5", "LW-10#3", "[PLC1]Safety_Word.3": the trailing integer is a bit number
_BIT_SUFFIX = re.compile(r"^(?P<tag>.+?[A-Za-z0-9_\]\-])[.#/](?P<bit>\d{1,2})$")


def to_bytes(data: bytes | str) -> bytes:
    if isinstance(data, str):
        return data.encode("utf-8")
    if isinstance(data, (bytes, bytearray)):
        return bytes(data)
    raise HmiParseError("source must be bytes or text")


def decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16"):
        try:
            text = data.decode(enc)
            if enc == "utf-16" and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
                continue
            return text
        except UnicodeDecodeError:
            continue
    return data.decode("cp1252", errors="replace")


def norm(cell: str) -> str:
    """Header key: lower case, no spaces / punctuation, language suffix like "[en-US]" dropped."""
    cell = re.sub(r"\[[a-z]{2}(-[a-z]{2})?\]", "", cell.strip().strip('"').lower())
    return re.sub(r"[\s_\-./#()]+", "", cell)


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, time):
        return v.strftime("%H:%M:%S")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def read_rows(data: bytes) -> tuple[list[list[str]], str]:
    """All rows as text cells, and the file type ('csv' | 'xlsx')."""
    if data.startswith(_OLE):
        raise HmiParseError("legacy .xls files are not supported; save the sheet as .xlsx or .csv")
    if data.startswith(_ZIP):
        try:
            import openpyxl
            from openpyxl.xml import DEFUSEDXML
        except ImportError as exc:  # pragma: no cover - depends on the install
            raise HmiParseError("reading .xlsx needs openpyxl; save the sheet as .csv instead") from exc
        if not DEFUSEDXML:  # pragma: no cover - defusedxml is a parser dependency
            raise HmiParseError("reading .xlsx needs defusedxml; save the sheet as .csv instead")
        try:
            wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as exc:
            raise HmiParseError("the .xlsx file cannot be opened; save it again or as .csv") from exc
        try:
            return [[_cell(v).strip() for v in r] for r in wb.worksheets[0].iter_rows(values_only=True)], "xlsx"
        finally:
            wb.close()
    text = decode(data)
    if not text.strip():
        raise HmiParseError("file is empty")
    head = "\n".join(text.splitlines()[:HEADER_SCAN_ROWS])
    delimiter = max((",", ";", "\t"), key=head.count)
    try:
        return [[c.strip() for c in r] for r in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)], "csv"
    except csv.Error as exc:
        raise HmiParseError(f"the CSV cannot be read: {exc}") from exc


def find_header(rows: list[list[str]], aliases: dict[str, str], need: tuple[str, ...]
                ) -> tuple[int, dict[str, int], set[str]]:
    """(header row index, canonical column -> position, raw normalized header keys) for the first row
    in the top 20 that names every column in `need`."""
    for idx, row in enumerate(rows[:HEADER_SCAN_ROWS]):
        cols: dict[str, int] = {}
        keys = set()
        for pos, cell in enumerate(row):
            k = norm(cell)
            keys.add(k)
            canon = aliases.get(k)
            if canon and canon not in cols:
                cols[canon] = pos
        if all(n in cols for n in need):
            return idx, cols, keys
    raise HmiParseError(f"no header found (expected columns like {', '.join(need)})",
                        details={"need": list(need)})


def split_bit(tag: str) -> tuple[str, Optional[int]]:
    m = _BIT_SUFFIX.match(tag.strip())
    if not m:
        return tag.strip(), None
    b = int(m.group("bit"))
    return (m.group("tag"), b) if b <= MAX_BIT else (tag.strip(), None)


def parse_int(v: str) -> Optional[int]:
    v = v.strip()
    if not v:
        return None
    try:
        f = float(v)
    except ValueError:
        return None
    return int(f) if f.is_integer() else None


__all__ = ["decode", "find_header", "norm", "parse_int", "read_rows", "split_bit", "to_bytes"]
