"""HMI alarms (brief 91): alarm maps, alarm history import, HMI view tokens and settings, the HMI view.

* Alarm map: one row per HMI alarm of a machine (number, text, fault code, trigger tag + bit or value,
  source file), read from an HMI alarm configuration export by ``parser.hmi``. Rows start ``proposed``;
  a person confirms them on the review screen, and only confirmed rows go to collectors. ``review``
  lists the fault codes with no entry in the machine's confirmed fault-code library (brief 73).
* Alarm history: HMI alarm log intervals become closed ``downtime_event`` rows (source 'file', reason =
  the mapped fault code) for lines with no live connection; a re-import updates the same rows.
* HMI view tokens: view-only, per machine, revocable; only the sha256 is stored. ``resolve_token`` runs
  as the service role (the caller's tenant is unknown until the token is found), like API keys.
* ``view``: what the lineside HMI page shows for one machine (current fault, meaning, manual page, first
  checks, spares on the shelf, seen before, open incident), from fixed rules over stored facts. No AI.
* ``maybe_open_incident``: on a new live fault with no open incident, open one through brief 88's
  ``store.incidents`` when that module exists and the machine's setting allows it (default on).

Every tenant query runs under the caller's tenant (RLS). Read-only toward plant systems: nothing here is
written to an HMI, PLC or OPC UA server.
"""
from __future__ import annotations

import builtins
import hashlib
import importlib
import logging
import re
import secrets
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from types import ModuleType
from typing import Any, Optional
from uuid import UUID

from parser import normalize_catalog_number
from parser.hmi import AlarmDef, AlarmInterval, AlarmMapResult

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import ServiceSession, TenantSession
from .walkdowns import uuid7

log = logging.getLogger("store.alarm_maps")

STATUSES = ("proposed", "confirmed")
FORMATS = ("factorytalk_view", "factorytalk_ae", "wincc", "weintek", "proface", "generic")
MAX_ROWS_PER_MACHINE = 20_000
MAX_FAULT_CODE = 100
MAX_FILENAME = 255
MAX_UNMATCHED = 200
MAX_HISTORY_INTERVALS = 50_000
TOKEN_PREFIX = "hmi_"
TOKEN_RANDOM_CHARS = 32
DISPLAY_PREFIX_LEN = 8
TOUCH_INTERVAL_SECONDS = 60
MAX_LABEL = 200
MAX_TOKENS_PER_MACHINE = 50
STOP_STATES = ("stopped", "faulted")
OPEN_INCIDENT = ("open", "monitoring")

_MAP_COLS = ("id, machine_id, alarm_number, alarm_text, fault_code, tag, bit, trigger, trigger_value, severity, "
             "source_file, source_format, source_row, status, confirmed_by, confirmed_at, created_at, updated_at")
_TOKEN_COLS = "id, tenant_id, machine_id, prefix, label, created_by, created_at, last_used_at, revoked_at"


# ---- types ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class AlarmMapRow:
    id: UUID
    machine_id: UUID
    alarm_number: str
    alarm_text: str
    fault_code: str
    tag: Optional[str]
    bit: Optional[int]
    trigger: str
    trigger_value: Optional[str]
    severity: Optional[int]
    source_file: str
    source_format: str
    source_row: Optional[int]
    status: str
    confirmed_by: Optional[UUID]
    confirmed_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime

    def to_def(self) -> AlarmDef:
        return AlarmDef(number=self.alarm_number, text=self.alarm_text, tag=self.tag, bit=self.bit,
                        trigger=self.trigger, trigger_value=self.trigger_value, severity=self.severity,
                        source_row=self.source_row or 0, fault_code=self.fault_code)


@dataclass(frozen=True)
class SaveResult:
    created: int
    updated: int
    unchanged: int
    bad_rows: builtins.list[dict]


