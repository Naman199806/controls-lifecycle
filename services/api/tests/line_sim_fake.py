"""In-memory stand-in for store.line_models (same versioning and errors). Shared by route and e2e tests.
The real repository is covered against Postgres in packages/store/tests/test_line_models_db.py."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID, uuid4

import store
from store import line_models as real


class FakeLineModels:
    SimRunIn = real.SimRunIn

    def __init__(self, db, proposals=None):
        self.db = db
        self.proposals = proposals
        self.models: dict[tuple[str, UUID], real.StoredLineModel] = {}
        self.runs: list[tuple[str, real.SimRun]] = []

    def get_for_line(self, s, line_id):
        self.db.get(s, "line", line_id)
        return self.models.get((s.tenant_id, line_id))

    def save(self, s, line_id, model, *, model_version, expected_version):
        cur = self.get_for_line(s, line_id)
        now = datetime.now(timezone.utc)
        if cur is None:
            if expected_version not in (None, 0):
                raise store.StoreInvalidTransition("the line has no saved model yet; reload it")
            row = real.StoredLineModel(id=uuid4(), line_id=line_id, model=model, version=1,
                                       model_version=model_version, calibration=None, calibration_status=None,
                                       updated_by=UUID(s.user_id), created_at=now, updated_at=now)
        else:
            if expected_version != cur.version:
                raise store.StoreInvalidTransition("the model changed since you opened it; reload it")
            row = replace(cur, model=model, version=cur.version + 1, model_version=model_version, calibration=None,
                          calibration_status=None, updated_at=now)
        self.models[(s.tenant_id, line_id)] = row
        return row

    def set_calibration(self, s, line_id, calibration, *, status, model_version):
        if status not in real.CALIBRATION_STATUSES:
            raise store.errors.StoreInvalidInput("bad status")
        cur = self.get_for_line(s, line_id)
        if cur is None:
            raise store.StoreNotFound("no model")
        if cur.model_version != model_version:
            raise store.StoreInvalidTransition("the model changed since this calibration ran; run it again")
        row = replace(cur, calibration=calibration, calibration_status=status)
        self.models[(s.tenant_id, line_id)] = row
        return row

    def record_run(self, s, run):
        if run.kind not in real.KINDS:
            raise store.errors.StoreInvalidInput("bad kind")
        self.db.get(s, "line", run.line_id)
        if run.proposal_id is not None and self.proposals is not None:
            p = self.proposals.get(s, run.proposal_id)
            if p.line_id != run.line_id:
                raise store.errors.StoreInvalidInput("the proposal is for another line")
        row = real.SimRun(id=uuid4(), line_id=run.line_id, kind=run.kind, proposal_id=run.proposal_id,
                          label=run.label, seed=run.seed, replications=run.replications,
                          horizon_minutes=run.horizon_minutes, engine_version=run.engine_version,
                          model_version=run.model_version, line_model_version=run.line_model_version,
                          inputs=run.inputs, outputs=run.outputs, summary=run.summary, created_by=UUID(s.user_id),
                          created_at=datetime.now(timezone.utc))
        self.runs.append((s.tenant_id, row))
        return row

    def get_run(self, s, run_id):
        for t, r in self.runs:
            if t == s.tenant_id and r.id == run_id:
                return r
        raise store.StoreNotFound(f"simulation run {run_id} not found")

    def list_runs(self, s, line_id, *, cursor=None, limit=None):
        self.db.get(s, "line", line_id)
        items = [r for t, r in reversed(self.runs) if t == s.tenant_id and r.line_id == line_id]
        return store.Page(items=items[:limit or 50], next_cursor=None)
