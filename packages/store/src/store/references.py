"""Reference stories and reference calls (brief 119): trust from proof the next plant can check.

* A story is drafted only from an ENDED pilot plan (brief 115) and only from what a person CONFIRMED: pilot results
  with ``confirmed_at`` (brief 107) and success criteria with ``confirmed_at``. Those facts are copied into
  ``metrics`` with their source and evidence ids when the story is drafted; the caller cannot pass metrics in.
* Every number in the title, problem, what was found and the quote must appear in a metric (``unbacked_numbers``,
  a fixed rule). It is checked when the story goes to the plant for review and again at approval.
* Status draft -> plant_review -> approved, or withdrawn from any of them. Edits happen in draft or review. The
  plant chooses named (``display_name``) or anonymised (``anonymised_label``) and a person approves with a name.
* Nothing is public before approval: ``public_stories`` reads approved rows only, never names the approver, the
  plant or the evidence ids. Withdrawal removes the story from that list at once.
* ``reference_call``: the plant agrees to take calls (who, their consent, availability). Prospects never see the
  contact; their requests go to the founder (landing page form), who arranges each call.

Nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Iterable, Mapping, Optional, Sequence
from uuid import UUID

from ._sql import Session, execute, one_or_none, paged_by_id, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import TenantSession
from .walkdowns import uuid7

STORY_STATUSES = ("draft", "plant_review", "approved", "withdrawn")
STORY_MOVES: dict[str, tuple[str, ...]] = {
    "draft": ("plant_review", "withdrawn"),
    "plant_review": ("draft", "approved", "withdrawn"),
    "approved": ("withdrawn",),
    "withdrawn": (),
}
EDITABLE = ("draft", "plant_review")
CALL_STATUSES = ("active", "paused", "withdrawn")
SOURCES = ("pilot_result", "pilot_criteria", "plan")
MAX_TITLE, MAX_PROBLEM, MAX_FOUND, MAX_QUOTE, MAX_NAME = 160, 1500, 2500, 600, 120
MAX_PUBLIC = 50
MAX_METRICS = 40
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


# ---- types ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class PilotFacts:
    """What a story may say: the plan's confirmed facts (metrics) and the goals agreed at the start."""
    plan_id: UUID
    start_date: date
    end_date: date
    metrics: list[dict[str, Any]]
    goals: list[str]


@dataclass(frozen=True)
class Story:
    id: UUID
    plan_id: UUID
    status: str
    anonymised: bool
    anonymised_label: Optional[str]
    display_name: Optional[str]
    title: str
    problem: str
    found: str
    quote: Optional[str]
    quote_by: Optional[str]
    metrics: list[dict[str, Any]]
    ai_model: Optional[str]
    approved_by_name: Optional[str]
    approved_at: Optional[datetime]
    withdrawn_at: Optional[datetime]
    created_by: Optional[UUID]
    created_at: datetime
    updated_at: datetime

    @property
    def who(self) -> Optional[str]:
        """How the story names the plant in public: the anonymised label, or the name the plant chose."""
        return self.anonymised_label if self.anonymised else self.display_name


@dataclass(frozen=True)
class PublicMetric:
    label: str
    value: float
    unit: Optional[str]
    target: Optional[float]
    met: Optional[bool]


@dataclass(frozen=True)
class PublicStory:
    """An approved story as prospects see it. No approver, plant name (unless named), tenant or evidence ids."""
    id: UUID
    who: str
    title: str
    problem: str
    found: str
    quote: Optional[str]
    quote_by: Optional[str]
    metrics: tuple[PublicMetric, ...]
    approved_on: date
    call_available: bool


@dataclass(frozen=True)
class ReferenceCall:
    id: UUID
    story_id: Optional[UUID]
    contact_name: str
    contact_role: str
    contact_email: Optional[str]
    consent_by_name: str
    consented_at: datetime
    availability: str
    max_calls_per_quarter: int
    status: str
    updated_at: datetime


