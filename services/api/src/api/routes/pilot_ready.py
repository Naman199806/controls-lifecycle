"""A pilot plant connected in a week (brief 243): the pilot-ready checklist, the pilot dashboard, the read-only proof
for the plant's IT, and the starter import templates.

GET    /pilot-ready/templates                   the starter import templates (MaintainX, Fiix, UpKeep, Limble, SAP PM,
                                                MES CSV and Excel, SQL view): each one's column -> field mapping
GET    /lines/{id}/pilot-ready                  the six-line checklist for one line: pass or fail, the number, the fix
POST   /lines/{id}/pilot-ready/baseline-lock    lock the before-pilot baseline (the counts at this moment, kept)
DELETE /lines/{id}/pilot-ready/baseline-lock    unlock it (a person's decision)
GET    /pilot-ready/dashboard                   lines with their checklist status, days since the first data and the
                                                first verified win (cursor paged)
GET    /pilot-ready/read-only-proof             every connection, its direction (read) and what it reads
GET    /pilot-ready/read-only-proof/text        the same as plain text to send to the plant's IT

Every line of the checklist is a fixed rule in ``rules.pilot_ready`` over counts of the plant's own records. No AI.
Read-only toward the plant: nothing here writes to a PLC, MES or CMMS; the only write is our own baseline lock.
The reads are plain SQL here because this brief owns no store module (see the PR's integration notes).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Optional, Protocol
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from rules import pilot_ready as rules

from .. import downtime as downtime_api
from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["pilot-ready"])
READ = Depends(require("plant:read"))
WRITE = Depends(require("plant:write"))
TRUST_HOURS = 24
STOP_DAYS_COUNTED = 365      # stops of the last year, from whichever record rules.downtime picks
MAX_SIGNALS_SHOWN = 25
DEFAULT_PAGE = 25
READ_ONLY_STATEMENT = (
    "Racklore reads from the plant and never writes to it. Every connection below is read-only: values are read from "
    "the source, nothing is sent back, no setpoint, recipe, work order or other record is changed in a PLC, MES or CMMS.")


# ---- shapes -----------------------------------------------------------------------------------------------------

class ImportTemplateOut(BaseModel):
    key: str
    name: str
    group: Literal["cmms", "mes"]
    target: Literal["stops", "work_orders"]
    source_name: str
    file_type: str
    sample: str
    headers: list[str]
    mapping: dict[str, str]
    how_to_export: str


class ImportTemplatesOut(BaseModel):
    templates: list[ImportTemplateOut]


class PilotReadyItemOut(BaseModel):
    key: str
    title: str
    passed: bool
    number: str
    rule: str
    fix: Optional[str]
    fix_to: str


class PilotReadyOut(BaseModel):
    line_id: str
    line: str
    items: list[PilotReadyItemOut]
    passed: int
    total: int
    ready: bool
    status: Literal["ready", "in_progress", "no_data"]
    first_data: Optional[date]
    days_since_first_data: Optional[int]
    rule_version: str
    source: str
    downtime: Optional[downtime_api.DowntimeOut] = Field(
        default=None, description="Downtime of the stops counted here (the last year), and their source")


class PilotDashboardLine(BaseModel):
    line_id: str
    line: str
    plant: str
    status: Literal["ready", "in_progress", "no_data"]
    passed: int
    total: int
    failing: list[str]
    first_data: Optional[date]
    days_since_first_data: Optional[int]
    first_win: Optional[str]
    first_win_at: Optional[datetime]


class PilotDashboardOut(BaseModel):
    lines: list[PilotDashboardLine]
    ready: int
    next_cursor: Optional[str]


class ReadOnlyProofRead(BaseModel):
    address: str
    role: str
    machine: Optional[str]


class ReadOnlyProofConnection(BaseModel):
    connection_id: str
    plant: str
    line: str
    kind: str
    endpoint: str
    status: str
    direction: Literal["read"] = "read"
    signals_read: int
    reads: list[ReadOnlyProofRead]
    reads_truncated: bool


class ReadOnlyProofOut(BaseModel):
    statement: str
    connections: list[ReadOnlyProofConnection]
    generated_at: datetime


# ---- facts ------------------------------------------------------------------------------------------------------

class PilotReadyFacts(BaseModel):
    line: str
    plant: str
    stop_count: int
    first_stop: Optional[date]
    last_stop: Optional[date]
    stops_with_reason: int
    owners: list[str]
    kpis_trusted: int
    kpis_total: int
    shift_count: int
    baseline_locked_on: Optional[date]
    first_data: Optional[date]
    first_win: Optional[str]
    first_win_at: Optional[datetime]
    downtime: Optional[downtime_api.DowntimeOut] = None


class Source(Protocol):
    def facts(self, s: Any, tenant_id: UUID, line_id: UUID, now: datetime) -> Optional[PilotReadyFacts]: ...
    def lines(self, s: Any, tenant_id: UUID, after: Optional[UUID], limit: int) -> list[UUID]: ...
    def lock_baseline(self, s: Any, tenant_id: UUID, line_id: UUID, user_id: Optional[UUID], now: datetime) -> bool: ...
    def unlock_baseline(self, s: Any, tenant_id: UUID, line_id: UUID) -> None: ...
    def proof(self, s: Any, tenant_id: UUID) -> list[ReadOnlyProofConnection]: ...


def _rows(s: Any, sql: str, **params: Any) -> list[Any]:
    from sqlalchemy import text

    return list(s.conn.execute(text(sql), params))


def _one(s: Any, sql: str, **params: Any) -> Any:
    r = _rows(s, sql, **params)
    return r[0] if r else None


def _day(v: Any) -> Optional[date]:
    if v is None:
        return None
    return v.date() if isinstance(v, datetime) else v


class SqlSource:
    def facts(self, s: Any, tenant_id: UUID, line_id: UUID, now: datetime) -> Optional[PilotReadyFacts]:
        t, l = tenant_id, line_id
        line = _one(s, "select l.name, p.name as plant from line l join plant p on p.id = l.plant_id "
                       "where l.id = :l and l.tenant_id = :t", l=l, t=t)
        if line is None:
            return None
        d = downtime_api.of_line(s, l, now - timedelta(days=STOP_DAYS_COUNTED), now)
        owners = [r[0] for r in _rows(
            s, "select distinct coalesce(pe.name, pos.title) from org_ownership o "
               "join org_position pos on pos.id = o.position_id "
               "left join org_person pe on pe.tenant_id = pos.tenant_id and pe.id = pos.person_id "
               "where o.tenant_id = :t and o.kind = 'line' and o.target_id = :ls order by 1 limit 5", t=t, ls=str(l))]
        shifts = _one(s, "select coalesce(max(jsonb_array_length(shifts)), 0) from line_shift_calendar "
                         "where tenant_id = :t and line_id = :l", t=t, l=l)[0]
        lock = _one(s, "select locked_at from pilot_baseline_lock where tenant_id = :t and line_id = :l", t=t, l=l)
        sig = _one(s, "select min(sg.ts) from (select tenant_id, connection_id, ts from connection_signal_all union all "
                      "select tenant_id, connection_id, hour from connection_data_hour) sg join connection c on c.id = sg.connection_id "
                      "and c.tenant_id = sg.tenant_id where sg.tenant_id = :t and c.line_id = :l", t=t, l=l)[0]
        win = _one(s, "select r.summary, r.confirmed_at from pilot_result r join pilot p on p.id = r.pilot_id "
                      "and p.tenant_id = r.tenant_id where r.tenant_id = :t and p.line_id = :l and r.confirmed_at is not null "
                      "order by r.confirmed_at, r.id limit 1", t=t, l=l)
        trusted, total = self._trust(s, l, now)
        first_stop = min((_day(x.started_at) for x in d.records), default=None)
        # a work order with no failure code carries a placeholder text, which is not a reason
        with_reason = sum(1 for x in d.records if (x.reason_code or "").strip()
                          or (x.source == "stop_log" and (x.reason_text or "").strip()))
        firsts = [d for d in (first_stop, _day(sig)) if d is not None]
        return PilotReadyFacts(line=line.name, plant=line.plant, stop_count=d.stops, first_stop=first_stop,
                     last_stop=max((_day(x.started_at) for x in d.records), default=None),
                     stops_with_reason=with_reason, downtime=downtime_api.out(d) if d.stops else None,
                     owners=owners, kpis_trusted=trusted,
                     kpis_total=total, shift_count=int(shifts or 0), baseline_locked_on=_day(lock[0]) if lock else None,
                     first_data=min(firsts) if firsts else None, first_win=win[0] if win else None,
                     first_win_at=win[1] if win else None)

    @staticmethod
    def _trust(s: Any, line_id: UUID, now: datetime) -> tuple[int, int]:
        """KPIs rated trusted by the data-quality check (214), of the line's KPIs. 0 of 0 when nothing is monitored."""
        from rules import data_quality as dq
        from store import data_quality as store_dq

        inputs = store_dq.line_inputs(s, line_id, now - timedelta(hours=TRUST_HOURS), now + timedelta(minutes=10))
        if not inputs.connection_ids:
            return 0, 0
        a = dq.assess_inputs(inputs, start=now - timedelta(hours=TRUST_HOURS), end=now, now=now)
        return sum(1 for t in a.kpis.values() if t.status == "trusted"), len(a.kpis)

    def lines(self, s: Any, tenant_id: UUID, after: Optional[UUID], limit: int) -> list[UUID]:
        return [r[0] for r in _rows(s, "select id from line where tenant_id = :t and (cast(:a as uuid) is null or id > :a) "
                                       "order by id limit :n", t=tenant_id, a=after, n=limit)]

    def lock_baseline(self, s: Any, tenant_id: UUID, line_id: UUID, user_id: Optional[UUID], now: datetime) -> bool:
        d = downtime_api.of_line(s, line_id, now - timedelta(days=STOP_DAYS_COUNTED), now)
        if not d.stops:
            return False
        days = [_day(x.started_at) for x in d.records]
        r = _one(s, "insert into pilot_baseline_lock (line_id, tenant_id, window_start, window_end, stops, downtime_minutes, locked_by, locked_at) "
                    "values (:l, :t, :a, :b, :n, :m, :u, :now) on conflict (line_id) do nothing returning line_id",
                 l=line_id, t=tenant_id, a=min(days), b=min(max(days), now.date()), n=d.stops, m=d.minutes,
                 u=user_id, now=now)
        return r is not None

    def unlock_baseline(self, s: Any, tenant_id: UUID, line_id: UUID) -> None:
        _rows(s, "delete from pilot_baseline_lock where tenant_id = :t and line_id = :l returning 1", t=tenant_id, l=line_id)

    def proof(self, s: Any, tenant_id: UUID) -> list[ReadOnlyProofConnection]:
        out: list[ReadOnlyProofConnection] = []
        for c in _rows(s, "select c.id, c.kind, c.endpoint_label, c.status, l.name as line, p.name as plant "
                          "from connection c join line l on l.id = c.line_id join plant p on p.id = l.plant_id "
                          "where c.tenant_id = :t order by p.name, l.name, c.created_at, c.id limit 200", t=tenant_id):
            sigs = _rows(s, "select g.address, g.role, m.name as machine from signal_map g left join machine m on m.id = g.machine_id "
                            "where g.tenant_id = :t and g.connection_id = :c order by m.name, g.role, g.address limit :n",
                         t=tenant_id, c=c.id, n=MAX_SIGNALS_SHOWN + 1)
            n = _one(s, "select count(*) from signal_map where tenant_id = :t and connection_id = :c", t=tenant_id, c=c.id)[0]
            out.append(ReadOnlyProofConnection(
                connection_id=str(c.id), plant=c.plant, line=c.line, kind=c.kind, endpoint=c.endpoint_label, status=c.status,
                signals_read=int(n), reads_truncated=int(n) > MAX_SIGNALS_SHOWN,
                reads=[ReadOnlyProofRead(address=g.address, role=g.role, machine=g.machine) for g in sigs[:MAX_SIGNALS_SHOWN]]))
        return out


