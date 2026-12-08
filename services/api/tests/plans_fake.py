"""In-memory stand-in for store.plans (same checks, transitions and errors). Shared by route and e2e tests.
The real repository is covered in packages/store/tests/test_plans_db.py."""
from __future__ import annotations

import itertools
from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID, uuid4

import store
from store import plans as real
from store.errors import StoreInvalidInput, StoreInvalidTransition
from store.pagination import Page

_seq = itertools.count(1)


def _now():
    return datetime.now(timezone.utc)


def _uid(s):
    return UUID(s.user_id) if s.user_id else None


class FakePlans:
    PLAN_MOVES = real.PLAN_MOVES

    def __init__(self, db):
        self.db = db
        self.plans: dict[UUID, tuple[str, real.Plan]] = {}
        self.crit: dict[UUID, list[real.CriterionRow]] = {}
        self.quotes: dict[UUID, tuple[str, real.QuoteRow]] = {}
        self.refs: dict[tuple[str, str], real.Referral] = {}

    # ---- plans
    def create_plan(self, s, *, plant_id, line_id, kind, lines, start_date, end_date, amount, currency,
                    calculator_version, fiscal_year_start_month=1):
        if kind not in real.PLAN_KINDS:
            raise StoreInvalidInput("bad kind")
        if kind == "pilot" and (lines != 1 or amount != 0 or line_id is None):
            raise StoreInvalidInput("a pilot is one named line, free")
        self.db.get(s, "plant", plant_id)
        if line_id is not None and str(self.db.get(s, "line", line_id).plant_id) != str(plant_id):
            raise StoreInvalidInput("the line belongs to another plant")
        p = real.Plan(id=uuid4(), plant_id=plant_id, line_id=line_id, kind=kind, lines=lines, start_date=start_date,
                      end_date=end_date, status="proposed", amount=amount, currency=currency,
                      calculator_version=calculator_version, fiscal_year_start_month=fiscal_year_start_month,
                      created_by=_uid(s), created_at=_now(), updated_at=_now())
        self.plans[p.id] = (s.tenant_id, p)
        self.crit[p.id] = []
        return p

    def get_plan(self, s, pid):
        got = self.plans.get(UUID(str(pid)))
        if got is None or got[0] != s.tenant_id:
            raise store.StoreNotFound(f"plan {pid} not found")
        return got[1]

    def list_plans(self, s, *, plant_id=None, cursor=None, limit=None):
        items = [p for t, p in self.plans.values() if t == s.tenant_id
                 and (plant_id is None or str(p.plant_id) == str(plant_id))]
        return self.db.page(items, cursor, limit)

    def set_status(self, s, pid, status):
        if status not in real.PLAN_STATUSES:
            raise StoreInvalidInput("bad status")
        cur = self.get_plan(s, pid)
        if status not in real.PLAN_MOVES[cur.status]:
            raise StoreInvalidTransition(f"a {cur.status} plan cannot become {status}")
        new = replace(cur, status=status, updated_at=_now())
        self.plans[cur.id] = (s.tenant_id, new)
        return new

    # ---- criteria
    def criteria(self, s, pid):
        if self.plans.get(UUID(str(pid)), ("",))[0] != s.tenant_id:
            return []
        return list(self.crit.get(UUID(str(pid)), []))

    def set_criteria(self, s, pid, picked):
        plan = self.get_plan(s, pid)
        if plan.kind != "pilot":
            raise StoreInvalidInput("only a pilot has success criteria")
        if any(c.confirmed_at for c in self.crit[plan.id]):
            raise StoreInvalidTransition("a criterion is already confirmed; the agreed criteria cannot change")
        self.crit[plan.id] = [real.CriterionRow(plan_id=plan.id, position=i, criterion=k, target=float(t), observed=None,
                                                met=None, evidence=[], confirmed_by=None, confirmed_at=None,
                                                updated_at=_now()) for i, (k, t) in enumerate(picked)]
        return list(self.crit[plan.id])

    def _one(self, s, pid, key):
        plan = self.get_plan(s, pid)
        for i, c in enumerate(self.crit[plan.id]):
            if c.criterion == key:
                return plan.id, i, c
        raise store.StoreNotFound(f"criterion {key} not agreed")

    def _put(self, pid, i, c):
        self.crit[pid][i] = c
        return c

    def add_evidence(self, s, pid, key, *, text, value=None, ref=None):
        text = (text or "").strip()
        if not text or len(text) > real.MAX_TEXT:
            raise StoreInvalidInput("evidence text must be 1 to 500 characters")
        plan_id, i, c = self._one(s, pid, key)
        item = {"text": text, "value": value, "ref": ref, "added_by": s.user_id,
                "added_at": f"2027-01-{next(_seq) % 28 + 1:02d}T09:00:00+00:00"}
        return self._put(plan_id, i, replace(c, evidence=[*c.evidence, item],
                                             observed=value if value is not None else c.observed))

    def confirm(self, s, pid, key, *, met):
        plan_id, i, c = self._one(s, pid, key)
        return self._put(plan_id, i, replace(c, met=bool(met), confirmed_by=_uid(s), confirmed_at=_now()))

    def unconfirm(self, s, pid, key):
        plan_id, i, c = self._one(s, pid, key)
        return self._put(plan_id, i, replace(c, met=None, confirmed_by=None, confirmed_at=None))

    # ---- quotes
    def create_quote(self, s, *, plant_id, plan_id, kind, lines, amount, currency, issued_on, start_date, end_date,
                     valid_until, body, calculator_version):
        self.db.get(s, "plant", plant_id)
        if plan_id is not None and str(self.get_plan(s, plan_id).plant_id) != str(plant_id):
            raise StoreInvalidInput("the plan belongs to another plant")
        q = real.QuoteRow(id=uuid4(), plant_id=plant_id, plan_id=plan_id,
                          number=f"Q-{issued_on:%Y%m%d}-{next(_seq):06X}", kind=kind, lines=lines, amount=amount,
                          currency=currency, issued_on=issued_on, start_date=start_date, end_date=end_date,
                          valid_until=valid_until, body=body, calculator_version=calculator_version, pdf_ref=None,
                          status="issued", signed_by_name=None, signed_on=None, created_by=_uid(s), created_at=_now())
        self.quotes[q.id] = (s.tenant_id, q)
        return q

    def get_quote(self, s, qid):
        got = self.quotes.get(UUID(str(qid)))
        if got is None or got[0] != s.tenant_id:
            raise store.StoreNotFound(f"quote {qid} not found")
        return got[1]

    def list_quotes(self, s, *, plant_id=None, cursor=None, limit=None):
        items = [q for t, q in self.quotes.values() if t == s.tenant_id
                 and (plant_id is None or str(q.plant_id) == str(plant_id))]
        return self.db.page(items, cursor, limit)

    def _qput(self, s, q):
        self.quotes[q.id] = (s.tenant_id, q)
        return q

    def set_pdf_ref(self, s, qid, ref):
        if not real.SHA.match(ref or ""):
            raise StoreInvalidInput("pdf_ref must be sha256:<64 hex>")
        return self._qput(s, replace(self.get_quote(s, qid), pdf_ref=ref))

    def sign_quote(self, s, qid, *, signed_by_name, signed_on):
        name = (signed_by_name or "").strip()
        if not 1 <= len(name) <= 120:
            raise StoreInvalidInput("the signer's name must be 1 to 120 characters")
        cur = self.get_quote(s, qid)
        if cur.status != "issued":
            raise StoreInvalidTransition(f"a {cur.status} quote cannot be signed")
        if signed_on < cur.issued_on:
            raise StoreInvalidInput("signed before the quote was issued")
        return self._qput(s, replace(cur, status="signed", signed_by_name=name, signed_on=signed_on))

    def set_quote_status(self, s, qid, status):
        if status not in ("declined", "withdrawn"):
            raise StoreInvalidInput("bad status")
        cur = self.get_quote(s, qid)
        if cur.status != "issued":
            raise StoreInvalidTransition(f"a {cur.status} quote cannot be {status}")
        return self._qput(s, replace(cur, status=status))

    # ---- referrals
    def get_referral(self, s, plant_id):
        return self.refs.get((s.tenant_id, str(plant_id)))

    def set_referral(self, s, plant_id, *, integrator, code=None):
        name = " ".join((integrator or "").split())
        if not 1 <= len(name) <= 120:
            raise StoreInvalidInput("integrator name must be 1 to 120 characters")
        code = (code or "").strip() or None
        if code is not None and not real.CODE.match(code):
            raise StoreInvalidInput("a referral code is 3 to 40 letters, digits or dashes")
        self.db.get(s, "plant", plant_id)
        cur = self.get_referral(s, plant_id)
        r = real.Referral(id=cur.id if cur else uuid4(), plant_id=plant_id, integrator=name, code=code,
                          status=cur.status if cur else "referred", created_at=_now(), updated_at=_now())
        self.refs[(s.tenant_id, str(plant_id))] = r
        return r

    def set_referral_status(self, s, plant_id, status):
        cur = self.get_referral(s, plant_id)
        if cur is None:
            raise store.StoreNotFound("no referral")
        r = replace(cur, status=status)
        self.refs[(s.tenant_id, str(plant_id))] = r
        return r

    def clear_referral(self, s, plant_id):
        return self.refs.pop((s.tenant_id, str(plant_id)), None) is not None


__all__ = ["FakePlans", "Page"]
