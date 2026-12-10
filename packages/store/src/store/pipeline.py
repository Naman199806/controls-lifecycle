"""Founder pipeline (brief 142): who was contacted, what was said, what comes next. Platform admins only.

Every SQL function takes a ``ServiceSession``: ``pipeline_prospect`` has no tenant and RLS with no policy, so a plant
user's tenant session sees nothing.

Stage rules (deterministic, the same for the list, the "due this week" list and the deck counts):

* The founder sets only ``contacted`` and ``conversation_held`` by hand (``set_stage``), or parks a prospect as
  "not now" with a reason (``park``).
* Every later stage comes from a linked record: the letter of intent (sent -> ``loi_sent``, signed ->
  ``loi_signed``), the pilot plan (clock started: a pilot plan that is active or ended -> ``pilot_live``) and the case
  study (approved or published -> ``case_study_approved``). ``stage_of`` reads them on every call, so the stage moves
  forward as soon as one of those records changes and never needs a write here.
* The shown stage is the furthest of the hand stage and the record stage. A parked prospect shows "not now" unless a
  record proves it moved on since (a signed letter, a pilot or an approved case study).
* Counts for the deck come only from those records (``counts``); nothing is typed.

Racklore never sends anything to a prospect. Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Optional
from uuid import UUID

from ._sql import one_or_none, paged_by_id, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import ServiceSession
from .walkdowns import uuid7

KINDS = ("plant", "manufacturing_group", "integrator", "investor_intro")
KIND_LABEL = {"plant": "Plant", "manufacturing_group": "Manufacturing group", "integrator": "Integrator",
              "investor_intro": "Investor intro"}
#: The pipeline in order. ``not_now`` sits outside it.
STAGES = ("contacted", "conversation_held", "loi_sent", "loi_signed", "pilot_live", "case_study_approved")
ALL_STAGES = STAGES + ("not_now",)
STAGE_LABEL = {"contacted": "Contacted", "conversation_held": "Conversation held", "loi_sent": "LOI sent",
               "loi_signed": "LOI signed", "pilot_live": "Pilot live", "case_study_approved": "Case study approved",
               "not_now": "Not now"}
HAND_STAGES = ("contacted", "conversation_held")
_RANK = {s: i for i, s in enumerate(STAGES)}
#: A record stage at or past this one overrides "not now": the prospect clearly moved on.
_UNPARKS_AT = _RANK["loi_signed"]
DUE_DAYS = 7
MAX_PROSPECTS = 5000
MAX_IMPORT_ROWS = 2000
MAX_TEXT, MAX_PLACE, MAX_NOTES, MAX_REASON, MAX_ACTION = 200, 120, 4000, 500, 300
CSV_COLUMNS = ("organisation", "type", "person", "role", "city", "state", "source", "notes", "stage",
               "conversation_on", "not_now_reason", "next_action", "next_action_on")

__all__ = [
    "ALL_STAGES", "CSV_COLUMNS", "DUE_DAYS", "HAND_STAGES", "ImportResult", "ImportRow", "KINDS", "KIND_LABEL",
    "LinkFacts", "LinkOption", "LinkOptions", "MAX_IMPORT_ROWS", "MAX_PROSPECTS", "PipelineCounts", "Prospect",
    "ProspectIn", "STAGES", "STAGE_LABEL", "clean", "counts", "create", "deck_lines", "delete", "due", "get",
    "import_rows", "is_parked", "link", "link_options", "list_all", "list_prospects", "park", "parse_csv",
    "record_stage", "set_stage", "stage_of", "to_csv", "unpark", "update", "uuid7",
]


def _bad(name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name})


# ---- types ------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class ProspectIn:
    organisation: str
    kind: str
    person_name: Optional[str] = None
    person_role: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    source: Optional[str] = None
    notes: Optional[str] = None
    next_action: Optional[str] = None
    next_action_on: Optional[date] = None


@dataclass(frozen=True)
class LinkFacts:
    """What the linked records say right now (read with the prospect; empty when nothing is linked)."""
    loi_id: Optional[UUID] = None
    loi_status: Optional[str] = None            # draft | sent | signed | declined | expired
    loi_sent_at: Optional[datetime] = None
    loi_signed_on: Optional[date] = None
    loi_label: Optional[str] = None
    plan_id: Optional[UUID] = None
    plan_kind: Optional[str] = None             # pilot | line | plant
    plan_status: Optional[str] = None           # proposed | active | ended | cancelled
    plan_start: Optional[date] = None
    plan_end: Optional[date] = None
    plan_label: Optional[str] = None
    case_study_id: Optional[UUID] = None
    case_study_status: Optional[str] = None     # draft | sent_for_approval | approved | published | withdrawn
    case_study_approved_at: Optional[datetime] = None
    case_study_label: Optional[str] = None
    case_study_from_plan: bool = False          # found through the pilot plan, not linked by hand

    @property
    def loi_was_sent(self) -> bool:
        return self.loi_id is not None and self.loi_sent_at is not None and self.loi_status != "draft"

    @property
    def loi_signed(self) -> bool:
        return self.loi_id is not None and self.loi_status == "signed"

    @property
    def pilot_started(self) -> bool:
        return self.plan_id is not None and self.plan_kind == "pilot" and self.plan_status in ("active", "ended")

    @property
    def pilot_live(self) -> bool:
        return self.plan_id is not None and self.plan_kind == "pilot" and self.plan_status == "active"

    @property
    def case_study_approved(self) -> bool:
        return (self.case_study_id is not None and self.case_study_status in ("approved", "published")
                and self.case_study_approved_at is not None)


@dataclass(frozen=True)
class Prospect:
    id: UUID
    organisation: str
    kind: str
    person_name: Optional[str]
    person_role: Optional[str]
    city: Optional[str]
    state: Optional[str]
    source: Optional[str]
    notes: Optional[str]
    hand_stage: str
    conversation_on: Optional[date]
    not_now_reason: Optional[str]
    not_now_on: Optional[date]
    next_action: Optional[str]
    next_action_on: Optional[date]
    links: LinkFacts
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class PipelineCounts:
    prospects: int
    conversations_held: int
    lois_sent: int
    lois_signed: int
    pilots_live: int
    pilots_completed: int
    case_studies_approved: int
    by_stage: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class ImportRow:
    line: int
    prospect: ProspectIn
    stage: str = "contacted"
    conversation_on: Optional[date] = None
    not_now_reason: Optional[str] = None
    note: Optional[str] = None                  # e.g. a later stage that must come from a linked record


@dataclass(frozen=True)
class ImportResult:
    created: list[Prospect]
    skipped: list[tuple[int, str]]              # (CSV line, why)
    notes: list[tuple[int, str]]


@dataclass(frozen=True)
class LinkOption:
    id: UUID
    label: str
    status: str
    detail: Optional[str] = None
    linked_to: Optional[UUID] = None            # the prospect already holding it


@dataclass(frozen=True)
class LinkOptions:
    lois: list[LinkOption]
    plans: list[LinkOption]
    case_studies: list[LinkOption]


# ---- checks -----------------------------------------------------------------------------------------------------

def _req(v: Any, name: str, max_len: int) -> str:
    t = v.strip() if isinstance(v, str) else ""
    if not t or len(t) > max_len:
        raise _bad(name, f"{name.replace('_', ' ')} is required (max {max_len} characters)")
    return t


def _opt(v: Any, name: str, max_len: int) -> Optional[str]:
    if v is not None and not isinstance(v, str):
        raise _bad(name, f"{name.replace('_', ' ')} is text")
    t = (v or "").strip()
    if len(t) > max_len:
        raise _bad(name, f"{name.replace('_', ' ')} is at most {max_len} characters")
    return t or None


def clean(x: ProspectIn) -> ProspectIn:
    """Check and normalize before SQL (the database checks the same limits)."""
    if x.kind not in KINDS:
        raise _bad("kind", f"type is one of {', '.join(KINDS)}")
    action = _opt(x.next_action, "next_action", MAX_ACTION)
    if x.next_action_on is not None and action is None:
        raise _bad("next_action", "a next action date needs the action itself")
    return replace(
        x, organisation=_req(x.organisation, "organisation", MAX_TEXT),
        person_name=_opt(x.person_name, "person_name", MAX_TEXT), person_role=_opt(x.person_role, "person_role",
                                                                                     MAX_TEXT),
        city=_opt(x.city, "city", MAX_PLACE), state=_opt(x.state, "state", MAX_PLACE),
        source=_opt(x.source, "source", MAX_TEXT), notes=_opt(x.notes, "notes", MAX_NOTES), next_action=action,
    )


# ---- stage rules (pure) -----------------------------------------------------------------------------------------

def record_stage(links: LinkFacts) -> Optional[str]:
    """The furthest stage the linked records prove, or None."""
    if links.case_study_approved:
        return "case_study_approved"
    if links.pilot_started:
        return "pilot_live"
    if links.loi_signed:
        return "loi_signed"
    if links.loi_was_sent:
        return "loi_sent"
    return None


def is_parked(p: Prospect) -> bool:
    return p.not_now_reason is not None


def stage_of(p: Prospect) -> str:
    """The shown stage: the furthest of the hand stage and the record stage; "not now" while parked, unless a
    signed letter, a pilot or an approved case study shows the prospect moved on."""
    rec = record_stage(p.links)
    best = p.hand_stage if rec is None or _RANK[rec] < _RANK[p.hand_stage] else rec
    if is_parked(p) and _RANK[best] < _UNPARKS_AT:
        return "not_now"
    return best


def _reached(p: Prospect, stage: str) -> bool:
    """Has this prospect ever reached ``stage`` (parking does not undo a conversation that happened)?"""
    rec = record_stage(p.links)
    best = max(_RANK[p.hand_stage], _RANK[rec] if rec else 0)
    return best >= _RANK[stage]


def counts(prospects: Iterable[Prospect]) -> PipelineCounts:
    """Deck counts, from records only. A conversation counts once held by hand or proved by a sent letter; letters,
    pilots and case studies count only through their own rows."""
    ps = list(prospects)
    by_stage = {s: 0 for s in ALL_STAGES}
    for p in ps:
        by_stage[stage_of(p)] += 1
    return PipelineCounts(
        prospects=len(ps),
        conversations_held=sum(1 for p in ps if p.conversation_on is not None or _reached(p, "loi_sent")),
        lois_sent=sum(1 for p in ps if p.links.loi_was_sent),
        lois_signed=sum(1 for p in ps if p.links.loi_signed),
        pilots_live=sum(1 for p in ps if p.links.pilot_live),
        pilots_completed=sum(1 for p in ps if p.links.pilot_started and not p.links.pilot_live),
        case_studies_approved=sum(1 for p in ps if p.links.case_study_approved),
        by_stage=by_stage,
    )


def _n(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def deck_lines(c: PipelineCounts) -> list[str]:
    """One plain line per count, for the deck's traction slide."""
    lines = [
        _n(c.conversations_held, "conversation held with a plant or manufacturing group",
           "conversations held with plants and manufacturing groups"),
        _n(c.lois_sent, "letter of intent sent", "letters of intent sent"),
        _n(c.lois_signed, "letter of intent signed", "letters of intent signed"),
        _n(c.pilots_live, "pilot live", "pilots live"),
    ]
    if c.pilots_completed:
        lines.append(_n(c.pilots_completed, "pilot completed", "pilots completed"))
    lines.append(_n(c.case_studies_approved, "case study approved in writing by the plant",
                    "case studies approved in writing by the plants"))
    return lines


