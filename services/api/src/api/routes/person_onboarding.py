"""Onboard every person in 15 minutes, by department (brief 228).

GET  /me/onboarding                         my welcome flow: steps, my patch, my one action, my numbers, proposed goals
POST /me/onboarding/confirm                 my patch is right
POST /me/onboarding/numbers/seen            I looked at my numbers
POST /me/onboarding/skip                    skip a step, or go back to a skipped one
POST /me/onboarding/change-requests         my patch is wrong: ask an admin (the org chart is not edited)
POST /me/onboarding/action/confirm          a review, a data fix or the sample line (nothing else can be self-declared)
POST /me/onboarding/launch                  NPI: start a launch from the APQP / PPAP template
GET  /onboarding/status                     setup status of the people I may see (226 My team)
GET  /onboarding/funnel                     admin: per department, including step 3 within 24 hours
POST /onboarding/invites                    admin: invite a whole department or plant, by email or link
GET  /onboarding/change-requests            admin: what people say is wrong
POST /onboarding/change-requests/{id}       admin: done or dismissed
GET  /onboarding/champions                  who the champions are
PUT  /onboarding/champions                  admin: one champion per department per plant
GET  /plants/{id}/onboarding-templates      the plant's department templates (seeded once)
PUT  /plants/{id}/onboarding-templates/{key}   admin or that department's champion

Step 3 is proven by the plant's own records (store.person_onboarding.EVIDENCE). Nobody is ranked. No LLM. Read-only
toward PLCs, MES and CMMS.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator, Literal, Optional
from urllib.parse import quote, urlencode
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from rules.kpi_library import DEFS, MODULES, get_def
from store import notifications, org as store_org, person_onboarding as ob
from store._sql import one_or_none
from store.permissions import require_admin

from ..db import get_engine, tenant_db
from ..deps import require

router = APIRouter(tags=["onboarding-people"])
READ = Depends(require("plant:read"))
WRITE = Depends(require("plant:write"))
MAX_INVITES = 500
NAME = Field(min_length=1, max_length=120)


# ---- schemas ----------------------------------------------------------------------------------------------------

class OnboardingSkipIn(BaseModel):
    step: Literal["patch", "action", "numbers", "goals"]
    skipped: bool = True


class OnboardingChangeRequestIn(BaseModel):
    kind: Literal["line", "machine", "area", "process", "launch", "department", "team"]
    note: str = Field(min_length=1, max_length=500)
    target_id: Optional[str] = Field(default=None, max_length=120)
    target_label: str = Field(default="", max_length=200)


class OnboardingActionConfirmIn(BaseModel):
    note: str = Field(default="", max_length=500, description="controls: the gap fixed; leadership: the department")


class OnboardingLaunchIn(BaseModel):
    product: str = NAME
    your_name: str = NAME


class OnboardingInviteBatchIn(BaseModel):
    department_key: Optional[str] = Field(default=None, max_length=40)
    plant_id: Optional[UUID] = None
    channel: Literal["email", "link"] = "link"


class OnboardingResolveIn(BaseModel):
    status: Literal["done", "dismissed"]


class OnboardingChampionIn(BaseModel):
    plant_id: UUID
    department_key: str = Field(max_length=40)
    person_id: Optional[UUID] = None


class OnboardingTemplateSection(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    items: list[str] = Field(default_factory=list, max_length=ob.MAX_ITEMS)


class OnboardingTemplateIn(BaseModel):
    title: str = NAME
    sections: list[OnboardingTemplateSection] = Field(min_length=1, max_length=ob.MAX_SECTIONS)


class OnboardingTemplate(OnboardingTemplateIn):
    key: str
    department_key: str


class OnboardingStep(BaseModel):
    key: str
    label: str
    status: Literal["done", "skipped", "current", "todo"]


class OnboardingPatchItem(BaseModel):
    kind: str
    target_id: str
    label: str


class OnboardingActionOut(BaseModel):
    department_key: str
    title: str
    body: str
    cta: str
    href: str
    confirm: Optional[str]
    sample: bool = Field(description="the plant has no data yet: the sample line, labelled")
    detail: str
    done: bool


class OnboardingNumber(BaseModel):
    key: str
    name: str
    unit: str
    value: Optional[float]
    status: str
    feed_hint: str
    feed_href: str


class OnboardingGoal(BaseModel):
    id: str
    title: str
    unit: str
    baseline: float
    target: float
    due: str


class OnboardingTeamStatus(BaseModel):
    person_id: str
    name: str
    title: str
    department_key: Optional[str]
    department: Optional[str]
    plant_id: Optional[str]
    invited: bool
    signed_in: bool
    step3: bool
    nudges_sent: int


class OnboardingChampionPanel(BaseModel):
    plant_id: str
    plant: str
    department_key: str
    department: str
    people: list[OnboardingTeamStatus]


class PersonOnboardingOut(BaseModel):
    in_chart: bool
    name: str
    title: str
    department_key: Optional[str]
    department: Optional[str]
    plant_id: Optional[str]
    invite_reason: Optional[str]
    steps: list[OnboardingStep]
    current: Optional[str]
    patch: list[OnboardingPatchItem]
    open_requests: int
    action: Optional[OnboardingActionOut]
    numbers: list[OnboardingNumber]
    goals: list[OnboardingGoal]
    templates: list[OnboardingTemplate]
    champion: list[OnboardingChampionPanel]


class OnboardingInviteLink(BaseModel):
    person_id: str
    name: str
    email: str
    reason: str
    path: str
    champion: bool


class OnboardingInviteBatchOut(BaseModel):
    invited: list[OnboardingInviteLink]
    already_in: int
    no_email: int
    emailed: bool


class OnboardingDepartmentFunnel(BaseModel):
    department_key: str
    name: str
    invited: int
    signed_in: int
    step3: int
    step3_24h: int


class OnboardingChangeRequestOut(BaseModel):
    id: str
    person_id: str
    name: str
    kind: str
    target_label: str
    note: str
    created_at: datetime


class OnboardingChampionOut(BaseModel):
    plant_id: str
    department_key: str
    person_id: str
    name: str


# ---- plumbing -----------------------------------------------------------------------------------------------------

@contextmanager
def _open(principal: Any) -> Iterator[tuple[Any, Any]]:
    """A tenant session and the chart, after linking a chart entry added by email to the person who just signed in."""
    if principal.email and principal.user_id:
        from store import service_session
        with service_session(get_engine()) as ss:
            store_org.claim(ss, principal.tenant_id, principal.user_id, principal.email)
    with tenant_db(principal) as s:
        yield s, store_org.Org(s)


def _labels(s: Any) -> dict[str, str]:
    d = store_org.directory(s)
    out = {x["id"]: x["name"] for k in ("plants", "lines", "machines", "projects", "teams") for x in d[k]}
    out.update({x.id: x.name for x in store_org.departments(s)})
    return out


def _team_status(p: dict[str, Any]) -> OnboardingTeamStatus:
    return OnboardingTeamStatus(person_id=p["person_id"], name=p["name"], title=p["title"], department_key=p["department_key"],
                      department=p["department"], plant_id=p["plant_id"],
                      invited=bool(p["invited_at"] or p["joined"]), signed_in=bool(p["signed_in_at"] or p["joined"]),
                      step3=p["step3_done_at"] is not None, nudges_sent=p["nudges_sent"])


def _my_plant(org: Any, user_id: str, labels: dict[str, str], s: Any) -> Optional[str]:
    pos = org.position_of(user_id)
    if pos and pos.plant_id:
        return pos.plant_id
    r = one_or_none(s, "select id from plant where tenant_id = :t order by name, id limit 1", t=s.tenant_id)
    return str(r.id) if r else None


def _action(s: Any, org: Any, dept: Any, plant_id: Optional[str], owned: list[Any], done: bool) -> OnboardingActionOut:
    key = dept.key
    a = ob.ACTIONS[key]
    lines = [o.target_id for o in owned if o.kind == "line"]
    sample = not done and key != "npi" and not ob.plant_has_data(s, plant_id)
    href = {
        "plant_leadership": "/departments", "production": "/floor/stops", "maintenance": "/floor?v=work",
        "quality": "/tickets/new?kind=quality_hold",
        "controls": f"/lines/{lines[0]}/data-health" if lines else "/lines",
        "process_engineering": "/departments/process_engineering/work",
        "continuous_improvement": "/departments/continuous_improvement/work", "npi": "/departments/npi/work",
    }[key]
    detail = ""
    if sample:
        return OnboardingActionOut(department_key=key, title=a.title, body=a.body, cta="Open the sample line", href="/try",
                         confirm="I tried it on the sample line", sample=True, done=done,
                         detail="Sample line. This is not your plant's data: nothing of yours is loaded yet.")
    if key == "production":
        today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        n = ob.untagged_stops(s, lines, today)
        detail = f"{n} untagged stop{'' if n == 1 else 's'} today on your lines." if lines else \
            "You have no line yet: tag any line's stop."
    return OnboardingActionOut(department_key=key, title=a.title, body=a.body, cta=a.cta, href=href, confirm=a.confirm,
                     sample=False, detail=detail, done=done)


def _numbers(s: Any, org: Any, user_id: str, department_key: Optional[str]) -> list[OnboardingNumber]:
    """The department's KPIs with my values where something feeds them; otherwise "no data yet" and what would."""
    from store import kpi_values

    mine: dict[str, Any] = {}
    for v in kpi_values.kpis_for(s, user_id, org=org):
        if v.kpi_key not in mine or (mine[v.kpi_key].value is None and v.value is not None):
            mine[v.kpi_key] = v
    defs = [d for d in DEFS if d.department_key == department_key] if department_key else []
    defs += [d for k in mine if (d := get_def(k)) is not None and d not in defs]
    out = []
    for d in defs:
        v = mine.get(d.key)
        out.append(OnboardingNumber(
            key=d.key, name=d.name, unit=d.unit, value=v.value if v else None,
            status=(v.status if v else "no_data"), feed_hint=(v.feed_hint if v and v.feed_hint else d.feed_hint),
            feed_href=MODULES[d.module][1]))
    return out


