"""PLC change tracking (brief 97): program versions per machine, what changed, and faults before/after.

GET   /machines/{id}/plc-versions              versions, newest first (paged)
POST  /machines/{id}/plc-versions              import an L5X export as a version (same file twice = one version)
POST  /machines/{id}/plc-versions/sync         make versions of the machine's earlier L5X imports (machine
                                               ingest, collector folder watcher)
PATCH /plc-versions/{version_id}               the version's note
GET   /machines/{id}/plc-diff?from=&to=        rung / tag / I/O / alarm-bit diff (default: latest vs previous)
GET   /plc-changes/{change_id}                 one kept diff (deep link from an incident or 8D)
POST  /plc-changes/{change_id}/attach          attach a diff as evidence to an incident or a 3D/8D report
POST  /plc-changes/{change_id}/summary         plain-language summary (AI, labelled; rule summary without AI)
GET   /machines/{id}/plc-timeline?days=        versions against faults, downtime and incidents, with flags
GET   /lines/{id}/plc-timeline?days=           the same for every machine of a line (line-first roll-up)

Fixed rules decide: the diff is ``parser.formats.logic_diff`` (text analysis of two exported files) and the
"fault rate changed after version X" flag is rule PLC-CHANGE-FR-1 below (counts in equal windows either side of
the import). The AI only rewords a diff and cites its rungs; it never suggests online edits.

Read-only always: versions come from exported files; nothing here connects to or writes to a PLC.
"""
from __future__ import annotations

import hashlib
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Literal, Optional, Sequence
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

from ..db import tenant_db
from ..deps import read_upload, require

router = APIRouter(tags=["plc-changes"])
log = logging.getLogger("api.plc_versions")

MAX_PROGRAM_BYTES = 30 * 1024 * 1024
MAX_SYNC_DOCUMENTS = 50
DEFAULT_TIMELINE_DAYS = 90
MAX_TIMELINE_DAYS = 365
READ_ONLY_NOTE = ("Read-only: versions are exported program files. Nothing here connects to or changes the PLC; "
                  "changes go through your site's change process.")

# ---- rule PLC-CHANGE-FR-1: fault rate before / after a version ------------------------------------

FR_RULE_KEY = "PLC-CHANGE-FR-1"
FR_MAX_WINDOW = timedelta(days=7)
FR_MIN_WINDOW = timedelta(days=1)
FR_MIN_EVENTS = 3
FR_FACTOR = 2.0
FR_RULE_TEXT = (
    "Unplanned stops of the machine are counted in two equal windows either side of the version's import time "
    f"(at most {FR_MAX_WINDOW.days} days, cut at the previous and next versions and at now). The fault rate "
    f"'rose' when the window after has at least {FR_MIN_EVENTS} stops and at least {FR_FACTOR:g}x as many as "
    f"before; it 'fell' when the window before had at least {FR_MIN_EVENTS} and the window after at most half as "
    f"many. Windows shorter than {FR_MIN_WINDOW.days} day are 'too soon'. A count, not proof of cause.")
FR_RULE_SOURCE = "Product rule PLC-CHANGE-FR-1 (brief 97): fixed thresholds, deterministic, no AI"


class FaultRate(BaseModel):
    status: Literal["rose", "fell", "no_change", "too_soon"]
    window_hours: float
    before_count: int
    after_count: int
    before_minutes: float
    after_minutes: float
    new_codes: list[str] = Field(default_factory=list, description="Fault codes seen after and not before")
    message: str
    rule: str = FR_RULE_KEY


