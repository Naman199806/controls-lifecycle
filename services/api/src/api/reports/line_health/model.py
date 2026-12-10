"""Pilot report model (one page for the plant manager): baseline vs now and the results a person confirmed.

``build_pilot_report`` is pure: no clock, no I/O, no LLM. Unconfirmed results never reach the report.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping, Optional, Sequence

from rules import line_health as lh

RESULT_LABELS = {"parts_found": "Parts found", "stop_avoided": "Stop avoided", "downtime_reduced": "Downtime reduced",
                 "repeat_fault_fixed": "Repeat fault fixed", "knowledge_added": "Knowledge added", "other": "Other"}


@dataclass(frozen=True)
class ResultRow:
    kind: str
    value: float
    unit: str
    summary: str
    confirmed: bool
    confirmed_on: Optional[date]
    evidence: tuple[str, ...]

    @property
    def label(self) -> str:
        return RESULT_LABELS.get(self.kind, self.kind)


@dataclass(frozen=True)
class KpiRow:
    key: str
    label: str
    baseline: Optional[float]
    now: Optional[float]
    change: Optional[float]            # now - baseline; negative is better for every KPI here


@dataclass(frozen=True)
class PilotReport:
    line: str
    plant: str
    company: str
    start_date: date
    report_date: date
    goals: tuple[str, ...]
    cost_per_hour: float
    cost_source: str
    headline: str
    kpis: tuple[KpiRow, ...]
    downtime_cost_change: Optional[int]   # change in downtime hours x the line's rate
    results: tuple[ResultRow, ...]        # confirmed only
    window_days: int = lh.WINDOW_DAYS
    baseline_window: Optional[tuple[str, str]] = None   # ISO dates the baseline covers, when captured with them
    now_window: Optional[tuple[str, str]] = None        # ISO dates "now" covers


_KPIS = (("downtime_hours", "Downtime hours"), ("mttr_hours", "MTTR (hours)"),
         ("repeat_faults", "Repeat faults"))


def _num(v: Any) -> Optional[float]:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def build_pilot_report(*, line: str, plant: str, company: str, start_date: date, goals: Sequence[str],
                       cost_per_hour: float, cost_source: str, baseline: Mapping[str, Any], now: lh.Kpis,
                       results: Sequence[ResultRow], headline: str, report_date: date) -> PilotReport:
    rows = []
    for key, label in _KPIS:
        b, n = _num(baseline.get(key)), _num(getattr(now, key))
        change = round(n - b, 2) if b is not None and n is not None else None
        rows.append(KpiRow(key=key, label=label, baseline=b, now=n, change=change))
    dt = rows[0].change
    confirmed = tuple(sorted((r for r in results if r.confirmed),
                             key=lambda r: (r.confirmed_on or date.min, r.kind, r.summary)))
    return PilotReport(line=line, plant=plant, company=company, start_date=start_date, report_date=report_date,
                       goals=tuple(goals), cost_per_hour=float(cost_per_hour), cost_source=cost_source,
                       headline=headline, kpis=tuple(rows),
                       downtime_cost_change=int(round(dt * cost_per_hour)) if dt is not None else None,
                       results=confirmed,
                       baseline_window=(str(baseline["since"]), str(baseline["until"]))
                       if baseline.get("since") and baseline.get("until") else None,
                       now_window=(now.since.isoformat(), now.until.isoformat()))


def _slug(text: Optional[str]) -> str:
    ascii_ = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_.lower()).strip("-")[:60].strip("-")


def health_filename(plant: str, line: str, report_date: date, ext: str, kind: str = "line-health") -> str:
    """``racklore-<kind>-<plant>-<line>-<yyyy-mm-dd>.<ext>``, ASCII only (safe in Content-Disposition)."""
    parts = [p for p in (_slug(plant), _slug(line)) if p] or ["line"]
    return f"racklore-{kind}-{'-'.join(parts)}-{report_date.isoformat()}.{ext}"


__all__ = ["RESULT_LABELS", "KpiRow", "PilotReport", "ResultRow", "build_pilot_report", "health_filename"]
