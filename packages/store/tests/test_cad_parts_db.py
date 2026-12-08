"""CAD part repository (brief 83) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from store import cad_parts as cp
from store import lines, machines, plants
from store import proposals as pr
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

PARAMS = {"sensor_thread": "M18", "standoff": 40, "width": 50, "quantity": 2, "process": "laser_bend",
          "material": "stainless_304"}
OK = [{"rule_id": "CAD-HOLE-2", "status": "pass", "subject": "Sensor hole"}]
BAD = [{"rule_id": "CAD-SLOT-1", "status": "fail", "subject": "Mounting slot"}]
FILES = {k: {"ref": f"cad/x/part.{k}", "bytes": 10, "sha256": "ab"} for k in cp.FILE_KINDS}


def item(**kw):
    d = dict(title="Infeed prox bracket", template="sensor_bracket", template_version="1", parameters=PARAMS,
             quantity=2, process="laser_bend", material="stainless_304", checks=OK, checks_version="cad-dfm-1.0",
             checks_passed=True)
    d.update(kw)
    return cp.PartIn(**d)


def machine_and_proposal(s):
    tag = uuid.uuid4().hex[:6]
    ln = lines.create(s, plants.create(s, f"CAD plant {tag}").id, "Line 1")
    m = machines.create(s, ln.id, f"Filler {tag}")
    p = pr.create(s, pr.ProposalIn(
        line_id=ln.id, machine_id=m.id, loss_key="k", loss_label="Filler · JAM", loss_minutes=10, loss_events=1,
        loss_window_days=7, horizon="short", category="poka_yoke", title="Fallen-bottle sensor", what="Add a prox",
        why="", inputs={}, result={}, calculator_version="payback-1.0"))
    return m, p


def build(s, part):
    return cp.record_build(s, part.id, built_hash=part.params_hash, files=FILES, info={"volume_mm3": 1})


def test_create_get_list_with_links(a):
    with a() as s:
        m, p = machine_and_proposal(s)
        part = cp.create(s, item(proposal_id=p.id, machine_id=m.id, origin="ai", request="M18 prox bracket",
                                 ai_reasons={"standoff": "40 mm asked"}, model="fake-model-1"))
        assert (part.status, part.build_state, part.origin, part.files) == ("draft", "none", "ai", {})
        assert part.proposal_title == "Fallen-bottle sensor" and part.machine_name == m.name
        assert part.parameters == PARAMS and part.ai_reasons == {"standoff": "40 mm asked"}
        other = cp.create(s, item(title="Plate", template="mounting_plate"))
        assert [x.id for x in cp.list_parts(s, proposal_id=p.id).items] == [part.id]
        assert [x.id for x in cp.list_parts(s, machine_id=m.id).items] == [part.id]
        ids = [x.id for x in cp.list_parts(s, limit=200).items]
        assert ids.index(part.id) < ids.index(other.id)


def test_build_then_approve_and_approved_is_frozen(a):
    with a() as s:
        part = cp.create(s, item())
        with pytest.raises(StoreInvalidTransition) as e:
            cp.approve(s, part.id)
        assert e.value.details["reason"] == "files_not_current"
        assert cp.mark_queued(s, part.id).build_state == "queued"
        cp.set_build_job(s, part.id, "job-1")
        got, applied = build(s, part)
        assert applied and got.build_state == "ready" and got.files_current and got.build_job_id == "job-1"
        ok = cp.approve(s, part.id, note="Checked against the drawing")
        assert ok.status == "approved" and ok.approved_by is not None and ok.approved_at is not None
        assert ok.approval_note == "Checked against the drawing"
        with pytest.raises(StoreInvalidTransition):
            cp.update_parameters(s, part.id, title="x", template_version="1", parameters={}, quantity=1,
                                 process="cnc", material="pom", checks=OK, checks_version="v", checks_passed=True)
        with pytest.raises(StoreInvalidTransition):
            cp.approve(s, part.id)
        with pytest.raises(StoreInvalidTransition):
            cp.mark_queued(s, part.id)


def test_failed_checks_block_approval_and_new_parameters_drop_files(a):
    with a() as s:
        part = cp.create(s, item(checks=BAD, checks_passed=False))
        build(s, part)
        with pytest.raises(StoreInvalidTransition) as e:
            cp.approve(s, part.id)
        assert e.value.details == {"reason": "checks_failed", "failed": ["CAD-SLOT-1"]}
        new = {**PARAMS, "standoff": 55}
        upd = cp.update_parameters(s, part.id, title="Bracket v2", template_version="1", parameters=new, quantity=3,
                                   process="laser_bend", material="stainless_304", checks=OK,
                                   checks_version="cad-dfm-1.0", checks_passed=True)
        assert (upd.title, upd.quantity, upd.build_state, upd.files, upd.checks_passed) == (
            "Bracket v2", 3, "none", {}, True)
        _, applied = cp.record_build(s, part.id, built_hash=part.params_hash, files=FILES, info={})   # stale build
        assert not applied and cp.get(s, part.id).build_state == "none"
        assert cp.record_build_failed(s, part.id, built_hash=part.params_hash, code="X", message="m").build_state == "none"
        failed = cp.record_build_failed(s, part.id, built_hash=upd.params_hash, code="CAD_BUILD_FAILED", message="kernel")
        assert (failed.build_state, failed.build_error_code) == ("failed", "CAD_BUILD_FAILED")
        build(s, upd)
        assert cp.approve(s, part.id).status == "approved"


def test_database_refuses_an_approval_the_rules_would_not_give(a):
    with a() as s:
        part = cp.create(s, item(checks=BAD, checks_passed=False))
        with pytest.raises(IntegrityError):
            with s.conn.begin_nested():
                s.conn.execute(text("update cad_part set status = 'approved', approved_at = now() where id = :id"),
                               {"id": part.id})


def test_validation(a):
    with a() as s:
        with pytest.raises(StoreInvalidInput):
            cp.create(s, item(template="rocket"))
        with pytest.raises(StoreInvalidInput):
            cp.create(s, item(title=" "))
        with pytest.raises(StoreInvalidInput):
            cp.create(s, item(quantity=0))
        with pytest.raises(StoreInvalidInput):
            cp.create(s, item(origin="robot"))
        with pytest.raises(StoreNotFound):
            cp.create(s, item(proposal_id=uuid.uuid4()))
        with pytest.raises(StoreNotFound):
            cp.get(s, uuid.uuid4())
        with pytest.raises(StoreInvalidInput):
            cp.list_parts(s, status="maybe")


def test_rls_isolates_tenants(a, b):
    with a() as s:
        m, p = machine_and_proposal(s)
        part = cp.create(s, item())
    with b() as s:
        with pytest.raises(StoreNotFound):
            cp.get(s, part.id)
        assert all(x.id != part.id for x in cp.list_parts(s, limit=200).items)
        with pytest.raises(StoreNotFound):
            cp.create(s, item(proposal_id=p.id))          # another tenant's proposal
        with pytest.raises(StoreNotFound):
            cp.create(s, item(machine_id=m.id))
        with pytest.raises(StoreNotFound):
            cp.approve(s, part.id)
        assert s.conn.execute(text("select count(*) from cad_part where id = :id"), {"id": part.id}).scalar_one() == 0


def test_params_hash_is_stable_and_order_free():
    h = cp.params_hash("v_block", "1", {"a": 1, "b": 2})
    assert h == cp.params_hash("v_block", "1", {"b": 2, "a": 1}) != cp.params_hash("v_block", "2", {"a": 1, "b": 2})