def _utc(ts: datetime) -> datetime:
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def fault_rate(at: datetime, events: Sequence[Any], *, previous_at: Optional[datetime] = None,
               next_at: Optional[datetime] = None, now: Optional[datetime] = None) -> FaultRate:
    """Rule PLC-CHANGE-FR-1. ``events`` have ``started_at``, ``ended_at`` and ``reason_code``."""
    at = _utc(at)
    now = _utc(now or datetime.now(timezone.utc))
    window = FR_MAX_WINDOW
    if previous_at is not None:
        window = min(window, at - _utc(previous_at))
    window = min(window, (_utc(next_at) if next_at is not None else now) - at)
    window = max(window, timedelta(0))
    before = [e for e in events if at - window <= _utc(e.started_at) < at]
    after = [e for e in events if at <= _utc(e.started_at) < at + window]

    def minutes(xs) -> float:
        return round(sum(max(0.0, (_utc(e.ended_at) - _utc(e.started_at)).total_seconds()) for e in xs) / 60, 1)

    b, a = len(before), len(after)
    codes_before = {e.reason_code for e in before if e.reason_code}
    new_codes = sorted({e.reason_code for e in after if e.reason_code and e.reason_code not in codes_before})
    hours = round(window.total_seconds() / 3600, 1)
    if window < FR_MIN_WINDOW:
        status, msg = "too_soon", f"Too soon to compare: {hours} h either side of this version."
    elif a >= FR_MIN_EVENTS and a >= FR_FACTOR * b:
        status, msg = "rose", f"Fault rate rose after this version: {b} stops before, {a} after ({hours} h each side)."
    elif b >= FR_MIN_EVENTS and a * FR_FACTOR <= b:
        status, msg = "fell", f"Fault rate fell after this version: {b} stops before, {a} after ({hours} h each side)."
    else:
        status, msg = "no_change", f"No clear change: {b} stops before, {a} after ({hours} h each side)."
    return FaultRate(status=status, window_hours=hours, before_count=b, after_count=a, before_minutes=minutes(before),
                     after_minutes=minutes(after), new_codes=new_codes[:20], message=msg)


# ---- schemas --------------------------------------------------------------------------------------

class PlcVersionOut(BaseModel):
    id: UUID
    machine_id: UUID
    document_id: Optional[UUID] = None
    sha256: str
    filename: Optional[str] = None
    controller_name: Optional[str] = None
    source: str
    note: Optional[str] = None
    counts: dict[str, int] = Field(default_factory=dict)
    imported_by: Optional[UUID] = None
    imported_at: datetime


class VersionPage(BaseModel):
    items: list[PlcVersionOut]
    next_cursor: Optional[str] = None


class ChangeHead(BaseModel):
    id: UUID
    counts: dict[str, int]


class PlcImportOut(BaseModel):
    version: PlcVersionOut
    created: bool
    previous_version_id: Optional[UUID] = None
    change: Optional[ChangeHead] = None
    message: str


class SyncOut(BaseModel):
    machine_id: UUID
    added: int
    existing: int
    skipped: int
    versions: list[PlcVersionOut]


class NoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: Optional[str] = Field(default=None, max_length=1000)


class RungChangeOut(BaseModel):
    program: str
    routine: str
    kind: str
    change: str
    citation: str
    before_number: Optional[int] = None
    after_number: Optional[int] = None
    before_text: Optional[str] = None
    after_text: Optional[str] = None
    before_comment: Optional[str] = None
    after_comment: Optional[str] = None
    noise: bool = False
    alarm_related: bool = False


class TagChangeOut(BaseModel):
    scope: str
    name: str
    change: str
    field: str
    category: str
    before: Optional[str] = None
    after: Optional[str] = None
    data_type: Optional[str] = None
    noise: bool = False


class ModuleChangeOut(BaseModel):
    name: str
    change: str
    fields: dict[str, list[Any]] = Field(default_factory=dict)
    before: Optional[dict[str, Any]] = None
    after: Optional[dict[str, Any]] = None


class AlarmChangeOut(BaseModel):
    operand: str
    change: str
    citations: list[str] = Field(default_factory=list)


class StructureChangeOut(BaseModel):
    kind: str
    name: str
    change: str


class PlcLinkOut(BaseModel):
    id: UUID
    change_id: UUID
    incident_id: Optional[UUID] = None
    problem_report_id: Optional[UUID] = None
    note: Optional[str] = None
    created_at: datetime


