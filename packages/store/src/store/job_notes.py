"""Job notes (brief 155): what a job brief reads before a job, and the summary filed after it.

**Brief inputs** (read-only): for an open stop (``incident``) or work order, the facts the fixed selection rule in
``ai.features.job_brief`` picks from: past resolved / closed stops and closed work orders of the same machine with
the same fault code (with their fix, parts fitted and any confirmed job summary), the confirmed fault-code manual
row, the storeroom rows holding those parts (bin, quantity) and the machine's LOTO procedure.

**Job summary**: ``job_summary`` rows (migration 0071). A draft is saved when a stop is resolved or closed; a person
confirms it as it is or edited, in one call, and only then is it filed to line main (brief 121): a new released
revision of the line's "Fixes: <machine> · <fault code>" library item, newest entry first, with the confirming
person as the approver. A draft never reaches line main (a check constraint in 0071 holds that too).

Nothing here decides anything about a part. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from parser import normalize_catalog_number

from . import audit, fault_codes, library
from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

WINDOW_DAYS = 365
MAX_PAST = 20
MAX_PARTS = 5
MAX_TEXT = 4000
MAX_NAME = 120
MAX_MAIN_BODY = 50000
ORIGINS = ("ai", "rules")
LANGUAGES = ("en", "es")
STATUSES = ("draft", "confirmed", "superseded")
CLOSED_STOP = ("resolved", "closed")
HUB_TAG = "line-hub"                 # same tags brief 121 gives line-main items, so line main lists it
SUMMARY_TAG = "job-summary"
FIX_TAG = "job-fix:"


def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def fault_key(code: Optional[str]) -> Optional[str]:
    k = re.sub(r"[^A-Z0-9]", "", (code or "").upper())
    return k or None


_KEY_SQL = "regexp_replace(upper(coalesce({col}, '')), '[^A-Z0-9]', '', 'g')"


# ---- brief inputs ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class StopRef:
    kind: str                        # incident | work_order
    id: UUID
    title: str
    machine_id: Optional[UUID]
    machine_name: Optional[str]
    line_id: Optional[UUID]
    fault_code: Optional[str]
    started_at: datetime
    status: str
    is_open: bool


@dataclass(frozen=True)
class PartRow:
    catalog: str
    qty: int
    event_id: Optional[UUID] = None


@dataclass(frozen=True)
class PastStopRow:
    kind: str                        # incident | work_order
    id: UUID
    title: str
    machine_id: Optional[UUID]
    fault_code: Optional[str]
    started_at: datetime
    status: str
    fix_text: Optional[str]
    parts: tuple[PartRow, ...] = ()
    confirmed_summary: Optional[str] = None
    summary_library_item_id: Optional[UUID] = None


@dataclass(frozen=True)
class FaultMeaningRow:
    id: UUID
    code: str
    meaning: Optional[str]
    page: Optional[int]
    filename: Optional[str]


@dataclass(frozen=True)
class BinRow:
    id: UUID
    catalog: str
    bin: Optional[str]
    on_hand: int


@dataclass(frozen=True)
class LotoRow:
    id: UUID
    machine_id: UUID
    energy_sources: int
    kinds: tuple[str, ...]


@dataclass(frozen=True)
class BriefInputs:
    stop: StopRef
    past: list[PastStopRow] = field(default_factory=list)
    meanings: list[FaultMeaningRow] = field(default_factory=list)
    bins: dict[str, BinRow] = field(default_factory=dict)
    loto: Optional[LotoRow] = None


def stop_for_incident(s: TenantSession, incident_id: UUID) -> StopRef:
    r = one_or_none(s, "select i.id, i.title, i.machine_id, m.name as machine_name, coalesce(m.line_id, null) as line_id, "
                       "i.fault_code, i.started_at, i.status from incident i left join machine m on m.id = i.machine_id "
                       "where i.id = :id", id=incident_id)
    if r is None:
        raise StoreNotFound(f"incident {incident_id} not found", details={"table": "incident", "id": str(incident_id)})
    return StopRef(kind="incident", id=r.id, title=r.title, machine_id=r.machine_id, machine_name=r.machine_name,
                   line_id=r.line_id, fault_code=r.fault_code, started_at=r.started_at, status=r.status,
                   is_open=r.status not in CLOSED_STOP)


def _day(d: Any) -> Optional[datetime]:
    return None if d is None else datetime.combine(d, time(0, 0), tzinfo=timezone.utc)


def stop_for_work_order(s: TenantSession, work_order_id: UUID) -> StopRef:
    r = one_or_none(s, "select w.id, w.description, w.external_id, w.machine_id, m.name as machine_name, m.line_id, "
                       "w.failure_code, w.opened_at, w.opened_on, w.closed_at, w.created_at from work_order w "
                       "left join machine m on m.id = w.machine_id where w.id = :id", id=work_order_id)
    if r is None:
        raise StoreNotFound(f"work order {work_order_id} not found",
                            details={"table": "work_order", "id": str(work_order_id)})
    title = (r.description or "").strip()[:200] or f"Work order {r.external_id or ''}".strip()
    return StopRef(kind="work_order", id=r.id, title=title, machine_id=r.machine_id, machine_name=r.machine_name,
                   line_id=r.line_id, fault_code=r.failure_code,
                   started_at=r.opened_at or _day(r.opened_on) or r.created_at,
                   status="closed" if r.closed_at else "open", is_open=r.closed_at is None)


def _past_incidents(s: TenantSession, stop: StopRef, key: str, since: datetime) -> list[PastStopRow]:
    got = rows(s, f"select i.id, i.title, i.machine_id, i.fault_code, i.started_at, i.status, i.fix_text from incident i "
                  f"where i.machine_id = :m and i.status in ('resolved', 'closed') and i.id <> :me "
                  f"and {_KEY_SQL.format(col='i.fault_code')} = :k and i.started_at >= :since "
                  f"and i.started_at <= :until order by i.started_at desc, i.id desc limit :n",
               m=stop.machine_id, me=stop.id, k=key, since=since, until=stop.started_at, n=MAX_PAST)
    ids = [r.id for r in got]
    parts: dict[UUID, list[PartRow]] = {}
    summaries: dict[UUID, Any] = {}
    if ids:
        for p in rows(s, "select e.id, e.incident_id, e.data from incident_event e where e.incident_id = any(:ids) "
                         "and e.kind = 'part_used' and not exists (select 1 from incident_event c where c.corrects = e.id) "
                         "order by e.ts, e.id", ids=ids):
            d = p.data if isinstance(p.data, dict) else json.loads(p.data or "{}")
            if d.get("catalog") and len(parts.setdefault(p.incident_id, [])) < MAX_PARTS:
                parts[p.incident_id].append(PartRow(catalog=str(d["catalog"]), qty=int(d.get("qty") or 1), event_id=p.id))
        for j in rows(s, "select incident_id, text, library_item_id from job_summary where incident_id = any(:ids) "
                         "and status = 'confirmed'", ids=ids):
            summaries[j.incident_id] = j
    return [PastStopRow(kind="incident", id=r.id, title=r.title, machine_id=r.machine_id, fault_code=r.fault_code,
                        started_at=r.started_at, status=r.status, fix_text=r.fix_text, parts=tuple(parts.get(r.id, ())),
                        confirmed_summary=summaries[r.id].text if r.id in summaries else None,
                        summary_library_item_id=summaries[r.id].library_item_id if r.id in summaries else None)
            for r in got]


def _past_work_orders(s: TenantSession, stop: StopRef, key: str, since: datetime) -> list[PastStopRow]:
    got = rows(s, f"select w.id, w.description, w.external_id, w.machine_id, w.failure_code, w.raw_part_ref, "
                  f"coalesce(w.opened_at, w.opened_on::timestamptz, w.created_at) as started_at from work_order w "
                  f"where w.machine_id = :m and w.closed_at is not null and w.id <> :me and w.wo_type <> 'preventive' "
                  f"and {_KEY_SQL.format(col='w.failure_code')} = :k "
                  f"and coalesce(w.opened_at, w.opened_on::timestamptz, w.created_at) between :since and :until "
                  f"order by 7 desc, w.id desc limit :n",
               m=stop.machine_id, me=stop.id, k=key, since=since, until=stop.started_at, n=MAX_PAST)
    out: list[PastStopRow] = []
    for r in got:
        parts: tuple[PartRow, ...] = ()
        if r.raw_part_ref and r.raw_part_ref.strip():
            base, _ = normalize_catalog_number(r.raw_part_ref.strip()[:80])
            parts = (PartRow(catalog=base, qty=1),) if base else ()
        desc = (r.description or "").strip()
        out.append(PastStopRow(kind="work_order", id=r.id, title=desc[:200] or f"Work order {r.external_id or ''}".strip(),
                               machine_id=r.machine_id, fault_code=r.failure_code, started_at=r.started_at,
                               status="closed", fix_text=desc[:400] or None, parts=parts))
    return out


def _bins(s: TenantSession, catalogs: Sequence[str]) -> dict[str, BinRow]:
    wanted = sorted({c for c in catalogs if c})[:50]
    if not wanted:
        return {}
    out: dict[str, BinRow] = {}
    for r in rows(s, "select si.id, coalesce(p.catalog_number, upper(trim(si.raw_part_number))) as catalog, si.bin, "
                     "si.quantity from storeroom_item si left join catalog_part p on p.id = si.catalog_part_id "
                     "where p.catalog_number = any(:c) or upper(trim(si.raw_part_number)) = any(:c) "
                     "order by si.quantity desc nulls last, si.id", c=wanted):
        if r.catalog in out:
            continue
        out[r.catalog] = BinRow(id=r.id, catalog=r.catalog, bin=r.bin, on_hand=int(r.quantity or 0))
    return out


def brief_inputs(s: TenantSession, stop: StopRef) -> BriefInputs:
    """Every fact the brief's selection rule may use, bounded. No machine or no fault code: only the LOTO procedure."""
    key = fault_key(stop.fault_code)
    past: list[PastStopRow] = []
    meanings: list[FaultMeaningRow] = []
    if stop.machine_id is not None and key is not None:
        since = stop.started_at - timedelta(days=WINDOW_DAYS)
        past = _past_incidents(s, stop, key, since) + _past_work_orders(s, stop, key, since)
        past.sort(key=lambda p: (p.started_at, str(p.id)), reverse=True)
        past = past[:MAX_PAST]
        for f in fault_codes.lookup(s, stop.machine_id, stop.fault_code or ""):
            fn = one_or_none(s, "select filename from document where id = :d", d=f.source_document_id) \
                if f.source_document_id else None
            meanings.append(FaultMeaningRow(id=f.id, code=f.code, meaning=f.meaning, page=f.page,
                                            filename=getattr(fn, "filename", None)))
    loto = None
    if stop.machine_id is not None:
        t = audit.get_template(s, stop.machine_id)
        if t is not None:
            loto = LotoRow(id=t.id, machine_id=t.machine_id, energy_sources=len(t.energy_sources),
                           kinds=tuple(dict.fromkeys(e.kind for e in t.energy_sources)))
    bins = _bins(s, [p.catalog for ps in past for p in ps.parts])
    return BriefInputs(stop=stop, past=past, meanings=meanings, bins=bins, loto=loto)


