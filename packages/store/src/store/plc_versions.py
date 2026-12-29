"""PLC program versions per machine (brief 97): versions, diffs between them, evidence links, timeline facts.

* ``record_version``: every L5X export imported for a machine becomes a version, deduped by the file's sha256
  (importing the same file again returns the existing version). Sources: ``upload`` (a person on the changes
  page), ``collector`` (a folder-watcher re-upload), ``sync`` (the machine's earlier imports, picked up later).
* ``save_change`` / ``get_change``: the diff between two versions, kept as summary JSON (built by
  ``parser.formats.logic_diff``; this module stores it and never judges it).
* ``attach``: a diff as evidence on an incident (brief 88) or a 3D/8D report (brief 89). Idempotent.
* ``fault_events`` / ``incidents_between`` / ``line_machines``: the facts a change timeline lines up against
  versions (unplanned downtime and fault stops from ``downtime_event``, incidents), for one machine or a line.

Every query runs under the caller's tenant (RLS). Read-only toward plant systems: versions come from
exported files only; nothing here talks to a PLC.
"""
from __future__ import annotations

import builtins
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from ._sql import one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .walkdowns import uuid7

SOURCES = ("upload", "collector", "sync")
MAX_NOTE = 1000
MAX_FILENAME = 255
MAX_CONTROLLER = 200
MAX_VERSIONS = 500                 # versions read for one timeline
MAX_EVENTS = 5000                  # fault / downtime events read for one timeline
MAX_INCIDENTS = 500
MAX_MACHINES = 200                 # machines of one line
MAX_SUMMARY_BYTES = 2_000_000
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

_V_COLS = ("id, machine_id, document_id, sha256, filename, controller_name, source, note, counts, imported_by, "
           "imported_at, created_at")
_C_COLS = "id, machine_id, from_version_id, to_version_id, summary, created_at"
_L_COLS = "id, change_id, incident_id, problem_report_id, note, created_by, created_at"


# ---- types ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class PlcVersion:
    id: UUID
    machine_id: UUID
    document_id: Optional[UUID]
    sha256: str
    filename: Optional[str]
    controller_name: Optional[str]
    source: str
    note: Optional[str]
    counts: dict[str, Any]
    imported_by: Optional[UUID]
    imported_at: datetime
    created_at: datetime


@dataclass(frozen=True)
class PlcChange:
    id: UUID
    machine_id: UUID
    from_version_id: UUID
    to_version_id: UUID
    summary: dict[str, Any]
    created_at: datetime


@dataclass(frozen=True)
class ChangeLink:
    id: UUID
    change_id: UUID
    incident_id: Optional[UUID]
    problem_report_id: Optional[UUID]
    note: Optional[str]
    created_by: Optional[UUID]
    created_at: datetime


@dataclass(frozen=True)
class FaultEvent:
    id: UUID
    machine_id: Optional[UUID]
    started_at: datetime
    ended_at: datetime
    reason_code: Optional[str]
    reason_text: Optional[str]

    @property
    def minutes(self) -> float:
        return max(0.0, (self.ended_at - self.started_at).total_seconds() / 60)


@dataclass(frozen=True)
class IncidentRef:
    id: UUID
    machine_id: Optional[UUID]
    title: str
    status: str
    fault_code: Optional[str]
    started_at: datetime


@dataclass(frozen=True)
class MachineRef:
    id: UUID
    name: str
    line_id: Optional[UUID] = None


@dataclass(frozen=True)
class RecordResult:
    version: PlcVersion
    created: bool
    previous: Optional[PlcVersion] = None
    extra: dict[str, Any] = field(default_factory=dict)


# ---- helpers -------------------------------------------------------------------------------------

def _bad(name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name})


def _json(v: Any) -> dict[str, Any]:
    if isinstance(v, str):
        v = json.loads(v)
    return dict(v or {})


def _v(r: Any) -> PlcVersion:
    return PlcVersion(id=r.id, machine_id=r.machine_id, document_id=r.document_id, sha256=r.sha256,
                      filename=r.filename, controller_name=r.controller_name, source=r.source, note=r.note,
                      counts=_json(r.counts), imported_by=r.imported_by, imported_at=r.imported_at,
                      created_at=r.created_at)


def _c(r: Any) -> PlcChange:
    return PlcChange(id=r.id, machine_id=r.machine_id, from_version_id=r.from_version_id,
                     to_version_id=r.to_version_id, summary=_json(r.summary), created_at=r.created_at)