# ---- the fixed rules (pure) ----------------------------------------------------------------------

def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _num(v: Any) -> float | int:
    f = float(v)
    return int(f) if f.is_integer() else round(f, 2)


def _norm(n: str) -> str:
    n = n.replace(",", "")
    if "." in n:
        n = n.rstrip("0").rstrip(".")
    return n or "0"


def numbers_in(text: str) -> list[str]:
    return [m.group(0).rstrip(",.") for m in _NUM.finditer(text or "")]


def allowed_numbers(metrics: Iterable[Mapping[str, Any]]) -> set[str]:
    out: set[str] = set()
    for m in metrics:
        for v in (m.get("value"), m.get("target")):
            if v is not None:
                out.add(_norm(str(_num(v))))
        out.update(_norm(n) for n in numbers_in(str(m.get("label") or "")))
    return out


def unbacked_numbers(text: str, metrics: Iterable[Mapping[str, Any]]) -> list[str]:
    """Numbers written in ``text`` that no confirmed fact carries (value, target or its label). Empty = fine."""
    ok = allowed_numbers(metrics)
    return [n for n in numbers_in(text) if _norm(n) not in ok]


def build_metrics(*, plan_id: UUID, start_date: date, end_date: date, results: Iterable[Any],
                  criteria: Iterable[Any], criteria_info: Mapping[str, tuple[str, str]]) -> list[dict[str, Any]]:
    """The story's facts. Only confirmed results (confirmed_at set) and confirmed criteria (confirmed_at set and an
    observed value) are taken; each keeps its source and evidence. The pilot length comes from the plan's dates."""
    out: list[dict[str, Any]] = []
    for r in results:
        if getattr(r, "confirmed_at", None) is None:
            continue
        out.append({"key": f"result:{r.id}", "label": r.summary, "value": _num(r.value), "unit": r.unit,
                    "source": f"pilot_result:{r.id}", "evidence": list(getattr(r, "evidence_ids", []) or []),
                    "confirmed_at": r.confirmed_at.isoformat(timespec="seconds")})
    for c in criteria:
        if getattr(c, "confirmed_at", None) is None or c.observed is None:
            continue
        label, unit = criteria_info.get(c.criterion, (c.criterion.replace("_", " "), ""))
        label = label.replace("{t}", f"{float(c.target):g}")          # a template takes the agreed target
        out.append({"key": f"criterion:{c.criterion}", "label": label, "value": _num(c.observed), "unit": unit or None,
                    "target": _num(c.target), "met": bool(c.met), "source": f"pilot_criteria:{c.criterion}",
                    "evidence": [str(e.get("ref") or e.get("text")) for e in (c.evidence or [])][:20],
                    "confirmed_at": c.confirmed_at.isoformat(timespec="seconds")})
    out = out[:MAX_METRICS - 1]
    out.append({"key": "plan:days", "label": "Pilot length", "value": (end_date - start_date).days + 1,
                "unit": "days", "source": f"plan:{plan_id}", "evidence": [f"plan:{plan_id}"]})
    return out


def has_confirmed_result(metrics: Sequence[Mapping[str, Any]]) -> bool:
    return any(str(m.get("source", "")).split(":")[0] in ("pilot_result", "pilot_criteria") for m in metrics)


def _text(name: str, v: Optional[str], limit: int, *, required: bool = False) -> Optional[str]:
    if v is None:
        if required:
            raise _bad(name, f"{name} is required")
        return None
    if not isinstance(v, str):
        raise _bad(name, f"{name} must be text")
    v = v.strip()
    if required and not v:
        raise _bad(name, f"{name} is required")
    if len(v) > limit:
        raise _bad(name, f"{name} is at most {limit} characters", max_length=limit)
    return v


def _short(name: str, v: Optional[str], *, low: int = 1) -> Optional[str]:
    v = " ".join(v.split()) if isinstance(v, str) else v
    if v is None or v == "":
        return None
    if not low <= len(v) <= MAX_NAME:
        raise _bad(name, f"{name} must be {low} to {MAX_NAME} characters")
    return v


