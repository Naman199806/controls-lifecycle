"""The weekly line review (brief 212): the rows behind one line's week, and the frozen snapshots.

Read-only toward plant systems. ``read_inputs`` only SELECTs; ``save_snapshot`` writes our own table. The maths is
``rules.weekly_review`` (this package cannot import it, so the services call ``rules.weekly_review.from_store`` with
what ``read_inputs`` returns).

Reason coverage (brief 211) and the trust badges (brief 214) are built by other briefs. Until they are on main the review
shows them as "coming soon" through the small ``QualitySources`` interface below: ``NOT_YET`` is the default; the
integration swaps in functions over 211's and 214's exported readers, nothing else changes.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Mapping, Optional, Protocol, Sequence
from uuid import UUID

from . import downtime, kpis
from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreError, StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .not_read import line_not_read
from .session import TenantSession
from .walkdowns import uuid7

HISTORY_DAYS = 29           # the four weeks before the review week (plus a day for clock changes)
FIX_LOOKBACK_DAYS = 45      # a fix is counted for 14 days after it is done; older ones cannot move this week's numbers
MAX_FIXES = 200
MAX_BOOK = 50
MAX_PROJECTS = 100
MAX_LINES = 500
MAX_SNAPSHOTS = 104
DONE_ARROW = "% → Done"
VERIFIED_ARROW = "% → Verified"


class QualitySources(Protocol):
    """What briefs 211 and 214 provide. Each returns None while it is not available ("coming soon")."""

    def reason_coverage(self, s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> Optional[float]: ...
    def trust_badges(self, s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> Optional[list[dict[str, Any]]]: ...


class _NotYet:
    def reason_coverage(self, s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> Optional[float]:
        return None

    def trust_badges(self, s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> Optional[list[dict[str, Any]]]:
        return None


NOT_YET: QualitySources = _NotYet()


@dataclass(frozen=True)
class LineRef:
    id: UUID
    plant_id: UUID
    name: str
    tz: str
    sample: bool


def line_ref(s: TenantSession, line_id: UUID) -> LineRef:
    require_visible(s, "line", line_id)
    r = one_or_none(s, "select l.id, l.plant_id, l.name, coalesce(c.tz, 'UTC') as tz, "
                       "coalesce((select bool_or(ls.sample) from line_setup ls where ls.line_id = l.id), false) as sample "
                       "from line l left join line_shift_calendar c on c.line_id = l.id where l.id = :l", l=line_id)
    return LineRef(r.id, r.plant_id, r.name, r.tz, bool(r.sample))


def lines_with_tz(s: TenantSession) -> list[LineRef]:
    """Every line the session can see (RLS), with its plant time zone. Bounded."""
    return [LineRef(r.id, r.plant_id, r.name, r.tz, bool(r.sample))
            for r in rows(s, "select l.id, l.plant_id, l.name, coalesce(c.tz, 'UTC') as tz, "
                             "coalesce((select bool_or(ls.sample) from line_setup ls where ls.line_id = l.id), false) as sample "
                             "from line l left join line_shift_calendar c on c.line_id = l.id order by l.name, l.id limit :n", n=MAX_LINES)]


def _fixes(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[dict[str, Any]]:
    got = rows(s, "select t.id, t.number, t.title, t.machine_id, t.fault_code, "
                  "coalesce(max(e.at) filter (where e.text like :done), max(e.at) filter (where e.text like :ver)) as done_at "
                  "from ticket t join ticket_event e on e.ticket_id = t.id and e.kind = 'status' "
                  "where t.line_id = :l and t.status = 'verified' and t.restricted = false and t.machine_id is not null "
                  "and coalesce(btrim(t.fault_code), '') <> '' group by t.id "
                  "having coalesce(max(e.at) filter (where e.text like :done), max(e.at) filter (where e.text like :ver)) < :b "
                  "and coalesce(max(e.at) filter (where e.text like :done), max(e.at) filter (where e.text like :ver)) >= :a "
                  "order by 6, t.number limit :n", l=line_id, done=DONE_ARROW, ver=VERIFIED_ARROW,
               a=start - timedelta(days=FIX_LOOKBACK_DAYS), b=end, n=MAX_FIXES)
    return [{"ticket_id": str(r.id), "number": r.number, "title": r.title, "machine_id": str(r.machine_id),
             "fault": r.fault_code.strip(), "done_at": r.done_at} for r in got]


def _teams(s: TenantSession, line_id: UUID, start: datetime, end: datetime, due_before: date) -> list[dict[str, Any]]:
    """Per team: opened and closed in the week, and open tickets past their due date. Restricted tickets are left out."""
    got = rows(s, "select coalesce(nullif(btrim(tm.name), ''), nullif(btrim(t.team), ''), '') as team, "
                  "count(*) filter (where t.created_at >= :a and t.created_at < :b) as opened, "
                  "count(*) filter (where exists (select 1 from ticket_event e where e.ticket_id = t.id and e.kind = 'status' "
                  "  and (e.text like :done or e.text like :ver) and e.at >= :a and e.at < :b)) as closed, "
                  "count(*) filter (where t.status not in ('done', 'verified') and t.due_on is not null and t.due_on < :due "
                  "  and t.created_at < :b) as overdue "
                  "from ticket t left join team tm on tm.id = t.team_id "
                  "where t.line_id = :l and t.restricted = false group by 1 "
                  "order by 1 limit 100", l=line_id, a=start, b=end, due=due_before, done=DONE_ARROW, ver=VERIFIED_ARROW)
    return [{"team": r.team, "opened": r.opened, "closed": r.closed, "overdue": r.overdue}
            for r in got if r.opened or r.closed or r.overdue]


def _projects(s: TenantSession, line_id: UUID) -> list[dict[str, Any]]:
    return [{"id": str(r.id), "title": r.title, "status": r.status, "due_date": r.due_date, "owner": r.owner_name,
             "last_update": r.last_update}
            for r in rows(s, "select p.id, p.title, p.status, p.due_date, p.owner_name, "
                             "(select max(u.created_at)::date from project_update u where u.project_id = p.id) as last_update "
                             "from project p where p.line_id = :l and p.status in ('planned', 'in_progress') "
                             "order by p.due_date nulls last, p.id limit :n", l=line_id, n=MAX_PROJECTS)]


def _book(s: TenantSession, line_id: UUID, start: datetime, end: datetime) -> list[dict[str, Any]]:
    return [{"id": str(r.id), "ref": r.ref, "title": r.title, "published_at": r.published_at.isoformat(), "kind": r.kind}
            # the line's pages first, then the week's changes on them: joining every change to its page under RLS
            # read the whole book (brief 274 load test: 370 ms on one line)
            for r in rows(s, "with pg as (select id from book_page where line_id = :l), "
                             "sec as (select bs.id from book_section bs where bs.page_id in (select id from pg)) "
                             "select c.id, c.ref, c.title, c.published_at, c.kind from book_change c "
                             "where c.status = 'published' and c.published_at >= :a and c.published_at < :b "
                             "and (c.page_id in (select id from pg) or (c.page_id is null and c.section_id in (select id from sec))) "
                             "order by c.published_at, c.id limit :n", l=line_id, a=start, b=end, n=MAX_BOOK)]


def _stops_that_count(events: Sequence[Any], fixes: Sequence[dict[str, Any]], history: datetime) -> list[Any]:
    """Stops older than the four weeks before the review week are only ever used to credit a fix: keep the ones of a
    fix's own machine and fault. Every other figure looks no further back than ``history``, so the report is the same."""
    wanted = {(f["machine_id"], f["fault"].strip().lower()) for f in fixes}
    return [e for e in events
            if e.ended_at > history
            or any((str(e.machine_id), (text or "").strip().lower()) in wanted for text in (e.reason_code, e.reason_text))]


