"""Facts for project health and the weekly update drafts (brief 238).

Reads what Racklore already holds (milestones, board items and their tickets, goals, KPI values, updates) and hands it
to ``rules.project_health``; nothing here judges, computes a KPI or writes to a PLC, MES or CMMS. Restricted tickets are
left out, so a project reads the same for everyone who can see it.

``store`` does not import ``rules``: the caller passes ``rules.project_health`` in (``H``) and the KPI library's
``get_def`` (``kpi_def``), as with goals.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional, Sequence
from uuid import UUID

from . import kpi_values, project_board
from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreNotFound
from .session import TenantSession
from .walkdowns import uuid7

MAX_PROJECTS = 200
OPEN = ("planned", "in_progress")
#: The project's own KPI (brief 124) as a key of the KPI library (brief 224).
KPI_KEY = {"oee": "oee", "availability": "availability", "performance": "performance", "quality": "quality_rate"}
#: A department template's default KPI (docs/departments.md). No target: shown as movement, never judged.
TEMPLATE_KPI = {"a3": "verified_minutes", "kaizen_event": "verified_minutes", "apqp": "ppap_status",
                "eng_change": "cycle_time_vs_standard", "reliability": "mtbf", "capa": "first_pass_yield",
                "plc_change": "plc_changes_reviewed", "changeover_reduction": "availability"}


def _by_project(got: Sequence[Any]) -> dict[UUID, list[Any]]:
    out: dict[UUID, list[Any]] = {}
    for r in got:
        out.setdefault(r.project_id, []).append(r)
    return out


def _series(s: TenantSession, cache: dict, key: str, kind: str, owner: UUID) -> list[tuple[date, float]]:
    if (key, kind, owner) not in cache:
        cache[key, kind, owner] = [(v.period_start, float(v.value))
                                   for v in kpi_values.kpi_series(s, key, kind, owner, weeks=8) if v.value is not None]
    return cache[key, kind, owner]


def _kpi(s: TenantSession, cache: dict, p: Any, goal: Any, H: Any, kpi_def: Any
         ) -> tuple[Any, Optional[dict[str, Any]]]:
    """(the trend to judge, the movement to show). A linked, agreed goal (225) wins over the project's own target."""
    if goal is not None:
        key, kind, owner = goal.kpi_key, goal.owner_kind, goal.owner_id
    else:
        key = KPI_KEY[p.kpi] if p.kpi_target is not None else TEMPLATE_KPI.get(p.template or "", KPI_KEY[p.kpi])
        kind, owner = "line", p.line_id
    points = _series(s, cache, key, kind, owner)
    if not points:
        return None, None
    d = kpi_def(key)
    label, unit = (d.name, d.unit) if d else (key.replace("_", " "), "")
    movement = {"label": label, "unit": unit, "previous": points[-2][1] if len(points) > 1 else points[-1][1],
                "latest": points[-1][1]}
    if goal is not None:
        return H.KpiFact(label, goal.baseline, goal.target, goal.due, tuple(points)), movement
    if p.kpi_target is None or p.due_date is None:
        return None, movement
    baseline = float(p.kpi_baseline) if p.kpi_baseline is not None else points[0][1]
    return H.KpiFact(label, baseline, float(p.kpi_target), p.due_date, tuple(points)), movement


def facts(s: TenantSession, project_ids: Sequence[UUID], *, H: Any, kpi_def: Any) -> dict[UUID, dict[str, Any]]:
    """Per visible project: the inputs of ``rules.project_health.assess`` plus the KPI movement."""
    ids = list(dict.fromkeys(project_ids))[:MAX_PROJECTS]
    if not ids:
        return {}
    projects = rows(s, "select p.id, p.title, p.line_id, p.status, p.start_date, p.due_date, p.kpi, p.kpi_baseline, "
                       "p.kpi_target, p.board->>'template' as template, p.created_at from project p "
                       "where p.id = any(:ids)", ids=ids)
    milestones = _by_project(rows(s, "select project_id, id, title, due_date, done_on from project_milestone "
                                     "where project_id = any(:ids) order by due_date, id", ids=ids))
    tickets = _by_project(rows(
        s, "select i.project_id, i.milestone_id, i.status as item_status, i.due_on as item_due, t.number, t.status, "
           "t.due_on from project_item i join ticket t on t.id = i.ticket_id "
           "where i.project_id = any(:ids) and not t.restricted", ids=ids))
    updated = {r.project_id: r.at for r in rows(
        s, "select project_id, max(at) as at from ("
           " select project_id, created_at as at from project_status_post where project_id = any(:ids)"
           " union all select project_id, created_at from project_update where project_id = any(:ids)"
           "  and kind in ('note', 'summary', 'next_steps')) u group by project_id", ids=ids)}
    goals = {r.project_id: r for r in rows(
        s, "select distinct on (project_id) project_id, kpi_key, owner_kind, owner_id, baseline, target, due from goal "
           "where project_id = any(:ids) and kpi_key is not null and agreement = 'accepted' "
           "order by project_id, updated_at desc", ids=ids)}
    cache: dict = {}
    out: dict[UUID, dict[str, Any]] = {}
    for p in projects:
        kpi, movement = _kpi(s, cache, p, goals.get(p.id), H, kpi_def)
        out[p.id] = {
            "title": p.title, "movement": movement,
            "inputs": dict(
                status=p.status, start=p.start_date, due=p.due_date, kpi=kpi,
                milestones=[H.MilestoneFact(str(m.id), m.title, m.due_date, m.done_on)
                            for m in milestones.get(p.id, [])],
                tickets=[H.TicketFact(t.number, str(t.milestone_id) if t.milestone_id else None, t.status,
                                      t.item_status, t.due_on or t.item_due) for t in tickets.get(p.id, [])],
                last_update=(updated.get(p.id) or p.created_at).astimezone(timezone.utc).date())}
    return out


