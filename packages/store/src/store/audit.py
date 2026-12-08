"""Compliance pack (brief 101): audit trail, retention, LOTO records, quality evidence, tenant export.

* Audit trail: ``audit_log`` is append-only (db/migrations/0035). Rows come from two places: the API
  middleware (one per mutating request: actor, route, target, request id) through :func:`record`, and the
  ``audit_row_change`` trigger on key tables (source ``db``). :func:`search` filters by person, line,
  machine, action, date and text; newest first, keyset paged. :func:`to_csv` neutralises spreadsheet formulas.
* Retention: :func:`get_settings` / :func:`put_settings` (never under one year); :func:`purge_expired`
  (service role) deletes audit rows older than the tenant's retention.
* LOTO: a per-machine energy-source template and lockout/tagout records (locked -> verified -> released).
  These record what people did at the machine. Nothing here, or anywhere, controls equipment.
* Quality evidence: per line, 8D/3D reports, SOP approvals, PFMEA versions and training sign-offs mapped
  to IATF 16949 / ISO 9001 clauses (:data:`EVIDENCE_CLAUSES`). SOP, PFMEA and sign-off tables come from
  other wave-20 migrations; when one is not installed its source reads ``not_installed``.
* Tenant export (every tenant table through RLS, secret columns dropped) and documented tenant deletion.
"""
from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import text

from ._sql import Session, execute, one_or_none, require_visible, rows
from .errors import StoreInvalidCursor, StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import ServiceSession, TenantSession

try:  # UUIDv7 from the app, like every other new record (Python 3.12 has no uuid7 in the stdlib)
    from uuid import uuid7 as _uuid7  # type: ignore[attr-defined]
except ImportError:  # pragma: no cover - depends on the Python version
    import os
    import time

    def _uuid7() -> UUID:
        ms = int(time.time() * 1000) & ((1 << 48) - 1)
        rand = int.from_bytes(os.urandom(10), "big")
        value = (ms << 80) | (0x7 << 76) | (((rand >> 68) & 0xFFF) << 64) | (0b10 << 62) | (rand & ((1 << 62) - 1))
        return UUID(int=value)

SOURCES = ("api", "db", "app")
METHODS = ("POST", "PUT", "PATCH", "DELETE")
MAX_ACTION = 120
MAX_ROUTE = 300
MAX_DETAIL_BYTES = 8 * 1024
MAX_QUERY = 200
EXPORT_MAX_ROWS = 100_000          # CSV export cap; the caller says when it was hit
MIN_RETENTION_DAYS = 365
MAX_RETENTION_DAYS = 36_500
DEFAULT_RETENTION_DAYS = 2555      # 7 years

CSV_COLUMNS = ("id", "at", "user_id", "action", "source", "line_id", "machine_id", "target_table", "target_id",
               "method", "route", "status_code", "request_id", "detail")

_COLS = ("id, at, user_id, action, source, line_id, machine_id, target_table, target_id, method, route, "
         "status_code, request_id, detail")


def _check(cond: bool, message: str, **details: Any) -> None:
    if not cond:
        raise StoreInvalidInput(message, details=details or None)


# ==== audit trail ======================================================================================

@dataclass(frozen=True)
class AuditEntry:
    id: int
    at: datetime
    user_id: UUID | None
    action: str
    source: str
    line_id: UUID | None
    machine_id: UUID | None
    target_table: str | None
    target_id: str | None
    method: str | None
    route: str | None
    status_code: int | None
    request_id: str | None
    detail: dict[str, Any] = field(default_factory=dict)


def _entry(r) -> AuditEntry:
    return AuditEntry(id=r.id, at=r.at, user_id=r.user_id, action=r.action, source=r.source, line_id=r.line_id,
                      machine_id=r.machine_id, target_table=r.target_table, target_id=r.target_id, method=r.method,
                      route=r.route, status_code=r.status_code, request_id=r.request_id, detail=r.detail or {})