def read_inputs(s: TenantSession, line: LineRef, *, start: datetime, end: datetime, due_before: date,
                quality: QualitySources = NOT_YET) -> dict[str, Any]:
    """Everything one line's review of the week [start, end) needs, as plain rows (see rules.weekly_review.from_store)."""
    fixes = _fixes(s, line.id, start, end)
    # production rows count only for the week and the four before it; stops also go back before each fix
    history = start - timedelta(days=HISTORY_DAYS)
    first = history
    if fixes:
        first = min(first, min(f["done_at"] for f in fixes) - timedelta(days=16))
    return {
        "line_id": str(line.id), "line_name": line.name, "tz": line.tz, "sample": line.sample,
        "runs": kpis.period_rows(s, line.id, history, end), "events": _stops_that_count(kpis.events_for_line(s, line.id, first, end), fixes, history),
        "fixes": fixes, "teams": _teams(s, line.id, start, end, due_before), "projects": _projects(s, line.id),
        "book": _book(s, line.id, start, end), "not_read": line_not_read(s, line.id, start, end),
        "coverage": quality.reason_coverage(s, line.id, start, end), "badges": quality.trust_badges(s, line.id, start, end),
        "downtime": downtime.line_records(s, line.id, start, end),
    }


# ---- snapshots --------------------------------------------------------------------------------------------

