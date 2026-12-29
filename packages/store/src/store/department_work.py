"""Department front doors (brief 227, migration 0227): each core department's own work types and queue.

There is no second ticket system: a department request is a ticket (``store.tickets``) plus one ``department_work`` row
that says which kind it is, what its form said and when its SLA runs out. The kind key is also a ticket label, so the
shared ticket list shows it. The rules at the top are pure and deterministic (no database, no AI); the web demo runs the
same ones (apps/web/features/department-work/logic.ts).

SLA: a request is due ``sla_hours`` after it is made (a PPAP item on its own due date). Each further span of the same
length it stays open is another breach; the second breach escalates it to plant leadership, once.
Cause minutes: the minutes of the tagged stop segment (planned stops never count).
Approval of an engineering change: Quality and Production, evaluated with the line book's rules (brief 202); the ticket
cannot close while a team has not approved (brief 200 sign-offs).

Read-only toward PLCs, MES and CMMS: nothing here writes to any of them.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from . import line_book_rules, project_board, projects, routing, tickets
from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .tenants import TenantForbidden
from .walkdowns import uuid7

Person = tuple[UUID, str]

# ---- the catalog ----------------------------------------------------------------------------------------------------

DEPARTMENTS: dict[str, str] = {
    "plant_leadership": "Plant leadership", "production": "Production", "maintenance": "Maintenance and reliability",
    "quality": "Quality", "controls": "Controls and automation", "process_engineering": "Process engineering",
    "continuous_improvement": "Continuous improvement", "npi": "NPI / launch",
}


@dataclass(frozen=True)
class FieldDef:
    key: str
    label: str
    required: bool = True
    type: str = "text"                     # text | date | choice
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Kind:
    key: str
    label: str
    department_key: str
    ticket_kind: str                       # the brief 195 kind the ticket carries
    team: str                              # default team (brief 200), created for the plant when missing
    sla_hours: int
    fields: tuple[FieldDef, ...]


PPAP_STATUSES = ("not_started", "in_progress", "submitted", "approved", "rejected")
IDEA_CATEGORIES = ("safety", "quality", "speed", "waste", "other")
_F = FieldDef

KINDS: dict[str, Kind] = {k.key: k for k in (
    Kind("eng_change", "Engineering change request", "process_engineering", "follow_up", "Engineering", 120,
         (_F("what", "What changes"), _F("why", "Why"), _F("affected", "Affected machines and SOPs"))),
    Kind("standard_work", "Standard work update", "process_engineering", "follow_up", "Engineering", 240,
         (_F("process", "Process or SOP"), _F("change", "What to update"))),
    Kind("cycle_time_study", "Cycle time study", "process_engineering", "follow_up", "Engineering", 336,
         (_F("operation", "Operation"), _F("why", "Why study it"))),
    Kind("ci_idea", "Improvement idea", "continuous_improvement", "improvement", "Continuous improvement", 168,
         (_F("category", "What it helps", type="choice", choices=IDEA_CATEGORIES), _F("idea", "The idea", required=False))),
    Kind("kaizen", "Kaizen event", "continuous_improvement", "improvement", "Continuous improvement", 336,
         (_F("area", "Area"), _F("goal", "Goal"))),
    Kind("a3", "A3 problem solving", "continuous_improvement", "improvement", "Continuous improvement", 336,
         (_F("problem", "Problem"), _F("project_id", "Project", required=False))),
    Kind("npi_issue", "Launch issue", "npi", "follow_up", "NPI", 48,
         (_F("issue", "What is wrong"), _F("product", "Product or launch"))),
    Kind("ppap_item", "PPAP item", "npi", "follow_up", "NPI", 240,
         (_F("element", "PPAP element"), _F("due_on", "Due", type="date"),
          _F("status", "Status", type="choice", choices=PPAP_STATUSES))),
    Kind("gate_review", "Gate review", "npi", "follow_up", "NPI", 168,
         (_F("launch", "Product or launch"), _F("gate", "Gate"))),
    Kind("escalation", "Escalation", "plant_leadership", "follow_up", "Plant leadership", 24,
         (_F("reason", "Why it needs leadership"),)),
)}

#: The ticket kinds that existed before brief 227, labelled with their department. None are added for them.
EXISTING_KIND_DEPARTMENT: dict[str, str] = {
    "work_order": "maintenance", "quality_hold": "quality", "rework": "quality", "controls_check": "controls",
    "follow_up": "production", "improvement": "continuous_improvement",
}
#: SLA of those kinds when the ticket has no due date of its own.
EXISTING_KIND_SLA_HOURS: dict[str, int] = {
    "work_order": 72, "quality_hold": 24, "rework": 72, "controls_check": 72, "follow_up": 168, "improvement": 336,
}
APPROVER_TEAMS = ("Quality", "Production")
CAUSE_DEPARTMENTS = ("quality", "controls", "process_engineering")
MAX_ESCALATIONS_PER_RUN = 100
MAX_STOPS = 2000


def _bad(code: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"department_code": code, **details})


# ---- pure rules (no database) ---------------------------------------------------------------------------------------

def kind_of(kind_key: str) -> Kind:
    k = KINDS.get(kind_key)
    if k is None:
        raise _bad("DEPARTMENT_KIND_UNKNOWN", "That kind of request does not exist.", kind=kind_key)
    return k


def check_department(department_key: str) -> str:
    if department_key not in DEPARTMENTS:
        raise StoreNotFound(f"department {department_key} not found", details={"table": "department"})
    return department_key


def clean_form(kind_key: str, form: Mapping[str, Any]) -> dict[str, str]:
    """The form's own fields, trimmed and checked. Unknown fields are refused; empty optional ones are left out."""
    k = kind_of(kind_key)
    unknown = sorted(set(form) - {f.key for f in k.fields})
    if unknown:
        raise _bad("DEPARTMENT_FIELD_UNKNOWN", f"{k.label} has no field {unknown[0]}.", field=unknown[0])
    out: dict[str, str] = {}
    for f in k.fields:
        v = str(form.get(f.key) or "").strip()
        if not v:
            if f.required:
                raise _bad("DEPARTMENT_FIELD_REQUIRED", f"Fill in: {f.label}.", field=f.key)
            continue
        if len(v) > 1000:
            raise _bad("DEPARTMENT_FIELD_TOO_LONG", f"{f.label} can be up to 1000 characters.", field=f.key)
        if f.type == "choice" and v not in f.choices:
            raise _bad("DEPARTMENT_FIELD_INVALID", f"{f.label} is one of: {', '.join(f.choices)}.", field=f.key)
        if f.type == "date":
            try:
                date.fromisoformat(v)
            except ValueError:
                raise _bad("DEPARTMENT_FIELD_INVALID", f"{f.label} is a date like 2026-01-31.", field=f.key) from None
        out[f.key] = v
    return out


