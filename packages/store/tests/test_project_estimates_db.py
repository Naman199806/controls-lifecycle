"""Brief 347: the estimate kept with a project, against a real Postgres with RLS. Skipped without a database."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from store import line_models as lm
from store import lines, plants
from store import project_estimates as pe
from store import projects
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound

EST = {"station_name": "Filler", "oee_points": {"p10": 1.0, "p50": 2.0, "p90": 3.0}}


def a_project_and_run(s):
    tag = uuid.uuid4().hex[:6]
    line = lines.create(s, plants.create(s, f"Plant {tag}").id, f"Line {tag}")
    p = projects.create(s, line.id, title="Fewer jams", kind="improvement", owner_name="Sam Sample")
    run = lm.record_run(s, lm.SimRunIn(
        line_id=line.id, kind="what_if", seed=1, replications=30, horizon_minutes=2400, engine_version="line-sim-1.0",
        model_version="m-1", inputs={"model": {}}, outputs={}))
    return p, run


def test_kept_once_and_read_back(a):
    with a() as s:
        p, run = a_project_and_run(s)
        assert pe.get(s, p.id) is None
        got = pe.add(s, p.id, run.id, EST)
        assert (got.run_id, got.estimate) == (run.id, EST) and got.created_by is not None
        with pytest.raises(StoreInvalidTransition):
            pe.add(s, p.id, run.id, {})
        with pytest.raises(StoreInvalidInput):
            pe.add(s, p.id, run.id, [])


def test_the_app_cannot_change_or_delete_it(a):
    with a() as s:
        p, run = a_project_and_run(s)
        pe.add(s, p.id, run.id, EST)
        for sql in ("update project_estimate set estimate = '{}'::jsonb", "delete from project_estimate"):
            assert s.conn.execute(text(sql)).rowcount == 0
        assert pe.get(s, p.id).estimate == EST


def test_tenants_stay_apart(a, b):
    with a() as s:
        p, run = a_project_and_run(s)
        pe.add(s, p.id, run.id, EST)
    with b() as s:
        with pytest.raises(StoreNotFound):
            pe.get(s, p.id)
        with pytest.raises(StoreNotFound):
            pe.add(s, p.id, run.id, EST)
        assert s.conn.execute(text("select count(*) from project_estimate")).scalar() == 0
