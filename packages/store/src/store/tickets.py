"""Tickets (brief 195): one shared record per problem that everyone on the plant can open (migration 0074).

Work orders are tickets of kind ``work_order``. A ticket has a number per plant (#1042), a kind, a status, an OWNER
(accountable, always present) and any number of assignees (doing the work). Everyone in the tenant can read it unless
it is ``restricted``: then only its owner, its assignees and tenant admins can (a restrictive RLS policy, so a direct
query is hidden too; this module never filters by who is looking).

The rules here are the same ones the web demo runs (apps/web/features/tickets/logic.ts); both are unit-tested:
  * Waiting needs one reason (parts, vendor, approval); Done is closed as "fixed" unless another reason is given; a
    duplicate names the other ticket (not itself); Verified only follows Done; reopening clears the closed reason.
  * Giving a "new" ticket an assignee makes it "to do"; taking the last one off a "to do" ticket makes it "new".
  * A comment can be edited by its author (``edited_at``). It can be deleted by its author for 15 minutes; after that
    it is struck through (``struck_at``) and the text stays, so the record is honest.
  * Owner, assignees, commenters and @mentioned people follow on their own. A comment or a status change leaves an
    in-app notice for every other follower. Nothing is sent by email or Teams from here.

Read-only toward PLCs, MES and CMMS: nothing in this module writes to any of them.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .walkdowns import uuid7

KINDS = ("work_order", "quality_hold", "rework", "controls_check", "follow_up", "improvement")
STATUSES = ("new", "todo", "in_progress", "waiting", "done", "verified")
PRIORITIES = ("urgent", "high", "normal", "low")
WAIT_REASONS = ("parts", "vendor", "approval")
CLOSE_REASONS = ("fixed", "not_a_problem", "duplicate", "wont_fix")
LINK_KINDS = ("blocks", "caused_by", "duplicate_of", "related")
LINK_TARGETS = ("ticket", "stop", "alarm", "work_order", "plc_change")
CLOSED = ("done", "verified")
STATUS_LABEL = {"new": "New", "todo": "To do", "in_progress": "In progress", "waiting": "Waiting", "done": "Done",
                "verified": "Verified"}
COMMENT_DELETE_MINUTES = 15
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_COMMENT = 4000
MAX_TITLE = 200
MAX_LABELS = 12

# Stable codes the API maps (docs/error-codes.md).
OWNER_REQUIRED = "TICKET_OWNER_REQUIRED"
TITLE_REQUIRED = "TICKET_TITLE_REQUIRED"
WAIT_REASON_REQUIRED = "TICKET_WAIT_REASON_REQUIRED"
CLOSE_REASON_UNKNOWN = "TICKET_CLOSE_REASON_UNKNOWN"
DUPLICATE_TARGET_REQUIRED = "TICKET_DUPLICATE_TARGET_REQUIRED"
DUPLICATE_OF_SELF = "TICKET_DUPLICATE_OF_SELF"
VERIFY_NEEDS_DONE = "TICKET_VERIFY_NEEDS_DONE"
COMMENT_NOT_YOURS = "TICKET_COMMENT_NOT_YOURS"
COMMENT_STRUCK = "TICKET_COMMENT_STRUCK"
FILE_TOO_LARGE = "TICKET_FILE_TOO_LARGE"


def _bad(code: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"ticket_code": code, **details})


def _blocked(code: str, message: str, **details: Any) -> StoreInvalidTransition:
    return StoreInvalidTransition(message, details={"ticket_code": code, **details})


# ---- pure rules (no database) ---------------------------------------------------------------------------------------

def check_move(ticket_id: UUID | str, current: str, to: str, *, wait_reason: Optional[str] = None,
               current_wait_reason: Optional[str] = None, close_reason: Optional[str] = None,
               duplicate_of: Optional[UUID | str] = None) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Validate a status change; return the (wait_reason, close_reason, duplicate_of) the ticket will carry."""
    if to not in STATUSES:
        raise _bad("TICKET_STATUS_UNKNOWN", "That status does not exist.", status=to)
    if to == "waiting":
        reason = wait_reason or current_wait_reason
        if reason not in WAIT_REASONS:
            raise _bad(WAIT_REASON_REQUIRED, "Say what it is waiting for: parts, vendor or approval.")
        return reason, None, None
    if to == "done":
        reason = close_reason or "fixed"
        if reason not in CLOSE_REASONS:
            raise _bad(CLOSE_REASON_UNKNOWN, "Pick why it is closed: fixed, not a problem, duplicate or won't fix.")
        if reason == "duplicate":
            if not duplicate_of:
                raise _bad(DUPLICATE_TARGET_REQUIRED, "Pick the ticket this duplicates.")
            if str(duplicate_of) == str(ticket_id):
                raise _bad(DUPLICATE_OF_SELF, "A ticket cannot be a duplicate of itself.")
            return None, reason, str(duplicate_of)
        return None, reason, None
    if to == "verified":
        if current not in CLOSED:
            raise _blocked(VERIFY_NEEDS_DONE, "Only a done ticket can be verified.", status=current)
        return None, None, None          # the caller keeps the closed reason it already has
    return None, None, None