def title_for(kind_key: str, form: Mapping[str, str]) -> str:
    k = kind_of(kind_key)
    if kind_key == "ci_idea":
        head = form.get("idea") or f"{form['category'].capitalize()} idea"
    else:
        head = next((form[f.key] for f in k.fields if f.type == "text" and f.key in form), k.label)
    return f"{k.label}: {head.splitlines()[0]}"[:tickets.MAX_TITLE]


def end_of_day(d: date) -> datetime:
    return datetime.combine(d, time(23, 59, 59), timezone.utc)


def sla_due(kind_key: str, created_at: datetime, form: Mapping[str, str]) -> datetime:
    if kind_key == "ppap_item" and form.get("due_on"):
        return max(end_of_day(date.fromisoformat(form["due_on"])), created_at + timedelta(hours=1))
    return created_at + timedelta(hours=kind_of(kind_key).sla_hours)


def existing_due(ticket_kind: str, created_at: datetime, due_on: Optional[date]) -> datetime:
    """When a brief 195 ticket is due: its own due date, else its kind's SLA."""
    if due_on is not None and end_of_day(due_on) > created_at:
        return end_of_day(due_on)
    return created_at + timedelta(hours=EXISTING_KIND_SLA_HOURS.get(ticket_kind, 168))


def breach_count(created_at: datetime, due_at: datetime, end: datetime) -> int:
    """How many SLA spans have run out. ``end`` is now, or when it was closed. Exactly on time is not a breach."""
    span = due_at - created_at
    if span <= timedelta(0) or end <= due_at:
        return 0
    return math.ceil((end - created_at) / span) - 1


