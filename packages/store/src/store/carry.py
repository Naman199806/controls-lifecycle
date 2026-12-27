"""What a handover carries (brief 359): the line's open items, the repairs saved in the shift, the safety answer, the
picks for the first hour, and the signed copy of all of it.

The rules that count and order live in ``rules.carried`` (this package cannot import it). Read-only toward plant systems.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition
from .handover import is_safety_alarm
from .session import TenantSession

KINDS = ("report", "handover")                  # shift_report | shift_handover
MAX_PICKS = 3
MAX_ITEMS = 100                                 # per source; a line with more has a bigger problem than this list


@dataclass(frozen=True)
class OpenItem:
    ref: str                    # "<kind>:<id>", stable across handovers
    kind: str                   # incident | ticket | work_order | action | repair
    text: str
    machine_id: Optional[str]
    machine_name: Optional[str]
    href: str
    opened_at: datetime
    due_on: Optional[date]
    safety: bool
    stops_line: bool


@dataclass(frozen=True)
class SavedFix:
    source_kind: str            # ticket | incident
    source_id: str
    text: str
    machine_name: Optional[str]
    href: str
    saved_at: datetime


@dataclass(frozen=True)
class Carry:
    line_id: UUID
    safety_none: Optional[bool]
    safety_note: Optional[str]
    safety_name: Optional[str]
    picks: list[dict[str, str]]
    snapshot: Optional[dict[str, Any]]
    frozen_at: Optional[datetime]


def _item(kind: str, r: Any, text: str, href: str, *, due: Optional[date] = None, stops: bool = False) -> OpenItem:
    text = " ".join(text.split())[:300]
    return OpenItem(ref=f"{kind}:{r.id}", kind=kind, text=text, machine_id=str(r.machine_id) if r.machine_id else None,
                    machine_name=r.machine, href=href, opened_at=r.opened_at, due_on=due,
                    safety=is_safety_alarm(text), stops_line=stops)


def open_items(s: TenantSession, line_id: UUID, as_of: datetime) -> list[OpenItem]:
    """Everything still open on the line that was opened before ``as_of``, oldest first. Temporary repairs included."""
    require_visible(s, "line", line_id)
    p = dict(l=line_id, a=as_of, n=MAX_ITEMS)
    out: list[OpenItem] = []
    for r in rows(s, """select i.id, i.title, i.machine_id, m.name as machine, i.started_at as opened_at
                        from incident i left join machine m on m.id = i.machine_id
                        where (i.line_id = :l or m.line_id = :l) and i.status in ('open', 'monitoring') and i.started_at < :a
                        order by i.started_at limit :n""", **p):
        out.append(_item("incident", r, r.title, f"/incidents/{r.id}", stops=True))
    for r in rows(s, """select t.id, t.number, t.title, t.priority, t.due_on, t.machine_id, m.name as machine,
                               t.created_at as opened_at
                        from ticket t left join machine m on m.id = t.machine_id
                        where (t.line_id = :l or m.line_id = :l) and not t.restricted
                          and t.status not in ('done', 'verified') and t.created_at < :a
                        order by t.created_at limit :n""", **p):
        out.append(_item("ticket", r, f"#{r.number} {r.title}", f"/tickets/{r.id}", due=r.due_on,
                         stops=r.priority == "urgent"))
    for r in rows(s, """select w.id, w.external_id, w.description, w.machine_id, m.name as machine,
                               coalesce(w.opened_at, w.opened_on::timestamptz) as opened_at
                        from work_order w join machine m on m.id = w.machine_id
                        where m.line_id = :l and w.closed_at is null and coalesce(w.opened_at, w.opened_on::timestamptz) < :a
                        order by 6 limit :n""", **p):
        out.append(_item("work_order", r, f"Work order {r.external_id or ''}: {r.description or 'no description'}",
                         f"/work-orders?wo={r.id}"))
    for r in rows(s, """select a.id, a.title, a.due_on, a.incident_id, i.machine_id, m.name as machine,
                               a.created_at as opened_at
                        from incident_action a join incident i on i.id = a.incident_id
                        left join machine m on m.id = i.machine_id
                        where (i.line_id = :l or m.line_id = :l) and a.status = 'open' and a.deferred_reason is null
                          and a.created_at < :a order by a.created_at limit :n""", **p):
        out.append(_item("action", r, r.title, f"/incidents/{r.incident_id}", due=r.due_on))
    for r in rows(s, """select a.id, a.title, a.due_on, null::uuid as machine_id, null::text as machine,
                               a.created_at as opened_at
                        from meeting_action a
                        where a.line_id = :l and a.status = 'open' and a.incident_action_id is null and a.created_at < :a
                        order by a.created_at limit :n""", **p):
        out.append(_item("action", r, r.title, f"/lines/{line_id}/shift?view=day", due=r.due_on))
    for r in rows(s, """select r.source_id as id, r.source_kind, r.what, r.machine_id, r.machine_name as machine,
                               r.answered_at as opened_at
                        from repair_answer r where r.line_id = :l and r.answer = 'temporary' and r.closed_at is null
                          and r.answered_at < :a
                          and not exists (select 1 from ticket t where t.id = r.source_id and t.restricted)
                        order by r.answered_at limit :n""", **p):
        out.append(_item("repair", r, r.what, f"/{r.source_kind}s/{r.id}"))
    return sorted(out, key=lambda i: (i.opened_at, i.ref))


def saved_fixes(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[SavedFix]:
    """Repairs saved in [start, end): closed-as-fixed tickets with a written fix and resolved incidents."""
    require_visible(s, "line", line_id)
    p = dict(l=line_id, a=start, b=end, n=MAX_ITEMS)
    out = [SavedFix("ticket", str(r.id), " ".join((r.what or "Repair").split())[:300], r.machine, f"/tickets/{r.id}", r.at)
           for r in rows(s, """select t.id, coalesce(nullif(f.fix_text, ''), nullif(f.cause, ''), t.title) as what,
                                      m.name as machine, f.fixed_at as at
                               from fault_fix f join ticket t on t.id = f.ticket_id left join machine m on m.id = t.machine_id
                               where (t.line_id = :l or m.line_id = :l) and not t.restricted and not f.skipped
                                 and f.fixed_at >= :a and f.fixed_at < :b order by f.fixed_at limit :n""", **p)]
    out += [SavedFix("incident", str(r.id), " ".join(r.fix_text.split())[:300], r.machine, f"/incidents/{r.id}", r.at)
            for r in rows(s, """select i.id, i.fix_text, m.name as machine, i.resolved_at as at from incident i
                                left join machine m on m.id = i.machine_id
                                where (i.line_id = :l or m.line_id = :l) and i.fix_text is not null
                                  and i.resolved_at >= :a and i.resolved_at < :b order by i.resolved_at limit :n""", **p)]
    return sorted(out, key=lambda f: (f.saved_at, f.source_id))


# ---- what the handover itself keeps ---------------------------------------------------------------------------

def _json(v: Any, default: Any) -> Any:
    if v is None:
        return default
    return json.loads(v) if isinstance(v, str) else v


def get(s: TenantSession, kind: str, handover_id: UUID) -> Optional[Carry]:
    r = one_or_none(s, """select line_id, safety_none, safety_note, safety_name, picks, snapshot, frozen_at
                          from handover_carry where handover_kind = :k and handover_id = :i""", k=kind, i=handover_id)
    if r is None:
        return None
    return Carry(r.line_id, r.safety_none, r.safety_note, r.safety_name, _json(r.picks, []), _json(r.snapshot, None),
                 r.frozen_at)


def _ensure(s: TenantSession, kind: str, handover_id: UUID, line_id: UUID) -> Carry:
    if kind not in KINDS:
        raise StoreInvalidInput(f"kind must be one of {list(KINDS)}", details={"field": "kind"})
    execute(s, """insert into handover_carry (tenant_id, handover_kind, handover_id, line_id) values (:t, :k, :i, :l)
                  on conflict do nothing""", t=s.tenant_id, k=kind, i=handover_id, l=line_id)
    got = get(s, kind, handover_id)
    assert got is not None
    if got.frozen_at is not None:
        raise StoreInvalidTransition("this handover is signed: it can no longer be changed", details={"signed": True})
    return got


def set_safety(s: TenantSession, kind: str, handover_id: UUID, line_id: UUID, *, none: bool, note: Optional[str],
               name: str) -> None:
    """A person's answer: "none reported" (``none``), or what is reported (``note``). Never filled in by itself."""
    note = (note or "").strip() or None
    if none == bool(note):
        raise StoreInvalidInput("Choose “none reported”, or write what is reported.", details={"field": "safety"})
    if note and len(note) > 1000:
        raise StoreInvalidInput("The safety note is up to 1000 characters.", details={"field": "safety"})
    _ensure(s, kind, handover_id, line_id)
    execute(s, """update handover_carry set safety_none = :o, safety_note = :n, safety_name = :w, updated_at = now()
                  where handover_kind = :k and handover_id = :i""",
            o=none, n=note, w=(name or "").strip()[:120] or None, k=kind, i=handover_id)