def status_after_assignment(current: str, assignee_count: int) -> str:
    """New <-> To do follows whether anyone is assigned; other statuses are left to the person."""
    if assignee_count and current == "new":
        return "todo"
    if not assignee_count and current == "todo":
        return "new"
    return current


def comment_removal(posted_at: datetime, now: datetime) -> str:
    """'delete' inside 15 minutes of posting, 'strike' after that."""
    return "delete" if now - posted_at <= timedelta(minutes=COMMENT_DELETE_MINUTES) else "strike"


def clean_labels(labels: Sequence[str]) -> list[str]:
    out: list[str] = []
    for raw in labels:
        label = raw.strip().lower()[:30]
        if label and label not in out:
            out.append(label)
    return out[:MAX_LABELS]


#: The starter labels every plant has (brief 222); the web suggests the same ones.
DEFAULT_LABELS = ("safety", "pm", "changeover", "recurring")


def new_labels(labels: Sequence[str], existing: Sequence[str]) -> list[str]:
    """The cleaned names in ``labels`` that are neither a starter label nor already in ``existing``."""
    have = {*DEFAULT_LABELS, *existing}
    return [x for x in clean_labels(labels) if x not in have]


def unknown_labels(s: TenantSession, labels: Sequence[str], *, plant_id: Optional[UUID] = None,
                   ticket_id: Optional[UUID] = None) -> list[str]:
    """Which of ``labels`` no ticket of the plant (given, or the ticket's) carries yet. Needs a plant or a ticket."""
    where = "t.plant_id = :id" if plant_id else "t.plant_id = (select plant_id from ticket where id = :id)"
    found = rows(s, f"select distinct unnest(t.labels) as label from ticket t where {where}", id=plant_id or ticket_id)
    return new_labels(labels, [r.label for r in found])


def mention_names(text: str, names: Sequence[str]) -> list[str]:
    """Names from ``names`` that appear as @Name in ``text``, in order. Longest first, and a matched span is used up,
    so "@Ann Lee" is Ann Lee and not also Ann."""
    work = text.lower()
    hits: list[tuple[int, str]] = []
    for name in sorted(set(names), key=len, reverse=True):
        needle = "@" + name.lower()
        i = work.find(needle)
        while i != -1:
            end = i + len(needle)
            if end == len(work) or not work[end].isalnum():
                hits.append((i, name))
                work = work[:i] + "\0" * len(needle) + work[end:]
            i = work.find(needle, i + 1)
    out: list[str] = []
    for _, name in sorted(hits):
        if name not in out:
            out.append(name)
    return out


# ---- reading --------------------------------------------------------------------------------------------------------

_COLS = """t.id, t.plant_id, t.number, t.title, t.description, t.kind, t.status, t.priority, t.owner_id, t.owner_name,
  t.team, t.labels, t.line_id, t.machine_id, t.due_on, t.restricted, t.wait_reason, t.close_reason, t.duplicate_of,
  t.source, t.fault_code, t.stop_minutes, t.cause, t.cause_source, t.parts_note, t.project_id, t.created_by,
  t.created_by_name, t.created_at, t.updated_at, t.team_id, t.routing,
  coalesce((select json_agg(json_build_object('user_id', a.user_id, 'name', a.user_name) order by a.user_name)
            from ticket_assignee a where a.ticket_id = t.id), '[]'::json) as assignees,
  (select count(*) from ticket_event e where e.ticket_id = t.id and e.kind = 'comment' and e.struck_at is null) as comment_count,
  (select count(*) from ticket_attachment x where x.ticket_id = t.id and x.hidden_at is null) as attachment_count"""


def _ticket(row: Any) -> dict[str, Any]:
    d = dict(row._mapping)
    d["assignees"] = d["assignees"] if isinstance(d["assignees"], list) else json.loads(d["assignees"])
    d["comment_count"] = int(d["comment_count"])
    d["attachment_count"] = int(d["attachment_count"])
    return d


