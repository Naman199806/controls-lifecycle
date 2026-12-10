"""In-memory stand-in for store.case_studies (same transitions, signed-link rules and errors), reading the plan from
FakePlans, confirmed results from FakePilots and work orders / project results the test sets. Shared by the route and
e2e tests. The real repository is covered in packages/store/tests/test_case_studies_db.py; the metric rule is the real
rules.case_study, called by the route."""
from __future__ import annotations

import itertools
import secrets
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from uuid import UUID

import store
from store import case_studies as real
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.pagination import Page

_seq = itertools.count(1)


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class FakeOrder:
    id: str
    opened_at: datetime
    closed_at: Optional[datetime]
    type: str = "corrective"


def orders_for(start, *, before_hours, after_hours, day0=None):
    """Corrective work orders: ``before_hours`` repairs in the 30 days before ``start`` (every 2 days from day -28),
    ``after_hours`` from day 1 after it (rules.impact compares those two 30-day windows)."""
    out = []
    t0 = datetime(start.year, start.month, start.day, 8, tzinfo=timezone.utc)
    for i, h in enumerate(before_hours):
        o = t0 - timedelta(days=28 - 2 * i)
        out.append(FakeOrder(f"b{i}", o, o + timedelta(hours=h)))
    for i, h in enumerate(after_hours):
        o = t0 + timedelta(days=1 + 2 * i)
        out.append(FakeOrder(f"a{i}", o, o + timedelta(hours=h)))
    return out


