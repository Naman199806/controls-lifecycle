"""In-memory stand-in for store.references (same rules, transitions and errors), reading facts from FakePlans and a
pilot fake. Shared by route and e2e tests. The real repository is covered in packages/store/tests/test_references_db.py.
The fixed rules (build_metrics, unbacked_numbers, check_numbers, check_who) are the real ones."""
from __future__ import annotations

import itertools
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import UUID, uuid4

import store
from store import references as real
from store.errors import StoreInvalidInput, StoreInvalidTransition
from store.pagination import Page

_seq = itertools.count(1)


def _now():
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class FakePilot:
    id: UUID
    line_id: UUID
    goals: tuple = ()


@dataclass(frozen=True)
class FakeResult:
    id: UUID
    pilot_id: UUID
    kind: str
    value: float
    unit: str
    summary: str
    evidence_ids: list
    created_at: datetime
    confirmed_by: Optional[UUID] = None
    confirmed_at: Optional[datetime] = None

    @property
    def confirmed(self) -> bool:
        return self.confirmed_at is not None


class FakePilots:
    """The pilot tracker calls the references draft and the e2e flow make (brief 107's shape)."""

    def __init__(self):
        self.pilots: dict[UUID, FakePilot] = {}
        self.results: dict[UUID, FakeResult] = {}

    def start(self, line_id, goals=()):
        p = FakePilot(id=uuid4(), line_id=UUID(str(line_id)), goals=tuple(goals))
        self.pilots[p.id] = p
        return p

    def pilot_for_line(self, s, line_id):
        return next((p for p in self.pilots.values() if str(p.line_id) == str(line_id)), None)

    def get_pilot(self, s, pid):
        got = self.pilots.get(UUID(str(pid)))
        if got is None:
            raise store.StoreNotFound(f"pilot {pid} not found")
        return got

    def add_result(self, s, pid, *, kind, value, unit, summary, evidence_ids=()):
        r = FakeResult(id=uuid4(), pilot_id=self.get_pilot(s, pid).id, kind=kind, value=float(value), unit=unit,
                       summary=summary, evidence_ids=list(evidence_ids), created_at=_now())
        self.results[r.id] = r
        return r

    def confirm_result(self, s, rid):
        cur = self.results[UUID(str(rid))]
        if cur.confirmed:
            raise StoreInvalidTransition("this result is already confirmed")
        self.results[cur.id] = replace(cur, confirmed_by=UUID(s.user_id), confirmed_at=_now())
        return self.results[cur.id]

    def list_results(self, s, pid, *, confirmed_only=False):
        return [r for r in self.results.values() if r.pilot_id == UUID(str(pid)) and (r.confirmed or not confirmed_only)]


