"""The weekly review meeting (brief 241): the agenda, the carry-over of last week's actions, action to ticket, the summary.

Fixed rules over facts the store hands in; no model, no I/O, nothing that writes to a plant system. Every agenda item
names the rule that put it there, so "why is this on the agenda?" always has an answer.

Agenda (a line, a department or a plant uses the same rules over its own facts), in this order; an item with nothing
to discuss is left off and listed as "clear" so the owner can see it was checked:

1. last week's actions that are not finished (done, late or still open; dropped ones are closed);
2. KPIs against goals: those that moved at least ``KPI_MOVE_MIN`` points since last week, the ``TOP_KPIS`` biggest moves;
3. the ``TOP_LOSSES`` biggest losses of the week;
4. projects whose health (brief 238) is at risk or off track, worst first;
5. tickets more than ``OVERDUE_DAYS`` days past their due date, oldest first;
6. line book changes waiting for approval, oldest first.

An action is done when its ticket is done or verified; late when it is past its due date and not done; otherwise open.
Dropping an action, or calling it late, needs a written reason, kept with it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Mapping, Optional, Sequence

from parser import AppError

KPI_MOVE_MIN = 0.5            # points; within half a point is flat (the same threshold the review page uses)
TOP_KPIS = 3
TOP_LOSSES = 3
OVERDUE_DAYS = 7
MAX_FACTS = 10
MAX_TEXT = 400
MAX_NOTES = 4000
CLOSED_TICKET = ("done", "verified")
OUTCOMES = ("open", "done", "late", "dropped")
CLOSE_OUTCOMES = ("done", "late", "dropped")   # what a person can close an action as

# Stable codes the API maps (docs/error-codes.md).
OWNER_REQUIRED = "REVIEW_ACTION_OWNER_REQUIRED"
TEXT_REQUIRED = "REVIEW_ACTION_TEXT_REQUIRED"
DUE_IN_PAST = "REVIEW_ACTION_DUE_IN_PAST"
REASON_REQUIRED = "REVIEW_OUTCOME_REASON_REQUIRED"
OUTCOME_UNKNOWN = "REVIEW_OUTCOME_UNKNOWN"
KIND_UNKNOWN = "REVIEW_ACTION_KIND_UNKNOWN"

TITLES = {"last_actions": "Last week's actions", "kpis": "KPIs against goals", "losses": "Top losses",
          "projects": "Projects at risk", "tickets": "Overdue tickets", "book": "Line book approvals"}
RULES = {
    "last_actions": "Actions from last week's meeting that are not closed: each is done, late or still open.",
    "kpis": f"KPIs that moved {KPI_MOVE_MIN} points or more since last week; the {TOP_KPIS} biggest moves, against their goal.",
    "losses": f"The {TOP_LOSSES} biggest losses of the week by minutes (the loss tree of the weekly review).",
    "projects": "Projects whose health is at risk or off track (project health rules, brief 238), worst first.",
    "tickets": f"Open tickets more than {OVERDUE_DAYS} days past their due date, oldest first.",
    "book": "Line book changes submitted and still waiting for approval, oldest first.",
}
PLANNED = {"last_actions": 180, "kpis": 180, "losses": 240, "projects": 180, "tickets": 120, "book": 120, "custom": 120}


class MeetingError(AppError, ValueError):
    def __init__(self, code: str, message: str, **details: Any) -> None:
        super().__init__(message, details=details or None)
        self.code = code


@dataclass(frozen=True)
class AgendaItem:
    position: int
    kind: str
    title: str
    rule: str
    facts: list[dict[str, Any]]
    planned_seconds: int
    total: int = 0                         # how many matched before the list was cut to MAX_FACTS


@dataclass(frozen=True)
class Agenda:
    items: list[AgendaItem]
    quiet: list[str] = field(default_factory=list)      # titles of rules that were checked and found nothing


def _days(a: date, b: date) -> int:
    return (a - b).days


def action_state(a: Mapping[str, Any], today: date) -> str:
    """done | late | open | dropped for one action item (see the module doc)."""
    if a.get("outcome") == "dropped":
        return "dropped"
    if a.get("ticket_status") in CLOSED_TICKET or a.get("outcome") == "done":
        return "done"
    due = a.get("due_on")
    return "late" if due is not None and due < today else "open"


def carry_over(previous: Sequence[Mapping[str, Any]], today: date) -> list[dict[str, Any]]:
    """What next week's agenda opens with: last week's actions that are not dropped, each with its state."""
    out = []
    for a in previous:
        if a.get("kind", "action") != "action":
            continue
        state = action_state(a, today)
        if state != "dropped":
            out.append({**a, "state": state})
    return out


def check_outcome(outcome: str, reason: Optional[str]) -> str:
    """The cleaned reason for closing an action as ``outcome``. Late and dropped need one."""
    if outcome not in CLOSE_OUTCOMES:
        raise MeetingError(OUTCOME_UNKNOWN, f"outcome must be one of {list(CLOSE_OUTCOMES)}", outcome=outcome)
    why = " ".join((reason or "").split())[:MAX_TEXT]
    if outcome in ("late", "dropped") and not why:
        raise MeetingError(REASON_REQUIRED, "Say why: a late or dropped action keeps its reason.", outcome=outcome)
    return why


def check_action(kind: str, text: str, *, owner: Optional[tuple[Any, str]], due_on: Optional[date], today: date) -> str:
    """Validate a decision or an action raised in the meeting; returns the cleaned text."""
    if kind not in ("decision", "action"):
        raise MeetingError(KIND_UNKNOWN, "kind must be decision or action", kind=kind)
    clean = " ".join((text or "").split())[:MAX_TEXT]
    if not clean:
        raise MeetingError(TEXT_REQUIRED, "Say what was decided or what has to happen.")
    if kind == "action":
        if owner is None or not str(owner[1]).strip():
            raise MeetingError(OWNER_REQUIRED, "Every action needs one person accountable: pick an owner.")
        if due_on is not None and due_on < today:
            raise MeetingError(DUE_IN_PAST, "The due date is already past.", due_on=due_on.isoformat())
    return clean


def ticket_for_action(meeting: Mapping[str, Any], action: Mapping[str, Any], *, item_title: str = "") -> dict[str, Any]:
    """The ticket an action becomes: the same record as any other, with its owner and due date and a link back."""
    week = meeting["week_start"]
    week_s = week.isoformat() if hasattr(week, "isoformat") else str(week)
    base = {"line": "/lines/{ref}/review", "department": "/departments/{ref}/review", "plant": "/plant/{ref}/review"}[meeting["scope_kind"]]
    href = base.format(ref=meeting["scope_ref"]) + f"?week={week_s}&meeting=1"
    on = f" ({item_title})" if item_title else ""
    return {
        "title": action["text"][:200], "kind": "follow_up", "due_on": action.get("due_on"),
        "description": f"Raised in the weekly review for {meeting['scope_name']}, week of {week_s}{on}.",
        "source": {"kind": "weekly_review", "id": str(meeting.get("id") or ""), "label": f"Weekly review {week_s}", "href": href},
    }


def reorder(current: Sequence[str], wanted: Sequence[str]) -> list[str]:
    """The owner's order: ids named first (known ones only, once each), the rest keep their place at the end."""
    known = set(current)
    seen: set[str] = set()
    head = [i for i in wanted if i in known and not (i in seen or seen.add(i))]
    return head + [i for i in current if i not in seen]