@dataclass(frozen=True)
class MapReview:
    total: int
    proposed: int
    confirmed: int
    matched: int                                   # fault codes with a confirmed library entry
    unmatched_codes: builtins.list[str]            # fault codes with none (bounded)


@dataclass(frozen=True)
class HistoryImport:
    intervals: int
    imported: int
    still_active: int                              # never cleared in the file: not stored
    unmapped: builtins.list[str]                   # alarm numbers with no map row (stored with their number)


@dataclass(frozen=True)
class HmiToken:
    id: UUID
    machine_id: UUID
    prefix: str
    label: Optional[str]
    created_by: Optional[UUID]
    created_at: datetime
    last_used_at: Optional[datetime]
    revoked_at: Optional[datetime]

    @property
    def revoked(self) -> bool:
        return self.revoked_at is not None


@dataclass(frozen=True)
class TokenGrant:
    """What a valid view token allows: reading one machine, as the person who made the token."""
    token_id: UUID
    tenant_id: UUID
    machine_id: UUID
    user_id: UUID


@dataclass(frozen=True)
class HmiSettings:
    machine_id: UUID
    auto_open_incident: bool


@dataclass(frozen=True)
class FaultEntry:
    code: str
    meaning: Optional[str]
    causes: tuple[str, ...]
    remedy: Optional[str]
    manual: Optional[str]
    page: Optional[int]
    quote: Optional[str]


@dataclass(frozen=True)
class SpareStock:
    catalog_number: str
    on_shelf: int
    locations: tuple[str, ...]                     # "Storeroom A (bin 12): 3"
    lifecycle: Optional[str] = None


@dataclass(frozen=True)
class SeenBefore:
    count: int                                     # earlier stops with this fault code on this machine
    last_at: Optional[datetime]
    last_minutes: Optional[float]
    fixes: tuple[str, ...] = ()                    # "what fixed it" of resolved incidents (brief 88)


@dataclass(frozen=True)
class OpenIncident:
    id: UUID
    title: str
    status: str
    started_at: datetime


@dataclass(frozen=True)
class HmiView:
    machine_id: UUID
    machine_name: str
    line_name: Optional[str]
    state: Optional[str]
    state_since: Optional[datetime]
    fault_code: Optional[str]
    alarm_text: Optional[str]
    faults: tuple[FaultEntry, ...]
    spares: tuple[SpareStock, ...]
    seen_before: Optional[SeenBefore]
    open_incident: Optional[OpenIncident]
    last_seen: Optional[datetime]
    notes: tuple[str, ...] = field(default=())


def _bad(field_name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name})


def _map_row(r: Any) -> AlarmMapRow:
    return AlarmMapRow(**{k: getattr(r, k) for k in AlarmMapRow.__dataclass_fields__})


def _map_token(r: Any) -> HmiToken:
    return HmiToken(id=r.id, machine_id=r.machine_id, prefix=r.prefix, label=r.label, created_by=r.created_by,
                    created_at=r.created_at, last_used_at=r.last_used_at, revoked_at=r.revoked_at)


def _fault_key(code: Optional[str]) -> str:
    from parser.documents.fault_codes import normalize_fault_code
    return normalize_fault_code(code or "") or ""


# ---- alarm map -----------------------------------------------------------------------------------

