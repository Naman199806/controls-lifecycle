"""Pilot report model (one page for the plant manager): baseline vs pilot and the results a person confirmed.

``build_pilot_report`` is pure: no clock, no I/O, no LLM. Unconfirmed results never reach the report. Given a
``rules.impact`` result (brief 140) the comparison rows and the money line come from it: MTTR, repeat stops and
downtime minutes per month, the 30 days before the pilot against its first 30 days. Without one (older callers)
they fall back to the ``rules.line_health`` work-order KPIs.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping, Optional, Sequence

from rules import impact as im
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
    downtime_cost_change: Optional[int]   # impact: -(value per month); else change in downtime hours x the rate
    results: tuple[ResultRow, ...]        # confirmed only
    window_days: int = lh.WINDOW_DAYS
    baseline_window: Optional[tuple[str, str]] = None   # ISO dates the baseline covers, when captured with them
    now_window: Optional[tuple[str, str]] = None        # ISO dates "now" covers
    impact: Optional[im.ImpactResult] = None
    live_check: Optional[tuple[str, ...]] = None    # our live numbers beside the plant's (brief 369), as sentences


_KPIS = (("downtime_hours", "Downtime hours"), ("mttr_hours", "MTTR (hours)"),
         ("repeat_faults", "Repeat faults"))


def _num(v: Any) -> Optional[float]:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


IMPACT_ROWS = (("mttr_minutes", "MTTR (minutes)"),
               ("repeat_stops", f"Repeat stops (same fault, same machine, within {im.REPEAT_DAYS} days)"),
               ("downtime_minutes_per_month", f"Downtime minutes per {im.DAYS_PER_MONTH} days"))


def impact_rows(r: im.ImpactResult) -> tuple[KpiRow, ...]:
    """Baseline window against pilot window, every value straight from ``rules.impact``."""
    pairs = {"mttr_minutes": (r.baseline.mttr_minutes, r.pilot.mttr_minutes),
             "repeat_stops": (float(r.baseline.repeat_stops), float(r.pilot.repeat_stops)),
             "downtime_minutes_per_month": (r.baseline.downtime_minutes_per_month,
                                            r.pilot.downtime_minutes_per_month)}
    out = []
    for key, label in IMPACT_ROWS:
        b, n = pairs[key]
        out.append(KpiRow(key=key, label=label, baseline=b, now=n,
                          change=im.round_half(n - b) if b is not None and n is not None else None))
    return tuple(out)


def impact_cost_change(r: im.ImpactResult) -> Optional[int]:
    """Negative is money recovered per month (``rules.impact`` dollars); None without a comparison."""
    return None if r.dollars_per_month is None else int(-r.dollars_per_month) + 0


def build_pilot_report(*, line: str, plant: str, company: str, start_date: date, goals: Sequence[str],
                       cost_per_hour: float, cost_source: str, baseline: Mapping[str, Any], now: lh.Kpis,
                       results: Sequence[ResultRow], headline: str, report_date: date,
                       impact: Optional[im.ImpactResult] = None) -> PilotReport:
    confirmed = tuple(sorted((r for r in results if r.confirmed),
                             key=lambda r: (r.confirmed_on or date.min, r.kind, r.summary)))
    common = dict(line=line, plant=plant, company=company, start_date=start_date, report_date=report_date,
                  goals=tuple(goals), cost_per_hour=float(cost_per_hour), cost_source=cost_source, headline=headline,
                  results=confirmed)
    if impact is not None:
        return PilotReport(**common, kpis=impact_rows(impact), downtime_cost_change=impact_cost_change(impact),
                           window_days=impact.pilot.days, impact=impact)
    rows = []
    for key, label in _KPIS:
        b, n = _num(baseline.get(key)), _num(getattr(now, key))
        change = round(n - b, 2) if b is not None and n is not None else None
        rows.append(KpiRow(key=key, label=label, baseline=b, now=n, change=change))
    dt = rows[0].change
    return PilotReport(**common, kpis=tuple(rows),
                       downtime_cost_change=int(round(dt * cost_per_hour)) if dt is not None else None,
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


__all__ = ["IMPACT_ROWS", "RESULT_LABELS", "KpiRow", "impact_cost_change", "impact_rows", "PilotReport", "ResultRow", "build_pilot_report", "health_filename"]