class DiffOut(BaseModel):
    change_id: UUID
    machine_id: UUID
    from_version: PlcVersionOut
    to_version: PlcVersionOut
    counts: dict[str, int]
    noise: dict[str, int]
    truncated: bool = False
    include_noise: bool = False
    rungs: list[RungChangeOut]
    tags: list[TagChangeOut]
    modules: list[ModuleChangeOut]
    alarms: list[AlarmChangeOut]
    structure: list[StructureChangeOut]
    warnings: list[str] = Field(default_factory=list)
    links: list[PlcLinkOut] = Field(default_factory=list)
    read_only_note: str = READ_ONLY_NOTE


class AttachIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    incident_id: Optional[UUID] = None
    problem_report_id: Optional[UUID] = None
    note: Optional[str] = Field(default=None, max_length=1000)


class AttachOut(BaseModel):
    link: PlcLinkOut
    created: bool
    incident_event_added: bool = False
    url: str


class PlcSummaryOut(BaseModel):
    change_id: UUID
    label: str
    ai_status: str
    summary: str
    highlights: list[str]
    citations: list[str]
    read_only_note: str
    dropped: int


class FaultEventOut(BaseModel):
    id: UUID
    machine_id: Optional[UUID] = None
    started_at: datetime
    ended_at: datetime
    minutes: float
    reason_code: Optional[str] = None
    reason_text: Optional[str] = None


class PlcIncidentOut(BaseModel):
    id: UUID
    machine_id: Optional[UUID] = None
    title: str
    status: str
    fault_code: Optional[str] = None
    started_at: datetime


class TimelineVersion(PlcVersionOut):
    machine_name: str
    previous_version_id: Optional[UUID] = None
    change_id: Optional[UUID] = None
    change_counts: dict[str, int] = Field(default_factory=dict)
    fault_rate: Optional[FaultRate] = None


class PlcRuleOut(BaseModel):
    key: str = FR_RULE_KEY
    text: str = FR_RULE_TEXT
    source: str = FR_RULE_SOURCE


class PlcMachineRefOut(BaseModel):
    id: UUID
    name: str


class TimelineOut(BaseModel):
    scope: Literal["machine", "line"]
    line_id: Optional[UUID] = None
    machine_id: Optional[UUID] = None
    machines: list[PlcMachineRefOut]
    start: datetime
    end: datetime
    versions: list[TimelineVersion]
    events: list[FaultEventOut]
    incidents: list[PlcIncidentOut]
    flagged: list[UUID] = Field(default_factory=list, description="Versions after which the fault rate rose")
    rule: PlcRuleOut = Field(default_factory=PlcRuleOut)
    read_only_note: str = READ_ONLY_NOTE


# ---- dependencies (overridable in tests) ----------------------------------------------------------

def get_program_reader() -> Callable[[Any, Any], bytes]:
    """(principal, store document) -> the file's bytes, from the shared document store."""
    def _read(principal, doc) -> bytes:
        from jobqueue import get_documents

        ref = doc.storage_ref
        if ref.startswith(f"{principal.tenant_id}/"):          # machine ingest stores "<tenant>/<ref>"
            ref = ref[len(str(principal.tenant_id)) + 1:]
        return get_documents().get(ref, principal.tenant_id)
    return _read


def get_program_writer() -> Callable[[bytes, str, str], str]:
    """(bytes, filename, tenant) -> storage ref."""
    from .jobs import _store_document
    return _store_document


def get_summary_llm():
    """The provider, or None when none is configured (the summary then comes from the diff alone)."""
    from ai.core.config import get_llm

    try:
        return get_llm()
    except Exception:  # noqa: BLE001 - not configured: degrade, never 503
        return None


# ---- helpers --------------------------------------------------------------------------------------

def _need(principal: Any, *scopes: str) -> None:
    for scope in scopes:
        if not principal.has_scope(scope):
            raise HTTPException(403, f"Missing scope: {scope}")


def _repo():
    from store import plc_versions
    return plc_versions