def _source() -> Source:
    return SqlSource()


def get_now() -> datetime:
    """Overridable in tests."""
    return datetime.now(timezone.utc)


# ---- building the answers (no database in here) -------------------------------------------------------------------

def _input(f: PilotReadyFacts, today: date) -> rules.PilotReadyInput:
    return rules.PilotReadyInput(today=today, stop_count=f.stop_count, first_stop=f.first_stop, last_stop=f.last_stop,
                                 stops_with_reason=f.stops_with_reason, owners=tuple(f.owners), kpis_trusted=f.kpis_trusted,
                                 kpis_total=f.kpis_total, shift_count=f.shift_count, baseline_locked_on=f.baseline_locked_on)


def build(line_id: UUID, f: PilotReadyFacts, today: date) -> PilotReadyOut:
    r = rules.check(_input(f, today))
    return PilotReadyOut(
        line_id=str(line_id), line=f.line, passed=r.passed, total=r.total, ready=r.ready,
        status=rules.line_status(r, has_data=f.first_data is not None), first_data=f.first_data,
        days_since_first_data=rules.days_since_first_data(f.first_data, today), rule_version=r.rule_version, source=r.source,
        downtime=f.downtime,
        items=[PilotReadyItemOut(key=i.key, title=i.title, passed=i.passed, number=i.number, rule=i.rule, fix=i.fix, fix_to=i.fix_to)
               for i in r.items])