def _row(r: Any) -> dict[str, Any]:
    rep = r.report if isinstance(r.report, dict) else json.loads(r.report)
    return {"id": str(r.id), "line_id": str(r.line_id), "week_start": r.week_start, "tz": r.tz, "frozen_at": r.frozen_at,
            "sample": bool(r.sample), "report": rep}


def get_snapshot(s: TenantSession, line_id: UUID, week_start: date) -> Optional[dict[str, Any]]:
    r = one_or_none(s, "select id, line_id, week_start, tz, frozen_at, sample, report from weekly_review_snapshot "
                       "where line_id = :l and week_start = :w", l=line_id, w=week_start)
    return None if r is None else _row(r)


def has_snapshot(s: TenantSession, line_id: UUID, week_start: date) -> bool:
    return one_or_none(s, "select 1 as x from weekly_review_snapshot where line_id = :l and week_start = :w",
                       l=line_id, w=week_start) is not None


def save_snapshot(s: TenantSession, line_id: UUID, *, week_start: date, tz: str, window_from: datetime, window_to: datetime,
                  report: dict[str, Any], sample: bool) -> bool:
    """Freeze one week. False when that week already has a snapshot: a snapshot is never overwritten."""
    require_visible(s, "line", line_id)
    r = one_or_none(s, "insert into weekly_review_snapshot (tenant_id, line_id, week_start, tz, window_from, window_to, report, sample) "
                       "values (:t, :l, :w, :tz, :a, :b, cast(:r as jsonb), :sm) on conflict (line_id, week_start) do nothing "
                       "returning id", t=s.tenant_id, l=line_id, w=week_start, tz=tz, a=window_from, b=window_to,
                    r=json.dumps(report, default=str), sm=sample)
    return r is not None


def list_snapshots(s: TenantSession, line_id: UUID, limit: int = 26) -> list[dict[str, Any]]:
    require_visible(s, "line", line_id)
    return [{"week_start": r.week_start, "frozen_at": r.frozen_at, "sample": bool(r.sample)}
            for r in rows(s, "select week_start, frozen_at, sample from weekly_review_snapshot where line_id = :l "
                             "order by week_start desc limit :n", l=line_id, n=max(1, min(int(limit), MAX_SNAPSHOTS)))]


def plant_for_line(s: TenantSession, line_id: UUID) -> UUID:
    require_visible(s, "line", line_id)
    return one_or_none(s, "select plant_id from line where id = :l", l=line_id).plant_id


# ---- the meeting (brief 241) ----------------------------------------------------------------------------------
# Facts for the agenda and the persistence of the meeting. ``rules.review_meeting`` decides what is on the agenda (this
# package cannot import it, so the services pass what these readers return). Restricted tickets are left out.

SCOPE_KINDS = ("line", "department", "plant")
MAX_ITEMS = 30
MAX_ACTIONS = 100
MAX_ATTENDEES = 60
MAX_FACT_ROWS = 100
MAX_NOTES = 4000
DEPARTMENTS = ("process_engineering", "continuous_improvement", "npi", "plant_leadership", "quality", "controls", "maintenance")


@dataclass(frozen=True)
class Scope:
    kind: str
    ref: str                   # line id, department key or plant id
    name: str
    plant_id: UUID
    line_ids: tuple[UUID, ...] = ()


def _bad(field_name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name, **details})


