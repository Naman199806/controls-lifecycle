"""Fault history (brief 242, migration 0242): what fixed it last time, kept as the plant's own words.

When a maintenance ticket closes as fixed, the person who closed it can say in three short fields what the cause was, what
fixed it and which parts went in (``prefill`` fills them in from the ticket and its last comment). Skipping is allowed and
is recorded as a skip, so it is counted (``stats``). The matching itself is a fixed rule in ``rules.fault_match``: this
module only loads the candidates and the occurrences, and never ranks or decides anything (the repositories do not import
``rules``; the API joins them).

A fix on a restricted ticket is hidden from people who cannot open that ticket by row-level security, like the ticket.
Read-only toward PLCs, MES and CMMS: nothing here writes to any of them.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

Person = tuple[UUID, str]

MAX_CANDIDATES = 500
MAX_OCCURRENCES = 2000
MAX_PARTS = 12
MAX_CAUSE = 300
MAX_FIX = 1000
MAX_PART = 80
#: Closed as fixed: the only tickets that carry a fix.
FIXED_STATES = ("done", "verified")

NOT_CLOSED = "FAULT_FIX_TICKET_NOT_FIXED"
EMPTY = "FAULT_FIX_EMPTY"
TOO_LONG = "FAULT_FIX_TOO_LONG"
MINUTES_INVALID = "FAULT_FIX_MINUTES_INVALID"


def _bad(code: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"ticket_code": code})


def clean_parts(parts: Sequence[str]) -> list[str]:
    """Trimmed, no blanks, no repeats (case-insensitive), at most 12, each up to 80 characters."""
    out: list[str] = []
    seen: set[str] = set()
    for p in parts:
        p = " ".join((p or "").split())[:MAX_PART]
        if p and p.lower() not in seen:
            seen.add(p.lower())
            out.append(p)
    return out[:MAX_PARTS]


def split_parts(note: str) -> list[str]:
    """A ticket's free parts note ("2x 22-FAN1, contactor LC1D09; fuse") as a list of parts."""
    flat = (note or "").replace("\n", ",").replace(";", ",")
    return clean_parts(flat.split(","))


# ---- the ticket a fix belongs to --------------------------------------------------------------------------------------

_TICKET = ("select t.id, t.plant_id, t.line_id, t.machine_id, t.fault_code, t.stop_minutes, t.cause, t.parts_note, t.status, "
           "t.close_reason, t.created_at, t.number, t.title, "
           "(select coalesce(r.model, m.model) from machine m left join machine_record r on r.machine_id = m.id where m.id = t.machine_id) as model, "
           "(select l.label from ticket_link l where l.ticket_id = t.id and l.target = 'alarm' order by l.created_at, l.id limit 1) as alarm_text, "
           "(select e.at from ticket_event e where e.ticket_id = t.id and e.kind = 'status' and e.text like '%→ Done' order by e.at desc limit 1) as closed_at, "
           "(select e.body from ticket_event e where e.ticket_id = t.id and e.kind = 'comment' and e.struck_at is null and e.body is not null "
           "order by e.at desc, e.id desc limit 1) as last_comment "
           "from ticket t")


def _ticket(s: TenantSession, ticket_id: UUID) -> Any:
    r = one_or_none(s, f"{_TICKET} where t.id = :id", id=ticket_id)
    if r is None:
        raise StoreNotFound(f"ticket {ticket_id} not found")
    return r


def prefill(s: TenantSession, ticket_id: UUID) -> dict[str, Any]:
    """The three fields, filled in from the ticket (its cause, its parts note, its stop minutes, its last comment).

    ``answered`` is "fixed" once written, "skipped" once skipped, else None. Nothing is invented: a field the ticket does
    not hold comes back empty.
    """
    t = _ticket(s, ticket_id)
    mine = one_or_none(s, "select skipped, cause, fix_text, parts, minutes from fault_fix where ticket_id = :id", id=ticket_id)
    if mine is not None and not mine.skipped:
        return {"ticket_id": ticket_id, "answered": "fixed", "cause": mine.cause, "fix_text": mine.fix_text,
                "parts": list(mine.parts), "minutes": mine.minutes}
    return {"ticket_id": ticket_id, "answered": "skipped" if mine is not None else None, "cause": (t.cause or "")[:MAX_CAUSE],
            "fix_text": (t.last_comment or "").strip()[:MAX_FIX], "parts": split_parts(t.parts_note or ""),
            "minutes": t.stop_minutes}


