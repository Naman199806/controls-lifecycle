"""Read an equipment-master export (Maximo ASSET, SAP PM IE05/IH08, Fiix, or generic CSV/XLSX).

Read-only: we import exports, we never write to a CMMS. Every non-blank data row ends up either
as an `AssetRow` or as a `RejectedRow` with its row number and reason; nothing is dropped.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from parser.core.reading import DAY_FIRST, MONTH_FIRST, decide_dates, read_numeric_date

from .formats import (
    DESCRIBING_FIELDS, GENERIC_FIELDS, PROFILES, REQUIRED_FIELDS, Profile, detect_format, fits, header_key,
)
from .model import AssetLimitError, AssetParseError, AssetResult, AssetRow, RejectedRow
from .reader import iter_rows

MAX_ROWS = 50_000
MAX_CELL = 500                      # longer cells are cut (descriptions in some exports run on)
MIN_YEAR, MAX_YEAR = 1950, 2100     # same bounds as machine.commissioned_year (db 0002)

# Criticality words and SAP ABC indicators -> 1 (low) .. 5 (high).
_CRIT_WORDS = {"A": 5, "B": 3, "C": 1, "CRITICAL": 5, "VERYHIGH": 5, "HIGH": 5, "MEDIUM": 3, "MED": 3,
               "NORMAL": 3, "LOW": 1, "VERYLOW": 1}
_YEAR = re.compile(r"^(\d{4})$")
_ISO = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ].*)?$")


def parse_criticality(text: str) -> Optional[int]:
    t = text.strip()
    if not t:
        return None
    word = re.sub(r"[^A-Z0-9.]", "", t.upper())
    if word in _CRIT_WORDS:
        return _CRIT_WORDS[word]
    try:
        n = float(word)
    except ValueError:
        n = None
    if n is not None and n.is_integer() and 1 <= n <= 5:
        return int(n)
    raise ValueError(f"criticality {t!r} is not 1-5, A/B/C or high/medium/low; "
                     "map another column or leave it out")


def parse_year(text: str, *, day_first: bool) -> Optional[int]:
    t = text.strip()
    if not t:
        return None
    year: Optional[int] = None
    if m := _YEAR.match(t):
        year = int(m.group(1))
    elif m := _ISO.match(t):
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if not (1 <= month <= 12 and 1 <= day <= 31):
            year = None
    else:
        try:
            got = read_numeric_date(t, DAY_FIRST if day_first else MONTH_FIRST)
        except ValueError:
            got = None
        year = got.year if got else None
    if year is None:
        raise ValueError(f"install year {t!r} is not a year or a date")
    if not MIN_YEAR <= year <= MAX_YEAR:
        raise ValueError(f"install year {year} is outside {MIN_YEAR}-{MAX_YEAR}")
    return year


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
            raise AssetParseError(f"unknown field in column mapping: {fld!r}", details={"allowed": list(GENERIC_FIELDS)})
        if not header:
            chosen.pop(fld, None)
            continue
        match = header if header in headers else by_key.get(header_key(header))
        if match is None:
            raise AssetParseError(f"column mapping header {header!r} not found in file", details={"headers": headers})
        chosen[fld] = match
    missing = [f for f in REQUIRED_FIELDS if f not in chosen]
    if missing:
        raise AssetParseError(f"no column for {', '.join(missing)}; set it in the column mapping",
                              details={"headers": headers, "missing": missing})
    if not any(f in chosen for f in DESCRIBING_FIELDS):
        raise AssetParseError("map at least one of description, manufacturer or model",
                              details={"headers": headers, "missing": list(DESCRIBING_FIELDS)})
    return chosen


def preview_assets(source: str | Path | bytes, n: int = 20) -> tuple[list[str], list[dict[str, str | int]]]:
    """Headers and the first `n` non-blank data rows as read (no mapping needed), for a preview."""
    headers, it, _ = iter_rows(source)
    out: list[dict[str, str | int]] = []
    for row_number, row in enumerate(it, start=2):
        if len(out) >= n:
            break
        if any(c.strip() for c in row):
            out.append({"row_number": row_number,
                        **{h: (row[i] if i < len(row) else "") for i, h in enumerate(headers) if h}})
    return headers, out


def import_assets(
    source: str | Path | bytes,
    *,
    format: Optional[str] = None,  # noqa: A002  (matches the API field)
    column_map: Optional[dict[str, str]] = None,
    max_rows: int = MAX_ROWS,
) -> AssetResult:
    """Parse an asset register. The format is detected from the headers unless given.

    `column_map` maps fields (see GENERIC_FIELDS) to header names; required for `generic` and
    overrides a detected profile's choice otherwise.
    """
    headers, it, _ = iter_rows(source)
    if format is not None:
        if format not in PROFILES:
            raise AssetParseError(f"unknown format {format!r}", details={"allowed": sorted(PROFILES)})
        if format != "generic" and not fits(format, headers):
            raise AssetParseError(f"headers do not look like a {format} export",
                                  details={"headers": headers, "format": format})
        fmt = format
    else:
        fmt = detect_format(headers) or "generic"
    profile = PROFILES[fmt]
    if fmt == "generic" and not column_map:
        raise AssetParseError("could not detect the CMMS format from the headers; supply a column mapping",
                              details={"headers": headers})
    cols = _resolve_columns(profile, headers, column_map)
    index = {fld: headers.index(h) for fld, h in cols.items()}

    result = AssetResult(format=fmt, headers=headers, column_map=cols)
    body = list(it)
    year_i = index.get("install_year")
    dates = decide_dates([r[year_i] for r in body if year_i is not None and year_i < len(r)],
                         default=DAY_FIRST if profile.day_first else MONTH_FIRST)
    day_first = dates.order == DAY_FIRST
    first_seen: dict[str, int] = {}
    for row_number, row in enumerate(body, start=2):
        if not any(c.strip() for c in row):
            continue
        if len(result.raw_rows) >= max_rows:
            raise AssetLimitError(f"file has more than {max_rows} assets; split the export",
                                  details={"max_rows": max_rows})
        raw = {h: (row[i] if i < len(row) else "") for i, h in enumerate(headers) if h}
        result.raw_rows.append((row_number, raw))

        def cell(fld: str) -> str:
            i = index.get(fld)
            return " ".join(row[i].split())[:MAX_CELL] if i is not None and i < len(row) else ""

        try:
            asset = _row_to_asset(cell, row_number, day_first)
            if asset.external_id in first_seen:
                raise ValueError(f"duplicate asset id {asset.external_id!r} "
                                 f"(first seen on row {first_seen[asset.external_id]})")
            first_seen[asset.external_id] = row_number
            result.assets.append(asset)
        except ValueError as exc:
            result.rejected.append(RejectedRow(row_number, str(exc), raw))
    return result


def _row_to_asset(cell, row_number: int, day_first: bool) -> AssetRow:
    ext = cell("external_id")
    if not ext:
        raise ValueError("missing asset id")
    if not any(cell(f) for f in DESCRIBING_FIELDS):
        raise ValueError("nothing describes this asset (no description, manufacturer or model)")
    parent = cell("parent") or None
    if parent == ext:
        raise ValueError(f"asset {ext!r} is its own parent")
    return AssetRow(
        external_id=ext, description=cell("description") or None, manufacturer_raw=cell("manufacturer") or None,
        model_raw=cell("model") or None, serial=cell("serial") or None, location=cell("location") or None,
        parent=parent, criticality=parse_criticality(cell("criticality")),
        install_year=parse_year(cell("install_year"), day_first=day_first),
        category_raw=cell("category") or None, source_row=row_number,
    )


__all__ = ["MAX_ROWS", "import_assets", "parse_criticality", "parse_year", "preview_assets"]