# ---- weekly update -------------------------------------------------------------------------------------------------

def week_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _closed_in(s: TenantSession, project_id: UUID, lo: date, hi: date) -> list[str]:
    """Items closed from lo to hi: tickets by when they were closed, drafts by when they reached a done status."""
    done = [x["key"] for x in project_board.get_board(s, project_id)["statuses"] if x.get("done")]
    got = rows(
        s, "select t.number, i.title, t.title as ticket_title from project_item i "
           "left join ticket t on t.id = i.ticket_id where i.project_id = :p and coalesce(not t.restricted, true) "
           "and case when t.id is null then case when i.status = any(:done) then i.updated_at end "
           "     when t.status in ('done', 'verified') then coalesce((select max(e.at) from ticket_event e "
           "          where e.ticket_id = t.id and e.kind = 'status'), t.updated_at) end "
           "between :lo and :hi order by t.number nulls last, i.title limit 50",
        p=project_id, done=done, lo=datetime.combine(lo, datetime.min.time(), timezone.utc),
        hi=datetime.combine(hi, datetime.min.time(), timezone.utc))
    return [f"#{r.number} {r.ticket_title}" if r.number else r.title for r in got]


_COLS = "project_id, week_start, health, body, edited, posted_at"


def get_update(s: TenantSession, project_id: UUID, week_start: date) -> Optional[Any]:
    return one_or_none(s, f"select {_COLS} from project_weekly_update where project_id = :p and week_start = :w",
                       p=project_id, w=week_start)


def ensure_draft(s: TenantSession, project_id: UUID, today: date, *, H: Any, kpi_def: Any) -> Optional[Any]:
    """This week's update, drafted from last week's facts if it is not there yet. None when the project is not open."""
    week = week_of(today)
    found = get_update(s, project_id, week)
    if found is not None:
        return found
    got = facts(s, [project_id], H=H, kpi_def=kpi_def).get(project_id)
    if got is None or got["inputs"]["status"] not in OPEN:
        return None
    inputs, move = got["inputs"], got["movement"]
    health = H.assess(today=today, **inputs)
    last = week - timedelta(days=7)
    nxt = next((m for m in inputs["milestones"] if m.done_on is None and m.due >= today), None)
    body = H.draft_update(
        health=health, week_start=last, closed=_closed_in(s, project_id, last, week),
        milestones_done=[m.title for m in inputs["milestones"] if m.done_on and last <= m.done_on < week],
        kpi=(move["label"], move["previous"], move["latest"], move["unit"]) if move else None,
        next_milestone=(nxt.title, nxt.due) if nxt else None)
    execute(s, "insert into project_weekly_update (id, tenant_id, project_id, week_start, health, body) "
               "values (:id, :t, :p, :w, :h, :b) on conflict (project_id, week_start) do nothing",
            id=uuid7(), t=s.tenant_id, p=project_id, w=week, h=health.health, b=body)
    return get_update(s, project_id, week)


def _unposted(s: TenantSession, project_id: UUID, week_start: date) -> Any:
    found = get_update(s, project_id, week_start)
    if found is None:
        raise StoreNotFound("no draft for that week", details={"table": "project_weekly_update"})
    if found.posted_at is not None:
        raise StoreInvalidInput("that update is already posted", details={"field": "week_start"})
    return found


def edit_draft(s: TenantSession, project_id: UUID, week_start: date, *, body: str, health: str) -> Any:
    """The route's schema limits the length; the table checks it too."""
    _unposted(s, project_id, week_start)
    body = body.strip()
    if not 1 <= len(body) <= 2000 or health not in project_board.HEALTH:
        raise StoreInvalidInput("an update needs text and a health", details={"field": "body"})
    execute(s, "update project_weekly_update set body = :b, health = :h, edited = true, updated_at = now() "
               "where project_id = :p and week_start = :w", b=body, h=health, p=project_id, w=week_start)
    return get_update(s, project_id, week_start)


def post_draft(s: TenantSession, project_id: UUID, week_start: date, *, author_name: str) -> Any:
    found = _unposted(s, project_id, week_start)
    project_board.add_post(s, project_id, health=found.health, note=found.body, author_name=author_name)
    execute(s, "update project_weekly_update set posted_at = now(), posted_by = :u, updated_at = now() "
               "where project_id = :p and week_start = :w", u=s.user_id, p=project_id, w=week_start)
    return get_update(s, project_id, week_start)


def open_project_ids(s: TenantSession, limit: int = 2000) -> list[UUID]:
    return [r.id for r in rows(s, "select id from project where status = any(:st) order by id limit :n",
                               st=list(OPEN), n=limit)]


def set_no_result_reason(s: TenantSession, project_id: UUID, reason: Optional[str]) -> None:
    execute(s, "update project set no_result_reason = :r where id = :id",
            r=(reason or "").strip()[:1000] or None, id=project_id)


__all__ = ["KPI_KEY", "MAX_PROJECTS", "TEMPLATE_KPI", "edit_draft", "ensure_draft", "facts", "get_update",
           "open_project_ids", "post_draft", "set_no_result_reason", "week_of"]