def scope_of(s: TenantSession, kind: str, ref: str, *, plant_id: Optional[UUID] = None) -> Scope:
    """Resolve what a review covers. A line or a plant that is not visible is a 404 (RLS); a department needs its plant."""
    if kind in ("line", "plant"):
        try:
            UUID(ref)
        except ValueError:
            raise _bad("scope_ref", f"A {kind} review needs the {kind}'s id.", scope_ref=ref)
    if kind == "line":
        r = one_or_none(s, "select id, plant_id, name from line where id = :i", i=UUID(ref))
        if r is None:
            raise StoreNotFound(f"line {ref} not found")
        return Scope("line", str(r.id), r.name, r.plant_id, (r.id,))
    if kind == "plant":
        r = one_or_none(s, "select id, name from plant where id = :i", i=UUID(ref))
        if r is None:
            raise StoreNotFound(f"plant {ref} not found")
        ids = tuple(x.id for x in rows(s, "select id from line where plant_id = :p order by name, id limit :n", p=r.id, n=MAX_LINES))
        return Scope("plant", str(r.id), r.name, r.id, ids)
    if kind == "department":
        if plant_id is None:
            raise _bad("plant_id", "A department review needs its plant.")
        if not ref or ref not in DEPARTMENTS:
            raise _bad("department", f"department must be one of {list(DEPARTMENTS)}", department=ref)
        p = one_or_none(s, "select id from plant where id = :i", i=plant_id)
        if p is None:
            raise StoreNotFound(f"plant {plant_id} not found")
        return Scope("department", ref, ref.replace("_", " ").capitalize(), plant_id)
    raise _bad("scope", f"scope must be one of {list(SCOPE_KINDS)}", scope=kind)


def _scope_tickets(scope: Scope) -> tuple[str, dict[str, Any]]:
    """SQL condition (on ticket ``t``) and parameters for the tickets a scope covers."""
    if scope.kind == "line":
        return "t.line_id = :sl", {"sl": UUID(scope.ref)}
    if scope.kind == "plant":
        return "t.plant_id = :sp", {"sp": UUID(scope.ref)}
    return ("t.plant_id = :sp and exists (select 1 from department_work w where w.ticket_id = t.id and w.department_key = :dk)",
            {"sp": scope.plant_id, "dk": scope.ref})


def overdue_tickets(s: TenantSession, scope: Scope, today: date, *, limit: int = MAX_FACT_ROWS) -> list[dict[str, Any]]:
    cond, p = _scope_tickets(scope)
    return [{"id": str(r.id), "number": f"#{r.number}" if isinstance(r.number, int) else str(r.number), "title": r.title,
             "owner": r.owner_name, "due_on": r.due_on}
            for r in rows(s, f"select t.id, t.number, t.title, t.owner_name, t.due_on from ticket t where {cond} "
                             "and t.restricted = false and t.status not in ('done', 'verified') and t.due_on is not null "
                             "and t.due_on < :today order by t.due_on, t.number limit :n", today=today, n=limit, **p)]


def scope_projects(s: TenantSession, scope: Scope, *, limit: int = MAX_PROJECTS) -> list[dict[str, Any]]:
    """Planned and running projects of the scope; the caller judges their health (brief 238)."""
    if scope.kind == "line":
        cond, p = "p.line_id = :sl", {"sl": UUID(scope.ref)}
    elif scope.kind == "plant":
        cond, p = "p.line_id in (select id from line where plant_id = :sp)", {"sp": UUID(scope.ref)}
    else:
        cond, p = ("exists (select 1 from department_work w where w.project_id = p.id and w.department_key = :dk "
                   "and w.plant_id = :sp)", {"dk": scope.ref, "sp": scope.plant_id})
    return [{"id": r.id, "title": r.title, "owner": r.owner_name, "due_date": r.due_date}
            for r in rows(s, f"select p.id, p.title, p.owner_name, p.due_date from project p where {cond} "
                             "and p.status in ('planned', 'in_progress') order by p.due_date nulls last, p.id limit :n", n=limit, **p)]


def book_waiting(s: TenantSession, scope: Scope, *, limit: int = MAX_BOOK) -> list[dict[str, Any]]:
    """Line book changes submitted and not yet decided, for the pages of the scope's lines (plant: also plant pages)."""
    if scope.kind == "department":
        return []
    if scope.kind == "line":
        cond, p = "pg.line_id = :sl", {"sl": UUID(scope.ref)}
    else:
        cond, p = "pg.plant_id = :sp", {"sp": UUID(scope.ref)}
    return [{"id": str(r.id), "ref": r.ref, "title": r.title, "status": r.status, "submitted_on": r.submitted_on}
            for r in rows(s, "select c.id, c.ref, c.title, c.status, c.created_at::date as submitted_on from book_change c "
                             "left join book_section sec on sec.id = c.section_id "
                             f"join book_page pg on pg.id = coalesce(c.page_id, sec.page_id) where {cond} and c.status = 'in_review' "
                             "order by c.created_at, c.id limit :n", n=limit, **p)]


