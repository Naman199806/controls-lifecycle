"""Process-parameter types and errors shared by the CSV importers and the downsampler."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional

from parser.core.reading import ColumnNote

from parser.core.errors import AppError

Layout = Literal["wide", "long"]


class ProcessParseError(AppError, ValueError):
    """The file cannot be read as a process-data export at all (cell problems go to `rejected`)."""
    code = "PARSER_PROCESS_INVALID"


class ProcessLimitError(ProcessParseError):
    """Too many rows, parameters or samples for one import (same code; details say which cap)."""


@dataclass(frozen=True)
class Sample:
    ts: datetime                      # UTC
    value: float
    source_row: int                   # 1-based line in the file (header is row 1): provenance


@dataclass
class ParameterSeries:
    name: str
    unit: Optional[str]
    column: str                       # the header (wide) or tag (long) it came from
    samples: list[Sample] = field(default_factory=list)


@dataclass(frozen=True)
class RejectedCell:
    row_number: int                   # 1-based line in the file; header is row 1
    column: str
    reason: str


@dataclass
class ProcessImport:
    layout: Layout
    headers: list[str]
    timestamp_column: str
    parameters: dict[str, ParameterSeries] = field(default_factory=dict)
    rejected: list[RejectedCell] = field(default_factory=list)
    total_rows: int = 0               # non-blank data rows read
    readings: list[ColumnNote] = field(default_factory=list)  # columns that read both ways (brief 394)

    @property
    def sample_count(self) -> int:
        return sum(len(p.samples) for p in self.parameters.values())


@dataclass(frozen=True)
class SpecLimit:
    """Spec limits for one parameter, from a spec CSV. Engineering units as given."""
    parameter: str
    unit: Optional[str]
    target: Optional[float]
    lsl: Optional[float]
    usl: Optional[float]
    source_row: int


@dataclass(frozen=True)
class RejectedRow:
    row_number: int
    reason: str


@dataclass
class SpecImport:
    specs: list[SpecLimit] = field(default_factory=list)
    rejected: list[RejectedRow] = field(default_factory=list)


def check_limits(lsl: Optional[float], usl: Optional[float], target: Optional[float]) -> None:
    """Raise ValueError (plain words) unless the limits make sense together."""
    if lsl is None and usl is None:
        raise ValueError("give at least one of LSL or USL")
    if lsl is not None and usl is not None and not lsl < usl:
        raise ValueError(f"LSL {lsl:g} must be below USL {usl:g}")
    if target is not None and ((lsl is not None and target < lsl) or (usl is not None and target > usl)):
        raise ValueError(f"target {target:g} is outside the spec limits")