def proof_text(p: ReadOnlyProofOut) -> str:
    lines = ["Racklore connections: what we read from your plant", "", p.statement, ""]
    if not p.connections:
        lines.append("No connection is set up yet.")
    for c in p.connections:
        lines += [f"{c.plant} / {c.line}: {c.kind} at {c.endpoint} ({c.status})", f"  Direction: {c.direction} (read only)",
                  f"  Reads {c.signals_read} value{'s' if c.signals_read != 1 else ''}:"]
        lines += [f"    {r.address}  as {r.role.replace('_', ' ')}" + (f" of {r.machine}" if r.machine else "") for r in c.reads]
        if c.reads_truncated:
            lines.append(f"    and {c.signals_read - len(c.reads)} more")
        lines.append("")
    lines.append(f"Generated {p.generated_at.date().isoformat()}.")
    return "\n".join(lines)


# ---- routes -----------------------------------------------------------------------------------------------------

@router.get("/pilot-ready/templates", response_model=ImportTemplatesOut)
def templates(principal=READ) -> ImportTemplatesOut:
    return ImportTemplatesOut(templates=[
        ImportTemplateOut(key=t.key, name=t.name, group=t.group, target=t.target, source_name=t.source_name, file_type=t.file_type,
                    sample=t.sample, headers=list(t.mapping), mapping=dict(t.mapping), how_to_export=t.how_to_export)
        for t in rules.TEMPLATES])