def plant_goal_targets(s: TenantSession, plant_id: UUID) -> dict[str, float]:
    """Accepted plant goals by KPI key: the target each KPI is held to. The newest goal per KPI wins."""
    return {r.kpi_key: float(r.target)
            for r in rows(s, "select distinct on (kpi_key) kpi_key, target from goal where owner_kind = 'plant' and owner_id = :p "
                             "and kpi_key is not null and agreement = 'accepted' order by kpi_key, updated_at desc", p=plant_id)}


def open_actions(s: TenantSession, scope: Scope, before: date, *, limit: int = MAX_ACTIONS) -> list[dict[str, Any]]:
    """Actions raised in earlier meetings of this scope that nobody closed (open, or kept as late), with their ticket's status."""
    return [{"id": str(r.id), "text": r.text, "owner_name": r.owner_name, "due_on": r.due_on, "outcome": r.outcome,
             "outcome_reason": r.outcome_reason, "kind": "action", "ticket_id": str(r.ticket_id) if r.ticket_id else None,
             "ticket_number": f"#{r.number}" if r.number is not None else None, "ticket_status": r.ticket_status,
             "week_start": r.week_start}
            for r in rows(s, "select a.id, a.text, a.owner_name, a.due_on, a.outcome, a.outcome_reason, a.ticket_id, t.number, "
                             "t.status as ticket_status, m.week_start from review_action a "
                             "join review_meeting m on m.id = a.meeting_id left join ticket t on t.id = a.ticket_id "
                             "where m.plant_id = :p and m.scope_kind = :k and m.scope_ref = :r and m.week_start < :w "
                             "and a.kind = 'action' and a.outcome in ('open', 'late') order by m.week_start, a.created_at, a.id limit :n",
                             p=scope.plant_id, k=scope.kind, r=scope.ref, w=before, n=limit)]


def carried_closed(s: TenantSession, meeting_id: UUID) -> list[dict[str, Any]]:
    """Earlier actions this meeting closed (done, late or dropped), each with the reason kept."""
    return [{"id": str(r.id), "text": r.text, "owner_name": r.owner_name, "due_on": r.due_on, "outcome": r.outcome,
             "outcome_reason": r.outcome_reason, "ticket_id": str(r.ticket_id) if r.ticket_id else None,
             "ticket_number": f"#{r.number}" if r.number is not None else None, "week_start": r.week_start}
            for r in rows(s, "select a.id, a.text, a.owner_name, a.due_on, a.outcome, a.outcome_reason, a.ticket_id, t.number, m.week_start "
                             "from review_action a join review_meeting m on m.id = a.meeting_id left join ticket t on t.id = a.ticket_id "
                             "where a.closed_in_meeting_id = :m order by m.week_start, a.created_at, a.id limit :n", m=meeting_id, n=MAX_ACTIONS)]


def _meeting(r: Any) -> dict[str, Any]:
    att = r.attendees if isinstance(r.attendees, list) else json.loads(r.attendees)
    return {"id": str(r.id), "plant_id": str(r.plant_id), "scope_kind": r.scope_kind, "scope_ref": r.scope_ref,
            "scope_name": r.scope_name, "week_start": r.week_start, "status": r.status, "attendees": att,
            "started_at": r.started_at, "closed_at": r.closed_at, "summary_sent_at": r.summary_sent_at,
            "created_by_name": r.created_by_name, "created_by": str(r.created_by) if r.created_by else None}


_MEETING_COLS = ("id, plant_id, scope_kind, scope_ref, scope_name, week_start, status, attendees, started_at, closed_at, "
                 "summary_sent_at, created_by, created_by_name")


def find_meeting(s: TenantSession, scope: Scope, week_start: date) -> Optional[dict[str, Any]]:
    r = one_or_none(s, f"select {_MEETING_COLS} from review_meeting where plant_id = :p and scope_kind = :k and scope_ref = :r "
                       "and week_start = :w", p=scope.plant_id, k=scope.kind, r=scope.ref, w=week_start)
    return _meeting(r) if r else None