def get(s: TenantSession, ticket_id: UUID) -> dict[str, Any]:
    """One ticket with its timeline, files, links and followers. A restricted ticket the caller may not read is not found."""
    r = one_or_none(s, f"select {_COLS} from ticket t where t.id = :id", id=ticket_id)
    if r is None:
        raise StoreNotFound(f"ticket {ticket_id} not found")
    out = _ticket(r)
    out["events"] = [dict(x._mapping) for x in rows(
        s, "select id, kind, text, body, by_user, by_name, at, edited_at, struck_at, attachment_ids from ticket_event "
           "where ticket_id = :id order by at, id", id=ticket_id)]
    out["attachments"] = [dict(x._mapping) for x in rows(
        s, "select id, event_id, name, mime, size_bytes, sample, created_by_name, created_at, "
           "(preview_key is not null) as has_preview from ticket_attachment where ticket_id = :id and hidden_at is null order by created_at, id",
        id=ticket_id)]
    out["links"] = [dict(x._mapping) for x in rows(
        s, "select id, kind, target, ref, label, href from ticket_link where ticket_id = :id order by created_at, id", id=ticket_id)]
    out["signoffs"] = [dict(x._mapping) for x in rows(
        s, "select so.id, so.team_id, tm.name as team_name, so.label, so.requested_at, so.requested_by as requested_by_id, so.requested_by_name, "
           "so.done_at, so.done_by as done_by_id, so.done_by_name from ticket_signoff so join team tm on tm.id = so.team_id "
           "where so.ticket_id = :id order by so.requested_at, so.id", id=ticket_id)]
    out["followers"] = [dict(x._mapping) for x in rows(
        s, "select user_id, user_name as name from ticket_follower where ticket_id = :id order by user_name", id=ticket_id)]
    return out


def counts(s: TenantSession, plant_id: UUID) -> dict[str, int]:
    r = one_or_none(s, "select count(*) filter (where status not in ('done','verified')) as open, "
                       "count(*) filter (where status in ('done','verified')) as closed from ticket where plant_id = :p", p=plant_id)
    return {"open": int(r.open or 0), "closed": int(r.closed or 0)}


