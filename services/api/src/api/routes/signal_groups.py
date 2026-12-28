"""Approve a line's signals in groups (brief 365). A person approves; nothing here approves by itself.

    GET  /lines/{line_id}/signal-groups          what is left to approve, what was approved in groups
    POST /lines/{line_id}/signal-groups/read     ask the collector to read the waiting tags, to show their values
    POST /lines/{line_id}/signal-groups/approve  one group, or one signal
    POST /lines/{line_id}/signal-groups/undo     what one approval added, or one machine of it

`rules.signal_groups` (fixed rules, no model) decides what may share an approval, and it is worked out again here
when someone approves: the screen's word for it is not taken. Each signal approved or taken back is one audit row
with the person. Read-only toward the plant: these calls only change which tags the collector reads.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["connections"])

READ_FOR = timedelta(minutes=30)
MAX_IN_ONE = 1_000
_PARAMS = {"run_state": ("running", "stopped", "faulted", "idle"), "fault_code": ("reasons", "planned_codes"),
           "good_count": ("ideal_cycle_seconds",)}


def _now() -> datetime:   # patched in tests
    return datetime.now(timezone.utc)


class SignalWhyOut(BaseModel):
    code: str
    data: dict[str, Any] = Field(default_factory=dict)


class SignalItemOut(BaseModel):
    connection_id: UUID
    connection: str
    address: str
    name: str
    tag: str
    role: str
    machine_id: Optional[UUID] = None
    machine_name: Optional[str] = None
    value: Optional[str] = None
    read_at: Optional[datetime] = None
    why: list[SignalWhyOut] = Field(default_factory=list)


class SignalHeldOut(BaseModel):
    machine_id: UUID
    machine_name: str
    code: str                                    # still | counting | no_value | not_read


class SignalGroupOut(BaseModel):
    key: str
    role: str
    tag: str
    kind: Optional[str] = None
    items: list[SignalItemOut]
    held: list[SignalHeldOut]
    ideal_cycle_seconds: Optional[float] = None
    states: Optional[dict[str, list[str]]] = None   # run state only: which values will mean what


class NameQuestionOut(BaseModel):
    name: str
    closest_machine_id: Optional[UUID] = None
    items: list[SignalItemOut]


class ApprovedSignalsOut(BaseModel):
    approval_id: UUID
    role: str
    tag: str
    items: list[SignalItemOut]


class GroupConnectionOut(BaseModel):
    id: UUID
    label: str
    status: str
    mapped: int


class GroupMachineOut(BaseModel):
    id: UUID
    name: str


class SignalPlanOut(BaseModel):
    line_id: UUID
    line_name: str
    connections: list[GroupConnectionOut]
    machines: list[GroupMachineOut]
    names: list[NameQuestionOut]
    singles: list[SignalItemOut]
    groups: list[SignalGroupOut]
    approved: list[ApprovedSignalsOut]
    by_hand: int                                 # signals approved one at a time in the signal table


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SignalApproveItemIn(_In):
    connection_id: UUID
    address: str = Field(min_length=1, max_length=500)
    machine_id: UUID
    ideal_cycle_seconds: Optional[float] = Field(default=None, gt=0, le=86_400)


class SignalApproveIn(_In):
    group_key: Optional[str] = Field(default=None, max_length=700)       # none: one signal, looked at by itself
    items: list[SignalApproveItemIn] = Field(min_length=1, max_length=MAX_IN_ONE)


class SignalUndoIn(_In):
    approval_id: UUID
    machine_id: Optional[UUID] = None


class SignalApprovalOut(BaseModel):
    approval_id: UUID
    signals: int


class SignalReadingOut(BaseModel):
    until: datetime


class _Line:
    """Everything the rules need about one line, and the plan they make of it."""

    def __init__(self, s: Any, line_id: UUID) -> None:
        import store
        from rules import signal_groups as sg
        from store import connections as st, known_names

        line = store.lines.get(s, line_id)
        self.name = line.name
        self.conns: list[Any] = []
        cursor = None
        for _ in range(10):
            page = st.list_connections(s, line_id=line_id, cursor=cursor, limit=200)
            self.conns += page.items
            cursor = page.next_cursor
            if not cursor:
                break
        machines: list[Any] = []
        cursor = None
        for _ in range(50):
            page = store.machines.list(s, line_id=line_id, cursor=cursor, limit=200)
            machines += page.items
            cursor = page.next_cursor
            if not cursor:
                break
        self.machines = {str(m.id): m.name for m in machines}
        said = known_names.aliases(s)
        tags, approved, values = [], [], {}
        self.rows: list[tuple[Any, Any]] = []
        for c in self.conns:
            cid = str(c.id)
            tags += [sg.Tag(cid, b["address"], b.get("name") or b["address"]) for b in c.browse]
            mine = st.get_map(s, c.id)
            self.rows += [(c, r) for r in mine]
            approved += [sg.Approved(cid, r.address, str(r.machine_id), r.role, r.params or {},
                                     str(r.approval_id) if r.approval_id else None) for r in mine]
            wanted = [t.address for t, _role in sg.candidates([t for t in tags if t.connection_id == cid])]
            wanted += [r.address for r in mine]
            for address, v in st.latest_values(s, c.id, list(dict.fromkeys(wanted))).items():
                values[(cid, address)] = sg.Value(v.value, v.read_at, v.changed_at, v.watched_since)
        self.tags = {(t.connection_id, t.address): t for t in tags}
        self.values = values
        self.approved = approved
        self.down = {str(c.id) for c in self.conns if c.health.get("collector") == "down"}
        self.plan = sg.build(tags, [sg.Machine(k, v) for k, v in self.machines.items()], approved, values,
                             now=_now(), known=lambda name: said.machine(name, str(line_id)))

    def label(self, connection_id: str) -> str:
        return next(c.endpoint_label for c in self.conns if str(c.id) == connection_id)

    def item(self, i: Any) -> SignalItemOut:
        return SignalItemOut(
            connection_id=UUID(i.connection_id), connection=self.label(i.connection_id), address=i.address, name=i.name,
            tag=i.tag, role=i.role, machine_id=UUID(i.machine_id) if i.machine_id else None,
            machine_name=self.machines.get(i.machine_id or ""), value=i.value.value if i.value else None,
            read_at=i.value.read_at if i.value else None, why=[SignalWhyOut(code=w.code, data=dict(w.data)) for w in i.why])


def _states(group: Any) -> Optional[dict[str, list[str]]]:
    """The codes of the state rule an approval will save, in the kind the tags send (numbers or words)."""
    from rules import signal_groups as sg

    if group.role != "run_state":
        return None
    rule = sg.state_rule(group.choices)
    words = any(i.value and i.value.value and not i.value.value.replace(".", "", 1).isdigit() for i in group.items)
    return {k: [str(v) for v in getattr(rule, k) if str(v).isdigit() != words] for k in
            ("running", "stopped", "faulted", "idle")}


def _approved_out(line: _Line) -> list[ApprovedSignalsOut]:
    from rules import signal_groups as sg

    out: dict[UUID, list[SignalItemOut]] = {}
    for c, r in line.rows:
        if r.approval_id is None:
            continue
        cid = str(c.id)
        tag = line.tags.get((cid, r.address))
        name = tag.name if tag else r.address
        v = line.values.get((cid, r.address))
        wrong = line.plan.disagreements.get(str(r.machine_id)) if r.role in ("run_state", "good_count") else None
        out.setdefault(r.approval_id, []).append(line.item(sg.Item(
            cid, r.address, name, sg.split_name(name)[1], r.role, str(r.machine_id), v, (wrong,) if wrong else ())))
    for items in out.values():
        items.sort(key=lambda i: (i.machine_name or "", i.address))
    return [ApprovedSignalsOut(approval_id=k, role=v[0].role, tag=v[0].tag, items=v)
            for k, v in sorted(out.items(), key=lambda kv: (kv[1][0].role, kv[1][0].tag, str(kv[0])))]


@router.get("/lines/{line_id}/signal-groups", response_model=SignalPlanOut)
def signal_groups(line_id: UUID, principal=Depends(require("plant:read"))) -> SignalPlanOut:
    from rules import signal_groups as sg

    with tenant_db(principal) as s:
        line = _Line(s, line_id)
    plan = line.plan
    groups = []
    for g in plan.groups:
        held = sg.held_back(g, plan, {i.machine_id for i in g.items}, line.down)   # type: ignore[misc]
        groups.append(SignalGroupOut(
            key=g.key, role=g.role, tag=g.tag, kind=g.kind, items=[line.item(i) for i in g.items],
            held=[SignalHeldOut(machine_id=UUID(m), machine_name=line.machines[m], code=code) for m, code in held],
            ideal_cycle_seconds=g.choices.get("ideal_cycle_seconds"), states=_states(g)))
    return SignalPlanOut(
        line_id=line_id, line_name=line.name,
        connections=[GroupConnectionOut(id=c.id, label=c.endpoint_label, status=c.status, mapped=c.mapped)
                     for c in line.conns],
        machines=[GroupMachineOut(id=UUID(k), name=v) for k, v in sorted(line.machines.items(), key=lambda x: x[1])],
        names=[NameQuestionOut(name=q.name, closest_machine_id=UUID(q.closest) if q.closest else None,
                               items=[line.item(i) for i in q.items]) for q in plan.names],
        singles=[line.item(i) for i in plan.singles], groups=groups, approved=_approved_out(line),
        by_hand=sum(1 for _c, r in line.rows if r.approval_id is None))


@router.post("/lines/{line_id}/signal-groups/read", response_model=SignalReadingOut)
def read_waiting(line_id: UUID, principal=Depends(require("plant:write"))) -> SignalReadingOut:
    import store
    from store import connections as st

    until = _now() + READ_FOR
    with tenant_db(principal) as s:
        store.lines.get(s, line_id)
        for c in st.list_connections(s, line_id=line_id, limit=200).items:
            if c.browse:
                st.read_candidates(s, c.id, until)
    return SignalReadingOut(until=until)


def _refused(message: str, **details: Any):
    from store.errors import StoreInvalidInput
    return StoreInvalidInput(message, details=details)


def _audit(s: Any, request: Request, action: str, connection_id: UUID, approval_id: UUID, row: Any) -> None:
    from store import audit

    audit.record(s, action, machine_id=row.machine_id, target_table="signal_map", target_id=str(row.id),
                 request_id=getattr(request.state, "request_id", None),
                 detail={"connection_id": str(connection_id), "address": row.address, "role": row.role,
                         "approval_id": str(approval_id)})


@router.post("/lines/{line_id}/signal-groups/approve", response_model=SignalApprovalOut)
def approve(line_id: UUID, body: SignalApproveIn, request: Request,
            principal=Depends(require("plant:write"))) -> SignalApprovalOut:
    from rules import signal_groups as sg
    from store import connections as st

    approval = uuid4()
    with tenant_db(principal) as s:
        line = _Line(s, line_id)
        plan = line.plan
        if body.group_key is None:
            if len(body.items) != 1:
                raise _refused("approve one signal at a time, or one group", field="items")
            open_items = [(i, {}) for i in plan.singles] + [(i, g.choices) for g in plan.groups for i in g.items]
        else:
            group = next((g for g in plan.groups if g.key == body.group_key), None)
            if group is None:
                raise _refused("that group is no longer there: look at the list again", field="group_key")
            open_items = [(i, group.choices) for i in group.items]
            held = sg.held_back(group, plan, {str(i.machine_id) for i in body.items}, line.down)
            if held:
                raise _refused("this group cannot be approved together: " + ", ".join(
                    f"{line.machines[m]} ({code})" for m, code in held), field="items",
                    machines=[line.machines[m] for m, _code in held])
        found = {(i.connection_id, i.address): (i, choices) for i, choices in open_items}
        rows: dict[UUID, list[Any]] = {}
        for want in body.items:
            got = found.get((str(want.connection_id), want.address))
            if got is None or (got[0].machine_id and got[0].machine_id != str(want.machine_id)):
                raise _refused("that signal is no longer waiting like this: look at the list again",
                               field="items", address=want.address)
            item, choices = got
            if not choices and item.machine_id:
                choices = next((g.choices for g in plan.groups if (g.role, g.tag) == (item.role, item.tag)), {})
            params = {k: choices[k] for k in _PARAMS.get(item.role, ()) if k in choices}
            if item.role == "good_count" and want.ideal_cycle_seconds:
                params["ideal_cycle_seconds"] = want.ideal_cycle_seconds
            rows.setdefault(want.connection_id, []).append(
                st.MapIn(want.address, want.machine_id, item.role, params))
        count = 0
        for cid, items in rows.items():
            for row in st.approve_signals(s, cid, approval, items):
                _audit(s, request, "signal.approved", cid, approval, row)
                count += 1
    return SignalApprovalOut(approval_id=approval, signals=count)


@router.post("/lines/{line_id}/signal-groups/undo", response_model=SignalApprovalOut)
def undo(line_id: UUID, body: SignalUndoIn, request: Request, principal=Depends(require("plant:write"))) -> SignalApprovalOut:
    import store
    from store import connections as st
    from store.errors import StoreNotFound

    count = 0
    with tenant_db(principal) as s:
        store.lines.get(s, line_id)
        for c in st.list_connections(s, line_id=line_id, limit=200).items:
            for row in st.remove_approved(s, c.id, body.approval_id, body.machine_id):
                _audit(s, request, "signal.approval_undone", c.id, body.approval_id, row)
                count += 1
        if not count:
            raise StoreNotFound("that approval is no longer there")
    return SignalApprovalOut(approval_id=body.approval_id, signals=count)
