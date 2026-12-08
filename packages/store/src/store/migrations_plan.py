"""Migration center (brief 105): projects, their step log, and per-tenant mapping templates.

A project moves one plant (or one line first) from a source system to Racklore through phases:
discover -> line_pilot -> parallel_run -> expand -> cutover (optional, the customer's decision). Every
map / dry run / import / re-sync / phase change / cut-over edit is kept as an insert-only step with its
counts and report. Nothing here writes to a source system, and nothing is deleted in any phase.
This module stores; parsing, dry runs and reconciliation are ``parser.migration``.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .walkdowns import uuid7

PHASES = ("discover", "line_pilot", "parallel_run", "expand", "cutover")
SCOPES = ("line", "plant")
STEP_KINDS = ("map", "dry_run", "import", "resync", "phase", "cutover")
STATUSES = ("done", "warning", "failed")
KEYED_ENTITIES = ("assets", "work_orders", "downtime", "production")
#: Workflows a customer may move first, and what may stay in the source system (cut-over checklist).
MOVE_FIRST = ("troubleshooting", "incidents", "shift_report", "spares", "pm_insights", "walkdowns", "kpis")
STAYS_IN_SOURCE = ("work_order_execution", "pm_scheduling", "purchasing", "inventory", "asset_master")
MAX_TEMPLATE_FIELDS = 40
MAX_EXISTING = 20_000
MAX_KEYS = 200_000
_SOURCE = re.compile(r"^[a-z0-9_]{1,40}$")
_ENTITY = re.compile(r"^[a-z_]{1,40}$")
_CURSOR_P, _CURSOR_S = "migration_project", "migration_step"
# (issue kind, count key) shown as open issues from the latest step per entity
_ISSUES = (("rejected_rows", "rejected"), ("duplicates", "duplicates"), ("unmatched_machines", "unmatched"),
           ("missing_in_racklore", "missing"))


@dataclass(frozen=True)
class MigrationProject:
    id: UUID
    name: str
    source: str
    scope: str
    plant_id: UUID
    line_id: Optional[UUID]
    phase: str
    cutover: dict[str, Any]
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class MigrationStep:
    id: UUID
    project_id: UUID
    kind: str
    entity: Optional[str]
    status: str
    filename: Optional[str]
    counts: dict[str, Any]
    report: dict[str, Any]
    created_by: Optional[UUID]
    created_at: datetime


@dataclass(frozen=True)
class MappingTemplate:
    id: UUID
    source: str
    entity: str
    column_map: dict[str, str]
    version: int
    updated_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Progress:
    project: MigrationProject
    steps_done: dict[str, int]                         # kind -> steps done (or with warnings)
    counts: dict[str, dict[str, Any]]                  # entity -> counts of its latest import / re-sync
    open_issues: list[dict[str, Any]] = field(default_factory=list)
    latest: dict[str, MigrationStep] = field(default_factory=dict)   # kind -> latest step


@dataclass(frozen=True)
class ExistingMachineRow:
    id: UUID
    name: str
    external_id: Optional[str]
    source_format: Optional[str]
    serial: Optional[str]
    line_id: UUID
    plant_id: UUID


def _bad(field_name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name, **details})


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


_P_COLS = "id, name, source, scope, plant_id, line_id, phase, cutover, created_by, created_at, updated_at"
_S_COLS = "id, project_id, kind, entity, status, filename, counts, report, created_by, created_at"
_T_COLS = "id, source, entity, column_map, version, updated_by, created_at, updated_at"


def _map_p(r: Any) -> MigrationProject:
    return MigrationProject(id=r.id, name=r.name, source=r.source, scope=r.scope, plant_id=r.plant_id,
                            line_id=r.line_id, phase=r.phase, cutover=_json(r.cutover, {}), created_by=r.created_by,
                            created_at=r.created_at, updated_at=r.updated_at)


def _map_s(r: Any) -> MigrationStep:
    return MigrationStep(id=r.id, project_id=r.project_id, kind=r.kind, entity=r.entity, status=r.status,
                         filename=r.filename, counts=_json(r.counts, {}), report=_json(r.report, {}),
                         created_by=r.created_by, created_at=r.created_at)


def _map_t(r: Any) -> MappingTemplate:
    return MappingTemplate(id=r.id, source=r.source, entity=r.entity, column_map=_json(r.column_map, {}),
                           version=r.version, updated_by=r.updated_by, created_at=r.created_at,
                           updated_at=r.updated_at)


def _source(source: str) -> None:
    if not isinstance(source, str) or not _SOURCE.match(source):
        raise _bad("source", "source must be a source key (lower-case letters, digits and _)")


def _entity(entity: Optional[str], *, required: bool) -> None:
    if entity is None and not required:
        return
    if not isinstance(entity, str) or not _ENTITY.match(entity):
        raise _bad("entity", "entity must be lower-case letters and _")


# ---- projects ------------------------------------------------------------------------------

def create_project(s: TenantSession, *, name: str, source: str, scope: str, plant_id: UUID,
                   line_id: Optional[UUID] = None) -> MigrationProject:
    name = (name or "").strip()
    if not 1 <= len(name) <= 200:
        raise _bad("name", "the project name must be 1 to 200 characters")
    _source(source)
    if scope not in SCOPES:
        raise _bad("scope", f"scope must be one of {list(SCOPES)}", allowed=list(SCOPES))
    require_visible(s, "plant", plant_id)
    if scope == "line" and line_id is None:
        raise _bad("line_id", "a line-first project names its line")
    if line_id is not None:
        r = one_or_none(s, "select plant_id from line where id = :l", l=line_id)
        if r is None:
            raise StoreNotFound(f"line {line_id} not found", details={"table": "line", "id": str(line_id)})
        if r.plant_id != plant_id:
            raise _bad("line_id", "the line is in another plant")
    pid = uuid7()
    execute(s, "insert into migration_project (id, tenant_id, name, source, scope, plant_id, line_id, created_by) "
               "values (:id, :t, :n, :src, :sc, :p, :l, :u)",
            id=pid, t=s.tenant_id, n=name, src=source, sc=scope, p=plant_id, l=line_id, u=s.user_id)
    return get_project(s, pid)


def get_project(s: TenantSession, project_id: UUID) -> MigrationProject:
    r = one_or_none(s, f"select {_P_COLS} from migration_project where id = :id", id=project_id)
    if r is None:
        raise StoreNotFound(f"migration project {project_id} not found",
                            details={"table": "migration_project", "id": str(project_id)})
    return _map_p(r)


def _page(s: TenantSession, kind: str, sql: str, where: list[str], params: dict[str, Any],
          cursor: Optional[str], limit: Optional[int], mapper: Any) -> Page[Any]:
    """Newest first (UUIDv7 ids sort by creation), keyset paged."""
    n = clamp_limit(limit)
    key = decode_cursor(kind, cursor)
    if key is not None:
        where = [*where, "id < :before"]
        params = {**params, "before": UUID(key[0])}
    clause = f" where {' and '.join(where)}" if where else ""
    got = rows(s, f"{sql}{clause} order by id desc limit :lim", lim=n + 1, **params)
    items = [mapper(r) for r in got[:n]]
    nxt = encode_cursor(kind, [str(got[n - 1].id)]) if len(got) > n else None
    return Page(items=items, next_cursor=nxt)


def list_projects(s: TenantSession, *, cursor: Optional[str] = None,
                  limit: Optional[int] = None) -> Page[MigrationProject]:
    return _page(s, _CURSOR_P, f"select {_P_COLS} from migration_project", [], {}, cursor, limit, _map_p)


def _touch(s: TenantSession, project_id: UUID) -> None:
    execute(s, "update migration_project set updated_at = now() where id = :id", id=project_id)


def set_phase(s: TenantSession, project_id: UUID, phase: str) -> MigrationProject:
    """Move to an earlier phase or the next one. Parallel run needs data imported first."""
    if phase not in PHASES:
        raise _bad("phase", f"phase must be one of {list(PHASES)}", allowed=list(PHASES))
    cur = get_project(s, project_id)
    i, j = PHASES.index(cur.phase), PHASES.index(phase)
    if j > i + 1:
        raise StoreInvalidTransition(f"go through {PHASES[i + 1]!r} before {phase!r}",
                                     details={"current": cur.phase, "next": PHASES[i + 1]})
    if j > i and phase == "parallel_run" and one_or_none(
            s, "select 1 from migration_step where project_id = :p and kind in ('import', 'resync') "
               "and status <> 'failed' limit 1", p=project_id) is None:
        raise StoreInvalidTransition("import data before the parallel run", details={"current": cur.phase})
    execute(s, "update migration_project set phase = :ph, updated_at = now() where id = :id", ph=phase, id=project_id)
    record_step(s, project_id, "phase", status="done", report={"from": cur.phase, "to": phase})
    return get_project(s, project_id)


def set_cutover(s: TenantSession, project_id: UUID, checklist: dict[str, Any], *, sign_off: bool) -> MigrationProject:
    """Save the optional cut-over checklist. Signing records who and when; any later edit clears it."""
    if not isinstance(checklist, dict):
        raise _bad("cutover", "the checklist must be an object")
    move = list(checklist.get("move_first") or [])
    stays = list(checklist.get("stays_in_source") or [])
    notes = checklist.get("notes") or ""
    if any(m not in MOVE_FIRST for m in move):
        raise _bad("move_first", f"move_first items must be among {list(MOVE_FIRST)}", allowed=list(MOVE_FIRST))
    if any(m not in STAYS_IN_SOURCE for m in stays):
        raise _bad("stays_in_source", f"stays_in_source items must be among {list(STAYS_IN_SOURCE)}",
                   allowed=list(STAYS_IN_SOURCE))
    if not isinstance(notes, str) or len(notes) > 2000:
        raise _bad("notes", "notes must be text of at most 2000 characters")
    get_project(s, project_id)
    body: dict[str, Any] = {"move_first": move, "stays_in_source": stays, "notes": notes}
    if sign_off:
        body["signed_off_by"] = str(s.user_id) if s.user_id else None
        body["signed_off_at"] = datetime.now(timezone.utc).isoformat()
    execute(s, "update migration_project set cutover = cast(:c as jsonb), updated_at = now() where id = :id",
            c=json.dumps(body), id=project_id)
    record_step(s, project_id, "cutover", status="done", report=body)
    return get_project(s, project_id)


# ---- steps ---------------------------------------------------------------------------------

def record_step(s: TenantSession, project_id: UUID, kind: str, *, status: str, entity: Optional[str] = None,
                filename: Optional[str] = None, counts: Optional[dict[str, Any]] = None,
                report: Optional[dict[str, Any]] = None) -> MigrationStep:
    """Keep one step (insert-only)."""
    if kind not in STEP_KINDS:
        raise _bad("kind", f"kind must be one of {list(STEP_KINDS)}", allowed=list(STEP_KINDS))
    if status not in STATUSES:
        raise _bad("status", f"status must be one of {list(STATUSES)}", allowed=list(STATUSES))
    _entity(entity, required=False)
    get_project(s, project_id)
    sid = uuid7()
    execute(s, "insert into migration_step (id, tenant_id, project_id, kind, entity, status, filename, counts, "
               "report, created_by) values (:id, :t, :p, :k, :e, :st, :f, cast(:c as jsonb), cast(:r as jsonb), :u)",
            id=sid, t=s.tenant_id, p=project_id, k=kind, e=entity, st=status,
            f=(filename or None) and filename[:255], c=json.dumps(counts or {}, default=str),
            r=json.dumps(report or {}, default=str), u=s.user_id)
    if kind != "phase":
        _touch(s, project_id)
    return get_step(s, sid)


def get_step(s: TenantSession, step_id: UUID) -> MigrationStep:
    r = one_or_none(s, f"select {_S_COLS} from migration_step where id = :id", id=step_id)
    if r is None:
        raise StoreNotFound(f"migration step {step_id} not found", details={"table": "migration_step"})
    return _map_s(r)


def list_steps(s: TenantSession, project_id: UUID, *, cursor: Optional[str] = None,
               limit: Optional[int] = None) -> Page[MigrationStep]:
    get_project(s, project_id)
    return _page(s, _CURSOR_S, f"select {_S_COLS} from migration_step", ["project_id = :p"], {"p": project_id},
                 cursor, limit, _map_s)


def progress(s: TenantSession, project_id: UUID) -> Progress:
    """Phase, steps done, data counts per entity (latest import or re-sync) and open issues (latest step)."""
    proj = get_project(s, project_id)
    done = {r.kind: r.n for r in rows(s, "select kind, count(*) as n from migration_step where project_id = :p "
                                         "and status <> 'failed' and kind not in ('phase', 'cutover') "
                                         "group by kind order by kind", p=project_id)}
    latest = {r.kind: _map_s(r) for r in rows(
        s, f"select distinct on (kind) {_S_COLS} from migration_step where project_id = :p "
           "order by kind, id desc", p=project_id)}
    counts: dict[str, dict[str, Any]] = {}
    for r in rows(s, f"select distinct on (entity) {_S_COLS} from migration_step where project_id = :p "
                     "and kind in ('import', 'resync') and status <> 'failed' and entity is not null "
                     "order by entity, id desc", p=project_id):
        counts[r.entity] = _json(r.counts, {})
    issues: list[dict[str, Any]] = []
    for r in rows(s, f"select distinct on (entity) {_S_COLS} from migration_step where project_id = :p "
                     "and kind in ('dry_run', 'import', 'resync') and entity is not null "
                     "order by entity, id desc", p=project_id):
        c = _json(r.counts, {})
        for kind, key in _ISSUES:
            n = c.get(key)
            if isinstance(n, int) and n > 0:
                issues.append({"entity": r.entity, "kind": kind, "count": n, "step_id": str(r.id),
                               "step_kind": r.kind})
    return Progress(project=proj, steps_done=done, counts=counts, open_issues=issues, latest=latest)


# ---- mapping templates ---------------------------------------------------------------------

def save_template(s: TenantSession, source: str, entity: str, column_map: dict[str, str]) -> MappingTemplate:
    """Create or replace the tenant's mapping for one source and entity (version counts the edits)."""
    _source(source)
    _entity(entity, required=True)
    if (not isinstance(column_map, dict) or len(column_map) > MAX_TEMPLATE_FIELDS
            or not all(isinstance(k, str) and isinstance(v, str) and len(k) <= 40 and len(v) <= 200
                       for k, v in column_map.items())):
        raise _bad("column_map", f"column_map must map at most {MAX_TEMPLATE_FIELDS} field names to header text")
    execute(s, "insert into mapping_template (id, tenant_id, source, entity, column_map, updated_by) "
               "values (:id, :t, :src, :e, cast(:m as jsonb), :u) on conflict (tenant_id, source, entity) do update "
               "set column_map = excluded.column_map, version = mapping_template.version + 1, "
               "updated_by = excluded.updated_by, updated_at = now()",
            id=uuid7(), t=s.tenant_id, src=source, e=entity, m=json.dumps(column_map), u=s.user_id)
    return get_template(s, source, entity)  # type: ignore[return-value]


