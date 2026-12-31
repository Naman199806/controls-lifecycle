"""MES export types: downtime events and production runs (counts per shift). Read-only copies."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional

from parser.core.reading import ColumnNote

from parser.core.errors import AppError

Kind = Literal["downtime", "production"]
KINDS: tuple[Kind, ...] = ("downtime", "production")


class MesParseError(AppError, ValueError):
    """The file cannot be read as an MES export at all (row problems go to `rejected`)."""
    code = "PARSER_MES_INVALID"


class MesLimitError(MesParseError):
    """More data rows than one import accepts (same code; details.max_rows says why)."""


@dataclass(frozen=True)
class DowntimeEvent:
    """One stop of a machine or line. Times are UTC.

    Stop class (brief 163): `planned` says whether the stop was planned; `oee_loss` whether OEE counts it as lost
    time. Most stops are one or the other (planned and not a loss, or unplanned and a loss: the default,
    `oee_loss = not planned`), but exports such as Evocon also have "Planned - Included in OEE" (cleaning,
    changeovers): planned, and still an OEE loss. Unplanned downtime and impact keep using `planned`."""
    start: datetime
    end: datetime
    machine_ref: Optional[str]
    line_ref: Optional[str]
    reason_code: Optional[str]
    reason_text: Optional[str]
    planned: bool
    source_row: int                   # 1-based line in the file (header is row 1)
    oee_loss: Optional[bool] = None   # None -> not planned (set in __post_init__, so always a bool after)
    reason_group: Optional[str] = None    # the export's reason category ("Stop group"), kept as read
    product: Optional[str] = None         # the product running ("Product code"), kept as read

    def __post_init__(self) -> None:
        if self.oee_loss is None:
            object.__setattr__(self, "oee_loss", not self.planned)

    @property
    def duration_minutes(self) -> float:
        minutes = (self.end - self.start).total_seconds() / 60
        return int(minutes) if minutes == int(minutes) else round(minutes, 3)


@dataclass(frozen=True)
class ProductionRun:
    """Counts for one shift (or other period) of a line, or of one machine. Times are UTC."""
    start: datetime
    end: datetime
    shift: Optional[str]
    line_ref: Optional[str]
    machine_ref: Optional[str]
    good: int
    scrap: int
    ideal_cycle_seconds: float        # ideal time for one unit, at the machine's rated speed
    source_row: int
    # What the plant's own system reported for this period (0 to 1; performance may pass 1), when the export
    # carries it (brief 161). Never used to compute Racklore's KPIs: only shown beside them.
    plant_availability: Optional[float] = None
    plant_performance: Optional[float] = None
    plant_quality: Optional[float] = None
    plant_oee: Optional[float] = None
    ideal_cycle_basis: Optional[str] = None   # "rated" (a nameplate / standard) or "derived" (from plant numbers)

    @property
    def total(self) -> int:
        return self.good + self.scrap

    @property
    def planned_minutes(self) -> float:
        """Length of the period before any downtime is taken off."""
        minutes = (self.end - self.start).total_seconds() / 60
        return int(minutes) if minutes == int(minutes) else round(minutes, 3)


@dataclass(frozen=True)
class RejectedRow:
    row_number: int
    reason: str
    raw: dict[str, str]


@dataclass(frozen=True)
class RowWarning:
    """A row that was imported, but with something a person should know (brief 161)."""
    row_number: int
    message: str


@dataclass
class MesResult:
    kind: Kind
    file_type: str                                    # csv | xlsx
    format: str                                       # generic (header synonyms + optional mapping)
    headers: list[str]
    column_map: dict[str, str]                        # field -> header used
    day_first: bool
    events: list[DowntimeEvent] = field(default_factory=list)
    runs: list[ProductionRun] = field(default_factory=list)
    rejected: list[RejectedRow] = field(default_factory=list)
    warnings: list[RowWarning] = field(default_factory=list)
    raw_rows: list[tuple[int, dict[str, str]]] = field(default_factory=list)
    readings: list[ColumnNote] = field(default_factory=list)  # columns that read both ways (brief 394)

    @property
    def total_rows(self) -> int:
        """Non-blank data rows read: always len(events or runs) + len(rejected)."""
        return len(self.raw_rows)

    @property
    def valid_rows(self) -> int:
        return len(self.events) + len(self.runs)

    def preview(self, n: int = 20) -> list[dict[str, str | int]]:
        return [{"row_number": row, **raw} for row, raw in self.raw_rows[:n]]