def _l(r: Any) -> ChangeLink:
    return ChangeLink(id=r.id, change_id=r.change_id, incident_id=r.incident_id,
                      problem_report_id=r.problem_report_id, note=r.note, created_by=r.created_by,
                      created_at=r.created_at)


def _text(v: Optional[str], name: str, limit: int) -> Optional[str]:
    if v is None:
        return None
    if not isinstance(v, str):
        raise _bad(name, f"{name} must be text")
    v = v.strip()
    if len(v) > limit:
        raise _bad(name, f"{name} must be at most {limit} characters")
    return v or None


def _aware(ts: datetime, name: str) -> datetime:
    if not isinstance(ts, datetime) or ts.tzinfo is None:
        raise _bad(name, f"{name} must be a timezone-aware time")
    return ts.astimezone(timezone.utc)


# ---- versions ------------------------------------------------------------------------------------

def record_version(s: TenantSession, machine_id: UUID, *, sha256: str, document_id: Optional[UUID] = None,
                   filename: Optional[str] = None, controller_name: Optional[str] = None, source: str = "upload",
                   note: Optional[str] = None, counts: Optional[Mapping[str, Any]] = None,
                   imported_at: Optional[datetime] = None) -> RecordResult:
    """Add a version for this machine, or return the existing one with the same file hash (``created`` False)."""
    sha = (sha256 or "").lower()
    if not _SHA256.match(sha):
        raise _bad("sha256", "sha256 must be 64 hex characters")
    if source not in SOURCES:
        raise _bad("source", f"source must be one of {list(SOURCES)}")
    filename = _text(filename, "filename", MAX_FILENAME)
    controller_name = _text(controller_name, "controller_name", MAX_CONTROLLER)
    note = _text(note, "note", MAX_NOTE)
    at = _aware(imported_at, "imported_at") if imported_at is not None else None
    require_visible(s, "machine", machine_id)
    if document_id is not None:
        require_visible(s, "document", document_id)
    r = one_or_none(
        s, f"insert into plc_version (id, tenant_id, machine_id, document_id, sha256, filename, controller_name, "
           f"source, note, counts, imported_by, imported_at) values (:id, :t, :m, :doc, :sha, :fn, :cn, :src, :note, "
           f"cast(:counts as jsonb), :by, coalesce(:at, now())) "
           f"on conflict (tenant_id, machine_id, sha256) do nothing returning {_V_COLS}",
        id=uuid7(), t=s.tenant_id, m=machine_id, doc=document_id, sha=sha, fn=filename, cn=controller_name,
        src=source, note=note, counts=json.dumps(dict(counts or {})), by=s.user_id, at=at)
    if r is not None:
        v = _v(r)
        return RecordResult(v, True, previous_version(s, v))
    existing = one_or_none(s, f"select {_V_COLS} from plc_version where machine_id = :m and sha256 = :sha",
                           m=machine_id, sha=sha)
    if existing is None:  # pragma: no cover - only if the row vanished between statements
        raise StoreNotFound("plc version not found after dedupe", details={"table": "plc_version"})
    v = _v(existing)
    return RecordResult(v, False, previous_version(s, v))


def get_version(s: TenantSession, version_id: UUID) -> PlcVersion:
    r = one_or_none(s, f"select {_V_COLS} from plc_version where id = :id", id=version_id)
    if r is None:
        raise StoreNotFound(f"plc version {version_id} not found",
                            details={"table": "plc_version", "id": str(version_id)})
    return _v(r)


def list_versions(s: TenantSession, machine_id: UUID, *, cursor: Optional[str] = None,
                  limit: Optional[int] = None) -> Page[PlcVersion]:
    """Newest first (by import time, then id)."""
    require_visible(s, "machine", machine_id)
    n = clamp_limit(limit)
    key = decode_cursor("plc_version", cursor)
    where, params = ["machine_id = :m"], {"m": machine_id, "lim": n + 1}
    if key is not None:
        try:
            params.update(at=datetime.fromisoformat(key[0]), after=UUID(key[1]))
        except (ValueError, IndexError) as exc:
            raise _bad("cursor", "cursor is not valid for this list") from exc
        where.append("(imported_at, id) < (:at, :after)")
    got = rows(s, f"select {_V_COLS} from plc_version where {' and '.join(where)} "
                  f"order by imported_at desc, id desc limit :lim", **params)
    items = [_v(r) for r in got[:n]]
    nxt = encode_cursor("plc_version", [items[-1].imported_at.isoformat(), str(items[-1].id)]) \
        if len(got) > n else None
    return Page(items=items, next_cursor=nxt)


