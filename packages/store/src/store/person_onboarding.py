"""Onboard every person in 15 minutes, by department (brief 228, migration 0228).

The rules at the top are pure (no database): which steps a person gets and in what order, skip and resume, when a nudge
is due (at most two), the funnel counts and the invite wording. The functions below read and write Postgres.

Step 3 ("one real action") is proven by the plant's own records where one exists (a stop reason, a closed work order, a
quality hold, an SOP change...). Only a review, a data fix and a try on the sample line are confirmed by the person.
Nothing here edits the org chart (223 owns it): a wrong patch becomes a change request. Read-only toward PLCs, MES and
CMMS. No AI.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping, Optional, Sequence
from uuid import UUID

from . import org as store_org
from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreNotFound
from .permissions import require_admin
from .session import TenantSession
from .walkdowns import uuid7

# ---- the catalog --------------------------------------------------------------------------------------------------------

STEPS: tuple[tuple[str, str], ...] = (
    ("sign_in", "Sign in"), ("patch", "Confirm your patch"), ("action", "One real action"),
    ("numbers", "Your numbers"), ("goals", "Agree goals"),
)
STEP_KEYS = tuple(k for k, _ in STEPS)


@dataclass(frozen=True)
class Action:
    title: str
    body: str
    cta: str
    confirm: Optional[str] = None      # set: the person confirms it (no record proves it); the button's words
    phone: bool = False                # the whole flow must work on the floor phone (brief 205)


ACTIONS: dict[str, Action] = {
    "plant_leadership": Action("Review one department's goals",
                               "Open one department, look at its goals and what is slipping.",
                               "Open departments", confirm="I reviewed this department's goals"),
    "production": Action("Tag reasons on today's untagged stops",
                         "Give each of today's stops a reason, two taps each.", "Tag stops", phone=True),
    "maintenance": Action("Close a work order from the phone",
                          "Pick an open work order, note what fixed it and close it.", "Open work orders", phone=True),
    "quality": Action("Log or release a hold", "Put suspect product on hold, or release one that is cleared.",
                      "Open holds", phone=True),
    "controls": Action("Open data health and fix one gap",
                       "Find a signal that cannot be trusted and fix its cause in the source.",
                       "Open data health", confirm="I fixed this gap"),
    "process_engineering": Action("Review an SOP or open an engineering change",
                                  "Review one SOP, or open an engineering change for something that should change.",
                                  "Open process work"),
    "continuous_improvement": Action("Turn one idea into a project",
                                     "Pick an idea from the queue and make it a project; its author stays credited.",
                                     "Open ideas"),
    "npi": Action("Start a launch from the APQP / PPAP template",
                  "Name the product: the gate review and the 18 PPAP items are made for you.", "Start a launch"),
}

# ---- step order, skip and resume ----------------------------------------------------------------------------------------


def steps_for(department_key: Optional[str], *, goals_waiting: int = 0, goals_answered: bool = False) -> list[str]:
    """At most five, in this order. No department: no action step. No proposed goals: no goals step, and nothing shown."""
    out = ["sign_in", "patch"]
    if department_key in ACTIONS:
        out.append("action")
    out.append("numbers")
    if goals_waiting or goals_answered:
        out.append("goals")
    return out


def flow(steps: Sequence[str], done: Iterable[str], skipped: Iterable[str]) -> list[dict[str, str]]:
    """Each step is done, skipped, current or todo. Current is the first one neither done nor skipped (resume here)."""
    done, skipped = set(done), set(skipped)
    out, current = [], False
    for key in steps:
        if key in done:
            status = "done"
        elif key in skipped:
            status = "skipped"
        elif not current:
            status, current = "current", True
        else:
            status = "todo"
        out.append({"key": key, "label": dict(STEPS)[key], "status": status})
    return out


def current_step(steps: Sequence[Mapping[str, str]]) -> Optional[str]:
    return next((s["key"] for s in steps if s["status"] == "current"), None)


# ---- nudges and the funnel ----------------------------------------------------------------------------------------------

NUDGE_AFTER = timedelta(days=2)
MAX_NUDGES = 2


def nudge_due(signed_in_at: Optional[datetime], step3_done_at: Optional[datetime], nudges_sent: int,
              last_nudge_at: Optional[datetime], now: datetime) -> bool:
    """Two days after sign-in without step 3, and two days after the first nudge. Never more than two."""
    if signed_in_at is None or step3_done_at is not None or nudges_sent >= MAX_NUDGES:
        return False
    return now - (last_nudge_at or signed_in_at) >= NUDGE_AFTER


def within_day(signed_in_at: Optional[datetime], step3_done_at: Optional[datetime]) -> bool:
    return bool(signed_in_at and step3_done_at and step3_done_at - signed_in_at <= timedelta(hours=24))


def funnel_counts(people: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Per department: invited, signed in, did step 3, and did it within 24 hours (the activation measure).

    Counts only, never a name. A person who is already in counts as invited."""
    out = {k: {"department_key": k, "name": n, "invited": 0, "signed_in": 0, "step3": 0, "step3_24h": 0}
           for k, n in store_org.DEPARTMENTS}
    for p in people:
        row = out.get(p.get("department_key"))
        if row is None:
            continue
        signed, done = p.get("signed_in_at"), p.get("step3_done_at")
        row["invited"] += bool(p.get("invited_at") or signed)
        row["signed_in"] += bool(signed)
        row["step3"] += bool(done)
        row["step3_24h"] += within_day(signed, done)
    return list(out.values())


