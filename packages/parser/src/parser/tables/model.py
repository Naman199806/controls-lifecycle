"""Types for any table (brief 145): a sheet as read, the rows we kept and every row we skipped, with why."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from parser.mes.model import MesParseError


class TableParseError(MesParseError):
    """The upload cannot be read as a table at all (no header row, damaged workbook, old .xls, empty).
    Row problems never raise: they are skipped and counted. Same documented code as the MES reader
    (``PARSER_MES_INVALID``: a stop log or production counts we cannot read); a code of its own is proposed in
    the PR's integration notes (docs/error-codes.md is lead-owned)."""


class TableLimitError(TableParseError):
    """Over the size, row, column or sheet limit (same code; ``details.limit`` / ``details.limit_bytes``
    say which). The API answers 413."""


#: Why a row of the file did not become a data row. Fixed codes; the text is for people.
SKIP_REASONS: dict[str, str] = {
    "above_header": "title or export information above the header",
    "blank": "blank line",
    "note": "a line with a single value (page footer, 'End of report', row count)",
    "separator": "a separator line (dashes or borders)",
    "repeated_header": "the header repeated (page break in a printed export)",
    "totals": "a totals or subtotal row",
    "duplicate": "the same values as an earlier row",
}


@dataclass(frozen=True)
class SkippedRow:
    row: int                    # 1-based row in the file / sheet
    code: str                   # a key of SKIP_REASONS
    detail: Optional[str] = None  # e.g. "same as row 6", the totals label

    @property
    def reason(self) -> str:
        base = SKIP_REASONS.get(self.code, self.code)
        return f"{base} ({self.detail})" if self.detail else base


@dataclass(frozen=True)
class DataRow:
    source_row: int             # 1-based row in the file / sheet: provenance for every stored record
    cells: tuple[Any, ...]      # one value per header (text from CSV / pasted text; typed values from XLSX)


@dataclass
class AnyTable:
    """One sheet (or the one table of a CSV / pasted result) with its header found."""
    source: str                 # csv | xlsx | text
    sheet: Optional[str]
    header_rows: tuple[int, ...]  # 1-based rows that made the header: two when a merged header was combined
    headers: list[str]
    rows: list[DataRow] = field(default_factory=list)
    skipped: list[SkippedRow] = field(default_factory=list)
    merged_cells: int = 0       # XLSX cells filled from a merged range
    layout: Optional[str] = None  # delimiter name / "fixed width" / "xlsx"
    encoding: Optional[str] = None

    def column(self, index: int) -> list[Any]:
        return [r.cells[index] if index < len(r.cells) else None for r in self.rows]

    @property
    def merged_header(self) -> bool:
        return len(self.header_rows) > 1


@dataclass
class AnyTableFile:
    """Everything readable in one upload: one table per sheet that has a header row."""
    filename: str
    file_type: str              # csv | xlsx | text
    tables: list[AnyTable] = field(default_factory=list)
    unreadable_sheets: list[tuple[str, str]] = field(default_factory=list)   # (sheet, why)

    def sheet(self, name: Optional[str]) -> AnyTable:
        """The named sheet, or the one with the most data rows when no name is given."""
        if name:
            for t in self.tables:
                if t.sheet == name:
                    return t
            raise TableParseError(f"no sheet named {name!r} with a header row",
                                  details={"sheet": name, "sheets": [t.sheet for t in self.tables]})
        return max(self.tables, key=lambda t: len(t.rows))


__all__ = ["AnyTable", "AnyTableFile", "DataRow", "SKIP_REASONS", "SkippedRow", "TableLimitError",
           "TableParseError"]
