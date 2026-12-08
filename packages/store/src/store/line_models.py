"""Line simulation models and runs (brief 102).

One editable model per line (JSON of ``rules.line_sim.LineModel``): ``version`` counts the edits and a save names
the version it edited, so two engineers never overwrite each other silently. The last calibration is kept with
the model it was computed for and cleared on every edit. Each simulation run (calibration or what-if) is kept
with its inputs, outputs, seed, replications, engine version and model version: any run can be reproduced.
This module stores; it never simulates (the caller runs ``rules.line_sim``).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .walkdowns import uuid7

KINDS = ("calibration", "what_if")
CALIBRATION_STATUSES = ("calibrated", "not_calibrated", "no_data")
MAX_REPLICATIONS = 1000
_CURSOR_KIND = "sim_run"


@dataclass(frozen=True)
class StoredLineModel:
    id: UUID
    line_id: UUID
    model: dict[str, Any]
    version: int
    model_version: str
    calibration: Optional[dict[str, Any]]
    calibration_status: Optional[str]
    updated_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class SimRunIn:
    line_id: UUID
    kind: str
    seed: int
    replications: int
    horizon_minutes: float
    engine_version: str
    model_version: str
    inputs: dict[str, Any]
    outputs: dict[str, Any]
    line_model_version: Optional[int] = None
    proposal_id: Optional[UUID] = None
    label: Optional[str] = None
    summary: Optional[str] = None


@dataclass(frozen=True)
class SimRun:
    id: UUID
    line_id: UUID
    kind: str
    proposal_id: Optional[UUID]
    label: Optional[str]
    seed: int
    replications: int
    horizon_minutes: float
    engine_version: str
    model_version: str
    line_model_version: Optional[int]
    inputs: dict[str, Any]
    outputs: dict[str, Any]
    summary: Optional[str]
    created_by: Optional[UUID]
    created_at: datetime


def _bad(field_name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name, **details})


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _version_text(v: str, name: str) -> None:
    if not v or len(v) > 40:
        raise _bad(name, f"{name} must be 1 to 40 characters")


_M_COLS = ("id, line_id, model, version, model_version, calibration, calibration_status, updated_by, created_at, "
           "updated_at")


def _map_model(r: Any) -> StoredLineModel:
    return StoredLineModel(id=r.id, line_id=r.line_id, model=_json(r.model, {}), version=r.version,
                           model_version=r.model_version, calibration=_json(r.calibration, None),
                           calibration_status=r.calibration_status, updated_by=r.updated_by,
                           created_at=r.created_at, updated_at=r.updated_at)


_R_COLS = ("id, line_id, kind, proposal_id, label, seed, replications, horizon_minutes, engine_version, "
           "model_version, line_model_version, inputs, outputs, summary, created_by, created_at")


def _map_run(r: Any) -> SimRun:
    return SimRun(id=r.id, line_id=r.line_id, kind=r.kind, proposal_id=r.proposal_id, label=r.label, seed=r.seed,
                  replications=r.replications, horizon_minutes=float(r.horizon_minutes),
                  engine_version=r.engine_version, model_version=r.model_version,
                  line_model_version=r.line_model_version, inputs=_json(r.inputs, {}),
                  outputs=_json(r.outputs, {}), summary=r.summary, created_by=r.created_by, created_at=r.created_at)


# ---- line model ----------------------------------------------------------------------------

def get_for_line(s: TenantSession, line_id: UUID) -> Optional[StoredLineModel]:
    """The line's saved model, or None when none is saved yet (404 for a line the caller cannot see)."""
    require_visible(s, "line", line_id)
    r = one_or_none(s, f"select {_M_COLS} from line_model where line_id = :l", l=line_id)
    return _map_model(r) if r else None


def save(s: TenantSession, line_id: UUID, model: dict[str, Any], *, model_version: str,
         expected_version: Optional[int]) -> StoredLineModel:
    """Create the line's model (expected_version None) or replace it (expected_version = the version edited).
    A stale or conflicting save raises StoreInvalidTransition. Any calibration is cleared."""
    if not isinstance(model, dict):
        raise _bad("model", "the model must be an object")
    _version_text(model_version, "model_version")
    cur = get_for_line(s, line_id)
    body = json.dumps(model)
    if cur is None:
        if expected_version not in (None, 0):
            raise StoreInvalidTransition("the line has no saved model yet; reload it",
                                         details={"expected": expected_version, "current": None})
        execute(s, "insert into line_model (id, tenant_id, line_id, model, model_version, updated_by) values "
                   "(:id, :t, :l, cast(:m as jsonb), :mv, :u) on conflict (tenant_id, line_id) do nothing",
                id=uuid7(), t=s.tenant_id, l=line_id, m=body, mv=model_version, u=s.user_id)
        got = get_for_line(s, line_id)
        if got is None or got.model_version != model_version or got.version != 1:
            raise StoreInvalidTransition("someone saved this line's model meanwhile; reload it",
                                         details={"expected": None})
        return got
    if expected_version != cur.version:
        raise StoreInvalidTransition("the model changed since you opened it; reload it",
                                     details={"expected": expected_version, "current": cur.version})
    n = execute(s, "update line_model set model = cast(:m as jsonb), model_version = :mv, version = version + 1, "
                   "calibration = null, calibration_status = null, updated_by = :u, updated_at = now() "
                   "where line_id = :l and version = :v",
                m=body, mv=model_version, u=s.user_id, l=line_id, v=cur.version)
    if n != 1:
        raise StoreInvalidTransition("the model changed since you opened it; reload it",
                                     details={"expected": expected_version})
    return get_for_line(s, line_id)  # type: ignore[return-value]


