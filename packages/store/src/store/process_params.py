"""Process-parameter repository: parameter definitions with spec limits, time-series samples with a
retention cap, import provenance, and the last SPC evaluation (status, limits, events).

The evaluation itself is decided by ``rules.spc`` (deterministic); the API computes it and stores it
here with ``save_evaluation``. Read-only toward plant systems: samples are copies of historian / MES /
PLC-log exports, never written back. Every query runs under the caller's tenant (RLS).
"""
from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from types import SimpleNamespace
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from parser.process import ProcessImport, SpecLimit, check_limits

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .walkdowns import uuid7

MAX_SAMPLES_PER_PARAMETER = 100_000     # retention cap: oldest samples beyond this are deleted
MAX_PARAMETERS_PER_MACHINE = 500
MAX_ANALYSIS_SAMPLES = 20_000           # newest samples loaded for one evaluation / chart
MAX_EVENTS_PER_PARAMETER = 200          # newest events kept per evaluation
MAX_REJECTED_STORED = 500
STATUSES = frozenset({"in_control", "drifting", "out_of_spec", "insufficient_data"})
EVENT_KINDS = frozenset({"spc_rule", "out_of_spec"})


@dataclass(frozen=True)
class Parameter:
    id: UUID
    machine_id: UUID
    name: str
    unit: Optional[str]
    target: Optional[float]
    lsl: Optional[float]
    usl: Optional[float]
    spec_source: Optional[str]
    spec_note: Optional[str]
    spec_updated_at: Optional[datetime]
    baseline_start: Optional[datetime]
    baseline_end: Optional[datetime]
    status: str
    flag_count: int
    event_count: int
    cpk: Optional[float]
    center: Optional[float]
    ucl: Optional[float]
    lcl: Optional[float]
    sample_count: int
    first_ts: Optional[datetime]
    last_ts: Optional[datetime]
    last_value: Optional[float]
    evaluated_at: Optional[datetime]
    created_at: datetime


@dataclass(frozen=True)
class ProcessImportRecord:
    id: UUID
    machine_id: UUID
    filename: str
    layout: str
    total_rows: int
    imported_samples: int
    rejected_rows: int
    rejected: list[dict[str, Any]]
    parameters: list[str]
    parameter_ids: list[UUID] = field(default_factory=list)
    created_at: Optional[datetime] = None


@dataclass(frozen=True)
class EventIn:
    kind: str                     # spc_rule | out_of_spec
    rule_id: str                  # nelson_N | above_usl | below_lsl
    title: str
    start_ts: datetime
    end_ts: datetime
    sample_count: int
    citation: str
    direction: Optional[str] = None
    peak: Optional[float] = None
    limit_value: Optional[float] = None


@dataclass(frozen=True)
class Event:
    id: UUID
    machine_id: UUID
    parameter_id: UUID
    parameter_name: str
    unit: Optional[str]
    kind: str
    rule_id: str
    title: str
    direction: Optional[str]
    start_ts: datetime
    end_ts: datetime
    sample_count: int
    peak: Optional[float]
    limit_value: Optional[float]
    citation: str
    created_at: datetime


@dataclass(frozen=True)
class EvaluationIn:
    status: str
    flag_count: int
    cpk: Optional[float] = None
    center: Optional[float] = None
    ucl: Optional[float] = None
    lcl: Optional[float] = None
    events: Sequence[EventIn] = ()


def _bad(field_name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name})


def _finite(v: Optional[float]) -> Optional[float]:
    return None if v is None or not math.isfinite(v) else float(v)


# ---- mapping -----------------------------------------------------------------------------------

_PARAM_COLS = (
    "id, machine_id, name, unit, target, lsl, usl, spec_source, spec_note, spec_updated_at, baseline_start, "
    "baseline_end, status, flag_count, event_count, cpk, center, ucl, lcl, sample_count, first_ts, last_ts, "
    "last_value, evaluated_at, created_at")