def all_versions(s: TenantSession, machine_ids: Sequence[UUID], *, limit: int = MAX_VERSIONS) -> builtins.list[PlcVersion]:
    """Oldest first, for a timeline. Bounded."""
    if not machine_ids:
        return []
    got = rows(s, f"select {_V_COLS} from plc_version where machine_id = any(:ms) "
                  f"order by imported_at, id limit :lim", ms=list(machine_ids), lim=max(1, min(limit, MAX_VERSIONS)))
    return [_v(r) for r in got]


def previous_version(s: TenantSession, v: PlcVersion) -> Optional[PlcVersion]:
    r = one_or_none(s, f"select {_V_COLS} from plc_version where machine_id = :m and (imported_at, id) < (:at, :id) "
                       f"order by imported_at desc, id desc limit 1", m=v.machine_id, at=v.imported_at, id=v.id)
    return _v(r) if r is not None else None


def set_note(s: TenantSession, version_id: UUID, note: Optional[str]) -> PlcVersion:
    note = _text(note, "note", MAX_NOTE)
    r = one_or_none(s, f"update plc_version set note = :n where id = :id returning {_V_COLS}", n=note, id=version_id)
    if r is None:
        raise StoreNotFound(f"plc version {version_id} not found",
                            details={"table": "plc_version", "id": str(version_id)})
    return _v(r)


# ---- changes (diffs) -----------------------------------------------------------------------------

def save_change(s: TenantSession, from_version_id: UUID, to_version_id: UUID,
                summary: Mapping[str, Any]) -> PlcChange:
    """Keep the diff between two versions of one machine (the same pair again replaces the summary)."""
    if from_version_id == to_version_id:
        raise _bad("to_version_id", "a change needs two different versions")
    a, b = get_version(s, from_version_id), get_version(s, to_version_id)
    if a.machine_id != b.machine_id:
        raise _bad("to_version_id", "both versions must belong to the same machine")
    blob = json.dumps(dict(summary), default=str)
    if len(blob.encode()) > MAX_SUMMARY_BYTES:
        raise _bad("summary", "the change summary is too large to keep")
    r = one_or_none(
        s, f"insert into plc_change (id, tenant_id, machine_id, from_version_id, to_version_id, summary) "
           f"values (:id, :t, :m, :a, :b, cast(:sum as jsonb)) "
           f"on conflict (tenant_id, from_version_id, to_version_id) do update set summary = excluded.summary "
           f"returning {_C_COLS}",
        id=uuid7(), t=s.tenant_id, m=a.machine_id, a=a.id, b=b.id, sum=blob)
    return _c(r)


def get_change(s: TenantSession, change_id: UUID) -> PlcChange:
    r = one_or_none(s, f"select {_C_COLS} from plc_change where id = :id", id=change_id)
    if r is None:
        raise StoreNotFound(f"plc change {change_id} not found", details={"table": "plc_change", "id": str(change_id)})
    return _c(r)


def find_change(s: TenantSession, from_version_id: UUID, to_version_id: UUID) -> Optional[PlcChange]:
    r = one_or_none(s, f"select {_C_COLS} from plc_change where from_version_id = :a and to_version_id = :b",
                    a=from_version_id, b=to_version_id)
    return _c(r) if r is not None else None


def list_changes(s: TenantSession, machine_ids: Sequence[UUID], *, limit: int = MAX_VERSIONS) -> builtins.list[PlcChange]:
    if not machine_ids:
        return []
    got = rows(s, f"select {_C_COLS} from plc_change where machine_id = any(:ms) order by created_at desc, id desc "
                  f"limit :lim", ms=list(machine_ids), lim=max(1, min(limit, MAX_VERSIONS)))
    return [_c(r) for r in got]


# ---- evidence links ------------------------------------------------------------------------------

