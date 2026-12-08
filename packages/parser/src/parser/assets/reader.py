"""Read a CSV or XLSX export into (headers, rows of cell text). No mapping, no validation.

XLSX is read with openpyxl (optional dependency, imported lazily). openpyxl parses the workbook
XML with defusedxml when it is installed, which `parser` requires; we refuse to read XLSX otherwise.
Legacy .xls (binary) is refused with advice to save as .xlsx or .csv.
"""
from __future__ import annotations

import csv
import io
from datetime import date, datetime
from pathlib import Path
from typing import Iterator

from .model import AssetParseError

_ZIP = b"PK\x03\x04"
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def read_source(source: str | Path | bytes) -> bytes | str:
    if isinstance(source, bytes):
        return source
    if isinstance(source, Path) or (isinstance(source, str) and source and "\n" not in source
                                    and "\r" not in source and len(source) < 1024 and Path(source).is_file()):
        try:
            return Path(source).read_bytes()
        except OSError as exc:
            raise AssetParseError(f"cannot read {source}: {exc}") from exc
    if isinstance(source, str):
        return source
    raise AssetParseError("source must be a path, CSV text or bytes")


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # typical Excel "CSV" export


def _cell_text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == datetime.min.time() else v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _csv_rows(text: str) -> Iterator[list[str]]:
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    try:
        yield from csv.reader(io.StringIO(text, newline=""), dialect)
    except csv.Error as exc:
        raise AssetParseError(f"the CSV cannot be read: {exc}") from exc


def _xlsx_rows(data: bytes) -> Iterator[list[str]]:
    try:
        import openpyxl
        from openpyxl.xml import DEFUSEDXML
    except ImportError as exc:  # pragma: no cover - depends on the install
        raise AssetParseError("reading .xlsx needs openpyxl; save the sheet as .csv instead") from exc
    if not DEFUSEDXML:  # pragma: no cover - defusedxml is a parser dependency
        raise AssetParseError("reading .xlsx needs defusedxml; save the sheet as .csv instead")
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:  # zipfile.BadZipFile, KeyError, InvalidFileException, ...
        raise AssetParseError("the .xlsx file cannot be opened; save it again from Excel or as .csv") from exc
    try:
        ws = wb.worksheets[0]
        for values in ws.iter_rows(values_only=True):
            yield [_cell_text(v) for v in values]
    finally:
        wb.close()


def iter_rows(source: str | Path | bytes) -> tuple[list[str], Iterator[list[str]], str]:
    """(headers, data-row iterator, kind) where kind is 'csv' or 'xlsx'. Raises on an empty file."""
    raw = read_source(source)
    if isinstance(raw, bytes) and raw.startswith(_OLE):
        raise AssetParseError("legacy .xls files are not supported; save the sheet as .xlsx or .csv")
    if isinstance(raw, bytes) and raw.startswith(_ZIP):
        it, kind = _xlsx_rows(raw), "xlsx"
    else:
        text = raw.lstrip("﻿") if isinstance(raw, str) else _decode(raw)
        if not text.strip():
            raise AssetParseError("file is empty")
        it, kind = _csv_rows(text), "csv"
    for first in it:
        if any(c.strip() for c in first):
            headers = [h.strip() for h in first]
            while headers and not headers[-1]:
                headers.pop()
            return headers, it, kind
    raise AssetParseError("file is empty")