def get_template(s: TenantSession, source: str, entity: str) -> Optional[MappingTemplate]:
    r = one_or_none(s, f"select {_T_COLS} from mapping_template where source = :src and entity = :e",
                    src=source, e=entity)
    return _map_t(r) if r else None


def list_templates(s: TenantSession, *, source: Optional[str] = None) -> list[MappingTemplate]:
    where, params = ("where source = :src", {"src": source}) if source else ("", {})
    return [_map_t(r) for r in rows(s, f"select {_T_COLS} from mapping_template {where} "
                                       "order by source, entity limit 200", **params)]


# ---- what the tenant already has (for dry runs and reconciliation) -------------------------

def existing_machines(s: TenantSession) -> list[ExistingMachineRow]:
    """Every machine of the tenant (bounded), with its line's plant: the importers match tenant-wide."""
    return [ExistingMachineRow(id=r.id, name=r.name, external_id=r.external_id, source_format=r.source_format,
                               serial=r.serial_number, line_id=r.line_id, plant_id=r.plant_id)
            for r in rows(s, "select m.id, m.name, m.external_id, m.source_format, m.serial_number, m.line_id, "
                             "l.plant_id from machine m join line l on l.id = m.line_id order by m.id limit :n",
                          n=MAX_EXISTING)]


