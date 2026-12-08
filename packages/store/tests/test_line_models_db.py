"""Line model + simulation run repository (brief 102) against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import time
import uuid

import pytest
from sqlalchemy import text

from store import line_models as lm
from store import lines, machines, plants
from store import proposals as pr
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

MODEL = {"name": "Filler line 1", "stations": [{"key": "a", "name": "Filler", "cycle_seconds": 3}],
         "buffers": [], "ideal_cycle_seconds": 3}
CAL = {"status": "calibrated", "deviation_points": 1.2, "model_version": "m-abc"}


def a_line(s, tag=None):
    tag = tag or uuid.uuid4().hex[:6]
    p = plants.create(s, f"Sim plant {tag}")
    return lines.create(s, p.id, f"Line {tag}")


def run_in(line_id, **kw):
    d = dict(line_id=line_id, kind="what_if", seed=42, replications=30, horizon_minutes=2400,
             engine_version="line-sim-1.0", model_version="m-abc", line_model_version=1,
             inputs={"model": MODEL, "changes": []}, outputs={"summary": "x"}, summary="OEE 62% -> 66%",
             label="Fix the infeed jams")
    d.update(kw)
    return lm.SimRunIn(**d)


def test_save_get_and_optimistic_version(a):
    with a() as s:
        ln = a_line(s)
        assert lm.get_for_line(s, ln.id) is None
        m1 = lm.save(s, ln.id, MODEL, model_version="m-1", expected_version=None)
        assert (m1.version, m1.model_version, m1.model, m1.calibration) == (1, "m-1", MODEL, None)
        with pytest.raises(StoreInvalidTransition):
            lm.save(s, ln.id, MODEL, model_version="m-x", expected_version=None)     # exists already
        m2 = lm.save(s, ln.id, {**MODEL, "buffers": []}, model_version="m-2", expected_version=1)
        assert m2.version == 2 and m2.id == m1.id and m2.updated_by is not None
        with pytest.raises(StoreInvalidTransition):
            lm.save(s, ln.id, MODEL, model_version="m-3", expected_version=1)        # stale edit
        assert lm.get_for_line(s, ln.id).version == 2


def test_calibration_is_kept_for_its_model_and_cleared_on_edit(a):
    with a() as s:
        ln = a_line(s)
        m = lm.save(s, ln.id, MODEL, model_version="m-1", expected_version=None)
        got = lm.set_calibration(s, ln.id, CAL, status="calibrated", model_version="m-1")
        assert (got.calibration_status, got.calibration) == ("calibrated", CAL)
        with pytest.raises(StoreInvalidTransition):
            lm.set_calibration(s, ln.id, CAL, status="calibrated", model_version="m-old")
        with pytest.raises(StoreInvalidInput):
            lm.set_calibration(s, ln.id, CAL, status="great", model_version="m-1")
        edited = lm.save(s, ln.id, MODEL, model_version="m-2", expected_version=m.version)
        assert edited.calibration is None and edited.calibration_status is None


def test_runs_record_list_and_get(a):
    with a() as s:
        ln = a_line(s)
        r1 = lm.record_run(s, run_in(ln.id, kind="calibration", label=None))
        time.sleep(0.003)                       # UUIDv7 ids sort by the millisecond
        r2 = lm.record_run(s, run_in(ln.id))
        assert (r2.seed, r2.replications, r2.engine_version, r2.summary) == (42, 30, "line-sim-1.0", "OEE 62% -> 66%")
        assert r2.inputs["model"] == MODEL and r2.created_by is not None
        page = lm.list_runs(s, ln.id, limit=1)
        assert [x.id for x in page.items] == [r2.id] and page.next_cursor    # newest first
        rest = lm.list_runs(s, ln.id, cursor=page.next_cursor, limit=5)
        assert [x.id for x in rest.items] == [r1.id]
        assert lm.get_run(s, r1.id).kind == "calibration"
        with pytest.raises(StoreNotFound):
            lm.get_run(s, uuid.uuid4())


def test_run_validation_and_proposal_link(a):
    with a() as s:
        ln = a_line(s)
        other = a_line(s)
        m = machines.create(s, ln.id, "Filler")
        with pytest.raises(StoreInvalidInput):
            lm.record_run(s, run_in(ln.id, kind="guess"))
        with pytest.raises(StoreInvalidInput):
            lm.record_run(s, run_in(ln.id, replications=0))
        with pytest.raises(StoreNotFound):
            lm.record_run(s, run_in(uuid.uuid4()))
        p = pr.create(s, pr.ProposalIn(
            line_id=ln.id, machine_id=m.id, loss_key=f"{m.id}|JAM", loss_label="Filler · JAM", loss_minutes=60,
            loss_events=3, loss_window_days=7, horizon="short", category="fix", title="Rails", what="Fix rails",
            why="", inputs={}, result={}, calculator_version="payback-1.0"))
        r = lm.record_run(s, run_in(ln.id, proposal_id=p.id))
        assert r.proposal_id == p.id
        with pytest.raises(StoreInvalidInput):
            lm.record_run(s, run_in(other.id, proposal_id=p.id))     # proposal of another line
        with pytest.raises(StoreNotFound):
            lm.record_run(s, run_in(ln.id, proposal_id=uuid.uuid4()))


def test_rls_isolates_tenants(a, b):
    with a() as s:
        ln = a_line(s)
        lm.save(s, ln.id, MODEL, model_version="m-1", expected_version=None)
        r = lm.record_run(s, run_in(ln.id))
    with b() as s:
        with pytest.raises(StoreNotFound):
            lm.get_for_line(s, ln.id)
        with pytest.raises(StoreNotFound):
            lm.save(s, ln.id, MODEL, model_version="m-1", expected_version=None)
        with pytest.raises(StoreNotFound):
            lm.get_run(s, r.id)
        with pytest.raises(StoreNotFound):
            lm.list_runs(s, ln.id)
        with pytest.raises(StoreNotFound):
            lm.record_run(s, run_in(ln.id))
        assert s.conn.execute(text("select count(*) from sim_run")).scalar_one() == 0
        assert s.conn.execute(text("select count(*) from line_model")).scalar_one() == 0