def _v(v: Any) -> PlcVersionOut:
    return PlcVersionOut(id=v.id, machine_id=v.machine_id, document_id=v.document_id, sha256=v.sha256,
                      filename=v.filename, controller_name=v.controller_name, source=v.source, note=v.note,
                      counts={k: int(x) for k, x in (v.counts or {}).items() if isinstance(x, (int, float))},
                      imported_by=v.imported_by, imported_at=v.imported_at)


def _link(x: Any) -> PlcLinkOut:
    return PlcLinkOut(id=x.id, change_id=x.change_id, incident_id=x.incident_id, problem_report_id=x.problem_report_id,
                   note=x.note, created_at=x.created_at)


def _program_counts(ix: Any) -> dict[str, int]:
    return {"programs": len(ix.programs), "routines": len(ix.logic_map.routines),
            "rungs": sum(r.kind == "rung" for r in ix.rungs), "st_lines": sum(r.kind == "line" for r in ix.rungs),
            "tags": len(ix.all_tags()), "modules": sum(not d.is_controller for d in ix.devices)}


def _parse(data: bytes) -> Any:
    """Validate an L5X export and index it. L5XParseError (422 PARSER_L5X_INVALID) for anything else."""
    from parser.formats.logic_trace import build_logic_index

    if len(data) > MAX_PROGRAM_BYTES:
        raise HTTPException(413, f"Program file is larger than {MAX_PROGRAM_BYTES // (1024 * 1024)} MB")
    return build_logic_index(data)


def _diff_dict(before: bytes, after: bytes) -> dict[str, Any]:
    from parser.formats.logic_diff import diff_logic

    return diff_logic(before, after).to_dict(include_noise=True)


def _read_version(s: Any, principal: Any, reader: Callable, v: Any) -> bytes:
    import store

    if v.document_id is None:
        raise HTTPException(409, "The file of this version is no longer stored, so it cannot be compared")
    doc = store.documents.get(s, v.document_id)
    data = reader(principal, doc)
    if len(data) > MAX_PROGRAM_BYTES:
        raise HTTPException(413, "Program file too large to compare")
    return data


def _ensure_change(s: Any, principal: Any, reader: Callable, a: Any, b: Any) -> Any:
    repo = _repo()
    got = repo.find_change(s, a.id, b.id)
    if got is not None:
        return got
    summary = _diff_dict(_read_version(s, principal, reader, a), _read_version(s, principal, reader, b))
    return repo.save_change(s, a.id, b.id, summary)


def _diff_out(change: Any, a: Any, b: Any, links: list, include_noise: bool) -> DiffOut:
    sm = change.summary or {}

    def keep(xs):
        return [x for x in xs if include_noise or not x.get("noise")]

    return DiffOut(change_id=change.id, machine_id=change.machine_id, from_version=_v(a), to_version=_v(b),
                   counts=sm.get("counts", {}), noise=sm.get("noise", {}), truncated=bool(sm.get("truncated")),
                   include_noise=include_noise, rungs=[RungChangeOut(**r) for r in keep(sm.get("rungs", []))],
                   tags=[TagChangeOut(**t) for t in keep(sm.get("tags", []))],
                   modules=[ModuleChangeOut(**m) for m in sm.get("modules", [])],
                   alarms=[AlarmChangeOut(**x) for x in sm.get("alarms", [])],
                   structure=[StructureChangeOut(**x) for x in sm.get("structure", [])],
                   warnings=sm.get("warnings", []), links=[_link(x) for x in links])


