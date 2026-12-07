"""RiskReport: plain dataclasses, the one shape every renderer (xlsx, pdf, json) reads.

Nothing here computes; see ``build.py``. ``to_dict`` gives a JSON-safe dict (dates as ISO strings).
"""
from __future__ import annotations

from dataclasses import dataclass, field, fields, is_dataclass
from datetime import date
from typing import Any, Literal, Optional

Scope = Literal["plant", "machine"]
VerdictResult = Literal["compatible", "not_compatible", "needs_review"]

LIFECYCLE_LABELS = {
    "active": "Active",
    "active_mature": "Active Mature",
    "end_of_life": "End of Life",
    "discontinued": "Discontinued",
    "unknown": "Unknown",
}
VERDICT_LABELS = {
    "compatible": "Compatible",
    "not_compatible": "Not compatible",
    "needs_review": "Needs review",
}
NOT_CHECKED = "Not checked yet"


@dataclass(frozen=True)
class LifecycleFact:
    """A device's lifecycle status with where it came from and when it was checked."""
    status: str
    source_url: Optional[str] = None
    checked_on: Optional[date] = None
    description: Optional[str] = None

    @classmethod
    def unknown(cls) -> "LifecycleFact":
        return cls(status="unknown")

    @property
    def label(self) -> str:
        return LIFECYCLE_LABELS.get(self.status, self.status)

    @property
    def source_label(self) -> str:
        return self.source_url or NOT_CHECKED


@dataclass(frozen=True)
class Cover:
    company: str
    scope: Scope
    scope_name: str
    plant_name: str
    report_date: date
    title: str = "Lifecycle risk report"
    generated_by: str = "Racklore"


@dataclass(frozen=True)
class Summary:
    devices: int
    end_of_life: int
    discontinued: int
    no_spare: int
    top_risk_score: int
    top_risk_band: str
    spares_checked: bool
    machines: int


@dataclass(frozen=True)
class CitationRow:
    rule_id: str
    source_url: str
    source_note: str
    synthetic: bool = False


@dataclass(frozen=True)
class CandidateRow:
    """A documented successor, shown only with the rules engine's verdict and the rules it cites."""
    catalog_number: str
    verdict: VerdictResult
    reasons: tuple[str, ...]
    citations: tuple[CitationRow, ...]

    @property
    def verdict_label(self) -> str:
        return f"Rule verdict: {VERDICT_LABELS[self.verdict]}"


@dataclass(frozen=True)
class FactorRow:
    name: str
    points: int
    reason: str


@dataclass(frozen=True)
class DeviceRow:
    device_name: str
    catalog_number: str          # display form, series included ("1756-ENBT/A")
    description: Optional[str]
    vendor: str
    machine: str
    line: str
    slot: Optional[int]
    lifecycle: LifecycleFact
    spares_on_shelf: Optional[int]  # exact usable spares; None when no storeroom was checked
    spare_note: str
    risk_score: int
    risk_band: str
    factors: tuple[FactorRow, ...]
    candidates: tuple[CandidateRow, ...] = ()


@dataclass(frozen=True)
class MethodNote:
    weights_version: str
    bands: dict[str, int]
    paragraphs: tuple[str, ...]


@dataclass(frozen=True)
class SourceRow:
    kind: Literal["lifecycle", "rule", "weights"]
    reference: str
    url: Optional[str]
    note: str
    checked_on: Optional[date] = None


@dataclass(frozen=True)
class RiskReport:
    cover: Cover
    summary: Summary
    devices: tuple[DeviceRow, ...]
    method: MethodNote
    sources: tuple[SourceRow, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return _jsonable(self)


def _jsonable(obj: Any) -> Any:
    if is_dataclass(obj) and not isinstance(obj, type):
        out = {f.name: _jsonable(getattr(obj, f.name)) for f in fields(obj)}
        # derived labels the web and json clients would otherwise re-implement
        if isinstance(obj, LifecycleFact):
            out["label"], out["source_label"] = obj.label, obj.source_label
        if isinstance(obj, CandidateRow):
            out["verdict_label"] = obj.verdict_label
        return out
    if isinstance(obj, (list, tuple)):
        return [_jsonable(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, date):
        return obj.isoformat()
    return obj


__all__ = [
    "LIFECYCLE_LABELS", "NOT_CHECKED", "VERDICT_LABELS", "CandidateRow", "CitationRow", "Cover",
    "DeviceRow", "FactorRow", "LifecycleFact", "MethodNote", "RiskReport", "Scope", "SourceRow", "Summary",
]
