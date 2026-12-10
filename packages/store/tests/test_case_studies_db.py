"""Case studies (brief 136) against a real Postgres with RLS. Skipped without a database.

The rules under test: facts come from an ENDED pilot plan only; the signed link is stored hashed and works once; a quote
is saved with who approved it and when; the plant's name needs explicit approval; only published rows are public and a
withdrawn study leaves at once; a demo tenant can never publish (the database marks it); another tenant sees nothing.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from store import case_studies as cs
from store import lines, plants, plans
from store import pilot as pl
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.public_lookup import public_session

WINDOW = {"start": "2027-01-04", "end": "2027-02-02"}
METRICS = [{"key": "faults_solved", "label": "Faults solved", "value": 6, "unit": "faults", "basis": "measured",
            "window": WINDOW, "source": "work_orders:plan:x", "evidence": [], "note": ""}]


def ended_plan(s, *, end=True):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"Acme Foods {tag}")
    ln = lines.create(s, p.id, f"Bottling {tag}")
    plan = plans.create_plan(s, plant_id=p.id, line_id=ln.id, kind="pilot", lines=1, start_date=date(2027, 1, 4),
                             end_date=date(2027, 2, 2), amount=0, currency="USD", calculator_version="pricing-1.0")
    plans.set_status(s, plan.id, "active")
    pilot = pl.create_pilot(s, ln.id, start_date=date(2027, 1, 4), cost_per_hour=1200, cost_source="Controller")
    r = pl.add_result(s, pilot.id, kind="parts_found", value=14, unit="parts", summary="Found 14 parts")
    pl.confirm_result(s, r.id)
    pl.add_result(s, pilot.id, kind="stop_avoided", value=6, unit="hours", summary="Unconfirmed")
    if end:
        plans.set_status(s, plan.id, "ended")
    return plan, p, ln


def draft(s, plan, **kw):
    return cs.create(s, plan.id, title="6 faults solved", metrics=METRICS, excluded=[], rule_version="case-study-1",
                     **kw)


def test_facts_only_from_an_ended_pilot(a):
    with a() as s:
        plan, p, ln = ended_plan(s, end=False)
        with pytest.raises(StoreInvalidTransition, match="ended"):
            cs.pilot_facts(s, plan.id)
        plans.set_status(s, plan.id, "ended")
        f = cs.pilot_facts(s, plan.id)
        assert f.names == [p.name, ln.name] and (f.start_date, f.end_date) == (date(2027, 1, 4), date(2027, 2, 2))
        assert [r.value for r in f.results] == [14]                       # confirmed results only
        assert f.orders == [] and f.projects == []


def test_create_needs_measured_metrics_with_a_window(a):
    with a() as s:
        plan, *_ = ended_plan(s)
        with pytest.raises(StoreInvalidTransition):
            cs.create(s, plan.id, title="t", metrics=[], excluded=[], rule_version="case-study-1")
        with pytest.raises(StoreInvalidInput):
            cs.create(s, plan.id, title="t", metrics=[{**METRICS[0], "basis": "estimate"}], excluded=[],
                      rule_version="case-study-1")
        st = draft(s, plan)
        assert st.status == "draft" and st.anonymized and st.who == cs.DEFAULT_LABEL and not st.demo_data


def test_signed_link_approve_publish_withdraw(a, svc, engine):
    with a() as s:
        plan, *_ = ended_plan(s)
        st = draft(s, plan, anonymized_label="A packaging plant in the Southeast")
        st, token = cs.send_for_approval(s, st.id, contact_name="Dana Ruiz", contact_email="dana@example.com")
        assert st.status == "sent_for_approval" and token.startswith(cs.TOKEN_PREFIX)
        stored = s.conn.execute(text("select token_hash from case_study where id = :i"), {"i": st.id}).scalar_one()
        assert stored == cs.hash_token(token) and token not in stored
        with pytest.raises(StoreInvalidTransition):
            cs.update(s, st.id, title="changed")
    with svc() as v:
        assert cs.by_token(v, token).id == st.id
        with pytest.raises(StoreNotFound):
            cs.by_token(v, token, now=datetime.now(timezone.utc) + timedelta(days=15))     # expired
        ok = cs.approve_by_token(v, token, approver_name="Dana Ruiz", approver_role="Maintenance manager",
                                 quote_text="We stopped guessing.")
        assert ok.status == "approved" and ok.quote_approver_name == "Dana Ruiz" and ok.quote_approved_at
        assert ok.approval["approver_role"] == "Maintenance manager" and ok.quote_by == "Maintenance manager"
        with pytest.raises(StoreNotFound):
            cs.by_token(v, token)                                                          # used once
    with public_session(engine) as p:
        assert all(x.id != st.id for x in cs.public_studies(p))
    with a() as s:
        pub = cs.publish(s, st.id)
        assert pub.status == "published" and pub.published_at
    with public_session(engine) as p:
        mine = [x for x in cs.public_studies(p) if x.id == st.id]
        assert mine and mine[0].who == "A packaging plant in the Southeast" and mine[0].quote == "We stopped guessing."
    with a() as s:
        assert cs.withdraw(s, st.id).status == "withdrawn"
    with public_session(engine) as p:
        assert all(x.id != st.id for x in cs.public_studies(p))


def test_named_study_needs_explicit_approval_and_request_changes(a, svc):
    with a() as s:
        plan, p, _ = ended_plan(s)
        st = draft(s, plan)
        cs.update(s, st.id, anonymized=False)
        with pytest.raises(StoreInvalidInput):
            cs.send_for_approval(s, st.id, contact_name="Dana")                   # no display name
        cs.update(s, st.id, plant_display_name="Acme Foods")
        _, token = cs.send_for_approval(s, st.id, contact_name="Dana")
    with svc() as v:
        with pytest.raises(StoreInvalidInput, match="name"):
            cs.approve_by_token(v, token, approver_name="Dana", approver_role="Plant manager")
        back = cs.request_changes_by_token(v, token, approver_name="Dana", note="Use our full name.")
        assert back.status == "draft" and "full name" in back.change_request
    with a() as s:
        _, token = cs.send_for_approval(s, st.id, contact_name="Dana")
    with svc() as v:
        ok = cs.approve_by_token(v, token, approver_name="Dana", approver_role="Plant manager",
                                 plant_name_approved=True)
        assert ok.who == "Acme Foods" and ok.approval["plant_name_approved"] is True and ok.quote_text is None


def test_the_database_refuses_a_named_study_approved_without_name_approval(a):
    with a() as s:
        plan, *_ = ended_plan(s)
        st = draft(s, plan)
        with pytest.raises(Exception, match="case_study_named"):
            with s.conn.begin_nested():
                s.conn.execute(text("update case_study set anonymized = false, plant_display_name = 'X Co', "
                                    "status = 'approved', approved_at = now(), approval = '{}'::jsonb "
                                    "where id = :i"), {"i": st.id})


def test_demo_tenant_cannot_publish(engine, svc):
    from store.session import tenant_session

    demo = uuid.UUID("1f511451-7f9f-5c24-8644-8174134282ac")
    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        conn.execute(text("insert into tenant (id, name) values (:t, 'Demo Bottling Co.') on conflict do nothing"),
                     {"t": demo})
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": demo, "u": uid})
    with tenant_session(engine, demo, uid) as s:
        plan, *_ = ended_plan(s)
        st = draft(s, plan)
        assert st.demo_data and cs.is_demo(s)
        _, token = cs.send_for_approval(s, st.id, contact_name="Sam")
    with svc() as v:
        cs.approve_by_token(v, token, approver_name="Sam", approver_role="Lead")
    with tenant_session(engine, demo, uid) as s:
        with pytest.raises(StoreInvalidTransition, match="demo"):
            cs.publish(s, st.id)
        with pytest.raises(Exception, match="case_study_published"):
            with s.conn.begin_nested():
                s.conn.execute(text("update case_study set status = 'published', published_at = now(), "
                                    "demo_data = false where id = :i"), {"i": st.id})


def test_rls_other_tenant_sees_nothing(a, b):
    with a() as s:
        plan, *_ = ended_plan(s)
        st = draft(s, plan)
    with b() as s:
        with pytest.raises(StoreNotFound):
            cs.get(s, st.id)
        assert cs.list_studies(s).items == []
        with pytest.raises(StoreNotFound):
            cs.pilot_facts(s, plan.id)