def _row(s: TenantSession, ticket_id: UUID) -> dict[str, Any]:
    r = one_or_none(s, "select id, ticket_id, skipped, cause, fix_text, parts, minutes, fixed_by_name, fixed_at from fault_fix where ticket_id = :id",
                    id=ticket_id)
    d = dict(r._mapping)
    d["parts"] = list(d["parts"])
    return d


def _write(s: TenantSession, ticket_id: UUID, by: Person, *, skipped: bool, cause: str, fix_text: str, parts: list[str],
           minutes: Optional[int]) -> dict[str, Any]:
    t = _ticket(s, ticket_id)
    if t.status not in FIXED_STATES or t.close_reason != "fixed":
        raise StoreInvalidTransition("Only a ticket closed as fixed carries a fix.", details={"ticket_code": NOT_CLOSED})
    execute(s, "insert into fault_fix (id, tenant_id, plant_id, ticket_id, line_id, machine_id, model, fault_code, alarm_text, occurred_at, "
               "skipped, cause, fix_text, parts, minutes, fixed_by, fixed_by_name, fixed_at) "
               "values (:id, :tid, :p, :t, :l, :m, :model, :fc, :alarm, :occ, :sk, :c, :f, :parts, :mins, :by, :byn, now()) "
               "on conflict (ticket_id) do update set skipped = excluded.skipped, cause = excluded.cause, fix_text = excluded.fix_text, "
               "parts = excluded.parts, minutes = excluded.minutes, fixed_by = excluded.fixed_by, "
               "fixed_by_name = excluded.fixed_by_name, fixed_at = now()",
            id=uuid7(), tid=s.tenant_id, p=t.plant_id, t=ticket_id, l=t.line_id, m=t.machine_id, model=t.model, fc=t.fault_code,
            alarm=(t.alarm_text or None) and t.alarm_text[:200], occ=t.created_at, sk=skipped, c=cause, f=fix_text, parts=parts,
            mins=minutes, by=by[0], byn=by[1])
    return _row(s, ticket_id)


def record_fix(s: TenantSession, ticket_id: UUID, by: Person, *, cause: str, fix_text: str, parts: Sequence[str] = (),
               minutes: Optional[int] = None) -> dict[str, Any]:
    """Save the three fields of a closed-as-fixed ticket. At least the cause or what fixed it must be written."""
    cause, fix_text = (cause or "").strip(), (fix_text or "").strip()
    if len(cause) > MAX_CAUSE or len(fix_text) > MAX_FIX:
        raise _bad(TOO_LONG, f"The cause can be up to {MAX_CAUSE} characters and the fix up to {MAX_FIX}.")
    if not cause and not fix_text:
        raise _bad(EMPTY, "Write the cause or what fixed it, or skip this.")
    if minutes is not None and not 0 <= minutes <= 100000:
        raise _bad(MINUTES_INVALID, "Minutes to fix must be a whole number of 0 or more.")
    return _write(s, ticket_id, by, skipped=False, cause=cause, fix_text=fix_text, parts=clean_parts(parts), minutes=minutes)


def skip_fix(s: TenantSession, ticket_id: UUID, by: Person) -> dict[str, Any]:
    """Skip the question. It is kept, so skipping is counted; an answer already given is not wiped by a later skip."""
    cur = one_or_none(s, "select skipped from fault_fix where ticket_id = :id", id=ticket_id)
    if cur is not None and not cur.skipped:
        return _row(s, ticket_id)
    return _write(s, ticket_id, by, skipped=True, cause="", fix_text="", parts=[], minutes=None)


# ---- what the rules read ----------------------------------------------------------------------------------------------

def subject_for_ticket(s: TenantSession, ticket_id: UUID) -> dict[str, Any]:
    t = _ticket(s, ticket_id)
    return {"ticket_id": ticket_id, "machine_id": t.machine_id, "model": t.model, "fault_code": t.fault_code, "alarm_text": t.alarm_text}


def subject_for_machine(s: TenantSession, machine_id: UUID) -> dict[str, Any]:
    """A machine page has no fault of its own: use the fault of the machine's latest ticket that names one."""
    m = one_or_none(s, "select m.id, coalesce((select r.model from machine_record r where r.machine_id = m.id), m.model) as model from machine m where m.id = :id",
                    id=machine_id)
    if m is None:
        raise StoreNotFound(f"machine {machine_id} not found")
    t = one_or_none(s, "select t.id, t.fault_code, (select l.label from ticket_link l where l.ticket_id = t.id and l.target = 'alarm' "
                       "order by l.created_at, l.id limit 1) as alarm_text from ticket t where t.machine_id = :id and t.kind = 'work_order' "
                       "and (t.fault_code is not null or exists (select 1 from ticket_link l where l.ticket_id = t.id and l.target = 'alarm')) "
                       "order by t.created_at desc, t.id desc limit 1", id=machine_id)
    return {"ticket_id": t.id if t else None, "machine_id": machine_id, "model": m.model,
            "fault_code": t.fault_code if t else None, "alarm_text": t.alarm_text if t else None}