class FakeCaseStudies:
    MOVES = real.MOVES
    TOKEN_PREFIX = real.TOKEN_PREFIX

    def __init__(self, plans, pilots):
        self.plans = plans
        self.pilots = pilots
        self.orders: dict[str, list[Any]] = {}            # line id -> work orders
        self.projects: dict[str, list[tuple]] = {}        # line id -> [(project id, result)]
        self.demo_tenants: set[str] = set()
        self.studies: dict[UUID, tuple[str, real.CaseStudy]] = {}
        self.tokens: dict[str, UUID] = {}                 # sha256 -> study id

    # ---- facts
    def _plan(self, s, plan_id):
        plan = self.plans.get_plan(s, plan_id)
        if plan.kind != "pilot":
            raise StoreInvalidInput("a case study is built from a pilot plan")
        if plan.status != "ended":
            raise StoreInvalidTransition("build the case study when the pilot has ended")
        return plan

    def pilot_facts(self, s, plan_id):
        plan = self._plan(s, plan_id)
        pilot = self.pilots.pilot_for_line(s, plan.line_id) if plan.line_id else None
        results = self.pilots.list_results(s, pilot.id, confirmed_only=True) if pilot else []
        names = self.plant_names(s, plan_id)
        return real.PilotFacts(plan_id=plan.id, plant_name=names[0] if names else "", line_name=None,
                               start_date=plan.start_date, end_date=plan.end_date, baseline={},
                               orders=self.orders.get(str(plan.line_id), []), results=results,
                               projects=self.projects.get(str(plan.line_id), []))

    def plant_names(self, s, plan_id):
        plan = self.plans.get_plan(s, plan_id)
        out = [store.plants.get(s, plan.plant_id).name]
        if plan.line_id:
            out.append(store.lines.get(s, plan.line_id).name)
        return out

    def is_demo(self, s):
        return str(s.tenant_id) in self.demo_tenants

    # ---- studies
    def create(self, s, plan_id, *, title, metrics, excluded, rule_version, summary="", anonymized_label=None):
        if not (title or "").strip():
            raise StoreInvalidInput("title is required")
        self._plan(s, plan_id)
        if not metrics:
            raise StoreInvalidTransition("the pilot has no measured result a case study may show yet")
        if any(m.get("basis") != "measured" or not m.get("window") for m in metrics):
            raise StoreInvalidInput("every shown result is measured, with its source and data window")
        st = real.CaseStudy(
            id=UUID(int=next(_seq)), plan_id=UUID(str(plan_id)), status="draft", title=title.strip(),
            summary=(summary or "").strip(), anonymized=True,
            anonymized_label=(anonymized_label or "").strip() or real.DEFAULT_LABEL, plant_display_name=None,
            metrics=list(metrics), excluded=list(excluded), rule_version=rule_version, quote_text=None,
            quote_approver_name=None, quote_approver_role=None, quote_approved_at=None, contact_name=None,
            contact_email=None, token_expires_at=None, sent_at=None, change_request=None, approval=None,
            approved_at=None, published_at=None, withdrawn_at=None, demo_data=self.is_demo(s), created_at=_now(),
            updated_at=_now())
        self.studies[st.id] = (str(s.tenant_id), st)
        return st

    def get(self, s, sid):
        got = self.studies.get(UUID(str(sid)))
        if got is None or got[0] != str(s.tenant_id):
            raise StoreNotFound(f"case study {sid} not found")
        return got[1]

    def _put(self, tenant, st):
        self.studies[st.id] = (tenant, replace(st, updated_at=_now()))
        return self.studies[st.id][1]

    def list_studies(self, s, *, plan_id=None, cursor=None, limit=None):
        items = sorted((st for t, st in self.studies.values() if t == str(s.tenant_id)
                        and (plan_id is None or str(st.plan_id) == str(plan_id))), key=lambda x: x.id)
        start = int(cursor) if cursor else 0
        n = limit or 50
        return Page(items=items[start:start + n], next_cursor=str(start + n) if start + n < len(items) else None)

    def update(self, s, sid, **fields):
        cur = self.get(s, sid)
        if cur.status != "draft":
            raise StoreInvalidTransition(f"a {cur.status} study cannot be edited")
        if "title" in fields and not (fields["title"] or "").strip():
            raise StoreInvalidInput("title is required")
        return self._put(str(s.tenant_id), replace(cur, **{k: v.strip() if isinstance(v, str) else v
                                                           for k, v in fields.items()}))

    def _move(self, tenant, cur, to, **extra):
        if to not in real.MOVES[cur.status]:
            raise StoreInvalidTransition(f"a {cur.status} study cannot become {to}")
        return self._put(tenant, replace(cur, status=to, **extra))

    def send_for_approval(self, s, sid, *, contact_name, contact_email=None):
        cur = self.get(s, sid)
        if cur.status != "draft":
            return self._move(str(s.tenant_id), cur, "sent_for_approval"), ""
        if not (contact_name or "").strip():
            raise StoreInvalidInput("contact name is required")
        if not cur.anonymized and not cur.plant_display_name:
            raise StoreInvalidInput("a named study needs the name the plant would be shown as")
        token = real.TOKEN_PREFIX + secrets.token_urlsafe(32)
        self.tokens = {h: i for h, i in self.tokens.items() if i != cur.id}
        self.tokens[real.hash_token(token)] = cur.id
        st = self._move(str(s.tenant_id), cur, "sent_for_approval", contact_name=contact_name.strip(),
                        contact_email=contact_email, sent_at=_now(), token_expires_at=_now() + real.TOKEN_TTL,
                        change_request=None)
        return st, token

    def by_token(self, s, token):
        sid = self.tokens.get(real.hash_token(token or "")) if (token or "").startswith(real.TOKEN_PREFIX) else None
        got = self.studies.get(sid) if sid else None
        if got is None or got[1].status != "sent_for_approval" or got[1].token_expires_at <= _now():
            raise StoreNotFound("this approval link is used, expired or withdrawn")
        return got[1]

    def _use(self, token):
        self.tokens.pop(real.hash_token(token), None)

    def approve_by_token(self, s, token, *, approver_name, approver_role, quote_text=None, plant_name_approved=False):
        cur = self.by_token(s, token)
        tenant = self.studies[cur.id][0]
        if not cur.anonymized and plant_name_approved is not True:
            raise StoreInvalidInput("the study shows the plant's name; approve showing it, or ask for changes")
        now = _now()
        quote = (quote_text or "").strip() or None
        approval = {"approver_name": approver_name.strip(), "approver_role": approver_role.strip(),
                    "approved_at": now.isoformat(timespec="seconds"),
                    "plant_name_approved": bool(plant_name_approved) and not cur.anonymized, "shown_as": cur.who,
                    "quote_given": quote is not None}
        self._use(token)
        return self._move(tenant, cur, "approved", approval=approval, approved_at=now, quote_text=quote,
                          quote_approver_name=approver_name.strip() if quote else None,
                          quote_approver_role=approver_role.strip() if quote else None,
                          quote_approved_at=now if quote else None)

    def request_changes_by_token(self, s, token, *, approver_name, note):
        cur = self.by_token(s, token)
        self._use(token)
        return self._move(self.studies[cur.id][0], cur, "draft", token_expires_at=None,
                          change_request=f"{approver_name.strip()}: {note.strip()}")

    def publish(self, s, sid):
        cur = self.get(s, sid)
        if cur.demo_data or self.is_demo(s):
            raise StoreInvalidTransition("a study from demo data cannot be published")
        return self._move(str(s.tenant_id), cur, "published", published_at=_now())

    def withdraw(self, s, sid):
        cur = self.get(s, sid)
        self.tokens = {h: i for h, i in self.tokens.items() if i != cur.id}
        return self._move(str(s.tenant_id), cur, "withdrawn", withdrawn_at=_now())

    # ---- public (every tenant, published only)
    def public_studies(self, s=None, *, limit=50):
        got = [st for _, st in self.studies.values() if st.status == "published" and not st.demo_data]
        got.sort(key=lambda x: x.published_at, reverse=True)
        return [real.to_public(st) for st in got[:limit]]


@contextmanager
def no_session():
    """The signed-link routes' service session (the fake needs none)."""
    yield None