def save_map(s: TenantSession, machine_id: UUID, source_file: str, result: AlarmMapResult) -> SaveResult:
    """Store a parsed alarm configuration export for the machine. A row whose number exists is updated;
    if its trigger or text changed it goes back to `proposed` (a person confirms it again). A fault code a
    person set on a confirmed row is kept."""
    name = (source_file or "").strip()[:MAX_FILENAME] or "alarms"
    if result.format not in FORMATS:
        raise _bad("format", f"format must be one of {builtins.list(FORMATS)}")
    require_visible(s, "machine", machine_id)
    existing = {r.alarm_number: r for r in rows(
        s, f"select {_MAP_COLS} from alarm_map where machine_id = :m", m=machine_id)}
    new_numbers = {a.number for a in result.alarms} - set(existing)
    if len(existing) + len(new_numbers) > MAX_ROWS_PER_MACHINE:
        raise _bad("alarms", f"a machine can have at most {MAX_ROWS_PER_MACHINE} mapped alarms")
    created = updated = unchanged = 0
    for a in result.alarms:
        old = existing.get(a.number)
        if old is None:
            execute(s, "insert into alarm_map (id, tenant_id, machine_id, alarm_number, alarm_text, fault_code, tag, "
                       "bit, trigger, trigger_value, severity, source_file, source_format, source_row) values "
                       "(:id, :t, :m, :n, :txt, :fc, :tag, :bit, :tr, :tv, :sev, :f, :fmt, :row)",
                    id=uuid7(), t=s.tenant_id, m=machine_id, n=a.number, txt=a.text, fc=a.fault_code[:MAX_FAULT_CODE],
                    tag=a.tag, bit=a.bit, tr=a.trigger, tv=a.trigger_value, sev=a.severity, f=name,
                    fmt=result.format, row=a.source_row)
            created += 1
            continue
        same = (old.alarm_text, old.tag, old.bit, old.trigger, old.trigger_value) == (
            a.text, a.tag, a.bit, a.trigger, a.trigger_value)
        if same and old.severity == a.severity:
            unchanged += 1
            continue
        execute(s, "update alarm_map set alarm_text = :txt, tag = :tag, bit = :bit, trigger = :tr, "
                   "trigger_value = :tv, severity = :sev, source_file = :f, source_format = :fmt, source_row = :row, "
                   "status = case when :same then status else 'proposed' end, "
                   "confirmed_by = case when :same then confirmed_by else null end, "
                   "confirmed_at = case when :same then confirmed_at else null end, updated_at = now() "
                   "where id = :id",
                id=old.id, txt=a.text, tag=a.tag, bit=a.bit, tr=a.trigger, tv=a.trigger_value, sev=a.severity,
                f=name, fmt=result.format, row=a.source_row, same=same)
        updated += 1
    return SaveResult(created=created, updated=updated, unchanged=unchanged, bad_rows=builtins.list(result.bad_rows))


def list_map(s: TenantSession, machine_id: UUID, *, status: Optional[str] = None, cursor: Optional[str] = None,
             limit: Optional[int] = None) -> Page[AlarmMapRow]:
    """The machine's alarm map ordered by alarm number (numbers sort numerically first), keyset paged."""
    if status is not None and status not in STATUSES:
        raise _bad("status", f"status must be one of {builtins.list(STATUSES)}")
    require_visible(s, "machine", machine_id)
    n = clamp_limit(limit)
    sort = "lpad(coalesce(substring(alarm_number from '^[0-9]{1,18}$'), ''), 18, '0') || '|' || alarm_number"
    where, params = ["machine_id = :m"], {"m": machine_id, "_lim": n + 1}
    if status:
        where.append("status = :st")
        params["st"] = status
    key = decode_cursor("alarm_map", cursor)
    if key is not None:
        where.append(f"({sort}) > :after")
        params["after"] = key[0]
    got = rows(s, f"select {_MAP_COLS}, {sort} as sort_key from alarm_map where {' and '.join(where)} "
                  f"order by sort_key limit :_lim", **params)
    nxt = encode_cursor("alarm_map", [got[n - 1].sort_key]) if len(got) > n else None
    return Page(items=[_map_row(r) for r in got[:n]], next_cursor=nxt)


def get_row(s: TenantSession, row_id: UUID) -> AlarmMapRow:
    r = one_or_none(s, f"select {_MAP_COLS} from alarm_map where id = :id", id=row_id)
    if r is None:
        raise StoreNotFound(f"alarm_map {row_id} not found", details={"table": "alarm_map", "id": str(row_id)})
    return _map_row(r)


