"""The plant's loss tree and fault-code map (brief 213).

GET  /plants/{id}/loss-tree                     the tree, its picker list, version, live flag, my teams, open changes
GET  /plants/{id}/loss-tree/reasons             picker list only (active leaves with their big loss): brief 211 reads this
POST /plants/{id}/loss-tree/start               begin from the labelled sample tree
PUT  /plants/{id}/loss-tree                     save the whole tree (before go-live; 409 after: propose a change)
POST /plants/{id}/loss-tree/import              merge a CSV (levels + big loss) into the tree (before go-live)
POST /plants/{id}/loss-tree/go-live             admin: from now on changes need Production + Quality approval
GET  /plants/{id}/loss-tree/fault-map           map lines (machine or model scope), with the reason's path
GET  /plants/{id}/loss-tree/fault-map/suggest   the reason a fault code maps to on a machine (fixed rule)
GET  /plants/{id}/loss-tree/fault-map/unmapped  fault codes with stop minutes and no reason, biggest first
GET  /plants/{id}/loss-tree/fault-map/candidates  fault codes on machine records (197) that no line covers
PUT  /plants/{id}/loss-tree/fault-map           add, change or remove lines (before go-live; 409 after)
POST /plants/{id}/loss-tree/fault-map/import    read a CSV against the tree and machines; apply=true saves (before go-live)
Changes after go-live (Production and Quality both approve; the request carries the re-rolled history of 90 days)
POST /plants/{id}/loss-tree/changes/preview     the before/after numbers for a proposal, nothing stored
POST /plants/{id}/loss-tree/changes             propose (submit=true sends it for review)
GET  /plants/{id}/loss-tree/changes             list, newest first
GET  /loss-tree/changes/{id}                    one request with its teams, comments and the preview
POST /loss-tree/changes/{id}/submit | withdraw | decisions

Fixed rules only (store.loss_tree_rules, cited): no LLM. Reading needs plant:read, changing plant:write. Read-only toward
plant systems: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .. import downtime as downtime_api
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["loss-tree"])
MAX_CSV = 1_000_000


def _repo():
    from store import loss_tree

    return loss_tree


@contextmanager
def _db(principal: Any, scope: str) -> Iterator[Any]:
    if not principal.has_scope(scope):
        raise HTTPException(403, f"Missing scope: {scope}")
    with tenant_db(principal) as s:
        yield s


def _me(principal: Any, name: Optional[str]) -> tuple[UUID, str]:
    if not principal.user_id:
        raise HTTPException(403, "A signed-in person is needed to change the loss tree")
    n = (name or "").strip()
    if not n:
        raise HTTPException(422, "Your name is required")
    return UUID(str(principal.user_id)), n


# ---- schemas ----------------------------------------------------------------------------------------------------

BigLoss = Literal["breakdowns", "setup_changeover", "minor_stops", "speed_loss", "startup_rejects", "production_rejects", "planned_stop"]


class LossNodeIn(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    parent_id: Optional[str] = Field(default=None, max_length=64)
    name: str = Field(min_length=1, max_length=80)
    big_loss: Optional[BigLoss] = None
    retired_into: Optional[str] = Field(default=None, max_length=64)


class LossNodeOut(LossNodeIn):
    path: list[str]
    depth: int
    leaf: bool


class LossReasonOut(BaseModel):
    id: str
    path: list[str]
    label: str
    big_loss: BigLoss
    big_loss_label: str
    excluded_from_availability: bool


class LossBigLossOut(BaseModel):
    key: BigLoss
    label: str
    hint: str
    factor: Literal["availability", "performance", "quality", "excluded"]


class LossTreeOut(BaseModel):
    plant_id: UUID
    exists: bool
    version: int
    source: Optional[Literal["sample", "csv", "editor"]]
    sample: bool = Field(description="True while the tree is still the labelled sample")
    live: bool = Field(description="True after go-live: changes need a request that Production and Quality approve")
    live_at: Optional[datetime]
    nodes: list[LossNodeOut]
    reasons: list[LossReasonOut]
    big_losses: list[LossBigLossOut]
    rules_source: str
    updated_at: Optional[datetime]


class LossOverviewOut(BaseModel):
    tree: LossTreeOut
    map_lines: int
    my_team_ids: list[str]
    is_admin: bool
    open_changes: int


class LossTreeIn(BaseModel):
    nodes: list[LossNodeIn] = Field(max_length=300)
    summary: str = Field(default="", max_length=500)
    your_name: str = Field(min_length=1, max_length=120)


class LossStartIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)


class LossCsvIn(BaseModel):
    csv_text: str = Field(min_length=1, max_length=MAX_CSV)
    apply: bool = Field(default=False, description="Fault map import only: True saves the lines that can be saved")
    your_name: str = Field(min_length=1, max_length=120)


class LossMapLineOut(BaseModel):
    id: Optional[UUID] = None
    code: str
    code_key: str
    reason_id: str
    reason_label: Optional[str]
    big_loss: Optional[BigLoss]
    machine_id: Optional[str]
    machine_name: Optional[str]
    model: Optional[str]
    model_label: Optional[str]
    source: Optional[str]


class LossMapOpIn(BaseModel):
    code: str = Field(min_length=1, max_length=60)
    reason_id: Optional[str] = Field(default=None, max_length=64, description="Empty removes the line")
    machine_id: Optional[UUID] = None
    model: Optional[str] = Field(default=None, max_length=120)


class LossMapIn(BaseModel):
    lines: list[LossMapOpIn] = Field(max_length=2000)
    source: Literal["manual", "csv", "record"] = "manual"
    your_name: str = Field(min_length=1, max_length=120)


class LossMapSavedOut(BaseModel):
    lines: int
    map: list[LossMapLineOut]


class LossSuggestOut(BaseModel):
    reason_id: str
    label: str
    name: str
    big_loss: BigLoss
    fault_code: str
    scope: Literal["machine", "model"]
    source: Literal["fault_map"]


class LossUnmappedItem(BaseModel):
    code: str
    code_key: str
    machine_id: Optional[str]
    machine_name: Optional[str]
    model: Optional[str]
    meaning: Optional[str]
    minutes: float
    stops: int
    cumulative_share: float


class LossUnmappedOut(BaseModel):
    plant_id: UUID
    days: int
    items: list[LossUnmappedItem]
    minutes: float
    stop_log_minutes: Optional[float] = Field(
        default=None, description="The stop log's whole downtime for these lines and days; `minutes` is part of it")
    work_order_lines: list[str] = Field(
        default_factory=list, description="Lines whose downtime comes from work orders: they are not in this view")


class LossCandidateOut(BaseModel):
    code: str
    code_key: str
    meaning: Optional[str]
    usual_fix: Optional[str]
    machine_id: str
    machine_name: str
    model: Optional[str]


class LossResolvedLine(BaseModel):
    code: str
    reason_id: str
    reason_label: str
    machine_id: Optional[str]
    model: Optional[str]
    row: int


class LossCsvError(BaseModel):
    row: int
    code: str
    message: str


class LossMapCsvOut(BaseModel):
    lines: list[LossResolvedLine]
    errors: list[LossCsvError]
    saved: int = 0


class LossDiffRow(BaseModel):
    loss: str
    label: str
    before: float
    after: float
    change: float


class LossPreviewOut(BaseModel):
    rows: list[LossDiffRow]
    stops: int
    stops_moved: int
    minutes_moved: float
    availability_loss_before: float
    availability_loss_after: float
    excluded_before: float
    excluded_after: float
    days: int
    source: str


class LossProposeIn(BaseModel):
    target: Literal["tree", "fault_map"]
    proposed: dict[str, Any] = Field(description='tree: {"nodes": [...]}, fault_map: {"ops": [{code, reason_id|null, machine_id|model}]}')
    title: str = Field(min_length=1, max_length=200)
    reason: str = Field(default="", max_length=2000)
    effective_on: Optional[date] = None
    submit: bool = False
    your_name: str = Field(min_length=1, max_length=120)


class LossPreviewIn(BaseModel):
    target: Literal["tree", "fault_map"]
    proposed: dict[str, Any]


class LossNameIn(BaseModel):
    your_name: str = Field(min_length=1, max_length=120)
    reason: str = Field(default="", max_length=500)


class LossDecisionIn(BaseModel):
    team_id: UUID
    decision: Literal["approve", "reject", "changes"]
    comment: str = Field(default="", max_length=2000)
    your_name: str = Field(min_length=1, max_length=120)


class LossTeamStateOut(BaseModel):
    team_id: str
    name: str
    state: Literal["pending", "approved", "rejected", "changes"]
    by_name: Optional[str]
    comment: Optional[str]
    at: Optional[datetime]


class LossChangeOut(BaseModel):
    id: UUID
    plant_id: UUID
    ref: str
    target: Literal["tree", "fault_map"]
    title: str
    reason: str
    status: Literal["draft", "in_review", "changes_requested", "approved", "published", "rejected", "withdrawn"]
    round: int
    effective_on: Optional[date]
    requested_by: Optional[UUID]
    requested_by_name: str
    submitted_at: Optional[datetime]
    decided_at: Optional[datetime]
    published_at: Optional[datetime]
    closed_reason: Optional[str]
    created_at: datetime
    base_version: Optional[int]
    teams: list[LossTeamStateOut]
    waiting_for: list[str]
    preview: Optional[LossPreviewOut]
    proposed: Optional[dict[str, Any]] = None


def _tree(t: dict[str, Any]) -> LossTreeOut:
    return LossTreeOut(**{k: t[k] for k in LossTreeOut.model_fields})


def _line(e: dict[str, Any]) -> LossMapLineOut:
    return LossMapLineOut(**{k: e.get(k) for k in LossMapLineOut.model_fields})


def _change(c: dict[str, Any]) -> LossChangeOut:
    return LossChangeOut(**{k: c.get(k) for k in LossChangeOut.model_fields})


# ---- tree -------------------------------------------------------------------------------------------------------

@router.get("/plants/{plant_id}/loss-tree", response_model=LossOverviewOut)
def overview(plant_id: UUID, principal=Depends(require("plant:read"))) -> LossOverviewOut:
    with _db(principal, "plant:read") as s:
        o = _repo().overview(s, plant_id)
        return LossOverviewOut(tree=_tree(o["tree"]), map_lines=o["map_lines"], my_team_ids=o["my_team_ids"], is_admin=o["is_admin"],
                           open_changes=o["open_changes"])


@router.get("/plants/{plant_id}/loss-tree/reasons", response_model=list[LossReasonOut])
def reasons(plant_id: UUID, principal=Depends(require("plant:read"))) -> list[LossReasonOut]:
    """The picker list for stop reasons: active leaves in tree order. Empty when the plant has no tree yet."""
    with _db(principal, "plant:read") as s:
        return [LossReasonOut(**r) for r in _repo().read_tree(s, plant_id)["reasons"]]


@router.post("/plants/{plant_id}/loss-tree/start", response_model=LossTreeOut)
def start(plant_id: UUID, body: LossStartIn, principal=Depends(require("plant:write"))) -> LossTreeOut:
    with _db(principal, "plant:write") as s:
        return _tree(_repo().start_sample(s, plant_id, _me(principal, body.your_name)))


@router.put("/plants/{plant_id}/loss-tree", response_model=LossTreeOut)
def save_tree(plant_id: UUID, body: LossTreeIn, principal=Depends(require("plant:write"))) -> LossTreeOut:
    with _db(principal, "plant:write") as s:
        return _tree(_repo().save_tree(s, plant_id, [n.model_dump() for n in body.nodes], _me(principal, body.your_name), summary=body.summary))


@router.post("/plants/{plant_id}/loss-tree/import", response_model=LossTreeOut)
def import_tree(plant_id: UUID, body: LossCsvIn, principal=Depends(require("plant:write"))) -> LossTreeOut:
    with _db(principal, "plant:write") as s:
        return _tree(_repo().import_tree_csv(s, plant_id, body.csv_text, _me(principal, body.your_name)))


@router.post("/plants/{plant_id}/loss-tree/go-live", response_model=LossTreeOut)
def go_live(plant_id: UUID, body: LossStartIn, principal=Depends(require("plant:write"))) -> LossTreeOut:
    with _db(principal, "plant:write") as s:
        return _tree(_repo().go_live(s, plant_id, _me(principal, body.your_name)))


# ---- fault map --------------------------------------------------------------------------------------------------

@router.get("/plants/{plant_id}/loss-tree/fault-map", response_model=list[LossMapLineOut])
def fault_map(plant_id: UUID, principal=Depends(require("plant:read"))) -> list[LossMapLineOut]:
    with _db(principal, "plant:read") as s:
        return [_line(e) for e in _repo().read_fault_map(s, plant_id)]


@router.get("/plants/{plant_id}/loss-tree/fault-map/suggest", response_model=Optional[LossSuggestOut])
def suggest(plant_id: UUID, fault_code: str = Query(min_length=1, max_length=60), machine_id: Optional[UUID] = None,
            principal=Depends(require("plant:read"))) -> Optional[LossSuggestOut]:
    with _db(principal, "plant:read") as s:
        got = _repo().suggest_reason(s, plant_id, machine_id, fault_code)
        return LossSuggestOut(**got) if got else None


def get_now() -> datetime:
    """Test seam: the end of the stop log total beside the unmapped codes."""
    return datetime.now(timezone.utc)


@router.get("/plants/{plant_id}/loss-tree/fault-map/unmapped", response_model=LossUnmappedOut)
def unmapped(plant_id: UUID, days: int = Query(default=90, ge=1, le=365), principal=Depends(require("plant:read"))) -> LossUnmappedOut:
    with _db(principal, "plant:read") as s:
        got = _repo().unmapped(s, plant_id, days=days)
        lines = dict(_repo().plant_lines(s, plant_id))
        end = get_now()
        down = downtime_api.of_lines(s, list(lines), end - timedelta(days=days), end)
        return LossUnmappedOut(
            **got, stop_log_minutes=round(sum(d.minutes for d in down.values() if d.source == "stop_log"), 1),
            work_order_lines=sorted(lines[k] for k, d in down.items() if d.source == "work_orders"))


@router.get("/plants/{plant_id}/loss-tree/fault-map/candidates", response_model=list[LossCandidateOut])
def candidates(plant_id: UUID, principal=Depends(require("plant:read"))) -> list[LossCandidateOut]:
    with _db(principal, "plant:read") as s:
        return [LossCandidateOut(**c) for c in _repo().record_candidates(s, plant_id)]


@router.put("/plants/{plant_id}/loss-tree/fault-map", response_model=LossMapSavedOut)
def save_map(plant_id: UUID, body: LossMapIn, principal=Depends(require("plant:write"))) -> LossMapSavedOut:
    with _db(principal, "plant:write") as s:
        got = _repo().save_map(s, plant_id, [o.model_dump(mode="json") for o in body.lines], _me(principal, body.your_name), source=body.source)
        return LossMapSavedOut(lines=got["lines"], map=[_line(e) for e in got["map"]])


@router.post("/plants/{plant_id}/loss-tree/fault-map/import", response_model=LossMapCsvOut)
def import_map(plant_id: UUID, body: LossCsvIn, principal=Depends(require("plant:write"))) -> LossMapCsvOut:
    """Read the CSV against the tree and machines. With apply=true the lines that can be saved are saved (before go-live)."""
    with _db(principal, "plant:write") as s:
        r = _repo().resolve_map_csv(s, plant_id, body.csv_text)
        saved = 0
        if body.apply and r["lines"]:
            ops = [{"code": x["code"], "reason_id": x["reason_id"], "machine_id": x["machine_id"], "model": x["model"]} for x in r["lines"]]
            _repo().save_map(s, plant_id, ops, _me(principal, body.your_name), source="csv")
            saved = len(ops)
        return LossMapCsvOut(lines=[LossResolvedLine(**x) for x in r["lines"]], errors=[LossCsvError(**e) for e in r["errors"]], saved=saved)


# ---- changes ----------------------------------------------------------------------------------------------------

@router.post("/plants/{plant_id}/loss-tree/changes/preview", response_model=LossPreviewOut)
def preview(plant_id: UUID, body: LossPreviewIn, principal=Depends(require("plant:read"))) -> LossPreviewOut:
    """What re-rolling the last 90 days through this proposal would do. Nothing is stored."""
    with _db(principal, "plant:read") as s:
        return LossPreviewOut(**_repo().preview(s, plant_id, body.target, body.proposed))


@router.post("/plants/{plant_id}/loss-tree/changes", response_model=LossChangeOut)
def propose(plant_id: UUID, body: LossProposeIn, principal=Depends(require("plant:write"))) -> LossChangeOut:
    with _db(principal, "plant:write") as s:
        return _change(_repo().propose(s, plant_id, _me(principal, body.your_name), target=body.target, proposed=body.proposed,
                                       title=body.title, reason=body.reason, effective_on=body.effective_on, submit=body.submit))


@router.get("/plants/{plant_id}/loss-tree/changes", response_model=list[LossChangeOut])
def changes(plant_id: UUID, status: Optional[Literal["draft", "in_review", "changes_requested", "approved", "published", "rejected", "withdrawn"]] = None,
            principal=Depends(require("plant:read"))) -> list[LossChangeOut]:
    with _db(principal, "plant:read") as s:
        return [_change(c) for c in _repo().list_changes(s, plant_id, status=status)]


@router.get("/loss-tree/changes/{change_id}", response_model=LossChangeOut)
def change(change_id: UUID, principal=Depends(require("plant:read"))) -> LossChangeOut:
    with _db(principal, "plant:read") as s:
        return _change(_repo().get_change(s, change_id))


@router.post("/loss-tree/changes/{change_id}/submit", response_model=LossChangeOut)
def submit(change_id: UUID, body: LossStartIn, principal=Depends(require("plant:write"))) -> LossChangeOut:
    with _db(principal, "plant:write") as s:
        return _change(_repo().submit_change(s, change_id, _me(principal, body.your_name)))


@router.post("/loss-tree/changes/{change_id}/withdraw", response_model=LossChangeOut)
def withdraw(change_id: UUID, body: LossNameIn, principal=Depends(require("plant:write"))) -> LossChangeOut:
    with _db(principal, "plant:write") as s:
        return _change(_repo().withdraw(s, change_id, _me(principal, body.your_name), body.reason))


@router.post("/loss-tree/changes/{change_id}/decisions", response_model=LossChangeOut)
def decide(change_id: UUID, body: LossDecisionIn, principal=Depends(require("plant:write"))) -> LossChangeOut:
    """Production and Quality each answer; both must approve. Rejecting or asking for changes needs a reason."""
    with _db(principal, "plant:write") as s:
        return _change(_repo().decide(s, change_id, body.team_id, body.decision, _me(principal, body.your_name), comment=body.comment))
