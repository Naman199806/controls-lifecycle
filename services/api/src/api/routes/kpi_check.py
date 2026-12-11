"""KPI check (brief 161): every shift, the plant's own KPI next to Racklore's, with the inputs and formulas.

GET /lines/{id}/kpi-check?from=&to=     one entry per production period starting in [from, to): plant value,
                                        Racklore value (rules.kpi.oee), difference in points, within 2 points,
                                        stops logged, coverage warning, inputs and formulas; a summary per KPI;
                                        and plain words on what is independent for this import.

Read-only: it reads imported MES exports (store.kpis) and computes with fixed rules (rules.kpi_check). No LLM.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["kpis"])

DEFAULT_DAYS = 92
MAX_DAYS = 366

KpiName = Literal["availability", "performance", "quality", "oee"]
KPI_LABELS = {"availability": "Availability", "performance": "Performance", "quality": "Quality", "oee": "OEE"}
Basis = Literal["rated", "derived", "mixed", "unknown"]


# ---- schemas ------------------------------------------------------------------------------------------------

class KpiCheckValue(BaseModel):
    kpi: KpiName
    plant: Optional[float] = Field(description="What the plant's own system reported (0 to 1); null if not imported")
    racklore: Optional[float] = Field(description="Racklore's value from the imported counts and stop log")
    difference_points: Optional[float] = Field(description="(Racklore - plant) x 100, in percentage points")
    within_tolerance: Optional[bool] = Field(description="Within the tolerance (2 points); null if a side is missing")


class KpiCheckInputs(BaseModel):
    period_minutes: float
    planned_downtime_minutes: float
    planned_production_minutes: float
    unplanned_downtime_minutes: float
    run_minutes: float
    total_count: int
    good_count: int
    scrap_count: int
    ideal_output_minutes: float
    periods: int


class KpiCheckShift(BaseModel):
    key: str
    label: str
    start: datetime
    end: datetime
    values: list[KpiCheckValue] = Field(description="One per KPI: availability, performance, quality, OEE")
    misses: list[KpiName] = Field(description="KPIs more than the tolerance apart on this shift")
    stops_logged: int
    first_stop: Optional[datetime]
    last_stop_end: Optional[datetime]
    coverage_warning: Optional[str]
    ideal_cycle_basis: Optional[Literal["rated", "derived"]]
    inputs: KpiCheckInputs
    formula: dict[str, str] = Field(description="Each KPI's formula with this shift's numbers filled in")
    warnings: list[str]
    ref: str = Field(description="Where the counts came from (file and row)")


class KpiCheckTile(BaseModel):
    kpi: KpiName
    label: str
    compared: int = Field(description="Shifts with both a plant and a Racklore value")
    within: int
    share_within: Optional[float]
    max_abs_difference_points: Optional[float]
    coverage_warnings: int


class KpiCheckIndependence(BaseModel):
    availability: str
    performance: str
    quality: str


class KpiCheckRef(BaseModel):
    id: UUID
    name: str


class KpiCheckWindow(BaseModel):
    start: datetime
    end: datetime


class KpiCheckData(BaseModel):
    runs: int
    events: int


class KpiCheckOut(BaseModel):
    line: KpiCheckRef
    window: KpiCheckWindow
    has_plant_values: bool = Field(description="False when the import carries no plant-reported KPIs")
    tolerance_points: float
    normal_period_minutes: Optional[float] = Field(description="Median planned production time of these shifts")
    tiles: list[KpiCheckTile]
    shifts: list[KpiCheckShift]
    ideal_cycle_basis: Basis
    independence: KpiCheckIndependence
    notes: list[str]
    data: KpiCheckData
    source: str


# ---- helpers ------------------------------------------------------------------------------------------------

def _when(text: Optional[str], name: str) -> Optional[datetime]:
    if not text:
        return None
    try:
        t = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(422, f"{name} must be an ISO 8601 date or date-time") from None
    return t.replace(tzinfo=timezone.utc) if t.tzinfo is None else t.astimezone(timezone.utc)


def _window(frm: Optional[str], to: Optional[str]) -> tuple[datetime, datetime]:
    end = _when(to, "to") or datetime.now(timezone.utc)
    start = _when(frm, "from") or end - timedelta(days=DEFAULT_DAYS)
    if end <= start:
        raise HTTPException(422, "to must be after from")
    if end - start > timedelta(days=MAX_DAYS):
        raise HTTPException(422, f"at most {MAX_DAYS} days at a time")
    return start, end


def _label(r: Any) -> str:
    day = r.started_at.astimezone(timezone.utc).date().isoformat()
    return f"{day} · {r.shift}" if r.shift else day


def _basis(bases: set[str]) -> Basis:
    if not bases:
        return "unknown"
    if len(bases) > 1:
        return "mixed"
    return next(iter(bases))  # type: ignore[return-value]


def check_line(runs: list[Any], events: list[Any]):
    """The rule's answer for stored runs and stops (kept separate so the proof script can call the same code)."""
    from rules.kpi import Period, Stop
    from rules.kpi_check import CheckPeriod, PlantKpis, kpi_check

    periods = [CheckPeriod(
        period=Period(line_id=str(r.line_id) if r.line_id else None,
                      machine_id=str(r.machine_id) if r.machine_id else None, shift=r.shift,
                      start=r.started_at, end=r.ended_at, good=r.good, scrap=r.scrap,
                      ideal_cycle_seconds=r.ideal_cycle_seconds, ref=f"{r.source_file} row {r.source_row}"),
        label=_label(r),
        plant=PlantKpis(availability=getattr(r, "plant_availability", None),
                        performance=getattr(r, "plant_performance", None),
                        quality=getattr(r, "plant_quality", None), oee=getattr(r, "plant_oee", None)),
        ideal_cycle_basis=getattr(r, "ideal_cycle_basis", None)) for r in runs]
    stops = [Stop(line_id=str(e.line_id) if e.line_id else None,
                  machine_id=str(e.machine_id) if e.machine_id else None, start=e.started_at, end=e.ended_at,
                  planned=e.planned, oee_loss=getattr(e, "oee_loss", None), reason_code=e.reason_code,
                  reason_text=e.reason_text, ref=f"{e.source_file} row {e.source_row}") for e in events]
    return periods, kpi_check(periods, stops)