def set_fault_code(s: TenantSession, row_id: UUID, fault_code: str) -> AlarmMapRow:
    """A person changes the fault code an alarm means (for example 'Alarm 104' -> 'E-104'); back to proposed."""
    code = (fault_code or "").strip()
    if not code or len(code) > MAX_FAULT_CODE:
        raise _bad("fault_code", f"fault_code must be 1 to {MAX_FAULT_CODE} characters")
    n = execute(s, "update alarm_map set fault_code = :c, status = 'proposed', confirmed_by = null, "
                   "confirmed_at = null, updated_at = now() where id = :id", c=code, id=row_id)
    if not n:
        raise StoreNotFound(f"alarm_map {row_id} not found", details={"table": "alarm_map", "id": str(row_id)})
    return get_row(s, row_id)


def confirm(s: TenantSession, machine_id: UUID, ids: Optional[Sequence[UUID]] = None) -> int:
    """Confirm proposed rows (all of the machine's, or the given ids). Returns how many were confirmed."""
    require_visible(s, "machine", machine_id)
    where, params = ["machine_id = :m", "status = 'proposed'"], {"m": machine_id, "u": s.user_id}
    if ids is not None:
        if not ids:
            return 0
        where.append("id = any(:ids)")
        params["ids"] = [UUID(str(i)) for i in ids]
    return execute(s, "update alarm_map set status = 'confirmed', confirmed_by = :u, confirmed_at = now(), "
                      f"updated_at = now() where {' and '.join(where)}", **params)


def confirmed_defs(s: TenantSession, machine_id: UUID) -> builtins.list[AlarmDef]:
    """Confirmed rows as decoder input (what a collector decodes), by alarm number. Bounded."""
    got = rows(s, f"select {_MAP_COLS} from alarm_map where machine_id = :m and status = 'confirmed' "
                  "order by alarm_number limit :n", m=machine_id, n=MAX_ROWS_PER_MACHINE)
    return [_map_row(r).to_def() for r in got]


def review(s: TenantSession, machine_id: UUID) -> MapReview:
    """Counts and the fault codes the confirmed fault-code library does not know (brief 73)."""
    from . import fault_codes

    counts = one_or_none(s, "select count(*) as total, count(*) filter (where status = 'proposed') as proposed "
                            "from alarm_map where machine_id = :m", m=machine_id)
    codes = [r.fault_code for r in rows(s, "select distinct fault_code from alarm_map where machine_id = :m "
                                           "order by fault_code limit :n", m=machine_id, n=MAX_ROWS_PER_MACHINE)]
    known = {f.code_key for f in fault_codes.list_for_machine(s, machine_id)}
    unmatched = [c for c in codes if _fault_key(c) not in known]
    return MapReview(total=int(counts.total), proposed=int(counts.proposed),
                     confirmed=int(counts.total) - int(counts.proposed), matched=len(codes) - len(unmatched),
                     unmatched_codes=unmatched[:MAX_UNMATCHED])


def alarm_for_code(s: TenantSession, machine_id: UUID, code: str) -> Optional[AlarmMapRow]:
    """The map row for a fault code (or alarm number), confirmed rows first."""
    r = one_or_none(s, f"select {_MAP_COLS} from alarm_map where machine_id = :m and "
                       "(fault_code = :c or alarm_number = :c) order by (status = 'confirmed') desc, "
                       "(fault_code = :c) desc limit 1", m=machine_id, c=code)
    return None if r is None else _map_row(r)


# ---- alarm history -------------------------------------------------------------------------------