def set_picks(s: TenantSession, kind: str, handover_id: UUID, line_id: UUID,
              picks: Sequence[Mapping[str, str]]) -> None:
    """The lead's (at most three) things for the first hour, each with who."""
    if len(picks) > MAX_PICKS:
        raise StoreInvalidInput("At most three things for the first hour.", details={"field": "picks", "limit": MAX_PICKS})
    clean = []
    for p in picks:
        ref, text, who = (str(p.get(k) or "").strip() for k in ("ref", "text", "who"))
        if not ref or not text or not who:
            raise StoreInvalidInput("Each thing for the first hour needs a name: who does it.", details={"field": "who"})
        if any(x["ref"] == ref for x in clean):
            raise StoreInvalidInput("That one is already picked.", details={"field": "picks"})
        clean.append({"ref": ref[:80], "text": text[:300], "who": who[:120]})
    _ensure(s, kind, handover_id, line_id)
    execute(s, """update handover_carry set picks = cast(:p as jsonb), updated_at = now()
                  where handover_kind = :k and handover_id = :i""", p=json.dumps(clean), k=kind, i=handover_id)


def freeze(s: TenantSession, kind: str, handover_id: UUID, line_id: UUID, snapshot: Mapping[str, Any]) -> None:
    """Keep the view the handover was signed with. After this nothing about it changes."""
    _ensure(s, kind, handover_id, line_id)
    execute(s, """update handover_carry set snapshot = cast(:s as jsonb), frozen_at = now(), updated_at = now()
                  where handover_kind = :k and handover_id = :i""",
            s=json.dumps(dict(snapshot), default=str), k=kind, i=handover_id)


__all__ = ["Carry", "KINDS", "MAX_PICKS", "OpenItem", "SavedFix", "freeze", "get", "open_items", "saved_fixes",
           "set_picks", "set_safety"]
