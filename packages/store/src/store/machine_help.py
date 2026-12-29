"""Fix it from the map (brief 344): the "I'm on it" record, and the reads its machine card joins. Tenant scoped (RLS).

Tickets, fault fixes, stop reasons, routing, SOPs, manuals and spare stock keep their own modules; this one only reads
across them. The one thing it writes is ``machine_on_it``: who is helping now, deleted when they let go. Nothing here
counts or lists claims by person. Nothing changes a stock count, and nothing writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional, Sequence
from uuid import UUID

from parser.core import normalize_catalog_number

from ._sql import execute, one_or_none, rows
from .errors import StoreNotFound
from .session import TenantSession

MAX_HISTORY_ROWS = 500
MAX_PARTS = 8


@dataclass(frozen=True)
class Machine:
    id: UUID
    name: str
    line_id: UUID
    plant_id: UUID


def machine(s: TenantSession, machine_id: UUID) -> Machine:
    """404 for a missing or other-tenant machine."""
    r = one_or_none(s, "select m.id, m.name, m.line_id, l.plant_id from machine m join line l on l.id = m.line_id "
                       "where m.id = :m", m=machine_id)
    if r is None:
        raise StoreNotFound(f"machine {machine_id} not found", details={"table": "machine", "id": str(machine_id)})
    return Machine(r.id, r.name, r.line_id, r.plant_id)


def lock(s: TenantSession, machine_id: UUID) -> None:
    """Two people tapping or closing at the same moment are served one after the other, until the transaction ends."""
    one_or_none(s, "select pg_advisory_xact_lock(hashtextextended(:k, 0))", k=f"machine_help:{machine_id}")


# ---- I'm on it -------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class OnIt:
    machine_id: UUID
    user_id: UUID
    user_name: str
    taken_at: datetime


_ON_IT = "select machine_id, user_id, user_name, taken_at from machine_on_it"


def _on_it(r: Any) -> OnIt:
    return OnIt(r.machine_id, r.user_id, r.user_name, r.taken_at)


def on_it(s: TenantSession, machine_id: UUID) -> Optional[OnIt]:
    r = one_or_none(s, f"{_ON_IT} where machine_id = :m", m=machine_id)
    return _on_it(r) if r else None


def on_it_for_line(s: TenantSession, line_id: UUID) -> list[OnIt]:
    return [_on_it(r) for r in rows(s, f"{_ON_IT} where line_id = :l order by taken_at", l=line_id)]


def take(s: TenantSession, m: Machine, user_id: UUID, user_name: str, at: datetime) -> OnIt:
    """Write the claim (replacing one that has let go; the caller checks that under ``lock``)."""
    execute(s, "insert into machine_on_it (machine_id, tenant_id, line_id, user_id, user_name, taken_at) "
               "values (:m, :t, :l, :u, :n, :at) on conflict (machine_id) do update set user_id = excluded.user_id, "
               "user_name = excluded.user_name, taken_at = excluded.taken_at",
            m=m.id, t=s.tenant_id, l=m.line_id, u=user_id, n=user_name[:120], at=at)
    return OnIt(m.id, user_id, user_name[:120], at)


def release(s: TenantSession, machine_id: UUID) -> None:
    execute(s, "delete from machine_on_it where machine_id = :m", m=machine_id)


def stops_since(s: TenantSession, machine_ids: Sequence[UUID], since: datetime) -> dict[UUID, list[tuple]]:
    """(start, end) of every stop not over before ``since``, per machine; end None while it is open."""
    out: dict[UUID, list[tuple]] = {}
    if machine_ids:
        for r in rows(s, "select machine_id, started_at, case when is_open then null else ended_at end as ended_at "
                         "from downtime_counted where machine_id = any(:ids) and (is_open or ended_at > :a) "
                         "order by started_at limit 5000", ids=list(machine_ids), a=since):
            out.setdefault(r.machine_id, []).append((r.started_at, r.ended_at))
    return out


def is_lead(s: TenantSession, plant_id: UUID, user_id: UUID) -> bool:
    """Leads a routing team of this plant."""
    return one_or_none(s, "select 1 as x from team where plant_id = :p and lead_id = :u limit 1",
                       p=plant_id, u=user_id) is not None


# ---- what is wrong, what was done before -----------------------------------------------------------------------

@dataclass(frozen=True)
class OpenStop:
    id: UUID
    started_at: datetime
    reason_code: Optional[str]
    reason_text: Optional[str]


def open_stop(s: TenantSession, machine_id: UUID) -> Optional[OpenStop]:
    r = one_or_none(s, "select id, started_at, reason_code, reason_text from downtime_event "
                       "where machine_id = :m and is_open order by started_at desc limit 1", m=machine_id)
    return OpenStop(r.id, r.started_at, r.reason_code, r.reason_text) if r else None


def stop_of(s: TenantSession, machine_id: UUID, stop_id: UUID) -> Optional[OpenStop]:
    """One stop of this machine, open or over."""
    r = one_or_none(s, "select id, started_at, reason_code, reason_text from downtime_event "
                       "where id = :i and machine_id = :m", i=stop_id, m=machine_id)
    return OpenStop(r.id, r.started_at, r.reason_code, r.reason_text) if r else None


@dataclass(frozen=True)
class GivenReason:
    stop_id: UUID
    started_at: datetime
    fault_code: Optional[str]
    reason_text: Optional[str]
    label: str
    note: Optional[str]


def past_reasons(s: TenantSession, machine_id: UUID, *, exclude: Optional[UUID] = None) -> list[GivenReason]:
    """The reason in force on each past stop of this machine that a person gave one for. A stop closed from the map
    also has a ticket with the fuller words, so it is left out here and counted once."""
    return [GivenReason(r.stop_id, r.started_at, r.reason_code, r.reason_text, r.reason_label, r.note) for r in rows(
        s, "select distinct on (d.started_at, d.id) d.id as stop_id, d.started_at, d.reason_code, d.reason_text, "
           "r.reason_label, r.note from stop_reason r join downtime_event d on d.id = r.stop_id "
           "where d.machine_id = :m and (cast(:x as uuid) is null or d.id <> :x) and not exists "
           "(select 1 from ticket t join fault_fix f on f.ticket_id = t.id where t.machine_id = :m and not f.skipped "
           "and t.source->>'kind' = 'stop' and t.source->>'id' = d.id::text) "
           "order by d.started_at desc, d.id, r.created_at desc limit :n",
        m=machine_id, x=exclude, n=MAX_HISTORY_ROWS)]


# ---- the ticket behind a close or an ask -----------------------------------------------------------------------

@dataclass(frozen=True)
class TicketRef:
    id: UUID
    number: int
    status: str
    close_reason: Optional[str]
    created_by_name: str


_TICKET = "select id, number, status, close_reason, created_by_name from ticket"


def _ticket(r: Any) -> Optional[TicketRef]:
    return TicketRef(r.id, r.number, r.status, r.close_reason, r.created_by_name) if r else None


def ticket_by_client(s: TenantSession, machine_id: UUID, client_id: str) -> Optional[TicketRef]:
    """The ticket a queued entry already made or closed: a retry after no signal stores once."""
    return _ticket(one_or_none(s, f"{_TICKET} where machine_id = :m and (source->>'client_id' = :c or exists "
                                  "(select 1 from ticket_link l where l.ticket_id = ticket.id and l.ref = :c)) limit 1",
                               m=machine_id, c=client_id))


def fix_of_stop(s: TenantSession, machine_id: UUID, stop_id: UUID) -> Optional[tuple[int, str]]:
    """(ticket number, who wrote it) when somebody already closed this stop with a fix."""
    r = one_or_none(s, "select t.number, f.fixed_by_name from ticket t join fault_fix f on f.ticket_id = t.id "
                       "where t.machine_id = :m and not f.skipped and t.source->>'kind' = 'stop' "
                       "and t.source->>'id' = :s order by f.fixed_at limit 1", m=machine_id, s=str(stop_id))
    return (r.number, r.fixed_by_name) if r else None


def open_ticket(s: TenantSession, machine_id: UUID, *, stop_id: Optional[UUID], fault_code: Optional[str],
                kinds: Sequence[str]) -> Optional[TicketRef]:
    """A ticket still open for this stop, or for the same fault code on this machine: closed rather than doubled."""
    return _ticket(one_or_none(s, f"{_TICKET} where machine_id = :m and kind = any(:k) and status not in ('done', 'verified') "
                                  "and ((source->>'kind' = 'stop' and source->>'id' = :s) "
                                  "or (cast(:c as text) is not null and lower(fault_code) = lower(:c))) "
                                  "order by (source->>'id' = :s) desc nulls last, created_at desc limit 1",
                               m=machine_id, k=list(kinds), s=str(stop_id) if stop_id else None, c=fault_code))


# ---- approved sources, the manual, the storeroom ---------------------------------------------------------------

@dataclass(frozen=True)
class ApprovedSop:
    id: UUID
    title: str
    step: str
    approved_at: Optional[datetime]


def approved_sop(s: TenantSession, machine_id: UUID, line_id: UUID, fault_code: str) -> Optional[ApprovedSop]:
    r = one_or_none(s, "select id, title, content->'steps'->0->>'text' as step, approved_at from sop "
                       "where status = 'approved' and lower(fault_code) = lower(:c) "
                       "and (machine_id = :m or (machine_id is null and line_id = :l)) "
                       "order by (machine_id = :m) desc nulls last, approved_at desc limit 1",
                    c=fault_code, m=machine_id, l=line_id)
    return ApprovedSop(r.id, r.title, r.step, r.approved_at) if r and r.step else None


def listed_fix(s: TenantSession, machine_id: UUID, fault_code: str) -> Optional[tuple[str, Optional[str]]]:
    """(usual fix, its source) from the machine record's own fault list."""
    r = one_or_none(s, "select usual_fix, source from machine_record_fault_code where machine_id = :m "
                       "and lower(code) = lower(:c) and usual_fix is not null", m=machine_id, c=fault_code)
    return (r.usual_fix, r.source) if r else None