#: Route segment (as the API middleware names targets) -> table with machine_id / line_id columns.
_TARGET_TABLES = {"machines": "machine", "lines": "line", "loto": "loto_record", "incidents": "incident",
                  "problem-reports": "problem_report", "incident-actions": "incident_action"}


def _locate(s: TenantSession, machine_id: UUID | None, target_table: str | None,
            target_id: str | None) -> tuple[UUID | None, UUID | None]:
    """(line_id, machine_id) for a row, so a line's trail shows requests that only named a machine or record."""
    if machine_id is None and target_table in _TARGET_TABLES and target_id:
        try:
            tid = UUID(target_id)
        except ValueError:
            return None, None
        table = _TARGET_TABLES[target_table]
        if table == "line":
            return (tid if one_or_none(s, "select 1 from line where id = :i", i=tid) else None), None
        col = "id" if table == "machine" else "machine_id"
        r = one_or_none(s, f"select {col} as m from {table} where id = :i", i=tid)
        machine_id = r.m if r is not None else None
    if machine_id is None:
        return None, None
    r = one_or_none(s, "select line_id from machine where id = :m", m=machine_id)
    return (r.line_id if r is not None else None), machine_id


def record(s: TenantSession, action: str, *, source: str = "api", line_id: UUID | None = None,
           machine_id: UUID | None = None, target_table: str | None = None, target_id: str | None = None,
           method: str | None = None, route: str | None = None, status_code: int | None = None,
           request_id: str | None = None, detail: dict[str, Any] | None = None) -> AuditEntry:
    """Append one audit row as the session's user. Callers pass identifiers only, never request bodies."""
    _check(0 < len(action) <= MAX_ACTION, "action must be 1-120 characters")
    _check(source in SOURCES, "unknown audit source", source=source)
    _check(method is None or method in METHODS, "method must be a mutating HTTP method")
    _check(route is None or len(route) <= MAX_ROUTE, "route too long")
    _check(target_table is None or len(target_table) <= 64, "target_table too long")
    _check(target_id is None or len(target_id) <= 100, "target_id too long")
    _check(request_id is None or len(request_id) <= 64, "request_id too long")
    det = json.dumps(detail or {}, default=str)
    _check(len(det) <= MAX_DETAIL_BYTES, "detail too large")
    if line_id is None:
        line_id, machine_id = _locate(s, machine_id, target_table, target_id)
    r = one_or_none(s, f"""
        insert into audit_log (tenant_id, user_id, action, source, line_id, machine_id, target_table, target_id,
                               method, route, status_code, request_id, detail)
        values (:t, :u, :a, :src, :l, :m, :tt, :ti, :me, :ro, :sc, :rid, cast(:d as jsonb))
        returning {_COLS}""", t=s.tenant_id, u=s.user_id, a=action, src=source, l=line_id, m=machine_id,
                    tt=target_table, ti=target_id, me=method, ro=route, sc=status_code, rid=request_id, d=det)
    return _entry(r)


