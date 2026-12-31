"""A storeroom / spares sheet as it is (brief 118).

Any CSV / XLSX with a part-number column and, usually, an on-hand column. Catalog numbers go through
``normalize_catalog_number``. When the installed catalog numbers are known, a sheet number that differs
from one of them only in spaces, dashes, dots or slashes ("1756 IB16", "1756.IB16") is read as that
installed number (rule ``loose``) so the spare is found; the raw text is kept. Blank or "-" quantities are
unknown, never zero, and a row with an unknown quantity is not counted as a spare on the shelf.
The same part on several rows (two bins) is kept as separate rows; ``match_installed_base`` adds them up.

Read-only: nothing is written back to the storeroom system.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from parser.core.reading import decide_numbers
from parser.core.catalog import normalize_catalog_number
from parser.inventory.storeroom import StoreroomParseError

from .columns import SPARES_FIELDS, header_hits, map_columns
from .normalise import clean_cell, parse_quantity
from .table import MessyLimitError, MessyParseError, read_table
from .workorders import RowIssue

MIN_HEADER_HITS = 2


class MessySparesParseError(StoreroomParseError, MessyParseError):
    """A spares sheet we cannot read at all (the storeroom importer's documented code, PARSER_STOREROOM_INVALID)."""


def loose_key(catalog_number: str) -> str:
    """Letters and digits only, upper case: "1756 ib16" and "1756-IB16" have the same key."""
    return re.sub(r"[^A-Z0-9]", "", catalog_number.upper())


@dataclass(frozen=True)
class MessySpare:
    source_row: int
    catalog_number: str                # normalised base number (as installed, when the loose rule applied)
    series: Optional[str]
    raw_catalog_number: str
    qty_on_hand: Optional[int]         # None: unknown
    description: Optional[str]
    manufacturer: Optional[str]
    bin_location: Optional[str]
    rule: str = "exact"                # exact | loose


@dataclass
class MessySpares:
    filename: str
    file_type: str
    sheet: Optional[str]
    header_row: int
    columns: dict[str, str]
    missing_fields: list[str]
    items: list[MessySpare] = field(default_factory=list)
    issues: list[RowIssue] = field(default_factory=list)
    junk_rows: list[int] = field(default_factory=list)
    duplicate_rows: list[int] = field(default_factory=list)
    merged_cells: int = 0

    def summary(self) -> dict[str, Any]:
        return {"filename": self.filename, "file_type": self.file_type, "sheet": self.sheet,
                "header_row": self.header_row, "columns": dict(self.columns),
                "missing_fields": list(self.missing_fields), "rows_used": len(self.items),
                "rows_left_out": sum(1 for i in self.issues if not i.kept), "junk_rows": len(self.junk_rows),
                "duplicate_rows": len(self.duplicate_rows), "merged_cells": self.merged_cells,
                "unknown_qty": sum(1 for i in self.items if i.qty_on_hand is None),
                "loose_matches": sum(1 for i in self.items if i.rule == "loose")}

    def storeroom_items(self) -> list[Any]:
        """As ``parser.StoreroomItem`` rows for ``match_installed_base`` (unknown quantities count 0)."""
        from parser.inventory.storeroom import StoreroomItem

        return [StoreroomItem(catalog_number=i.catalog_number, raw_catalog_number=i.raw_catalog_number,
                              series=i.series, description=i.description, manufacturer=i.manufacturer,
                              qty_on_hand=i.qty_on_hand or 0, bin_location=i.bin_location, min_qty=None,
                              unit_cost=None) for i in self.items]


def read_messy_spares(data: bytes, filename: str = "spares", *,
                      installed: Iterable[str] = ()) -> MessySpares:
    """Read a spares sheet. ``installed``: base catalog numbers on the line, for the loose rule."""
    try:
        t = read_table(data, filename, hits=header_hits(SPARES_FIELDS), min_hits=MIN_HEADER_HITS)
    except MessyLimitError:
        raise
    except MessyParseError as exc:
        raise MessySparesParseError(str(exc), details=exc.details) from None
    cols = map_columns(t.headers, SPARES_FIELDS)
    if "catalog_number" not in cols:
        raise MessySparesParseError("the spares sheet has no part-number column we recognise (for example 'Part number', "
                              "'Catalog #', 'Mfr part')", details={"headers": t.headers[:50]})
    by_loose = {}
    for c in sorted(set(installed)):
        by_loose.setdefault(loose_key(c), c)
    out = MessySpares(filename=filename, file_type=t.file_type, sheet=t.sheet, header_row=t.header_row,
                      columns=cols, missing_fields=[f for f in SPARES_FIELDS if f not in cols],
                      junk_rows=list(t.junk_rows), duplicate_rows=list(t.duplicate_rows),
                      merged_cells=t.merged_cells)
    mark = None
    if "qty" in cols:
        reading = decide_numbers([clean_cell(r.cells.get(cols["qty"])) for r in t.rows])
        mark = reading.decimal if reading.source == "column" else None
    for r in t.rows:
        raw = clean_cell(r.cells.get(cols["catalog_number"]))
        if not raw:
            out.issues.append(RowIssue(r.source_row, "catalog_number", "no part number", kept=False))
            continue
        base, series = normalize_catalog_number(raw)
        rule = "exact"
        if base not in by_loose.values() and loose_key(base) in by_loose:
            base, rule = by_loose[loose_key(base)], "loose"
        qty = None
        if "qty" in cols:
            q = parse_quantity(r.cells.get(cols["qty"]), decimal=mark)
            qty = q.qty
            if q.rule == "unreadable":
                out.issues.append(RowIssue(r.source_row, "qty", q.problem or "unreadable", kept=True))

        def txt(k: str) -> Optional[str]:
            return clean_cell(r.cells.get(cols[k]))[:200] or None if k in cols else None

        out.items.append(MessySpare(source_row=r.source_row, catalog_number=base, series=series,
                                    raw_catalog_number=raw, qty_on_hand=qty, description=txt("description"),
                                    manufacturer=txt("manufacturer"), bin_location=txt("bin"), rule=rule))
    return out


__all__ = ["MessySpare", "MessySpares", "MessySparesParseError", "loose_key", "read_messy_spares"]
