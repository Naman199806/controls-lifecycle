"""Import storeroom inventory CSV exports and match stock to installed devices.

Plants keep parts lists in Excel/SQL/Power BI. This module reads a CSV export of
one, and deterministically matches stock to devices from an L5X parse.

Matching is exact on normalized catalog number. No fuzzy or LLM matching: a part
is only counted as a spare when base number AND series agree.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field, asdict
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable, Literal, Optional

from parser.core.catalog import normalize_catalog_number
from parser.core.device import Device
from parser.core.errors import AppError
from parser.core.reading import COMMA, ColumnNote, NumberReading, decide_numbers, file_hint, number_note


class StoreroomParseError(AppError, ValueError):
    """Raised when the file cannot be read as an inventory CSV at all."""
    code = "PARSER_STOREROOM_INVALID"


@dataclass
class StoreroomItem:
    catalog_number: str              # normalized base number
    raw_catalog_number: str
    series: Optional[str]
    description: Optional[str]
    manufacturer: Optional[str]
    qty_on_hand: int
    bin_location: Optional[str]
    min_qty: Optional[int]
    unit_cost: Optional[Decimal]

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class RejectedRow:
    row_number: int                  # 1-based line in the file; header is row 1
    reason: str
    raw: dict[str, str]


@dataclass
class StoreroomResult:
    items: list[StoreroomItem] = field(default_factory=list)
    rejected: list[RejectedRow] = field(default_factory=list)
    column_map: dict[str, str] = field(default_factory=dict)  # field -> header used
    readings: list[ColumnNote] = field(default_factory=list)  # columns that read both ways (brief 394)


# Canonical field -> accepted header aliases (compared after _key()).
ALIASES: dict[str, tuple[str, ...]] = {
    "catalog_number": ("partnumber", "partno", "partnum", "part", "catalog", "catalognumber",
                       "catalogno", "catalognum", "cat", "catno", "mfrpartnumber", "mfrpartno",
                       "mfrpart", "mfgpartnumber", "mfgpartno", "manufacturerpartnumber",
                       "manufacturerpartno", "itemnumber", "itemno"),
    "qty_on_hand": ("qty", "quantity", "onhand", "qtyonhand", "qoh", "stock", "instock"),
    "bin_location": ("bin", "binlocation", "location", "loc", "shelf", "binloc"),
    "description": ("description", "desc", "itemdescription", "partdescription"),
    "manufacturer": ("manufacturer", "mfr", "mfg", "vendor", "make", "brand"),
    "min_qty": ("min", "minqty", "minimum", "minimumqty", "minstock", "reorderpoint", "reorderlevel"),
    "unit_cost": ("unitcost", "cost", "price", "unitprice", "costea", "priceea"),
}
REQUIRED = ("catalog_number", "qty_on_hand")

_MANUFACTURERS = {
    "ROCKWELL": "Rockwell Automation", "ROCKWELLAUTOMATION": "Rockwell Automation",
    "ALLENBRADLEY": "Rockwell Automation", "AB": "Rockwell Automation",
    "SIEMENS": "Siemens", "SIEMENSAG": "Siemens",
    "MITSUBISHI": "Mitsubishi Electric", "MITSUBISHIELECTRIC": "Mitsubishi Electric",
}


def _key(header: str) -> str:
    return re.sub(r"[^a-z0-9]", "", header.lower())


def canonical_manufacturer(name: Optional[str]) -> Optional[str]:
    """Map common spellings to the full vendor name; unknown names pass through."""
    if not name:
        return None
    return _MANUFACTURERS.get(re.sub(r"[^A-Z0-9]", "", name.upper()), name.strip())


def _detect_columns(headers: list[str], column_map: Optional[dict[str, str]]) -> dict[str, str]:
    by_key = {_key(h): h for h in headers if h and h.strip()}
    chosen: dict[str, str] = {}
    for fld, header in (column_map or {}).items():
        if fld not in ALIASES:
            raise StoreroomParseError(f"unknown field in column_map: {fld!r}")
        match = header if header in headers else by_key.get(_key(header))
        if match is None:
            raise StoreroomParseError(f"column_map header {header!r} not found in file")
        chosen[fld] = match
    used = set(chosen.values())
    for fld, aliases in ALIASES.items():
        if fld in chosen:
            continue
        for alias in aliases:  # alias order = priority
            header = by_key.get(alias)
            if header is not None and header not in used:
                chosen[fld] = header
                used.add(header)
                break
    missing = [f for f in REQUIRED if f not in chosen]
    if missing:
        raise StoreroomParseError(
            f"could not find column(s) for {', '.join(missing)}; pass column_map to set them")
    return chosen


def _read_text(source: str | Path | bytes) -> str:
    if isinstance(source, bytes):
        data = source
    elif isinstance(source, Path) or (isinstance(source, str) and "\n" not in source
                                      and "\r" not in source and Path(source).is_file()):
        try:
            data = Path(source).read_bytes()
        except OSError as exc:
            raise StoreroomParseError(f"cannot read {source}: {exc}") from exc
    elif isinstance(source, str):
        return source.lstrip("﻿")
    else:
        raise StoreroomParseError("source must be a path, CSV text or bytes")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # typical Excel "CSV" export


def _parse_int(text: str, what: str, reading: Optional[NumberReading] = None) -> int:
    value = (reading or decide_numbers([text])).read(text.strip(), what=what)
    if value != value.to_integral_value():
        raise ValueError(f"{what} is not a whole number: {text!r}")
    if value < 0:
        raise ValueError(f"{what} is negative: {text!r}")
    return int(value)


def _money(text: str) -> str:
    return re.sub(r"[\s$€£](?![0-9])|^[\s$€£]+", "", text.strip())


def _parse_cost(text: str, reading: Optional[NumberReading] = None) -> Decimal:
    value = (reading or decide_numbers([_money(text)])).read(_money(text), what="unit cost")
    if value < 0:
        raise ValueError(f"unit cost is invalid: {text!r}")
    return value


def import_storeroom_csv(source: str | Path | bytes,
                         column_map: Optional[dict[str, str]] = None,
                         decimal: Optional[str] = None) -> StoreroomResult:
    """Read a storeroom CSV (path, text or bytes). Bad rows go to `rejected`.

    `column_map` maps field names (catalog_number, qty_on_hand, bin_location,
    description, manufacturer, min_qty, unit_cost) to header names, overriding
    auto-detection. `decimal` ("." or ",") is what a person chose for this kind of file.
    """
    text = _read_text(source)
    if not text.strip():
        raise StoreroomParseError("file is empty")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text, newline=""), dialect)
    try:
        headers = [h.strip() for h in next(reader)]
    except (StopIteration, csv.Error) as exc:
        raise StoreroomParseError("no header row") from exc
    cols = _detect_columns(headers, column_map)
    index = {fld: headers.index(h) for fld, h in cols.items()}

    result = StoreroomResult(column_map=cols)
    body = list(reader)
    numeric = {f: [_money(r[index[f]]) for r in body if index[f] < len(r)]
               for f in ("qty_on_hand", "min_qty", "unit_cost") if f in index}
    hint = file_hint(numeric.values()) or (COMMA if getattr(dialect, "delimiter", ",") == ";" else None)
    readings = {f: decide_numbers(v, choice=decimal, hint=hint) for f, v in numeric.items()}
    result.readings = [n for f, r in readings.items() if (n := number_note(cols[f], r))]
    for row_number, row in enumerate(body, start=2):
        if not any(c.strip() for c in row):
            continue
        raw = {h: (row[i] if i < len(row) else "") for i, h in enumerate(headers) if h}

        def cell(fld: str) -> str:
            i = index.get(fld)
            return row[i].strip() if i is not None and i < len(row) else ""

        try:
            raw_cat = cell("catalog_number")
            if not raw_cat:
                raise ValueError("missing catalog number")
            if not cell("qty_on_hand"):
                raise ValueError("missing quantity on hand")
            qty = _parse_int(cell("qty_on_hand"), "quantity on hand", readings["qty_on_hand"])
            min_qty = _parse_int(cell("min_qty"), "min qty", readings["min_qty"]) if cell("min_qty") else None
            cost = _parse_cost(cell("unit_cost"), readings["unit_cost"]) if cell("unit_cost") else None
            base, series = normalize_catalog_number(raw_cat)
            result.items.append(StoreroomItem(
                catalog_number=base, raw_catalog_number=raw_cat, series=series,
                description=cell("description") or None,
                manufacturer=canonical_manufacturer(cell("manufacturer")),
                qty_on_hand=qty, bin_location=cell("bin_location") or None,
                min_qty=min_qty, unit_cost=cost))
        except ValueError as exc:
            result.rejected.append(RejectedRow(row_number, str(exc), raw))
    return result


MatchType = Literal["exact", "series_mismatch", "no_spare"]


@dataclass
class Match:
    device_name: str
    catalog_number: str
    series: Optional[str]
    match_type: MatchType
    qty_available: int = 0                       # usable spares (exact matches only)
    bins: list[str] = field(default_factory=list)
    # series_mismatch only: stock of the same base number in a different series.
    # Never a spare; listed so a human can check compatibility.
    mismatch_series: list[Optional[str]] = field(default_factory=list)
    mismatch_qty: int = 0
    mismatch_bins: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _bins(items: Iterable[StoreroomItem]) -> list[str]:
    return sorted({i.bin_location for i in items if i.bin_location})


def _vendor_conflict(device: Device, item: StoreroomItem) -> bool:
    dv = canonical_manufacturer(device.vendor)
    iv = item.manufacturer
    known = set(_MANUFACTURERS.values())
    return bool(dv in known and iv in known and dv != iv)


def match_installed_base(devices: Iterable[Device], items: Iterable[StoreroomItem]) -> list[Match]:
    """Match each device against stock. One Match per device, in input order.

    exact           same base catalog number and same series, qty > 0
    series_mismatch stock exists for the base number but only in other series
                    (or the series is missing on one side); flagged, not a spare
    no_spare        no stock of the part (zero-quantity rows count as none)
    """
    # Group in-stock items by base number once (input order kept), instead of scanning every item
    # for every device: 300 devices x 5,000 items was 1.5M comparisons per call (brief 45).
    in_stock: dict[str, list[StoreroomItem]] = {}
    for i in items:
        if i.qty_on_hand > 0:
            in_stock.setdefault(i.catalog_number, []).append(i)
    known = set(_MANUFACTURERS.values())
    matches: list[Match] = []
    for dev in devices:
        base, series = dev.catalog_number, dev.series
        dv = canonical_manufacturer(dev.vendor)  # _vendor_conflict, with the device side hoisted
        same_base = [i for i in in_stock.get(base, ())
                     if not (dv in known and i.manufacturer in known and dv != i.manufacturer)]
        exact = [i for i in same_base if i.series == series]
        other = [i for i in same_base if i.series != series]
        if exact:
            matches.append(Match(dev.name, base, series, "exact",
                                 qty_available=sum(i.qty_on_hand for i in exact),
                                 bins=_bins(exact)))
        elif other:
            matches.append(Match(dev.name, base, series, "series_mismatch",
                                 mismatch_series=sorted({i.series for i in other},
                                                        key=lambda s: s or ""),
                                 mismatch_qty=sum(i.qty_on_hand for i in other),
                                 mismatch_bins=_bins(other)))
        else:
            matches.append(Match(dev.name, base, series, "no_spare"))
    return matches