def candidates(s: TenantSession, *, fault_code: Optional[str], alarm_text: Optional[str]) -> list[dict[str, Any]]:
    """Written fixes that could match: the same code (letters and digits only) or any with alarm text. The newest 500."""
    return [dict(r._mapping) for r in rows(
        s, "select f.id, f.ticket_id, f.machine_id, f.model, f.fault_code, f.alarm_text, f.cause, f.fix_text, f.parts, f.minutes, "
           "f.fixed_by_name, f.fixed_at, t.number, t.title from fault_fix f join ticket t on t.id = f.ticket_id where not f.skipped and "
           "((cast(:code as text) is not null and upper(regexp_replace(f.fault_code, '[^A-Za-z0-9]', '', 'g')) = cast(:code as text)) "
           "or (:has_alarm and f.alarm_text is not null)) order by f.fixed_at desc, f.id limit :n",
        code=_norm_code(fault_code), has_alarm=bool((alarm_text or "").strip()), n=MAX_CANDIDATES)]


def _norm_code(code: Optional[str]) -> Optional[str]:
    out = "".join(c for c in (code or "").upper() if c.isalnum() and c.isascii())
    return out or None


def occurrences(s: TenantSession, *, line_id: Optional[UUID] = None, plant_id: Optional[UUID] = None, since: datetime) -> list[dict[str, Any]]:
    """Maintenance tickets of a line (or plant) that name a fault, with when each was fixed (None while it is not)."""
    return [dict(r._mapping) for r in rows(
        s, "select t.id, t.number, t.title, t.machine_id, t.line_id, t.fault_code, t.created_at as occurred_at, "
           "(select l.label from ticket_link l where l.ticket_id = t.id and l.target = 'alarm' order by l.created_at, l.id limit 1) as alarm_text, "
           "case when t.status in ('done', 'verified') and t.close_reason = 'fixed' then coalesce("
           "(select e.at from ticket_event e where e.ticket_id = t.id and e.kind = 'status' and e.text like '%→ Done' order by e.at desc limit 1), "
           "t.updated_at) end as fixed_at "
           "from ticket t where t.kind = 'work_order' and t.created_at >= :since and t.machine_id is not null "
           "and (cast(:line as uuid) is null or t.line_id = cast(:line as uuid)) and (cast(:plant as uuid) is null or t.plant_id = cast(:plant as uuid)) "
           "and (t.close_reason is null or t.close_reason = 'fixed') "
           "and (t.fault_code is not null or exists (select 1 from ticket_link l where l.ticket_id = t.id and l.target = 'alarm')) "
           "order by t.created_at, t.id limit :n", line=line_id, plant=plant_id, since=since, n=MAX_OCCURRENCES)]


def machine_names(s: TenantSession, machine_ids: Sequence[UUID]) -> dict[UUID, str]:
    if not machine_ids:
        return {}
    return {r.id: r.name for r in rows(s, "select id, name from machine where id = any(:ids)", ids=list(machine_ids))}


def stats(s: TenantSession, plant_id: UUID, *, days: int = 30, now: Optional[datetime] = None) -> dict[str, Any]:
    """Of the maintenance tickets closed as fixed in the last ``days``: how many carry a fix, were skipped, or were not asked."""
    since = (now or datetime.now(timezone.utc)) - timedelta(days=max(1, min(days, 365)))
    r = one_or_none(
        s, "select count(*) as closed, count(*) filter (where f.ticket_id is not null and not f.skipped) as written, "
           "count(*) filter (where f.skipped) as skipped from ticket t left join fault_fix f on f.ticket_id = t.id "
           "where t.plant_id = :p and t.kind = 'work_order' and t.status in ('done', 'verified') and t.close_reason = 'fixed' "
           "and t.updated_at >= :since", p=plant_id, since=since)
    closed, written, skipped = int(r.closed or 0), int(r.written or 0), int(r.skipped or 0)
    return {"days": days, "closed": closed, "written": written, "skipped": skipped, "not_asked": closed - written - skipped}
