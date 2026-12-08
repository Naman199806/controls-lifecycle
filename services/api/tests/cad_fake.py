"""In-memory stand-in for store.cad_parts (same transitions and errors). Shared by the API, worker and e2e tests.
The real repository is covered against Postgres in packages/store/tests/test_cad_parts_db.py."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID, uuid4

import store
from store import cad_parts as real
from store.errors import StoreInvalidTransition


class FakeCadParts:
    PartIn = real.PartIn
    FILE_KINDS = real.FILE_KINDS
    params_hash = staticmethod(real.params_hash)

    def __init__(self, db=None):
        self.db = db
        self.rows: dict[UUID, tuple[str, real.Part]] = {}

    def _mine(self, s, pid) -> real.Part:
        got = self.rows.get(UUID(str(pid)))
        if got is None or got[0] != str(s.tenant_id):
            raise store.StoreNotFound(f"cad part {pid} not found")
        return got[1]

    def _put(self, s, p: real.Part) -> real.Part:
        self.rows[p.id] = (str(s.tenant_id), p)
        return p

    def _touch(self, s, p, **kw) -> real.Part:
        return self._put(s, replace(p, updated_at=datetime.now(timezone.utc), **kw))

    def create(self, s, p: real.PartIn) -> real.Part:
        real._validate(p)
        ptitle = mname = None
        if p.proposal_id is not None:
            if self.db is None:
                raise store.StoreNotFound("improvement_proposal not found")
            ptitle = self._proposal_title(s, p.proposal_id)
        if p.machine_id is not None:
            if self.db is None:
                raise store.StoreNotFound("machine not found")
            mname = self.db.get(s, "machine", p.machine_id).name
        now = datetime.now(timezone.utc)
        row = real.Part(
            id=uuid4(), title=p.title.strip(), template=p.template, template_version=p.template_version,
            parameters=dict(p.parameters), quantity=p.quantity, process=p.process, material=p.material,
            checks=list(p.checks), checks_version=p.checks_version, checks_passed=p.checks_passed, status="draft",
            origin=p.origin, request=p.request or None, ai_reasons=dict(p.ai_reasons or {}), model=p.model,
            proposal_id=p.proposal_id, proposal_title=ptitle, machine_id=p.machine_id, machine_name=mname,
            build_state="none", build_job_id=None, build_error_code=None, build_error=None, built_params_hash=None,
            files={}, build_info={}, approved_by=None, approved_at=None, approval_note=None,
            created_by=UUID(str(s.user_id)), created_at=now, updated_at=now)
        return self._put(s, row)

    def _proposal_title(self, s, pid) -> Optional[str]:
        repo = getattr(store, "proposals", None)
        if repo is not None and hasattr(repo, "_mine"):
            return repo._mine(s, pid).title
        return self.db.get(s, "improvement_proposal", pid).title

    def _draft(self, s, pid, action) -> real.Part:
        cur = self._mine(s, pid)
        if cur.status != "draft":
            raise StoreInvalidTransition(f"an approved part cannot {action}; make a new part instead",
                                         details={"status": cur.status})
        return cur

    def get(self, s, pid) -> real.Part:
        return self._mine(s, pid)

    def list_parts(self, s, *, proposal_id=None, machine_id=None, status=None, cursor=None, limit=None):
        if status is not None and status not in real.STATUSES:
            raise store.errors.StoreInvalidInput("bad status", details={"allowed": list(real.STATUSES)})
        rows = [p for t, p in self.rows.values() if t == str(s.tenant_id)
                and (proposal_id is None or p.proposal_id == proposal_id)
                and (machine_id is None or p.machine_id == machine_id)
                and (status is None or p.status == status)]
        rows.sort(key=lambda p: p.created_at)
        limit = limit or 50
        start = int(cursor) if cursor else 0
        nxt = str(start + limit) if start + limit < len(rows) else None
        return store.Page(items=rows[start:start + limit], next_cursor=nxt)

    def update_parameters(self, s, pid, *, title, template_version, parameters, quantity, process, material, checks,
                          checks_version, checks_passed) -> real.Part:
        cur = self._draft(s, pid, "change")
        real._validate_core(title, cur.template, parameters, quantity, checks)
        return self._touch(s, cur, title=title.strip(), template_version=template_version,
                           parameters=dict(parameters), quantity=quantity, process=process, material=material,
                           checks=list(checks), checks_version=checks_version, checks_passed=checks_passed,
                           build_state="none", build_job_id=None, build_error_code=None, build_error=None,
                           built_params_hash=None, files={}, build_info={})

    def mark_queued(self, s, pid) -> real.Part:
        cur = self._draft(s, pid, "be rebuilt")
        return self._touch(s, cur, build_state="queued", build_job_id=None, build_error_code=None, build_error=None)

    def set_build_job(self, s, pid, job_id) -> None:
        cur = self._mine(s, pid)
        self._put(s, replace(cur, build_job_id=job_id))

    def record_build(self, s, pid, *, built_hash, files, info) -> tuple[real.Part, bool]:
        cur = self._mine(s, pid)
        if cur.status != "draft" or cur.params_hash != built_hash:
            return cur, False
        return self._touch(s, cur, build_state="ready", build_error_code=None, build_error=None,
                           built_params_hash=built_hash, files=dict(files), build_info=dict(info)), True

    def record_build_failed(self, s, pid, *, built_hash, code, message) -> real.Part:
        cur = self._mine(s, pid)
        if cur.status != "draft" or cur.params_hash != built_hash:
            return cur
        return self._touch(s, cur, build_state="failed", build_error_code=code, build_error=message)

    def approve(self, s, pid, *, note: Optional[str] = None) -> real.Part:
        cur = self._draft(s, pid, "be approved again")
        if not cur.checks_passed:
            failed = [c.get("rule_id") for c in cur.checks if c.get("status") == "fail"]
            raise StoreInvalidTransition("a part with a failed DFM check cannot be approved",
                                         details={"reason": "checks_failed", "failed": failed})
        if not cur.files_current:
            raise StoreInvalidTransition("build the files from the current parameters before approving",
                                         details={"reason": "files_not_current", "build_state": cur.build_state})
        return self._touch(s, cur, status="approved", approved_by=UUID(str(s.user_id)),
                           approved_at=datetime.now(timezone.utc), approval_note=note or None)


def install(monkeypatch, db=None) -> FakeCadParts:
    repo = FakeCadParts(db)
    monkeypatch.setattr(store, "cad_parts", repo, raising=False)
    return repo


__all__ = ["FakeCadParts", "install"]