def import_history(s: TenantSession, machine_id: UUID, filename: str,
                   intervals: Sequence[AlarmInterval]) -> HistoryImport:
    """Closed alarm intervals -> downtime_event rows for the machine (reason = mapped fault code).
    Alarms still active at the end of the file are counted, not stored. Re-importing updates the rows."""
    if len(intervals) > MAX_HISTORY_INTERVALS:
        raise _bad("intervals", f"at most {MAX_HISTORY_INTERVALS} alarm intervals per import")
    m = one_or_none(s, "select id, line_id from machine where id = :id", id=machine_id)
    if m is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    by_number = {r.alarm_number: r for r in rows(
        s, "select alarm_number, fault_code, alarm_text from alarm_map where machine_id = :m", m=machine_id)}
    imported = still = 0
    unmapped: dict[str, None] = {}
    for iv in intervals:
        if iv.end is None:
            still += 1
            continue
        row = by_number.get(iv.number or "")
        if row is None and iv.number:
            unmapped[iv.number] = None
        code = row.fault_code if row else (iv.number or None)
        text = (iv.text or (row.alarm_text if row else "") or None)
        key = f"hmi|{machine_id}|{iv.number or iv.text}|{iv.start.isoformat()}"
        execute(s, """
insert into downtime_event (id, tenant_id, line_id, machine_id, machine_ref, natural_key, started_at, ended_at,
                            reason_code, reason_text, planned, source_row, match_method, match_reason, source)
values (:id, :t, :l, :m, :mref, :key, :start, :end, :code, :text, false, :row, 'hmi_alarm_log', :fname, 'file')
on conflict (tenant_id, natural_key) do update set ended_at = excluded.ended_at,
  reason_code = excluded.reason_code, reason_text = excluded.reason_text, source_row = excluded.source_row,
  match_reason = excluded.match_reason
""", id=uuid7(), t=s.tenant_id, l=m.line_id, m=machine_id, mref=str(machine_id), key=key[:500], start=iv.start,
                end=iv.end, code=(code or None) and code[:100], text=text and text[:500],
                row=max(1, iv.source_row), fname=(filename or "")[:MAX_FILENAME] or None)
        imported += 1
    return HistoryImport(intervals=len(intervals), imported=imported, still_active=still,
                         unmapped=builtins.list(unmapped)[:MAX_UNMATCHED])


# ---- HMI view tokens -----------------------------------------------------------------------------

def generate_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(TOKEN_RANDOM_CHARS)[:TOKEN_RANDOM_CHARS]


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_token(s: TenantSession, machine_id: UUID, label: Optional[str] = None) -> tuple[HmiToken, str]:
    """A view-only token for one machine. Returns (record, plaintext): show the plaintext once."""
    label = (label or "").strip() or None
    if label and len(label) > MAX_LABEL:
        raise _bad("label", f"label must be at most {MAX_LABEL} characters")
    require_visible(s, "machine", machine_id)
    live = one_or_none(s, "select count(*) as n from hmi_view_token where machine_id = :m and revoked_at is null",
                       m=machine_id)
    if live.n >= MAX_TOKENS_PER_MACHINE:
        raise _bad("machine_id", f"a machine can have at most {MAX_TOKENS_PER_MACHINE} active HMI tokens")
    token = generate_token()
    r = one_or_none(s, "insert into hmi_view_token (id, tenant_id, machine_id, token_hash, prefix, label, created_by) "
                       f"values (:id, :t, :m, :h, :p, :l, :u) returning {_TOKEN_COLS}",
                    id=uuid7(), t=s.tenant_id, m=machine_id, h=hash_token(token), p=token[:DISPLAY_PREFIX_LEN],
                    l=label, u=s.user_id)
    return _map_token(r), token


def list_tokens(s: TenantSession, machine_id: UUID) -> builtins.list[HmiToken]:
    got = rows(s, f"select {_TOKEN_COLS} from hmi_view_token where machine_id = :m order by id limit :n",
               m=machine_id, n=500)
    return [_map_token(r) for r in got]


def revoke_token(s: TenantSession, token_id: UUID) -> HmiToken:
    """Idempotent: revoking a revoked token keeps the first revoked_at."""
    r = one_or_none(s, "update hmi_view_token set revoked_at = coalesce(revoked_at, now()) where id = :id "
                       f"returning {_TOKEN_COLS}", id=token_id)
    if r is None:
        raise StoreNotFound(f"hmi_view_token {token_id} not found",
                            details={"table": "hmi_view_token", "id": str(token_id)})
    return _map_token(r)


