"""In-memory stand-in for store.proposals (same transitions and errors). Shared by route and e2e tests.
The real repository is covered against Postgres in packages/store/tests/test_proposals_db.py."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from uuid import UUID, uuid4

import store
from store import proposals as real


@dataclass(frozen=True)
class FakeChange:
    from_status: str | None
    to_status: str
    reason: str | None
    changed_by: UUID | None
    changed_at: datetime


class FakeProposals:
    ProposalIn = real.ProposalIn

    def __init__(self, db):
        self.db = db
        self.rows: dict[UUID, tuple[str, real.Proposal]] = {}
        self.changes: dict[UUID, list[FakeChange]] = {}
        self.work_orders: list[dict] = []

    def _mine(self, s, pid) -> real.Proposal:
        got = self.rows.get(pid)
        if got is None or got[0] != s.tenant_id:
            raise store.StoreNotFound(f"improvement proposal {pid} not found")
        return got[1]

    def _put(self, s, p):
        self.rows[p.id] = (s.tenant_id, p)
        return p

    def _log(self, s, pid, f, t, reason):
        self.changes.setdefault(pid, []).append(
            FakeChange(f, t, reason, UUID(s.user_id), datetime.now(timezone.utc)))

    def create(self, s, p):
        real._validate(p)
        self.db.get(s, "line", p.line_id)
        name = None
        if p.machine_id is not None:
            m = self.db.get(s, "machine", p.machine_id)
            if m.line_id != p.line_id:
                raise store.errors.StoreInvalidInput("the machine is not on this line")
            name = m.name
        now = datetime.now(timezone.utc)
        row = real.Proposal(
            id=uuid4(), line_id=p.line_id, machine_id=p.machine_id, machine_name=name, loss_key=p.loss_key,
            loss_label=p.loss_label, loss_minutes=p.loss_minutes, loss_events=p.loss_events,
            loss_window_days=p.loss_window_days, horizon=p.horizon, category=p.category, title=p.title, what=p.what,
            why=p.why, risks=list(p.risks), sources=list(p.sources), status="draft", origin=p.origin, model=p.model,
            inputs=p.inputs, result=p.result, calculator_version=p.calculator_version, work_order_id=None,
            work_order_external_id=None, created_by=UUID(s.user_id), created_at=now, updated_at=now)
        self._log(s, row.id, None, "draft", None)
        return self._put(s, row)

    def create_many(self, s, items):
        return [self.create(s, p) for p in items]

    def get(self, s, pid):
        return self._mine(s, pid)

    def list_for_line(self, s, line_id, *, status=None, cursor=None, limit=None):
        self.db.get(s, "line", line_id)
        items = [p for t, p in self.rows.values() if t == s.tenant_id and p.line_id == line_id
                 and (status is None or p.status == status)]
        return store.Page(items=sorted(items, key=lambda p: p.created_at), next_cursor=None)

    def history(self, s, pid):
        self._mine(s, pid)
        return list(self.changes.get(pid, []))

    def update_inputs(self, s, pid, *, inputs, result, calculator_version):
        p = self._mine(s, pid)
        if p.status not in real.EDITABLE:
            raise store.StoreInvalidTransition(f"a {p.status} proposal's inputs cannot change")
        return self._put(s, replace(p, inputs=inputs, result=result, calculator_version=calculator_version,
                                    updated_at=datetime.now(timezone.utc)))

    def set_status(self, s, pid, to, *, reason=None):
        p = self._mine(s, pid)
        if to not in real.TRANSITIONS[p.status]:
            raise store.StoreInvalidTransition(f"cannot move a {p.status} proposal to {to}")
        self._log(s, pid, p.status, to, reason)
        return self._put(s, replace(p, status=to))

    def create_work_order(self, s, pid):
        p = self._mine(s, pid)
        if p.work_order_id is not None:
            return p
        if p.status != "accepted":
            raise store.StoreInvalidTransition("only an accepted proposal can become a work order")
        wo = {"id": uuid4(), "tenant": s.tenant_id, "machine_id": p.machine_id, "external_id": f"PROP-{pid.hex[-10:]}",
              "description": f"{p.title}. {p.what}", "source_format": "proposal"}
        self.work_orders.append(wo)
        return self._put(s, replace(p, work_order_id=wo["id"], work_order_external_id=wo["external_id"]))

    def top_open(self, s, *, limit=1):
        def key(p):
            net = (p.result.get("net_3yr") or {}).get("low")
            return (net is None, -(net or 0))
        items = [p for t, p in self.rows.values() if t == s.tenant_id and p.status in ("draft", "accepted")]
        return sorted(items, key=key)[:limit]