# ---- job summaries ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class JobSummary:
    id: UUID
    incident_id: UUID
    line_id: Optional[UUID]
    machine_id: Optional[UUID]
    fault_code: Optional[str]
    status: str
    origin: str
    language: str
    draft_text: str
    body: dict[str, Any]
    model: Optional[str]
    text: Optional[str]
    edited: bool
    drafted_by: Optional[UUID]
    confirmed_by: Optional[UUID]
    confirmed_by_name: Optional[str]
    confirmed_at: Optional[datetime]
    library_item_id: Optional[UUID]
    library_revision_id: Optional[UUID]
    created_at: datetime


_COLS = ("id, incident_id, line_id, machine_id, fault_code, status, origin, language, draft_text, body, model, text, "
         "edited, drafted_by, confirmed_by, confirmed_by_name, confirmed_at, library_item_id, library_revision_id, "
         "created_at")


def _map(r: Any) -> JobSummary:
    body = r.body if isinstance(r.body, dict) else json.loads(r.body or "{}")
    return JobSummary(id=r.id, incident_id=r.incident_id, line_id=r.line_id, machine_id=r.machine_id,
                      fault_code=r.fault_code, status=r.status, origin=r.origin, language=r.language,
                      draft_text=r.draft_text, body=body, model=r.model, text=r.text, edited=r.edited,
                      drafted_by=r.drafted_by, confirmed_by=r.confirmed_by, confirmed_by_name=r.confirmed_by_name,
                      confirmed_at=r.confirmed_at, library_item_id=r.library_item_id,
                      library_revision_id=r.library_revision_id, created_at=r.created_at)