def _param(r: Any) -> Parameter:
    return Parameter(**{k: getattr(r, k) for k in Parameter.__dataclass_fields__})


def _event(r: Any) -> Event:
    return Event(**{k: getattr(r, k) for k in Event.__dataclass_fields__})


def get_parameter(s: TenantSession, parameter_id: UUID) -> Parameter:
    r = one_or_none(s, f"select {_PARAM_COLS} from process_parameter where id = :i", i=parameter_id)
    if r is None:
        raise StoreNotFound(f"process parameter {parameter_id} not found",
                            details={"table": "process_parameter", "id": str(parameter_id)})
    return _param(r)


def list_parameters(s: TenantSession, machine_id: UUID, cursor: str | None = None,
                    limit: int | None = None) -> Page[Parameter]:
    """Parameters of one machine in id order (UUIDv7: roughly creation order; keyset on id)."""
    n = clamp_limit(limit)
    key = decode_cursor("process_parameter", cursor)
    where, params = "machine_id = :m", {"m": machine_id, "lim": n + 1}
    if key is not None:
        where += " and id > :after"
        params["after"] = UUID(key[0])
    got = rows(s, f"select {_PARAM_COLS} from process_parameter where {where} order by id limit :lim", **params)
    nxt = encode_cursor("process_parameter", [got[n - 1].id]) if len(got) > n else None
    return Page(items=[_param(r) for r in got[:n]], next_cursor=nxt)


def _ensure_parameters(s: TenantSession, machine_id: UUID, wanted: Sequence[tuple[str, Optional[str]]]
                       ) -> dict[str, UUID]:
    """Create missing parameters (name, unit); fill a missing unit. Returns name -> id."""
    existing = {r.name: r for r in rows(s, "select id, name, unit from process_parameter where machine_id = :m",
                                        m=machine_id)}
    new = [name for name, _ in wanted if name not in existing]
    if len(existing) + len(set(new)) > MAX_PARAMETERS_PER_MACHINE:
        raise _bad("parameters", f"a machine can watch at most {MAX_PARAMETERS_PER_MACHINE} parameters")
    out: dict[str, UUID] = {}
    for name, unit in wanted:
        if not name or len(name) > 200:
            raise _bad("name", "parameter names must be 1 to 200 characters")
        if unit is not None and len(unit) > 40:
            raise _bad("unit", "units must be at most 40 characters")
        r = existing.get(name)
        if r is None:
            pid = uuid7()
            execute(s, "insert into process_parameter (id, tenant_id, machine_id, name, unit) "
                       "values (:i, :t, :m, :n, :u)", i=pid, t=s.tenant_id, m=machine_id, n=name, u=unit)
            out[name] = pid
            existing[name] = SimpleNamespace(id=pid, name=name, unit=unit)
        else:
            if unit and not r.unit:
                execute(s, "update process_parameter set unit = :u, updated_at = now() where id = :i",
                        u=unit, i=r.id)
            out[name] = r.id
    return out


def _refresh_counts(s: TenantSession, parameter_id: UUID) -> None:
    execute(s, """
        update process_parameter p set
          sample_count = a.n, first_ts = a.first_ts, last_ts = a.last_ts,
          last_value = (select value from process_sample where parameter_id = p.id order by ts desc limit 1),
          updated_at = now()
        from (select count(*)::int as n, min(ts) as first_ts, max(ts) as last_ts
              from process_sample where parameter_id = :p) a
        where p.id = :p""", p=parameter_id)


def _apply_retention(s: TenantSession, parameter_id: UUID, cap: int) -> int:
    """Delete the oldest samples beyond `cap` for one parameter. Returns rows deleted."""
    return execute(s, """
        delete from process_sample where parameter_id = :p and ts <= (
          select ts from process_sample where parameter_id = :p order by ts desc offset :cap limit 1)""",
                   p=parameter_id, cap=cap)