def set_calibration(s: TenantSession, line_id: UUID, calibration: dict[str, Any], *, status: str,
                    model_version: str) -> StoredLineModel:
    """Keep a calibration with the model it was computed for (refused if the model changed since)."""
    if status not in CALIBRATION_STATUSES:
        raise _bad("status", f"status must be one of {list(CALIBRATION_STATUSES)}",
                   allowed=list(CALIBRATION_STATUSES))
    cur = get_for_line(s, line_id)
    if cur is None:
        raise StoreNotFound(f"line {line_id} has no saved model", details={"table": "line_model"})
    n = execute(s, "update line_model set calibration = cast(:c as jsonb), calibration_status = :st, "
                   "updated_at = now() where line_id = :l and model_version = :mv",
                c=json.dumps(calibration), st=status, l=line_id, mv=model_version)
    if n != 1:
        raise StoreInvalidTransition("the model changed since this calibration ran; run it again",
                                     details={"model_version": cur.model_version})
    return get_for_line(s, line_id)  # type: ignore[return-value]


# ---- runs ----------------------------------------------------------------------------------

def _check_proposal(s: TenantSession, line_id: UUID, proposal_id: Optional[UUID]) -> None:
    if proposal_id is None:
        return
    r = one_or_none(s, "select line_id from improvement_proposal where id = :id", id=proposal_id)
    if r is None:
        raise StoreNotFound(f"improvement proposal {proposal_id} not found",
                            details={"table": "improvement_proposal", "id": str(proposal_id)})
    if r.line_id != line_id:
        raise _bad("proposal_id", "the proposal is for another line")


def record_run(s: TenantSession, run: SimRunIn) -> SimRun:
    """Keep one simulation run (insert-only)."""
    if run.kind not in KINDS:
        raise _bad("kind", f"kind must be one of {list(KINDS)}", allowed=list(KINDS))
    if not 1 <= run.replications <= MAX_REPLICATIONS:
        raise _bad("replications", f"replications must be 1 to {MAX_REPLICATIONS}")
    if run.seed < 0 or run.horizon_minutes <= 0:
        raise _bad("seed", "the seed must be 0 or more and the horizon positive")
    _version_text(run.engine_version, "engine_version")
    _version_text(run.model_version, "model_version")
    if not isinstance(run.inputs, dict) or not isinstance(run.outputs, dict):
        raise _bad("inputs", "inputs and outputs must be objects")
    require_visible(s, "line", run.line_id)
    _check_proposal(s, run.line_id, run.proposal_id)
    rid = uuid7()
    execute(s, "insert into sim_run (id, tenant_id, line_id, kind, proposal_id, label, seed, replications, "
               "horizon_minutes, engine_version, model_version, line_model_version, inputs, outputs, summary, "
               "created_by) values (:id, :t, :l, :k, :p, :lab, :seed, :n, :h, :ev, :mv, :lmv, cast(:i as jsonb), "
               "cast(:o as jsonb), :sum, :u)",
            id=rid, t=s.tenant_id, l=run.line_id, k=run.kind, p=run.proposal_id,
            lab=(run.label or None) and run.label[:200], seed=run.seed, n=run.replications, h=run.horizon_minutes,
            ev=run.engine_version, mv=run.model_version, lmv=run.line_model_version, i=json.dumps(run.inputs),
            o=json.dumps(run.outputs), sum=(run.summary or None) and run.summary[:2000], u=s.user_id)
    return get_run(s, rid)


def get_run(s: TenantSession, run_id: UUID) -> SimRun:
    r = one_or_none(s, f"select {_R_COLS} from sim_run where id = :id", id=run_id)
    if r is None:
        raise StoreNotFound(f"simulation run {run_id} not found", details={"table": "sim_run", "id": str(run_id)})
    return _map_run(r)


def list_runs(s: TenantSession, line_id: UUID, *, cursor: Optional[str] = None,
              limit: Optional[int] = None) -> Page[SimRun]:
    """Runs of a line, newest first (UUIDv7 ids sort by creation), keyset paged."""
    require_visible(s, "line", line_id)
    n = clamp_limit(limit)
    key = decode_cursor(_CURSOR_KIND, cursor)
    where, params = ["line_id = :l"], {"l": line_id, "lim": n + 1}
    if key is not None:
        where.append("id < :before")
        params["before"] = UUID(key[0])
    got = rows(s, f"select {_R_COLS} from sim_run where {' and '.join(where)} order by id desc limit :lim", **params)
    items = [_map_run(r) for r in got[:n]]
    nxt = encode_cursor(_CURSOR_KIND, [str(got[n - 1].id)]) if len(got) > n else None
    return Page(items=items, next_cursor=nxt)


__all__ = ["CALIBRATION_STATUSES", "KINDS", "SimRun", "SimRunIn", "StoredLineModel", "get_for_line", "get_run",
           "list_runs", "record_run", "save", "set_calibration"]
