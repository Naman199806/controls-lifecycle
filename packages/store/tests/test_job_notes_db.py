"""Job notes (brief 155) against a real Postgres with RLS. Skipped without a database. Synthetic data only."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import audit, incidents as inc
from store import job_notes as jn
from store import library, line_hub, lines, machines, plants
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


def now() -> datetime:
    return datetime.now(timezone.utc)


def filler(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    ln = lines.create(s, plants.create(s, f"Job notes plant {tag}").id, "Filler line 1")
    return ln, machines.create(s, ln.id, f"Filler {tag}", oem="Krones", model="Modulfill")


def past_stop(s, m, *, days, fix="Replaced the infeed photo-eye", code="F-231", part=None):
    i = inc.create(s, inc.IncidentIn(title="Infeed jam", machine_id=m.id, fault_code=code,
                                     started_at=now() - timedelta(days=days)))
    if part:
        inc.add_event(s, i.id, inc.EventIn(kind="part_used", data={"catalog": part, "qty": 1}))
    inc.add_event(s, i.id, inc.EventIn(kind="action", text="Reset the clutch", result="did_not_work"))
    return inc.set_status(s, i.id, "resolved", fix_text=fix)


def test_brief_inputs_same_machine_same_fault_with_parts_bins_and_loto(a):
    with a() as s:
        ln, m = filler(s)
        _, other = filler(s)
        part = f"42EF-{uuid.uuid4().hex[:8].upper()}"     # unique: other tests share this tenant's storeroom
        p1 = past_stop(s, m, days=3, part=part)
        p2 = past_stop(s, m, days=30, code="f 231")
        past_stop(s, m, days=500)                       # outside the window
        past_stop(s, m, days=4, code="F-999")           # other fault
        past_stop(s, other, days=2)                     # other machine
        s.conn.execute(text("insert into storeroom_item (tenant_id, raw_part_number, quantity, bin) values "
                            "(:t, :p, 2, 'A-03-2')"), {"t": s.tenant_id, "p": part})
        audit.put_template(s, m.id, [audit.EnergySourceIn("electrical", "Main disconnect", "Q1", ""),
                                     audit.EnergySourceIn("pneumatic", "Air", "V1", "")])
        open_ = inc.create(s, inc.IncidentIn(title="Infeed jam again", machine_id=m.id, fault_code="F231"))
        stop = jn.stop_for_incident(s, open_.id)
        assert stop.is_open and stop.line_id == ln.id
        got = jn.brief_inputs(s, stop)
        assert [p.id for p in got.past] == [p1.id, p2.id]
        assert got.past[0].parts[0].catalog == part and got.past[0].parts[0].event_id
        assert got.bins[part].bin == "A-03-2" and got.bins[part].on_hand == 2
        assert got.loto and got.loto.energy_sources == 2 and got.loto.kinds == ("electrical", "pneumatic")


def test_brief_inputs_include_closed_work_orders(a):
    with a() as s:
        _, m = filler(s)
        wid = s.conn.execute(text(
            "insert into work_order (tenant_id, machine_id, description, failure_code, opened_at, closed_at, wo_type, "
            "raw_part_ref) values (:t, :m, 'Replaced photo-eye at infeed', 'F-231', :o, :c, 'corrective', "
            "'42EF-D2MPAK-F4') returning id"),
            {"t": s.tenant_id, "m": m.id, "o": now() - timedelta(days=9), "c": now() - timedelta(days=9)}).scalar_one()
        open_wo = s.conn.execute(text(
            "insert into work_order (tenant_id, machine_id, description, failure_code, opened_at, wo_type) "
            "values (:t, :m, 'Infeed jam', 'F231', :o, 'corrective') returning id"),
            {"t": s.tenant_id, "m": m.id, "o": now()}).scalar_one()
        stop = jn.stop_for_work_order(s, open_wo)
        assert stop.kind == "work_order" and stop.is_open
        got = jn.brief_inputs(s, stop)
        assert [(p.kind, p.id) for p in got.past] == [("work_order", wid)]
        assert got.past[0].parts[0].catalog == "42EF-D2MPAK-F4"
        with pytest.raises(StoreNotFound):
            jn.stop_for_work_order(s, uuid.uuid4())


def test_no_machine_or_fault_means_no_history(a):
    with a() as s:
        i = inc.create(s, inc.IncidentIn(title="Air pressure low"))
        got = jn.brief_inputs(s, jn.stop_for_incident(s, i.id))
        assert got.past == [] and got.loto is None and got.meanings == []


def _main_bodies(s, line_id):
    return [m.body or "" for m in line_hub.line_main(s, line_id).items]


def test_draft_is_never_in_line_main_and_confirm_files_it_under_machine_and_fault(a):
    with a() as s:
        ln, m = filler(s)
        i = inc.create(s, inc.IncidentIn(title="Infeed jam", machine_id=m.id, fault_code="F-231"))
        with pytest.raises(StoreInvalidTransition):                     # still open
            jn.save_draft(s, i.id, draft_text="x", body={}, origin="rules")
        inc.set_status(s, i.id, "resolved", fix_text="Cleaned the photo-eye")
        d1 = jn.save_draft(s, i.id, draft_text="First draft.", body={"sentences": []}, origin="ai", model="fake-1")
        d2 = jn.save_draft(s, i.id, draft_text="Photo-eye dirty; cleaned it.", body={}, origin="rules", language="es")
        assert jn.get(s, d1.id).status == "superseded" and jn.current(s, i.id).id == d2.id
        assert all("Photo-eye dirty" not in b for b in _main_bodies(s, ln.id))           # a draft is not filed
        with pytest.raises(StoreInvalidTransition):
            jn.confirm(s, d1.id, confirmed_by_name="Ana")                                # superseded
        with pytest.raises(StoreInvalidInput):
            jn.confirm(s, d2.id, confirmed_by_name=" ")
        c = jn.confirm(s, d2.id, confirmed_by_name="Ana", text="Photo-eye PE-12 dirty: cleaned and realigned it.")
        assert (c.status, c.edited, c.confirmed_by_name, c.confirmed_by) == ("confirmed", True, "Ana", s.user_id)
        assert c.library_item_id and c.library_revision_id and c.language == "es"
        main = line_hub.main_item(s, c.library_item_id)
        assert main.machine_id == m.id and main.kind == "troubleshooting" and "F-231" in main.title
        assert main.approver_name == "Ana" and "PE-12 dirty" in (main.body or "") and "job-fix:f231" in main.tags
        assert jn.confirmed_for(s, m.id, "f231")[0].id == c.id
        with pytest.raises(StoreInvalidTransition):                     # one confirmed summary per stop
            jn.save_draft(s, i.id, draft_text="again", body={}, origin="rules")
        with pytest.raises(StoreInvalidTransition):
            jn.confirm(s, c.id, confirmed_by_name="Ana")

        # the next stop of the same machine + fault adds a revision to the same item, newest first
        j = inc.create(s, inc.IncidentIn(title="Infeed jam 2", machine_id=m.id, fault_code="F231"))
        inc.set_status(s, j.id, "resolved", fix_text="Realigned the reflector")
        c2 = jn.confirm(s, jn.save_draft(s, j.id, draft_text="Reflector knocked: realigned.", body={},
                                         origin="rules").id, confirmed_by_name="Raj")
        assert c2.library_item_id == c.library_item_id and not c2.edited
        body = line_hub.main_item(s, c.library_item_id).body or ""
        assert body.index("Reflector knocked") < body.index("PE-12 dirty")
        # the brief of a later stop sees the confirmed summary
        k = inc.create(s, inc.IncidentIn(title="Infeed jam 3", machine_id=m.id, fault_code="F-231"))
        past = jn.brief_inputs(s, jn.stop_for_incident(s, k.id)).past
        assert past[0].confirmed_summary == "Reflector knocked: realigned." and past[0].summary_library_item_id


def test_confirm_without_a_line_is_recorded_but_not_filed(a):
    with a() as s:
        i = inc.create(s, inc.IncidentIn(title="Air pressure low"))
        inc.set_status(s, i.id, "resolved", fix_text="Opened the main valve")
        c = jn.confirm(s, jn.save_draft(s, i.id, draft_text="Main valve was shut.", body={}, origin="rules").id,
                       confirmed_by_name="Ana")
        assert c.status == "confirmed" and c.library_item_id is None


def test_database_refuses_a_filed_draft(a):
    with a() as s:
        ln, m = filler(s)
        i = inc.create(s, inc.IncidentIn(title="Infeed jam", machine_id=m.id, fault_code="F-231"))
        inc.set_status(s, i.id, "resolved", fix_text="x")
        d = jn.save_draft(s, i.id, draft_text="Draft.", body={}, origin="rules")
        lib = library.create_item(s, library.ItemIn(line_id=ln.id, kind="maintenance", title="Other item")).id
        with pytest.raises(DBAPIError):
            with s.conn.begin_nested():
                s.conn.execute(text("update job_summary set library_item_id = :l where id = :id"),
                               {"l": lib, "id": d.id})
        with pytest.raises(DBAPIError):
            with s.conn.begin_nested():
                s.conn.execute(text("update job_summary set status = 'confirmed' where id = :id"), {"id": d.id})


def test_rls_hides_another_tenants_summaries(a, b):
    with a() as s:
        _, m = filler(s)
        i = inc.create(s, inc.IncidentIn(title="Infeed jam", machine_id=m.id, fault_code="F-231"))
        inc.set_status(s, i.id, "resolved", fix_text="x")
        d = jn.save_draft(s, i.id, draft_text="Tenant A draft.", body={}, origin="rules")
    with b() as s:
        with pytest.raises(StoreNotFound):
            jn.get(s, d.id)
        assert s.conn.execute(text("select count(*) from job_summary where id = :id"), {"id": d.id}).scalar_one() == 0
        with pytest.raises(StoreNotFound):
            jn.stop_for_incident(s, i.id)