def save_import(s: TenantSession, machine_id: UUID, filename: str, result: ProcessImport, *,
                max_samples: int = MAX_SAMPLES_PER_PARAMETER) -> ProcessImportRecord:
    """Store a parsed export: parameters (created on first sight), samples (upsert by timestamp, so an
    overlapping re-import updates), retention cap, and the import record with its rejected cells."""
    require_visible(s, "machine", machine_id)
    filename = (filename or "process.csv")[:300]
    ids = _ensure_parameters(s, machine_id, [(p.name, p.unit) for p in result.parameters.values()])
    import_id = uuid7()
    rejected = [{"row": r.row_number, "column": r.column, "reason": r.reason}
                for r in result.rejected[:MAX_REJECTED_STORED]]
    execute(s, """
        insert into process_import (id, tenant_id, machine_id, filename, layout, total_rows, imported_samples,
                                    rejected_rows, rejected, parameters, imported_by)
        values (:i, :t, :m, :f, :l, :tr, :n, :rr, cast(:rj as jsonb), cast(:ps as jsonb), :u)""",
            i=import_id, t=s.tenant_id, m=machine_id, f=filename, l=result.layout, tr=result.total_rows,
            n=result.sample_count, rr=len(result.rejected), rj=json.dumps(rejected),
            ps=json.dumps(list(result.parameters)), u=s.user_id)
    for name, series in result.parameters.items():
        pid = ids[name]
        latest: dict[datetime, Any] = {}
        for smp in series.samples:          # one value per timestamp: the last one in the file wins
            latest[smp.ts] = smp
        batch = sorted(latest.values(), key=lambda x: x.ts)[-max_samples:]
        if batch:
            execute(s, """
                insert into process_sample (tenant_id, parameter_id, ts, value, import_id, source_row)
                select :t, :p, u.ts, u.v, :imp, u.r
                from unnest(cast(:ts as timestamptz[]), cast(:vs as double precision[]), cast(:rs as integer[]))
                  as u(ts, v, r)
                on conflict (parameter_id, ts) do update
                  set value = excluded.value, import_id = excluded.import_id, source_row = excluded.source_row""",
                    t=s.tenant_id, p=pid, imp=import_id, ts=[x.ts for x in batch], vs=[x.value for x in batch],
                    rs=[x.source_row for x in batch])
        _apply_retention(s, pid, max_samples)
        _refresh_counts(s, pid)
    return ProcessImportRecord(
        id=import_id, machine_id=machine_id, filename=filename, layout=result.layout,
        total_rows=result.total_rows, imported_samples=result.sample_count, rejected_rows=len(result.rejected),
        rejected=rejected, parameters=list(result.parameters), parameter_ids=[ids[n] for n in result.parameters])


def get_import(s: TenantSession, import_id: UUID) -> ProcessImportRecord:
    r = one_or_none(s, "select * from process_import where id = :i", i=import_id)
    if r is None:
        raise StoreNotFound(f"process import {import_id} not found",
                            details={"table": "process_import", "id": str(import_id)})
    return ProcessImportRecord(id=r.id, machine_id=r.machine_id, filename=r.filename, layout=r.layout,
                               total_rows=r.total_rows, imported_samples=r.imported_samples,
                               rejected_rows=r.rejected_rows, rejected=list(r.rejected),
                               parameters=list(r.parameters), created_at=r.created_at)


# ---- specs and baseline ------------------------------------------------------------------------

def _check_spec(lsl, usl, target) -> None:
    for name, v in (("lsl", lsl), ("usl", usl), ("target", target)):
        if v is not None and not math.isfinite(v):
            raise _bad(name, f"{name} must be a finite number")
    try:
        check_limits(lsl, usl, target)
    except ValueError as exc:
        raise _bad("spec", str(exc)) from None


