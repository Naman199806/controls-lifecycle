"""Asset register store (brief 64) against a real Postgres with RLS. Skipped when no database is available."""
from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from parser.assets import import_assets
from store import StoreInvalidTransition, StoreNotFound, extractions, lines, machines, plants
from store import assets
from store.errors import StoreInvalidInput

FIX = Path(__file__).resolve().parents[2] / "parser" / "tests" / "fixtures"


@pytest.fixture
def a(engine):
    """A fresh tenant per test: external ids are unique per tenant, so tests must not share one."""
    from store import tenant_session

    uid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text("insert into auth.users (id) values (:u)"), {"u": uid})
        tid = conn.execute(text("insert into tenant (name) values ('Assets') returning id")).scalar_one()
        conn.execute(text("insert into tenant_member (tenant_id, user_id, role) values (:t, :u, 'owner')"),
                     {"t": tid, "u": uid})
    return lambda: tenant_session(engine, tid, uid)


def maximo():
    return import_assets(FIX / "assets_maximo.csv")


def proposal_for(c, **kw):
    payload = {"manufacturer": "Atlas Copco", "model": "GA37", "category": "compressor", "confidence": 0.8,
               "notes": None, "warnings": []}
    payload.update(kw)
    return assets.ProposalIn(machine_id=c.machine_id, external_id=c.external_id, source_row=c.source_row,
                             payload=payload, confidence=payload["confidence"], evidence=c.text)


def test_import_creates_plant_lines_machines_hierarchy(a):
    with a() as s:
        saved = assets.save_import(s, "maximo.csv", maximo())
        imp = saved.import_
        assert (imp.total_rows, imp.imported_rows, imp.rejected_rows) == (8, 5, 3)
        assert (imp.machines_created, imp.machines_updated) == (5, 0)
        assert imp.lines_created == 3 and imp.clean_rows == 4 and imp.needs_review_rows == 1
        assert {r["row"] for r in imp.rejected} == {7, 8, 9} and imp.ai_status == "skipped"   # AI not run yet
        assert imp.id.version == 7
        plant = plants.get(s, imp.plant_id)
        assert plant.name == assets.DEFAULT_PLANT
        by_ext = {m.external_id: m for m in assets.list_machines(s, imp.id).items}
        cmp1 = by_ext["CMP-001"]
        assert (cmp1.oem, cmp1.model, cmp1.category, cmp1.criticality, cmp1.commissioned_year) == \
            ("Atlas Copco", "GA37", "compressor", 4, 2015)
        assert cmp1.serial_number == "API123456" and cmp1.line_name == "UTIL-AIR" and cmp1.source_row == 2
        assert by_ext["RB-10-CTRL"].parent_machine_id == by_ext["RB-10"].id
        assert by_ext["RB-10-CTRL"].line_id == by_ext["RB-10"].line_id
        messy = by_ext["CMP-002"]
        assert messy.oem is None and messy.category == "other"
        assert [c.external_id for c in saved.needs_ai] == ["CMP-002"]
        assert "ATLAS GA37 COMP #2" in saved.needs_ai[0].text and saved.needs_ai[0].machine_id == messy.id
        # machines are ordinary machines: the plant pages see them
        assert {m.name for m in machines.list(s, cmp1.line_id).items} == {"Air compressor 1", "ATLAS GA37 COMP #2"}


def test_reimport_updates_not_duplicates_and_keeps_accepted_values(a):
    with a() as s:
        p = plants.create(s, "Bedford")
        first = assets.save_import(s, "maximo.csv", maximo(), plant_id=p.id)
        c = first.needs_ai[0]
        assets.record_proposals(s, first.import_.id, [proposal_for(c)], model="fake-1", ai_status="done")
        x = assets.list_proposals(s, first.import_.id).items[0]
        assets.accept_proposal(s, x.id, s.user_id)
        again = assets.save_import(s, "maximo.csv", maximo(), plant_id=p.id)
        assert (again.import_.machines_created, again.import_.machines_updated) == (0, 5)
        assert again.import_.lines_created == 0 and again.needs_ai == []   # accepted values kept
        m = machines.get(s, c.machine_id)
        assert assets.get_machine(s, m.id).oem == "Atlas Copco"


def test_existing_machine_with_same_name_is_adopted(a):
    with a() as s:
        p = plants.create(s, "Adopt plant")
        ln = lines.create(s, p.id, "Old line")
        old = machines.create(s, ln.id, "Air compressor 1")
        saved = assets.save_import(s, "maximo.csv", maximo(), plant_id=p.id)
        assert saved.import_.machines_created == 4 and saved.import_.machines_updated == 1
        got = assets.get_machine(s, old.id)
        assert got.external_id == "CMP-001" and got.source_format == "maximo"


