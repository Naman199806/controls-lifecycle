"""Work-order types and errors shared by the CSV importer and the matcher."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Literal, Optional

from parser.core.errors import AppError
from parser.core.reading import ColumnNote

WorkOrderType = Literal["corrective", "preventive", "inspection", "other"]


class WorkOrderParseError(AppError, ValueError):
    """The file cannot be read as a work-order export at all (row problems go to `rejected`)."""
    code = "PARSER_WORKORDERS_INVALID"


class WorkOrderLimitError(WorkOrderParseError):
    """The file has more data rows than one import accepts (same code; details.max_rows says why)."""


@dataclass(frozen=True)
class WorkOrder:
    """One CMMS work order, normalised. Times are UTC. Read from an export; never written back."""
    external_id: str
    opened_at: datetime
    closed_at: Optional[datetime]
    asset_ref: Optional[str]          # machine / asset / equipment name as the CMMS knows it
    part_ref: Optional[str]           # normalised base catalog number (normalize_catalog_number)
    description: Optional[str]
    failure_code: Optional[str]
    downtime_minutes: Optional[int]
    type: WorkOrderType
    source_row: int                   # 1-based line in the file (header is row 1): provenance
    part_series: Optional[str] = None
    raw_part_ref: Optional[str] = None

    @property
    def is_failure(self) -> bool:
        """Corrective work, or any non-preventive order that carries a failure code."""
        return self.type == "corrective" or (bool(self.failure_code) and self.type != "preventive")

    def to_dict(self) -> dict:
        d = asdict(self)
        d["opened_at"] = self.opened_at.isoformat()
        d["closed_at"] = self.closed_at.isoformat() if self.closed_at else None
        return d


@dataclass(frozen=True)
class RejectedRow:
    row_number: int                   # 1-based line in the file; header is row 1
    reason: str
    raw: dict[str, str]


@dataclass
class WorkOrderResult:
    format: str                                       # maximo | sap_pm | fiix | generic
    headers: list[str]
    column_map: dict[str, str]                        # field -> header used
    orders: list[WorkOrder] = field(default_factory=list)
    rejected: list[RejectedRow] = field(default_factory=list)
    raw_rows: list[tuple[int, dict[str, str]]] = field(default_factory=list)
    readings: list[ColumnNote] = field(default_factory=list)  # columns that read both ways (brief 394)

    @property
    def total_rows(self) -> int:
        """Non-blank data rows read: always len(orders) + len(rejected)."""
        return len(self.raw_rows)

    def preview(self, n: int = 20) -> list[dict[str, str | int]]:
        """The first `n` data rows as read, for an import preview."""
        return [{"row_number": row, **raw} for row, raw in self.raw_rows[:n]]