# ---- invite wording -----------------------------------------------------------------------------------------------------

_ROLE_WORDS = {"line": "line owner of {}", "machine": "owner of machine {}", "area": "owner of area {}",
               "process": "owner of process {}", "launch": "launch lead for {}", "team": "a member of team {}"}


def invite_reason(inviter: str, title: str, department: Optional[str], owned: Sequence[tuple[str, str]]) -> str:
    """"Maria added you as line owner of Filler line 1". ``owned`` is (kind, name), most specific first."""
    for kind in _ROLE_WORDS:
        for k, label in owned:
            if k == kind:
                return f"{inviter} added you as {_ROLE_WORDS[kind].format(label)}"[:300]
    where = f" in {department}" if department else ""
    return f"{inviter} added you as {title}{where}"[:300]


def persona_for(department_key: Optional[str]) -> str:
    """Which role preset (brief 221: the sidebar's defaults) a department starts with."""
    return {"plant_leadership": "manager", "maintenance": "maintenance", "quality": "quality",
            "controls": "controls"}.get(department_key or "", "engineer")


# ---- templates ----------------------------------------------------------------------------------------------------------

PPAP_ELEMENTS = (                                        # AIAG Production Part Approval Process, 4th edition
    "Design records", "Authorized engineering change documents", "Customer engineering approval", "Design FMEA",
    "Process flow diagram", "Process FMEA", "Control plan", "Measurement system analysis studies",
    "Dimensional results", "Material and performance test results", "Initial process studies",
    "Qualified laboratory documentation", "Appearance approval report", "Sample production parts", "Master sample",
    "Checking aids", "Customer-specific requirements", "Part submission warrant (PSW)",
)
APQP_PHASES = (                                          # AIAG Advanced Product Quality Planning
    "Plan and define the program", "Product design and development", "Process design and development",
    "Product and process validation", "Feedback, assessment and corrective action",
)


def _t(key: str, department: str, title: str, *sections: tuple[str, Sequence[str]]) -> dict[str, Any]:
    return {"key": key, "department_key": department, "title": title,
            "sections": [{"title": s, "items": list(items)} for s, items in sections]}


