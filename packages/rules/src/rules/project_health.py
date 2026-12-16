"""Project health from facts (brief 238): fixed rules with a written reason. No model, no I/O.

Only planned and running projects are judged. Each check gives a level; the worst one is the health:

* due date passed: off track;
* a milestone past its date: at risk, off track from ``MILESTONE_OFF_TRACK_DAYS``;
* an open ticket blocking a milestone (waiting, marked blocked on the board, overdue, or due after the milestone):
  at risk, off track when that milestone is already past;
* the target KPI's trend against the goal: ``rules.goals.project_status`` (no KPI data gives no verdict);
* a running project with no update for ``STALE_AT_RISK_DAYS``: at risk, off track from ``STALE_OFF_TRACK_DAYS``.

The web's offline demo mirrors ``assess`` (apps/web/features/project-health/rule.ts); both read ``vectors.json``.

A project closes only with a result: verified minutes or savings (the downtime check, brief 215's measured-only maths),
a KPI check proven improved (brief 124), or "no measurable result" with a written reason.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping, Optional, Sequence

from .goals import project_status

MILESTONE_OFF_TRACK_DAYS = 14
STALE_AT_RISK_DAYS = 14
STALE_OFF_TRACK_DAYS = 35
MIN_REASON = 10
MAX_DRAFT = 2000
_RANK = {"off_track": 0, "at_risk": 1}
_JUDGED = ("planned", "in_progress")
_CLOSED = ("done", "verified")
_WORDS = {"on_track": "on track", "at_risk": "at risk", "off_track": "off track", None: "not judged"}


@dataclass(frozen=True)
class MilestoneFact:
    id: str
    title: str
    due: date
    done_on: Optional[date]


@dataclass(frozen=True)
class TicketFact:
    number: int
    milestone_id: Optional[str]
    status: str                       # the ticket's own status
    item_status: str                  # its status on the project's board
    due_on: Optional[date]


@dataclass(frozen=True)
class KpiFact:
    label: str
    baseline: float
    target: float
    due: date
    points: tuple[tuple[date, float], ...]


@dataclass(frozen=True)
class Reason:
    level: str
    text: str


@dataclass(frozen=True)
class Health:
    health: Optional[str]
    reason: str
    reasons: tuple[Reason, ...] = ()


def _s(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def assess(*, status: str, start: Optional[date], due: Optional[date], milestones: Sequence[MilestoneFact],
           tickets: Sequence[TicketFact], kpi: Optional[KpiFact], last_update: Optional[date], today: date) -> Health:
    if status not in _JUDGED:
        return Health(None, "Only planned and running projects are judged.")
    found: list[Reason] = []
    if due and due < today:
        found.append(Reason("off_track", f"Due date passed {_s((today - due).days, 'day')} ago."))
    open_ms = {m.id: m for m in milestones if m.done_on is None}
    for m in sorted(open_ms.values(), key=lambda m: (m.due, m.title)):
        late = (today - m.due).days
        if late > 0:
            found.append(Reason("off_track" if late >= MILESTONE_OFF_TRACK_DAYS else "at_risk",
                                f"Milestone \"{m.title}\" is {_s(late, 'day')} late."))
    for t in sorted(tickets, key=lambda t: t.number):
        m = open_ms.get(t.milestone_id or "")
        if m is None or t.status in _CLOSED:
            continue
        why = ("is waiting" if t.status == "waiting" else "is marked blocked" if t.item_status == "blocked"
               else "is overdue" if t.due_on and t.due_on < today
               else "is due after it" if t.due_on and t.due_on > m.due else None)
        if why:
            found.append(Reason("off_track" if m.due < today else "at_risk",
                                f"Ticket #{t.number} {why} and blocks \"{m.title}\"."))
    if kpi is not None:
        got = project_status(kpi.baseline, kpi.target, kpi.due, today, kpi.points)
        if got.has_data and got.status != "on_track":
            found.append(Reason(got.status, f"{kpi.label} trend reaches {got.projected:.1f} by {kpi.due.isoformat()}, "
                                            f"the goal is {kpi.target:g}."))
    if status == "in_progress" and last_update is not None:
        quiet = (today - last_update).days
        if quiet >= STALE_AT_RISK_DAYS:
            found.append(Reason("off_track" if quiet >= STALE_OFF_TRACK_DAYS else "at_risk",
                                f"No update for {_s(quiet, 'day')}."))
    if not found:
        return Health("on_track", "On the facts: no milestone is late, nothing blocks one and the dates hold.")
    found.sort(key=lambda r: _RANK[r.level])          # stable: order of the checks within a level
    return Health(found[0].level, " ".join(r.text for r in found), tuple(found))


# ---- close-out ----------------------------------------------------------------------------------------------------

def verified_result(result: Optional[Mapping[str, Any]]) -> Optional[dict[str, Any]]:
    """What a finished project proved, from the check saved on it. Never an estimate."""
    result = result or {}
    dt = result.get("downtime") or {}
    minutes = dt.get("recovered_minutes_per_month")
    if dt.get("status") == "ok" and minutes is not None and minutes > 0:
        plant = (dt.get("cost") or {}).get("basis") == "plant"
        return {"minutes_per_month": minutes, "savings_per_month": dt.get("dollars_per_month") if plant else None,
                "basis": "downtime"}
    if result.get("label") == "improved":
        return {"minutes_per_month": None, "savings_per_month": None, "basis": "kpi"}
    return None


def close_problem(result: Optional[Mapping[str, Any]], no_result_reason: Optional[str]) -> Optional[str]:
    """Why the project may not close yet, or None."""
    if verified_result(result) is not None:
        return None
    if len((no_result_reason or "").strip()) >= MIN_REASON:
        return None
    return ("No verified minutes, savings or improvement was measured. To close it, give the reason there is no "
            f"measurable result (at least {MIN_REASON} characters).")


# ---- weekly draft ---------------------------------------------------------------------------------------------------

def _num(v: float, unit: str) -> str:
    out = f"{v:.1f}".removesuffix(".0")
    return f"{out}%" if unit == "%" else f"{out} {unit}".rstrip()


def draft_update(*, health: Health, week_start: date, closed: Sequence[str], milestones_done: Sequence[str],
                 kpi: Optional[tuple[str, float, float, str]], next_milestone: Optional[tuple[str, date]]) -> str:
    """The week's status as a template filled with facts. ``kpi`` is (label, value before, value now, unit)."""
    lines = [f"Week of {week_start.isoformat()}: {_WORDS[health.health]}. {health.reason}",
             f"Closed: {'; '.join(closed) or 'nothing'}."]
    if milestones_done:
        lines.append(f"Milestones reached: {'; '.join(milestones_done)}.")
    lines.append(f"{kpi[0]}: {_num(kpi[1], kpi[3])} to {_num(kpi[2], kpi[3])}." if kpi else "KPI: no data yet.")
    lines.append(f"Next milestone: {next_milestone[0]}, {next_milestone[1].isoformat()}." if next_milestone
                 else "Next milestone: none set.")
    out = "\n".join(lines)
    return out if len(out) <= MAX_DRAFT else out[:MAX_DRAFT - 3] + "..."


__all__ = ["Health", "KpiFact", "MAX_DRAFT", "MIN_REASON", "MilestoneFact", "Reason", "TicketFact", "assess",
           "close_problem", "draft_update", "verified_result"]