@dataclass(frozen=True)
class AuditFilter:
    user_id: UUID | None = None
    line_id: UUID | None = None
    machine_id: UUID | None = None
    action: str | None = None          # prefix, e.g. "problem_report." or "loto_record.released"
    source: str | None = None
    since: datetime | None = None
    until: datetime | None = None
    q: str | None = None               # substring of action, route, target or request id

    def check(self) -> "AuditFilter":
        _check(self.since is None or self.until is None or self.since <= self.until, "since is after until")
        _check(self.q is None or len(self.q) <= MAX_QUERY, "search text too long")
        _check(self.action is None or len(self.action) <= MAX_ACTION, "action filter too long")
        _check(self.source is None or self.source in SOURCES, "unknown audit source")
        return self

    def where(self) -> tuple[list[str], dict[str, Any]]:
        w: list[str] = []
        p: dict[str, Any] = {}
        if self.user_id is not None:
            w.append("user_id = :f_user")
            p["f_user"] = self.user_id
        if self.line_id is not None:
            w.append("line_id = :f_line")
            p["f_line"] = self.line_id
        if self.machine_id is not None:
            w.append("machine_id = :f_machine")
            p["f_machine"] = self.machine_id
        if self.action:
            w.append("starts_with(action, :f_action)")
            p["f_action"] = self.action
        if self.source:
            w.append("source = :f_source")
            p["f_source"] = self.source
        if self.since is not None:
            w.append("at >= :f_since")
            p["f_since"] = self.since
        if self.until is not None:
            w.append("at < :f_until")
            p["f_until"] = self.until
        if self.q:
            w.append("(strpos(lower(action), :f_q) > 0 or strpos(lower(coalesce(route, '')), :f_q) > 0 "
                     "or strpos(lower(coalesce(target_id, '')), :f_q) > 0 or request_id = :f_qraw)")
            p["f_q"] = self.q.lower()
            p["f_qraw"] = self.q
        return w, p


def search(s: Session, f: AuditFilter | None = None, cursor: str | None = None,
           limit: int | None = None) -> Page[AuditEntry]:
    """Audit rows matching ``f``, newest first, keyset paged on id."""
    f = (f or AuditFilter()).check()
    n = clamp_limit(limit)
    where, params = f.where()
    key = decode_cursor("audit", cursor)
    if key is not None:
        try:
            params["_before"] = int(key[0])
        except ValueError:
            raise StoreInvalidCursor("invalid pagination cursor", details={"list": "audit"}) from None
        where.append("id < :_before")
    sql = f"select {_COLS} from audit_log"
    if where:
        sql += " where " + " and ".join(where)
    got = rows(s, sql + " order by id desc limit :_lim", **params, _lim=n + 1)
    items = [_entry(r) for r in got[:n]]
    return Page(items=items, next_cursor=encode_cursor("audit", [got[n - 1].id]) if len(got) > n else None)


def iter_entries(s: Session, f: AuditFilter | None = None, max_rows: int = EXPORT_MAX_ROWS,
                 batch: int = 500) -> Iterator[AuditEntry]:
    """Every matching row (newest first), at most ``max_rows``, read in keyset batches."""
    cursor, seen = None, 0
    while seen < max_rows:
        page = search(s, f, cursor=cursor, limit=min(batch, max_rows - seen))
        for e in page.items:
            yield e
        seen += len(page.items)
        if page.next_cursor is None:
            return
        cursor = page.next_cursor


def _cell(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, dict):
        v = json.dumps(v, sort_keys=True, default=str)
    text = str(v)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def to_csv(entries: Sequence[AuditEntry] | Iterator[AuditEntry]) -> str:
    """RFC 4180 CSV with a header; cells that a spreadsheet would run as a formula get a leading quote."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(CSV_COLUMNS)
    for e in entries:
        w.writerow([_cell(getattr(e, c)) for c in CSV_COLUMNS])
    return buf.getvalue()


# ==== retention ========================================================================================

@dataclass(frozen=True)
class ComplianceSettings:
    audit_retention_days: int = DEFAULT_RETENTION_DAYS
    loto_retention_days: int = DEFAULT_RETENTION_DAYS
    updated_by: UUID | None = None
    updated_at: datetime | None = None


def get_settings(s: TenantSession) -> ComplianceSettings:
    r = one_or_none(s, "select audit_retention_days, loto_retention_days, updated_by, updated_at "
                       "from compliance_setting where tenant_id = :t", t=s.tenant_id)
    if r is None:
        return ComplianceSettings()
    return ComplianceSettings(r.audit_retention_days, r.loto_retention_days, r.updated_by, r.updated_at)


def put_settings(s: TenantSession, *, audit_retention_days: int | None = None,
                 loto_retention_days: int | None = None) -> ComplianceSettings:
    cur = get_settings(s)
    a = cur.audit_retention_days if audit_retention_days is None else int(audit_retention_days)
    lo = cur.loto_retention_days if loto_retention_days is None else int(loto_retention_days)
    for name, v in (("audit_retention_days", a), ("loto_retention_days", lo)):
        _check(MIN_RETENTION_DAYS <= v <= MAX_RETENTION_DAYS,
               f"{name} must be between {MIN_RETENTION_DAYS} and {MAX_RETENTION_DAYS} days", field=name)
    execute(s, """
        insert into compliance_setting (tenant_id, audit_retention_days, loto_retention_days, updated_by, updated_at)
        values (:t, :a, :l, :u, now())
        on conflict (tenant_id) do update set audit_retention_days = excluded.audit_retention_days,
          loto_retention_days = excluded.loto_retention_days, updated_by = excluded.updated_by, updated_at = now()
        where compliance_setting.audit_retention_days is distinct from excluded.audit_retention_days
           or compliance_setting.loto_retention_days is distinct from excluded.loto_retention_days""",
            t=s.tenant_id, a=a, l=lo, u=s.user_id)
    return get_settings(s)


def purge_expired(s: ServiceSession, tenant_id: UUID) -> int:
    """Delete audit rows older than the tenant's retention. Service role only (a scheduled job)."""
    return int(one_or_none(s, "select audit_purge_expired(:t) as n", t=tenant_id).n)