def _record(s: Any, principal: Any, writer: Callable, reader: Callable, machine_id: UUID, data: bytes,
            filename: str, *, source: str, note: Optional[str], ix: Any) -> PlcImportOut:
    import store

    repo = _repo()
    store.machines.get(s, machine_id)                           # 404 for a missing or other-tenant machine
    sha = hashlib.sha256(data).hexdigest()
    existing = store.documents.get_by_sha256(s, sha)
    if existing is not None:
        doc = existing
    else:
        ref = writer(data, filename, principal.tenant_id)
        doc = store.documents.create(s, "l5x", filename, sha, len(data), ref)
    res = repo.record_version(s, machine_id, sha256=sha, document_id=doc.id, filename=filename,
                              controller_name=ix.controller_name, source=source, note=note,
                              counts=_program_counts(ix))
    change = None
    if res.created and res.previous is not None and res.previous.document_id is not None:
        try:
            before = _read_version(s, principal, reader, res.previous)
            change = repo.save_change(s, res.previous.id, res.version.id, _diff_dict(before, data))
        except Exception as exc:  # noqa: BLE001 - the version is kept; the diff is made when first opened
            log.warning("plc_diff_on_import_failed", extra={"error_class": type(exc).__name__})
    if res.created:
        msg = "New version imported." + (" Compared with the previous version." if change else "")
    else:
        msg = "This exact file is already a version of this machine; nothing new was added."
    return PlcImportOut(version=_v(res.version), created=res.created,
                     previous_version_id=res.previous.id if res.previous else None,
                     change=ChangeHead(id=change.id, counts=change.summary.get("counts", {})) if change else None,
                     message=msg)


def _window(days: int, end: Optional[datetime]) -> tuple[datetime, datetime]:
    end = _utc(end) if end else datetime.now(timezone.utc)
    return end - timedelta(days=days), end


def _timeline(s: Any, machines: list, *, scope: str, start: datetime, end: datetime, line_id: Optional[UUID] = None,
              machine_id: Optional[UUID] = None) -> TimelineOut:
    repo = _repo()
    ids = [m.id for m in machines]
    names = {m.id: m.name for m in machines}
    versions = repo.all_versions(s, ids)
    changes = {(c.from_version_id, c.to_version_id): c for c in repo.list_changes(s, ids)}
    # fault windows reach up to 7 days before the first shown version
    events_all = repo.fault_events(s, ids, start - FR_MAX_WINDOW, end + FR_MAX_WINDOW)
    now = datetime.now(timezone.utc)
    out: list[TimelineVersion] = []
    by_machine: dict[UUID, list] = {}
    for v in versions:
        by_machine.setdefault(v.machine_id, []).append(v)
    for mid, vs in by_machine.items():
        evs = [e for e in events_all if e.machine_id == mid]
        for i, v in enumerate(vs):
            prev = vs[i - 1] if i else None
            nxt = vs[i + 1] if i + 1 < len(vs) else None
            at = _utc(v.imported_at)
            baseline = at < start and nxt is not None and _utc(nxt.imported_at) >= start   # in force at the start
            if not (start <= at < end or baseline):
                continue
            ch = changes.get((prev.id, v.id)) if prev else None
            fr = fault_rate(v.imported_at, evs, previous_at=prev.imported_at if prev else None,
                            next_at=nxt.imported_at if nxt else None, now=now)
            out.append(TimelineVersion(**_v(v).model_dump(), machine_name=names.get(mid, ""),
                                       previous_version_id=prev.id if prev else None, change_id=ch.id if ch else None,
                                       change_counts=(ch.summary or {}).get("counts", {}) if ch else {},
                                       fault_rate=fr))
    out.sort(key=lambda x: (x.imported_at, str(x.id)))
    events = [FaultEventOut(id=e.id, machine_id=e.machine_id, started_at=e.started_at, ended_at=e.ended_at,
                            minutes=round(e.minutes, 1), reason_code=e.reason_code, reason_text=e.reason_text)
              for e in events_all if start <= _utc(e.started_at) < end]
    incidents = [PlcIncidentOut(id=i.id, machine_id=i.machine_id, title=i.title, status=i.status,
                             fault_code=i.fault_code, started_at=i.started_at)
                 for i in repo.incidents_between(s, ids, start, end)]
    return TimelineOut(scope=scope, line_id=line_id, machine_id=machine_id,  # type: ignore[arg-type]
                       machines=[PlcMachineRefOut(id=m.id, name=m.name) for m in machines], start=start, end=end,
                       versions=out, events=events, incidents=incidents,
                       flagged=[v.id for v in out if v.fault_rate and v.fault_rate.status == "rose"])


# ---- routes ---------------------------------------------------------------------------------------