def total_seconds(items: Sequence[AgendaItem]) -> int:
    return sum(i.planned_seconds for i in items)


def _item(kind: str, facts: list[dict[str, Any]], total: int, planned: Optional[int] = None) -> AgendaItem:
    return AgendaItem(0, kind, TITLES[kind], RULES[kind], facts[:MAX_FACTS], planned if planned is not None else PLANNED[kind], total)


def build_agenda(f: Mapping[str, Sequence[Mapping[str, Any]]], *, today: date) -> Agenda:
    found: list[AgendaItem] = []

    carried = carry_over(f.get("last_actions", ()), today)
    if carried:
        found.append(_item("last_actions", [{"id": a.get("id"), "text": a["text"], "owner_name": a.get("owner_name", ""),
                                             "due_on": a.get("due_on"), "state": a["state"], "ticket_number": a.get("ticket_number")}
                                            for a in carried], len(carried), planned=min(PLANNED["last_actions"], 60 * len(carried) + 60)))

    moved = sorted((k for k in f.get("kpis", ()) if k.get("vs_last_points") is not None and abs(k["vs_last_points"]) >= KPI_MOVE_MIN),
                   key=lambda k: (-abs(k["vs_last_points"]), k["key"]))
    if moved:
        top = [{"key": k["key"], "label": k["label"], "value": k.get("value"), "vs_last_points": k["vs_last_points"],
                "target": k.get("target"),
                "gap_to_goal": (k["value"] - k["target"]) if k.get("target") is not None and k.get("value") is not None else None}
               for k in moved[:TOP_KPIS]]
        found.append(_item("kpis", top, len(moved)))

    losses = sorted(f.get("losses", ()), key=lambda x: (-x["minutes"], x["key"]))[:TOP_LOSSES]
    if losses:
        found.append(_item("losses", [{"key": x["key"], "label": x["label"], "minutes": x["minutes"], "stops": x.get("stops", 0)} for x in losses], len(losses)))

    risky = sorted((p for p in f.get("projects", ()) if p.get("health") in ("at_risk", "off_track")),
                   key=lambda p: (0 if p["health"] == "off_track" else 1, p.get("due_date") or date.max, p["id"]))
    if risky:
        found.append(_item("projects", [{"id": p["id"], "title": p["title"], "health": p["health"], "owner": p.get("owner", ""),
                                         "due_date": p.get("due_date"), "reason": p.get("reason", "")} for p in risky], len(risky)))

    over = sorted(((_days(today, t["due_on"]), t) for t in f.get("tickets", ()) if t.get("due_on") is not None and _days(today, t["due_on"]) > OVERDUE_DAYS),
                  key=lambda x: (-x[0], x[1].get("number", "")))
    if over:
        found.append(_item("tickets", [{"id": t["id"], "number": t.get("number", ""), "title": t["title"], "owner": t.get("owner", ""),
                                        "due_on": t["due_on"], "days_overdue": d} for d, t in over], len(over)))

    waiting = sorted((b for b in f.get("book", ()) if b.get("status") == "in_review"), key=lambda b: (b.get("submitted_on") or today, b.get("ref", "")))
    if waiting:
        found.append(_item("book", [{"id": b["id"], "ref": b.get("ref", ""), "title": b["title"], "status": b["status"],
                                     "waiting_days": _days(today, b["submitted_on"]) if b.get("submitted_on") else 0} for b in waiting], len(waiting)))

    items = [AgendaItem(i, x.kind, x.title, x.rule, x.facts, x.planned_seconds, x.total) for i, x in enumerate(found)]
    have = {x.kind for x in items}
    return Agenda(items, [TITLES[k] for k in TITLES if k not in have])