def _text(v: Optional[str], name: str, limit: int) -> str:
    t = (v or "").strip()
    if not t:
        raise _bad(name, f"{name.replace('_', ' ')} is required")
    if len(t) > limit:
        raise _bad(name, f"{name.replace('_', ' ')} must be at most {limit} characters")
    return t


def get(s: TenantSession, summary_id: UUID) -> JobSummary:
    r = one_or_none(s, f"select {_COLS} from job_summary where id = :id", id=summary_id)
    if r is None:
        raise StoreNotFound(f"job summary {summary_id} not found", details={"table": "job_summary", "id": str(summary_id)})
    return _map(r)


def confirmed_summaries(s: TenantSession, incident_ids: Sequence[UUID]) -> dict[UUID, str]:
    """Confirmed summary text per stop, for the SOP-from-a-fix draft (brief 158). Drafts are left out."""
    ids = list(incident_ids)
    if not ids:
        return {}
    found = rows(s, "select incident_id, text from job_summary where status = 'confirmed' "
                    "and incident_id = any(:ids)", ids=ids)
    return {r.incident_id: r.text for r in found if r.text}


def current(s: TenantSession, incident_id: UUID) -> Optional[JobSummary]:
    """The confirmed summary of a stop, else its newest draft, else None."""
    r = one_or_none(s, f"select {_COLS} from job_summary where incident_id = :i and status <> 'superseded' "
                       "order by (status = 'confirmed') desc, id desc limit 1", i=incident_id)
    return None if r is None else _map(r)