def resolve_token(s: ServiceSession, token: str) -> Optional[TokenGrant]:
    """Service role: the grant for a valid, unrevoked token whose creator still exists, else None.
    Records use at most once a minute."""
    if not token or not token.startswith(TOKEN_PREFIX) or len(token) > 100:
        return None
    r = one_or_none(s, "select id, tenant_id, machine_id, created_by, revoked_at from hmi_view_token "
                       "where token_hash = :h", h=hash_token(token))
    if r is None or r.revoked_at is not None or r.created_by is None:
        return None
    execute(s, "update hmi_view_token set last_used_at = now() where id = :id and "
               "(last_used_at is null or last_used_at < now() - make_interval(secs => :iv))",
            id=r.id, iv=TOUCH_INTERVAL_SECONDS)
    return TokenGrant(token_id=r.id, tenant_id=r.tenant_id, machine_id=r.machine_id, user_id=r.created_by)


# ---- settings ------------------------------------------------------------------------------------

def get_settings(s: TenantSession, machine_id: UUID) -> HmiSettings:
    require_visible(s, "machine", machine_id)
    r = one_or_none(s, "select auto_open_incident from hmi_setting where machine_id = :m", m=machine_id)
    return HmiSettings(machine_id=machine_id, auto_open_incident=True if r is None else bool(r.auto_open_incident))


def set_settings(s: TenantSession, machine_id: UUID, *, auto_open_incident: bool) -> HmiSettings:
    if not isinstance(auto_open_incident, bool):
        raise _bad("auto_open_incident", "auto_open_incident must be true or false")
    require_visible(s, "machine", machine_id)
    execute(s, "insert into hmi_setting (tenant_id, machine_id, auto_open_incident, updated_by) "
               "values (:t, :m, :v, :u) on conflict (tenant_id, machine_id) do update set "
               "auto_open_incident = excluded.auto_open_incident, updated_by = excluded.updated_by, updated_at = now()",
            t=s.tenant_id, m=machine_id, v=auto_open_incident, u=s.user_id)
    return get_settings(s, machine_id)


# ---- incidents (brief 88), behind a feature check -------------------------------------------------

def incidents_module() -> Optional[ModuleType]:
    """``store.incidents`` when brief 88 is installed, else None."""
    try:
        return importlib.import_module("store.incidents")
    except ImportError:
        return None


def _open_incident(inc: ModuleType, s: TenantSession, machine_id: UUID) -> Optional[Any]:
    page = inc.list_incidents(s, status=builtins.list(OPEN_INCIDENT), machine_id=machine_id, limit=1)
    return page.items[0] if page.items else None


def maybe_open_incident(s: TenantSession, machine_id: UUID, fault_code: str, started_at: datetime, *,
                        text: Optional[str] = None, incidents: Optional[ModuleType] = None) -> Optional[Any]:
    """Open an incident for a new live fault when the machine's setting allows it (default on), brief 88 is
    installed and no incident is open on the machine. Returns the new incident, else None."""
    inc = incidents if incidents is not None else incidents_module()
    if inc is None or not fault_code or not get_settings(s, machine_id).auto_open_incident:
        return None
    if _open_incident(inc, s, machine_id) is not None:
        return None
    if text is None:
        row = alarm_for_code(s, machine_id, fault_code)
        text = row.alarm_text if row else None
    title = f"{fault_code}: {text}" if text else f"Fault {fault_code}"
    created = inc.create(s, inc.IncidentIn(title=title[:200], machine_id=machine_id, fault_code=fault_code,
                                           started_at=started_at, severity=2))
    log.info("hmi incident opened", extra={"machine_id": str(machine_id), "incident_id": str(created.id)})
    return created


