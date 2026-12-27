"""Lasting or temporary (brief 359). One answer per saved repair; no row means "not said".

A temporary repair stays open until a person says what lasting fix replaced it, or that it is accepted as it is, with a
name and a reason. It is never turned into "lasting". Read-only toward plant systems.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

SOURCES = ("ticket", "incident")
ANSWERS = ("lasting", "temporary")
HOWS = ("replaced", "accepted")
MAX_ROWS = 500

_COLS = ("r.id, r.line_id, r.machine_id, r.source_kind, r.source_id, r.answer, r.what, r.machine_name, "
         "r.answered_name, r.answered_at, r.closed_how, r.closed_reason, r.closed_name, r.closed_at")


@dataclass(frozen=True)
class Repair:
    id: UUID
    line_id: Optional[UUID]
    machine_id: Optional[UUID]
    source_kind: str
    source_id: UUID
    answer: str
    what: str
    machine_name: Optional[str]
    answered_name: str
    answered_at: datetime
    closed_how: Optional[str]
    closed_reason: Optional[str]
    closed_name: Optional[str]
    closed_at: Optional[datetime]

    @property
    def open(self) -> bool:
        return self.answer == "temporary" and self.closed_at is None

    @property
    def href(self) -> str:
        return f"/{self.source_kind}s/{self.source_id}"


def _bad(field: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field})


def _map(r: Any) -> Repair:
    return Repair(**{k: getattr(r, k) for k in Repair.__dataclass_fields__})


_SOURCE = {
    "ticket": """select coalesce(t.line_id, m.line_id) as line_id, t.machine_id, m.name as machine,
                        coalesce(nullif(f.fix_text, ''), nullif(f.cause, ''), t.title) as what
                 from ticket t left join machine m on m.id = t.machine_id left join fault_fix f on f.ticket_id = t.id
                 where t.id = :i""",
    "incident": """select coalesce(i.line_id, m.line_id) as line_id, i.machine_id, m.name as machine,
                          coalesce(nullif(i.fix_text, ''), i.title) as what
                   from incident i left join machine m on m.id = i.machine_id where i.id = :i""",
}


def find(s: TenantSession, source_kind: str, source_id: UUID) -> Optional[Repair]:
    r = one_or_none(s, f"select {_COLS} from repair_answer r where r.source_kind = :k and r.source_id = :i",
                    k=source_kind, i=source_id)
    return _map(r) if r else None


def answer(s: TenantSession, source_kind: str, source_id: UUID, value: str, *, name: str) -> Repair:
    """One tap: lasting or temporary. Repeat-safe. A temporary answer stands until the repair is closed."""
    if source_kind not in SOURCES:
        raise _bad("source_kind", f"source_kind must be one of {list(SOURCES)}")
    if value not in ANSWERS:
        raise _bad("answer", f"answer must be one of {list(ANSWERS)}")
    src = one_or_none(s, _SOURCE[source_kind], i=source_id)      # RLS: another tenant's record is not there
    if src is None:
        raise StoreNotFound(f"{source_kind} {source_id} not found", details={"table": source_kind, "id": str(source_id)})
    cur = find(s, source_kind, source_id)
    if cur is not None and cur.answer == "temporary" and value != "temporary":
        raise StoreInvalidTransition("This is a temporary repair. Say what lasting fix replaced it, or accept it as it is.",
                                     details={"answer": cur.answer, "allowed": ["temporary"]})
    if cur is not None and cur.answer == value:
        return cur
    execute(s, """
        insert into repair_answer (id, tenant_id, line_id, machine_id, source_kind, source_id, answer, what,
          machine_name, answered_by, answered_name)
        values (:id, :t, :l, :m, :k, :s, :a, :w, :mn, :u, :n)
        on conflict (tenant_id, source_kind, source_id) do update set answer = excluded.answer,
          answered_by = excluded.answered_by, answered_name = excluded.answered_name, answered_at = now()""",
            id=uuid7(), t=s.tenant_id, l=src.line_id, m=src.machine_id, k=source_kind, s=source_id, a=value,
            w=" ".join((src.what or "Repair").split())[:400] or "Repair", mn=src.machine, u=s.user_id,
            n=(name or "").strip()[:120])
    got = find(s, source_kind, source_id)
    assert got is not None
    return got


def get(s: TenantSession, repair_id: UUID) -> Repair:
    r = one_or_none(s, f"select {_COLS} from repair_answer r where r.id = :i", i=repair_id)
    if r is None:
        raise StoreNotFound(f"repair {repair_id} not found", details={"table": "repair_answer", "id": str(repair_id)})
    return _map(r)


def close(s: TenantSession, repair_id: UUID, how: str, *, reason: str, name: str) -> Repair:
    """``replaced``: the reason says what lasting fix replaced it. ``accepted``: why it stays as it is."""
    if how not in HOWS:
        raise _bad("how", f"how must be one of {list(HOWS)}")
    reason, name = (reason or "").strip(), (name or "").strip()
    if not 1 <= len(reason) <= 500:
        raise _bad("reason", "Say what lasting fix replaced it, or why it is accepted (up to 500 characters).")
    if not 1 <= len(name) <= 120:
        raise _bad("name", "Add your name.")
    cur = get(s, repair_id)
    if not cur.open:
        raise StoreInvalidTransition("only an open temporary repair can be closed", details={"answer": cur.answer})
    n = execute(s, """update repair_answer set closed_how = :h, closed_reason = :r, closed_name = :n, closed_by = :u,
                      closed_at = now() where id = :i and closed_at is null""",
                i=repair_id, h=how, r=reason, n=name, u=s.user_id)
    if n != 1:
        raise StoreInvalidTransition("somebody else closed it meanwhile; reload", details={})
    return get(s, repair_id)


def open_temporary(s: TenantSession, *, line_id: Optional[UUID] = None,
                   machine_id: Optional[UUID] = None) -> list[Repair]:
    """Open temporary repairs of a line or a machine, oldest first."""
    if machine_id is not None:
        require_visible(s, "machine", machine_id)
        where, params = "r.machine_id = :x", {"x": machine_id}
    else:
        assert line_id is not None
        require_visible(s, "line", line_id)
        where, params = "r.line_id = :x", {"x": line_id}
    got = rows(s, f"""select {_COLS} from repair_answer r where {where} and r.answer = 'temporary'
                      and r.closed_at is null order by r.answered_at, r.id limit :n""", n=MAX_ROWS, **params)
    return [_map(r) for r in got]


def answers_for(s: TenantSession, refs: Sequence[tuple[str, UUID]]) -> dict[tuple[str, str], Repair]:
    """The answers for these records; a record with no entry is "not said"."""
    if not refs:
        return {}
    got = rows(s, f"select {_COLS} from repair_answer r where r.source_id = any(:ids)",
               ids=[UUID(str(i)) for _, i in refs])
    return {(r.source_kind, str(r.source_id)): _map(r) for r in got}


__all__ = ["ANSWERS", "HOWS", "Repair", "SOURCES", "answer", "answers_for", "close", "find", "get", "open_temporary"]