@router.get("/machines/{machine_id}/plc-versions", response_model=VersionPage)
async def list_plc_versions(machine_id: UUID, cursor: Optional[str] = None,
                            limit: int = Query(default=50, ge=1, le=200),
                            principal=Depends(require("plant:read"))) -> VersionPage:
    _need(principal, "plant:read")
    def run():
        with tenant_db(principal) as s:
            page = _repo().list_versions(s, machine_id, cursor=cursor, limit=limit)
            return VersionPage(items=[_v(v) for v in page.items], next_cursor=page.next_cursor)
    return await run_in_threadpool(run)


@router.post("/machines/{machine_id}/plc-versions", status_code=201, response_model=PlcImportOut)
async def import_plc_version(machine_id: UUID, request: Request,
                             source: Literal["upload", "collector"] = Query(
                                 default="upload", description="collector: a folder-watcher re-upload"),
                             principal=Depends(require("plant:write")),
                             writer=Depends(get_program_writer), reader=Depends(get_program_reader)) -> PlcImportOut:
    _need(principal, "plant:write")
    filename, data, fields = await read_upload(request, MAX_PROGRAM_BYTES, fields=("note",))
    note = (fields.get("note") or "").strip() or None
    if note and len(note) > 1000:
        raise HTTPException(422, "note must be at most 1000 characters")
    ix = await run_in_threadpool(_parse, data)

    def run():
        with tenant_db(principal) as s:
            return _record(s, principal, writer, reader, machine_id, data, filename, source=source, note=note, ix=ix)
    out = await run_in_threadpool(run)
    log.info("plc_version.import", extra={"event": "plc_version.import", "was_created": out.created,
                                          "source": source, "diffed": out.change is not None})
    return out


@router.post("/machines/{machine_id}/plc-versions/sync", response_model=SyncOut)
async def sync_plc_versions(machine_id: UUID, principal=Depends(require("plant:write")),
                            reader=Depends(get_program_reader)) -> SyncOut:
    """Versions from the machine's earlier L5X imports (machine ingest, collector folder watcher), oldest first."""
    _need(principal, "plant:write")
    import store

    def run():
        repo = _repo()
        added = existing = skipped = 0
        out: list[PlcVersionOut] = []
        with tenant_db(principal) as s:
            store.machines.get(s, machine_id)
            docs = [d for d in store.documents.list_by_machine(s, machine_id, limit=MAX_SYNC_DOCUMENTS).items
                    if d.kind == "l5x" and d.sha256]
            docs.sort(key=lambda d: (_utc(d.created_at), str(d.id)))
            prev = None
            for d in docs:
                try:
                    data = reader(principal, d)
                    ix = _parse(data)
                except Exception as exc:  # noqa: BLE001 - unreadable file: skipped, others still sync
                    log.warning("plc_version_sync_unreadable", extra={"error_class": type(exc).__name__})
                    skipped += 1
                    continue
                res = repo.record_version(s, machine_id, sha256=d.sha256, document_id=d.id, filename=d.filename,
                                          controller_name=ix.controller_name, source="sync",
                                          counts=_program_counts(ix), imported_at=_utc(d.created_at))
                if res.created:
                    added += 1
                    if res.previous is not None:
                        try:
                            before = prev if prev and prev[0] == res.previous.id else (
                                res.previous.id, _read_version(s, principal, reader, res.previous))
                            repo.save_change(s, res.previous.id, res.version.id, _diff_dict(before[1], data))
                        except Exception as exc:  # noqa: BLE001 - made on first open instead
                            log.warning("plc_diff_on_sync_failed", extra={"error_class": type(exc).__name__})
                else:
                    existing += 1
                prev = (res.version.id, data)
                out.append(_v(res.version))
        return SyncOut(machine_id=machine_id, added=added, existing=existing, skipped=skipped, versions=out)
    return await run_in_threadpool(run)


@router.patch("/plc-versions/{version_id}", response_model=PlcVersionOut)
async def set_plc_version_note(version_id: UUID, body: NoteIn, principal=Depends(require("plant:write"))) -> PlcVersionOut:
    _need(principal, "plant:write")
    def run():
        with tenant_db(principal) as s:
            return _v(_repo().set_note(s, version_id, body.note))
    return await run_in_threadpool(run)