# ==== LOTO =============================================================================================

ENERGY_KINDS = ("electrical", "pneumatic", "hydraulic", "mechanical", "gravity", "thermal", "chemical",
                "stored_electrical", "radiation", "other")
LOTO_STATUSES = ("locked", "verified", "released")
MAX_ENERGY_SOURCES = 50
MAX_LOCKS = 50


@dataclass(frozen=True)
class EnergySourceIn:
    kind: str
    label: str
    isolation_point: str
    method: str = ""                   # how to isolate and how to prove zero energy


@dataclass(frozen=True)
class EnergySource:
    kind: str
    label: str
    isolation_point: str
    method: str


@dataclass(frozen=True)
class LockIn:
    person: str                        # who applied the padlock (may not be an app user)
    lock_no: str                       # padlock / tag number


@dataclass(frozen=True)
class LotoTemplate:
    id: UUID
    machine_id: UUID
    energy_sources: tuple[EnergySource, ...]
    note: str | None
    updated_by: UUID | None
    updated_at: datetime


@dataclass(frozen=True)
class LotoRecord:
    id: UUID
    machine_id: UUID
    line_id: UUID | None
    incident_id: UUID | None
    reason: str
    energy_sources: tuple[EnergySource, ...]
    locks: tuple[LockIn, ...]
    status: str
    locked_by: UUID | None
    locked_at: datetime
    verified_by: UUID | None
    verified_at: datetime | None
    verification_note: str | None
    released_by: UUID | None
    released_at: datetime | None
    release_note: str | None


def check_energy_sources(sources: Sequence[EnergySourceIn]) -> list[EnergySourceIn]:
    _check(0 < len(sources) <= MAX_ENERGY_SOURCES, f"give 1-{MAX_ENERGY_SOURCES} energy sources")
    for i, e in enumerate(sources):
        _check(e.kind in ENERGY_KINDS, "unknown energy kind", index=i, kind=e.kind)
        _check(0 < len(e.label.strip()) <= 200, "energy source needs a label (1-200 characters)", index=i)
        _check(0 < len(e.isolation_point.strip()) <= 200, "energy source needs an isolation point", index=i)
        _check(len(e.method) <= 500, "method too long", index=i)
    return list(sources)


def _check_locks(locks: Sequence[LockIn]) -> None:
    _check(0 < len(locks) <= MAX_LOCKS, "a lockout needs at least one padlock (person + lock number)")
    for i, k in enumerate(locks):
        _check(0 < len(k.person.strip()) <= 200 and 0 < len(k.lock_no.strip()) <= 50,
               "each lock needs a person and a lock number", index=i)


