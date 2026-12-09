"""In-memory stand-ins for store.it_review and the brief-116 clock functions of store.plans (same checks,
transitions and errors). Shared by route and e2e tests; the real repository is covered in
packages/store/tests/test_it_review_db.py."""
from __future__ import annotations

import itertools
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import store
from plans_fake import FakePlans
from store import it_review as real
from store.errors import StoreInvalidInput, StoreInvalidTransition
from v3_harness import FakeSession

_seq = itertools.count(1)
_T0 = datetime(2027, 1, 1, tzinfo=timezone.utc)


def _now():
    return _T0 + timedelta(seconds=next(_seq))


def _uid(v):
    return UUID(str(v))


class FakePlansClock(FakePlans):
    """FakePlans with hold_clock / start_clock (brief 116)."""

    def hold_clock(self, s, pid):
        plan = self.get_plan(s, pid)
        if plan.kind != "pilot":
            raise StoreInvalidInput("only a pilot waits for an IT review")
        if plan.status == "proposed":
            return plan
        if plan.status != "active":
            raise StoreInvalidTransition(f"a {plan.status} pilot cannot wait for an IT review")
        if any(c.confirmed_at for c in self.crit[plan.id]):
            raise StoreInvalidTransition("results are already confirmed on this pilot")
        new = replace(plan, status="proposed")
        self.plans[plan.id] = (s.tenant_id, new)
        return new

    def start_clock(self, s, *, tenant_id, plan_id, start, end):
        got = self.plans.get(_uid(plan_id))
        if got is None or str(got[0]) != str(tenant_id):
            raise store.StoreNotFound(f"plan {plan_id} not found")
        plan = got[1]
        if plan.kind != "pilot" or plan.status != "proposed":
            raise StoreInvalidTransition(f"a {plan.status} {plan.kind} plan cannot start a pilot clock")
        self.plans[plan.id] = (got[0], replace(plan, start_date=start, end_date=end, status="active"))