def check_numbers(story: Story) -> None:
    """The fixed rule: every number in the story's words is carried by a confirmed fact."""
    for field_name in ("title", "problem", "found", "quote"):
        bad = unbacked_numbers(getattr(story, field_name) or "", story.metrics)
        if bad:
            raise _bad(field_name, f"the number {bad[0]} in the {field_name} is not in a confirmed pilot result",
                       numbers=bad)


def check_who(story: Story) -> None:
    if story.anonymised and not story.anonymised_label:
        raise _bad("anonymised_label", "an anonymised story needs a label, e.g. \"Tier 1 automotive supplier, Ohio\"")
    if not story.anonymised and not story.display_name:
        raise _bad("display_name", "a named story needs the company name the plant wants shown")


# ---- stories -------------------------------------------------------------------------------------

_STORY = ("id, plan_id, status, anonymised, anonymised_label, display_name, title, problem, found, quote, quote_by, "
          "metrics, ai_model, approved_by_name, approved_at, withdrawn_at, created_by, created_at, updated_at")


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _story(r: Any) -> Story:
    return Story(id=r.id, plan_id=r.plan_id, status=r.status, anonymised=r.anonymised,
                 anonymised_label=r.anonymised_label, display_name=r.display_name, title=r.title, problem=r.problem,
                 found=r.found, quote=r.quote, quote_by=r.quote_by, metrics=_json(r.metrics, []), ai_model=r.ai_model,
                 approved_by_name=r.approved_by_name, approved_at=r.approved_at, withdrawn_at=r.withdrawn_at,
                 created_by=r.created_by, created_at=r.created_at, updated_at=r.updated_at)


def pilot_facts(s: TenantSession, plan_id: UUID, *, criteria_info: Mapping[str, tuple[str, str]]) -> PilotFacts:
    """The confirmed facts of an ended pilot plan. ``criteria_info`` maps a criterion key to (label, or a template with {t} for the agreed target, unit), from
    rules.pricing. Refused before the pilot ends and when nothing was confirmed."""
    plan = one_or_none(s, "select id, kind, status, line_id, start_date, end_date from plan where id = :id", id=plan_id)
    if plan is None:
        raise StoreNotFound(f"plan {plan_id} not found", details={"table": "plan", "id": str(plan_id)})
    if plan.kind != "pilot":
        raise _bad("plan_id", "a reference story is drafted from a pilot plan")
    if plan.status != "ended":
        raise StoreInvalidTransition("draft the story when the pilot has ended", details={"status": plan.status})
    crit = rows(s, "select criterion, target, observed, met, evidence, confirmed_at from pilot_criteria "
                   "where plan_id = :p and confirmed_at is not null order by position", p=plan_id)
    crit = [_Crit(r.criterion, float(r.target), None if r.observed is None else float(r.observed), r.met,
                  _json(r.evidence, []), r.confirmed_at) for r in crit]
    pilot = one_or_none(s, "select id, goals from pilot where line_id = :l", l=plan.line_id) if plan.line_id else None
    results = [] if pilot is None else rows(
        s, "select id, value, unit, summary, evidence_ids, confirmed_at from pilot_result "
           "where pilot_id = :p and confirmed_at is not null order by id limit :n", p=pilot.id, n=MAX_METRICS)
    metrics = build_metrics(plan_id=plan.id, start_date=plan.start_date, end_date=plan.end_date, results=results,
                            criteria=crit, criteria_info=criteria_info)
    if not has_confirmed_result(metrics):
        raise StoreInvalidTransition("the pilot has no confirmed result yet; a person confirms results first",
                                     details={"plan_id": str(plan_id)})
    goals = [] if pilot is None else [str(g) for g in _json(pilot.goals, [])]
    return PilotFacts(plan_id=plan.id, start_date=plan.start_date, end_date=plan.end_date, metrics=metrics,
                      goals=goals)