def _sources_json(sources: Sequence[EnergySourceIn | EnergySource]) -> str:
    return json.dumps([{"kind": e.kind, "label": e.label.strip(), "isolation_point": e.isolation_point.strip(),
                        "method": e.method.strip()} for e in sources])


def _sources(v: Any) -> tuple[EnergySource, ...]:
    return tuple(EnergySource(d["kind"], d["label"], d["isolation_point"], d.get("method", "")) for d in v or ())


_TPL_COLS = "id, machine_id, energy_sources, note, updated_by, updated_at"
_REC_COLS = ("id, machine_id, line_id, incident_id, reason, energy_sources, locks, status, locked_by, locked_at, "
             "verified_by, verified_at, verification_note, released_by, released_at, release_note")


def _tpl(r) -> LotoTemplate:
    return LotoTemplate(r.id, r.machine_id, _sources(r.energy_sources), r.note, r.updated_by, r.updated_at)


def _rec(r) -> LotoRecord:
    return LotoRecord(
        id=r.id, machine_id=r.machine_id, line_id=r.line_id, incident_id=r.incident_id, reason=r.reason,
        energy_sources=_sources(r.energy_sources),
        locks=tuple(LockIn(d["person"], d["lock_no"]) for d in r.locks or ()), status=r.status,
        locked_by=r.locked_by, locked_at=r.locked_at, verified_by=r.verified_by, verified_at=r.verified_at,
        verification_note=r.verification_note, released_by=r.released_by, released_at=r.released_at,
        release_note=r.release_note)


def get_template(s: TenantSession, machine_id: UUID) -> LotoTemplate | None:
    r = one_or_none(s, f"select {_TPL_COLS} from loto_template where machine_id = :m", m=machine_id)
    return None if r is None else _tpl(r)


def put_template(s: TenantSession, machine_id: UUID, sources: Sequence[EnergySourceIn],
                 note: str | None = None) -> LotoTemplate:
    check_energy_sources(sources)
    _check(note is None or len(note) <= 2000, "note too long")
    require_visible(s, "machine", machine_id)
    r = one_or_none(s, f"""
        insert into loto_template (id, tenant_id, machine_id, energy_sources, note, updated_by)
        values (:id, :t, :m, cast(:e as jsonb), :n, :u)
        on conflict (tenant_id, machine_id) do update set energy_sources = excluded.energy_sources,
          note = excluded.note, updated_by = excluded.updated_by, updated_at = now()
        returning {_TPL_COLS}""", id=_uuid7(), t=s.tenant_id, m=machine_id, e=_sources_json(sources), n=note,
                    u=s.user_id)
    return _tpl(r)


def lock(s: TenantSession, machine_id: UUID, reason: str, *, locks: Sequence[LockIn],
         energy_sources: Sequence[EnergySourceIn] | None = None, incident_id: UUID | None = None) -> LotoRecord:
    """Record a lockout: the energy sources isolated (the machine's template unless given) and the padlocks."""
    _check(0 < len(reason.strip()) <= 500, "reason must be 1-500 characters")
    _check_locks(locks)
    m = one_or_none(s, "select id, line_id from machine where id = :m", m=machine_id)
    if m is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    if energy_sources is None:
        tpl = get_template(s, machine_id)
        _check(tpl is not None, "this machine has no LOTO template: list its energy sources first")
        sources: Sequence[EnergySourceIn | EnergySource] = tpl.energy_sources  # type: ignore[union-attr]
    else:
        sources = check_energy_sources(energy_sources)
    if incident_id is not None:
        require_visible(s, "incident", incident_id)
    r = one_or_none(s, f"""
        insert into loto_record (id, tenant_id, machine_id, line_id, incident_id, reason, energy_sources, locks,
                                 locked_by)
        values (:id, :t, :m, :l, :i, :r, cast(:e as jsonb), cast(:k as jsonb), :u)
        returning {_REC_COLS}""", id=_uuid7(), t=s.tenant_id, m=machine_id, l=m.line_id, i=incident_id,
                    r=reason.strip(), e=_sources_json(sources),
                    k=json.dumps([{"person": k.person.strip(), "lock_no": k.lock_no.strip()} for k in locks]),
                    u=s.user_id)
    return _rec(r)


