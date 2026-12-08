"""In-memory stand-in for store.problem_reports (same transitions and errors). Shared by route and e2e tests.
The real repository is covered against Postgres in packages/store/tests/test_problem_reports_db.py."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from uuid import UUID, uuid4

import store
from store import problem_reports as real


@dataclass(frozen=True)
class FakeRevision:
    id: UUID
    version: int
    from_status: str | None
    to_status: str
    reason: str | None
    snapshot: dict | None
    changed_by: UUID | None
    changed_at: datetime


class FakeProblemReports:
    ReportIn = real.ReportIn
    KINDS = real.KINDS
    STATUSES = real.STATUSES

    def __init__(self, db):
        self.db = db
        self.rows: dict[UUID, tuple[str, real.ProblemReport]] = {}
        self.revs: dict[UUID, list[FakeRevision]] = {}

    def _mine(self, s, rid) -> real.ProblemReport:
        got = self.rows.get(UUID(str(rid)))
        if got is None or got[0] != s.tenant_id:
            raise store.StoreNotFound(f"problem report {rid} not found")
        return got[1]

    def _put(self, s, r):
        self.rows[r.id] = (s.tenant_id, r)
        return r

    def _log(self, s, r, f, t, reason, version):
        snap = {"kind": r.kind, "title": r.title, "disciplines": r.disciplines, "rca": r.rca}
        self.revs.setdefault(r.id, []).append(FakeRevision(uuid4(), version, f, t, reason, snap, UUID(s.user_id),
                                                           datetime.now(timezone.utc)))

    def _mine_all(self, s):
        return [r for t, r in self.rows.values() if t == s.tenant_id]

    def create(self, s, p):
        if p.kind not in real.KINDS:
            raise store.StoreInvalidInput("kind must be 3d or 8d")
        if not (p.title or "").strip():
            raise store.StoreInvalidInput("title must be 1 to 300 characters")
        name = None
        if p.machine_id is not None:
            name = self.db.get(s, "machine", p.machine_id).name
        if any(r.incident_id == p.incident_id and r.kind == p.kind for r in self._mine_all(s)):
            raise store.StoreInvalidInput(f"this incident already has a {p.kind.upper()}")
        now = datetime.now(timezone.utc)
        r = real.ProblemReport(
            id=uuid4(), incident_id=p.incident_id, machine_id=p.machine_id, machine_name=name, line_id=p.line_id,
            fault_code=(p.fault_code or "").strip() or None, started_at=p.started_at, kind=p.kind, status="draft",
            title=p.title.strip(), disciplines=p.disciplines, rca=p.rca, draft_meta=p.draft_meta,
            recurrence=p.recurrence, root_cause=None, root_cause_category=None, permanent_fixes=[], version=1,
            approved_by=None, approved_at=None, created_by=UUID(s.user_id), created_at=now, updated_at=now)
        self._log(s, r, None, "draft", None, 1)
        return self._put(s, r)

    def get(self, s, rid):
        return self._mine(s, rid)

    def list_for_incident(self, s, incident_id):
        return sorted([r for r in self._mine_all(s) if r.incident_id == incident_id], key=lambda r: r.created_at)

    def list_for_line(self, s, line_id, *, status=None, cursor=None, limit=None):
        self.db.get(s, "line", line_id)
        items = [r for r in self._mine_all(s) if r.line_id == line_id and (status is None or r.status == status)]
        return store.Page(items=sorted(items, key=lambda r: r.created_at), next_cursor=None)

    def update_content(self, s, rid, *, disciplines, rca, title=None):
        r = self._mine(s, rid)
        if r.status != "draft":
            raise store.StoreInvalidTransition(f"a report {r.status} cannot be edited; reopen it as a draft")
        return self._put(s, replace(r, disciplines=disciplines, rca=rca, title=(title or r.title).strip(),
                                    updated_at=datetime.now(timezone.utc)))

    def update_draft_meta(self, s, rid, draft_meta):
        return self._put(s, replace(self._mine(s, rid), draft_meta=draft_meta))

    def set_recurrence(self, s, rid, recurrence):
        return self._put(s, replace(self._mine(s, rid), recurrence=recurrence))

    def set_status(self, s, rid, to, *, reason=None, knowledge=None):
        if to not in real.STATUSES:
            raise store.StoreInvalidInput("bad status")
        r = self._mine(s, rid)
        if to not in real.TRANSITIONS[r.status]:
            raise store.StoreInvalidTransition(f"cannot move a report {r.status} to {to}")
        now = datetime.now(timezone.utc)
        if to == "approved":
            k = knowledge or {}
            new = replace(r, status=to, approved_by=UUID(s.user_id), approved_at=now, root_cause=k.get("root_cause"),
                          root_cause_category=k.get("root_cause_category"),
                          permanent_fixes=list(k.get("permanent_fixes") or []))
        elif r.status == "approved":
            new = replace(r, status="draft", version=r.version + 1, approved_by=None, approved_at=None)
        else:
            new = replace(r, status=to)
        self._put(s, new)
        self._log(s, new, r.status, to, reason, new.version)
        return new

    def history(self, s, rid):
        self._mine(s, rid)
        return list(self.revs.get(UUID(str(rid)), []))

    def approved_version(self, s, rid, version):
        for h in self.history(s, rid):
            if h.to_status == "approved" and h.version == version:
                return h
        raise store.StoreNotFound(f"problem report {rid} has no approved version {version}")

    def confirmed_knowledge(self, s, *, machine_id=None, fault_code=None, limit=10):
        code = (fault_code or "").strip().casefold() or None
        out = []
        for r in self._mine_all(s):
            if r.status != "approved" or not r.root_cause:
                continue
            same_code = code is not None and (r.fault_code or "").casefold() == code
            if machine_id is not None and r.machine_id == machine_id:
                rank, match = (0, "machine_and_fault_code") if same_code else (2, "machine")
            elif machine_id is None and same_code:
                rank, match = 3, "fault_code"
            else:
                continue
            out.append((rank, -r.approved_at.timestamp(), real.ConfirmedCause(
                report_id=r.id, incident_id=r.incident_id, kind=r.kind, title=r.title, machine_id=r.machine_id,
                machine_name=r.machine_name, fault_code=r.fault_code, root_cause=r.root_cause,
                root_cause_category=r.root_cause_category, permanent_fixes=list(r.permanent_fixes), version=r.version,
                approved_at=r.approved_at, match=match)))
        return [x[2] for x in sorted(out, key=lambda x: (x[0], x[1]))][:limit]

    def occurrences(self, s, machine_id, *, since):
        return [real.Occurrence(report_id=r.id, incident_id=r.incident_id, machine_id=r.machine_id,
                                fault_code=r.fault_code, root_cause_category=r.root_cause_category,
                                started_at=r.started_at, title=r.title)
                for r in self._mine_all(s) if r.machine_id == machine_id and r.started_at and r.started_at >= since]
