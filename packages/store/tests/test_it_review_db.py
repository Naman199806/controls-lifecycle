"""IT review repository (brief 116) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import it_review as itr
from store import lines, plants
from store import plans as pl
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


@pytest.fixture(scope="module", autouse=True)
def _clock():
    """Read the clock when this module's tests start, never at import (brief 320)."""
    global LATER
    LATER = datetime.now(timezone.utc) + timedelta(days=14)


def a_pilot(s, *, status="active"):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"IT plant {tag}")
    ln = lines.create(s, p.id, f"Line {tag}")
    plan = pl.create_plan(s, plant_id=p.id, line_id=ln.id, kind="pilot", lines=1, start_date=date(2027, 1, 4),
                          end_date=date(2027, 2, 2), amount=0, currency="USD", calculator_version="pricing-1.0")
    if status == "active":
        plan = pl.set_status(s, plan.id, "active")
    return plan


def nonce():
    return uuid.uuid4().hex


def test_send_pack_holds_the_clock_and_the_link_rotates(a):
    with a() as s:
        plan = a_pilot(s)
        held = pl.hold_clock(s, plan.id)                 # active (pre-116) -> proposed: no clock until approved
        assert held.status == "proposed"
        assert pl.hold_clock(s, plan.id).status == "proposed"
        r = itr.send_pack(s, plan.id, nonce="n" * 20, expires_at=LATER, reviewer_name="Ida IT",
                          reviewer_email="ida@plant.example")
        assert (r.status, r.reviewer_name, r.reviewer_email, r.link_nonce) == ("pack_sent", "Ida IT",
                                                                               "ida@plant.example", "n" * 20)
        assert r.pack_sent_at is not None and r.clock_start is None
        again = itr.send_pack(s, plan.id, nonce="m" * 20, expires_at=LATER)
        assert again.id == r.id and again.link_nonce == "m" * 20 and again.reviewer_name == "Ida IT"
        assert itr.get_for_plan(s, plan.id).id == r.id
        gone = itr.revoke_link(s, plan.id)
        assert gone.link_nonce is None and gone.link_expires_at is None
        with pytest.raises(StoreInvalidInput):
            itr.send_pack(s, plan.id, nonce="short", expires_at=LATER)
        with pytest.raises(StoreInvalidInput):
            itr.send_pack(s, plan.id, nonce=nonce(), expires_at=LATER, reviewer_email="not an email")


def test_send_pack_needs_a_proposed_pilot(a):
    with a() as s:
        plan = a_pilot(s)
        with pytest.raises(StoreInvalidTransition):
            itr.send_pack(s, plan.id, nonce=nonce(), expires_at=LATER)        # hold the clock first
        pl.set_criteria(s, plan.id, [("discontinued_no_spare", 10.0), ("mttr_repeat_faults", 20.0)])
        pl.confirm(s, plan.id, "discontinued_no_spare", met=True)
        with pytest.raises(StoreInvalidTransition):
            pl.hold_clock(s, plan.id)                     # results already confirmed: the pilot really ran


def test_reviewer_asks_admin_answers_reviewer_approves_and_the_clock_starts(a, svc, tenants):
    tid = tenants[0].tenant_id
    with a() as s:
        plan = pl.hold_clock(s, a_pilot(s).id)
        r = itr.send_pack(s, plan.id, nonce="k" * 24, expires_at=LATER)
    with svc() as ss:                                     # the public link, after the API checked the signature
        t = itr.link_target(ss, r.id)
        assert (t.tenant_id, t.review_id, t.link_nonce, t.status) == (tid, r.id, "k" * 24, "pack_sent")
        assert itr.link_target(ss, uuid.uuid4()) is None
        q = itr.ask(ss, tid, r.id, question="Which ports does the collector open?", name="Ida IT",
                    email="ida@plant.example")
        assert (q.question, q.asked_by_name, q.answer) == ("Which ports does the collector open?", "Ida IT", None)
        view = itr.public_view(ss, tid, r.id)
        assert view.review.status == "questions" and [x.id for x in view.questions] == [q.id]
        assert view.plant_name.startswith("IT plant") and view.line_name.startswith("Line")
    with a() as s:
        qs = itr.questions(s, r.id)
        assert [x.question for x in qs] == ["Which ports does the collector open?"]
        ans = itr.answer(s, q.id, answer="None: it connects out over HTTPS 443 only.", answered_by="Pat Admin",
                         doc_links=["docs/security/read-only.md"])
        assert (ans.answer, ans.answered_by, ans.doc_links) == ("None: it connects out over HTTPS 443 only.",
                                                               "Pat Admin", ["docs/security/read-only.md"])
        assert ans.answered_at is not None
        with pytest.raises(StoreInvalidInput):
            itr.answer(s, q.id, answer="x", answered_by="Pat", doc_links=["javascript:alert(1)"])
    with svc() as ss:
        done = itr.decide(ss, tid, r.id, approve=True, name="Ida IT", email="ida@plant.example",
                          notes="Collector reviewed.", on=date(2027, 1, 11), clock_start=date(2027, 1, 11),
                          clock_end=date(2027, 2, 9))
        assert (done.status, done.approved_on, done.clock_start, done.reviewer_name) == (
            "approved", date(2027, 1, 11), date(2027, 1, 11), "Ida IT")
        assert done.link_nonce == "k" * 24                # the link still shows the outcome (read-only) until it expires
        with pytest.raises(StoreInvalidTransition):
            itr.decide(ss, tid, r.id, approve=False, name="Ida IT", email=None, notes=None, on=date(2027, 1, 12),
                       clock_start=None, clock_end=None)
        with pytest.raises(StoreInvalidTransition):
            itr.ask(ss, tid, r.id, question="Late?", name="Ida IT", email=None)
    with a() as s:
        p = pl.get_plan(s, plan.id)
        assert (p.status, p.start_date, p.end_date) == ("active", date(2027, 1, 11), date(2027, 2, 9))
        with pytest.raises(StoreInvalidTransition):
            itr.send_pack(s, plan.id, nonce=nonce(), expires_at=LATER)        # already approved