def get_record(s: TenantSession, record_id: UUID) -> LotoRecord:
    r = one_or_none(s, f"select {_REC_COLS} from loto_record where id = :id", id=record_id)
    if r is None:
        raise StoreNotFound(f"loto_record {record_id} not found", details={"table": "loto_record",
                                                                           "id": str(record_id)})
    return _rec(r)


def verify(s: TenantSession, record_id: UUID, note: str) -> LotoRecord:
    """Zero-energy verification (try-start, gauge at zero, test for absence of voltage): what was checked."""
    _check(0 < len(note.strip()) <= 1000, "say what was checked to prove zero energy (1-1000 characters)")
    cur = get_record(s, record_id)
    if cur.status != "locked":
        raise StoreInvalidTransition(f"cannot verify a {cur.status} LOTO record",
                                     details={"from": cur.status, "to": "verified"})
    r = one_or_none(s, f"""
        update loto_record set status = 'verified', verified_by = :u, verified_at = now(), verification_note = :n
        where id = :id and status = 'locked' returning {_REC_COLS}""", u=s.user_id, n=note.strip(), id=record_id)
    return _rec(r)


def release(s: TenantSession, record_id: UUID, note: str = "") -> LotoRecord:
    """Remove the locks. From ``locked`` (never verified, e.g. job cancelled) a note is required."""
    _check(len(note) <= 1000, "note too long")
    cur = get_record(s, record_id)
    if cur.status == "released":
        raise StoreInvalidTransition("LOTO record already released", details={"from": "released", "to": "released"})
    if cur.status == "locked":
        _check(bool(note.strip()), "releasing without verification needs a note saying why")
    r = one_or_none(s, f"""
        update loto_record set status = 'released', released_by = :u, released_at = now(), release_note = :n
        where id = :id and status <> 'released' returning {_REC_COLS}""",
                    u=s.user_id, n=note.strip() or None, id=record_id)
    return _rec(r)


def list_records(s: TenantSession, *, line_id: UUID | None = None, machine_id: UUID | None = None,
                 incident_id: UUID | None = None, status: str | None = None, cursor: str | None = None,
                 limit: int | None = None) -> Page[LotoRecord]:
    """LOTO records, newest first (UUIDv7 ids sort by time)."""
    _check(status is None or status in LOTO_STATUSES, "unknown LOTO status")
    n = clamp_limit(limit)
    where, p = [], {}
    for col, v in (("line_id", line_id), ("machine_id", machine_id), ("incident_id", incident_id), ("status", status)):
        if v is not None:
            where.append(f"{col} = :{col}")
            p[col] = v
    key = decode_cursor("loto", cursor)
    if key is not None:
        where.append("id < :_before")
        p["_before"] = UUID(key[0])
    sql = f"select {_REC_COLS} from loto_record" + (" where " + " and ".join(where) if where else "")
    got = rows(s, sql + " order by id desc limit :_lim", **p, _lim=n + 1)
    return Page(items=[_rec(r) for r in got[:n]],
                next_cursor=encode_cursor("loto", [got[n - 1].id]) if len(got) > n else None)


# ==== quality evidence =================================================================================

@dataclass(frozen=True)
class Clause:
    standard: str
    clause: str
    title: str


_IATF = "IATF 16949:2016"
_ISO = "ISO 9001:2015"