@router.get("/machines/{machine_id}/plc-diff", response_model=DiffOut)
async def plc_diff(machine_id: UUID,
                   from_version: Optional[UUID] = Query(default=None, alias="from"),
                   to_version: Optional[UUID] = Query(default=None, alias="to"),
                   include_noise: bool = Query(default=False, description="Show comment-only, reordered rungs "
                                                                          "and runtime values too"),
                   principal=Depends(require("plant:read")), reader=Depends(get_program_reader)) -> DiffOut:
    _need(principal, "plant:read")
    def run():
        repo = _repo()
        with tenant_db(principal) as s:
            if to_version is not None:
                b = repo.get_version(s, to_version)
            else:
                page = repo.list_versions(s, machine_id, limit=1)
                if not page.items:
                    raise HTTPException(404, "No PLC program versions for this machine yet")
                b = page.items[0]
            a = repo.get_version(s, from_version) if from_version is not None else repo.previous_version(s, b)
            if a is None:
                raise HTTPException(404, "Only one version so far: import another export to compare")
            if a.machine_id != machine_id or b.machine_id != machine_id:
                raise HTTPException(404, "Version not found for this machine")
            change = _ensure_change(s, principal, reader, a, b)
            return _diff_out(change, a, b, repo.list_links(s, change.id), include_noise)
    return await run_in_threadpool(run)


@router.get("/plc-changes/{change_id}", response_model=DiffOut)
async def get_plc_change(change_id: UUID, include_noise: bool = False,
                         principal=Depends(require("plant:read"))) -> DiffOut:
    _need(principal, "plant:read")
    def run():
        repo = _repo()
        with tenant_db(principal) as s:
            c = repo.get_change(s, change_id)
            return _diff_out(c, repo.get_version(s, c.from_version_id), repo.get_version(s, c.to_version_id),
                             repo.list_links(s, c.id), include_noise)
    return await run_in_threadpool(run)


def _incident_event(s: Any, incident_id: UUID, change: Any, a: Any, b: Any, url: str) -> bool:
    """Add the diff to the incident's timeline as an observation (brief 88), when that store is on this build."""
    import store

    inc = getattr(store, "incidents", None)
    if inc is None or not hasattr(inc, "add_event"):
        return False
    c = (change.summary or {}).get("counts", {})
    text = (f"PLC program change attached as evidence: {a.filename or 'version'} -> {b.filename or 'version'} "
            f"({c.get('rungs_changed', 0)} rungs changed, {c.get('rungs_added', 0)} added, "
            f"{c.get('rungs_removed', 0)} removed, {c.get('tags_changed', 0)} tags). Diff: {url}")
    try:
        inc.add_event(s, incident_id, inc.EventIn(kind="observation", text=text[:4000]))
        return True
    except Exception as exc:  # noqa: BLE001 - a closed incident keeps the link without a timeline event
        log.warning("plc_change_incident_event_failed", extra={"error_class": type(exc).__name__})
        return False


@router.post("/plc-changes/{change_id}/attach", response_model=AttachOut)
async def attach_plc_change(change_id: UUID, body: AttachIn, principal=Depends(require("plant:write"))) -> AttachOut:
    _need(principal, "plant:write")
    if (body.incident_id is None) == (body.problem_report_id is None):
        raise HTTPException(422, "Give exactly one of incident_id or problem_report_id")

    def run():
        repo = _repo()
        with tenant_db(principal) as s:
            c = repo.get_change(s, change_id)
            url = f"/machines/{c.machine_id}/changes?change={c.id}"
            link, created = repo.attach(s, change_id, incident_id=body.incident_id,
                                        problem_report_id=body.problem_report_id, note=body.note)
            event = False
            if created and body.incident_id is not None:
                event = _incident_event(s, body.incident_id, c, repo.get_version(s, c.from_version_id),
                                        repo.get_version(s, c.to_version_id), url)
            return AttachOut(link=_link(link), created=created, incident_event_added=event, url=url)
    out = await run_in_threadpool(run)
    log.info("plc_change.attach", extra={"event": "plc_change.attach", "was_created": out.created,
                                         "target": "incident" if body.incident_id else "problem_report"})
    return out