# ---- my welcome flow ------------------------------------------------------------------------------------------------

def _overview(s: Any, org: Any, principal: Any) -> PersonOnboardingOut:
    u = str(s.user_id)
    rec = ob.sign_in(s)
    pos = org.position_of(u)
    person = org.people.get(u)
    name = (person and (person.name or person.email)) or principal.email or ""
    if not rec or pos is None:
        flow = ob.flow(["sign_in"], ["sign_in"], [])
        return PersonOnboardingOut(in_chart=False, name=name, title="", department_key=None, department=None, plant_id=None,
                             invite_reason=None, steps=flow, current=None, patch=[], open_requests=0, action=None,
                             numbers=[], goals=[], templates=[], champion=[])
    dept = org.department_of(u)
    key = dept.key if dept else None
    labels = _labels(s)
    owned = org.owned_by(u)
    plant_id = _my_plant(org, u, labels, s)
    done_at = ob.refresh_step3(s, u, key)
    waiting = ob.goals_to_answer(s)
    answered = ob.goals_answered(s)
    steps = ob.steps_for(key, goals_waiting=len(waiting), goals_answered=answered)
    done = ["sign_in"] + (["patch"] if rec["confirmed_at"] else []) + (["action"] if done_at else [])
    if rec["numbers_seen_at"]:
        done.append("numbers")
    if answered and not waiting:
        done.append("goals")
    flow = ob.flow(steps, done, rec["skipped"])
    templates = ob.templates(s, UUID(plant_id)) if plant_id else []
    open_requests = one_or_none(s, "select count(*) as n from onboarding_change_request where tenant_id = :t and "
                                   "person_id = :p and status = 'open'", t=s.tenant_id, p=s.user_id).n
    panels = []
    mine = [c for c in ob.champions(s) if c["person_id"] == u]
    if mine:
        everyone = ob.people_status(s, org)
        for c in mine:
            panels.append(OnboardingChampionPanel(
                plant_id=c["plant_id"], plant=labels.get(c["plant_id"], "Plant"), department_key=c["department_key"],
                department=dict(store_org.DEPARTMENTS)[c["department_key"]],
                people=[_team_status(p) for p in everyone
                        if p["department_key"] == c["department_key"] and p["plant_id"] in (c["plant_id"], None)]))
    return PersonOnboardingOut(
        in_chart=True, name=name, title=pos.title, department_key=key, department=dept.name if dept else None,
        plant_id=plant_id, invite_reason=rec["invite_reason"], steps=flow, current=ob.current_step(flow),
        patch=[OnboardingPatchItem(kind=o.kind, target_id=o.target_id, label=labels.get(o.target_id, o.target_id)) for o in owned],
        open_requests=open_requests,
        action=_action(s, org, dept, plant_id, owned, done_at is not None) if key in ob.ACTIONS else None,
        numbers=_numbers(s, org, u, key),
        goals=[OnboardingGoal(**{**g, "due": g["due"].isoformat()}) for g in waiting],
        templates=[OnboardingTemplate(**t) for t in templates if t["department_key"] == key], champion=panels)


