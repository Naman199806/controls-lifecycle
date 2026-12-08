"""Plans repository (brief 115) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import text

from store import lines, plants
from store import plans as pl
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

BODY = {"kind": "line", "lines": 2, "amount": 9000}


def a_line(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"Plans plant {tag}")
    return p, lines.create(s, p.id, f"Line {tag}")


def a_pilot(s, p, ln):
    return pl.create_plan(s, plant_id=p.id, line_id=ln.id, kind="pilot", lines=1, start_date=date(2027, 1, 4),
                          end_date=date(2027, 2, 2), amount=0, currency="USD", calculator_version="pricing-1.0")


def test_pilot_plan_with_criteria_evidence_and_confirmation(a):
    with a() as s:
        p, ln = a_line(s)
        plan = a_pilot(s, p, ln)
        assert (plan.kind, plan.status, plan.lines, plan.amount, plan.line_id) == ("pilot", "proposed", 1, 0, ln.id)
        got = pl.set_criteria(s, plan.id, [("discontinued_no_spare", 10.0), ("mttr_repeat_faults", 20.0)])
        assert [(c.criterion, c.target, c.met, c.evidence) for c in got] == [
            ("discontinued_no_spare", 10.0, None, []), ("mttr_repeat_faults", 20.0, None, [])]
        c = pl.add_evidence(s, plan.id, "discontinued_no_spare", text="Line health report: 14 parts with no spare",
                            value=14, ref="pilot_result:abc")
        assert c.observed == 14 and c.evidence[0]["text"].startswith("Line health") and c.evidence[0]["ref"] == "pilot_result:abc"
        c = pl.confirm(s, plan.id, "discontinued_no_spare", met=True)
        assert c.met is True and c.confirmed_by is not None and c.confirmed_at is not None
        with pytest.raises(StoreInvalidTransition):     # agreed criteria do not change once one is confirmed
            pl.set_criteria(s, plan.id, [("discontinued_no_spare", 5.0), ("line_live_hours", 8.0)])
        c = pl.unconfirm(s, plan.id, "discontinued_no_spare")
        assert c.met is None and c.confirmed_at is None
        with pytest.raises(StoreNotFound):
            pl.confirm(s, plan.id, "line_live_hours", met=True)
        with pytest.raises(StoreInvalidInput):
            pl.add_evidence(s, plan.id, "mttr_repeat_faults", text="")


def test_plan_status_flow_and_listing(a):
    with a() as s:
        p, ln = a_line(s)
        plan = a_pilot(s, p, ln)
        assert pl.set_status(s, plan.id, "active").status == "active"
        with pytest.raises(StoreInvalidTransition):
            pl.set_status(s, plan.id, "proposed")
        assert pl.set_status(s, plan.id, "ended").status == "ended"
        paid = pl.create_plan(s, plant_id=p.id, line_id=None, kind="line", lines=2, start_date=date(2027, 1, 1),
                              end_date=date(2027, 12, 31), amount=9000, currency="USD", calculator_version="pricing-1.0")
        page = pl.list_plans(s, plant_id=p.id, limit=1)
        assert [x.id for x in page.items] == [plan.id] and page.next_cursor
        assert [x.id for x in pl.list_plans(s, plant_id=p.id, cursor=page.next_cursor).items] == [paid.id]
        with pytest.raises(StoreInvalidInput):
            pl.set_status(s, paid.id, "paid")
        with pytest.raises(StoreInvalidInput):     # the database keeps a pilot to one free line
            pl.create_plan(s, plant_id=p.id, line_id=ln.id, kind="pilot", lines=2, start_date=date(2027, 1, 4),
                           end_date=date(2027, 2, 2), amount=0, currency="USD", calculator_version="pricing-1.0")


def test_quote_issue_pdf_ref_and_sign(a):
    with a() as s:
        p, ln = a_line(s)
        plan = a_pilot(s, p, ln)
        q = pl.create_quote(s, plant_id=p.id, plan_id=plan.id, kind="line", lines=2, amount=9000, currency="USD",
                            issued_on=date(2026, 12, 8), start_date=date(2027, 1, 1), end_date=date(2027, 12, 31),
                            valid_until=date(2027, 2, 6), body=BODY, calculator_version="pricing-1.0")
        assert q.number.startswith("Q-20261208-") and q.status == "issued" and q.body == BODY and q.pdf_ref is None
        q = pl.set_pdf_ref(s, q.id, "sha256:" + "a" * 64)
        assert q.pdf_ref == "sha256:" + "a" * 64
        with pytest.raises(StoreInvalidInput):
            pl.set_pdf_ref(s, q.id, "md5:x")
        assert [x.id for x in pl.list_quotes(s, plant_id=p.id).items] == [q.id]
        signed = pl.sign_quote(s, q.id, signed_by_name="Pat Plant Manager", signed_on=date(2026, 12, 20))
        assert (signed.status, signed.signed_by_name, signed.signed_on) == ("signed", "Pat Plant Manager", date(2026, 12, 20))
        with pytest.raises(StoreInvalidTransition):
            pl.sign_quote(s, q.id, signed_by_name="Again", signed_on=date(2026, 12, 21))
        q2 = pl.create_quote(s, plant_id=p.id, plan_id=None, kind="plant", lines=5, amount=12000, currency="USD",
                             issued_on=date(2026, 12, 8), start_date=date(2027, 1, 1), end_date=date(2027, 12, 31),
                             valid_until=date(2027, 2, 6), body=BODY, calculator_version="pricing-1.0")
        assert q2.number != q.number
        assert pl.set_quote_status(s, q2.id, "withdrawn").status == "withdrawn"
        with pytest.raises(StoreInvalidTransition):
            pl.sign_quote(s, q2.id, signed_by_name="Late", signed_on=date(2026, 12, 21))


def test_referral_is_one_integrator_per_plant(a):
    with a() as s:
        p, _ = a_line(s)
        assert pl.get_referral(s, p.id) is None
        r = pl.set_referral(s, p.id, integrator="Northwind Controls", code="NWC-2027")
        assert (r.integrator, r.code, r.status) == ("Northwind Controls", "NWC-2027", "referred")
        r2 = pl.set_referral(s, p.id, integrator="  Contoso Automation  ", code=None)
        assert r2.id == r.id and (r2.integrator, r2.code) == ("Contoso Automation", None)
        assert pl.set_referral_status(s, p.id, "pilot").status == "pilot"
        with pytest.raises(StoreInvalidInput):
            pl.set_referral(s, p.id, integrator="x", code="bad code!")
        with pytest.raises(StoreInvalidInput):
            pl.set_referral(s, p.id, integrator=" ")
        assert pl.clear_referral(s, p.id) is True and pl.get_referral(s, p.id) is None


def test_rls_isolates_tenants(a, b):
    with a() as s:
        p, ln = a_line(s)
        plan = a_pilot(s, p, ln)
        pl.set_criteria(s, plan.id, [("discontinued_no_spare", 10.0), ("mttr_repeat_faults", 20.0)])
        q = pl.create_quote(s, plant_id=p.id, plan_id=plan.id, kind="line", lines=1, amount=6000, currency="USD",
                            issued_on=date(2026, 12, 8), start_date=date(2027, 1, 1), end_date=date(2027, 12, 31),
                            valid_until=date(2027, 2, 6), body=BODY, calculator_version="pricing-1.0")
        pl.set_referral(s, p.id, integrator="Northwind Controls")
    with b() as s:
        with pytest.raises(StoreNotFound):
            pl.get_plan(s, plan.id)
        with pytest.raises(StoreNotFound):
            a_pilot(s, p, ln)                          # another tenant's plant
        with pytest.raises(StoreNotFound):
            pl.confirm(s, plan.id, "discontinued_no_spare", met=True)
        with pytest.raises(StoreNotFound):
            pl.get_quote(s, q.id)
        with pytest.raises(StoreNotFound):
            pl.set_referral(s, p.id, integrator="Mallory")
        assert pl.get_referral(s, p.id) is None
        assert pl.list_plans(s).items == [] and pl.list_quotes(s).items == []
        for table in ("plan", "pilot_criteria", "plan_quote", "referral"):
            assert s.conn.execute(text(f"select count(*) from {table}")).scalar_one() == 0
