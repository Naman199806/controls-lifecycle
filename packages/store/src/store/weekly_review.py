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
from typing import Any, Optional, Protocol, Sequence
from uuid import UUID

from . import kpis
from ._sql import one_or_none, require_visible, rows
from .session import TenantSession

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
            for r in rows(s, "select c.id, c.ref, c.title, c.published_at, c.kind from book_change c "
                             "left join book_section sec on sec.id = c.section_id "
                             "join book_page p on p.id = coalesce(c.page_id, sec.page_id) "
                             "where p.line_id = :l and c.status = 'published' and c.published_at >= :a and c.published_at < :b "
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
        "runs": kpis.runs_for_line(s, line.id, history, end), "events": _stops_that_count(kpis.events_for_line(s, line.id, first, end), fixes, history),
        "fixes": fixes, "teams": _teams(s, line.id, start, end, due_before), "projects": _projects(s, line.id),
        "book": _book(s, line.id, start, end),
        "coverage": quality.reason_coverage(s, line.id, start, end), "badges": quality.trust_badges(s, line.id, start, end),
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


__all__ = ["HISTORY_DAYS", "LineRef", "NOT_YET", "QualitySources", "get_snapshot", "has_snapshot", "line_ref",
           "lines_with_tz", "list_snapshots", "plant_for_line", "read_inputs", "save_snapshot"]