def get_meeting(s: TenantSession, meeting_id: UUID) -> dict[str, Any]:
    r = one_or_none(s, f"select {_MEETING_COLS} from review_meeting where id = :i", i=meeting_id)
    if r is None:
        raise StoreNotFound(f"meeting {meeting_id} not found")
    return _meeting(r)


def _item(r: Any) -> dict[str, Any]:
    facts = r.facts if isinstance(r.facts, list) else json.loads(r.facts)
    return {"id": str(r.id), "position": r.position, "kind": r.kind, "title": r.title, "rule": r.rule, "facts": facts,
            "planned_seconds": r.planned_seconds, "spent_seconds": r.spent_seconds, "notes": r.notes, "hidden": r.hidden,
            "added_by_owner": r.added_by_owner}


_ITEM_COLS = "id, position, kind, title, rule, facts, planned_seconds, spent_seconds, notes, hidden, added_by_owner"


def list_items(s: TenantSession, meeting_id: UUID) -> list[dict[str, Any]]:
    return [_item(r) for r in rows(s, f"select {_ITEM_COLS} from review_agenda_item where meeting_id = :m order by position, id limit :n",
                                   m=meeting_id, n=MAX_ITEMS)]


def create_meeting(s: TenantSession, scope: Scope, week_start: date, items: Sequence[Mapping[str, Any]], *, by: Optional[UUID],
                   by_name: str) -> tuple[dict[str, Any], bool]:
    """The meeting of this scope and week, with its agenda. (meeting, created). The second call finds the first: the
    owner's edits are never overwritten by a rebuild."""
    mid = uuid7()
    r = one_or_none(s, "insert into review_meeting (id, tenant_id, plant_id, scope_kind, scope_ref, scope_name, week_start, created_by, "
                       "created_by_name) values (:id, :t, :p, :k, :r, :n, :w, :by, :bn) "
                       "on conflict (tenant_id, plant_id, scope_kind, scope_ref, week_start) do nothing returning id",
                    id=mid, t=s.tenant_id, p=scope.plant_id, k=scope.kind, r=scope.ref, n=scope.name[:200], w=week_start, by=by,
                    bn=(by_name or "")[:120])
    if r is None:
        return find_meeting(s, scope, week_start), False          # type: ignore[return-value]
    for it in list(items)[:MAX_ITEMS]:
        _insert_item(s, mid, it["position"], it["kind"], it["title"], it.get("rule", ""), it.get("facts", []),
                     it.get("planned_seconds", 120), owner_added=False)
    return get_meeting(s, mid), True


def _insert_item(s: TenantSession, meeting_id: UUID, position: int, kind: str, title: str, rule: str, facts: Any,
                 planned: int, *, owner_added: bool) -> UUID:
    iid = uuid7()
    execute(s, "insert into review_agenda_item (id, tenant_id, meeting_id, position, kind, title, rule, facts, planned_seconds, "
               "added_by_owner) values (:id, :t, :m, :pos, :k, :title, :rule, cast(:f as jsonb), :pl, :ow)",
            id=iid, t=s.tenant_id, m=meeting_id, pos=position, k=kind, title=title[:200], rule=rule[:400],
            f=json.dumps(list(facts), default=str), pl=max(0, min(int(planned), 3600)), ow=owner_added)
    return iid


def _require_owner(s: TenantSession, meeting: dict[str, Any], *, admin: bool = False) -> None:
    """Only the person who set the meeting up (or an admin) changes the agenda."""
    if not admin and meeting["created_by"] and meeting["created_by"] != str(s.user_id):
        raise MeetingForbidden("Only the owner of this meeting can change its agenda.")


class MeetingForbidden(StoreError):
    """Only the owner of a meeting changes its agenda. The API answers 403 REVIEW_MEETING_OWNER_ONLY."""


def _open(s: TenantSession, meeting_id: UUID) -> dict[str, Any]:
    m = get_meeting(s, meeting_id)
    if m["status"] == "closed":
        raise StoreInvalidTransition("This meeting is closed.", details={"code": "REVIEW_MEETING_CLOSED"})
    return m