# ---- route --------------------------------------------------------------------------------------------------

@router.get("/lines/{line_id}/kpi-check", response_model=KpiCheckOut)
def line_kpi_check(line_id: UUID,
                   frm: Optional[str] = Query(default=None, alias="from",
                                              description="Start (ISO 8601, UTC); default 92 days before to"),
                   to: Optional[str] = Query(default=None, description="End (ISO 8601, UTC); default now"),
                   principal=Depends(require("plant:read"))) -> KpiCheckOut:
    import store
    from store import kpis as kpi_store  # not re-exported by store/__init__ yet (see PR notes)
    from rules.kpi_check import independence

    start, end = _window(frm, to)
    with tenant_db(principal) as s:
        runs = kpi_store.runs_for_line(s, line_id, start, end)          # 404 for another tenant's line
        last = max((r.ended_at for r in runs), default=end)
        events = kpi_store.events_for_line(s, line_id, start, max(last, end)) if runs else []
        name = kpi_store.line_names(s, [line_id]).get(line_id) or store.lines.get(s, line_id).name
    periods, chk = check_line(runs, events)
    bases = {p.ideal_cycle_basis for p in periods if p.ideal_cycle_basis}
    by_key: dict[str, list[KpiCheckValue]] = {}
    for row in chk.rows:
        by_key.setdefault(row.period_key, []).append(KpiCheckValue(
            kpi=row.kpi, plant=row.plant, racklore=row.racklore, difference_points=row.difference_points,
            within_tolerance=row.within_tolerance))
    shifts = [KpiCheckShift(
        key=d.key, label=d.label, start=d.start, end=d.end, values=by_key[d.key],
        misses=[v.kpi for v in by_key[d.key] if v.within_tolerance is False], stops_logged=d.stops_logged,
        first_stop=d.first_stop, last_stop_end=d.last_stop_end, coverage_warning=d.coverage_warning,
        ideal_cycle_basis=d.ideal_cycle_basis if d.ideal_cycle_basis in ("rated", "derived") else None,  # type: ignore[arg-type]
        inputs=KpiCheckInputs(**d.inputs.model_dump()), formula=d.formula, warnings=d.warnings, ref=d.ref)
        for d in chk.periods]
    notes: list[str] = []
    if not runs:
        notes.append("No production counts for this line in this range: import the plant's per-shift counts first.")
    elif not chk.has_plant_values:
        notes.append("This import has no plant-reported KPIs, so there is nothing to compare against: showing "
                     "Racklore's values with their formulas only. Add availability, performance, quality or OEE "
                     "columns to the counts export to check them.")
    if len(runs) >= getattr(kpi_store, "MAX_READ", 50_000):
        notes.append(f"Checked the first {len(runs)} shifts of this range; narrow the dates to see the rest.")
    warned = sum(1 for d in chk.periods if d.coverage_warning)
    if warned:
        notes.append(f"{warned} shift{'s' if warned != 1 else ''} may be missing stops for part of the period "
                     "(coverage warning): their availability may read too high.")
    return KpiCheckOut(
        line=KpiCheckRef(id=line_id, name=name), window=KpiCheckWindow(start=start, end=end),
        has_plant_values=chk.has_plant_values, tolerance_points=chk.tolerance_points,
        normal_period_minutes=chk.normal_period_minutes,
        tiles=[KpiCheckTile(kpi=k, label=KPI_LABELS[k], compared=t.compared, within=t.within,  # type: ignore[arg-type]
                            share_within=t.share_within, max_abs_difference_points=t.max_abs_difference_points,
                            coverage_warnings=t.coverage_warnings) for k, t in chk.summary.items()],
        shifts=shifts, ideal_cycle_basis=_basis(bases), independence=KpiCheckIndependence(**independence(bases)),
        notes=notes, data=KpiCheckData(runs=len(runs), events=len(events)), source=chk.source)


__all__ = ["check_line", "router"]