def _need(principal: Any, scope: str) -> None:
    """Belt and braces: the dependency already checked the scope."""
    if not principal.has_scope(scope):
        raise HTTPException(403, "Not allowed to perform this action")


def _ids(principal: Any) -> tuple[UUID, Optional[UUID]]:
    return UUID(str(principal.tenant_id)), None if principal.user_id is None else UUID(str(principal.user_id))


@router.get("/lines/{line_id}/pilot-ready", response_model=PilotReadyOut)
def line_pilot_ready(line_id: UUID = Path(...), principal=READ, now: datetime = Depends(get_now)) -> PilotReadyOut:
    tenant, _ = _ids(principal)
    with tenant_db(principal) as s:
        f = _source().facts(s, tenant, line_id, now)
    if f is None:
        raise HTTPException(404, "Line not found")
    return build(line_id, f, now.date())


@router.post("/lines/{line_id}/pilot-ready/baseline-lock", response_model=PilotReadyOut, status_code=201)
def lock_baseline(line_id: UUID = Path(...), principal=WRITE, now: datetime = Depends(get_now)) -> PilotReadyOut:
    _need(principal, "plant:write")
    tenant, user = _ids(principal)
    src = _source()
    with tenant_db(principal) as s:
        if src.facts(s, tenant, line_id, now) is None:
            raise HTTPException(404, "Line not found")
        if not src.lock_baseline(s, tenant, line_id, user, now):
            raise HTTPException(409, "The baseline is already locked, or the line has no stops to lock yet")
        f = src.facts(s, tenant, line_id, now)
    assert f is not None
    return build(line_id, f, now.date())