@router.post("/plc-changes/{change_id}/summary", response_model=PlcSummaryOut)
async def summarise_plc_change(change_id: UUID, principal=Depends(require("ai:use")),
                               llm=Depends(get_summary_llm)) -> PlcSummaryOut:
    from ai.features.plc_diff_summary import summarise_diff

    _need(principal, "ai:use", "plant:read")

    def load():
        with tenant_db(principal) as s:
            return _repo().get_change(s, change_id)
    c = await run_in_threadpool(load)
    started = time.monotonic()
    out = await run_in_threadpool(summarise_diff, llm, c.summary or {})
    _log_usage(principal, out, int((time.monotonic() - started) * 1000))
    return PlcSummaryOut(change_id=c.id, label=out.label, ai_status=out.ai_status, summary=out.summary,
                      highlights=out.highlights, citations=out.citations, read_only_note=out.read_only_note,
                      dropped=out.dropped)


def _log_usage(principal: Any, e: Any, latency_ms: int) -> None:
    import store
    from ai.features.plc_diff_summary import FEATURE

    from .. import db

    if not e.model or not (e.usage.input_tokens or e.usage.output_tokens):
        return
    try:
        with store.service_session(db.get_engine()) as svc:
            store.llm_call_log.record(svc, tenant_id=principal.tenant_id, feature=FEATURE, model=e.model,
                                      input_tokens=e.usage.input_tokens, output_tokens=e.usage.output_tokens,
                                      latency_ms=latency_ms, cost_usd=0.0)
    except Exception as exc:  # noqa: BLE001 - usage logging never fails the answer
        log.warning("llm_call_log_failed", extra={"error_class": type(exc).__name__})


@router.get("/machines/{machine_id}/plc-timeline", response_model=TimelineOut)
async def machine_plc_timeline(machine_id: UUID,
                               days: int = Query(default=DEFAULT_TIMELINE_DAYS, ge=1, le=MAX_TIMELINE_DAYS),
                               end: Optional[datetime] = None,
                               principal=Depends(require("plant:read"))) -> TimelineOut:
    _need(principal, "plant:read")
    def run():
        with tenant_db(principal) as s:
            m = _repo().get_machine(s, machine_id)
            start, stop = _window(days, end)
            return _timeline(s, [m], scope="machine", start=start, end=stop, line_id=m.line_id, machine_id=m.id)
    return await run_in_threadpool(run)


@router.get("/lines/{line_id}/plc-timeline", response_model=TimelineOut)
async def line_plc_timeline(line_id: UUID,
                            days: int = Query(default=DEFAULT_TIMELINE_DAYS, ge=1, le=MAX_TIMELINE_DAYS),
                            end: Optional[datetime] = None,
                            principal=Depends(require("plant:read"))) -> TimelineOut:
    _need(principal, "plant:read")
    def run():
        with tenant_db(principal) as s:
            ms = _repo().line_machines(s, line_id)
            start, stop = _window(days, end)
            return _timeline(s, ms, scope="line", start=start, end=stop, line_id=line_id)
    return await run_in_threadpool(run)


__all__ = ["AttachOut", "DiffOut", "FaultRate", "PlcImportOut", "PlcSummaryOut", "TimelineOut", "PlcVersionOut", "fault_rate",
           "get_program_reader", "get_program_writer", "get_summary_llm", "router"]

# Old names kept as aliases: the classes were renamed so OpenAPI schema names stay unique.
ImportOut = PlcImportOut
IncidentOut = PlcIncidentOut
LinkOut = PlcLinkOut
MachineRefOut = PlcMachineRefOut
RuleOut = PlcRuleOut
SummaryOut = PlcSummaryOut
VersionOut = PlcVersionOut
