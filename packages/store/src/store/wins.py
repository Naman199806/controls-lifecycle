"""My wins (brief 264): what one person closed in a week, counted from records that already name them.

Personal only. There is no person argument anywhere in this module: every query is for ``s.user_id`` and nothing here
compares, ranks or totals people. Counts: tickets closed (PM jobs counted apart), rounds done, fixes confirmed, and the
downtime minutes a project I led proved it recovered (the project's own before/after check, never an estimate).
A manager sees none of it unless the person shares their one-pager (brief 229). Read-only toward plants.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from ._sql import rows
from .department_work import verified_outcome
from .errors import StoreInvalidInput
from .session import TenantSession

MAX_ROWS = 500
MEASURE = ("Minutes per month the line no longer stops, measured by the project's own before and after downtime check "
           "(stops on the same machines and faults, same length of time). Counted only for projects you led and "
           "marked done this week.")


def parse_week(key: Optional[str], today: date) -> tuple[str, date, date]:
    """``2026-W51`` (ISO week, Monday to Sunday); the current week when none is given. Returns (key, monday, sunday)."""
    if key is None:
        y, w, _ = today.isocalendar()
        key = f"{y}-W{w:02d}"
    m = re.fullmatch(r"(20\d\d)-W(0[1-9]|[1-4]\d|5[0-3])", key)
    if not m:
        raise StoreInvalidInput("A week is like 2026-W51", details={"field": "week"})
    try:
        monday = date.fromisocalendar(int(m.group(1)), int(m.group(2)), 1)
    except ValueError as e:
        raise StoreInvalidInput("A week is like 2026-W51", details={"field": "week"}) from e
    return key, monday, monday + timedelta(days=6)


@dataclass(frozen=True)
class Win:
    key: str
    label: str
    count: int
    href: Optional[str]


@dataclass(frozen=True)
class Wins:
    week: str
    start: date
    end: date
    items: tuple[Win, ...]
    recovered_minutes_per_month: Optional[float]
    recovered_projects: tuple[tuple[str, str, float], ...]     # (title, href, minutes per month)
    explain: str
    sentence: str


def compose(week: str, start: date, end: date, tickets: int, pm_jobs: int, rounds: int, fixes: int,
            projects: list[tuple[str, str, float]]) -> Wins:
    """Fixed words around counted numbers. No model writes any of it."""
    other = max(tickets - pm_jobs, 0)
    items = (
        Win("tickets", "Tickets closed", other, "/my-work"),
        Win("pm", "PM jobs closed", pm_jobs, "/my-work"),
        Win("rounds", "Rounds done", rounds, None),
        Win("fixes", "Fixes confirmed", fixes, None),
    )
    minutes = round(sum(m for _, _, m in projects), 1) if projects else None
    if not any(w.count for w in items) and minutes is None:
        sentence = "Nothing closed yet this week. A quiet week is still a week."
    else:
        bits = [f"{w.count} {w.label.lower()}" for w in items if w.count]
        if minutes is not None:
            bits.append(f"{minutes:g} minutes a month of downtime recovered")
        sentence = "This week you closed: " + ", ".join(bits) + "."
    return Wins(week, start, end, items, minutes, tuple(projects), MEASURE, sentence)


def for_me(s: TenantSession, week: Optional[str] = None, today: Optional[date] = None) -> Wins:
    """My own week. The caller cannot ask for anyone else's."""
    today = today or datetime.now(timezone.utc).date()
    key, start, end = parse_week(week, today)
    lo = datetime.combine(start, datetime.min.time(), tzinfo=timezone.utc)
    hi = lo + timedelta(days=7)
    closed = ("case when t.status in ('done', 'verified') then coalesce((select max(e.at) from ticket_event e "
              "where e.ticket_id = t.id and e.kind = 'status' and e.text like '%Done'), t.updated_at) end")
    got = rows(s, f"select t.labels from ticket t where not t.restricted and (t.owner_id = :u or exists (select 1 from "
                  f"ticket_assignee a where a.ticket_id = t.id and a.user_id = :u)) and {closed} >= :lo and {closed} < :hi "
                  "limit :n", u=s.user_id, lo=lo, hi=hi, n=MAX_ROWS)
    tickets = len(got)
    pm = sum(1 for r in got if "pm" in {str(x).casefold() for x in (r.labels or [])})
    rounds = rows(s, "select count(*) as n from round_run where tenant_id = :t and done_by = :u and finished_at >= :lo "
                     "and finished_at < :hi", t=s.tenant_id, u=s.user_id, lo=lo, hi=hi)[0].n
    fixes = rows(s, "select count(*) as n from job_summary where tenant_id = :t and status = 'confirmed' and "
                    "confirmed_by = :u and confirmed_at >= :lo and confirmed_at < :hi",
                 t=s.tenant_id, u=s.user_id, lo=lo, hi=hi)[0].n
    led = rows(s, "select id, title, status, result from project where tenant_id = :t and owner_id = :u and "
                  "status = 'done' and completed_on >= :a and completed_on <= :b limit :n",
               t=s.tenant_id, u=s.user_id, a=start, b=end, n=MAX_ROWS)
    projects: list[tuple[str, str, float]] = []
    for r in led:
        res: Any = json.loads(r.result) if isinstance(r.result, str) else r.result
        v = verified_outcome(r.status, res)
        if v["state"] == "verified" and v["minutes_per_month"]:
            projects.append((r.title, f"/projects/{r.id}", float(v["minutes_per_month"])))
    return compose(key, start, end, tickets, pm, int(rounds), int(fixes), projects)


__all__ = ["MEASURE", "Win", "Wins", "compose", "for_me", "parse_week"]