def test_proposals_go_to_review_queue_with_evidence_and_accept_applies(a):
    with a() as s:
        saved = assets.save_import(s, "maximo.csv", maximo())
        c = saved.needs_ai[0]
        n = assets.record_proposals(s, saved.import_.id, [proposal_for(c, confidence=0.35)], model="fake-1",
                                    ai_status="done")
        assert n == 1 and assets.get_import(s, saved.import_.id).proposals == 1
        assert assets.get_import(s, saved.import_.id).ai_status == "done"
        pend = [x for x in extractions.list_pending(s, limit=500).items if x.source_kind == "asset_register"]
        x = next(p for p in pend if p.payload["machine_id"] == str(c.machine_id))
        assert x.target_table == "machine" and x.status == "proposed" and x.model == "fake-1"
        assert x.evidence[0].kind == "text_span" and "ATLAS GA37 COMP #2" in x.evidence[0].excerpt
        assert x.evidence[0].locator["row"] == 3 and x.evidence[0].locator["file"] == "maximo.csv"
        # nothing applied yet
        assert assets.get_machine(s, c.machine_id).oem is None
        low = assets.list_proposals(s, max_confidence=0.5).items
        assert x.id in [p.id for p in low]
        assert x.id not in [p.id for p in assets.list_proposals(s, max_confidence=0.2).items]

        m, done = assets.accept_proposal(s, x.id, s.user_id, category="pump")   # a person may correct it
        assert (m.oem, m.model, m.category) == ("Atlas Copco", "GA37", "pump")
        assert done.status == "confirmed" and done.target_id == c.machine_id and done.reviewed_by == s.user_id
        with pytest.raises(StoreInvalidTransition):
            assets.accept_proposal(s, x.id, s.user_id)
        assert c.machine_id not in [u.id for u in assets.list_unmatched(s, saved.import_.id).items]


def test_accept_validation(a):
    with a() as s:
        saved = assets.save_import(s, "maximo.csv", maximo())
        c = saved.needs_ai[0]
        assets.record_proposals(s, saved.import_.id, [proposal_for(c)], model="m", ai_status="done")
        x = assets.list_proposals(s, saved.import_.id).items[0]
        with pytest.raises(StoreInvalidInput):
            assets.accept_proposal(s, x.id, s.user_id, category="spaceship")
        with pytest.raises(StoreNotFound):
            assets.accept_proposal(s, uuid.uuid4(), s.user_id)


def test_unmatched_lists_rows_that_did_not_map_cleanly(a):
    with a() as s:
        saved = assets.save_import(s, "maximo.csv", maximo())
        um = assets.list_unmatched(s, saved.import_.id).items
        assert [m.external_id for m in um] == ["CMP-002"]


def test_no_duplicate_pending_proposal_on_reimport(a):
    with a() as s:
        p = plants.create(s, "Dup plant")
        first = assets.save_import(s, "maximo.csv", maximo(), plant_id=p.id)
        assets.record_proposals(s, first.import_.id, [proposal_for(first.needs_ai[0])], model="m", ai_status="done")
        again = assets.save_import(s, "maximo.csv", maximo(), plant_id=p.id)
        assert again.needs_ai == [] and again.import_.needs_review_rows == 1


def test_asset_already_in_another_plant_is_a_bad_row(a):
    with a() as s:
        first = assets.save_import(s, "maximo.csv", maximo())
        other = plants.create(s, "Other plant")
        again = assets.save_import(s, "maximo.csv", maximo(), plant_id=other.id)
        assert again.import_.machines_created == 0 and again.import_.imported_rows == 0
        assert again.import_.rejected_rows == 8
        reasons = [r["reason"] for r in again.import_.rejected]
        assert any("already imported into plant" in r and "Asset register" in r for r in reasons)
        assert assets.get_machine(s, assets.list_machines(s, first.import_.id).items[0].id).line_id


def test_tenant_isolation(a, b):
    with a() as s:
        saved = assets.save_import(s, "maximo.csv", maximo())
        assets.record_proposals(s, saved.import_.id, [proposal_for(saved.needs_ai[0])], model="m", ai_status="done")
        pid = saved.import_.plant_id
    with b() as s:
        with pytest.raises(StoreNotFound):
            assets.get_import(s, saved.import_.id)
        with pytest.raises(StoreNotFound):
            assets.save_import(s, "maximo.csv", maximo(), plant_id=pid)
        assert assets.list_proposals(s).items == [] and assets.list_unmatched(s).items == []
        assert s.conn.execute(text("select count(*) from asset_import")).scalar_one() == 0


def test_rls_enabled_on_asset_import(engine):
    with engine.begin() as conn:
        assert conn.execute(text("select relrowsecurity from pg_class where relname = 'asset_import'")).scalar_one()


def test_pagination(a):
    with a() as s:
        saved = assets.save_import(s, "maximo.csv", maximo())
        page = assets.list_machines(s, saved.import_.id, limit=2)
        assert len(page.items) == 2 and page.next_cursor
        rest = assets.list_machines(s, saved.import_.id, cursor=page.next_cursor, limit=10)
        assert len(rest.items) == 3 and rest.next_cursor is None


def test_needs_review_skips_rejected_and_pending_and_keeps_source_text(a):
    with a() as s:
        saved = assets.save_import(s, "maximo.csv", maximo())
        nr = assets.needs_review(s, saved.import_.id)
        assert [x.external_id for x in nr] == ["CMP-002"] and "ATLAS GA37 COMP #2" in nr[0].text
        assets.record_proposals(s, saved.import_.id, [proposal_for(nr[0])], model="m", ai_status="done")
        assert assets.needs_review(s, saved.import_.id) == []
        x = assets.list_proposals(s, saved.import_.id).items[0]
        extractions.reject(s, x.id, s.user_id, reason="not an Atlas Copco")
        assert assets.needs_review(s, saved.import_.id) == []        # a person said no: not re-proposed
        assert [m.external_id for m in assets.list_unmatched(s).items] == ["CMP-002"]


def test_record_proposals_validates(a):
    with a() as s:
        saved = assets.save_import(s, "maximo.csv", maximo())
        with pytest.raises(StoreInvalidInput):
            assets.record_proposals(s, saved.import_.id, [], model=None, ai_status="bogus")
        with pytest.raises(StoreNotFound):
            assets.record_proposals(s, uuid.uuid4(), [], model=None, ai_status="done")
        assets.set_ai_status(s, saved.import_.id, "not_configured")
        assert assets.get_import(s, saved.import_.id).ai_status == "not_configured"