@router.get("/me/onboarding", response_model=PersonOnboardingOut)
def my_onboarding(principal=READ) -> PersonOnboardingOut:
    with _open(principal) as (s, org):
        return _overview(s, org, principal)


@router.post("/me/onboarding/confirm", response_model=PersonOnboardingOut)
def confirm_patch(principal=READ) -> PersonOnboardingOut:
    with _open(principal) as (s, org):
        _require_seat(org, s)
        ob.confirm_patch(s)
        return _overview(s, org, principal)


@router.post("/me/onboarding/numbers/seen", response_model=PersonOnboardingOut)
def numbers_seen(principal=READ) -> PersonOnboardingOut:
    with _open(principal) as (s, org):
        _require_seat(org, s)
        ob.see_numbers(s)
        return _overview(s, org, principal)


@router.post("/me/onboarding/skip", response_model=PersonOnboardingOut)
def skip(body: OnboardingSkipIn, principal=READ) -> PersonOnboardingOut:
    with _open(principal) as (s, org):
        _require_seat(org, s)
        ob.set_skipped(s, body.step, body.skipped)
        return _overview(s, org, principal)


def _require_seat(org: Any, s: Any) -> None:
    if org.position_of(str(s.user_id)) is None:
        raise HTTPException(409, "You are not in the org chart yet. Ask your admin to add you.")