def test_declined_review_can_be_sent_again(a, svc, tenants):
    tid = tenants[0].tenant_id
    with a() as s:
        plan = pl.hold_clock(s, a_pilot(s).id)
        r = itr.send_pack(s, plan.id, nonce=nonce(), expires_at=LATER)
    with svc() as ss:
        with pytest.raises(StoreInvalidInput):
            itr.decide(ss, tid, r.id, approve=False, name=" ", email=None, notes=None, on=date(2027, 1, 5),
                       clock_start=None, clock_end=None)
        d = itr.decide(ss, tid, r.id, approve=False, name="Ida IT", email=None, notes="Need the on-prem option.",
                       on=date(2027, 1, 5), clock_start=None, clock_end=None)
        assert (d.status, d.notes, d.clock_start) == ("declined", "Need the on-prem option.", None)
    with a() as s:
        assert pl.get_plan(s, plan.id).status == "proposed"          # no clock
        assert itr.send_pack(s, plan.id, nonce=nonce(), expires_at=LATER).status == "pack_sent"


def test_no_review_needed_starts_the_clock(a):
    with a() as s:
        plan = pl.hold_clock(s, a_pilot(s).id)
        r = itr.mark_not_needed(s, plan.id, by_name="Pat Admin", on=date(2027, 1, 4), clock_start=date(2027, 1, 4),
                                clock_end=date(2027, 2, 2))
        assert (r.status, r.not_needed, r.reviewer_name, r.clock_start) == ("approved", True, "Pat Admin",
                                                                            date(2027, 1, 4))
        assert pl.get_plan(s, plan.id).status == "active"
        with pytest.raises(StoreInvalidTransition):
            itr.mark_not_needed(s, plan.id, by_name="Pat Admin", on=date(2027, 1, 5), clock_start=date(2027, 1, 5),
                                clock_end=date(2027, 2, 3))


def test_a_cancelled_pilot_cannot_be_approved(a, svc, tenants):
    tid = tenants[0].tenant_id
    with a() as s:
        plan = pl.hold_clock(s, a_pilot(s).id)
        r = itr.send_pack(s, plan.id, nonce=nonce(), expires_at=LATER)
        pl.set_status(s, plan.id, "cancelled")
    with svc() as ss:
        with pytest.raises(StoreInvalidTransition):
            itr.decide(ss, tid, r.id, approve=True, name="Ida IT", email=None, notes=None, on=date(2027, 1, 5),
                       clock_start=date(2027, 1, 5), clock_end=date(2027, 2, 3))


def test_public_calls_cannot_reach_another_tenants_review(a, svc, tenants):
    other = tenants[1].tenant_id
    with a() as s:
        plan = pl.hold_clock(s, a_pilot(s).id)
        r = itr.send_pack(s, plan.id, nonce=nonce(), expires_at=LATER)
    with svc() as ss:
        with pytest.raises(StoreNotFound):
            itr.ask(ss, other, r.id, question="?", name="Mallory", email=None)
        with pytest.raises(StoreNotFound):
            itr.public_view(ss, other, r.id)


def test_rls_isolates_tenants(a, b, svc, tenants):
    with a() as s:
        plan = pl.hold_clock(s, a_pilot(s).id)
        r = itr.send_pack(s, plan.id, nonce=nonce(), expires_at=LATER)
    with svc() as ss:
        q = itr.ask(ss, tenants[0].tenant_id, r.id, question="Where is data stored?", name="Ida IT", email=None)
    with b() as s:
        assert itr.get_for_plan(s, plan.id) is None
        with pytest.raises(StoreNotFound):
            itr.send_pack(s, plan.id, nonce=nonce(), expires_at=LATER)
        with pytest.raises(StoreNotFound):
            itr.answer(s, q.id, answer="Mallory's answer", answered_by="Mallory", doc_links=[])
        assert itr.questions(s, r.id) == []
        for table in ("it_review", "it_review_question"):
            assert s.conn.execute(text(f"select count(*) from {table}")).scalar_one() == 0