def add_item(s: TenantSession, meeting_id: UUID, title: str, *, planned_seconds: int = 120, admin: bool = False) -> dict[str, Any]:
    m = _open(s, meeting_id)
    _require_owner(s, m, admin=admin)
    title = " ".join((title or "").split())
    if not title:
        raise _bad("title", "An agenda item needs a title.")
    n = one_or_none(s, "select count(*) as n, coalesce(max(position), -1) as top from review_agenda_item where meeting_id = :m", m=meeting_id)
    if n.n >= MAX_ITEMS:
        raise _bad("items", f"A meeting has at most {MAX_ITEMS} items.")
    iid = _insert_item(s, meeting_id, n.top + 1, "custom", title, "Added by the owner of the meeting.", [], planned_seconds, owner_added=True)
    return next(i for i in list_items(s, meeting_id) if i["id"] == str(iid))


def set_order(s: TenantSession, meeting_id: UUID, ordered_ids: Sequence[str], *, admin: bool = False) -> list[dict[str, Any]]:
    m = _open(s, meeting_id)
    _require_owner(s, m, admin=admin)
    for pos, iid in enumerate(ordered_ids):
        execute(s, "update review_agenda_item set position = :p where id = :i and meeting_id = :m", p=pos, i=UUID(iid), m=meeting_id)
    return list_items(s, meeting_id)


def update_item(s: TenantSession, meeting_id: UUID, item_id: UUID, *, notes: Optional[str] = None, spent_seconds: Optional[int] = None,
                hidden: Optional[bool] = None, planned_seconds: Optional[int] = None, title: Optional[str] = None,
                admin: bool = False) -> dict[str, Any]:
    """Notes and time spent can be written by anyone in the meeting; hiding, retitling and replanning are the owner's."""
    m = _open(s, meeting_id)
    if hidden is not None or title is not None or planned_seconds is not None:
        _require_owner(s, m, admin=admin)
    cur = one_or_none(s, "select id from review_agenda_item where id = :i and meeting_id = :m", i=item_id, m=meeting_id)
    if cur is None:
        raise StoreNotFound(f"agenda item {item_id} not found")
    sets, p = [], {"i": item_id}
    if notes is not None:
        sets.append("notes = :notes"); p["notes"] = notes.strip()[:MAX_NOTES]
    if spent_seconds is not None:
        sets.append("spent_seconds = :sp"); p["sp"] = max(0, min(int(spent_seconds), 86400))
    if hidden is not None:
        sets.append("hidden = :h"); p["h"] = bool(hidden)
    if planned_seconds is not None:
        sets.append("planned_seconds = :pl"); p["pl"] = max(0, min(int(planned_seconds), 3600))
    if title is not None:
        t = " ".join(title.split())
        if not t:
            raise _bad("title", "An agenda item needs a title.")
        sets.append("title = :title"); p["title"] = t[:200]
    if sets:
        execute(s, f"update review_agenda_item set {', '.join(sets)} where id = :i", **p)
    return next(i for i in list_items(s, meeting_id) if i["id"] == str(item_id))