@dataclass(frozen=True)
class _Crit:
    criterion: str
    target: float
    observed: Optional[float]
    met: Optional[bool]
    evidence: list[dict[str, Any]]
    confirmed_at: Optional[datetime]


def create_story(s: TenantSession, plan_id: UUID, *, criteria_info: Mapping[str, tuple[str, str]], title: str,
                 problem: str = "", found: str = "", ai_model: Optional[str] = None) -> Story:
    """A draft story. Its metrics are read here from the plan's confirmed facts; the caller passes words only."""
    title = _text("title", title, MAX_TITLE, required=True)
    problem = _text("problem", problem, MAX_PROBLEM) or ""
    found = _text("found", found, MAX_FOUND) or ""
    facts = pilot_facts(s, plan_id, criteria_info=criteria_info)
    sid = uuid7()
    execute(s, "insert into reference_story (id, tenant_id, plan_id, title, problem, found, metrics, ai_model, "
               "created_by) values (:id, :t, :p, :ti, :pr, :fo, cast(:m as jsonb), :ai, :u)",
            id=sid, t=s.tenant_id, p=plan_id, ti=title, pr=problem, fo=found, m=json.dumps(facts.metrics),
            ai=(ai_model or None) and ai_model[:120], u=s.user_id)
    return get_story(s, sid)


def get_story(s: TenantSession, story_id: UUID) -> Story:
    r = one_or_none(s, f"select {_STORY} from reference_story where id = :id", id=story_id)
    if r is None:
        raise StoreNotFound(f"reference story {story_id} not found",
                            details={"table": "reference_story", "id": str(story_id)})
    return _story(r)


def list_stories(s: TenantSession, *, plan_id: Optional[UUID] = None, cursor: Optional[str] = None,
                 limit: Optional[int] = None) -> Page[Story]:
    where, params = ([], {}) if plan_id is None else (["plan_id = :p"], {"p": plan_id})
    return paged_by_id(s, "reference_story", f"select {_STORY} from reference_story", where, params, cursor, limit,
                       _story)


_UNSET: Any = object()


def update_story(s: TenantSession, story_id: UUID, *, title: Any = _UNSET, problem: Any = _UNSET, found: Any = _UNSET,
                 quote: Any = _UNSET, quote_by: Any = _UNSET, anonymised: Any = _UNSET,
                 anonymised_label: Any = _UNSET, display_name: Any = _UNSET) -> Story:
    """The plant's edits (draft or in review). Pass None to clear an optional field. Metrics never change here."""
    cur = get_story(s, story_id)
    if cur.status not in EDITABLE:
        raise StoreInvalidTransition(f"a {cur.status} story cannot be edited; withdraw it and draft a new one",
                                     details={"status": cur.status})
    sets: dict[str, Any] = {}
    if title is not _UNSET:
        sets["title"] = _text("title", title, MAX_TITLE, required=True)
    if problem is not _UNSET:
        sets["problem"] = _text("problem", problem, MAX_PROBLEM) or ""
    if found is not _UNSET:
        sets["found"] = _text("found", found, MAX_FOUND) or ""
    if quote is not _UNSET:
        sets["quote"] = _text("quote", quote, MAX_QUOTE) or None
    if quote_by is not _UNSET:
        sets["quote_by"] = _short("quote_by", quote_by)
    if anonymised is not _UNSET:
        if not isinstance(anonymised, bool):
            raise _bad("anonymised", "anonymised is true or false")
        sets["anonymised"] = anonymised
    if anonymised_label is not _UNSET:
        sets["anonymised_label"] = _short("anonymised_label", anonymised_label, low=3)
    if display_name is not _UNSET:
        sets["display_name"] = _short("display_name", display_name, low=2)
    q = sets["quote"] if "quote" in sets else cur.quote
    qb = sets["quote_by"] if "quote_by" in sets else cur.quote_by
    if q and not qb:
        raise _bad("quote_by", "a quote needs who said it (a role, e.g. \"Maintenance manager\")")
    if not sets:
        return cur
    cols = ", ".join(f"{k} = :{k}" for k in sets)
    execute(s, f"update reference_story set {cols}, updated_at = now() where id = :id and status = :st",
            id=story_id, st=cur.status, **sets)
    return get_story(s, story_id)


