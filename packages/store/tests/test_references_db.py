"""Reference stories and reference calls (brief 119) against a real Postgres with RLS. Skipped without a database.

The rules under test: a story is drafted only from CONFIRMED pilot results and criteria of an ENDED pilot plan; its
text may only use numbers those facts carry; nothing is public before a person approves it with their name; withdrawal
removes it from the public list; another tenant sees none of it.
"""
from __future__ import annotations

import uuid
from datetime import date

import pytest
from sqlalchemy import text

from store import lines, plants
from store import pilot as pl
from store import plans
from store import references as refs
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from store.public_lookup import public_session

LABELS = {"discontinued_no_spare": ("Flags at least 10 discontinued or end-of-life parts with no spare on the shelf",
                                    "parts"),
          "stop_hours_avoided": ("Avoids at least 4 hours of unplanned stop, confirmed by the plant", "hours")}


def ended_pilot(s, *, confirm_results=True, end=True):
    tag = uuid.uuid4().hex[:6]
    p = plants.create(s, f"Refs plant {tag}")
    ln = lines.create(s, p.id, f"Line {tag}")
    plan = plans.create_plan(s, plant_id=p.id, line_id=ln.id, kind="pilot", lines=1, start_date=date(2027, 1, 4),
                             end_date=date(2027, 2, 2), amount=0, currency="USD", calculator_version="pricing-1.0")
    plans.set_status(s, plan.id, "active")
    plans.set_criteria(s, plan.id, [("discontinued_no_spare", 10.0), ("stop_hours_avoided", 4.0)])
    plans.add_evidence(s, plan.id, "discontinued_no_spare", text="Line health report", value=14)
    plans.confirm(s, plan.id, "discontinued_no_spare", met=True)            # stop_hours_avoided stays unconfirmed
    pilot = pl.create_pilot(s, ln.id, start_date=date(2027, 1, 4), cost_per_hour=1200, cost_source="Plant controller",
                            goals=["Find parts with no spare"])
    r1 = pl.add_result(s, pilot.id, kind="parts_found", value=14, unit="parts",
                       summary="Found 14 discontinued parts with no spare", evidence_ids=["device:abc"])
    pl.add_result(s, pilot.id, kind="stop_avoided", value=99, unit="hours", summary="Unconfirmed stop avoided")
    if confirm_results:
        pl.confirm_result(s, r1.id)
    if end:
        plans.set_status(s, plan.id, "ended")
    return plan, r1


def draft(s, plan, **kw):
    facts = refs.pilot_facts(s, plan.id, criteria_info=LABELS)
    body = {"title": "A line found 14 parts with no spare", "problem": "Nobody knew which parts had no spare.",
            "found": "Racklore found 14 discontinued parts with no spare in a 30 day pilot.", **kw}
    return facts, refs.create_story(s, plan.id, criteria_info=LABELS, ai_model="fake-model", **body)


def test_facts_come_only_from_confirmed_results_and_criteria(a):
    with a() as s:
        plan, r1 = ended_pilot(s)
        facts = refs.pilot_facts(s, plan.id, criteria_info=LABELS)
        by_source = {m["source"]: m for m in facts.metrics}
        assert by_source[f"pilot_result:{r1.id}"]["value"] == 14 and by_source[f"pilot_result:{r1.id}"]["evidence"] == ["device:abc"]
        assert by_source["pilot_criteria:discontinued_no_spare"]["met"] is True
        assert by_source["pilot_criteria:discontinued_no_spare"]["target"] == 10
        assert by_source[f"plan:{plan.id}"]["value"] == 30 and by_source[f"plan:{plan.id}"]["unit"] == "days"
        assert not any(m["value"] == 99 for m in facts.metrics)                       # unconfirmed result left out
        assert "pilot_criteria:stop_hours_avoided" not in by_source                    # unconfirmed criterion left out
        assert facts.goals == ["Find parts with no spare"]