TEMPLATES: tuple[dict[str, Any], ...] = (
    _t("shift_handover", "production", "Shift handover",
       ("Safety", ["Any injury or near miss", "Guards and e-stops checked"]),
       ("Line", ["Stops still open and their reasons", "Product on hold", "Changeover state"]),
       ("Next shift", ["What to watch", "Who to call"])),
    _t("pm_by_usage", "maintenance", "PM by usage",
       ("Set up", ["Machine", "Usage counter (cycles or run hours)", "Interval", "Who does it"]),
       ("Each PM", ["Check list", "Parts to have ready", "Note what was found"])),
    _t("hold_and_rework", "quality", "Hold and rework flow",
       ("Hold", ["What, how much and where", "Why", "Tag the product"]),
       ("Decide", ["Use as is, rework or scrap", "Who approves"]),
       ("Release", ["Rework verified", "Hold released and by whom"])),
    _t("connection_checklist", "controls", "Connection checklist",
       ("Before", ["IT has approved the read-only connection", "Source address and port"]),
       ("Check", ["Signals map to the right machine", "Clock is in step", "Bad quality and gaps reviewed"]),
       ("After", ["Who is told when it stops"])),
    _t("engineering_change", "process_engineering", "Engineering change",
       ("Change", ["What changes", "Why", "Affected machines and SOPs"]),
       ("Approve", ["Quality approves", "Production approves"]),
       ("Close", ["SOPs updated", "Operators trained"])),
    _t("a3_kaizen", "continuous_improvement", "A3 and kaizen",
       ("A3", ["Background", "Current state", "Target", "Root cause", "Countermeasures", "Follow-up"]),
       ("Kaizen", ["Area and goal", "Team and dates", "Before and after measure"])),
    _t("launch_apqp_ppap", "npi", "Launch: APQP phases and PPAP",
       ("APQP phases", APQP_PHASES), ("PPAP elements", PPAP_ELEMENTS)),
)
MAX_SECTIONS, MAX_ITEMS = 12, 60


