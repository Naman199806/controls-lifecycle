"""In-memory stand-in for store.pm_plans (same shapes, transitions and errors). Shared by route and e2e tests.
The real repository is covered against Postgres in packages/store/tests/test_pm_plans_db.py.

Failure data (incidents, work orders, drift) is seeded with add_failure / add_preventive / add_mode / add_cause.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID, uuid4

import store
from store import pm_plans as real
from store.errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound


def _now():
    return datetime.now(timezone.utc)


def _codes(v):
    out = []
    for c in v or ():
        c = (c or "").strip().upper()
        if c and c not in out:
            out.append(c)
    return out


class FakePmPlans:
    TaskIn = real.TaskIn
    RecommendationIn = real.RecommendationIn
    PfmeaIn = real.PfmeaIn
    Scores = real.Scores

    def __init__(self, db):
        self.db = db
        self.tasks: dict[UUID, tuple[str, real.PmTask]] = {}
        self.recs: dict[UUID, tuple[str, real.PmRecommendation]] = {}
        self.items: dict[UUID, tuple[str, real.PfmeaItem]] = {}
        self.fails: list[tuple[str, UUID, real.Failure]] = []
        self.pms: list[tuple[str, UUID, real.PreventiveWorkOrder]] = []
        self.drift: dict[UUID, int] = {}
        self.modes: list[tuple[str, UUID, real.FailureMode]] = []
        self.causes: list[tuple[str, UUID, real.ApprovedCause]] = []

    # ---- seeding --------------------------------------------------------------------------
    def add_failure(self, s, machine_id, at, *, code=None, repair=30.0, source="incident", label="Failure"):
        self.fails.append((s.tenant_id, machine_id, real.Failure(source, uuid4(), at, repair, code, label, 2)))

    def add_preventive(self, s, machine_id, at, description, ext=None):
        self.pms.append((s.tenant_id, machine_id, real.PreventiveWorkOrder(uuid4(), ext, at, at, description)))

    def add_mode(self, s, line_id, mode):
        self.modes.append((s.tenant_id, line_id, mode))

    def add_cause(self, s, line_id, cause):
        self.causes.append((s.tenant_id, line_id, cause))

    # ---- helpers --------------------------------------------------------------------------
    def _get(self, table, s, id_, what):
        got = table.get(UUID(str(id_)))
        if got is None or got[0] != s.tenant_id:
            raise StoreNotFound(f"{what} {id_} not found")
        return got[1]

    def _mine(self, table, s):
        return [v for t, v in table.values() if t == s.tenant_id]

    def _machine(self, s, machine_id):
        return self.db.get(s, "machine", machine_id)

    def _page(self, items, cursor, limit):
        return self.db.page(items, cursor, limit)

    # ---- tasks ----------------------------------------------------------------------------
    def create_task(self, s, p):
        real._check_task(p)
        m = self._machine(s, p.machine_id)
        if p.external_id and any(t.machine_id == p.machine_id and t.source == p.source and
                                 t.external_id == p.external_id for t in self._mine(self.tasks, s)):
            raise StoreInvalidInput("a task with this id already exists for the machine")
        if not (p.title or "").strip():
            raise StoreInvalidInput("title is required")
        now = _now()
        t = real.PmTask(id=uuid4(), machine_id=p.machine_id, machine_name=m.name, line_id=m.line_id,
                        title=" ".join(p.title.split()), kind=p.kind, interval_days=p.interval_days,
                        interval_hours=p.interval_hours, failure_mode=p.failure_mode, fault_codes=_codes(p.fault_codes),
                        source=p.source, external_id=p.external_id, status=p.status, citation=p.citation,
                        last_done_at=p.last_done_at, review_reason=None, reviewed_by=None, reviewed_at=None,
                        created_at=now, updated_at=now)
        self.tasks[t.id] = (s.tenant_id, t)
        return t

    def import_tasks(self, s, items):
        out = real.TaskImport()
        for p in items:
            cur = next((t for t in self._mine(self.tasks, s) if p.external_id and t.machine_id == p.machine_id
                        and t.source == p.source and t.external_id == p.external_id), None)
            if cur is None:
                out.created.append(self.create_task(s, p))
                continue
            real._check_task(p)
            new = replace(cur, title=p.title, kind=p.kind, interval_days=p.interval_days,
                          interval_hours=p.interval_hours, failure_mode=p.failure_mode or cur.failure_mode,
                          fault_codes=_codes(p.fault_codes) or cur.fault_codes,
                          last_done_at=p.last_done_at or cur.last_done_at, updated_at=_now())
            self.tasks[cur.id] = (s.tenant_id, new)
            out.updated.append(new)
        return out

    def get_task(self, s, task_id):
        return self._get(self.tasks, s, task_id, "PM task")

    def list_tasks(self, s, *, line_id=None, machine_id=None, status=None, cursor=None, limit=None):
        if line_id is not None:
            self.db.get(s, "line", line_id)
        if machine_id is not None:
            self._machine(s, machine_id)
        sts = None if status is None else ([status] if isinstance(status, str) else list(status))
        got = [t for t in self._mine(self.tasks, s)
               if (line_id is None or str(t.line_id) == str(line_id))
               and (machine_id is None or str(t.machine_id) == str(machine_id))
               and (sts is None or t.status in sts)]
        return self._page(sorted(got, key=lambda t: t.created_at), cursor, limit)

    def update_task(self, s, task_id, **fields):
        cur = self.get_task(s, task_id)
        if "fault_codes" in fields and fields["fault_codes"] is not None:
            fields["fault_codes"] = _codes(fields["fault_codes"])
        new = replace(cur, **{k: v for k, v in fields.items() if v is not None}, updated_at=_now())
        self.tasks[cur.id] = (s.tenant_id, new)
        return new

    def review_task(self, s, task_id, *, accept, reason=None):
        cur = self.get_task(s, task_id)
        if cur.status != "suggested":
            raise StoreInvalidTransition(f"only suggested tasks are reviewed; this one is {cur.status}")
        if not accept and not (reason or "").strip():
            raise StoreInvalidInput("say why the suggestion is rejected")
        new = replace(cur, status="active" if accept else "rejected", review_reason=reason,
                      reviewed_by=UUID(s.user_id), reviewed_at=_now())
        self.tasks[cur.id] = (s.tenant_id, new)
        return new

    def retire_task(self, s, task_id, *, reason):
        cur = self.get_task(s, task_id)
        if cur.status != "active":
            raise StoreInvalidTransition("only active tasks are retired")
        new = replace(cur, status="retired", review_reason=reason, reviewed_at=_now())
        self.tasks[cur.id] = (s.tenant_id, new)
        return new

    # ---- failure data ---------------------------------------------------------------------
    def failures(self, s, machine_id, *, since, until):
        self._machine(s, machine_id)
        return sorted((f for t, m, f in self.fails if t == s.tenant_id and str(m) == str(machine_id)
                       and since <= f.at <= until), key=lambda f: f.at)

    def preventive_work_orders(self, s, machine_id, *, since=None, until=None):
        self._machine(s, machine_id)
        return sorted((w for t, m, w in self.pms if t == s.tenant_id and str(m) == str(machine_id)
                       and (since is None or w.opened_at >= since) and (until is None or w.opened_at <= until)),
                      key=lambda w: w.opened_at)

    def drift_events(self, s, machine_id, *, since, until):
        return self.drift.get(UUID(str(machine_id)), 0)

    def line_machines(self, s, line_id):
        self.db.get(s, "line", line_id)
        return sorted((real.LineMachine(m.id, m.name) for m in self.db.visible(s, "machine", line_id=line_id)),
                      key=lambda m: m.name)

    # ---- recommendations ------------------------------------------------------------------
    def save_analysis(self, s, machine_id, recs):
        m = self._machine(s, machine_id)
        for p in recs:
            if p.action == "add" and p.pm_task_id is not None:
                raise StoreInvalidInput("an 'add' recommendation has no task yet")
        for rid, (t, r) in list(self.recs.items()):
            if t == s.tenant_id and r.machine_id == machine_id and r.status == "proposed":
                self.recs[rid] = (t, replace(r, status="superseded"))
        out = []
        for p in recs:
            ext = self.get_task(s, p.pm_task_id).external_id if p.pm_task_id else None
            r = real.PmRecommendation(
                id=uuid4(), machine_id=machine_id, machine_name=m.name, line_id=m.line_id, pm_task_id=p.pm_task_id,
                task_external_id=ext, title=p.title, fault_code=p.fault_code, action=p.action,
                current_interval_days=p.current_interval_days, proposed_interval_days=p.proposed_interval_days,
                data_status=p.data_status, rule_id=p.rule_id, policy_version=p.policy_version, detail=p.detail,
                window_start=p.window_start, window_end=p.window_end, status="proposed", decision_reason=None,
                decided_by=None, decided_at=None, exported_at=None, created_at=_now())
            self.recs[r.id] = (s.tenant_id, r)
            out.append(r)
        return out

    def get_recommendation(self, s, rec_id):
        return self._get(self.recs, s, rec_id, "PM recommendation")

    def list_recommendations(self, s, *, line_id=None, machine_id=None, status=None, cursor=None, limit=None):
        if line_id is not None:
            self.db.get(s, "line", line_id)
        sts = None if status is None else ([status] if isinstance(status, str) else list(status))
        got = [r for r in self._mine(self.recs, s)
               if (line_id is None or str(r.line_id) == str(line_id))
               and (machine_id is None or str(r.machine_id) == str(machine_id))
               and (sts is None or r.status in sts)]
        return self._page(sorted(got, key=lambda r: r.created_at), cursor, limit)

    def decide(self, s, rec_id, *, accept, reason=None):
        cur = self.get_recommendation(s, rec_id)
        if cur.status != "proposed":
            raise StoreInvalidTransition(f"this recommendation is {cur.status}; only proposed ones are decided")
        if not accept and not (reason or "").strip():
            raise StoreInvalidInput("say why the recommendation is rejected")
        new = replace(cur, status="accepted" if accept else "rejected", decision_reason=reason,
                      decided_by=UUID(s.user_id), decided_at=_now())
        self.recs[cur.id] = (s.tenant_id, new)
        return new

    def export_accepted(self, s, line_id, *, include_exported=False, mark=True):
        self.db.get(s, "line", line_id)
        got = sorted((r for r in self._mine(self.recs, s) if str(r.line_id) == str(line_id) and r.status == "accepted"
                      and (include_exported or r.exported_at is None)), key=lambda r: r.created_at)
        if mark:
            for r in got:
                if r.exported_at is None:
                    self.recs[r.id] = (s.tenant_id, replace(r, exported_at=_now()))
        return got

    # ---- PFMEA ----------------------------------------------------------------------------
    def failure_modes(self, s, line_id, *, since, until):
        return [m for t, ln, m in self.modes if t == s.tenant_id and str(ln) == str(line_id)]

    def approved_causes(self, s, line_id):
        return [c for t, ln, c in self.causes if t == s.tenant_id and str(ln) == str(line_id)]

    def create_item(self, s, p):
        real._check_scores(p.scores)
        self.db.get(s, "line", p.line_id)
        name = self._machine(s, p.machine_id).name if p.machine_id else None
        if p.origin == "data" and p.fault_code and any(
                i.origin == "data" and i.status != "approved" and str(i.line_id) == str(p.line_id)
                and i.machine_id == p.machine_id and (i.fault_code or "").lower() == p.fault_code.lower()
                for i in self._mine(self.items, s)):
            raise StoreInvalidInput("this failure mode already has an open PFMEA row")
        now = _now()
        sc = p.scores
        it = real.PfmeaItem(
            id=uuid4(), line_id=p.line_id, machine_id=p.machine_id, machine_name=name, fault_code=p.fault_code,
            content=p.content, basis=p.basis, severity=sc.severity, occurrence=sc.occurrence, detection=sc.detection,
            rpn=sc.rpn, action_priority=sc.action_priority, incident_id=p.incident_id,
            problem_report_id=p.problem_report_id,
            report_incident_id=next((c.incident_id for t, _, c in self.causes if c.report_id == p.problem_report_id),
                                    None) if p.problem_report_id else None,
            incident_ids=[str(x) for x in p.incident_ids], origin=p.origin,
            status="proposed" if p.origin == "data" else "draft", version=1, approved_by=None, approved_at=None,
            created_at=now, updated_at=now)
        self.items[it.id] = (s.tenant_id, it)
        return it

    def get_item(self, s, item_id):
        return self._get(self.items, s, item_id, "PFMEA row")

    def find_data_item(self, s, line_id, machine_id, fault_code):
        got = [i for i in self._mine(self.items, s) if i.origin == "data" and str(i.line_id) == str(line_id)
               and i.machine_id == machine_id and (i.fault_code or "").lower() == (fault_code or "").lower()]
        return got[-1] if got else None

    def list_items(self, s, line_id, *, status=None, cursor=None, limit=None):
        self.db.get(s, "line", line_id)
        got = [i for i in self._mine(self.items, s) if str(i.line_id) == str(line_id)
               and (status is None or i.status == status)]
        return self._page(sorted(got, key=lambda i: i.created_at), cursor, limit)

    def update_item(self, s, item_id, *, content, scores):
        real._check_scores(scores)
        cur = self.get_item(s, item_id)
        new = replace(cur, content=content, severity=scores.severity, occurrence=scores.occurrence,
                      detection=scores.detection, rpn=scores.rpn, action_priority=scores.action_priority,
                      status="draft", version=cur.version + 1 if cur.status == "approved" else cur.version,
                      approved_by=None, approved_at=None, updated_at=_now())
        self.items[cur.id] = (s.tenant_id, new)
        return new

    def set_item_status(self, s, item_id, to_status):
        cur = self.get_item(s, item_id)
        if to_status not in real.PFMEA_TRANSITIONS[cur.status]:
            raise StoreInvalidTransition(f"cannot move a PFMEA row {cur.status} to {to_status}")
        if to_status == "approved":
            new = replace(cur, status="approved", approved_by=UUID(s.user_id), approved_at=_now())
        elif cur.status == "approved":
            new = replace(cur, status="draft", version=cur.version + 1, approved_by=None, approved_at=None)
        else:
            new = replace(cur, status="draft")
        self.items[cur.id] = (s.tenant_id, new)
        return new

    def refresh_basis(self, s, item_id, basis, *, incident_ids=(), incident_id=None):
        cur = self.get_item(s, item_id)
        new = replace(cur, basis=basis, incident_ids=[str(x) for x in incident_ids] or cur.incident_ids,
                      incident_id=incident_id or cur.incident_id)
        self.items[cur.id] = (s.tenant_id, new)
        return new

    def discard_item(self, s, item_id):
        cur = self.get_item(s, item_id)
        if cur.status != "proposed":
            raise StoreInvalidTransition("only proposed rows are discarded")
        del self.items[cur.id]