#: Which clauses each kind of record is evidence for. Clause numbers and titles as published.
EVIDENCE_CLAUSES: dict[str, tuple[Clause, ...]] = {
    "problem_report": (
        Clause(_ISO, "10.2", "Nonconformity and corrective action"),
        Clause(_IATF, "10.2.3", "Problem solving"),
        Clause(_IATF, "10.2.4", "Error-proofing"),
    ),
    "sop": (
        Clause(_ISO, "7.5.2", "Creating and updating documented information"),
        Clause(_ISO, "7.5.3", "Control of documented information"),
        Clause(_ISO, "8.5.1", "Control of production and service provision"),
        Clause(_IATF, "8.5.1.2", "Standardised work - operator instructions and visual standards"),
    ),
    "pfmea": (
        Clause(_ISO, "6.1", "Actions to address risks and opportunities"),
        Clause(_IATF, "6.1.2.1", "Risk analysis"),
        Clause(_IATF, "8.3.5.2", "Manufacturing process design output"),
    ),
    "training": (
        Clause(_ISO, "7.2", "Competence"),
        Clause(_IATF, "7.2.1", "Competence - supplemental"),
        Clause(_IATF, "7.2.2", "Competence - on-the-job training"),
    ),
}

#: Record retention requirement the audit trail and exports support.
RETENTION_CLAUSE = Clause(_IATF, "7.5.3.2.1", "Record retention")


@dataclass(frozen=True)
class EvidenceItem:
    kind: str                          # problem_report | sop | pfmea | training
    id: str
    title: str
    status: str
    version: int | None
    approved: bool
    approved_at: datetime | None
    machine_id: UUID | None
    clauses: tuple[Clause, ...]


@dataclass(frozen=True)
class LineEvidence:
    line_id: UUID
    items: list[EvidenceItem]
    sources: dict[str, str]            # kind -> ok | not_installed | unavailable


# (kind, table that must exist, SQL with :line, approved predicate column)
_EVIDENCE_SQL: tuple[tuple[str, str, str], ...] = (
    ("problem_report", "problem_report", """
        select id::text as id, coalesce(nullif(title, ''), upper(kind) || ' report') as title, status,
               version, status = 'approved' as approved, approved_at, machine_id
        from problem_report where line_id = :line
        order by (status = 'approved') desc, created_at desc, id desc limit 1000"""),
    ("sop", "sop", """
        select id::text as id, title, status, version, status = 'approved' as approved, approved_at, machine_id
        from sop where line_id = :line
        order by (status = 'approved') desc, created_at desc, id desc limit 1000"""),
    ("pfmea", "pfmea_item", """
        select id::text as id, 'PFMEA ' || coalesce(fault_code, id::text) as title, status, version,
               status = 'approved' as approved, approved_at, machine_id
        from pfmea_item where line_id = :line
        order by (status = 'approved') desc, created_at desc, id desc limit 1000"""),
    ("training", "sop_signoff", """
        select so.id::text as id, 'Sign-off: ' || sp.title as title, 'signed' as status,
               so.sop_version as version, true as approved, so.signed_at as approved_at, sp.machine_id
        from sop_signoff so join sop sp on sp.id = so.sop_id
        where sp.line_id = :line order by so.signed_at desc, so.id desc limit 1000"""),
)


def line_evidence(s: TenantSession, line_id: UUID) -> LineEvidence:
    """Quality records of one line mapped to clauses. Tables from other briefs are optional."""
    require_visible(s, "line", line_id)
    items: list[EvidenceItem] = []
    sources: dict[str, str] = {}
    for kind, table, sql in _EVIDENCE_SQL:
        if one_or_none(s, "select to_regclass(:t) is not null as ok", t=f"public.{table}").ok is not True:
            sources[kind] = "not_installed"
            continue
        sp = s.conn.begin_nested()
        try:
            got = rows(s, sql, line=line_id)
            sp.commit()
        except Exception:  # noqa: BLE001 - another brief's table changed shape: say so, keep the rest
            sp.rollback()
            sources[kind] = "unavailable"
            continue
        sources[kind] = "ok"
        items.extend(EvidenceItem(kind=kind, id=r.id, title=r.title, status=r.status, version=r.version,
                                  approved=bool(r.approved), approved_at=r.approved_at, machine_id=r.machine_id,
                                  clauses=EVIDENCE_CLAUSES[kind]) for r in got)
    return LineEvidence(line_id=line_id, items=items, sources=sources)