def test_no_story_before_the_pilot_ends_or_without_a_confirmed_result(a):
    with a() as s:
        plan, _ = ended_pilot(s, end=False)
        with pytest.raises(StoreInvalidTransition, match="ended"):
            refs.pilot_facts(s, plan.id, criteria_info=LABELS)
    with a() as s:
        tag = uuid.uuid4().hex[:6]
        p = plants.create(s, f"Bare {tag}")
        ln = lines.create(s, p.id, "L")
        bare = plans.create_plan(s, plant_id=p.id, line_id=ln.id, kind="pilot", lines=1, start_date=date(2027, 1, 4),
                                 end_date=date(2027, 2, 2), amount=0, currency="USD", calculator_version="pricing-1.0")
        plans.set_status(s, bare.id, "active")
        plans.set_status(s, bare.id, "ended")
        with pytest.raises(StoreInvalidTransition, match="confirmed"):
            refs.pilot_facts(s, bare.id, criteria_info=LABELS)


def test_story_flow_draft_review_edit_approve_withdraw_and_public_list(a, engine):
    with a() as s:
        plan, _ = ended_pilot(s)
        _, st = draft(s, plan)
        assert (st.status, st.anonymised, st.approved_by_name) == ("draft", True, None)
        assert st.metrics and all(m["source"].split(":")[0] in ("pilot_result", "pilot_criteria", "plan") for m in st.metrics)
        sid = st.id
    with public_session(engine) as ps:
        assert sid not in {x.id for x in refs.public_stories(ps)}                    # a draft is never public
    with a() as s:
        with pytest.raises(StoreInvalidTransition):
            refs.approve(s, sid, approved_by_name="Dana Plant")                      # approve only after review
        refs.submit_for_review(s, sid)
        st = refs.update_story(s, sid, found="Racklore found 14 parts with no spare.", quote="It found what we missed.",
                               quote_by="Maintenance manager", anonymised_label="Tier 1 automotive supplier, Ohio")
        assert st.status == "plant_review" and st.found.startswith("Racklore found 14")
    with public_session(engine) as ps:
        assert sid not in {x.id for x in refs.public_stories(ps)}                    # in review is not public either
    with a() as s:
        st = refs.approve(s, sid, approved_by_name="  Dana Plant ")
        assert (st.status, st.approved_by_name) == ("approved", "Dana Plant") and st.approved_at is not None
        with pytest.raises(StoreInvalidTransition):
            refs.update_story(s, sid, title="Changed after approval")
    with public_session(engine) as ps:
        pub = {x.id: x for x in refs.public_stories(ps)}
        assert pub[sid].who == "Tier 1 automotive supplier, Ohio"
        assert pub[sid].quote == "It found what we missed." and pub[sid].quote_by == "Maintenance manager"
        assert all(not hasattr(m, "evidence") for m in pub[sid].metrics)            # evidence ids stay inside
        assert "Dana" not in repr(pub[sid]) and "Refs plant" not in repr(pub[sid])   # approver and plant never shown
    with a() as s:
        st = refs.withdraw(s, sid)
        assert st.status == "withdrawn" and st.withdrawn_at is not None
        with pytest.raises(StoreInvalidTransition):
            refs.submit_for_review(s, sid)
    with public_session(engine) as ps:
        assert sid not in {x.id for x in refs.public_stories(ps)}


def test_numbers_must_come_from_confirmed_facts(a):
    with a() as s:
        plan, _ = ended_pilot(s)
        _, st = draft(s, plan)
        refs.update_story(s, st.id, found="Racklore found 14 parts and saved 6 hours.")
        with pytest.raises(StoreInvalidInput, match="6"):
            refs.submit_for_review(s, st.id)
        refs.update_story(s, st.id, found="Racklore found 14 parts with no spare (target 10).",
                          quote="We avoided 99 hours of downtime.", quote_by="Plant manager")
        with pytest.raises(StoreInvalidInput, match="99"):                          # 99 is an unconfirmed result
            refs.submit_for_review(s, st.id)
        refs.update_story(s, st.id, quote=None, quote_by=None)
        assert refs.submit_for_review(s, st.id).status == "plant_review"
        assert refs.unbacked_numbers("Found 14,000.0 parts in 30 days", [{"label": "x", "value": 14000, "unit": "parts"},
                                                                       {"label": "Pilot length", "value": 30}]) == []


