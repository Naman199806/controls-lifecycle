"""Line simulation (brief 102): try an improvement on a model of the line before anyone spends money.

GET  /lines/{id}/sim-model                   the saved model, or a draft built from the line's data (not saved)
POST /lines/{id}/sim-model/build             build the model from the data (machine order, cycle times, stops,
                                             scrap) and save it; the engineer then edits buffers and gaps
PUT  /lines/{id}/sim-model                   save an edited model (names the version it edited)
POST /lines/{id}/sim-model/calibrate         replay the window the model came from vs the actual OEE
POST /lines/{id}/simulate                    what-if: changes (or a proposal's) -> OEE, throughput, bottleneck,
                                             P10-P90, recovered minutes per week; stored as a run
GET  /lines/{id}/sim-runs                    runs of the line, newest first
GET  /sim-runs/{id}                          one run (inputs, outputs, seed, versions: reproducible)
POST /sim-runs/{id}/apply-to-proposal        put the simulated recovered minutes into the proposal's payback

Every number comes from rules.line_sim (seeded, versioned, no AI) and rules.payback. Read-only toward the
plant: the model is built from copies of MES exports; nothing goes to a PLC, MES or CMMS. Runs are bounded by
rules.line_sim's work limit so they stay request-sized; bigger studies belong on the worker (see PR notes).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from rules.line_sim import (
    DEFAULT_TOLERANCE_POINTS, ENGINE_VERSION, LINE_SIM_SOURCE, MAX_REPLICATIONS, Calibration, Change,
    CompareResult, LineModel, LineSimInputError,
)
from rules.payback import PaybackInputError

from ..db import tenant_db
from ..deps import require
from .proposals import ProposalOut, proposal_out

router = APIRouter(tags=["line-sim"])
log = logging.getLogger("api.line_sim")

MAX_DAYS = 92
DEFAULT_DAYS = 30
MAX_CHANGES = 20
NOT_CALIBRATED_WARNING = ("The model is not calibrated: replaying its data window did not reproduce the actual "
                          "OEE within the tolerance. Treat these numbers as rough until it is.")
UNCHECKED_WARNING = "The model has not been checked against the actual OEE yet: run the calibration."

CalibrationStatus = Literal["calibrated", "not_calibrated", "no_data"]


# ---- schemas ------------------------------------------------------------------------------

class LineModelOut(BaseModel):
    line_id: UUID
    saved: bool = Field(description="False: a draft built from the data, not saved yet")
    version: Optional[int] = Field(description="Edit counter; send it back as expected_version when saving")
    model_version: str = Field(description="Content hash the engine reports with each run")
    model: LineModel
    calibration_status: Optional[CalibrationStatus]
    calibration: Optional[Calibration]
    updated_at: Optional[datetime]
    engine_version: str = ENGINE_VERSION
    source: str = LINE_SIM_SOURCE


class SimBuildIn(BaseModel):
    days: int = Field(default=DEFAULT_DAYS, ge=1, le=MAX_DAYS, description="Data window length in days")
    end: Optional[datetime] = Field(default=None, description="Window end (UTC); default now")
    expected_version: Optional[int] = Field(default=None, description="Version being replaced; empty for the first")


class SaveIn(BaseModel):
    model: LineModel
    expected_version: Optional[int] = None


class CalibrateIn(BaseModel):
    replications: int = Field(default=10, ge=1, le=MAX_REPLICATIONS)
    seed: int = Field(default=1, ge=0, lt=2 ** 53)
    tolerance_points: float = Field(default=DEFAULT_TOLERANCE_POINTS, gt=0, le=50)


class CalibrateOut(BaseModel):
    model: LineModelOut
    run_id: UUID


class SimulateIn(BaseModel):
    changes: list[Change] = Field(default_factory=list, max_length=MAX_CHANGES)
    proposal_id: Optional[UUID] = Field(default=None, description="Proposal tested; with no changes, its changes")
    seed: int = Field(default=1, ge=0, lt=2 ** 53)
    replications: int = Field(default=30, ge=1, le=MAX_REPLICATIONS)
    horizon_minutes: Optional[float] = Field(default=None, gt=0,
                                             description="Planned production minutes; default one week")
    label: Optional[str] = Field(default=None, max_length=200)


class SimRunOut(BaseModel):
    id: UUID
    line_id: UUID
    kind: Literal["calibration", "what_if"]
    proposal_id: Optional[UUID]
    label: Optional[str]
    seed: int
    replications: int
    horizon_minutes: float
    engine_version: str
    model_version: str
    line_model_version: Optional[int]
    summary: Optional[str]
    calibration_status: Optional[CalibrationStatus] = Field(description="Of the model when the run was made")
    warnings: list[str]
    changes: list[Change]
    result: Optional[CompareResult] = Field(description="What-if runs: baseline vs changed line")
    calibration: Optional[Calibration] = Field(description="Calibration runs")
    created_at: datetime
    source: str = LINE_SIM_SOURCE


class SimRunPage(BaseModel):
    items: list[SimRunOut]
    next_cursor: Optional[str] = None


# ---- helpers ------------------------------------------------------------------------------

def _repo():
    from store import line_models  # not re-exported by store/__init__ yet (see PR notes)

    return line_models


def _kpi_repo():
    from store import kpis  # not re-exported by store/__init__ yet

    return kpis


def _proposals_repo():
    from store import proposals

    return proposals


def _422(e: Exception) -> HTTPException:
    return HTTPException(422, getattr(e, "message", None) or str(e))


def _window(end: Optional[datetime], days: int) -> tuple[datetime, datetime]:
    e = end or datetime.now(timezone.utc)
    e = e.replace(tzinfo=timezone.utc) if e.tzinfo is None else e.astimezone(timezone.utc)
    return e - timedelta(days=days), e


def _machines(s: Any, line_id: UUID) -> list[tuple[str, str]]:
    import store

    out: list[tuple[str, str]] = []
    cursor = None
    while True:
        page = store.machines.list(s, line_id, cursor=cursor, limit=200)
        out += [(str(m.id), m.name) for m in page.items]
        cursor = page.next_cursor
        if not cursor or len(out) >= 200:
            return out


def build_from_data(s: Any, line_id: UUID, start: datetime, end: datetime) -> LineModel:
    """A first model of the line from its machines (in the app's order) and its MES data in [start, end)."""
    import store
    from rules.line_sim import build_model

    from .kpis import _periods, _stops

    line = store.lines.get(s, line_id)                       # 404 for another tenant's line
    runs = _kpi_repo().runs_for_line(s, line_id, start, end)
    events = _kpi_repo().events_for_line(s, line_id, start, end)
    try:
        return build_model(_machines(s, line_id), _periods(runs), _stops(events), start=start, end=end,
                           line_id=str(line_id), name=line.name)
    except LineSimInputError as e:
        raise _422(e) from None


def _model_out(line_id: UUID, stored: Any = None, draft: Optional[LineModel] = None) -> LineModelOut:
    from rules.line_sim import model_version

    if stored is None:
        assert draft is not None
        return LineModelOut(line_id=line_id, saved=False, version=None, model_version=model_version(draft),
                            model=draft, calibration_status=None, calibration=None, updated_at=None)
    return LineModelOut(
        line_id=line_id, saved=True, version=stored.version, model_version=stored.model_version,
        model=LineModel.model_validate(stored.model), calibration_status=stored.calibration_status,
        calibration=Calibration.model_validate(stored.calibration) if stored.calibration else None,
        updated_at=stored.updated_at)


def _warnings(status: Optional[str], model: LineModel) -> list[str]:
    out = []
    if status == "not_calibrated":
        out.append(NOT_CALIBRATED_WARNING)
    elif status is None:
        out.append(UNCHECKED_WARNING)
    elif status == "no_data":
        out.append("There is no actual OEE to check the model against; the numbers rest on the entered values.")
    if model.missing:
        out.append("Still to enter: " + "; ".join(model.missing[:5]))
    return out


def run_out(r: Any) -> SimRunOut:
    inputs, outputs = r.inputs or {}, r.outputs or {}
    status = inputs.get("calibration_status")
    model = LineModel.model_validate(inputs["model"]) if inputs.get("model") else None
    return SimRunOut(
        id=r.id, line_id=r.line_id, kind=r.kind, proposal_id=r.proposal_id, label=r.label, seed=r.seed,
        replications=r.replications, horizon_minutes=r.horizon_minutes, engine_version=r.engine_version,
        model_version=r.model_version, line_model_version=r.line_model_version, summary=r.summary,
        calibration_status=status if r.kind == "what_if" else outputs.get("status"),
        warnings=_warnings(status, model) if r.kind == "what_if" and model else [],
        changes=[Change.model_validate(c) for c in inputs.get("changes", [])],
        result=CompareResult.model_validate(outputs) if r.kind == "what_if" else None,
        calibration=Calibration.model_validate(outputs) if r.kind == "calibration" else None,
        created_at=r.created_at)


def _reason_of(loss_key: str) -> Optional[str]:
    _, _, reason = loss_key.partition("|")
    return reason or None


def changes_for_proposal(p: Any, model: LineModel) -> list[Change]:
    """A proposal as model changes, deterministically: its loss (machine, reason) loses the middle of the
    expected reduction in stop frequency. The engineer edits these (cycle, buffer, second machine...) and
    runs again; nothing here is the model's guess."""
    if p.machine_id is None:
        raise HTTPException(422, "This proposal is for the whole line; enter the changes to simulate by hand")
    key = str(p.machine_id)
    st = next((s for s in model.stations if s.key == key), None)
    if st is None:
        raise HTTPException(422, "The proposal's machine is not in the line model; add it to the order first")
    reason = _reason_of(p.loss_key)
    red = (p.inputs or {}).get("expected_reduction") or {}
    lo, hi = red.get("low"), red.get("high")
    reduction = round((lo + hi) / 2, 4) if isinstance(lo, (int, float)) and isinstance(hi, (int, float)) else 0.5
    key_cf = (reason or "").strip().casefold()
    hit = next((m for m in st.stops if key_cf and key_cf in ((m.reason_code or "").strip().casefold(),
                                                              m.label.strip().casefold())), None)
    if hit is None:
        raise HTTPException(422, f"{st.name} has no stop reason {reason!r} in the model; enter the changes by hand")
    rc = hit.reason_code or hit.label
    return [Change(kind="reduce_stop", station=key, reason_code=rc, reduction=min(max(reduction, 0), 1),
                   label=f"{p.title} ({st.name} · {rc}, -{reduction * 100:g}% stops)"[:200])]


# ---- routes -------------------------------------------------------------------------------

@router.get("/lines/{line_id}/sim-model", response_model=LineModelOut)
def get_line_model(line_id: UUID, days: int = Query(default=DEFAULT_DAYS, ge=1, le=MAX_DAYS),
                   end: Optional[datetime] = None, principal=Depends(require("plant:read"))) -> LineModelOut:
    with tenant_db(principal) as s:
        stored = _repo().get_for_line(s, line_id)             # 404 for another tenant's line
        if stored is not None:
            return _model_out(line_id, stored)
        start, stop = _window(end, days)
        return _model_out(line_id, draft=build_from_data(s, line_id, start, stop))


@router.post("/lines/{line_id}/sim-model/build", response_model=LineModelOut)
def build_line_model(line_id: UUID, body: SimBuildIn, principal=Depends(require("plant:write"))) -> LineModelOut:
    from rules.line_sim import model_version

    start, stop = _window(body.end, body.days)
    with tenant_db(principal) as s:
        m = build_from_data(s, line_id, start, stop)
        stored = _repo().save(s, line_id, m.model_dump(mode="json"), model_version=model_version(m),
                              expected_version=body.expected_version)
    log.info("line_model_built", extra={"stations": len(m.stations), "days": body.days})
    return _model_out(line_id, stored)


@router.put("/lines/{line_id}/sim-model", response_model=LineModelOut)
def save_line_model(line_id: UUID, body: SaveIn, principal=Depends(require("plant:write"))) -> LineModelOut:
    from rules.line_sim import model_version, validate_model

    try:
        validate_model(body.model)
    except LineSimInputError as e:
        raise _422(e) from None
    m = body.model.model_copy(update={"line_id": str(line_id)})
    with tenant_db(principal) as s:
        stored = _repo().save(s, line_id, m.model_dump(mode="json"), model_version=model_version(m),
                              expected_version=body.expected_version)
    return _model_out(line_id, stored)


@router.post("/lines/{line_id}/sim-model/calibrate", response_model=CalibrateOut)
def calibrate_line_model(line_id: UUID, body: CalibrateIn,
                         principal=Depends(require("plant:write"))) -> CalibrateOut:
    from rules.line_sim import calibrate

    with tenant_db(principal) as s:
        stored = _repo().get_for_line(s, line_id)
    if stored is None:
        raise HTTPException(409, "Save the line model first (build it from the data or edit it)")
    model = LineModel.model_validate(stored.model)
    try:
        cal = calibrate(model, replications=body.replications, seed=body.seed,
                        tolerance_points=body.tolerance_points)
    except LineSimInputError as e:
        raise _422(e) from None
    repo = _repo()
    with tenant_db(principal) as s:
        saved = repo.set_calibration(s, line_id, cal.model_dump(mode="json"), status=cal.status,
                                     model_version=stored.model_version)
        run = repo.record_run(s, repo.SimRunIn(
            line_id=line_id, kind="calibration", seed=body.seed, replications=body.replications,
            horizon_minutes=cal.horizon_minutes or 1.0, engine_version=cal.engine_version,
            model_version=cal.model_version, line_model_version=stored.version,
            inputs={"model": stored.model, "changes": [], "tolerance_points": body.tolerance_points},
            outputs=cal.model_dump(mode="json"), summary=cal.message, label="Calibration"))
    return CalibrateOut(model=_model_out(line_id, saved), run_id=run.id)


@router.post("/lines/{line_id}/simulate", response_model=SimRunOut)
def simulate_line(line_id: UUID, body: SimulateIn, principal=Depends(require("plant:write"))) -> SimRunOut:
    from rules.line_sim import compare

    with tenant_db(principal) as s:
        stored = _repo().get_for_line(s, line_id)
        if stored is not None:
            model, status, lmv = LineModel.model_validate(stored.model), stored.calibration_status, stored.version
        else:
            start, stop = _window(None, DEFAULT_DAYS)
            model, status, lmv = build_from_data(s, line_id, start, stop), None, None
        changes = list(body.changes)
        proposal = None
        if body.proposal_id is not None:
            proposal = _proposals_repo().get(s, body.proposal_id)
            if proposal.line_id != line_id:
                raise HTTPException(422, "The proposal is for another line")
            if not changes:
                changes = changes_for_proposal(proposal, model)
    if not changes:
        raise HTTPException(422, "Give at least one change to simulate (or a proposal to take them from)")
    horizon = body.horizon_minutes or model.planned_minutes_per_week
    try:
        res = compare(model, changes, horizon_minutes=horizon, replications=body.replications, seed=body.seed)
    except LineSimInputError as e:
        raise _422(e) from None
    repo = _repo()
    label = body.label or (proposal.title if proposal is not None else None)
    with tenant_db(principal) as s:
        run = repo.record_run(s, repo.SimRunIn(
            line_id=line_id, kind="what_if", seed=body.seed, replications=body.replications,
            horizon_minutes=horizon, engine_version=res.engine_version, model_version=res.baseline.model_version,
            line_model_version=lmv, proposal_id=body.proposal_id, label=label,
            inputs={"model": model.model_dump(mode="json"), "changes": [c.model_dump(mode="json") for c in changes],
                    "calibration_status": status},
            outputs=res.model_dump(mode="json"), summary=res.summary))
    log.info("line_sim_run", extra={"replications": body.replications, "changes": len(changes)})
    return run_out(run)


@router.get("/lines/{line_id}/sim-runs", response_model=SimRunPage)
def list_sim_runs(line_id: UUID, cursor: Optional[str] = None, limit: int = Query(default=20, ge=1, le=100),
                  principal=Depends(require("plant:read"))) -> SimRunPage:
    with tenant_db(principal) as s:
        page = _repo().list_runs(s, line_id, cursor=cursor, limit=limit)
    return SimRunPage(items=[run_out(r) for r in page.items], next_cursor=page.next_cursor)


@router.get("/sim-runs/{run_id}", response_model=SimRunOut)
def get_sim_run(run_id: UUID, principal=Depends(require("plant:read"))) -> SimRunOut:
    with tenant_db(principal) as s:
        return run_out(_repo().get_run(s, run_id))


@router.post("/sim-runs/{run_id}/apply-to-proposal", response_model=ProposalOut)
def apply_run_to_proposal(run_id: UUID, principal=Depends(require("plant:write"))) -> ProposalOut:
    """The proposal's payback uses the simulated recovered minutes per week (P10 to P90) instead of the loss x
    guessed reduction; rules.payback recomputes the money."""
    from rules.line_sim import payback_inputs_from_sim
    from rules.payback import PaybackInputs, Range, calculate

    with tenant_db(principal) as s:
        run = _repo().get_run(s, run_id)
        if run.kind != "what_if" or run.proposal_id is None:
            raise HTTPException(422, "Only a what-if run made for a proposal can feed its payback")
        p = _proposals_repo().get(s, run.proposal_id)
        rec = (run.outputs or {}).get("recovered_minutes_per_week") or {}
        try:
            inputs = payback_inputs_from_sim(PaybackInputs.model_validate(p.inputs),
                                             Range(low=rec.get("p10"), high=rec.get("p90")))
            result = calculate(inputs)
        except (PaybackInputError, ValueError) as e:
            raise _422(e) from None
        updated = _proposals_repo().update_inputs(s, p.id, inputs=inputs.model_dump(mode="json"),
                                                  result=result.model_dump(mode="json"),
                                                  calculator_version=result.calculator_version)
        history = _proposals_repo().history(s, p.id)
    return proposal_out(updated, history)


__all__ = ["CalibrateOut", "LineModelOut", "SimRunOut", "SimulateIn", "build_from_data", "changes_for_proposal",
           "router", "run_out"]

# Old names kept as aliases: the classes were renamed so OpenAPI schema names stay unique.
BuildIn = SimBuildIn
