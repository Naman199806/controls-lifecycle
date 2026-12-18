"""Bulk without pain (brief 261): change many rows at once, copy a line's setup to another line, paste rows from Excel.

POST /lines/{id}/bulk/pm-tasks      one change on up to 200 PM tasks: interval (days, hours) and owner. ``preview: true`` shows
                                    each row's before and after and writes nothing; without it the change is made.
POST /lines/{id}/bulk/machines      criticality on up to 200 machines, the same way
POST /bulk/{batch_id}/undo          put that bulk edit back, once (rows changed since are left alone and listed)
GET  /lines/{id}/pm/owners          task id -> owner, for the PM list to show next to its own rows
POST /bulk/copy-line                PM plans, round checklists or stop reasons from one line to another: pick items, see the
                                    diff (``preview: true``), then copy. A controlled round checklist and a live plant's stop
                                    reasons become a draft change request, never a silent edit.
POST /bulk/paste                    rows pasted from Excel into PM tasks, spares or machines, mapped to fields (the same mapping
                                    step as the pilot import) and previewed first; ``preview: true`` stores nothing.

Tickets have their own bulk route (``ticket_views``); it gained priority and a preview there.

Permissions: a field the caller's role may not change (the owner needs ``tickets.assign``) is left out for every row and listed;
a row the caller cannot open, or a rule refuses, is skipped and listed with why, and the rest go ahead. Rows are always inside the
caller's tenant (row-level security). Read-only toward PLCs, MES and CMMS: this changes Racklore's own records only.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from store import bulk as repo
from store import bulk_rules as rules

from ..core.permissions import PermissionResolver, get_permission_resolver
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["bulk"])


class BulkPersonIn(BaseModel):
    user_id: UUID
    name: str = Field(min_length=1, max_length=120)


class BulkPmEditIn(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=rules.MAX_ROWS)
    interval_days: Optional[int] = Field(default=None, ge=1, le=3650)
    interval_hours: Optional[int] = Field(default=None, ge=1, le=200000)
    owner: Optional[BulkPersonIn] = None
    clear_owner: bool = False
    preview: bool = False


class BulkMachineEditIn(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=rules.MAX_ROWS)
    criticality: int = Field(ge=1, le=5)
    preview: bool = False


class BulkFieldChangeOut(BaseModel):
    field: str
    before: Any = None
    after: Any = None


class BulkRowOut(BaseModel):
    id: str
    label: str
    changes: list[BulkFieldChangeOut]
    skipped: Optional[str] = None


class BulkSkippedOut(BaseModel):
    id: str
    label: str
    message: str


class BulkSummaryOut(BaseModel):
    will_change: int
    already: int
    skipped: int


class BulkEditOut(BaseModel):
    preview: bool
    summary: BulkSummaryOut
    rows: list[BulkRowOut]
    skipped: list[BulkSkippedOut]
    blocked_fields: dict[str, str] = Field(description="Fields the caller's role may not change, with why; left out of every row")
    batch_id: Optional[UUID] = Field(default=None, description="Set once the change is made and something changed: pass it to undo")
    changed: int = 0


class BulkUndoOut(BaseModel):
    batch_id: UUID
    changed: int
    skipped: list[BulkSkippedOut]


class BulkOwnerOut(BaseModel):
    user_id: UUID
    name: str


class BulkCopyIn(BaseModel):
    kind: Literal["pm_plan", "round_checklist", "stop_reasons"]
    from_line_id: UUID
    to_line_id: UUID
    keys: Optional[list[str]] = Field(default=None, max_length=rules.MAX_COPY_ITEMS, description="Items to copy; none = every new or differing one")
    preview: bool = True
    your_name: str = Field(default="", max_length=120)


class BulkCopyItemOut(BaseModel):
    key: str
    label: str
    status: Literal["new", "differs", "same", "blocked"]
    changes: list[BulkFieldChangeOut]
    why: Optional[str] = None


class BulkCopyOut(BaseModel):
    kind: str
    preview: bool
    how: Literal["direct", "change_request"]
    note: Optional[str] = None
    items: list[BulkCopyItemOut]
    summary: dict[str, int]
    copied: int = 0
    skipped: list[dict[str, Any]] = []
    change_ref: Optional[str] = None


class BulkPasteIn(BaseModel):
    target: Literal["pm", "spares", "machines"]
    scope_id: UUID = Field(description="The line (PM tasks, machines) or the plant (spares)")
    text: str = Field(max_length=rules.MAX_PASTE_CHARS)
    mapping: Optional[dict[str, str]] = Field(default=None, description="Column heading -> field. Left out: the fixed synonym table decides")
    preview: bool = True


class BulkPasteRowOut(BaseModel):
    row: int
    label: str
    action: Literal["add", "update"]


class BulkPasteRejectedOut(BaseModel):
    row: int
    message: str


class BulkPasteOut(BaseModel):
    target: str
    preview: bool
    headers: list[str]
    mapping: dict[str, str]
    problems: list[str]
    row_count: int
    would_add: int = 0
    would_update: int = 0
    written: int = 0
    good: list[BulkPasteRowOut] = []
    rejected: list[BulkPasteRejectedOut] = []


@contextmanager
def _db(principal: Any) -> Iterator[Any]:
    if not principal.has_scope("plant:write"):
        raise HTTPException(403, "Missing scope: plant:write")
    if principal.user_id is None:
        raise HTTPException(403, "This is for signed-in people.")
    with tenant_db(principal) as s:
        yield s


def _me(principal: Any, name: str = "") -> tuple[UUID, str]:
    return UUID(str(principal.user_id)), (name or "").strip() or "Someone"


def _edit_out(res: dict[str, Any], *, preview: bool) -> BulkEditOut:
    if preview:
        rows = [BulkRowOut(id=p.id, label=p.label, changes=[BulkFieldChangeOut(**c) for c in p.changes], skipped=p.skipped) for p in res["plans"]]
        skipped = [BulkSkippedOut(id=p.id, label=p.label, message=p.skipped) for p in res["plans"] if p.skipped] + [BulkSkippedOut(**m) for m in res["missing"]]
        return BulkEditOut(preview=True, summary=BulkSummaryOut(**res["summary"]), rows=rows, skipped=skipped, blocked_fields=res["blocked"])
    rows = [BulkRowOut(id=i["id"], label=i["label"], changes=[BulkFieldChangeOut(field=f, before=i["before"][f], after=i["after"][f]) for f in i["after"]])
            for i in res["rows"]]
    return BulkEditOut(preview=False, summary=BulkSummaryOut(will_change=res["changed"], already=res["already"], skipped=len(res["skipped"])),
                       rows=rows, skipped=[BulkSkippedOut(**x) for x in res["skipped"]], blocked_fields=res["blocked"], batch_id=res["batch_id"],
                       changed=res["changed"])


def _run(principal: Any, entity: str, line_id: UUID, ids: list[UUID], changes: dict[str, Any], blocked: dict[str, str], preview: bool) -> BulkEditOut:
    with _db(principal) as s:
        if preview:
            return _edit_out(repo.plan(s, entity, line_id, ids, changes, blocked=blocked), preview=True)
        return _edit_out(repo.apply(s, _me(principal), entity, line_id, ids, changes, blocked=blocked), preview=False)


def _blocked(principal: Any, resolver: PermissionResolver, wanted: list[str]) -> dict[str, str]:
    from store import permissions as matrix
    out = {}
    for f in wanted:
        action = rules.FIELD_ACTION.get(f)
        if action and not resolver.allowed(principal, action):
            what = matrix.ACTIONS[action].label[0].lower() + matrix.ACTIONS[action].label[1:]
            out[f] = f"Your role is not allowed to {what}, so {f.replace('_', ' ')} was left out."
    return out


@router.post("/lines/{line_id}/bulk/pm-tasks", response_model=BulkEditOut)
def bulk_pm_tasks(line_id: UUID, body: BulkPmEditIn, principal=Depends(require("plant:write")),
                  resolver: PermissionResolver = Depends(get_permission_resolver)) -> BulkEditOut:
    changes: dict[str, Any] = {}
    if body.interval_days is not None:
        changes["interval_days"] = body.interval_days
    if body.interval_hours is not None:
        changes["interval_hours"] = body.interval_hours
    if body.owner is not None:
        changes["owner"] = (str(body.owner.user_id), body.owner.name)
    elif body.clear_owner:
        changes["owner"] = None
    return _run(principal, "pm_task", line_id, body.ids, changes, _blocked(principal, resolver, list(changes)), body.preview)


@router.post("/lines/{line_id}/bulk/machines", response_model=BulkEditOut)
def bulk_machines(line_id: UUID, body: BulkMachineEditIn, principal=Depends(require("plant:write"))) -> BulkEditOut:
    return _run(principal, "machine", line_id, body.ids, {"criticality": body.criticality}, {}, body.preview)


@router.post("/bulk/{batch_id}/undo", response_model=BulkUndoOut)
def undo(batch_id: UUID, principal=Depends(require("plant:write"))) -> BulkUndoOut:
    with _db(principal) as s:
        got = repo.undo(s, batch_id)
    return BulkUndoOut(batch_id=got["batch_id"], changed=got["changed"], skipped=[BulkSkippedOut(**x) for x in got["skipped"]])


@router.get("/lines/{line_id}/pm/owners", response_model=dict[str, BulkOwnerOut])
def pm_owners(line_id: UUID, principal=Depends(require("plant:read"))) -> dict[str, BulkOwnerOut]:
    with tenant_db(principal) as s:
        return {k: BulkOwnerOut(**v) for k, v in repo.pm_owners(s, line_id).items()}


@router.post("/bulk/copy-line", response_model=BulkCopyOut)
def copy_line(body: BulkCopyIn, principal=Depends(require("plant:write")),
              resolver: PermissionResolver = Depends(get_permission_resolver)) -> BulkCopyOut:
    with _db(principal) as s:
        pl = repo.copy_plan(s, body.kind, body.from_line_id, body.to_line_id)
        items = [BulkCopyItemOut(key=i.key, label=i.label, status=i.status, changes=[BulkFieldChangeOut(**c) for c in i.changes], why=i.why) for i in pl["items"]]
        base = dict(kind=body.kind, how=pl["how"], note=pl["note"], items=items, summary=pl["summary"])
        if body.preview:
            return BulkCopyOut(preview=True, **base)
        if body.kind == "round_checklist":
            need = "line_book.edit_general" if pl["how"] == "direct" else "line_book.propose_change"
            if not resolver.allowed(principal, need):
                from ..core.permissions import forbidden
                raise forbidden(need)
        got = repo.copy_apply(s, _me(principal, body.your_name), body.kind, body.from_line_id, body.to_line_id, body.keys)
    return BulkCopyOut(preview=False, **base, copied=got["copied"], skipped=got["skipped"], change_ref=got["change_ref"])


@router.post("/bulk/paste", response_model=BulkPasteOut)
def paste(body: BulkPasteIn, principal=Depends(require("plant:write"))) -> BulkPasteOut:
    try:
        headers, grid = rules.read_paste(body.text)
    except rules.BulkInvalid as e:
        raise HTTPException(422, str(e)) from e
    mapping = {h: (body.mapping or rules.guess_mapping(body.target, headers)).get(h, "") for h in headers}
    problems = rules.mapping_problems(body.target, headers, mapping)
    out = BulkPasteOut(target=body.target, preview=body.preview, headers=headers, mapping=mapping, problems=problems, row_count=len(grid))
    if problems:
        return out                      # nothing is tried until every column is understood
    with _db(principal) as s:
        got = repo.paste_rows(s, body.target, body.scope_id, rules.mapped_rows(body.target, headers, grid, mapping), write=not body.preview)
    out.would_add, out.would_update, out.written = got["would_add"], got["would_update"], got["written"]
    out.good = [BulkPasteRowOut(**g) for g in got["good"][:50]]
    out.rejected = [BulkPasteRejectedOut(**r) for r in got["rejected"][:200]]
    return out
