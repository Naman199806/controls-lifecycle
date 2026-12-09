"""The line owner's day (brief 123): what to do today, how the line is doing, what the losses cost.

Everything here is a fixed rule. Nothing is written by an AI, nothing is random, and the same inputs give the
same list in any input order.

* ``rank_today``: at most ``MAX_ITEMS`` (7) things to do, each with a one-sentence ``why`` built from a fixed
  template and the ``rule`` that put it there. Score = the kind's base weight plus bounded modifiers, so the
  kind order below holds unless a modifier (a severity 1 incident, a safety review, weeks overdue) says
  otherwise. Ties break by kind order, then due date (earliest first, none last), then ``ref``.
* ``health_state``: green / amber / red from OEE against the target, fixed thresholds.
* ``loss_dollars`` / ``top_losses``: downtime minutes x the line's cost per hour.
* ``digest``: the morning card (subject + short text) from the same list. Plain templates, no free text.

Pure: no clock (``as_of`` is an input), no I/O, no LLM. These are planning aids; nothing here says a part is
compatible or safe to install.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Optional, Sequence

METHOD_VERSION = "today-2026-12a"
MAX_ITEMS = 7
DEFAULT_TARGET = 0.85           # world-class OEE; a line's own target replaces it
AMBER_BAND = 0.10               # amber: within 10 OEE points below the target
MAX_LOSSES = 3

#: Highest first. Also the tie-break order.
KINDS = ("incident", "review_waiting", "obsolete_no_spare", "pm_due", "milestone_due", "meeting_action")
BASE = {"incident": 100, "review_waiting": 80, "obsolete_no_spare": 70, "pm_due": 60,
        "milestone_due": 50, "meeting_action": 40}
RULES = {
    "incident": "Open incidents come first; a lower severity number (worse) scores higher.",
    "review_waiting": "A change waiting for your review scores higher when it touches safety and the longer it waits.",
    "obsolete_no_spare": "A discontinued or end-of-life installed part with no spare is a risk; it scores below any change waiting for you, and higher on a critical machine.",
    "pm_due": "A preventive task due or overdue; the more days overdue, the higher.",
    "milestone_due": "A project milestone due or overdue; the more days overdue, the higher.",
    "meeting_action": "An open action from the last daily meeting; overdue ones score higher.",
}
_SEVERITY = {1: 30, 2: 15, 3: 5}
_STATUS_WORDS = {"discontinued": "discontinued", "end_of_life": "end-of-life"}
HEALTH_RULE = ("Green at or above the target; amber within 10 points below it; red further below. "
               "Fixed thresholds, not a forecast.")


@dataclass(frozen=True)
class Candidate:
    """One thing that may need the owner today. Everything but kind, ref, title and href is optional."""
    kind: str
    ref: str
    title: str
    href: str
    machine: Optional[str] = None
    severity: Optional[int] = None          # incident: 1 worst .. 4
    since_days: Optional[int] = None        # incident: days open
    waiting_days: Optional[int] = None      # review: days waiting
    safety: bool = False                    # review: touches a safety item
    status: Optional[str] = None            # obsolete: discontinued | end_of_life
    criticality: Optional[int] = None       # obsolete: machine criticality 1..5
    due_on: Optional[date] = None           # pm, milestone, meeting action
    owner: Optional[str] = None             # meeting action
    evidence: tuple[str, ...] = ()          # ids such as incident:<id>, device:<id>


@dataclass(frozen=True)
class TodayItem:
    rank: int
    kind: str
    ref: str
    title: str
    href: str
    why: str
    rule: str
    score: int
    machine: Optional[str] = None
    due_on: Optional[date] = None
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class TodayList:
    items: tuple[TodayItem, ...]
    total: int              # candidates before the cap
    hidden: int             # total - len(items)
    method_version: str = METHOD_VERSION


def _days(n: int, unit: str = "day") -> str:
    return f"{n} {unit}{'' if n == 1 else 's'}"


def _due_words(due: Optional[date], as_of: date) -> tuple[str, int]:
    """(phrase, days overdue >= 0)."""
    if due is None:
        return "no due date", 0
    delta = (as_of - due).days
    if delta > 0:
        return f"{_days(delta)} overdue", delta
    if delta == 0:
        return "due today", 0
    if delta == -1:
        return "due tomorrow", 0
    return f"due in {_days(-delta)}", 0


def _score_why(c: Candidate, as_of: date) -> tuple[int, str]:
    base = BASE[c.kind]
    where = f" on {c.machine}" if c.machine else ""
    if c.kind == "incident":
        sev = _SEVERITY.get(c.severity or 0, 0)
        bits = ["Open incident" + where]
        if c.severity:
            bits.append(f"severity {c.severity}")
        if c.since_days is not None:
            bits.append(f"open {_days(max(c.since_days, 0))}")
        return base + sev + min(max(c.since_days or 0, 0), 10), ", ".join(bits) + "."
    if c.kind == "review_waiting":
        wait = min(max(c.waiting_days or 0, 0), 10)
        what = "Safety change" if c.safety else "Change"
        tail = f", {_days(max(c.waiting_days, 0))}" if c.waiting_days is not None else ""
        return base + (20 if c.safety else 0) + wait, f"{what} waiting for your review{tail}."
    if c.kind == "obsolete_no_spare":
        word = _STATUS_WORDS.get(c.status or "")
        crit = min(max(c.criticality or 0, 0), 5)
        score = base + crit + (3 if c.status == "discontinued" else 0)
        what = f"Installed part{where} is {word}" if word else f"Installed part{where} is obsolete"
        return score, f"{what} and has no spare on the shelf."
    if c.kind == "pm_due":
        phrase, late = _due_words(c.due_on, as_of)
        return base + min(late, 20), f"PM{where}: {phrase}."
    if c.kind == "milestone_due":
        phrase, late = _due_words(c.due_on, as_of)
        return base + min(late, 20), f"Milestone {phrase}."
    phrase, late = _due_words(c.due_on, as_of)
    who = f", owner {c.owner}" if c.owner else ""
    return base + min(late, 15), f"Action from the last daily meeting, {phrase}{who}."


def rank_today(candidates: Sequence[Candidate], *, as_of: date, limit: int = MAX_ITEMS) -> TodayList:
    """The ranked list, at most ``limit`` (never above ``MAX_ITEMS``) items. Each says why it is there."""
    if not 1 <= limit <= MAX_ITEMS:
        raise ValueError(f"limit must be between 1 and {MAX_ITEMS}")
    seen: dict[tuple[str, str], Candidate] = {}
    for c in candidates:
        if c.kind not in BASE:
            raise ValueError(f"unknown kind {c.kind!r}; expected one of {list(KINDS)}")
        seen.setdefault((c.kind, c.ref), c)          # first wins; callers send each ref once
    scored = []
    for c in seen.values():
        score, why = _score_why(c, as_of)
        scored.append((c, score, why))
    scored.sort(key=lambda t: (-t[1], KINDS.index(t[0].kind), t[0].due_on is None, t[0].due_on or date.max, t[0].ref))
    items = tuple(TodayItem(rank=i, kind=c.kind, ref=c.ref, title=c.title, href=c.href, why=why, rule=RULES[c.kind],
                            score=score, machine=c.machine, due_on=c.due_on, evidence=c.evidence)
                  for i, (c, score, why) in enumerate(scored[:limit], start=1))
    return TodayList(items=items, total=len(scored), hidden=len(scored) - len(items))


# ---- line health state ----------------------------------------------------------------------

@dataclass(frozen=True)
class Health:
    state: str              # green | amber | red | unknown
    label: str
    target: float
    rule: str


def health_state(oee: Optional[float], target: Optional[float]) -> Health:
    t = DEFAULT_TARGET if target is None else float(target)
    if oee is None:
        return Health("unknown", "No OEE data", t, HEALTH_RULE)
    if oee >= t:
        return Health("green", "On target", t, HEALTH_RULE)
    if oee >= round(t - AMBER_BAND, 4):
        return Health("amber", "Below target", t, HEALTH_RULE)
    return Health("red", "Well below target", t, HEALTH_RULE)


# ---- money ----------------------------------------------------------------------------------

def loss_dollars(minutes: float, cost_per_hour: float) -> int:
    """Downtime minutes x cost per hour, to whole dollars (half up)."""
    if minutes <= 0 or cost_per_hour <= 0:
        return 0
    return int(minutes / 60.0 * cost_per_hour + 0.5)


def top_losses(rows: Sequence[dict[str, Any]], *, cost_per_hour: float, limit: int = MAX_LOSSES) -> list[dict[str, Any]]:
    """The biggest losses by minutes (ties by key) with their dollar cost. Rows keep their other fields."""
    ordered = sorted(rows, key=lambda r: (-float(r["minutes"]), str(r["key"])))[:limit]
    return [{**r, "dollars": loss_dollars(float(r["minutes"]), cost_per_hour)} for r in ordered]


# ---- morning digest -------------------------------------------------------------------------

@dataclass(frozen=True)
class Digest:
    subject: str
    text: str


def _money(v: int) -> str:
    return f"${v:,}"


def digest(*, line: str, as_of: date, oee: Optional[float], target: Optional[float], items: TodayList,
           losses: Sequence[dict[str, Any]], link: str) -> Digest:
    """Short email / Teams card text. One screen, no attachments, a link back to the cockpit."""
    h = health_state(oee, target)
    n = len(items.items)
    if oee is None:
        head = f"{line}: no OEE data."
    else:
        head = f"{line}: OEE {oee * 100:.1f}%, {h.state}."
    subject = head + (f" {n} {'thing' if n == 1 else 'things'} to do today" if n else " Nothing to do today")
    lines = [f"{line} on {as_of.isoformat()}"]
    lines.append("OEE: no data" if oee is None else
                 f"OEE {oee * 100:.1f}% against a target of {h.target * 100:.0f}% ({h.state}).")
    if losses:
        lines.append("Biggest losses this week:")
        lines += [f"- {x['label']}: {round(float(x['minutes']))} min, {_money(int(x['dollars']))}" for x in losses[:MAX_LOSSES]]
    if n:
        lines.append("Do today:")
        lines += [f"{i.rank}. {i.title}. {i.why}" for i in items.items]
        if items.hidden:
            lines.append(f"+ {items.hidden} more in the cockpit.")
    else:
        lines.append("Nothing needs you today.")
    lines.append(link)
    return Digest(subject=subject, text="\n".join(lines) + "\n")


__all__ = ["BASE", "Candidate", "DEFAULT_TARGET", "Digest", "Health", "KINDS", "MAX_ITEMS", "MAX_LOSSES",
           "METHOD_VERSION", "RULES", "TodayItem", "TodayList", "digest", "health_state", "loss_dollars",
           "rank_today", "top_losses"]