def _move(s: TenantSession, story_id: UUID, to: str, extra: str = "", **params: Any) -> Story:
    cur = get_story(s, story_id)
    if to not in STORY_MOVES[cur.status]:
        raise StoreInvalidTransition(f"a {cur.status} story cannot become {to}",
                                     details={"from": cur.status, "to": to, "allowed": list(STORY_MOVES[cur.status])})
    n = execute(s, f"update reference_story set status = :to{extra}, updated_at = now() where id = :id and status = :f",
                to=to, id=story_id, f=cur.status, **params)
    if n != 1:
        raise StoreInvalidTransition("the story changed meanwhile; reload it", details={"from": cur.status})
    return get_story(s, story_id)


def submit_for_review(s: TenantSession, story_id: UUID) -> Story:
    """Draft -> plant review. The words must be there and every number must be a confirmed one."""
    cur = get_story(s, story_id)
    if cur.status == "draft":
        if not cur.found.strip():
            raise _bad("found", "say what Racklore found before sending the story for review")
        check_numbers(cur)
    return _move(s, story_id, "plant_review")


def send_back(s: TenantSession, story_id: UUID) -> Story:
    return _move(s, story_id, "draft")


def approve(s: TenantSession, story_id: UUID, *, approved_by_name: str) -> Story:
    """A person at the plant approves the story with their name. Only now can it be public."""
    name = _short("approved_by_name", approved_by_name)
    if not name:
        raise _bad("approved_by_name", "the approver's name is required")
    cur = get_story(s, story_id)
    if cur.status == "plant_review":
        check_who(cur)
        check_numbers(cur)
    return _move(s, story_id, "approved", ", approved_by_name = :n, approved_at = now()", n=name)


def withdraw(s: TenantSession, story_id: UUID) -> Story:
    """Withdrawal removes the story everywhere: it leaves the public list at once."""
    return _move(s, story_id, "withdrawn", ", withdrawn_at = now()")


# ---- public (read-only, service role) --------------------------------------------------------------

_PUBLIC_SQL = """
select st.id, st.anonymised, st.anonymised_label, st.display_name, st.title, st.problem, st.found, st.quote,
       st.quote_by, st.metrics, st.approved_at,
       exists (select 1 from reference_call c where c.tenant_id = st.tenant_id and c.status = 'active') as call_ok
from reference_story st
where st.status = 'approved' and st.approved_at is not null and st.approved_by_name is not null
order by st.approved_at desc, st.id desc
limit :n
"""


def public_stories(s: Session, *, limit: int = MAX_PUBLIC) -> list[PublicStory]:
    """Approved stories only, newest first, as prospects see them (use store.public_lookup.public_session)."""
    out: list[PublicStory] = []
    for r in rows(s, _PUBLIC_SQL, n=max(1, min(int(limit), MAX_PUBLIC))):
        who = r.anonymised_label if r.anonymised else r.display_name
        if not who:
            continue
        metrics = tuple(PublicMetric(label=str(m.get("label", "")), value=float(m.get("value", 0)),
                                     unit=m.get("unit"), target=None if m.get("target") is None else float(m["target"]),
                                     met=m.get("met")) for m in _json(r.metrics, []))
        out.append(PublicStory(id=r.id, who=who, title=r.title, problem=r.problem, found=r.found, quote=r.quote,
                               quote_by=r.quote_by, metrics=metrics, approved_on=r.approved_at.date(),
                               call_available=bool(r.call_ok)))
    return out


# ---- reference calls -------------------------------------------------------------------------------