@router.post("/me/onboarding/change-requests", response_model=PersonOnboardingOut, status_code=201)
def change_request(body: OnboardingChangeRequestIn, principal=READ) -> PersonOnboardingOut:
    with _open(principal) as (s, org):
        _require_seat(org, s)
        ob.sign_in(s)
        ob.request_change(s, **body.model_dump())
        return _overview(s, org, principal)


@router.post("/me/onboarding/action/confirm", response_model=PersonOnboardingOut)
def confirm_action(body: OnboardingActionConfirmIn, principal=READ) -> PersonOnboardingOut:
    with _open(principal) as (s, org):
        _require_seat(org, s)
        u = str(s.user_id)
        dept = org.department_of(u)
        if dept is None or dept.key not in ob.ACTIONS:
            raise HTTPException(409, "You have no department yet, so there is no action to confirm.")
        plant = _my_plant(org, u, {}, s)
        sample = dept.key != "npi" and not ob.plant_has_data(s, plant)
        if not sample and ob.ACTIONS[dept.key].confirm is None:
            raise HTTPException(409, "This step is marked done when the plant's records show it.")
        if not sample and not body.note.strip():
            raise HTTPException(422, "Say which one, in a few words.")
        ob.sign_in(s)
        ob.mark_step3(s, u, sample=sample, note=body.note.strip() or None)
        return _overview(s, org, principal)