def existing_lines(s: TenantSession) -> list[tuple[UUID, str]]:
    return [(r.id, r.name) for r in rows(s, "select id, name from line order by id limit :n", n=MAX_EXISTING)]


def _keyed(entity: str) -> None:
    if entity not in KEYED_ENTITIES:
        raise _bad("entity", f"entity must be one of {list(KEYED_ENTITIES)}", allowed=list(KEYED_ENTITIES))


def known_keys(s: TenantSession, entity: str, fmt: str, keys: Sequence[str]) -> set[str]:
    """Which of these natural keys (the importers' upsert keys) are stored already."""
    _keyed(entity)
    wanted = list(dict.fromkeys(k for k in keys if k))[:MAX_KEYS]
    if not wanted:
        return set()
    if entity == "assets":
        sql = "select external_id as k from machine where source_format = :f and external_id = any(:keys)"
    elif entity == "work_orders":
        sql = "select external_id as k from work_order where source_format = :f and external_id = any(:keys)"
    else:
        table = "downtime_event" if entity == "downtime" else "production_run"
        sql = f"select natural_key as k from {table} where natural_key = any(:keys)"
    return {r.k for r in rows(s, sql, f=fmt, keys=wanted)}


def count_ours(s: TenantSession, entity: str, fmt: str) -> Optional[int]:
    """How many records of this source format we hold (None for MES rows, which carry no source format)."""
    _keyed(entity)
    if entity == "assets":
        return one_or_none(s, "select count(*) as n from machine where source_format = :f", f=fmt).n
    if entity == "work_orders":
        return one_or_none(s, "select count(*) as n from work_order where source_format = :f", f=fmt).n
    return None


__all__ = [
    "KEYED_ENTITIES", "MOVE_FIRST", "PHASES", "SCOPES", "STATUSES", "STAYS_IN_SOURCE", "STEP_KINDS",
    "ExistingMachineRow", "MappingTemplate", "MigrationProject", "MigrationStep", "Progress", "count_ours",
    "create_project", "existing_lines", "existing_machines", "get_project", "get_step", "get_template",
    "known_keys", "list_projects", "list_steps", "list_templates", "progress", "record_step", "save_template",
    "set_cutover", "set_phase",
]