def attach(s: TenantSession, change_id: UUID, *, incident_id: Optional[UUID] = None,
           problem_report_id: Optional[UUID] = None, note: Optional[str] = None) -> tuple[ChangeLink, bool]:
    """Attach a diff to an incident or a 3D/8D report. Returns (link, created); attaching twice is one link."""
    if (incident_id is None) == (problem_report_id is None):
        raise _bad("incident_id", "attach to exactly one incident or one problem report")
    note = _text(note, "note", MAX_NOTE)
    get_change(s, change_id)
    if incident_id is not None:
        require_visible(s, "incident", incident_id)
        col, target = "incident_id", incident_id
    else:
        require_visible(s, "problem_report", problem_report_id)
        col, target = "problem_report_id", problem_report_id
    existing = one_or_none(s, f"select {_L_COLS} from plc_change_link where change_id = :c and {col} = :x",
                           c=change_id, x=target)
    if existing is not None:
        return _l(existing), False
    r = one_or_none(
        s, f"insert into plc_change_link (id, tenant_id, change_id, incident_id, problem_report_id, note, created_by) "
           f"values (:id, :t, :c, :i, :p, :n, :by) returning {_L_COLS}",
        id=uuid7(), t=s.tenant_id, c=change_id, i=incident_id, p=problem_report_id, n=note, by=s.user_id)
    return _l(r), True


def list_links(s: TenantSession, change_id: UUID) -> builtins.list[ChangeLink]:
    return [_l(r) for r in rows(s, f"select {_L_COLS} from plc_change_link where change_id = :c "
                                   f"order by created_at, id", c=change_id)]


def links_for_incident(s: TenantSession, incident_id: UUID) -> builtins.list[ChangeLink]:
    return [_l(r) for r in rows(s, f"select {_L_COLS} from plc_change_link where incident_id = :i "
                                   f"order by created_at, id", i=incident_id)]


# ---- timeline facts ------------------------------------------------------------------------------

def get_machine(s: TenantSession, machine_id: UUID) -> MachineRef:
    r = one_or_none(s, "select id, name, line_id from machine where id = :id", id=machine_id)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    return MachineRef(r.id, r.name, r.line_id)


def line_machines(s: TenantSession, line_id: UUID) -> builtins.list[MachineRef]:
    require_visible(s, "line", line_id)
    got = rows(s, "select id, name, line_id from machine where line_id = :l order by name, id limit :lim",
               l=line_id, lim=MAX_MACHINES)
    return [MachineRef(r.id, r.name, r.line_id) for r in got]


def fault_events(s: TenantSession, machine_ids: Sequence[UUID], start: datetime, end: datetime, *,
                 limit: int = MAX_EVENTS) -> builtins.list[FaultEvent]:
    """Unplanned stops (downtime and faults) of these machines that started in [start, end), oldest first."""
    if not machine_ids:
        return []
    start, end = _aware(start, "start"), _aware(end, "end")
    got = rows(s, "select id, machine_id, started_at, ended_at, reason_code, reason_text from downtime_counted "
                  "where machine_id = any(:ms) and not planned and started_at >= :a and started_at < :b "
                  "order by started_at, id limit :lim",
               ms=list(machine_ids), a=start, b=end, lim=max(1, min(limit, MAX_EVENTS)))
    return [FaultEvent(r.id, r.machine_id, r.started_at, r.ended_at, r.reason_code, r.reason_text) for r in got]


def incidents_between(s: TenantSession, machine_ids: Sequence[UUID], start: datetime, end: datetime, *,
                      limit: int = MAX_INCIDENTS) -> builtins.list[IncidentRef]:
    if not machine_ids:
        return []
    start, end = _aware(start, "start"), _aware(end, "end")
    got = rows(s, "select id, machine_id, title, status, fault_code, started_at from incident "
                  "where machine_id = any(:ms) and started_at >= :a and started_at < :b "
                  "order by started_at, id limit :lim",
               ms=list(machine_ids), a=start, b=end, lim=max(1, min(limit, MAX_INCIDENTS)))
    return [IncidentRef(r.id, r.machine_id, r.title, r.status, r.fault_code, r.started_at) for r in got]


__all__ = ["ChangeLink", "FaultEvent", "IncidentRef", "MachineRef", "PlcChange", "PlcVersion", "RecordResult",
           "SOURCES", "all_versions", "attach", "fault_events", "find_change", "get_change", "get_machine",
           "get_version", "incidents_between", "line_machines", "links_for_incident", "list_changes", "list_links",
           "list_versions", "previous_version", "record_version", "save_change", "set_note"]