@router.post("/me/onboarding/launch", response_model=PersonOnboardingOut, status_code=201)
def start_launch(body: OnboardingLaunchIn, principal=WRITE) -> PersonOnboardingOut:
    """Phase 1 gate review and the 18 PPAP elements as ordinary department work (brief 227)."""
    from store import department_work

    with _open(principal) as (s, org):
        _require_seat(org, s)
        u = str(s.user_id)
        dept = org.department_of(u)
        if dept is None or dept.key != "npi":
            raise HTTPException(403, "Only the NPI / launch department starts a launch here.")
        plant = _my_plant(org, u, {}, s)
        if plant is None:
            raise HTTPException(409, "Add a plant first.")
        ob.sign_in(s)         # before the work is made: step 3 counts records made since sign-in
        if one_or_none(s, "select 1 as x from department_work where tenant_id = :t and plant_id = :p and kind_key = "
                          "'gate_review' and details ->> 'launch' = :l limit 1", t=s.tenant_id, p=plant,
                       l=body.product.strip()) is None:
            template = next(t for t in ob.templates(s, UUID(plant)) if t["key"] == "launch_apqp_ppap")
            by = (s.user_id, body.your_name.strip())
            phases, elements = template["sections"][0]["items"], template["sections"][-1]["items"]
            product = body.product.strip()
            department_work.create(s, UUID(plant), "gate_review",
                                   {"launch": product, "gate": phases[0] if phases else "Phase 1"}, by)
            due = (datetime.now(timezone.utc) + timedelta(days=90)).date().isoformat()
            for element in elements[:ob.MAX_ITEMS]:
                department_work.create(s, UUID(plant), "ppap_item", {
                    "element": f"{element} ({product})", "due_on": due, "status": "not_started"}, by)
        ob.refresh_step3(s, u, "npi")
        return _overview(s, org, principal)


# ---- team, funnel ---------------------------------------------------------------------------------------------------

@router.get("/onboarding/status", response_model=list[OnboardingTeamStatus])
def team_status(principal=READ) -> list[OnboardingTeamStatus]:
    with _open(principal) as (s, org):
        u = str(s.user_id)
        visible = None if org.sees_all(u) else set(org.subtree(u))
        return sorted((_team_status(p) for p in ob.people_status(s, org)
                       if visible is None or p["person_id"] in visible), key=lambda p: p.name.lower())


@router.get("/onboarding/funnel", response_model=list[OnboardingDepartmentFunnel])
def funnel(principal=READ) -> list[OnboardingDepartmentFunnel]:
    with _open(principal) as (s, org):
        require_admin(s, "see the onboarding funnel")
        return [OnboardingDepartmentFunnel(**r) for r in ob.funnel_counts(ob.people_status(s, org))]


# ---- invites -------------------------------------------------------------------------------------------------------