class FakeReferences:
    STORY_MOVES = real.STORY_MOVES

    def __init__(self, plans, pilots):
        self.plans = plans
        self.pilots = pilots
        self.stories: dict[UUID, tuple[str, real.Story]] = {}
        self.calls: dict[str, real.ReferenceCall] = {}

    # ---- facts
    def pilot_facts(self, s, plan_id, *, criteria_info):
        plan = self.plans.get_plan(s, plan_id)
        if plan.kind != "pilot":
            raise StoreInvalidInput("a reference story is drafted from a pilot plan")
        if plan.status != "ended":
            raise StoreInvalidTransition("draft the story when the pilot has ended")
        crit = [c for c in self.plans.criteria(s, plan_id) if c.confirmed_at is not None]
        pilot = self.pilots.pilot_for_line(s, plan.line_id) if plan.line_id else None
        results = self.pilots.list_results(s, pilot.id, confirmed_only=True) if pilot else []
        metrics = real.build_metrics(plan_id=plan.id, start_date=plan.start_date, end_date=plan.end_date,
                                     results=results, criteria=crit, criteria_info=criteria_info)
        if not real.has_confirmed_result(metrics):
            raise StoreInvalidTransition("the pilot has no confirmed result yet; a person confirms results first")
        return real.PilotFacts(plan_id=plan.id, start_date=plan.start_date, end_date=plan.end_date, metrics=metrics,
                               goals=list(pilot.goals) if pilot else [])

    # ---- stories
    def create_story(self, s, plan_id, *, criteria_info, title, problem="", found="", ai_model=None):
        if not (title or "").strip():
            raise StoreInvalidInput("title is required")
        facts = self.pilot_facts(s, plan_id, criteria_info=criteria_info)
        st = real.Story(id=UUID(int=next(_seq)), plan_id=UUID(str(plan_id)), status="draft", anonymised=True,
                        anonymised_label=None, display_name=None, title=title.strip(), problem=problem.strip(),
                        found=found.strip(), quote=None, quote_by=None, metrics=facts.metrics, ai_model=ai_model,
                        approved_by_name=None, approved_at=None, withdrawn_at=None,
                        created_by=UUID(s.user_id) if s.user_id else None, created_at=_now(), updated_at=_now())
        self.stories[st.id] = (s.tenant_id, st)
        return st

    def get_story(self, s, sid):
        got = self.stories.get(UUID(str(sid)))
        if got is None or got[0] != s.tenant_id:
            raise store.StoreNotFound(f"reference story {sid} not found")
        return got[1]

    def _put(self, s, st):
        self.stories[st.id] = (s.tenant_id, replace(st, updated_at=_now()))
        return self.stories[st.id][1]

    def list_stories(self, s, *, plan_id=None, cursor=None, limit=None):
        items = [st for t, st in self.stories.values() if t == s.tenant_id
                 and (plan_id is None or str(st.plan_id) == str(plan_id))]
        items.sort(key=lambda x: x.id)
        start = int(cursor) if cursor else 0
        n = limit or 50
        return Page(items=items[start:start + n], next_cursor=str(start + n) if start + n < len(items) else None)

    def update_story(self, s, sid, **fields: Any):
        cur = self.get_story(s, sid)
        if cur.status not in real.EDITABLE:
            raise StoreInvalidTransition(f"a {cur.status} story cannot be edited")
        if "title" in fields and not (fields["title"] or "").strip():
            raise StoreInvalidInput("title is required")
        nxt = replace(cur, **{k: (v.strip() if isinstance(v, str) else v) for k, v in fields.items()})
        if nxt.quote and not nxt.quote_by:
            raise StoreInvalidInput("a quote needs who said it")
        return self._put(s, nxt)

    def _move(self, s, sid, to, **extra):
        cur = self.get_story(s, sid)
        if to not in real.STORY_MOVES[cur.status]:
            raise StoreInvalidTransition(f"a {cur.status} story cannot become {to}")
        return self._put(s, replace(cur, status=to, **extra))

    def submit_for_review(self, s, sid):
        cur = self.get_story(s, sid)
        if cur.status == "draft":
            if not cur.found.strip():
                raise StoreInvalidInput("say what Racklore found before sending the story for review")
            real.check_numbers(cur)
        return self._move(s, sid, "plant_review")

    def send_back(self, s, sid):
        return self._move(s, sid, "draft")

    def approve(self, s, sid, *, approved_by_name):
        name = " ".join((approved_by_name or "").split())
        if not name:
            raise StoreInvalidInput("the approver's name is required")
        cur = self.get_story(s, sid)
        if cur.status == "plant_review":
            real.check_who(cur)
            real.check_numbers(cur)
        return self._move(s, sid, "approved", approved_by_name=name, approved_at=_now())

    def withdraw(self, s, sid):
        return self._move(s, sid, "withdrawn", withdrawn_at=_now())

    # ---- public (every tenant, approved only)
    def public_stories(self, s=None, *, limit=50):
        out = []
        for tenant, st in sorted(self.stories.values(), key=lambda x: x[1].approved_at or _now(), reverse=True):
            if st.status != "approved" or not st.who:
                continue
            call = self.calls.get(tenant)
            out.append(real.PublicStory(
                id=st.id, who=st.who, title=st.title, problem=st.problem, found=st.found, quote=st.quote,
                quote_by=st.quote_by, approved_on=st.approved_at.date(),
                call_available=bool(call and call.status == "active"),
                metrics=tuple(real.PublicMetric(label=m["label"], value=float(m["value"]), unit=m.get("unit"),
                                                target=m.get("target"), met=m.get("met")) for m in st.metrics)))
        return out[:limit]

    # ---- calls
    def get_call(self, s):
        return self.calls.get(s.tenant_id)

    def set_call(self, s, *, contact_name, contact_role, consent_by_name, availability, contact_email=None,
                 max_calls_per_quarter=2, story_id=None):
        if not consent_by_name.strip():
            raise StoreInvalidInput("the name of the person giving consent is required")
        if contact_email and not real.EMAIL.match(contact_email):
            raise StoreInvalidInput("contact email is not a valid address")
        if story_id is not None:
            self.get_story(s, story_id)
        c = real.ReferenceCall(id=uuid4(), story_id=story_id, contact_name=contact_name.strip(),
                               contact_role=contact_role.strip(), contact_email=contact_email,
                               consent_by_name=consent_by_name.strip(), consented_at=_now(),
                               availability=availability.strip(), max_calls_per_quarter=max_calls_per_quarter,
                               status="active", updated_at=_now())
        self.calls[s.tenant_id] = c
        return c

    def set_call_status(self, s, status):
        cur = self.calls.get(s.tenant_id)
        if cur is None:
            raise store.StoreNotFound("no reference call agreement yet")
        self.calls[s.tenant_id] = replace(cur, status=status, updated_at=_now())
        return self.calls[s.tenant_id]