def due(prospects: Iterable[Prospect], today: date, *, days: int = DUE_DAYS) -> list[Prospect]:
    """Next actions due within ``days`` (overdue ones included), soonest first. Parked prospects are left out."""
    cut = today + timedelta(days=days - 1)
    got = [p for p in prospects if p.next_action_on is not None and p.next_action_on <= cut
           and stage_of(p) != "not_now"]
    return sorted(got, key=lambda p: (p.next_action_on, p.organisation.lower(), p.id))


# ---- CSV (pure) -------------------------------------------------------------------------------------------------

_KIND_ALIASES = {**{k: k for k in KINDS}, **{v.lower(): k for k, v in KIND_LABEL.items()},
                 "manufacturing group": "manufacturing_group", "group": "manufacturing_group",
                 "mep": "manufacturing_group", "mep centre": "manufacturing_group", "mep center": "manufacturing_group",
                 "investor intro": "investor_intro", "investor": "investor_intro", "si": "integrator",
                 "system integrator": "integrator"}
_STAGE_ALIASES = {**{k: k for k in ALL_STAGES}, **{v.lower(): k for k, v in STAGE_LABEL.items()}}


def _cell(v: Optional[object]) -> str:
    """A spreadsheet cannot run a cell as a formula: text starting with = + - @ (or a tab/CR) gets a leading '."""
    t = "" if v is None else str(v)
    return "'" + t if t[:1] in ("=", "+", "-", "@", "\t", "\r") else t