@router.delete("/lines/{line_id}/pilot-ready/baseline-lock", response_model=PilotReadyOut)
def unlock_baseline(line_id: UUID = Path(...), principal=WRITE, now: datetime = Depends(get_now)) -> PilotReadyOut:
    _need(principal, "plant:write")
    tenant, _ = _ids(principal)
    src = _source()
    with tenant_db(principal) as s:
        if src.facts(s, tenant, line_id, now) is None:
            raise HTTPException(404, "Line not found")
        src.unlock_baseline(s, tenant, line_id)
        f = src.facts(s, tenant, line_id, now)
    assert f is not None
    return build(line_id, f, now.date())


@router.get("/pilot-ready/dashboard", response_model=PilotDashboardOut)
def dashboard(after: Optional[UUID] = Query(None), limit: int = Query(DEFAULT_PAGE, ge=1, le=100), principal=READ,
              now: datetime = Depends(get_now)) -> PilotDashboardOut:
    tenant, _ = _ids(principal)
    src = _source()
    out: list[PilotDashboardLine] = []
    with tenant_db(principal) as s:
        ids = src.lines(s, tenant, after, limit + 1)
        for lid in ids[:limit]:
            f = src.facts(s, tenant, lid, now)
            if f is None:
                continue
            p = build(lid, f, now.date())
            out.append(PilotDashboardLine(
                line_id=p.line_id, line=p.line, plant=f.plant, status=p.status, passed=p.passed, total=p.total,
                failing=[i.title for i in p.items if not i.passed], first_data=p.first_data,
                days_since_first_data=p.days_since_first_data, first_win=f.first_win, first_win_at=f.first_win_at))
    return PilotDashboardOut(lines=out, ready=sum(1 for x in out if x.status == "ready"),
                        next_cursor=str(ids[limit - 1]) if len(ids) > limit else None)


def _proof(principal: Any, now: datetime) -> ReadOnlyProofOut:
    tenant, _ = _ids(principal)
    with tenant_db(principal) as s:
        conns = _source().proof(s, tenant)
    return ReadOnlyProofOut(statement=READ_ONLY_STATEMENT, connections=conns, generated_at=now)


@router.get("/pilot-ready/read-only-proof", response_model=ReadOnlyProofOut)
def read_only_proof(principal=READ, now: datetime = Depends(get_now)) -> ReadOnlyProofOut:
    return _proof(principal, now)


@router.get("/pilot-ready/read-only-proof/text", response_class=PlainTextResponse)
def read_only_proof_text(principal=READ, now: datetime = Depends(get_now)) -> str:
    return proof_text(_proof(principal, now))


__all__ = ["router"]