def on_live_events(s: TenantSession, machine_id: UUID, events: Iterable[Any], *,
                   incidents: Optional[ModuleType] = None) -> builtins.list[Any]:
    """Hook for POST /collector/events: for each `faulted` event with a reason code, maybe open an incident.
    `events` are store.live.StateEventIn-like (state, ts, reason_code, reason_text)."""
    opened = []
    for e in events:
        if getattr(e, "state", None) == "faulted" and getattr(e, "reason_code", None):
            got = maybe_open_incident(s, machine_id, e.reason_code, e.ts, text=getattr(e, "reason_text", None),
                                      incidents=incidents)
            if got is not None:
                opened.append(got)
    return opened


# ---- the HMI view --------------------------------------------------------------------------------

_CATALOG_IN_TEXT = re.compile(r"[A-Z0-9][A-Z0-9\-/.]{3,30}[A-Z0-9]", re.I)


def _spares(s: TenantSession, machine_id: UUID, faults: Sequence[FaultEntry]) -> builtins.list[SpareStock]:
    """Parts of this machine named in the fault entry text (catalog number in meaning, causes or remedy),
    with the storeroom stock of the machine's plant (brief 90's availability when installed)."""
    text = " ".join(" ".join([f.meaning or "", f.remedy or "", *f.causes]) for f in faults)
    if not text.strip():
        return []
    named = {normalize_catalog_number(t)[0] for t in _CATALOG_IN_TEXT.findall(text)}
    devices = rows(s, "select distinct d.raw_catalog_number from device d where d.machine_id = :m "
                      "and d.raw_catalog_number is not null limit 500", m=machine_id)
    wanted = sorted({r.raw_catalog_number for r in devices if normalize_catalog_number(r.raw_catalog_number)[0] in named})
    if not wanted:
        return []
    try:
        avail = importlib.import_module("store.availability")
    except ImportError:
        avail = None
    if avail is not None:
        out = []
        for p in avail.for_catalog_numbers(s, wanted):
            locs = tuple(f"{r.storeroom_name}{f' (bin {r.bin})' if r.bin else ''}: {r.quantity}" for r in p.shelf)
            out.append(SpareStock(catalog_number=p.key.requested, on_shelf=sum(r.quantity for r in p.shelf),
                                  locations=locs, lifecycle=p.lifecycle.status if p.lifecycle else None))
        return out
    stock = rows(s, "select st.name, i.bin, i.raw_part_number, greatest(i.quantity, 0) as qty from storeroom_item i "
                    "join storeroom st on st.id = i.storeroom_id join line l on l.plant_id = st.plant_id "
                    "join machine m on m.line_id = l.id where m.id = :m and i.raw_part_number is not null "
                    "limit 20000", m=machine_id)
    out = []
    for cat in wanted:
        key = normalize_catalog_number(cat)
        hits = [r for r in stock if normalize_catalog_number(r.raw_part_number)[0] == key[0]
                and (key[1] is None or normalize_catalog_number(r.raw_part_number)[1] in (None, key[1]))]
        out.append(SpareStock(catalog_number=cat, on_shelf=sum(int(r.qty) for r in hits),
                              locations=tuple(f"{r.name}{f' (bin {r.bin})' if r.bin else ''}: {int(r.qty)}"
                                              for r in hits if r.qty)))
    return out