def set_attendance(s: TenantSession, meeting_id: UUID, people: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    _open(s, meeting_id)
    clean, seen = [], set()
    for p in people[:MAX_ATTENDEES]:
        name = " ".join(str(p.get("name", "")).split())[:120]
        key = str(p.get("id") or name).lower()
        if name and key not in seen:
            seen.add(key)
            clean.append({"id": str(p["id"]) if p.get("id") else None, "name": name})
    execute(s, "update review_meeting set attendees = cast(:a as jsonb) where id = :i", a=json.dumps(clean), i=meeting_id)
    return get_meeting(s, meeting_id)


def start_meeting(s: TenantSession, meeting_id: UUID) -> dict[str, Any]:
    m = _open(s, meeting_id)
    if m["status"] == "planned":
        execute(s, "update review_meeting set status = 'live', started_at = now() where id = :i", i=meeting_id)
    return get_meeting(s, meeting_id)


def close_meeting(s: TenantSession, meeting_id: UUID) -> dict[str, Any]:
    m = get_meeting(s, meeting_id)
    if m["status"] != "closed":
        execute(s, "update review_meeting set status = 'closed', closed_at = now(), started_at = coalesce(started_at, now()) where id = :i",
                i=meeting_id)
    return get_meeting(s, meeting_id)


def mark_summary_sent(s: TenantSession, meeting_id: UUID) -> bool:
    """True the first time; the summary goes out once per meeting."""
    return one_or_none(s, "update review_meeting set summary_sent_at = now() where id = :i and summary_sent_at is null returning id",
                       i=meeting_id) is not None


def _action(r: Any) -> dict[str, Any]:
    return {"id": str(r.id), "item_id": str(r.item_id) if r.item_id else None, "kind": r.kind, "text": r.text,
            "owner_id": str(r.owner_id) if r.owner_id else None, "owner_name": r.owner_name, "due_on": r.due_on,
            "ticket_id": str(r.ticket_id) if r.ticket_id else None,
            "ticket_number": f"#{r.number}" if getattr(r, "number", None) is not None else None,
            "outcome": r.outcome, "outcome_reason": r.outcome_reason,
            "closed_in_meeting_id": str(r.closed_in_meeting_id) if r.closed_in_meeting_id else None}


_ACTION_SQL = ("select a.id, a.item_id, a.kind, a.text, a.owner_id, a.owner_name, a.due_on, a.ticket_id, t.number, a.outcome, "
               "a.outcome_reason, a.closed_in_meeting_id from review_action a left join ticket t on t.id = a.ticket_id ")


def list_actions(s: TenantSession, meeting_id: UUID) -> list[dict[str, Any]]:
    return [_action(r) for r in rows(s, _ACTION_SQL + "where a.meeting_id = :m order by a.created_at, a.id limit :n", m=meeting_id, n=MAX_ACTIONS)]


def add_action(s: TenantSession, meeting_id: UUID, *, kind: str, text: str, item_id: Optional[UUID] = None,
               owner: Optional[tuple[UUID, str]] = None, due_on: Optional[date] = None, ticket_id: Optional[UUID] = None) -> dict[str, Any]:
    _open(s, meeting_id)
    aid = uuid7()
    execute(s, "insert into review_action (id, tenant_id, meeting_id, item_id, kind, text, owner_id, owner_name, due_on, ticket_id) "
               "values (:id, :t, :m, :it, :k, :tx, :o, :on, :d, :tk)",
            id=aid, t=s.tenant_id, m=meeting_id, it=item_id, k=kind, tx=text, o=owner[0] if owner else None,
            on=owner[1] if owner else "", d=due_on, tk=ticket_id)
    return next(a for a in list_actions(s, meeting_id) if a["id"] == str(aid))


def close_action(s: TenantSession, action_id: UUID, meeting_id: UUID, outcome: str, reason: str) -> dict[str, Any]:
    """Close (or keep as late) an action from an earlier meeting, in this one. ``late`` stays open and carries again."""
    _open(s, meeting_id)
    r = one_or_none(s, "update review_action set outcome = :o, outcome_reason = :r, closed_in_meeting_id = :m "
                       "where id = :i and kind = 'action' and outcome in ('open', 'late') returning id", o=outcome, r=reason, m=meeting_id, i=action_id)
    if r is None:
        raise StoreNotFound(f"open action {action_id} not found")
    return next(a for a in (_action(x) for x in rows(s, _ACTION_SQL + "where a.id = :i", i=action_id)))


def emit_summary(s: TenantSession, meeting: dict[str, Any], title: str, link: str, audience: Sequence[UUID]) -> bool:
    """Hand the summary to the notification pipeline (brief 204) as one event; the worker words and delivers it.
    ``dedupe_key`` makes a second send harmless."""
    r = one_or_none(s, "select emit_notification_event(:id, :t, 'review_summary', 'other', :rid, :title, :link, false, false, "
                       "cast(:asg as uuid[]), false, cast(:aud as uuid[]), null, :actor, :dk) as made",
                    id=uuid7(), t=s.tenant_id, rid=UUID(meeting["id"]), title=title[:200], link=link,
                    asg=list(dict.fromkeys(audience)), aud=list(dict.fromkeys(audience)), actor=s.user_id, dk=f"review-summary:{meeting['id']}")
    return bool(r.made)


__all__ = ["DEPARTMENTS", "MeetingForbidden", "SCOPE_KINDS", "Scope", "add_action", "add_item", "book_waiting", "carried_closed", "close_action",
           "close_meeting", "create_meeting", "emit_summary", "find_meeting", "get_meeting", "list_actions", "list_items",
           "mark_summary_sent", "open_actions", "overdue_tickets", "plant_goal_targets", "scope_of", "scope_projects",
           "set_attendance", "set_order", "start_meeting", "update_item",
           "HISTORY_DAYS", "LineRef", "NOT_YET", "QualitySources", "get_snapshot", "has_snapshot", "line_ref",
           "lines_with_tz", "list_snapshots", "plant_for_line", "read_inputs", "save_snapshot"]