def list_(s: TenantSession, plant_id: UUID, *, tab: Optional[str] = None, status: Optional[str] = None, kind: Optional[str] = None,
          owner_id: Optional[UUID] = None, assignee_id: Optional[UUID] = None, team: Optional[str] = None,
          label: Optional[str] = None, priority: Optional[str] = None, line_id: Optional[UUID] = None,
          machine_id: Optional[UUID] = None, overdue_on: Optional[date] = None, following: Optional[bool] = None,
          q: Optional[str] = None, cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[dict[str, Any]]:
    """Tickets of one plant, newest number first, ``limit`` at a time (keyset on the number). Never unbounded."""
    n = clamp_limit(limit)
    where = ["t.plant_id = :plant"]
    p: dict[str, Any] = {"plant": plant_id, "lim": n + 1}
    if tab == "open":
        where.append("t.status not in ('done','verified')")
    elif tab == "closed":
        where.append("t.status in ('done','verified')")
    elif tab is not None:
        raise _bad("TICKET_TAB_UNKNOWN", "tab is open or closed", tab=tab)
    for col, val, allowed in (("status", status, STATUSES), ("kind", kind, KINDS), ("priority", priority, PRIORITIES)):
        if val is not None:
            if val not in allowed:
                raise _bad(f"TICKET_{col.upper()}_UNKNOWN", f"unknown {col}", **{col: val})
            where.append(f"t.{col} = :{col}")
            p[col] = val
    for col, val in (("owner_id", owner_id), ("line_id", line_id), ("machine_id", machine_id), ("team", team)):
        if val is not None:
            where.append(f"t.{col} = :{col}")
            p[col] = val
    if assignee_id is not None:
        where.append("exists (select 1 from ticket_assignee a where a.ticket_id = t.id and a.user_id = :assignee)")
        p["assignee"] = assignee_id
    if label:
        where.append(":label = any(t.labels)")
        p["label"] = label.strip().lower()
    if overdue_on is not None:
        where.append("t.due_on < :today and t.status not in ('done','verified')")
        p["today"] = overdue_on
    if following:
        where.append("exists (select 1 from ticket_follower f where f.ticket_id = t.id and f.user_id = :me)")
        p["me"] = s.user_id
    if q and q.strip():
        raw = q.strip().lstrip("#")
        if raw.isdigit():
            where.append("t.number = :num")
            p["num"] = int(raw)
        else:
            where.append("(t.title ilike :like or t.description ilike :like or t.fault_code ilike :like)")
            p["like"] = "%" + q.strip().replace("%", r"\%").replace("_", r"\_") + "%"
    after = decode_cursor("tickets", cursor)
    if after:
        where.append("t.number < :after")
        p["after"] = int(after[0])
    found = rows(s, f"select {_COLS} from ticket t where {' and '.join(where)} order by t.number desc limit :lim", **p)
    items = [_ticket(r) for r in found[:n]]
    return Page(items=items, next_cursor=encode_cursor("tickets", [items[-1]["number"]]) if len(found) > n else None)


def notices(s: TenantSession, *, unread_only: bool = False, limit: Optional[int] = None) -> list[dict[str, Any]]:
    """My in-app notices, newest first."""
    n = clamp_limit(limit)
    sql = ("select n.id, n.ticket_id, t.number, t.title, n.text, n.created_at, n.read_at from ticket_notice n "
           "join ticket t on t.id = n.ticket_id where n.user_id = :me " + ("and n.read_at is null " if unread_only else "") +
           "order by n.created_at desc limit :n")
    return [dict(r._mapping) for r in rows(s, sql, me=s.user_id, n=n)]


def mark_notices_read(s: TenantSession, ticket_id: Optional[UUID] = None) -> int:
    return execute(s, "update ticket_notice set read_at = now() where user_id = :me and read_at is null and (cast(:t as uuid) is null or ticket_id = cast(:t as uuid))",
                   me=s.user_id, t=ticket_id)


# ---- writing --------------------------------------------------------------------------------------------------------

Person = tuple[UUID, str]


def _event(s: TenantSession, ticket_id: UUID, kind: str, text: str, by: Person, *, body: Optional[str] = None,
           attachment_ids: Sequence[UUID] = (), at: Optional[datetime] = None) -> UUID:
    eid = uuid7()
    execute(s, "insert into ticket_event (id, tenant_id, ticket_id, kind, text, body, by_user, by_name, at, attachment_ids) "
               "values (:id, :t, :tk, :k, :tx, :b, :u, :n, coalesce(cast(:at as timestamptz), now()), :a)",
            id=eid, t=s.tenant_id, tk=ticket_id, k=kind, tx=text[:300], b=body, u=by[0], n=by[1], at=at, a=list(attachment_ids))
    execute(s, "update ticket set updated_at = now() where id = :id", id=ticket_id)
    return eid


def _follow(s: TenantSession, ticket_id: UUID, people: Sequence[Person]) -> None:
    for uid, name in people:
        execute(s, "insert into ticket_follower (ticket_id, tenant_id, user_id, user_name) values (:tk, :t, :u, :n) "
                   "on conflict (ticket_id, user_id) do nothing", tk=ticket_id, t=s.tenant_id, u=uid, n=name)


def _notify(s: TenantSession, ticket_id: UUID, text: str, by: Person) -> int:
    """One in-app notice for every follower except the person who did it."""
    return execute(s, "insert into ticket_notice (id, tenant_id, ticket_id, user_id, text) "
                      "select gen_random_uuid(), :t, :tk, f.user_id, :tx from ticket_follower f "
                      "where f.ticket_id = :tk and f.user_id <> :by", t=s.tenant_id, tk=ticket_id, tx=text[:300], by=by[0])


def _set_assignees(s: TenantSession, ticket_id: UUID, assignees: Sequence[Person]) -> None:
    execute(s, "delete from ticket_assignee where ticket_id = :tk", tk=ticket_id)
    for uid, name in dict(((u, (u, n)) for u, n in assignees)).values():
        execute(s, "insert into ticket_assignee (ticket_id, tenant_id, user_id, user_name) values (:tk, :t, :u, :n)",
                tk=ticket_id, t=s.tenant_id, u=uid, n=name)


def create(s: TenantSession, plant_id: UUID, *, title: str, by: Person, owner: Optional[Person], description: str = "",
           kind: str = "work_order", priority: str = "normal", assignees: Sequence[Person] = (), team: str = "",
           labels: Sequence[str] = (), line_id: Optional[UUID] = None, machine_id: Optional[UUID] = None,
           due_on: Optional[date] = None, restricted: bool = False, source: Optional[Mapping[str, Any]] = None,
           fault_code: Optional[str] = None, stop_minutes: Optional[int] = None, cause: Optional[str] = None,
           cause_source: Optional[str] = None, source_label: Optional[str] = None) -> dict[str, Any]:
    """Make a ticket. A title and an owner are required: an owner is the person accountable, and is never empty."""
    title = (title or "").strip()
    if not title:
        raise _bad(TITLE_REQUIRED, "A ticket needs a title.")
    if len(title) > MAX_TITLE:
        raise _bad("TICKET_TITLE_TOO_LONG", f"A title can be up to {MAX_TITLE} characters.")
    if owner is None or not owner[1].strip():
        raise _bad(OWNER_REQUIRED, "A ticket needs an owner: the person accountable for it.")
    if kind not in KINDS:
        raise _bad("TICKET_KIND_UNKNOWN", "unknown kind", kind=kind)
    if priority not in PRIORITIES:
        raise _bad("TICKET_PRIORITY_UNKNOWN", "unknown priority", priority=priority)
    if one_or_none(s, "select 1 as x from plant where id = :p", p=plant_id) is None:
        raise StoreNotFound(f"plant {plant_id} not found")      # a plant of another tenant is invisible (RLS), so it is a 404, not a ticket
    _require_own(s, line_id, machine_id)
    number = one_or_none(s, "insert into ticket_counter (tenant_id, plant_id, last_number) values (:t, :p, 1001) "
                            "on conflict (tenant_id, plant_id) do update set last_number = ticket_counter.last_number + 1 "
                            "returning last_number", t=s.tenant_id, p=plant_id).last_number
    tid = uuid7()
    status = "todo" if assignees else "new"
    execute(s, "insert into ticket (id, tenant_id, plant_id, number, title, description, kind, status, priority, owner_id, owner_name, "
               "team, labels, line_id, machine_id, due_on, restricted, source, fault_code, stop_minutes, cause, cause_source, "
               "created_by, created_by_name) values (:id, :t, :p, :n, :title, :d, :k, :st, :pr, :o, :on, :team, :labels, :line, :m, "
               ":due, :r, cast(:src as jsonb), :fc, :sm, :c, :cs, :by, :byn)",
            id=tid, t=s.tenant_id, p=plant_id, n=number, title=title, d=description.strip()[:4000], k=kind, st=status, pr=priority,
            o=owner[0], on=owner[1], team=team.strip()[:80], labels=clean_labels(labels), line=line_id, m=machine_id, due=due_on,
            r=restricted, src=json.dumps(dict(source or {"kind": "manual"})), fc=fault_code, sm=stop_minutes, c=cause, cs=cause_source,
            by=by[0], byn=by[1])
    _set_assignees(s, tid, assignees)
    _follow(s, tid, [owner, by, *assignees])
    _event(s, tid, "created", f"Created from {source_label}" if source_label else "Created", by)
    return get(s, tid)


def _require_own(s: TenantSession, line_id: Optional[UUID], machine_id: Optional[UUID]) -> None:
    """A foreign key check skips row security, so another company's line or machine would be stored (brief 370)."""
    if line_id is not None:
        require_visible(s, "line", line_id)
    if machine_id is not None:
        require_visible(s, "machine", machine_id)


def _field_line(key: str, val: Any) -> str:
    """The timeline line for one changed field."""
    if key == "title":
        return "Title changed"
    if key == "description":
        return "Description edited"
    if key == "parts_note":
        return "Parts note updated"
    if key == "kind":
        return f"Kind set to {val}"
    if key == "priority":
        return f"Priority set to {val}"
    if key == "due_on":
        return f"Due date set to {val}" if val else "Due date cleared"
    if key == "team":
        return f"Team set to {val}" if val else "Team cleared"
    if key == "labels":
        return f"Labels: {', '.join(val)}" if val else "Labels cleared"
    if key == "restricted":
        return ("Marked Restricted: only the owner, assignees and admins can open it" if val
                else "No longer Restricted: everyone in the plant can open it")
    return "Moved to another line" if key == "line_id" else "Moved to another machine"


_FIELDS = {"title", "description", "kind", "priority", "due_on", "team", "labels", "restricted", "line_id", "machine_id", "parts_note"}


def update_fields(s: TenantSession, ticket_id: UUID, by: Person, **changes: Any) -> dict[str, Any]:
    """Change plain fields. Each changed field adds one line to the timeline (who and when)."""
    cur = get(s, ticket_id)
    _require_own(s, changes.get("line_id"), changes.get("machine_id"))
    sets: list[str] = []
    params: dict[str, Any] = {"id": ticket_id}
    lines: list[str] = []
    for key, val in changes.items():
        if key not in _FIELDS:
            raise _bad("TICKET_FIELD_UNKNOWN", f"{key} cannot be changed here", field=key)
        if key == "title":
            val = (val or "").strip()
            if not val:
                raise _bad(TITLE_REQUIRED, "A ticket needs a title.")
            if len(val) > MAX_TITLE:
                raise _bad("TICKET_TITLE_TOO_LONG", f"A title can be up to {MAX_TITLE} characters.")
        if key == "kind" and val not in KINDS:
            raise _bad("TICKET_KIND_UNKNOWN", "unknown kind", kind=val)
        if key == "priority" and val not in PRIORITIES:
            raise _bad("TICKET_PRIORITY_UNKNOWN", "unknown priority", priority=val)
        if key == "labels":
            val = clean_labels(val or [])
        if key == "team":
            val = (val or "").strip()[:80]
        if key == "parts_note":
            val = (val or "")[:1000]
        if key == "description":
            val = (val or "").strip()[:4000]
        if cur[key] == val:
            continue
        sets.append(f"{key} = :{key}")
        params[key] = val
        lines.append(_field_line(key, val))
    if sets:
        execute(s, f"update ticket set {', '.join(sets)}, updated_at = now() where id = :id", **params)
        for line in lines:
            _event(s, ticket_id, "field", line, by)
    return get(s, ticket_id)


def set_status(s: TenantSession, ticket_id: UUID, by: Person, to: str, *, wait_reason: Optional[str] = None,
               close_reason: Optional[str] = None, duplicate_of: Optional[UUID] = None) -> dict[str, Any]:
    cur = get(s, ticket_id)
    wr, cr, dup = check_move(ticket_id, cur["status"], to, wait_reason=wait_reason, current_wait_reason=cur["wait_reason"],
                             close_reason=close_reason, duplicate_of=duplicate_of)
    if to in CLOSED:   # brief 200: a hand-off can ask another team to sign off; the ticket cannot close until it is released
        from . import routing   # local import: routing builds on tickets, never the other way at import time
        pending = routing.open_signoffs(s, ticket_id)
        if pending:
            raise _blocked(routing.SIGNOFF_REQUIRED, "It cannot close until " + " and ".join(sorted({p["team_name"] for p in pending})) + " signs off: " + ", ".join(p["label"] for p in pending) + ".", signoffs=[str(p["id"]) for p in pending])
    if to == "verified":
        cr, dup = cur["close_reason"], cur["duplicate_of"]
    if dup is not None and one_or_none(s, "select 1 as x from ticket where id = :d and plant_id = :p", d=dup, p=cur["plant_id"]) is None:
        raise _bad("TICKET_DUPLICATE_NOT_FOUND", "The ticket it duplicates is not in this plant.")
    if to == cur["status"] and wr == cur["wait_reason"] and cr == cur["close_reason"]:
        return cur
    execute(s, "update ticket set status = :st, wait_reason = :wr, close_reason = :cr, duplicate_of = :dup, updated_at = now() where id = :id",
            st=to, wr=wr, cr=cr, dup=dup, id=ticket_id)
    note = f"Waiting for {wr}" if to == "waiting" else (f"Closed: {cr.replace('_', ' ')}" if to == "done" and cr else None)
    text = f"Status: {STATUS_LABEL[cur['status']]} → {STATUS_LABEL[to]}"
    _event(s, ticket_id, "status", text, by, body=note)
    if to in CLOSED and cur["status"] not in CLOSED:   # brief 217: closing a PM ticket restarts its usage plan
        from . import usage_meters
        usage_meters.ticket_closed(s, ticket_id, by, outcome=cr or "fixed", duplicate_of=dup)
    _follow(s, ticket_id, [by])
    _notify(s, ticket_id, text, by)
    return get(s, ticket_id)


def set_assignees(s: TenantSession, ticket_id: UUID, by: Person, assignees: Sequence[Person]) -> dict[str, Any]:
    cur = get(s, ticket_id)
    _set_assignees(s, ticket_id, assignees)
    after = status_after_assignment(cur["status"], len({u for u, _ in assignees}))
    text = ("Assigned to " + ", ".join(n for _, n in assignees)) if assignees else "Unassigned"
    if after != cur["status"]:
        execute(s, "update ticket set status = :st where id = :id", st=after, id=ticket_id)
        text += f" ({STATUS_LABEL[cur['status']]} → {STATUS_LABEL[after]})"
    _follow(s, ticket_id, assignees)
    _event(s, ticket_id, "assign", text, by)
    return get(s, ticket_id)


def set_owner(s: TenantSession, ticket_id: UUID, by: Person, owner: Optional[Person]) -> dict[str, Any]:
    if owner is None or not owner[1].strip():
        raise _bad(OWNER_REQUIRED, "A ticket needs an owner: the person accountable for it.")
    get(s, ticket_id)
    execute(s, "update ticket set owner_id = :o, owner_name = :n, updated_at = now() where id = :id", o=owner[0], n=owner[1], id=ticket_id)
    _follow(s, ticket_id, [owner])
    _event(s, ticket_id, "owner", f"Owner is now {owner[1]}", by)
    return get(s, ticket_id)


def add_comment(s: TenantSession, ticket_id: UUID, by: Person, text: str, *, attachment_ids: Sequence[UUID] = (),
                people: Sequence[Person] = ()) -> dict[str, Any]:
    """A comment. The commenter and anyone @mentioned (from ``people``) follow; every other follower gets a notice."""
    text = (text or "").strip()
    if not text and not attachment_ids:
        raise _bad("TICKET_COMMENT_EMPTY", "A comment cannot be empty.")
    if len(text) > MAX_COMMENT:
        raise _bad("TICKET_COMMENT_TOO_LONG", f"A comment can be up to {MAX_COMMENT} characters.")
    get(s, ticket_id)
    if attachment_ids:
        n = one_or_none(s, "select count(*) as n from ticket_attachment where ticket_id = :tk and id = any(:ids)",
                        tk=ticket_id, ids=list(attachment_ids)).n
        if n != len(set(attachment_ids)):
            raise StoreNotFound("That file is not on this ticket.")
    mentioned = set(mention_names(text, [n for _, n in people]))
    eid = _event(s, ticket_id, "comment", "Comment", by, body=text or None, attachment_ids=attachment_ids)
    if attachment_ids:
        execute(s, "update ticket_attachment set event_id = :e where ticket_id = :tk and id = any(:ids)", e=eid, tk=ticket_id, ids=list(attachment_ids))
    _follow(s, ticket_id, [by, *[p for p in people if p[1] in mentioned]])
    from . import ticket_views   # brief 237: local import, ticket_views builds on tickets
    ticket_views.record_mentions(s, ticket_id, eid, by, [u for u, n in people if n in mentioned])
    _notify(s, ticket_id, f"{by[1]} commented", by)
    return get(s, ticket_id)


def _own_comment(s: TenantSession, event_id: UUID) -> Any:
    r = one_or_none(s, "select id, ticket_id, kind, by_user, at, struck_at from ticket_event where id = :id", id=event_id)
    if r is None or r.kind != "comment":
        raise StoreNotFound(f"comment {event_id} not found")
    if r.by_user != s.user_id:
        raise _blocked(COMMENT_NOT_YOURS, "You can only change your own comments.")
    if r.struck_at is not None:
        raise _blocked(COMMENT_STRUCK, "That comment was removed; it stays in the record as it was.")
    return r


def edit_comment(s: TenantSession, event_id: UUID, text: str) -> dict[str, Any]:
    r = _own_comment(s, event_id)
    text = (text or "").strip()
    if not text:
        raise _bad("TICKET_COMMENT_EMPTY", "A comment cannot be empty.")
    if len(text) > MAX_COMMENT:
        raise _bad("TICKET_COMMENT_TOO_LONG", f"A comment can be up to {MAX_COMMENT} characters.")
    execute(s, "update ticket_event set body = :b, edited_at = now() where id = :id", b=text, id=event_id)
    return get(s, r.ticket_id)


def remove_comment(s: TenantSession, event_id: UUID, *, now: Optional[datetime] = None) -> dict[str, Any]:
    """Delete inside 15 minutes; after that strike it through (the text stays in the record)."""
    r = _own_comment(s, event_id)
    when = now or datetime.now(timezone.utc)
    if comment_removal(r.at, when) == "delete":
        execute(s, "update ticket_attachment set event_id = null where event_id = :id", id=event_id)
        execute(s, "delete from ticket_event where id = :id", id=event_id)
    else:
        execute(s, "update ticket_event set struck_at = :now where id = :id", now=when, id=event_id)
    return get(s, r.ticket_id)


def add_link(s: TenantSession, ticket_id: UUID, by: Person, *, kind: str, target: str, ref: str, label: str,
             href: Optional[str] = None) -> dict[str, Any]:
    if kind not in LINK_KINDS or target not in LINK_TARGETS:
        raise _bad("TICKET_LINK_UNKNOWN", "unknown link kind or target", kind=kind, target=target)
    if target == "ticket" and str(ref) == str(ticket_id):
        raise _bad("TICKET_LINK_SELF", "A ticket cannot link to itself.")
    get(s, ticket_id)
    execute(s, "insert into ticket_link (id, tenant_id, ticket_id, kind, target, ref, label, href) values (:id, :t, :tk, :k, :tg, :r, :l, :h) "
               "on conflict (ticket_id, kind, ref) do update set label = excluded.label, href = excluded.href",
            id=uuid7(), t=s.tenant_id, tk=ticket_id, k=kind, tg=target, r=str(ref)[:120], l=label[:200], h=href)
    _event(s, ticket_id, "link", f"{kind.replace('_', ' ').capitalize()} {label[:200]}", by)
    return get(s, ticket_id)


def remove_link(s: TenantSession, ticket_id: UUID, by: Person, link_id: UUID) -> dict[str, Any]:
    if execute(s, "delete from ticket_link where id = :id and ticket_id = :tk", id=link_id, tk=ticket_id):
        _event(s, ticket_id, "link", "Link removed", by)
    return get(s, ticket_id)


def add_attachment(s: TenantSession, ticket_id: UUID, by: Person, *, name: str, mime: str, size_bytes: int,
                   storage_key: str, preview_key: Optional[str] = None, sample: bool = False) -> dict[str, Any]:
    """Record a file. The bytes are already in object storage under ``storage_key`` (per tenant, never a public link)."""
    if size_bytes <= 0:
        raise _bad("TICKET_FILE_EMPTY", f"{name} is empty.")
    if size_bytes > MAX_FILE_BYTES:
        raise _bad(FILE_TOO_LARGE, f"{name} is over 25 MB. Send a smaller file.", limit=MAX_FILE_BYTES)
    if not storage_key.startswith(f"tickets/{s.tenant_id}/"):
        raise _bad("TICKET_FILE_KEY_INVALID", "The file must be stored under this tenant.")
    get(s, ticket_id)
    aid = uuid7()
    execute(s, "insert into ticket_attachment (id, tenant_id, ticket_id, name, mime, size_bytes, storage_key, preview_key, sample, created_by, created_by_name) "
               "values (:id, :t, :tk, :n, :m, :sz, :sk, :pk, :sa, :u, :un)",
            id=aid, t=s.tenant_id, tk=ticket_id, n=name[:200], m=mime[:120], sz=size_bytes, sk=storage_key, pk=preview_key, sa=sample, u=by[0], un=by[1])
    _event(s, ticket_id, "attachment", f"Attached {name[:200]}", by, attachment_ids=[aid])
    return get(s, ticket_id)


def set_following(s: TenantSession, ticket_id: UUID, me: Person, on: bool) -> dict[str, Any]:
    get(s, ticket_id)
    if on:
        _follow(s, ticket_id, [me])
    else:
        execute(s, "delete from ticket_follower where ticket_id = :tk and user_id = :u", tk=ticket_id, u=me[0])
    return get(s, ticket_id)


# ---- files on the server (brief 203) --------------------------------------------------------------------------------

def find_upload(s: TenantSession, ticket_id: UUID, upload_id: str) -> Optional[dict[str, Any]]:
    """The file a phone already sent under this upload id (a retry after a dropped connection finds it)."""
    r = one_or_none(s, "select id, name, mime, size_bytes, storage_key, preview_key from ticket_attachment "
                       "where ticket_id = :tk and upload_id = :u and hidden_at is null", tk=ticket_id, u=upload_id)
    return dict(r._mapping) if r else None


def record_upload(s: TenantSession, ticket_id: UUID, by: Person, *, name: str, mime: str, size_bytes: int, storage_key: str,
                  preview_key: Optional[str], upload_id: Optional[str]) -> UUID:
    """Like ``add_attachment`` but returns the new file's id and remembers the upload id."""
    t = add_attachment(s, ticket_id, by, name=name, mime=mime, size_bytes=size_bytes, storage_key=storage_key, preview_key=preview_key)
    aid = t["attachments"][-1]["id"]
    if upload_id:
        execute(s, "update ticket_attachment set upload_id = :u where id = :id", u=upload_id, id=aid)
    return aid


def attachment_file(s: TenantSession, attachment_id: UUID) -> dict[str, Any]:
    """A visible file's storage keys. Hidden files and files of tickets the caller may not open are not found."""
    r = one_or_none(s, "select id, ticket_id, name, mime, size_bytes, storage_key, preview_key, created_by from ticket_attachment "
                       "where id = :id and hidden_at is null", id=attachment_id)
    if r is None:
        raise StoreNotFound(f"file {attachment_id} not found")
    return dict(r._mapping)


def hide_attachment(s: TenantSession, attachment_id: UUID, by: Person, *, admin: bool = False) -> dict[str, Any]:
    """Delete = hide. The row and the bytes stay for audit; the file stops showing and stops downloading.
    Whoever added it or an admin may hide it."""
    f = attachment_file(s, attachment_id)
    if f["created_by"] != by[0] and not admin:
        raise _blocked("TICKET_FILE_NOT_YOURS", "Only whoever added a file, or an admin, can remove it.")
    execute(s, "update ticket_attachment set hidden_at = now(), hidden_by = :u, hidden_by_name = :n where id = :id", u=by[0], n=by[1][:120], id=attachment_id)
    _event(s, f["ticket_id"], "attachment", f"Removed {f['name'][:200]}", by)
    return get(s, f["ticket_id"])


SAMPLE_LABEL = "sample"
_SAMPLES = (
    ("Sample: capper torque fault keeps stopping the line", "work_order", "high", "Stops of 3 to 6 minutes, twice a shift."),
    ("Sample: label printer jams after changeover", "follow_up", "normal", "Operators clear it by hand. Check the roller wear."),
    ("Sample: hold pallet 14 until Quality releases it", "quality_hold", "urgent", "Short fill found at the checkweigher."),
    ("Sample: add a light curtain reset button at the case packer", "improvement", "low", "Asked for by the night crew."),
)


def load_samples(s: TenantSession, plant_id: UUID, by: Person) -> list[dict[str, Any]]:
    """A few synthetic tickets, labelled sample, so a new plant can look around. Run twice it adds nothing the second time."""
    if one_or_none(s, "select 1 as x from ticket where plant_id = :p and :l = any(labels) limit 1", p=plant_id, l=SAMPLE_LABEL):
        return []
    out = []
    for title, kind, priority, text in _SAMPLES:
        t = create(s, plant_id, title=title, by=by, owner=by, description=text, kind=kind, priority=priority, labels=[SAMPLE_LABEL],
                   source={"kind": "manual", "label": "Sample"})
        out.append(add_comment(s, t["id"], by, "Sample comment: this ticket is made up to show how a ticket looks.", people=[by]))
    return out