def _seen_before(s: TenantSession, machine_id: UUID, code: str, since: Optional[datetime],
                 inc: Optional[ModuleType]) -> SeenBefore:
    where = "machine_id = :m and reason_code = :c and not is_open"
    params: dict[str, Any] = {"m": machine_id, "c": code}
    if since is not None:
        where += " and started_at < :since"
        params["since"] = since
    r = one_or_none(s, f"select count(*) as n, max(started_at) as last_at from downtime_counted where {where}", **params)
    last_minutes = None
    if r.last_at is not None:
        d = one_or_none(s, f"select ended_at, started_at from downtime_counted where {where} and started_at = :la "
                           "limit 1", la=r.last_at, **params)
        last_minutes = round((d.ended_at - d.started_at).total_seconds() / 60, 1) if d else None
    fixes: tuple[str, ...] = ()
    if inc is not None:
        try:
            similar = inc.list_similar(s, machine_id, code, None, 3)
            fixes = tuple(x.incident.fix_text for x in similar if getattr(x.incident, "fix_text", None))
        except Exception as exc:  # noqa: BLE001 - seen-before is best effort on the HMI
            log.warning("hmi seen-before incidents failed", extra={"error_class": type(exc).__name__})
    return SeenBefore(count=int(r.n), last_at=r.last_at, last_minutes=last_minutes, fixes=fixes)


def view(s: TenantSession, machine_id: UUID, *, incidents: Optional[ModuleType] = None) -> HmiView:
    """Everything the lineside HMI page shows for one machine. Fixed rules over stored facts, no AI."""
    from . import fault_codes

    m = one_or_none(s, "select m.id, m.name, l.name as line_name from machine m left join line l on l.id = m.line_id "
                       "where m.id = :id", id=machine_id)
    if m is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    src = one_or_none(s, "select state, state_since, state_reason_code, state_reason_text, last_seen from live_source "
                         "where machine_id = :m order by state_since desc nulls last, last_seen desc nulls last "
                         "limit 1", m=machine_id)
    state = src.state if src else None
    code = src.state_reason_code if src and state in STOP_STATES else None
    inc = incidents if incidents is not None else incidents_module()
    alarm_text = src.state_reason_text if src and code else None
    faults: builtins.list[FaultEntry] = []
    spares: builtins.list[SpareStock] = []
    seen = None
    notes: builtins.list[str] = []
    if code:
        row = alarm_for_code(s, machine_id, code)
        if row is not None:
            alarm_text = alarm_text or row.alarm_text
        for f in fault_codes.lookup(s, machine_id, code)[:3]:
            faults.append(FaultEntry(code=f.code, meaning=f.meaning, causes=tuple(f.causes), remedy=f.remedy,
                                     manual=f.document_filename, page=f.page, quote=f.quote))
        if not faults:
            notes.append("This fault code is not in the confirmed fault-code library yet.")
        try:
            spares = _spares(s, machine_id, faults)
        except Exception as exc:  # noqa: BLE001 - one missing section never blanks the HMI
            log.warning("hmi spares failed", extra={"error_class": type(exc).__name__})
        seen = _seen_before(s, machine_id, code, src.state_since, inc)
    open_inc = None
    if inc is not None:
        try:
            got = _open_incident(inc, s, machine_id)
            if got is not None:
                open_inc = OpenIncident(id=got.id, title=got.title, status=got.status, started_at=got.started_at)
        except Exception as exc:  # noqa: BLE001
            log.warning("hmi open incident failed", extra={"error_class": type(exc).__name__})
    return HmiView(machine_id=m.id, machine_name=m.name, line_name=m.line_name, state=state,
                   state_since=src.state_since if src else None, fault_code=code, alarm_text=alarm_text,
                   faults=tuple(faults), spares=tuple(spares), seen_before=seen, open_incident=open_inc,
                   last_seen=src.last_seen if src else None, notes=tuple(notes))


__all__ = [
    "AlarmMapRow", "FORMATS", "FaultEntry", "HistoryImport", "HmiSettings", "HmiToken", "HmiView", "MapReview",
    "OpenIncident", "STATUSES", "SaveResult", "SeenBefore", "SpareStock", "TOKEN_PREFIX", "TokenGrant",
    "alarm_for_code", "confirm", "confirmed_defs", "create_token", "generate_token", "get_row", "get_settings",
    "hash_token", "import_history", "incidents_module", "list_map", "list_tokens", "maybe_open_incident",
    "on_live_events", "resolve_token", "review", "revoke_token", "save_map", "set_fault_code", "set_settings", "view",
]