@dataclass(frozen=True)
class Stock:
    part: str                          # as written on the fix
    catalog_number: str
    description: Optional[str]
    on_hand: Optional[int]             # None: the plant's storeroom has no row for it
    bin: Optional[str]
    counted_at: Optional[datetime]


def stock_of(s: TenantSession, plant_id: UUID, parts: Sequence[str]) -> list[Stock]:
    """Each written part against the storeroom list: the whole text, or a word of it that is a listed number
    ("2x 22-FAN1"). Read only."""
    out = []
    for part in list(dict.fromkeys(p for p in parts if p.strip()))[:MAX_PARTS]:
        words = [part.strip(), *part.split()]
        keys = list(dict.fromkeys(normalize_catalog_number(w)[0] for w in words if any(c.isdigit() for c in w)))
        r = one_or_none(s, "select raw_catalog_number, description, on_hand, bin, updated_at from spare_stock "
                           "where plant_id = :p and (catalog_number = any(:k) or lower(raw_catalog_number) = lower(:w)) "
                           "order by on_hand desc limit 1", p=plant_id, k=keys, w=part.strip())
        out.append(Stock(part, r.raw_catalog_number, r.description, r.on_hand, r.bin, r.updated_at) if r
                   else Stock(part, part, None, None, None, None))
    return out


__all__ = ["ApprovedSop", "GivenReason", "Machine", "OnIt", "OpenStop", "Stock", "TicketRef", "approved_sop",
           "fix_of_stop", "is_lead", "listed_fix", "lock", "machine", "on_it", "on_it_for_line", "open_stop",
           "open_ticket", "past_reasons", "release", "stock_of", "stop_of", "stops_since", "take", "ticket_by_client"]