def test_named_or_anonymised_choice_is_required_to_approve(a):
    with a() as s:
        plan, _ = ended_pilot(s)
        _, st = draft(s, plan)
        refs.submit_for_review(s, st.id)
        with pytest.raises(StoreInvalidInput, match="anonymised"):
            refs.approve(s, st.id, approved_by_name="Dana")                         # no label yet
        refs.update_story(s, st.id, anonymised=False)
        with pytest.raises(StoreInvalidInput, match="name"):
            refs.approve(s, st.id, approved_by_name="Dana")                         # named, but no display name
        refs.update_story(s, st.id, display_name="Acme Stamping")
        with pytest.raises(StoreInvalidInput):
            refs.approve(s, st.id, approved_by_name="  ")
        assert refs.approve(s, st.id, approved_by_name="Dana").who == "Acme Stamping"


def test_database_refuses_an_approved_story_without_approver(a, engine, tenants):
    t = tenants[0]
    with a() as s:
        plan_id = ended_pilot(s)[0].id
    with pytest.raises(Exception, match="reference_story_approved"):
        with engine.begin() as conn:
            conn.execute(text("insert into reference_story (id, tenant_id, plan_id, status, anonymised_label, title) "
                              "values (:id, :t, :p, 'approved', 'Tier 1 supplier', 'x')"),
                         {"id": uuid.uuid4(), "t": t.tenant_id, "p": plan_id})


def test_rls_other_tenant_sees_no_story_and_no_call(a, b):
    with a() as s:
        plan, _ = ended_pilot(s)
        _, st = draft(s, plan)
        refs.set_call(s, contact_name="Pat Lee", contact_role="Maintenance manager", contact_email="pat@example.com",
                      consent_by_name="Pat Lee", availability="Tuesdays 2-4 pm Eastern", story_id=st.id)
    with b() as s:
        with pytest.raises(StoreNotFound):
            refs.get_story(s, st.id)
        assert st.id not in {x.id for x in refs.list_stories(s).items}
        assert refs.get_call(s) is None
        with pytest.raises(StoreNotFound):
            refs.pilot_facts(s, plan.id, criteria_info=LABELS)
        assert s.conn.execute(text("select count(*) from reference_story where id = :i"), {"i": st.id}).scalar_one() == 0


def test_reference_call_consent_status_and_public_flag(a, engine):
    with a() as s:
        plan, _ = ended_pilot(s)
        _, st = draft(s, plan, title="Call flag story")
        refs.submit_for_review(s, st.id)
        refs.update_story(s, st.id, anonymised_label="Packaging plant, Wisconsin")
        refs.approve(s, st.id, approved_by_name="Dana")
        with pytest.raises(StoreInvalidInput):
            refs.set_call(s, contact_name="Pat", contact_role="Manager", consent_by_name="", availability="Any")
        with pytest.raises(StoreInvalidInput):
            refs.set_call(s, contact_name="Pat", contact_role="Manager", consent_by_name="Pat", availability="Any",
                          contact_email="not-an-email")
        c = refs.set_call(s, contact_name="Pat", contact_role="Maintenance manager", consent_by_name="Pat",
                          availability="Tuesdays", max_calls_per_quarter=3)
        assert (c.status, c.max_calls_per_quarter, c.consent_by_name) == ("active", 3, "Pat") and c.consented_at
    with public_session(engine) as ps:
        assert {x.id: x for x in refs.public_stories(ps)}[st.id].call_available is True
    with a() as s:
        assert refs.set_call_status(s, "paused").status == "paused"
    with public_session(engine) as ps:
        assert {x.id: x for x in refs.public_stories(ps)}[st.id].call_available is False
    with a() as s:
        refs.set_call_status(s, "withdrawn")
        with pytest.raises(StoreInvalidInput):
            refs.set_call_status(s, "gone")
        refs.withdraw(s, st.id)


def test_list_stories_paged_and_by_plan(a):
    with a() as s:
        plan, _ = ended_pilot(s)
        _, one = draft(s, plan)
        _, two = draft(s, plan, title="Second take")
        page = refs.list_stories(s, plan_id=plan.id, limit=1)
        assert [x.id for x in page.items] == [one.id] and page.next_cursor
        assert [x.id for x in refs.list_stories(s, plan_id=plan.id, cursor=page.next_cursor).items] == [two.id]
        with pytest.raises(StoreInvalidInput):
            refs.create_story(s, plan.id, criteria_info=LABELS, title=" ", problem="", found="")