class FakeItReview:
    STATUSES = real.STATUSES

    def __init__(self, db, plans: FakePlansClock):
        self.db = db
        self.plans = plans
        self.rows: dict[UUID, tuple[str, real.ItReview]] = {}
        self.qs: dict[UUID, tuple[str, real.Question]] = {}

    # ---- helpers
    def _by_plan(self, tenant, plan_id):
        for t, r in self.rows.values():
            if str(t) == str(tenant) and str(r.plan_id) == str(plan_id):
                return r
        return None

    def _by_id(self, tenant, rid):
        got = self.rows.get(_uid(rid))
        if got is None or str(got[0]) != str(tenant):
            raise store.StoreNotFound(f"IT review {rid} not found")
        return got[1]

    def _put(self, tenant, r):
        self.rows[r.id] = (str(tenant), r)
        return r

    def _pilot(self, s, plan_id):
        plan = self.plans.get_plan(s, plan_id)
        if plan.kind != "pilot":
            raise StoreInvalidInput("only a pilot has an IT review")
        return plan

    @staticmethod
    def _text(name, v, limit, required=True):
        v = (v or "").strip()
        if not v:
            if required:
                raise StoreInvalidInput(f"{name} is required")
            return None
        if len(v) > limit:
            raise StoreInvalidInput(f"{name} too long")
        return v

    @staticmethod
    def _email(v):
        v = (v or "").strip() or None
        if v is not None and not real.EMAIL.match(v):
            raise StoreInvalidInput("that is not an email address")
        return v

    # ---- plant admin
    def get_for_plan(self, s, plan_id):
        return self._by_plan(s.tenant_id, plan_id)

    def send_pack(self, s, plan_id, *, nonce, expires_at, reviewer_name=None, reviewer_email=None):
        if not real.NONCE.match(nonce or ""):
            raise StoreInvalidInput("bad nonce")
        name = self._text("reviewer_name", reviewer_name, 120, required=False)
        email = self._email(reviewer_email)
        plan = self._pilot(s, plan_id)
        cur = self._by_plan(s.tenant_id, plan_id)
        if cur is not None and cur.status == "approved":
            raise StoreInvalidTransition("IT already approved this pilot")
        if plan.status != "proposed":
            raise StoreInvalidTransition(f"a {plan.status} pilot is not waiting for an IT review")
        now = _now()
        if cur is None:
            cur = real.ItReview(id=uuid4(), plan_id=plan.id, status="pack_sent", reviewer_name=name,
                                reviewer_email=email, approved_on=None, clock_start=None, not_needed=False, notes=None,
                                link_nonce=nonce, link_expires_at=expires_at, pack_sent_at=now, decided_at=None,
                                created_by=_uid(s.user_id), created_at=now, updated_at=now)
        else:
            cur = replace(cur, status="questions" if cur.status == "questions" else "pack_sent",
                          reviewer_name=name or cur.reviewer_name, reviewer_email=email or cur.reviewer_email,
                          link_nonce=nonce, link_expires_at=expires_at, pack_sent_at=now,
                          decided_at=None if cur.status == "declined" else cur.decided_at, updated_at=now)
        return self._put(s.tenant_id, cur)

    def revoke_link(self, s, plan_id):
        cur = self._by_plan(s.tenant_id, plan_id)
        if cur is None:
            raise store.StoreNotFound("no IT review")
        return self._put(s.tenant_id, replace(cur, link_nonce=None, link_expires_at=None))

    def mark_not_needed(self, s, plan_id, *, by_name, on, clock_start, clock_end, notes=None):
        name = self._text("by_name", by_name, 120)
        self._pilot(s, plan_id)
        cur = self._by_plan(s.tenant_id, plan_id)
        if cur is not None and cur.status == "approved":
            raise StoreInvalidTransition("already approved")
        self.plans.start_clock(s, tenant_id=s.tenant_id, plan_id=plan_id, start=clock_start, end=clock_end)
        now = _now()
        note = (notes or "").strip() or "No IT review needed (the plant said so)."
        base = cur or real.ItReview(id=uuid4(), plan_id=_uid(plan_id), status="approved", reviewer_name=None,
                                    reviewer_email=None, approved_on=None, clock_start=None, not_needed=True,
                                    notes=None, link_nonce=None, link_expires_at=None, pack_sent_at=None,
                                    decided_at=None, created_by=_uid(s.user_id), created_at=now, updated_at=now)
        return self._put(s.tenant_id, replace(base, status="approved", reviewer_name=name, approved_on=on,
                                              clock_start=clock_start, not_needed=True, notes=note, link_nonce=None,
                                              link_expires_at=None, decided_at=now, updated_at=now))

    def questions(self, s, review_id, *, tenant_id=None):
        tenant = tenant_id if tenant_id is not None else s.tenant_id
        out = [q for t, q in self.qs.values() if str(t) == str(tenant) and q.review_id == _uid(review_id)]
        return sorted(out, key=lambda q: q.asked_at)

    def answer(self, s, question_id, *, answer, answered_by, doc_links=()):
        text = self._text("answer", answer, 4000)
        by = self._text("answered_by", answered_by, 120)
        links = [x.strip() for x in doc_links if x.strip()]
        if any(not real.DOC_LINK.match(x) for x in links):
            raise StoreInvalidInput("a document link is a docs/*.md path or a https://racklore.ai page")
        got = self.qs.get(_uid(question_id))
        if got is None or str(got[0]) != str(s.tenant_id):
            raise store.StoreNotFound("question not found")
        q = replace(got[1], answer=text, answered_by=by, answered_at=_now(), doc_links=links)
        self.qs[q.id] = (got[0], q)
        return q

    # ---- reviewer (service session)
    def link_target(self, ss, review_id):
        got = self.rows.get(_uid(review_id))
        if got is None:
            return None
        t, r = got
        return real.LinkTarget(tenant_id=_uid(t), review_id=r.id, plan_id=r.plan_id, link_nonce=r.link_nonce,
                               link_expires_at=r.link_expires_at, status=r.status)

    def public_view(self, ss, tenant_id, review_id):
        r = self._by_id(tenant_id, review_id)
        ts = FakeSession(tenant_id=str(tenant_id), user_id=None)
        plan = self.plans.get_plan(ts, r.plan_id)
        plant = self.db.get(ts, "plant", plan.plant_id)
        line = self.db.get(ts, "line", plan.line_id) if plan.line_id else None
        return real.PublicView(review=r, questions=self.questions(ss, r.id, tenant_id=tenant_id),
                               plant_name=plant.name, line_name=line.name if line else None, plan_status=plan.status)

    def ask(self, ss, tenant_id, review_id, *, question, name, email):
        q = self._text("question", question, 2000)
        who = self._text("name", name, 120)
        mail = self._email(email)
        r = self._by_id(tenant_id, review_id)
        if r.status not in real.OPEN:
            raise StoreInvalidTransition(f"this review is {r.status}")
        row = real.Question(id=uuid4(), review_id=r.id, question=q, asked_by_name=who, asked_by_email=mail,
                            asked_at=_now(), answer=None, answered_by=None, answered_at=None, doc_links=[])
        self.qs[row.id] = (str(tenant_id), row)
        self._put(tenant_id, replace(r, status="questions", reviewer_name=r.reviewer_name or who,
                                     reviewer_email=r.reviewer_email or mail))
        return row

    def decide(self, ss, tenant_id, review_id, *, approve, name, email, notes, on, clock_start, clock_end):
        who = self._text("name", name, 120)
        mail = self._email(email)
        r = self._by_id(tenant_id, review_id)
        if r.status not in real.OPEN:
            raise StoreInvalidTransition(f"this review is already {r.status}")
        if approve:
            if clock_start is None or clock_end is None:
                raise StoreInvalidInput("clock dates required")
            self.plans.start_clock(ss, tenant_id=tenant_id, plan_id=r.plan_id, start=clock_start, end=clock_end)
        return self._put(tenant_id, replace(
            r, status="approved" if approve else "declined", reviewer_name=who, reviewer_email=mail or r.reviewer_email,
            notes=(notes or "").strip() or r.notes, approved_on=on if approve else None,
            clock_start=clock_start if approve else None, decided_at=_now(), updated_at=_now()))


def install(monkeypatch, db):
    """Fake store.plans (with the clock) and store.it_review, and a public session that needs no database."""
    from api.routes import it_review as routes

    plans = FakePlansClock(db)
    reviews = FakeItReview(db, plans)
    monkeypatch.setattr(store, "plans", plans, raising=False)
    monkeypatch.setattr(store, "it_review", reviews, raising=False)

    @contextmanager
    def fake_public():
        yield FakeSession(tenant_id=None, user_id=None)

    monkeypatch.setattr(routes, "public_session", fake_public)
    monkeypatch.setenv("IT_REVIEW_LINK_SECRET", "test-it-review-secret")
    return plans, reviews