def set_spec(s: TenantSession, parameter_id: UUID, *, lsl: Optional[float], usl: Optional[float],
             target: Optional[float] = None, unit: Optional[str] = None, source: str = "manual",
             note: Optional[str] = None) -> Parameter:
    """Set (or, with lsl = usl = target = None, clear) the spec limits of one parameter."""
    if source not in ("csv", "manual"):
        raise _bad("source", "source must be csv or manual")
    if note is not None and len(note) > 300:
        raise _bad("note", "note must be at most 300 characters")
    if unit is not None and len(unit) > 40:
        raise _bad("unit", "units must be at most 40 characters")
    clearing = lsl is None and usl is None and target is None
    if not clearing:
        _check_spec(lsl, usl, target)
    r = one_or_none(s, """
        update process_parameter set lsl = :lsl, usl = :usl, target = :tg,
          unit = coalesce(:u, unit), spec_source = :src, spec_note = :note,
          spec_updated_at = now(), spec_updated_by = :by, updated_at = now()
        where id = :i returning id""",
                    lsl=lsl, usl=usl, tg=target, u=unit or None, src=None if clearing else source,
                    note=None if clearing else note, by=s.user_id, i=parameter_id)
    if r is None:
        raise StoreNotFound(f"process parameter {parameter_id} not found",
                            details={"table": "process_parameter", "id": str(parameter_id)})
    return get_parameter(s, parameter_id)


def apply_specs(s: TenantSession, machine_id: UUID, specs: Sequence[SpecLimit]) -> list[Parameter]:
    """Spec limits from a spec CSV. A parameter not seen yet is created, so limits can come first."""
    require_visible(s, "machine", machine_id)
    ids = _ensure_parameters(s, machine_id, [(sp.parameter, sp.unit) for sp in specs])
    return [set_spec(s, ids[sp.parameter], lsl=sp.lsl, usl=sp.usl, target=sp.target, unit=sp.unit,
                     source="csv", note=f"spec file row {sp.source_row}") for sp in specs]


def set_baseline(s: TenantSession, parameter_id: UUID, start: Optional[datetime],
                 end: Optional[datetime]) -> Parameter:
    """The reference period control limits are computed from; both None = first samples."""
    if (start is None) != (end is None):
        raise _bad("baseline", "give both a start and an end, or neither")
    if start is not None and not start < end:  # type: ignore[operator]
        raise _bad("baseline", "baseline start must be before its end")
    r = one_or_none(s, "update process_parameter set baseline_start = :a, baseline_end = :b, updated_at = now() "
                       "where id = :i returning id", a=start, b=end, i=parameter_id)
    if r is None:
        raise StoreNotFound(f"process parameter {parameter_id} not found",
                            details={"table": "process_parameter", "id": str(parameter_id)})
    return get_parameter(s, parameter_id)


# ---- samples -----------------------------------------------------------------------------------

def load_samples(s: TenantSession, parameter_id: UUID, *, start: Optional[datetime] = None,
                 end: Optional[datetime] = None, limit: int = MAX_ANALYSIS_SAMPLES) -> list[tuple[datetime, float]]:
    """The newest `limit` samples (optionally within [start, end]), oldest first."""
    limit = max(1, min(int(limit), MAX_SAMPLES_PER_PARAMETER))
    where, params = ["parameter_id = :p"], {"p": parameter_id, "lim": limit}
    if start is not None:
        where.append("ts >= :a")
        params["a"] = start
    if end is not None:
        where.append("ts <= :b")
        params["b"] = end
    got = rows(s, f"select ts, value from process_sample where {' and '.join(where)} "
                  f"order by ts desc limit :lim", **params)
    return [(r.ts, r.value) for r in reversed(got)]


# ---- evaluation and events --------------------------------------------------------------------