def save_draft(s: TenantSession, incident_id: UUID, *, draft_text: str, body: Mapping[str, Any], origin: str,
               language: str = "en", model: Optional[str] = None) -> JobSummary:
    """A new draft for a resolved or closed stop; earlier drafts are superseded. Refused once one is confirmed."""
    stop = stop_for_incident(s, incident_id)
    if stop.is_open:
        raise StoreInvalidTransition("a job summary is drafted when the stop is resolved or closed",
                                     details={"status": stop.status, "allowed": list(CLOSED_STOP)})
    if origin not in ORIGINS:
        raise _bad("origin", "origin must be ai or rules", allowed=list(ORIGINS))
    if language not in LANGUAGES:
        raise _bad("language", "language must be en or es", allowed=list(LANGUAGES))
    text = _text(draft_text, "draft_text", MAX_TEXT)
    if one_or_none(s, "select 1 from job_summary where incident_id = :i and status = 'confirmed'", i=incident_id):
        raise StoreInvalidTransition("this stop's summary is already confirmed and filed",
                                     details={"status": "confirmed"})
    execute(s, "update job_summary set status = 'superseded', updated_at = now() where incident_id = :i "
               "and status = 'draft'", i=incident_id)
    sid = uuid7()
    execute(s, "insert into job_summary (id, tenant_id, incident_id, line_id, machine_id, fault_code, origin, language, "
               "draft_text, body, model, drafted_by) values (:id, :t, :i, :l, :m, :fc, :o, :lang, :d, "
               "cast(:b as jsonb), :model, :u)",
            id=sid, t=s.tenant_id, i=incident_id, l=stop.line_id, m=stop.machine_id,
            fc=(stop.fault_code or None) and stop.fault_code[:80], o=origin, lang=language, d=text,
            b=json.dumps(dict(body), default=str), model=(model or None) and model[:200], u=s.user_id)
    return get(s, sid)


