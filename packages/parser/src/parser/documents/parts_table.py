"""Spare-parts tables in manual text -> part rows, by fixed rules. No LLM.

A table starts at a header line whose cells (split on runs of 2+ spaces, the way a layout text
extraction keeps columns apart) name a part-number column and a description column; quantity,
manufacturer and position columns are optional. Each following line with the same number of
cells and a valid part number becomes a row, citing its page, line number and the exact line.

Lines the rules cannot read (wrapped rows, merged columns, parts named in running text) are
returned as ``candidates`` for a person or the AI to look at. They are never guessed here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

from parser.core.catalog import normalize_catalog_number
from parser.documents.pdf import PdfPage

MAX_CANDIDATES = 400
_END_AFTER_MISSES = 3    # this many unreadable lines in a row (without a part-like token) close a table

_CELL_SPLIT = re.compile(r"\s{2,}|\t+")
_CELL = re.compile(r"\S+(?: \S+)*")      # a run of text with single spaces inside: one cell
_ALIGN_SLACK = 2                         # a cell may start this many characters left of its column
# A printed part / catalog / order number: starts alphanumeric, may hold - . / and single spaces
# (Siemens "6ES7 315-2AH14-0AB0"), has at least one digit, 2-40 characters.
_PART_NO = re.compile(r"^(?=.*\d)[A-Za-z0-9](?:[A-Za-z0-9\-./]| (?=[A-Za-z0-9]))*$")
# A token mixing letters/digits that looks like it could be a part number (for candidates).
_PARTISH = re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z0-9\-./]*\d)(?=[A-Za-z0-9\-./]*[A-Za-z])"
                      r"[A-Za-z0-9][A-Za-z0-9\-./]{3,}(?![A-Za-z0-9])")
_NUMERIC_ID = re.compile(r"(?<![A-Za-z0-9.])\d{5,}(?:[-/]\d+)*(?![A-Za-z0-9])")
_PARTS_PAGE = re.compile(r"spare|parts?\b|part\s*no|replacement|wear|order\s*(?:no|code|number)|ersatzteil",
                         re.IGNORECASE)
_QTY = re.compile(r"^(\d{1,5})(?:\s*(?:pcs?|pc\.|ea|x|st|stk)\.?)?$", re.IGNORECASE)

# Header cell (letters and digits only, lower case) -> field. Order of fields matters only for
# ties; each header cell maps to at most one field.
HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "part_number": ("partno", "partnumber", "partnum", "part", "pn", "catalogno", "catalognumber", "catno",
                    "catalog", "cat", "orderno", "ordernumber", "ordercode", "orderingcode", "articleno",
                    "articlenumber", "artnr", "artno", "bestellnr", "bestellnummer", "mfrpartno",
                    "mfrpartnumber", "manufacturerpartno", "manufacturerpartnumber", "sparepartno",
                    "sparepartnumber", "typeno", "typenumber", "model", "modelno", "itemcode", "code"),
    "description": ("description", "desc", "designation", "partdescription", "itemdescription",
                    "name", "partname", "benennung", "bezeichnung", "component"),
    "quantity": ("qty", "quantity", "qtyrequired", "recqty", "recommendedqty", "recommended",
                 "spareqty", "qtyinstalled", "pcs", "menge", "anzahl", "count"),
    "manufacturer": ("manufacturer", "mfr", "mfg", "make", "vendor", "brand", "supplier", "hersteller"),
    "position": ("item", "itemno", "pos", "position", "ref", "refno", "no", "nr", "index", "fig",
                 "figno", "callout"),
}
_ALIAS_TO_FIELD = {a: f for f, aliases in HEADER_ALIASES.items() for a in aliases}

# Manufacturer spellings -> full names (Source: vendors' own company names).
_MANUFACTURERS = {
    "rockwell": "Rockwell Automation", "rockwellautomation": "Rockwell Automation",
    "allenbradley": "Rockwell Automation", "ab": "Rockwell Automation",
    "siemens": "Siemens", "siemensag": "Siemens",
    "mitsubishi": "Mitsubishi Electric", "mitsubishielectric": "Mitsubishi Electric",
    "festo": "Festo", "smc": "SMC", "schneider": "Schneider Electric",
    "schneiderelectric": "Schneider Electric", "telemecanique": "Schneider Electric",
    "abb": "ABB", "omron": "Omron", "keyence": "Keyence", "sick": "SICK", "pilz": "Pilz",
    "phoenixcontact": "Phoenix Contact", "phoenix": "Phoenix Contact", "parker": "Parker Hannifin",
    "parkerhannifin": "Parker Hannifin", "bosch": "Bosch Rexroth", "boschrexroth": "Bosch Rexroth",
    "rexroth": "Bosch Rexroth", "fanuc": "FANUC", "yaskawa": "Yaskawa", "danfoss": "Danfoss",
    "skf": "SKF", "ifm": "ifm electronic", "ifmelectronic": "ifm electronic", "balluff": "Balluff",
    "turck": "Turck", "beckhoff": "Beckhoff", "lenze": "Lenze", "sew": "SEW-Eurodrive",
    "seweurodrive": "SEW-Eurodrive", "weidmuller": "Weidmüller", "weidmüller": "Weidmüller",
}


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9ü]", "", s.lower())


def canonical_manufacturer(name: Optional[str]) -> Optional[str]:
    """Known spellings -> full vendor name; unknown names pass through trimmed; blank -> None."""
    if not name or not name.strip():
        return None
    return _MANUFACTURERS.get(_key(name), " ".join(name.split()))


def is_part_number(raw: str) -> bool:
    s = raw.strip()
    return 2 <= len(s) <= 40 and bool(_PART_NO.match(s))


def parse_quantity(raw: Optional[str]) -> Optional[int]:
    """'2', '2 pcs', '1 ea' -> int. Blank -> None. Anything else -> ValueError."""
    if raw is None or not raw.strip() or raw.strip() in ("-", "–"):
        return None
    m = _QTY.match(raw.strip())
    if not m:
        raise ValueError(f"not a quantity: {raw!r}")
    return int(m.group(1))


def cells(line: str) -> list[str]:
    return [c for c in _CELL_SPLIT.split(line.strip()) if c]


def collapse(text: str) -> str:
    return " ".join(text.split())


@dataclass(frozen=True)
class PartRow:
    part_number: str                 # as printed
    catalog_number: str              # normalize_catalog_number base
    series: Optional[str]
    description: Optional[str]
    quantity: Optional[int]
    manufacturer: Optional[str]      # full name when the table names one, else None
    page: int
    line: int
    quote: str                       # the exact extracted line the row came from
    origin: str = "rule"             # "rule" (this module) or "ai" (ai.features.manual_parts)

    def key(self) -> tuple[str, Optional[str], int]:
        return (self.catalog_number, self.series, self.page)


@dataclass(frozen=True)
class CandidateLine:
    page: int
    line: int
    text: str
    reason: str                      # why the rules left it: "unparsed_table_row" | "parts_page_text"


@dataclass(frozen=True)
class TableHeader:
    page: int
    line: int
    columns: tuple[Optional[str], ...]   # field per column (None = ignored column)
    starts: tuple[int, ...] = ()         # character offset where each column starts in the line


@dataclass
class PartsExtraction:
    rows: list[PartRow] = field(default_factory=list)
    candidates: list[CandidateLine] = field(default_factory=list)
    tables: list[TableHeader] = field(default_factory=list)
    candidates_truncated: bool = False


def _spans(line: str) -> list[tuple[int, str]]:
    return [(m.start(), m.group(0)) for m in _CELL.finditer(line.expandtabs(8))]


def detect_header(line: str) -> Optional[tuple[Optional[str], ...]]:
    """Field per column when ``line`` is a parts-table header, else None."""
    cs = [c for _, c in _spans(line)]
    if len(cs) < 2:
        return None
    cols: list[Optional[str]] = []
    seen: set[str] = set()
    for c in cs:
        f = _ALIAS_TO_FIELD.get(_key(c))
        if f in seen:
            f = None
        if f:
            seen.add(f)
        cols.append(f)
    if "part_number" not in seen or "description" not in seen:
        return None
    # A header is mostly header words: refuse lines where most cells are unknown text.
    if sum(1 for f in cols if f is None) > len(cols) // 2:
        return None
    return tuple(cols)


def _row(header: TableHeader, page: PdfPage, n: int, line: str) -> Optional[PartRow]:
    """Cells are matched to the header column they sit under (layout text keeps columns aligned),
    so blank cells are fine. Two cells under one column, or text left of the first column, fail."""
    vals: dict[str, str] = {}
    used: set[int] = set()
    for start, text in _spans(line):
        col = -1
        for i, cstart in enumerate(header.starts):
            if cstart <= start + _ALIGN_SLACK:
                col = i
        if col < 0 or col in used:
            return None
        used.add(col)
        f = header.columns[col]
        if f:
            vals[f] = text.strip()
    pn = vals.get("part_number", "")
    if not is_part_number(pn):
        return None
    try:
        qty = parse_quantity(vals.get("quantity"))
    except ValueError:
        return None
    base, series = normalize_catalog_number(pn)
    return PartRow(part_number=pn, catalog_number=base, series=series,
                   description=vals.get("description") or None, quantity=qty,
                   manufacturer=canonical_manufacturer(vals.get("manufacturer")),
                   page=page.number, line=n, quote=line)


def _partish(line: str) -> bool:
    return bool(_PARTISH.search(line) or _NUMERIC_ID.search(line))


def extract_parts(pages: Iterable[PdfPage], *, max_candidates: int = MAX_CANDIDATES) -> PartsExtraction:
    """Rows from every parts table (tables may continue onto the next page) plus leftover lines."""
    out = PartsExtraction()
    seen: set[tuple[str, Optional[str], int]] = set()
    header: Optional[TableHeader] = None   # open table; carried to the next page only if it starts with a row

    def candidate(page: int, n: int, text: str, reason: str) -> None:
        if len(out.candidates) >= max_candidates:
            out.candidates_truncated = True
            return
        out.candidates.append(CandidateLine(page, n, text.strip(), reason))

    for page in pages:
        parts_page = bool(_PARTS_PAGE.search(page.text))
        misses = 0
        carried = header is not None
        for n, line in enumerate(page.lines, start=1):
            if not line.strip():
                continue
            h = detect_header(line)
            if h is not None:
                header, misses, carried = TableHeader(page.number, n, h, tuple(s for s, _ in _spans(line))), 0, False
                out.tables.append(header)
                continue
            if header is not None:
                row = _row(header, page, n, line)
                if carried:
                    carried = False
                    if row is None:      # the new page does not continue the table
                        header = None
                if header is not None and row is not None:
                    misses = 0
                    if row.key() not in seen:
                        seen.add(row.key())
                        out.rows.append(row)
                    continue
            if header is not None:
                if _partish(line):
                    misses = 0
                    candidate(page.number, n, line, "unparsed_table_row")
                    continue
                misses += 1
                if misses >= _END_AFTER_MISSES:
                    header = None
                continue
            if parts_page and _partish(line) and len(line.split()) >= 2:
                candidate(page.number, n, line, "parts_page_text")
    return out


__all__ = ["CandidateLine", "HEADER_ALIASES", "MAX_CANDIDATES", "PartRow", "PartsExtraction", "TableHeader",
           "canonical_manufacturer", "cells", "collapse", "detect_header", "extract_parts", "is_part_number",
           "parse_quantity"]