def to_csv(prospects: Iterable[Prospect]) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(CSV_COLUMNS)
    for p in prospects:
        w.writerow([_cell(v) for v in (
            p.organisation, KIND_LABEL[p.kind], p.person_name, p.person_role, p.city, p.state, p.source, p.notes,
            STAGE_LABEL[stage_of(p)], p.conversation_on.isoformat() if p.conversation_on else None,
            p.not_now_reason, p.next_action, p.next_action_on.isoformat() if p.next_action_on else None)])
    return out.getvalue()


def _uncell(v: Optional[str]) -> str:
    t = (v or "").strip()
    return t[1:] if t[:2] in ("'=", "'+", "'-", "'@") else t


def _date(v: str, name: str) -> Optional[date]:
    if not v:
        return None
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise _bad(name, f"{name.replace('_', ' ')} is a date like 2027-01-15") from None


def parse_csv(text: str, *, today: date) -> tuple[list[ImportRow], list[tuple[int, str]]]:
    """Rows to import and rows refused (CSV line, why). Headers are matched case-insensitively; only organisation
    and type are required. A stage past "conversation held" cannot be imported: it comes from the linked letter,
    pilot or case study, so the row is imported as "conversation held" with a note."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    if not reader.fieldnames:
        raise _bad("csv", "the file is empty")
    heads = {re.sub(r"[\s-]+", "_", (h or "").strip().lower()): h for h in reader.fieldnames}
    missing = [h for h in ("organisation", "type") if h not in heads and not (h == "organisation" and
                                                                                 "organization" in heads)]
    if missing:
        raise _bad("csv", f"missing column(s): {', '.join(missing)}")

    def col(r: dict, name: str) -> str:
        key = heads.get(name) or (heads.get("organization") if name == "organisation" else None)
        return _uncell(r.get(key)) if key else ""

    good: list[ImportRow] = []
    bad: list[tuple[int, str]] = []
    for i, r in enumerate(reader):
        line = i + 2
        if i >= MAX_IMPORT_ROWS:
            bad.append((line, f"more than {MAX_IMPORT_ROWS} rows; split the file"))
            break
        if not any((v or "").strip() for v in r.values() if isinstance(v, str)):
            continue
        try:
            kind = _KIND_ALIASES.get(col(r, "type").lower())
            if kind is None:
                raise _bad("type", f"type '{col(r, 'type')}' is not one of: plant, manufacturing group, "
                                   "integrator, investor intro")
            na_on = _date(col(r, "next_action_on"), "next_action_on")
            px = clean(ProspectIn(organisation=col(r, "organisation"), kind=kind, person_name=col(r, "person"),
                                  person_role=col(r, "role"), city=col(r, "city"), state=col(r, "state"),
                                  source=col(r, "source"), notes=col(r, "notes"), next_action=col(r, "next_action"),
                                  next_action_on=na_on))
            raw_stage = col(r, "stage").lower()
            stage = _STAGE_ALIASES.get(raw_stage or "contacted")
            if stage is None:
                raise _bad("stage", f"stage '{col(r, 'stage')}' is not known")
            conv = _date(col(r, "conversation_on"), "conversation_on")
            reason = _opt(col(r, "not_now_reason"), "not_now_reason", MAX_REASON)
            note = None
            if stage == "not_now":
                stage, reason = ("conversation_held" if conv else "contacted"), reason or "Not now (imported)"
            elif stage not in HAND_STAGES:
                note = (f"stage '{STAGE_LABEL[stage]}' comes from the linked letter, pilot or case study; imported as "
                        "conversation held, link the record to move it on")
                stage = "conversation_held"
            if stage == "conversation_held" and conv is None:
                conv = today
            good.append(ImportRow(line=line, prospect=px, stage=stage, conversation_on=conv, not_now_reason=reason,
                                  note=note))
        except StoreInvalidInput as e:
            bad.append((line, str(e.message if hasattr(e, "message") else e)))
    return good, bad


# ---- SQL --------------------------------------------------------------------------------------------------------

_COLS = ("p.id, p.organisation, p.kind, p.person_name, p.person_role, p.city, p.state, p.source, p.notes, p.stage, "
         "p.conversation_on, p.not_now_reason, p.not_now_on, p.next_action, p.next_action_on, p.loi_id, p.plan_id, "
         "p.case_study_id, p.created_by, p.created_at, p.updated_at, "
         "l.status as loi_status, l.sent_at as loi_sent_at, l.signed_on as loi_signed_on, "
         "l.plant_name as loi_plant, l.contact_name as loi_contact, "
         "pl.kind as plan_kind, pl.status as plan_status, pl.start_date as plan_start, pl.end_date as plan_end, "
         "pt.name as plan_plant, "
         "cs.id as cs_id, cs.status as cs_status, cs.approved_at as cs_approved_at, cs.title as cs_title, "
         "cs.from_plan as cs_from_plan")
_FROM = (
    "from pipeline_prospect p "
    "left join design_partner_loi l on l.id = p.loi_id "
    "left join plan pl on pl.id = p.plan_id "
    "left join plant pt on pt.id = pl.plant_id "
    "left join lateral (select c.id, c.status, c.approved_at, c.title, p.case_study_id is null as from_plan "
    "  from case_study c "
    "  where (p.case_study_id is not null and c.id = p.case_study_id) "
    "     or (p.case_study_id is null and p.plan_id is not null and c.plan_id = p.plan_id "
    "         and c.status <> 'withdrawn' and not c.demo_data) "
    "  order by c.approved_at desc nulls last, c.id desc limit 1) cs on true"
)
_SELECT = f"select {_COLS} {_FROM}"


def _row(r: Any) -> Prospect:
    links = LinkFacts(
        loi_id=r.loi_id, loi_status=r.loi_status, loi_sent_at=r.loi_sent_at, loi_signed_on=r.loi_signed_on,
        loi_label=f"{r.loi_plant} · {r.loi_contact}" if r.loi_id and r.loi_plant else None,
        plan_id=r.plan_id, plan_kind=r.plan_kind, plan_status=r.plan_status, plan_start=r.plan_start,
        plan_end=r.plan_end, plan_label=(f"{r.plan_plant} · {r.plan_kind} from {r.plan_start.isoformat()}"
                                         if r.plan_id and r.plan_plant else None),
        case_study_id=r.cs_id, case_study_status=r.cs_status, case_study_approved_at=r.cs_approved_at,
        case_study_label=r.cs_title, case_study_from_plan=bool(r.cs_from_plan) if r.cs_id else False,
    )
    return Prospect(
        id=r.id, organisation=r.organisation, kind=r.kind, person_name=r.person_name, person_role=r.person_role,
        city=r.city, state=r.state, source=r.source, notes=r.notes, hand_stage=r.stage,
        conversation_on=r.conversation_on, not_now_reason=r.not_now_reason, not_now_on=r.not_now_on,
        next_action=r.next_action, next_action_on=r.next_action_on, links=links, created_by=r.created_by,
        created_at=r.created_at, updated_at=r.updated_at,
    )


def get(s: ServiceSession, prospect_id: UUID) -> Prospect:
    r = one_or_none(s, f"{_SELECT} where p.id = :id", id=prospect_id)
    if r is None:
        raise StoreNotFound(f"prospect {prospect_id} not found",
                            details={"table": "pipeline_prospect", "id": str(prospect_id)})
    return _row(r)


def list_prospects(s: ServiceSession, *, cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[Prospect]:
    return paged_by_id(s, "pipeline", f"select * from (select {_COLS} {_FROM}) x", [], {}, cursor, limit, _row)


def list_all(s: ServiceSession, *, limit: int = MAX_PROSPECTS) -> list[Prospect]:
    """Every prospect (bounded by MAX_PROSPECTS): the summary, the due list and the CSV export."""
    return [_row(r) for r in rows(s, f"{_SELECT} order by p.id limit :lim", lim=limit)]


def _count(s: ServiceSession) -> int:
    return int(one_or_none(s, "select count(*) as n from pipeline_prospect").n)


def _insert(s: ServiceSession, c: ProspectIn, *, stage: str, conversation_on: Optional[date],
            not_now_reason: Optional[str], today: date, created_by: Optional[UUID]) -> UUID:
    pid = uuid7()
    one_or_none(
        s,
        "insert into pipeline_prospect (id, organisation, kind, person_name, person_role, city, state, source, notes, "
        "stage, conversation_on, not_now_reason, not_now_on, next_action, next_action_on, created_by) values (:id, :o, "
        ":k, :pn, :pr, :c, :st, :src, :n, :stage, :conv, :nn, :nnon, :na, :naon, :by) returning id",
        id=pid, o=c.organisation, k=c.kind, pn=c.person_name, pr=c.person_role, c=c.city, st=c.state, src=c.source,
        n=c.notes, stage=stage, conv=conversation_on, nn=not_now_reason, nnon=today if not_now_reason else None,
        na=c.next_action, naon=c.next_action_on, by=created_by,
    )
    return pid


def create(s: ServiceSession, x: ProspectIn, *, today: date, created_by: Optional[UUID] = None) -> Prospect:
    c = clean(x)
    if _count(s) >= MAX_PROSPECTS:
        raise _bad("prospect", f"the pipeline holds at most {MAX_PROSPECTS} prospects")
    return get(s, _insert(s, c, stage="contacted", conversation_on=None, not_now_reason=None, today=today,
                          created_by=created_by))


def _set(s: ServiceSession, prospect_id: UUID, sets: str, **params: Any) -> Prospect:
    r = one_or_none(s, f"update pipeline_prospect set {sets}, updated_at = now() where id = :id returning id",
                    id=prospect_id, **params)
    if r is None:
        raise StoreNotFound(f"prospect {prospect_id} not found",
                            details={"table": "pipeline_prospect", "id": str(prospect_id)})
    return get(s, prospect_id)


def update(s: ServiceSession, prospect_id: UUID, x: ProspectIn) -> Prospect:
    c = clean(x)
    return _set(s, prospect_id, "organisation = :o, kind = :k, person_name = :pn, person_role = :pr, city = :c, "
                "state = :st, source = :src, notes = :n, next_action = :na, next_action_on = :naon",
                o=c.organisation, k=c.kind, pn=c.person_name, pr=c.person_role, c=c.city, st=c.state, src=c.source,
                n=c.notes, na=c.next_action, naon=c.next_action_on)


def set_stage(s: ServiceSession, prospect_id: UUID, to: str, *, on: date) -> Prospect:
    """Hand stages only. Later stages come from the linked letter, pilot or case study."""
    if to not in HAND_STAGES:
        raise StoreInvalidTransition(
            f"'{STAGE_LABEL.get(to, to)}' is set by its record: link the letter of intent, pilot plan or case study",
            details={"to": to})
    get(s, prospect_id)
    if to == "contacted":
        return _set(s, prospect_id, "stage = 'contacted', conversation_on = null")
    return _set(s, prospect_id, "stage = 'conversation_held', conversation_on = coalesce(conversation_on, :on)", on=on)


def park(s: ServiceSession, prospect_id: UUID, reason: str, *, on: date) -> Prospect:
    return _set(s, prospect_id, "not_now_reason = :r, not_now_on = :on", r=_req(reason, "reason", MAX_REASON), on=on)


def unpark(s: ServiceSession, prospect_id: UUID) -> Prospect:
    return _set(s, prospect_id, "not_now_reason = null, not_now_on = null")


_UNSET: Any = object()


def _check_link(s: ServiceSession, prospect_id: UUID, column: str, rid: UUID) -> None:
    holder = one_or_none(s, f"select id from pipeline_prospect where {column} = :r and id <> :p", r=rid, p=prospect_id)
    if holder is not None:
        raise StoreInvalidTransition("that record is already linked to another prospect",
                                     details={"field": column, "prospect_id": str(holder.id)})
    if column == "loi_id":
        if one_or_none(s, "select 1 from design_partner_loi where id = :r", r=rid) is None:
            raise StoreNotFound(f"letter of intent {rid} not found", details={"table": "design_partner_loi"})
    elif column == "plan_id":
        r = one_or_none(s, "select kind, case_study_tenant_is_demo(tenant_id) as demo from plan where id = :r", r=rid)
        if r is None:
            raise StoreNotFound(f"plan {rid} not found", details={"table": "plan"})
        if r.demo:
            raise _bad("plan_id", "that plan belongs to a demo or Try-it tenant; link a real plant's pilot")
        if r.kind != "pilot":
            raise _bad("plan_id", "link the pilot plan")
    else:
        r = one_or_none(s, "select demo_data from case_study where id = :r", r=rid)
        if r is None:
            raise StoreNotFound(f"case study {rid} not found", details={"table": "case_study"})
        if r.demo_data:
            raise _bad("case_study_id", "that case study is demo data; link a real plant's case study")


def link(s: ServiceSession, prospect_id: UUID, *, loi_id: Any = _UNSET, plan_id: Any = _UNSET,
         case_study_id: Any = _UNSET) -> Prospect:
    """Link (an id) or unlink (None) the letter of intent, pilot plan or case study. Omitted ones stay."""
    get(s, prospect_id)
    sets: list[str] = []
    params: dict[str, Any] = {}
    for column, v in (("loi_id", loi_id), ("plan_id", plan_id), ("case_study_id", case_study_id)):
        if v is _UNSET:
            continue
        if v is not None:
            _check_link(s, prospect_id, column, v)
        sets.append(f"{column} = :{column}")
        params[column] = v
    if not sets:
        return get(s, prospect_id)
    return _set(s, prospect_id, ", ".join(sets), **params)


def delete(s: ServiceSession, prospect_id: UUID) -> None:
    if one_or_none(s, "delete from pipeline_prospect where id = :id returning id", id=prospect_id) is None:
        raise StoreNotFound(f"prospect {prospect_id} not found",
                            details={"table": "pipeline_prospect", "id": str(prospect_id)})


def import_rows(s: ServiceSession, got: list[ImportRow], *, today: date,
                created_by: Optional[UUID] = None) -> ImportResult:
    """Create the parsed rows. A row whose organisation and person match an existing prospect is skipped."""
    seen = {(r.organisation.lower(), (r.person_name or "").lower())
            for r in rows(s, "select organisation, person_name from pipeline_prospect limit :lim", lim=MAX_PROSPECTS)}
    room = MAX_PROSPECTS - len(seen)
    created: list[Prospect] = []
    skipped: list[tuple[int, str]] = []
    notes: list[tuple[int, str]] = []
    for r in got:
        key = (r.prospect.organisation.lower(), (r.prospect.person_name or "").lower())
        if key in seen:
            skipped.append((r.line, "already in the pipeline (same organisation and person)"))
            continue
        if room <= 0:
            skipped.append((r.line, f"the pipeline holds at most {MAX_PROSPECTS} prospects"))
            continue
        pid = _insert(s, clean(r.prospect), stage=r.stage, conversation_on=r.conversation_on,
                      not_now_reason=r.not_now_reason, today=today, created_by=created_by)
        seen.add(key)
        room -= 1
        created.append(get(s, pid))
        if r.note:
            notes.append((r.line, r.note))
    return ImportResult(created=created, skipped=skipped, notes=notes)


def link_options(s: ServiceSession, *, limit: int = 200) -> LinkOptions:
    """What can be linked: letters of intent, real pilot plans and real case studies, newest first."""
    held = {}
    for r in rows(s, "select id, loi_id, plan_id, case_study_id from pipeline_prospect where loi_id is not null "
                     "or plan_id is not null or case_study_id is not null limit :lim", lim=MAX_PROSPECTS):
        for v in (r.loi_id, r.plan_id, r.case_study_id):
            if v is not None:
                held[v] = r.id
    lois = [LinkOption(id=r.id, label=f"{r.plant_name} · {r.contact_name}", status=r.status, detail=r.line_name,
                       linked_to=held.get(r.id))
            for r in rows(s, "select id, plant_name, contact_name, line_name, status from design_partner_loi "
                             "order by id desc limit :lim", lim=limit)]
    plans = [LinkOption(id=r.id, label=f"{r.plant} ({r.tenant})", status=r.status,
                        detail=f"{r.start_date.isoformat()} to {r.end_date.isoformat()}", linked_to=held.get(r.id))
             for r in rows(s, "select p.id, p.status, p.start_date, p.end_date, pt.name as plant, t.name as tenant "
                              "from plan p join plant pt on pt.id = p.plant_id join tenant t on t.id = p.tenant_id "
                              "where p.kind = 'pilot' and not case_study_tenant_is_demo(p.tenant_id) "
                              "order by p.id desc limit :lim", lim=limit)]
    studies = [LinkOption(id=r.id, label=r.title, status=r.status, linked_to=held.get(r.id))
               for r in rows(s, "select id, title, status from case_study where not demo_data "
                                "order by id desc limit :lim", lim=limit)]
    return LinkOptions(lois=lois, plans=plans, case_studies=studies)