@router.post("/onboarding/invites", response_model=OnboardingInviteBatchOut, status_code=201)
def invite(body: OnboardingInviteBatchIn, principal=WRITE) -> OnboardingInviteBatchOut:
    """One invite per person of a department or plant who has not signed in. The link says who and why."""
    from store import service_session, tenants

    with _open(principal) as (s, org):
        require_admin(s, "invite people")
        if body.channel == "email" and not any(
                c.channel == "email" and c.enabled for c in notifications.get_channels(s)):
            raise HTTPException(409, "Email is not set up (Settings, Notifications). Use links instead.")
        labels = _labels(s)
        company = one_or_none(s, "select name from tenant where id = :t", t=s.tenant_id).name
        me = org.people.get(str(s.user_id))
        inviter = (me and me.name) or (principal.email or "").split("@")[0] or "Your admin"
        champs = {c["person_id"] for c in ob.champions(s)}
        picked, already, no_email = [], 0, 0
        for pos in org.positions:
            if not pos.person_id:
                continue
            dept = org.department_of(pos.person_id)
            if body.department_key and (dept is None or dept.key != body.department_key):
                continue
            if body.plant_id and pos.plant_id != str(body.plant_id):
                continue
            person = org.people.get(pos.person_id)
            if person and person.joined:
                already += 1
            elif not (person and person.email):
                no_email += 1
            else:
                picked.append((pos, person, dept))
        if len(picked) > MAX_INVITES:
            raise HTTPException(422, f"At most {MAX_INVITES} invites at once. Pick a department.")
        picked.sort(key=lambda x: (x[0].person_id not in champs, (x[1].name or x[1].email).lower()))
        out = []
        with service_session(get_engine()) as ss:
            created = [tenants.create_invite(ss, principal.tenant_id, principal.user_id, person.email, "member")
                       for _, person, _ in picked]
        for (pos, person, dept), (inv, token) in zip(picked, created):
            owned = [(o.kind, labels.get(o.target_id, o.target_id)) for o in org.ownerships if o.position_id == pos.id]
            reason = ob.invite_reason(inviter, pos.title, dept.name if dept else None, owned)
            lines = [o.target_id for o in org.ownerships if o.position_id == pos.id and o.kind == "line"]
            query = {"r": ob.persona_for(dept.key if dept else None), "by": inviter[:80], "co": company[:80],
                     "cid": str(s.tenant_id), "why": reason, "w": "1"}
            if lines:
                query["l"] = ",".join(lines[:50])
            path = f"/invite/{quote(token, safe='')}?{urlencode(query)}"
            ob.record_invite(s, pos.person_id, invite_id=inv.id, reason=reason)
            if body.channel == "email":
                ob.queue_email(s, person.email, f"{inviter} invited you to {company}",
                               f"{reason}.\n\nOpen this link, sign in and press one button to join:\n{{app_url}}{path}\n\n"
                               "Not expecting this? Ignore it; nothing changes until you accept.")
            out.append(OnboardingInviteLink(person_id=pos.person_id, name=person.name or person.email, email=person.email,
                                  reason=reason, path=path, champion=pos.person_id in champs))
        return OnboardingInviteBatchOut(invited=out, already_in=already, no_email=no_email, emailed=body.channel == "email")


# ---- change requests, champions, templates -----------------------------------------------------------------------------

@router.get("/onboarding/change-requests", response_model=list[OnboardingChangeRequestOut])
def list_change_requests(principal=READ) -> list[OnboardingChangeRequestOut]:
    with _open(principal) as (s, _):
        return [OnboardingChangeRequestOut(**r) for r in ob.change_requests(s)]


@router.post("/onboarding/change-requests/{request_id}", status_code=204)
def resolve_change_request(request_id: UUID, body: OnboardingResolveIn, principal=WRITE) -> None:
    with _open(principal) as (s, _):
        ob.resolve_change_request(s, request_id, body.status)


@router.get("/onboarding/champions", response_model=list[OnboardingChampionOut])
def list_champions(principal=READ) -> list[OnboardingChampionOut]:
    with _open(principal) as (s, _):
        return [OnboardingChampionOut(**c) for c in ob.champions(s)]


@router.put("/onboarding/champions", response_model=list[OnboardingChampionOut])
def set_champion(body: OnboardingChampionIn, principal=WRITE) -> list[OnboardingChampionOut]:
    with _open(principal) as (s, _):
        ob.set_champion(s, body.plant_id, body.department_key,
                        str(body.person_id) if body.person_id else None)
        return [OnboardingChampionOut(**c) for c in ob.champions(s)]


@router.get("/plants/{plant_id}/onboarding-templates", response_model=list[OnboardingTemplate])
def list_templates(plant_id: UUID, principal=READ) -> list[OnboardingTemplate]:
    with _open(principal) as (s, _):
        return [OnboardingTemplate(**t) for t in ob.templates(s, plant_id)]


@router.put("/plants/{plant_id}/onboarding-templates/{key}", response_model=OnboardingTemplate)
def save_template(plant_id: UUID, key: str, body: OnboardingTemplateIn, principal=WRITE) -> OnboardingTemplate:
    with _open(principal) as (s, _):
        return OnboardingTemplate(**ob.save_template(s, plant_id, key, body.title,
                                           [x.model_dump() for x in body.sections]))


__all__ = ["router"]
