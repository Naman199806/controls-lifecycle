"""Founder pipeline store (brief 142) against a real Postgres. Skipped without a DB.

The stage moves forward on its own when the linked letter of intent, pilot plan or case study changes; a plant user
(tenant session) sees no prospect at all.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import text

from store import loi, pipeline as pl
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

NOW = datetime(2026, 12, 9, 15, 0, tzinfo=timezone.utc)
TODAY = NOW.date()


def new(**kw) -> pl.ProspectIn:
    base = dict(organisation=f"Synthetic Plant {uuid.uuid4().hex[:6]}", kind="plant", person_name="Jordan Lee",
                person_role="Plant manager", city="Dayton", state="OH", source="MEP intro")
    base.update(kw)
    return pl.ProspectIn(**base)


def make_loi(s) -> loi.Loi:
    return loi.create(s, loi.LoiIn(plant_name="Synthetic Plant", contact_name="Jordan Lee",
                                   contact_email="jordan@example.test", line_name="Line 2",
                                   pilot_start=date(2027, 1, 11), price_after_pilot=6000))


def make_pilot(engine, tenant_id) -> uuid.UUID:
    """A proposed pilot plan in a real (non-demo) tenant, written as the service role."""
    pid = uuid.uuid4()
    with engine.begin() as c:
        plant = c.execute(text("insert into plant (tenant_id, name) values (:t, 'Synthetic Plant 7') returning id"),
                          {"t": tenant_id}).scalar_one()
        line = c.execute(text("insert into line (tenant_id, plant_id, name) values (:t, :p, 'Line 2') returning id"),
                         {"t": tenant_id, "p": plant}).scalar_one()
        c.execute(text("insert into plan (id, tenant_id, plant_id, line_id, kind, lines, start_date, end_date, "
                       "amount, calculator_version) values (:id, :t, :p, :l, 'pilot', 1, '2027-01-11', "
                       "'2027-02-09', 0, 'test')"), {"id": pid, "t": tenant_id, "p": plant, "l": line})
    return pid


def make_study(engine, tenant_id, plan_id) -> uuid.UUID:
    sid = uuid.uuid4()
    with engine.begin() as c:
        c.execute(text("insert into case_study (id, tenant_id, plan_id, title, rule_version) values "
                       "(:id, :t, :p, 'Faster fixes on line 2', 'test')"), {"id": sid, "t": tenant_id, "p": plan_id})
    return sid


def test_create_update_stage_park_and_delete(svc):
    with svc() as s:
        p = pl.create(s, new(next_action="Call back", next_action_on=date(2026, 12, 11)), today=TODAY)
        assert pl.stage_of(p) == "contacted" and p.links == pl.LinkFacts()
        p = pl.update(s, p.id, new(organisation="Synthetic Bottling", kind="plant", notes="Two filler lines"))
        assert p.organisation == "Synthetic Bottling" and p.next_action is None and p.notes == "Two filler lines"
        p = pl.set_stage(s, p.id, "conversation_held", on=date(2026, 12, 8))
        assert pl.stage_of(p) == "conversation_held" and p.conversation_on == date(2026, 12, 8)
        with pytest.raises(StoreInvalidTransition):
            pl.set_stage(s, p.id, "loi_signed", on=TODAY)                       # never typed
        p = pl.park(s, p.id, "Budget frozen until Q3", on=TODAY)
        assert pl.stage_of(p) == "not_now" and p.not_now_on == TODAY
        with pytest.raises(StoreInvalidInput):
            pl.park(s, p.id, "  ", on=TODAY)
        p = pl.unpark(s, p.id)
        assert pl.stage_of(p) == "conversation_held"
        pl.delete(s, p.id)
        with pytest.raises(StoreNotFound):
            pl.get(s, p.id)


def test_stage_moves_forward_when_the_letter_pilot_and_case_study_change(svc, engine, tenants):
    tenant = tenants[0].tenant_id
    plan_id = make_pilot(engine, tenant)
    with svc() as s:
        p = pl.create(s, new(), today=TODAY)
        letter = make_loi(s)
        p = pl.link(s, p.id, loi_id=letter.id, plan_id=plan_id)
        assert pl.stage_of(p) == "contacted"                                  # draft letter, proposed pilot
        loi.mark_sent(s, letter.id, NOW)
        assert pl.stage_of(pl.get(s, p.id)) == "loi_sent"
        loi.mark_signed(s, letter.id, signed_file_ref="drive:signed.pdf", signed_on=TODAY, now=NOW)
        got = pl.get(s, p.id)
        assert pl.stage_of(got) == "loi_signed" and got.links.loi_signed_on == TODAY
    with engine.begin() as c:                                                 # brief 116 starts the pilot clock
        c.execute(text("update plan set status = 'active' where id = :id"), {"id": plan_id})
    with svc() as s:
        got = pl.get(s, p.id)
        assert pl.stage_of(got) == "pilot_live" and got.links.plan_label.startswith("Synthetic Plant 7")
    study = make_study(engine, tenant, plan_id)
    with svc() as s:
        got = pl.get(s, p.id)                                                 # found through the pilot plan
        assert got.links.case_study_id == study and got.links.case_study_from_plan
        assert pl.stage_of(got) == "pilot_live"
    with engine.begin() as c:                                                 # brief 136: the plant approves it
        c.execute(text("update case_study set status = 'approved', approved_at = now(), "
                       "approval = '{\"approver_name\": \"A\"}'::jsonb where id = :id"), {"id": study})
    with svc() as s:
        assert pl.stage_of(pl.get(s, p.id)) == "case_study_approved"
        c = pl.counts(pl.list_all(s))
        assert c.lois_signed >= 1 and c.pilots_live >= 1 and c.case_studies_approved >= 1


def test_a_record_links_to_one_prospect_only_and_demo_data_never(svc, engine, tenants):
    with svc() as s:
        a = pl.create(s, new(), today=TODAY)
        b = pl.create(s, new(), today=TODAY)
        letter = make_loi(s)
        pl.link(s, a.id, loi_id=letter.id)
        with pytest.raises(StoreInvalidTransition):
            pl.link(s, b.id, loi_id=letter.id)
        with pytest.raises(StoreNotFound):
            pl.link(s, b.id, loi_id=uuid.uuid4())
        assert pl.link(s, a.id, loi_id=None).links.loi_id is None              # unlink
        opts = pl.link_options(s)
        assert any(o.id == letter.id and o.linked_to is None for o in opts.lois)
    demo = uuid.UUID("1f511451-7f9f-5c24-8644-8174134282ac")
    with engine.begin() as c:
        c.execute(text("insert into tenant (id, name) values (:t, 'Demo') on conflict do nothing"), {"t": demo})
    demo_plan = make_pilot(engine, demo)
    with svc() as s:
        with pytest.raises(StoreInvalidInput):
            pl.link(s, a.id, plan_id=demo_plan)
        assert all(o.id != demo_plan for o in pl.link_options(s).plans)


def test_import_skips_duplicates_and_pages(svc):
    with svc() as s:
        org = f"Synthetic Import {uuid.uuid4().hex[:6]}"
        csv_text = (f"organisation,type,person,stage\n{org},plant,Ana Ruiz,conversation held\n"
                    f"{org},plant,Ana Ruiz,\n{org} Group,MEP centre,,\n")
        rows_, bad = pl.parse_csv(csv_text, today=TODAY)
        assert bad == []
        res = pl.import_rows(s, rows_, today=TODAY)
        assert [p.organisation for p in res.created] == [org, f"{org} Group"]
        assert res.skipped == [(3, "already in the pipeline (same organisation and person)")]
        assert pl.stage_of(res.created[0]) == "conversation_held" and res.created[0].conversation_on == TODAY
        again = pl.import_rows(s, rows_, today=TODAY)
        assert again.created == [] and len(again.skipped) == 3
        first = pl.list_prospects(s, limit=1)
        assert len(first.items) == 1 and first.next_cursor
        second = pl.list_prospects(s, cursor=first.next_cursor, limit=1)
        assert second.items[0].id > first.items[0].id


def test_plant_users_see_no_prospect(svc, a):
    with svc() as s:
        pl.create(s, new(), today=TODAY)
    with a() as t:
        assert t.conn.execute(text("select count(*) from pipeline_prospect")).scalar_one() == 0