def save_evaluation(s: TenantSession, parameter_id: UUID, ev: EvaluationIn) -> Parameter:
    """Store the last SPC evaluation and replace the parameter's events with `ev.events`
    (newest MAX_EVENTS_PER_PARAMETER kept). The evaluation comes from rules.spc."""
    if ev.status not in STATUSES:
        raise _bad("status", f"status must be one of {sorted(STATUSES)}")
    p = get_parameter(s, parameter_id)
    events = sorted(ev.events, key=lambda e: e.start_ts)[-MAX_EVENTS_PER_PARAMETER:]
    for e in events:
        if e.kind not in EVENT_KINDS:
            raise _bad("kind", f"event kind must be one of {sorted(EVENT_KINDS)}")
        if not e.citation or not e.citation.strip():
            raise _bad("citation", "every event cites its rule")
    execute(s, "delete from process_event where parameter_id = :p", p=parameter_id)
    for e in events:
        execute(s, """
            insert into process_event (id, tenant_id, machine_id, parameter_id, kind, rule_id, title, direction,
                                       start_ts, end_ts, sample_count, peak, limit_value, citation)
            values (:i, :t, :m, :p, :k, :r, :ti, :d, :a, :b, :n, :pk, :lv, :c)""",
                i=uuid7(), t=s.tenant_id, m=p.machine_id, p=parameter_id, k=e.kind, r=e.rule_id, ti=e.title[:200],
                d=e.direction, a=e.start_ts, b=e.end_ts, n=e.sample_count, pk=_finite(e.peak),
                lv=_finite(e.limit_value), c=e.citation[:600])
    execute(s, """
        update process_parameter set status = :st, flag_count = :fc, event_count = :ec, cpk = :cpk,
          center = :c, ucl = :u, lcl = :l, evaluated_at = now(), updated_at = now()
        where id = :p""", st=ev.status, fc=max(0, ev.flag_count), ec=len(events), cpk=_finite(ev.cpk),
            c=_finite(ev.center), u=_finite(ev.ucl), l=_finite(ev.lcl), p=parameter_id)
    return get_parameter(s, parameter_id)


def list_events(s: TenantSession, machine_id: UUID, *, parameter_id: UUID | None = None,
                cursor: str | None = None, limit: int | None = None) -> Page[Event]:
    """Events of one machine (optionally one parameter), newest first (keyset on start_ts, id)."""
    n = clamp_limit(limit)
    key = decode_cursor("process_event", cursor)
    where, params = ["e.machine_id = :m"], {"m": machine_id, "lim": n + 1}
    if parameter_id is not None:
        where.append("e.parameter_id = :p")
        params["p"] = parameter_id
    if key is not None:
        where.append("(e.start_ts, e.id) < (cast(:at as timestamptz), cast(:aid as uuid))")
        params["at"], params["aid"] = key[0], key[1]
    got = rows(s, f"""
        select e.id, e.machine_id, e.parameter_id, p.name as parameter_name, p.unit, e.kind, e.rule_id, e.title,
               e.direction, e.start_ts, e.end_ts, e.sample_count, e.peak, e.limit_value, e.citation, e.created_at
        from process_event e join process_parameter p on p.id = e.parameter_id
        where {' and '.join(where)} order by e.start_ts desc, e.id desc limit :lim""", **params)
    nxt = (encode_cursor("process_event", [got[n - 1].start_ts.isoformat(), got[n - 1].id])
           if len(got) > n else None)
    return Page(items=[_event(r) for r in got[:n]], next_cursor=nxt)


__all__ = [
    "EVENT_KINDS", "MAX_ANALYSIS_SAMPLES", "MAX_EVENTS_PER_PARAMETER", "MAX_PARAMETERS_PER_MACHINE",
    "MAX_SAMPLES_PER_PARAMETER", "STATUSES", "EvaluationIn", "Event", "EventIn", "Parameter",
    "ProcessImportRecord", "apply_specs", "get_import", "get_parameter", "list_events", "list_parameters",
    "load_samples", "save_evaluation", "save_import", "set_baseline", "set_spec",
]