def _main_item(s: TenantSession, stop: StopRef) -> UUID:
    """The line's "Fixes: <machine> · <fault code>" item, created on first use."""
    tag = (FIX_TAG + (fault_key(stop.fault_code) or "none")).lower()     # library tags are lower case
    r = one_or_none(s, "select id from library_item where line_id = :l and machine_id is not distinct from :m "
                       "and :tag = any(tags) order by id limit 1", l=stop.line_id, m=stop.machine_id, tag=tag)
    if r is not None:
        return r.id
    title = f"Fixes: {stop.machine_name or 'line'} · {stop.fault_code or 'no fault code'}"
    it = library.create_item(s, library.ItemIn(line_id=stop.line_id, kind="maintenance", title=title[:300],  # type: ignore[arg-type]
                                               machine_id=stop.machine_id,
                                               tags=[HUB_TAG, "hub:troubleshooting", SUMMARY_TAG, tag]))
    return it.id


def _file(s: TenantSession, stop: StopRef, j: JobSummary, text: str, name: str) -> tuple[UUID, UUID]:
    item_id = _main_item(s, stop)
    prev = one_or_none(s, "select r.body from library_item x join library_revision r on r.id = x.current_revision_id "
                          "where x.id = :i", i=item_id)
    prev_body = prev.body if prev is not None and isinstance(prev.body, dict) else \
        (json.loads(prev.body) if prev is not None and prev.body else {})
    entry = f"{stop.started_at.date().isoformat()} · {stop.title} · confirmed by {name}\n{text}"
    old = (prev_body.get("text") or "") if isinstance(prev_body, dict) else ""
    body_text = (entry + ("\n\n" + old if old else ""))[:MAX_MAIN_BODY]
    entries = [{"job_summary_id": str(j.id), "incident_id": str(stop.id), "text": text, "confirmed_by": name}]
    entries += (prev_body.get("entries") or []) if isinstance(prev_body, dict) else []
    rev = library.add_revision(s, item_id, library.RevisionIn(
        body={"format": "text", "text": body_text, "hub_kind": "troubleshooting", "job_summary_id": str(j.id),
              "entries": entries[:200]},
        change_note=f"Job summary confirmed by {name} for stop: {stop.title}"[:2000]))
    library.release_revision(s, rev.id, approver_name=name)
    return item_id, rev.id


def confirm(s: TenantSession, summary_id: UUID, *, confirmed_by_name: str, text: Optional[str] = None) -> JobSummary:
    """A person confirms a draft (as drafted, or with their edit). Only now is it filed to line main, under the
    machine and fault code. A stop with no machine on a line is confirmed but not filed."""
    j = get(s, summary_id)
    if j.status != "draft":
        raise StoreInvalidTransition(f"this summary is {j.status}; only a draft is confirmed",
                                     details={"status": j.status, "allowed": ["draft"]})
    name = _text(confirmed_by_name, "confirmed_by_name", MAX_NAME)
    final = _text(text if text is not None else j.draft_text, "text", MAX_TEXT)
    stop = stop_for_incident(s, j.incident_id)
    n = execute(s, "update job_summary set status = 'confirmed', text = :x, edited = :e, confirmed_by = :u, "
                   "confirmed_by_name = :n, confirmed_at = now(), updated_at = now() where id = :id and status = 'draft'",
                id=summary_id, x=final, e=final != j.draft_text, u=s.user_id, n=name)
    if n != 1:
        raise StoreInvalidTransition("the summary changed meanwhile; reload it", details={"status": j.status})
    if stop.line_id is not None:
        item_id, rev_id = _file(s, stop, j, final, name)
        execute(s, "update job_summary set library_item_id = :li, library_revision_id = :r where id = :id",
                li=item_id, r=rev_id, id=summary_id)
    return get(s, summary_id)


def confirmed_for(s: TenantSession, machine_id: UUID, fault_code: Optional[str], *, limit: int = 20) -> list[JobSummary]:
    """Confirmed summaries of a machine + fault code, newest first."""
    key = fault_key(fault_code)
    return [_map(r) for r in rows(
        s, f"select {_COLS} from job_summary where machine_id = :m and status = 'confirmed' "
           f"and {_KEY_SQL.format(col='fault_code')} = coalesce(:k, '') order by confirmed_at desc, id desc limit :n",
        m=machine_id, k=key, n=max(1, min(limit, 100)))]


__all__ = ["BinRow", "BriefInputs", "FaultMeaningRow", "JobSummary", "LotoRow", "PartRow", "PastStopRow", "StopRef",
           "brief_inputs", "confirm", "confirmed_for", "current", "fault_key", "get", "save_draft",
           "stop_for_incident", "stop_for_work_order"]