def clean_sections(sections: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for sec in sections:
        title = str(sec.get("title", "")).strip()
        items = [s for i in sec.get("items", []) if (s := str(i).strip())]
        if not 1 <= len(title) <= 120 or len(items) > MAX_ITEMS or any(len(i) > 200 for i in items):
            raise StoreInvalidInput("A section has a title and up to 60 short items", details={"field": "sections"})
        out.append({"title": title, "items": items})
    if not 1 <= len(out) <= MAX_SECTIONS:
        raise StoreInvalidInput("A template has 1 to 12 sections", details={"field": "sections"})
    return out


def templates(s: TenantSession, plant_id: UUID) -> list[dict[str, Any]]:
    """The plant's templates, seeded on first read. Later edits are never overwritten."""
    require_visible(s, "plant", plant_id)
    for t in TEMPLATES:
        execute(s, "insert into onboarding_template (tenant_id, plant_id, key, department_key, title, sections) values "
                   "(:t, :p, :k, :d, :ti, cast(:j as jsonb)) on conflict do nothing", t=s.tenant_id, p=plant_id,
                k=t["key"], d=t["department_key"], ti=t["title"], j=json.dumps(t["sections"]))
    order = [t["key"] for t in TEMPLATES]
    got = rows(s, "select key, department_key, title, sections from onboarding_template where tenant_id = :t "
                  "and plant_id = :p", t=s.tenant_id, p=plant_id)
    return sorted(({"key": r.key, "department_key": r.department_key, "title": r.title, "sections": r.sections}
                   for r in got), key=lambda x: order.index(x["key"]) if x["key"] in order else 99)


def save_template(s: TenantSession, plant_id: UUID, key: str, title: str,
                  sections: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Admins, or the champion of the template's department in that plant."""
    current = next((t for t in templates(s, plant_id) if t["key"] == key), None)
    if current is None:
        raise StoreNotFound(f"template {key} not found")
    champion = one_or_none(s, "select 1 as x from onboarding_champion where tenant_id = :t and plant_id = :p and "
                              "department_key = :d and person_id = :u", t=s.tenant_id, p=plant_id,
                           d=current["department_key"], u=s.user_id)
    if champion is None:
        require_admin(s, "edit department templates")
    title = (title or "").strip()
    if not 1 <= len(title) <= 120:
        raise StoreInvalidInput("A title is 1 to 120 characters", details={"field": "title"})
    clean = clean_sections(sections)
    execute(s, "update onboarding_template set title = :ti, sections = cast(:j as jsonb), updated_at = now(), "
               "updated_by = :u where tenant_id = :t and plant_id = :p and key = :k", ti=title, j=json.dumps(clean),
            u=s.user_id, t=s.tenant_id, p=plant_id, k=key)
    return {**current, "title": title, "sections": clean}


# ---- people ---------------------------------------------------------------------------------------------------------------

def _now(now: Optional[datetime]) -> datetime:
    return now or datetime.now(timezone.utc)


def _ensure(s: TenantSession, person_id: str) -> None:
    execute(s, "insert into onboarding_person (tenant_id, person_id) values (:t, :p) on conflict do nothing",
            t=s.tenant_id, p=UUID(str(person_id)))


def record(s: TenantSession, person_id: str) -> Optional[dict[str, Any]]:
    r = one_or_none(s, "select * from onboarding_person where tenant_id = :t and person_id = :p",
                    t=s.tenant_id, p=UUID(str(person_id)))
    return dict(r._mapping) if r else None


def sign_in(s: TenantSession, *, now: Optional[datetime] = None) -> dict[str, Any]:
    """The signed-in person opens the welcome flow. Empty when they are not in the org chart yet (an admin adds them)."""
    if one_or_none(s, "select 1 as x from org_person where tenant_id = :t and id = :i", t=s.tenant_id, i=s.user_id) is None:
        return {}
    _ensure(s, str(s.user_id))
    execute(s, "update onboarding_person set signed_in_at = coalesce(signed_in_at, :n) where tenant_id = :t and "
               "person_id = :p", n=_now(now), t=s.tenant_id, p=s.user_id)
    return record(s, str(s.user_id)) or {}


def confirm_patch(s: TenantSession, *, now: Optional[datetime] = None) -> None:
    _ensure(s, str(s.user_id))
    execute(s, "update onboarding_person set confirmed_at = coalesce(confirmed_at, :n), "
               "skipped = array_remove(skipped, 'patch') where tenant_id = :t and person_id = :p",
            n=_now(now), t=s.tenant_id, p=s.user_id)


def see_numbers(s: TenantSession, *, now: Optional[datetime] = None) -> None:
    _ensure(s, str(s.user_id))
    execute(s, "update onboarding_person set numbers_seen_at = coalesce(numbers_seen_at, :n), "
               "skipped = array_remove(skipped, 'numbers') where tenant_id = :t and person_id = :p",
            n=_now(now), t=s.tenant_id, p=s.user_id)


def set_skipped(s: TenantSession, step: str, skipped: bool) -> None:
    if step not in STEP_KEYS or step == "sign_in":
        raise StoreInvalidInput("Unknown step", details={"field": "step"})
    _ensure(s, str(s.user_id))
    execute(s, "update onboarding_person set skipped = case when :on then array_append(array_remove(skipped, :s), :s) "
               "else array_remove(skipped, :s) end where tenant_id = :t and person_id = :p",
            on=skipped, s=step, t=s.tenant_id, p=s.user_id)


def mark_step3(s: TenantSession, person_id: str, *, sample: bool = False, note: Optional[str] = None,
               at: Optional[datetime] = None) -> None:
    """Once: the first time counts, so the 24-hour measure is stable."""
    _ensure(s, person_id)
    execute(s, "update onboarding_person set step3_done_at = :n, step3_sample = :sa, step3_note = :no where "
               "tenant_id = :t and person_id = :p and step3_done_at is null", n=_now(at), sa=sample,
            no=(note or None) and note[:500], t=s.tenant_id, p=UUID(str(person_id)))


# ---- step 3, proven by the plant's records ------------------------------------------------------------------------------

_WORK_ORDER_CLOSED = ("select min(e.at) as at from ticket_event e join ticket k on k.id = e.ticket_id where "
                      "e.tenant_id = :t and e.by_user = :u and e.at >= :since and e.kind = 'status' and "
                      "k.kind = 'work_order' and k.status in ('done', 'verified')")
EVIDENCE: dict[str, tuple[str, ...]] = {
    "production": ("select min(created_at) as at from stop_reason where tenant_id = :t and assigned_by = :u "
                   "and created_at >= :since",),
    "maintenance": (_WORK_ORDER_CLOSED,),
    "quality": (
        "select min(created_at) as at from ticket where tenant_id = :t and created_by = :u and created_at >= :since "
        "and kind = 'quality_hold'",
        "select min(e.at) as at from ticket_event e join ticket k on k.id = e.ticket_id where e.tenant_id = :t "
        "and e.by_user = :u and e.at >= :since and e.kind = 'status' and k.kind = 'quality_hold'",
    ),
    "controls": (
        "select min(e.at) as at from ticket_event e join ticket k on k.id = e.ticket_id where e.tenant_id = :t "
        "and e.by_user = :u and e.at >= :since and e.kind = 'status' and k.kind = 'controls_check' "
        "and k.status in ('done', 'verified')",
    ),
    "process_engineering": (
        "select min(changed_at) as at from sop_revision where tenant_id = :t and changed_by = :u and changed_at >= :since",
        "select min(created_at) as at from department_work where tenant_id = :t and author_id = :u "
        "and kind_key = 'eng_change' and created_at >= :since",
    ),
    "continuous_improvement": (
        "select min(e.at) as at from department_work w join ticket_event e on e.ticket_id = w.ticket_id "
        "where w.tenant_id = :t and w.kind_key = 'ci_idea' and w.project_id is not null and e.by_user = :u "
        "and e.at >= :since",
    ),
    "npi": ("select min(created_at) as at from department_work where tenant_id = :t and author_id = :u "
            "and kind_key in ('ppap_item', 'gate_review') and created_at >= :since",),
}


def refresh_step3(s: TenantSession, person_id: str, department_key: Optional[str]) -> Optional[datetime]:
    """When the plant's records show the department's action since the person was invited or signed in, keep that time."""
    rec = record(s, person_id)
    if rec is None:
        return None
    if rec["step3_done_at"] is not None:
        return rec["step3_done_at"]
    since = rec["invited_at"] or rec["signed_in_at"]
    if since is None:
        return None
    found = [r.at for sql in EVIDENCE.get(department_key or "", ())
             if (r := one_or_none(s, sql, t=s.tenant_id, u=UUID(str(person_id)), since=since)) and r.at]
    if not found:
        return None
    mark_step3(s, person_id, at=min(found))
    return min(found)


def plant_has_data(s: TenantSession, plant_id: Optional[str]) -> bool:
    """Any stop or ticket of the plant (or of the company, when the person has no plant). Without it: the sample line."""
    r = one_or_none(s, "select exists (select 1 from ticket where tenant_id = :t and "
                       "(cast(:p as uuid) is null or plant_id = cast(:p as uuid))) or exists (select 1 from downtime_event "
                       "e join line l on l.id = e.line_id where e.tenant_id = :t and "
                       "(cast(:p as uuid) is null or l.plant_id = cast(:p as uuid))) as any_data",
                    t=s.tenant_id, p=plant_id)
    return bool(r.any_data)


def untagged_stops(s: TenantSession, line_ids: Sequence[str], since: datetime) -> int:
    if not line_ids:
        return 0
    r = one_or_none(s, "select count(*) as n from downtime_counted e left join machine m on m.id = e.machine_id "
                       "where e.tenant_id = :t and coalesce(e.line_id, m.line_id) = any(cast(:l as uuid[])) and "
                       "e.started_at >= :since and not e.planned and e.reason_code is null and not exists "
                       "(select 1 from stop_reason x where x.stop_id = e.id)", t=s.tenant_id, l=list(line_ids), since=since)
    return int(r.n)


def goals_to_answer(s: TenantSession) -> list[dict[str, Any]]:
    """Goals the manager proposed that wait for my answer (225)."""
    got = rows(s, "select id, title, unit, baseline, target, due from goal where tenant_id = :t and awaiting_id = :u "
                  "and agreement = 'proposed' order by due, id limit 50", t=s.tenant_id, u=s.user_id)
    return [{"id": str(r.id), "title": r.title, "unit": r.unit, "baseline": r.baseline, "target": r.target,
             "due": r.due} for r in got]


def goals_answered(s: TenantSession) -> bool:
    return one_or_none(s, "select 1 as x from goal_event where tenant_id = :t and actor_id = :u and "
                          "action in ('accepted', 'sent_back') limit 1", t=s.tenant_id, u=s.user_id) is not None


# ---- change requests ------------------------------------------------------------------------------------------------------

def request_change(s: TenantSession, *, kind: str, note: str, target_id: Optional[str] = None,
                   target_label: str = "") -> str:
    """"This is wrong" or "this is missing". The org chart is not touched."""
    note = (note or "").strip()
    if kind not in store_org.OWNERSHIP_KINDS or not 1 <= len(note) <= 500:
        raise StoreInvalidInput("Say what is wrong, in up to 500 characters", details={"field": "note"})
    if record(s, str(s.user_id)) is None:
        raise StoreNotFound("You are not in the org chart yet")
    new_id = uuid7()
    execute(s, "insert into onboarding_change_request (id, tenant_id, person_id, kind, target_id, target_label, note) "
               "values (:i, :t, :p, :k, :tg, :l, :n)", i=new_id, t=s.tenant_id, p=s.user_id, k=kind,
            tg=target_id and target_id[:120], l=(target_label or "")[:200], n=note)
    return str(new_id)


def change_requests(s: TenantSession) -> list[dict[str, Any]]:
    """Admins: what people say is wrong, oldest first."""
    require_admin(s, "review change requests")
    got = rows(s, "select c.id, c.person_id, coalesce(p.name, p.email, 'Someone') as name, c.kind, c.target_label, "
                  "c.note, c.created_at from onboarding_change_request c join org_person p on p.tenant_id = c.tenant_id "
                  "and p.id = c.person_id where c.tenant_id = :t and c.status = 'open' order by c.created_at, c.id "
                  "limit 200", t=s.tenant_id)
    return [{**dict(r._mapping), "id": str(r.id), "person_id": str(r.person_id)} for r in got]


def resolve_change_request(s: TenantSession, request_id: UUID, status: str) -> None:
    require_admin(s, "resolve change requests")
    if status not in ("done", "dismissed"):
        raise StoreInvalidInput("done or dismissed", details={"field": "status"})
    if execute(s, "update onboarding_change_request set status = :st, resolved_at = now(), resolved_by = :u where "
                  "tenant_id = :t and id = :i and status = 'open'", st=status, u=s.user_id, t=s.tenant_id,
               i=request_id) == 0:
        raise StoreNotFound("change request not found")


# ---- invites ----------------------------------------------------------------------------------------------------------------

def record_invite(s: TenantSession, person_id: str, *, invite_id: UUID, reason: str,
                  now: Optional[datetime] = None) -> None:
    _ensure(s, person_id)
    execute(s, "update onboarding_person set invited_at = coalesce(invited_at, :n), invited_by = :u, "
               "invite_reason = :r, invite_id = :i where tenant_id = :t and person_id = :p", n=_now(now), u=s.user_id,
            r=reason[:300], i=invite_id, t=s.tenant_id, p=UUID(str(person_id)))


def queue_email(s: TenantSession, email: str, subject: str, body: str) -> None:
    execute(s, "insert into onboarding_outbox (id, tenant_id, email, subject, body) values (:i, :t, :e, :s, :b)",
            i=uuid7(), t=s.tenant_id, e=email, s=subject[:200], b=body[:4000])


def due_emails(s: TenantSession, limit: int = 100) -> list[dict[str, Any]]:
    got = rows(s, "select id, email, subject, body from onboarding_outbox where tenant_id = :t and sent_at is null "
                  "and failed_at is null order by created_at, id limit :n for update skip locked", t=s.tenant_id, n=limit)
    return [dict(r._mapping) for r in got]


def finish_email(s: TenantSession, outbox_id: UUID, ok: bool) -> None:
    """The body (it holds the invite link) is emptied either way."""
    column = "sent_at" if ok else "failed_at"
    execute(s, f"update onboarding_outbox set {column} = now(), body = null where tenant_id = :t and id = :i",
            t=s.tenant_id, i=outbox_id)


# ---- status, champions, funnel ------------------------------------------------------------------------------------------------

def people_status(s: TenantSession, org: Any = None) -> list[dict[str, Any]]:
    """Everyone in the chart with a position: department, plant and how far they got. Callers filter by who may see."""
    org = org or store_org.Org(s)
    got = {str(r.person_id): r for r in rows(
        s, "select o.*, i.accepted_at from onboarding_person o left join tenant_invite i on i.id = o.invite_id "
           "where o.tenant_id = :t", t=s.tenant_id)}
    out = []
    for pos in org.positions:
        if not pos.person_id:
            continue
        person, r = org.people.get(pos.person_id), got.get(pos.person_id)
        dept = org.department_of(pos.person_id)
        signed = (r and (r.signed_in_at or r.accepted_at)) or None
        done = r.step3_done_at if r else None
        if r is not None and done is None and signed:
            done = refresh_step3(s, pos.person_id, dept.key if dept else None)
        out.append({
            "person_id": pos.person_id, "name": (person and (person.name or person.email)) or "Unnamed",
            "email": person.email if person else None, "joined": bool(person and person.joined), "title": pos.title,
            "department_key": dept.key if dept else None, "department": dept.name if dept else None,
            "plant_id": pos.plant_id, "invited_at": r.invited_at if r else None, "signed_in_at": signed,
            "step3_done_at": done, "nudges_sent": r.nudges_sent if r else 0,
            "last_nudge_at": r.last_nudge_at if r else None,
        })
    return out


def due_nudges(s: TenantSession, now: datetime, org: Any = None) -> list[dict[str, Any]]:
    """Members who signed in two or more days ago and have not done step 3 (and whose last nudge is two days old)."""
    return [p for p in people_status(s, org)
            if p["joined"] and p["department_key"]
            and nudge_due(p["signed_in_at"], p["step3_done_at"], p["nudges_sent"], p["last_nudge_at"], now)]


def mark_nudged(s: TenantSession, person_id: str, now: datetime) -> bool:
    """False when the limit is already reached (two overlapping ticks cannot go past it)."""
    _ensure(s, person_id)
    return execute(s, "update onboarding_person set nudges_sent = nudges_sent + 1, last_nudge_at = :n where "
                      "tenant_id = :t and person_id = :p and nudges_sent < :m and "
                      "(last_nudge_at is null or last_nudge_at <= :before)", n=now, t=s.tenant_id,
                   p=UUID(str(person_id)), m=MAX_NUDGES, before=now - NUDGE_AFTER) == 1


def champions(s: TenantSession) -> list[dict[str, Any]]:
    got = rows(s, "select c.plant_id, c.department_key, c.person_id, coalesce(p.name, p.email, 'Someone') as name "
                  "from onboarding_champion c join org_person p on p.tenant_id = c.tenant_id and p.id = c.person_id "
                  "where c.tenant_id = :t order by c.plant_id, c.department_key limit 500", t=s.tenant_id)
    return [{"plant_id": str(r.plant_id), "department_key": r.department_key, "person_id": str(r.person_id),
             "name": r.name} for r in got]


def set_champion(s: TenantSession, plant_id: UUID, department_key: str, person_id: Optional[str]) -> None:
    require_admin(s, "name champions")
    require_visible(s, "plant", plant_id)
    if department_key not in store_org.DEPARTMENT_KEYS:
        raise StoreNotFound(f"department {department_key} not found")
    if person_id is None:
        execute(s, "delete from onboarding_champion where tenant_id = :t and plant_id = :p and department_key = :d",
                t=s.tenant_id, p=plant_id, d=department_key)
        return
    if one_or_none(s, "select 1 as x from org_person where tenant_id = :t and id = :i", t=s.tenant_id,
                   i=UUID(str(person_id))) is None:
        raise StoreNotFound("That person is not in the org chart")
    execute(s, "insert into onboarding_champion (tenant_id, plant_id, department_key, person_id) values (:t, :p, :d, :u) "
               "on conflict (tenant_id, plant_id, department_key) do update set person_id = :u, named_at = now()",
            t=s.tenant_id, p=plant_id, d=department_key, u=UUID(str(person_id)))


__all__ = [
    "ACTIONS", "APQP_PHASES", "Action", "EVIDENCE", "MAX_NUDGES", "NUDGE_AFTER", "PPAP_ELEMENTS", "STEPS", "STEP_KEYS",
    "TEMPLATES", "champions", "change_requests", "clean_sections", "confirm_patch", "current_step", "due_emails",
    "due_nudges", "finish_email", "flow", "funnel_counts", "goals_answered", "goals_to_answer", "invite_reason",
    "mark_nudged", "mark_step3", "nudge_due", "people_status", "persona_for", "plant_has_data", "queue_email", "record",
    "record_invite", "refresh_step3", "request_change", "resolve_change_request", "save_template", "see_numbers", "set_champion",
    "set_skipped", "sign_in", "steps_for", "templates", "untagged_stops", "within_day",
]