def _mmss(sec: int) -> str:
    return f"{sec // 60}:{sec % 60:02d}"


def summary(meeting: Mapping[str, Any], *, items: Sequence[Mapping[str, Any]], actions: Sequence[Mapping[str, Any]],
            carried: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """The one-page summary: who was there, what was said per item, decisions, actions, last week's carry-over."""
    week = meeting["week_start"]
    week_s = week.isoformat() if hasattr(week, "isoformat") else str(week)
    title = f"Weekly review: {meeting['scope_name']}, week of {week_s}"
    people = [str(a.get("name", "")).strip() for a in meeting.get("attendees", []) if str(a.get("name", "")).strip()]
    shown = [{"title": i["title"], "notes": (i.get("notes") or "").strip(), "spent_seconds": i.get("spent_seconds", 0),
              "planned_seconds": i.get("planned_seconds", 0),
              "over_time": bool(i.get("planned_seconds")) and i.get("spent_seconds", 0) > i["planned_seconds"]}
             for i in items if not i.get("hidden")]
    decisions = [a["text"] for a in actions if a["kind"] == "decision"]
    todo = [{"text": a["text"], "owner_name": a.get("owner_name", ""), "due_on": a.get("due_on"), "ticket_number": a.get("ticket_number")}
            for a in actions if a["kind"] == "action"]
    lines = [title, f"Present: {', '.join(people) if people else 'not recorded'}", ""]
    for i in shown:
        lines.append(f"- {i['title']} ({_mmss(i['spent_seconds'])}){': ' + i['notes'] if i['notes'] else ''}")
    if decisions:
        lines += ["", "Decisions"] + [f"- {d}" for d in decisions]
    if todo:
        lines += ["", "Actions"] + [f"- {a['text']}: {a['owner_name']}" + (f", due {a['due_on']}" if a["due_on"] else "")
                                     + (f" ({a['ticket_number']})" if a.get("ticket_number") else "") for a in todo]
    if carried:
        lines += ["", "From last week"] + [f"- {c['text']}: {c['state']}" + (f" ({c['reason']})" if c.get("reason") else "") for c in carried]
    return {"title": title, "attendees": people, "items": shown, "decisions": decisions, "actions": todo,
            "carried": [dict(c) for c in carried], "text": "\n".join(lines)[:3900]}


__all__ = ["Agenda", "AgendaItem", "CLOSE_OUTCOMES", "MeetingError", "OUTCOMES", "PLANNED", "RULES", "TITLES", "action_state", "build_agenda",
           "carry_over", "check_action", "check_outcome", "reorder", "summary", "ticket_for_action", "total_seconds"]