def needs_escalation(created_at: datetime, due_at: datetime, now: datetime) -> bool:
    return breach_count(created_at, due_at, now) >= 2


def segment_minutes(started_at: datetime, ended_at: datetime, split_at: Optional[datetime], segment: int) -> float:
    """Minutes of one part of a stop. Unsplit, the whole stop is part 0."""
    if split_at is None:
        lo, hi = (started_at, ended_at) if segment == 0 else (ended_at, ended_at)
    else:
        mid = min(max(split_at, started_at), ended_at)
        lo, hi = (started_at, mid) if segment == 0 else (mid, ended_at)
    return max(0.0, (hi - lo).total_seconds() / 60)


def cause_totals(tagged: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    """Minutes per department from stop parts: {department_key, planned, started_at, ended_at, split_at, segment}."""
    out = {d: 0.0 for d in CAUSE_DEPARTMENTS}
    for r in tagged:
        if r.get("planned") or r.get("department_key") not in out:
            continue
        out[r["department_key"]] += segment_minutes(r["started_at"], r["ended_at"], r.get("split_at"), int(r["segment"]))
    return {k: round(v, 1) for k, v in out.items()}


def summarise(items: Sequence[Mapping[str, Any]], since: datetime, now: datetime) -> dict[str, Any]:
    """Counts from {kind_key, created_at, due_at, closed_at|None}."""
    by_kind: dict[str, int] = {}
    opened = closed = open_ = breached = 0
    for i in items:
        done = i.get("closed_at")
        if i["created_at"] >= since:
            opened += 1
            by_kind[i["kind_key"]] = by_kind.get(i["kind_key"], 0) + 1
        if done is None:
            open_ += 1
        elif done >= since:
            closed += 1
        if (done is None or done >= since) and breach_count(i["created_at"], i["due_at"], done or now):
            breached += 1
    return {"opened": opened, "closed": closed, "open": open_, "breached": breached, "by_kind": by_kind}


def verified_outcome(status: str, result: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """What a finished project proved, from the downtime check saved on it (rules.impact). Never an estimate."""
    none = {"state": "no_data", "minutes_per_month": None, "savings_per_month": None}
    dt = (result or {}).get("downtime") if status == "done" else None
    if not dt or dt.get("status") != "ok" or dt.get("recovered_minutes_per_month") is None:
        return none
    plant_cost = (dt.get("cost") or {}).get("basis") == "plant"
    return {"state": "verified", "minutes_per_month": dt["recovered_minutes_per_month"],
            "savings_per_month": dt.get("dollars_per_month") if plant_cost else None}


# ---- reading --------------------------------------------------------------------------------------------------------

_WORK = ("w.ticket_id, w.plant_id, w.kind_key, w.department_key, w.details, w.sla_due_at, w.source_ticket_id, w.project_id, "
         "w.author_id, w.author_name, w.created_at")
_CLOSED_AT = ("case when t.status in ('done', 'verified') then coalesce((select max(e.at) from ticket_event e "
              "where e.ticket_id = t.id and e.kind = 'status'), t.updated_at) end as closed_at")


def _now(now: Optional[datetime]) -> datetime:
    return now or datetime.now(timezone.utc)


def _json(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str) else v


def _work(s: TenantSession, ticket_id: UUID) -> Any:
    r = one_or_none(s, f"select {_WORK} from department_work w where w.ticket_id = :id", id=ticket_id)
    if r is None:
        raise StoreNotFound(f"department request {ticket_id} not found", details={"table": "department_work"})
    return r


def _decisions(s: TenantSession, ticket_id: UUID) -> list[dict[str, Any]]:
    return [dict(r._mapping) for r in rows(
        s, "select team_id, team_name, decision, comment, by_name, created_at from department_decision "
           "where ticket_id = :t order by created_at, id", t=ticket_id)]


def _approval(s: TenantSession, work: Any) -> Optional[dict[str, Any]]:
    if work.kind_key != "eng_change":
        return None
    required = _json(work.details).get("approvers") or []
    ev = line_book_rules.evaluate(required, _decisions(s, work.ticket_id))
    return {"state": ev.state, "pending": ev.pending, "source": line_book_rules.RULES_SOURCE,
            "teams": [{"team_id": UUID(t.team_id), "name": t.name, "state": t.state, "by_name": t.by_name,
                       "comment": t.comment} for t in ev.teams]}


def get(s: TenantSession, ticket_id: UUID, *, now: Optional[datetime] = None) -> dict[str, Any]:
    """One department request: its ticket, form, SLA, approval and (for an idea) what came of it."""
    w = _work(s, ticket_id)
    t = tickets.get(s, ticket_id)
    closed_at = None
    if t["status"] in tickets.CLOSED:
        closed_at = max((e["at"] for e in t["events"] if e["kind"] == "status"), default=t["updated_at"])
    outcome = None
    if w.project_id is not None:
        p = projects.get(s, w.project_id)
        outcome = {"project_id": p.id, "project_status": p.status, **verified_outcome(p.status, p.result)}
    return {"ticket": t, **_item(w, t["created_at"], closed_at, _now(now)), "approval": _approval(s, w), "outcome": outcome}


def _item(w: Any, created_at: datetime, closed_at: Optional[datetime], now: datetime) -> dict[str, Any]:
    details = {k: v for k, v in _json(w.details).items() if k != "approvers"}
    return {"kind_key": w.kind_key, "department_key": w.department_key, "details": details, "sla_due_at": w.sla_due_at,
            "breaches": breach_count(created_at, w.sla_due_at, closed_at or now),
            "age_hours": int(((closed_at or now) - created_at).total_seconds() // 3600),
            "source_ticket_id": w.source_ticket_id, "project_id": w.project_id, "author_name": w.author_name}


def _scope(department_key: str) -> tuple[str, dict[str, Any]]:
    kinds = [k for k, d in EXISTING_KIND_DEPARTMENT.items() if d == department_key]
    return ("(w.department_key = :dept or (w.ticket_id is null and t.kind = any(:kinds)))",
            {"dept": department_key, "kinds": kinds})


def queue(s: TenantSession, department_key: str, plant_id: UUID, *, cursor: Optional[str] = None,
          limit: Optional[int] = None, now: Optional[datetime] = None) -> Page[dict[str, Any]]:
    """The department's open work, oldest first: its own requests and, for existing kinds, their tickets."""
    check_department(department_key)
    n, when = clamp_limit(limit), _now(now)
    where, p = _scope(department_key)
    after = decode_cursor("department_work", cursor)
    p.update(plant=plant_id, lim=n + 1, after=int(after[0]) if after else 0)
    got = rows(s, f"select {tickets._COLS}, w.kind_key, w.department_key, w.details, w.sla_due_at, w.source_ticket_id, "
                  "w.project_id as work_project_id, w.author_name "
                  "from ticket t left join department_work w on w.ticket_id = t.id "
                  f"where t.plant_id = :plant and t.status not in ('done', 'verified') and t.number > :after and {where} "
                  "order by t.number limit :lim", **p)
    items = []
    for r in got[:n]:
        t = tickets._ticket(r)
        if t["kind_key"] is None:
            due = existing_due(t["kind"], t["created_at"], t["due_on"])
            extra = {"kind_key": t["kind"], "department_key": department_key, "details": {}, "sla_due_at": due,
                     "source_ticket_id": None, "project_id": t["project_id"], "author_name": t["created_by_name"]}
        else:
            extra = {"kind_key": t["kind_key"], "department_key": t["department_key"],
                     "details": {k: v for k, v in _json(t["details"]).items() if k != "approvers"},
                     "sla_due_at": t["sla_due_at"], "source_ticket_id": t["source_ticket_id"],
                     "project_id": t["work_project_id"], "author_name": t["author_name"]}
        items.append({"ticket": t, **extra, "breaches": breach_count(t["created_at"], extra["sla_due_at"], when),
                      "age_hours": int((when - t["created_at"]).total_seconds() // 3600)})
    nxt = encode_cursor("department_work", [items[-1]["ticket"]["number"]]) if len(got) > n else None
    return Page(items=items, next_cursor=nxt)


# ---- writing --------------------------------------------------------------------------------------------------------

def _team(s: TenantSession, plant_id: UUID, name: str) -> Mapping[str, Any]:
    """The plant's team of that name (brief 200), added empty when the plant does not have it yet."""
    def find() -> Optional[Mapping[str, Any]]:
        return next((t for t in routing.config(s, plant_id)["teams"] if t["name"].lower() == name.lower()), None)

    team = find()
    if team is None:
        routing.save_team(s, plant_id, name=name)
        team = find()
    assert team is not None
    return team


def create(s: TenantSession, plant_id: UUID, kind_key: str, form: Mapping[str, Any], by: Person, *,
           owner: Optional[Person] = None, line_id: Optional[UUID] = None, machine_id: Optional[UUID] = None,
           source_ticket_id: Optional[UUID] = None, now: Optional[datetime] = None) -> dict[str, Any]:
    """Make a department request. The owner is the one given, else the default team's lead, else whoever asked."""
    k, clean = kind_of(kind_key), clean_form(kind_key, form)
    project_id = None
    if clean.get("project_id"):
        try:
            project_id = projects.get(s, UUID(clean["project_id"])).id
        except ValueError:
            raise _bad("DEPARTMENT_FIELD_INVALID", "Pick a project from the list.", field="project_id") from None
    source = None
    if source_ticket_id is not None:
        source = tickets.get(s, source_ticket_id)          # not visible to the caller: a 404
        if source["plant_id"] != plant_id:
            raise _bad("DEPARTMENT_SOURCE_PLANT", "That ticket is in another plant.")
        if kind_key == "escalation":
            dup = one_or_none(s, "select ticket_id from department_work where kind_key = 'escalation' and source_ticket_id = :i",
                              i=source_ticket_id)
            if dup is not None:
                return get(s, dup.ticket_id, now=now)
    team = _team(s, plant_id, k.team)
    lead = (team["lead_id"], team.get("lead_name") or k.team) if team.get("lead_id") else None
    when = _now(now)
    due = sla_due(kind_key, when, clean)
    description = "\n".join(f"{f.label}: {clean[f.key]}" for f in k.fields if f.key in clean and f.key != "project_id")
    t = tickets.create(
        s, plant_id, title=title_for(kind_key, clean), by=by, owner=owner or lead or by, description=description,
        kind=k.ticket_kind, team=team["name"], labels=[kind_key], line_id=line_id, machine_id=machine_id,
        due_on=due.date(), priority="high" if kind_key == "escalation" else "normal", source_label=k.label)
    details: dict[str, Any] = dict(clean)
    if kind_key == "eng_change":
        teams = [_team(s, plant_id, n) for n in APPROVER_TEAMS]
        details["approvers"] = [{"team_id": str(x["id"]), "name": x["name"]} for x in teams]
        for x in teams:
            routing.request_signoff(s, t["id"], x["id"], "Approve the engineering change", by)
    execute(s, "insert into department_work (ticket_id, tenant_id, plant_id, kind_key, department_key, details, sla_due_at, "
               "source_ticket_id, author_id, author_name, created_at) values (:id, :t, :p, :k, :d, cast(:j as jsonb), :due, "
               ":src, :u, :un, :now)", id=t["id"], t=s.tenant_id, p=plant_id, k=kind_key, d=k.department_key,
            j=json.dumps(details), due=due, src=source_ticket_id, u=by[0], un=by[1], now=when)
    if source is not None:
        tickets.add_link(s, t["id"], by, kind="caused_by", target="ticket", ref=str(source_ticket_id),
                         label=f"#{source['number']} {source['title']}", href=f"/tickets/{source_ticket_id}")
    if project_id is not None:
        _attach(s, t["id"], project_id)
    return get(s, t["id"], now=now)


def _attach(s: TenantSession, ticket_id: UUID, project_id: UUID) -> None:
    project_board.add_tickets(s, project_id, [ticket_id])
    execute(s, "update department_work set project_id = :p where ticket_id = :t", p=project_id, t=ticket_id)


def set_ppap_status(s: TenantSession, ticket_id: UUID, status: str, by: Person) -> dict[str, Any]:
    w = _work(s, ticket_id)
    if w.kind_key != "ppap_item" or status not in PPAP_STATUSES:
        raise _bad("DEPARTMENT_FIELD_INVALID", f"A PPAP item's status is one of: {', '.join(PPAP_STATUSES)}.")
    execute(s, "update department_work set details = jsonb_set(details, '{status}', to_jsonb(cast(:v as text))) "
               "where ticket_id = :t", v=status, t=ticket_id)
    tickets.add_comment(s, ticket_id, by, f"PPAP status: {status.replace('_', ' ')}")
    return get(s, ticket_id)


def decide(s: TenantSession, ticket_id: UUID, team_id: UUID, decision: str, by: Person, *, comment: str = "") -> dict[str, Any]:
    """Quality or Production answers an engineering change, under the line book's rules (brief 202)."""
    w = _work(s, ticket_id)
    approval = _approval(s, w)
    if approval is None:
        raise _bad("DEPARTMENT_NOT_APPROVABLE", "Only an engineering change request is approved this way.")
    if approval["state"] in ("approved", "rejected"):
        raise StoreInvalidTransition(f"This change is already {approval['state']}.",
                                     details={"department_code": "DEPARTMENT_DECIDED"})
    if decision not in line_book_rules.DECISIONS:
        raise _bad("DEPARTMENT_FIELD_INVALID", "Decide with approve, reject or changes.")
    team = next((t for t in approval["teams"] if t["team_id"] == team_id), None)
    if team is None:
        raise _bad("DEPARTMENT_NOT_AN_APPROVER", "That team does not approve this change.")
    comment = (comment or "").strip()[:1000]
    if decision != "approve" and not comment:
        raise _bad("DEPARTMENT_REASON_REQUIRED", "Give the reason (reject) or say what to change (changes).")
    members = {r.user_id for r in rows(s, "select user_id from team_member where team_id = :t", t=team_id)}
    lead = one_or_none(s, "select lead_id from team where id = :t", t=team_id)
    if lead is not None and lead.lead_id:
        members.add(lead.lead_id)
    admin = routing.is_admin(s)
    why = line_book_rules.can_decide(user_id=str(by[0]), requester_id=str(w.author_id) if w.author_id else None,
                                     is_lead_or_member=by[0] in members, team_has_people=bool(members), is_admin=admin)
    if why is not None:
        raise TenantForbidden(why, details={"department_code": "DEPARTMENT_NOT_AN_APPROVER"})
    execute(s, "insert into department_decision (id, tenant_id, ticket_id, team_id, team_name, decision, comment, by_id, by_name) "
               "values (:id, :t, :tk, :tm, :tn, :d, :c, :u, :n)", id=uuid7(), t=s.tenant_id, tk=ticket_id, tm=team_id,
            tn=team["name"], d=decision, c=comment or None, u=by[0], n=by[1])
    verb = {"approve": "approved", "reject": "rejected", "changes": "asked for changes"}[decision]
    tickets.add_comment(s, ticket_id, by, f"{team['name']} {verb}" + (f": {comment}" if comment else ""))
    pending = routing.open_signoffs(s, ticket_id)
    if decision == "approve":
        for so in pending:
            if so["team_id"] == team_id:
                routing.release_signoff(s, so["id"], by, admin=admin)
    elif decision == "reject":            # the request is over: nothing is left to sign, and it closes as won't fix
        for so in pending:
            routing.release_signoff(s, so["id"], by, admin=True)
        tickets.set_status(s, ticket_id, by, "done", close_reason="wont_fix")
    return get(s, ticket_id)


def idea_to_project(s: TenantSession, ticket_id: UUID, by: Person, *, line_id: Optional[UUID] = None) -> dict[str, Any]:
    """One click: an idea becomes a project (brief 201) on its line. The author stays credited. Twice does nothing."""
    w = _work(s, ticket_id)
    if w.kind_key != "ci_idea":
        raise _bad("DEPARTMENT_NOT_AN_IDEA", "Only an improvement idea becomes a project here.")
    if w.project_id is not None:
        return get(s, ticket_id)
    t = tickets.get(s, ticket_id)
    line = line_id or t["line_id"]
    if line is None:
        raise _bad("DEPARTMENT_LINE_REQUIRED", "Pick the line the project is on.")
    title = t["title"].removeprefix(f"{KINDS['ci_idea'].label}: ")
    p = projects.create(s, line, title=title[:200], kind="improvement", owner_name=by[1], owner_id=by[0], status="planned",
                        description=f"Idea by {w.author_name} (ticket #{t['number']}).\n{t['description']}"[:4000])
    projects.add_update(s, p.id, "note", f"Idea by {w.author_name} (ticket #{t['number']}).")
    _attach(s, ticket_id, p.id)
    return get(s, ticket_id)


def escalate_due(s: TenantSession, plant_id: UUID, by: Person, *, now: Optional[datetime] = None) -> list[dict[str, Any]]:
    """Escalate every open ticket that has breached its SLA twice. Safe to run often: one escalation per ticket.
    Restricted tickets are left out, so their titles never reach a list everyone reads."""
    when = _now(now)
    got = rows(s, "select t.id, t.number, t.title, t.kind, t.due_on, t.created_at, t.line_id, t.machine_id, w.sla_due_at "
                  "from ticket t left join department_work w on w.ticket_id = t.id "
                  "where t.plant_id = :p and t.status not in ('done', 'verified') and not t.restricted "
                  "and (w.kind_key is null or w.kind_key <> 'escalation') and not exists (select 1 from department_work x "
                  "where x.source_ticket_id = t.id and x.kind_key = 'escalation') order by t.number", p=plant_id)
    out: list[dict[str, Any]] = []
    for r in got:
        due = r.sla_due_at or existing_due(r.kind, r.created_at, r.due_on)
        if not needs_escalation(r.created_at, due, when):
            continue
        reason = f"#{r.number} has breached its SLA twice (due {due.date().isoformat()})."
        out.append(create(s, plant_id, "escalation", {"reason": reason}, by, line_id=r.line_id, machine_id=r.machine_id,
                          source_ticket_id=r.id, now=now))
        if len(out) >= MAX_ESCALATIONS_PER_RUN:
            break
    return out


# ---- stop causes ----------------------------------------------------------------------------------------------------

_STOPS = ("from downtime_counted e left join machine m on m.id = e.machine_id "
          "join line l on l.id = coalesce(e.line_id, m.line_id) "
          "left join lateral (select split_at from stop_split x where x.stop_id = e.id order by created_at desc limit 1) sp on true")
_CAUSES = ("(select distinct on (stop_id, segment) stop_id, segment, department_key from stop_cause "
           "order by stop_id, segment, created_at desc) c")


def stops(s: TenantSession, plant_id: UUID, *, since: datetime, limit: Optional[int] = None) -> list[dict[str, Any]]:
    """Unplanned stops of the plant since ``since``, newest first, each part with its minutes and tagged cause."""
    got = rows(s, f"select e.id, e.started_at, e.ended_at, e.reason_text, e.reason_code, l.name as line_name, "
                  f"m.name as machine_name, e.machine_id, l.id as line_id, sp.split_at, c.segment, c.department_key {_STOPS} "
                  f"left join {_CAUSES} on c.stop_id = e.id "
                  "where l.plant_id = :p and not e.planned and e.started_at >= :since order by e.started_at desc, e.id limit :n",
               p=plant_id, since=since, n=clamp_limit(limit))
    out: dict[tuple[UUID, int], dict[str, Any]] = {}
    for r in got:
        for seg in (0, 1) if r.split_at is not None else (0,):
            part = out.setdefault((r.id, seg), {
                "stop_id": r.id, "segment": seg, "started_at": r.started_at, "line_name": r.line_name,
                "machine_name": r.machine_name, "line_id": r.line_id, "machine_id": r.machine_id, "reason": r.reason_text or r.reason_code, "department_key": None,
                "minutes": round(segment_minutes(r.started_at, r.ended_at, r.split_at, seg), 1)})
            if r.segment == seg:
                part["department_key"] = r.department_key
    return list(out.values())


def tag_stop(s: TenantSession, stop_id: UUID, department_key: Optional[str], by: Person, *, segment: int = 0) -> None:
    """Say which department caused a stop (or part of it); None clears the tag. History is kept."""
    if department_key is not None and department_key not in CAUSE_DEPARTMENTS:
        raise _bad("DEPARTMENT_CAUSE_UNKNOWN", "A stop is tagged to quality, controls or process engineering.")
    if segment not in (0, 1):
        raise _bad("DEPARTMENT_FIELD_INVALID", "A stop has part 0, or parts 0 and 1 when split.")
    if one_or_none(s, "select 1 as x from downtime_event where id = :i", i=stop_id) is None:
        raise StoreNotFound(f"stop {stop_id} not found", details={"table": "downtime_event"})
    if segment == 1 and one_or_none(s, "select 1 as x from stop_split where stop_id = :i limit 1", i=stop_id) is None:
        raise _bad("DEPARTMENT_FIELD_INVALID", "That stop is not split.")
    execute(s, "insert into stop_cause (id, tenant_id, stop_id, segment, department_key, tagged_by, tagged_by_name) "
               "values (:id, :t, :s, :g, :d, :u, :n)", id=uuid7(), t=s.tenant_id, s=stop_id, g=segment, d=department_key,
            u=by[0], n=by[1])


def cause_minutes(s: TenantSession, plant_id: UUID, since: datetime) -> dict[str, float]:
    """Stop minutes per department since ``since``: each tagged part's own minutes."""
    got = rows(s, f"select e.started_at, e.ended_at, e.planned, sp.split_at, c.segment, c.department_key {_STOPS} "
                  f"join {_CAUSES} on c.stop_id = e.id where l.plant_id = :p and e.started_at >= :since "
                  "and c.department_key is not null", p=plant_id, since=since)
    return cause_totals([dict(r._mapping) for r in got])


def work_counts(s: TenantSession, department_key: str, plant_id: UUID, since: datetime, *,
                now: Optional[datetime] = None) -> dict[str, Any]:
    """What brief 224 reads: requests opened, closed, open and breached since ``since``, and the stop minutes tagged to
    this department. Restricted tickets the caller may not open are not counted (row-level security)."""
    check_department(department_key)
    where, p = _scope(department_key)
    got = rows(s, f"select coalesce(w.kind_key, t.kind) as kind_key, t.created_at, t.due_on, t.kind, w.sla_due_at, {_CLOSED_AT} "
                  "from ticket t left join department_work w on w.ticket_id = t.id where t.plant_id = :plant "
                  f"and {where} and (t.status not in ('done', 'verified') or t.updated_at >= :since or t.created_at >= :since)",
               plant=plant_id, since=since, **p)
    items = [{"kind_key": r.kind_key, "created_at": r.created_at, "closed_at": r.closed_at,
              "due_at": r.sla_due_at or existing_due(r.kind, r.created_at, r.due_on)} for r in got]
    return {"department_key": department_key, **summarise(items, since, _now(now)),
            "cause_minutes": cause_minutes(s, plant_id, since).get(department_key, 0.0)}
