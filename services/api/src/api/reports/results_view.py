"""The Results page and its PDF (brief 184): the answer, the per-day picture, the fairness checks and the stops behind
every number, all taken from ``rules.impact`` (``impact-1``). Nothing here decides anything: it arranges the rule's
result. Read-only; no LLM.

``answer_sentence`` and ``build_view`` are pure (the web mirror lives in ``apps/web/features/impact/results-view.ts``);
``load_view`` reads the line's stops and work orders the same way ``reports.impact`` does.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Optional, Sequence

from pydantic import BaseModel, ConfigDict
from rules import impact
from rules.impact import ImpactResult, ImpactStop, round_half

MAX_STOPS = 500   # a bounded list: 2 windows of 30 days; more than this is cut, never silently (see ``stops_cut``)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class ResultDay(_Frozen):
    day: date
    window: Literal["baseline", "pilot"]
    minutes: float
    stops: int


class ResultStop(_Frozen):
    ref: str
    day: date
    started_at: datetime
    window: Literal["baseline", "pilot"]
    machine: Optional[str]
    reason: Optional[str]
    minutes: float
    href: Optional[str]


class ResultsView(_Frozen):
    plan_id: str
    plant_name: str
    line_name: Optional[str]
    sample: bool
    answer: str
    pilot_start: date
    impact: ImpactResult
    days: list[ResultDay]
    stops: list[ResultStop]
    stops_cut: int


def answer_sentence(r: ImpactResult, line_name: Optional[str]) -> str:
    """"Filler line 1 lost 191 fewer minutes in the pilot than in the 30 days before (29% less)": from impact-1 only."""
    if r.status != "ok" or r.recovered_minutes_per_month is None:
        return r.message
    name = (line_name or "The line").strip()
    base = r.baseline.downtime_minutes_per_month
    diff = r.recovered_minutes_per_month
    if diff == 0:
        return f"{name} lost the same downtime in the pilot as in the {r.baseline.days} days before."
    mins = f"{round_half(abs(diff), 0):,.0f}"
    word, rel = ("fewer", "less") if diff > 0 else ("more", "more")
    pct = f" ({round_half(abs(diff) / base * 100, 0):.0f}% {rel})" if base > 0 else ""
    per = "" if r.baseline.days == r.pilot.days == impact.DAYS_PER_MONTH else f" per {impact.DAYS_PER_MONTH} days"
    return f"{name} lost {mins} {word} minutes{per} in the pilot than in the {r.baseline.days} days before{pct}."


def select_stops(r: ImpactResult, stops: Sequence[ImpactStop], work_orders: Sequence[impact.ImpactWorkOrder]) -> list[ImpactStop]:
    """The records ``rules.impact`` counted for this result (its ``source``), never both."""
    if r.source == "stops":
        return list(stops)
    if r.source == "work_orders":
        return impact.stops_from_work_orders(work_orders)
    return []


def _day(t: datetime) -> date:
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).date()


def _win(r: ImpactResult, d: date) -> Optional[Literal["baseline", "pilot"]]:
    if r.baseline.start <= d <= r.baseline.end:
        return "baseline"
    if r.pilot.start <= d <= r.pilot.end:
        return "pilot"
    return None


def daily_series(r: ImpactResult, used: Sequence[ImpactStop]) -> list[ResultDay]:
    """Downtime minutes and stop count for every day of both windows, zero days included. Same rule as the totals:
    a stop belongs to the day it starts; a stop with no end is left out."""
    mins: dict[date, float] = {}
    cnt: dict[date, int] = {}
    for s in used:
        if s.end is None:
            continue
        m = (s.end - s.start).total_seconds() / 60.0
        d = _day(s.start)
        if m < 0 or _win(r, d) is None:
            continue
        mins[d] = mins.get(d, 0.0) + m
        cnt[d] = cnt.get(d, 0) + 1
    out: list[ResultDay] = []
    for side, label in ((r.baseline, "baseline"), (r.pilot, "pilot")):
        for i in range(side.days):
            d = side.start + timedelta(days=i)
            out.append(ResultDay(day=d, window=label, minutes=round_half(mins.get(d, 0.0)), stops=cnt.get(d, 0)))
    return out


def stop_rows(r: ImpactResult, used: Sequence[ImpactStop], labels: Optional[dict[str, tuple[Optional[str], Optional[str], Optional[str]]]] = None
              ) -> tuple[list[ResultStop], int]:
    """The counted stops behind the numbers, newest first. ``labels[ref]`` = (machine name, reason text, link)."""
    labels = labels or {}
    rows: list[ResultStop] = []
    for s in sorted(used, key=lambda x: (x.start, x.ref)):
        if s.end is None:
            continue
        m = (s.end - s.start).total_seconds() / 60.0
        d = _day(s.start)
        w = _win(r, d)
        if m < 0 or w is None:
            continue
        name, reason, href = labels.get(s.ref, (None, None, None))
        rows.append(ResultStop(ref=s.ref, day=d, started_at=s.start, window=w, machine=name or s.machine,
                               reason=reason or s.fault_code, minutes=round_half(m), href=href))
    rows.reverse()
    return rows[:MAX_STOPS], max(len(rows) - MAX_STOPS, 0)


def build_view(*, plan_id: str, plant_name: str, line_name: Optional[str], sample: bool, r: ImpactResult,
               used: Sequence[ImpactStop], labels: Optional[dict] = None) -> ResultsView:
    rows, cut = stop_rows(r, used, labels)
    return ResultsView(plan_id=plan_id, plant_name=plant_name, line_name=line_name, sample=sample,
                       answer=answer_sentence(r, line_name), pilot_start=r.pilot.start, impact=r,
                       days=daily_series(r, used), stops=rows, stops_cut=cut)


def load_view(s: Any, plan: Any, *, plant_name: str, line_name: Optional[str], as_of: date, sample: bool = False) -> Optional[ResultsView]:
    """The view for a pilot plan, from the store; None when the plan has no line (nothing to measure)."""
    from store import kpis as kpi_store

    from .impact import orders_from_work_orders, stops_from_events
    from .line_health.gather import day_bounds, orders_in

    if plan.line_id is None:
        return None
    b, p = impact.pilot_windows(plan.start_date, as_of)
    lo, hi = day_bounds(b.start, p.end)
    events = [e for e in kpi_store.events_for_line(s, plan.line_id, lo, hi)]
    orders = orders_in(s, plan.line_id, b.start, p.end)
    stops = stops_from_events(events)
    wos = orders_from_work_orders(orders)
    r = impact.compute(baseline=b, pilot=p, stops=stops, work_orders=wos)
    labels: dict[str, tuple[Optional[str], Optional[str], Optional[str]]] = {}
    for e in events:
        if not e.planned:
            ref = f"{e.source_file or 'MES import'} row {e.source_row}"
            labels[ref] = (e.machine_name, e.reason_text or e.reason_code, f"/lines/{plan.line_id}/kpis")
    for o in orders:
        labels[f"work_order:{o.id}"] = (o.machine, o.description or o.failure_code, f"/work-orders/{o.id}")
    return build_view(plan_id=str(plan.id), plant_name=plant_name, line_name=line_name, sample=sample, r=r,
                      used=select_stops(r, stops, wos), labels=labels)


__all__ = ["ResultDay", "ResultStop", "ResultsView", "answer_sentence", "build_view", "daily_series", "load_view",
           "select_stops", "stop_rows"]