# ==== tenant export and deletion =======================================================================

#: Never exported: credential hashes and secret references.
EXPORT_DROP_COLUMNS = frozenset({"hash", "token_hash", "secret_ref", "search_tsv", "embedding"})
EXPORT_MAX_ROWS_PER_TABLE = 100_000


@dataclass(frozen=True)
class TenantExport:
    exported_at: datetime
    tables: dict[str, list[dict[str, Any]]]
    truncated: list[str]               # tables that hit EXPORT_MAX_ROWS_PER_TABLE
    dropped_columns: dict[str, list[str]]


def _tenant_tables(s: Session) -> list[str]:
    return [r.table_name for r in rows(s, """
        select c.table_name from information_schema.columns c
        join information_schema.tables t on t.table_schema = c.table_schema and t.table_name = c.table_name
        where c.table_schema = 'public' and c.column_name = 'tenant_id' and t.table_type = 'BASE TABLE'
        order by c.table_name""")]


def _jsonable(v: Any) -> Any:
    if isinstance(v, (UUID, datetime)):
        return v.isoformat() if isinstance(v, datetime) else str(v)
    if isinstance(v, (bytes, memoryview)):
        return None
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if v is not None and not isinstance(v, (str, int, float, bool)):
        return str(v)
    return v


def export_tenant(s: TenantSession, max_rows: int = EXPORT_MAX_ROWS_PER_TABLE) -> TenantExport:
    """Every tenant table the caller can see through RLS, as JSON-ready rows. Secret columns are dropped."""
    tables: dict[str, list[dict[str, Any]]] = {}
    truncated: list[str] = []
    dropped: dict[str, list[str]] = {}
    for t in _tenant_tables(s):
        sp = s.conn.begin_nested()
        try:
            got = s.conn.execute(text(f'select * from "{t}" where tenant_id = :t limit :n'),
                                 {"t": s.tenant_id, "n": max_rows + 1})
            keys = list(got.keys())
            data = got.fetchall()
            sp.commit()
        except Exception:  # noqa: BLE001 - a table the member may not read (service-only): skip it
            sp.rollback()
            continue
        drop = [k for k in keys if k in EXPORT_DROP_COLUMNS]
        if drop:
            dropped[t] = drop
        if len(data) > max_rows:
            truncated.append(t)
            data = data[:max_rows]
        tables[t] = [{k: _jsonable(v) for k, v in zip(keys, r) if k not in EXPORT_DROP_COLUMNS} for r in data]
    return TenantExport(datetime.now(timezone.utc), tables, truncated, dropped)


def delete_tenant(s: ServiceSession, tenant_id: UUID, *, confirm_name: str) -> dict[str, int]:
    """Documented tenant deletion (docs/compliance/retention.md). Operator only, service role.

    Deletes the tenant row; every tenant table cascades, the audit log included (its append-only trigger
    allows a cascade). Returns the row counts that were removed. Object-storage files are removed
    separately by the operator (the runbook lists the prefix)."""
    r = one_or_none(s, "select name from tenant where id = :t", t=tenant_id)
    if r is None:
        raise StoreNotFound(f"tenant {tenant_id} not found", details={"table": "tenant", "id": str(tenant_id)})
    _check(r.name == confirm_name, "confirm_name does not match the tenant name")
    counts = {}
    for t in _tenant_tables(s):
        counts[t] = int(one_or_none(s, f'select count(*) as n from "{t}" where tenant_id = :t', t=tenant_id).n)
    execute(s, "delete from tenant where id = :t", t=tenant_id)
    return {k: v for k, v in counts.items() if v}