_CALL = ("id, story_id, contact_name, contact_role, contact_email, consent_by_name, consented_at, availability, "
         "max_calls_per_quarter, status, updated_at")


def _call(r: Any) -> ReferenceCall:
    return ReferenceCall(id=r.id, story_id=r.story_id, contact_name=r.contact_name, contact_role=r.contact_role,
                         contact_email=r.contact_email, consent_by_name=r.consent_by_name, consented_at=r.consented_at,
                         availability=r.availability, max_calls_per_quarter=r.max_calls_per_quarter, status=r.status,
                         updated_at=r.updated_at)


def get_call(s: TenantSession) -> Optional[ReferenceCall]:
    r = one_or_none(s, f"select {_CALL} from reference_call limit 1")
    return _call(r) if r else None


def set_call(s: TenantSession, *, contact_name: str, contact_role: str, consent_by_name: str, availability: str,
             contact_email: Optional[str] = None, max_calls_per_quarter: int = 2,
             story_id: Optional[UUID] = None) -> ReferenceCall:
    """The plant agrees to take reference calls (one record per company; setting it again replaces it and renews
    the consent). The founder arranges each call; prospects never get these details."""
    name = _short("contact_name", contact_name)
    role = _short("contact_role", contact_role)
    consent = _short("consent_by_name", consent_by_name)
    if not name or not role:
        raise _bad("contact_name", "who can be called: a name and a role")
    if not consent:
        raise _bad("consent_by_name", "the name of the person giving consent is required")
    avail = _text("availability", availability, 300, required=True)
    email = (contact_email or "").strip() or None
    if email is not None and (len(email) > 200 or not EMAIL.match(email)):
        raise _bad("contact_email", "contact email is not a valid address")
    if not isinstance(max_calls_per_quarter, int) or not 1 <= max_calls_per_quarter <= 12:
        raise _bad("max_calls_per_quarter", "1 to 12 calls a quarter")
    if story_id is not None:
        get_story(s, story_id)
    r = one_or_none(s, f"insert into reference_call (id, tenant_id, story_id, contact_name, contact_role, contact_email, "
                       f"consent_by_name, availability, max_calls_per_quarter, created_by) values (:id, :t, :st, :n, :r, "
                       f":e, :c, :a, :m, :u) on conflict (tenant_id) do update set story_id = excluded.story_id, "
                       f"contact_name = excluded.contact_name, contact_role = excluded.contact_role, "
                       f"contact_email = excluded.contact_email, consent_by_name = excluded.consent_by_name, "
                       f"consented_at = now(), availability = excluded.availability, "
                       f"max_calls_per_quarter = excluded.max_calls_per_quarter, status = 'active', updated_at = now() "
                       f"returning {_CALL}",
                    id=uuid7(), t=s.tenant_id, st=story_id, n=name, r=role, e=email, c=consent, a=avail,
                    m=max_calls_per_quarter, u=s.user_id)
    return _call(r)


def set_call_status(s: TenantSession, status: str) -> ReferenceCall:
    """Pause, resume or withdraw the agreement to take calls."""
    if status not in CALL_STATUSES:
        raise _bad("status", f"status must be one of {', '.join(CALL_STATUSES)}")
    r = one_or_none(s, f"update reference_call set status = :st, updated_at = now() returning {_CALL}", st=status)
    if r is None:
        raise StoreNotFound("no reference call agreement yet", details={"table": "reference_call"})
    return _call(r)


__all__ = ["CALL_STATUSES", "EDITABLE", "PilotFacts", "PublicMetric", "PublicStory", "ReferenceCall", "STORY_MOVES",
           "STORY_STATUSES", "Story", "allowed_numbers", "approve", "build_metrics", "check_numbers", "check_who",
           "create_story", "get_call", "get_story", "has_confirmed_result", "list_stories", "numbers_in", "pilot_facts",
           "public_stories", "send_back", "set_call", "set_call_status", "submit_for_review", "unbacked_numbers",
           "update_story", "withdraw"]
