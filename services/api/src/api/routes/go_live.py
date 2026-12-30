"""First plant live in a day (brief 207): the facts behind the go-live checklist, the simulated rehearsal report and
the admin pilot-health view.

GET  /go-live/plants/{plant_id}/facts            counted facts for the checklist (the web app's fixed rules decide each status)
GET  /go-live/plants/{plant_id}/rehearsal-setup  the plant's own stations and mapped tags, for `python -m plantsim rehearse`
GET  /go-live/plants/{plant_id}/rehearsal        the latest simulated readiness report, or null
POST /go-live/plants/{plant_id}/rehearsal        store one (the report must say it is simulated)
GET  /admin/pilot-health                         platform admin: per live pilot, days since data, open tickets, people, KPIs

Everything here only reads plant records (and stores the rehearsal report). Nothing writes to a PLC, MES or CMMS, and no
AI decides anything: counts are SQL, the quiet rule is "no data for 2 days". Simulated and sample data are flagged.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from typing import Any, Iterator, Optional, Protocol
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, Field

from .. import downtime as downtime_api
from ..db import get_engine, tenant_db
from ..deps import require

router = APIRouter(tags=["go-live"])
READ = Depends(require("plant:read"))
WRITE = Depends(require("plant:write"))
ADMIN = Depends(require("admin"))

RECORD_MIN = 6                  # a critical machine's record must have this many of the 9 things
QUIET_DAYS = 2                  # a pilot is quiet when no reading arrived for this many days
MAX_PILOTS = 200
MAX_STATIONS = 200


#: when values arrived: the ones still held, and the hours of the ones removed by retention (brief 376)
HELD_TIMES = ("(select tenant_id, connection_id, ts from connection_signal_all union all "
              "select tenant_id, connection_id, hour from connection_data_hour)")


# ---- schemas ----------------------------------------------------------------------------------------------------

class GoLiveFacts(BaseModel):
    plant_id: str
    plant_name: str
    line_id: Optional[str]
    shift_count: int
    lines_total: int
    lines_set_up: int
    class_a_total: int
    class_a_ready: int
    teams_total: int
    class_a_with_owner: int
    connections_mapped: int
    signals_mapped: int
    signals_live: int
    shifts_with_data: int
    first_downtime_minutes: Optional[int]
    downtime_source: Optional[str] = Field(default=None, description="Where those minutes came from (rules.downtime)")
    tickets_routed: int
    tickets_accepted: int
    book_owner_set: bool
    book_bottleneck_set: bool
    book_has_fault_codes_or_docs: bool
    people_invited: int
    roles_in_use: int
    data_simulated: bool


class RehearsalStation(BaseModel):
    name: str = Field(max_length=200)
    tags: int = Field(ge=0, le=10000)
    ok: bool
    detail: str = Field(max_length=500)


class RehearsalCheck(BaseModel):
    name: str = Field(max_length=200)
    ok: bool
    detail: str = Field(max_length=500)


class RehearsalShift(BaseModel):
    hours: float = Field(ge=0, le=48)
    stops: int = Field(ge=0)
    downtime_minutes: int = Field(ge=0)
    good_count: int = Field(ge=0)


class RehearsalReport(BaseModel):
    label: str = Field(max_length=300)
    simulated: bool
    generated_at: str = Field(max_length=40)
    plant_id: str = Field(max_length=64)
    stations: list[RehearsalStation] = Field(max_length=MAX_STATIONS)
    checks: list[RehearsalCheck] = Field(max_length=200)
    passed: int = Field(ge=0)
    total: int = Field(ge=0)
    shift: RehearsalShift


class RehearsalOut(BaseModel):
    report: Optional[RehearsalReport]


class SetupTag(BaseModel):
    address: str
    role: str
    machine: str


class SetupStation(BaseModel):
    name: str
    machines: list[str]
    tags: list[SetupTag]


class RehearsalSetup(BaseModel):
    plant_id: str
    plant_name: str
    stations: list[SetupStation]


class PilotHealthRow(BaseModel):
    plan_id: str
    tenant: str
    plant: str
    line: str
    days_since_data: Optional[int]
    open_tickets: int
    people_active_week: int
    oee_pct: Optional[float]
    downtime_minutes_week: Optional[int]
    downtime_source: Optional[str] = None
    shifts_with_data: int
    quiet: bool
    quiet_reason: Optional[str]
    simulated: bool


class PilotHealth(BaseModel):
    generated_at: str
    pilots: list[PilotHealthRow]


# ---- pure rules (unit-tested) ----------------------------------------------------------------------------------

def shift_seconds(shift_count: int) -> int:
    """Length of one shift for counting shifts of data: the day split evenly (whole hours), 8 h when no pattern is set.
    Shifts of data = hours that have a reading, divided by the shift length, rounded down: a gap never counts as data."""
    return max(3600, 86400 // shift_count // 3600 * 3600) if shift_count > 0 else 8 * 3600


def quiet_reason(days_since_data: Optional[int], plan_age_days: int) -> Optional[str]:
    """A pilot goes quiet when readings stopped for QUIET_DAYS, or none ever came after the first day."""
    if days_since_data is None:
        return "No data has ever arrived" if plan_age_days >= 1 else None
    if days_since_data >= QUIET_DAYS:
        return f"No data for {days_since_data} day{'' if days_since_data == 1 else 's'}"
    return None


def looks_simulated(label: str) -> bool:
    from rules.machine_test import SIMULATED_WORDS

    low = label.lower()
    return any(w in low for w in SIMULATED_WORDS)


def check_report(r: RehearsalReport, plant_id: UUID) -> None:
    """A rehearsal is always simulated; one that says otherwise is refused, so it can never pass for validation."""
    if not r.simulated or "SIMULATED" not in r.label.upper():
        raise HTTPException(422, "A rehearsal report must be marked simulated")
    if r.passed > r.total or r.passed != sum(1 for c in r.checks if c.ok) or r.total != len(r.checks):
        raise HTTPException(422, "The counts do not match the checks")
    if r.plant_id != str(plant_id):
        raise HTTPException(422, "The report is for another plant")


# ---- reading the records ----------------------------------------------------------------------------------------

def _rows(s: Any, sql: str, **params: Any) -> list[Any]:
    from sqlalchemy import text

    return list(s.conn.execute(text(sql), params))


def _one(s: Any, sql: str, **params: Any) -> Any:
    rows = _rows(s, sql, **params)
    return rows[0] if rows else None


# Class A = criticality 4-5 (the machine record page's rule). The nine record checks are the same nine as the page.
_READY = """
with a as (select m.id from machine m join line l on l.id = m.line_id
           where l.plant_id = :p and m.tenant_id = :t and m.criticality >= 4)
select a.id,
  ((case when coalesce(btrim(r.vendor),'') <> '' and coalesce(btrim(r.model),'') <> '' and coalesce(btrim(r.catalog_number),'') <> '' then 1 else 0 end)
 + (case when coalesce(btrim(r.serial_number),'') <> '' then 1 else 0 end)
 + (case when r.year_built is not null and coalesce(btrim(r.voltage),'') <> '' then 1 else 0 end)
 + (case when coalesce(btrim(r.controller),'') <> '' and coalesce(btrim(r.firmware),'') <> '' then 1 else 0 end)
 + (case when exists (select 1 from machine_record_document d where d.machine_id = a.id and d.kind = 'manual') then 1 else 0 end)
 + (case when exists (select 1 from machine_record_document d where d.machine_id = a.id and d.kind in ('drawing','wiring')) then 1 else 0 end)
 + (case when exists (select 1 from machine_record_document d where d.machine_id = a.id and d.kind = 'plc_backup') then 1 else 0 end)
 + (case when exists (select 1 from machine_record_fault_code f where f.machine_id = a.id) then 1 else 0 end)
 + (case when r.contacts is not null and jsonb_typeof(r.contacts) = 'array'
          and exists (select 1 from jsonb_array_elements(r.contacts) c where c->>'role' = 'oem')
          and exists (select 1 from jsonb_array_elements(r.contacts) c where c->>'role' = 'internal_owner') then 1 else 0 end)) as done
from a left join machine_record r on r.machine_id = a.id
"""


class Source(Protocol):
    def facts(self, s: Any, tenant_id: UUID, plant_id: UUID, user_id: Optional[UUID]) -> Optional[GoLiveFacts]: ...
    def setup(self, s: Any, tenant_id: UUID, plant_id: UUID) -> Optional[RehearsalSetup]: ...
    def latest_rehearsal(self, s: Any, tenant_id: UUID, plant_id: UUID) -> Optional[dict]: ...
    def save_rehearsal(self, s: Any, tenant_id: UUID, plant_id: UUID, user_id: Optional[UUID], report: dict, passed: int, total: int) -> None: ...
    def pilots(self, s: Any, now: datetime) -> list[PilotHealthRow]: ...


DOWNTIME_DAYS = 365      # "the first downtime number": every stop of the last year


def _downtime(s: Any, line_ids: list, start: datetime, end: datetime) -> tuple[Optional[int], Optional[str]]:
    """Downtime minutes of these lines added up and their source in words (rules.downtime); (None, None) with no stop."""
    from rules.downtime import source_words

    got = [d for d in downtime_api.of_lines(s, line_ids, start, end).values() if d.stops]
    if not got:
        return None, None
    return round(sum(d.minutes for d in got)), source_words(d.source for d in got)


class SqlSource:
    """Read-only SQL, always naming the tenant (RLS also applies on the tenant session)."""

    def facts(self, s: Any, tenant_id: UUID, plant_id: UUID, user_id: Optional[UUID]) -> Optional[GoLiveFacts]:
        t, p = tenant_id, plant_id
        plant = _one(s, "select name from plant where id = :p and tenant_id = :t", p=p, t=t)
        if plant is None:
            return None
        n = lambda sql, **k: int(_one(s, sql, p=p, t=t, **k)[0] or 0)  # noqa: E731
        shifts = n("select coalesce(max(jsonb_array_length(c.shifts)), 0) from line_shift_calendar c join line l on l.id = c.line_id "
                   "where l.plant_id = :p and c.tenant_id = :t")
        line = _one(s, "select l.id from line l left join line_setup ls on ls.line_id = l.id where l.plant_id = :p and l.tenant_id = :t "
                       "order by (ls.finished_at is not null) desc, l.name, l.id limit 1", p=p, t=t)
        ready = _rows(s, _READY, p=p, t=t)
        owners = n("select count(distinct o.machine_id) from machine_owner o join machine m on m.id = o.machine_id "
                   "where o.plant_id = :p and o.tenant_id = :t and m.criticality >= 4 and (o.owner_id is not null or o.owner_name is not null)")
        conns = n("select count(*) from connection c join line l on l.id = c.line_id where l.plant_id = :p and c.tenant_id = :t "
                  "and c.status in ('mapped', 'on')")
        sig = "from signal_map sm join connection c on c.id = sm.connection_id and c.tenant_id = sm.tenant_id join line l on l.id = c.line_id where l.plant_id = :p and sm.tenant_id = :t"
        hrs = shift_seconds(shifts) // 3600
        now = datetime.now(timezone.utc)
        lines = [r[0] for r in _rows(s, "select id from line where plant_id = :p and tenant_id = :t", p=p, t=t)]
        downtime, source = _downtime(s, lines, now - timedelta(days=DOWNTIME_DAYS), now)
        simulated = bool(n("select (select count(*) from line_setup ls join line l on l.id = ls.line_id where l.plant_id = :p and ls.tenant_id = :t and ls.sample)"
                           " + (select count(*) from connection c join line l on l.id = c.line_id where l.plant_id = :p and c.tenant_id = :t "
                           "and c.status in ('mapped','on') and (c.endpoint_label ilike '%simulat%' or c.endpoint_label ilike '%plantsim%' or c.endpoint_label ilike '%plant in a box%'))"))
        invited = max(0, n("select count(*) from tenant_member where tenant_id = :t") - (1 if user_id else 0)
                      + n("select count(*) from tenant_invite where tenant_id = :t and accepted_at is null and expires_at > now()"))
        return GoLiveFacts(
            plant_id=str(p), plant_name=plant[0], line_id=None if line is None else str(line[0]), shift_count=shifts,
            lines_total=n("select count(*) from line where plant_id = :p and tenant_id = :t"),
            lines_set_up=n("select count(*) from line_setup ls join line l on l.id = ls.line_id where l.plant_id = :p and ls.tenant_id = :t and ls.finished_at is not null"),
            class_a_total=len(ready), class_a_ready=sum(1 for r in ready if r.done >= RECORD_MIN),
            teams_total=n("select count(*) from team where plant_id = :p and tenant_id = :t"), class_a_with_owner=owners,
            connections_mapped=conns, signals_mapped=n(f"select count(*) {sig}"),
            signals_live=n(f"select count(*) {sig} and sm.last_seen is not null and sm.last_seen > now() - interval '1 day'"),
            shifts_with_data=n("select (count(distinct floor(extract(epoch from s.ts) / 3600)))::int / :hrs from " + HELD_TIMES + " s join connection c "
                               "on c.id = s.connection_id and c.tenant_id = s.tenant_id join line l on l.id = c.line_id "
                               "where l.plant_id = :p and s.tenant_id = :t and s.ts > now() - interval '60 days'", hrs=hrs),
            first_downtime_minutes=downtime, downtime_source=source,
            tickets_routed=n("select count(*) from ticket where plant_id = :p and tenant_id = :t and (team_id is not null or routing is not null)"),
            tickets_accepted=n("select count(*) from ticket k where k.plant_id = :p and k.tenant_id = :t and (k.team_id is not null or k.routing is not null) "
                               "and (k.status <> 'new' or exists (select 1 from ticket_assignee a where a.ticket_id = k.id))"),
            book_owner_set=bool(n("select (select count(*) from line_steward st join line l on l.id = st.line_id where l.plant_id = :p and st.tenant_id = :t and st.role = 'owner')"
                                  " + (select count(*) from line_owner lo join line l on l.id = lo.line_id where l.plant_id = :p and lo.tenant_id = :t)")),
            book_bottleneck_set=bool(n("select count(*) from line_station st join line l on l.id = st.line_id where l.plant_id = :p and st.tenant_id = :t and st.is_bottleneck")),
            book_has_fault_codes_or_docs=bool(n("select (select count(*) from machine_record_fault_code f join machine m on m.id = f.machine_id join line l on l.id = m.line_id where l.plant_id = :p and f.tenant_id = :t)"
                                                " + (select count(*) from machine_record_document d join machine m on m.id = d.machine_id join line l on l.id = m.line_id where l.plant_id = :p and d.tenant_id = :t)")),
            people_invited=invited,
            roles_in_use=n("select count(distinct r) from (select lm.role as r from line_member lm join line l on l.id = lm.line_id where l.plant_id = :p and lm.tenant_id = :t "
                           "union all select persona from member_profile where tenant_id = :t) x"),
            data_simulated=simulated)

    def setup(self, s: Any, tenant_id: UUID, plant_id: UUID) -> Optional[RehearsalSetup]:
        t, p = tenant_id, plant_id
        plant = _one(s, "select name from plant where id = :p and tenant_id = :t", p=p, t=t)
        if plant is None:
            return None
        out: list[SetupStation] = []
        for st in _rows(s, "select st.id, st.name from line_station st join line l on l.id = st.line_id where l.plant_id = :p and st.tenant_id = :t "
                           "order by l.name, st.position, st.id limit :n", p=p, t=t, n=MAX_STATIONS):
            ms = _rows(s, "select m.id, m.name from station_machine sm join machine m on m.id = sm.machine_id where sm.station_id = :st and sm.tenant_id = :t order by sm.position, m.name", st=st.id, t=t)
            tags = [SetupTag(address=r.address, role=r.role, machine=r.machine) for r in _rows(
                s, "select g.address, g.role, m.name as machine from signal_map g join machine m on m.id = g.machine_id join station_machine sm on sm.machine_id = m.id "
                   "where sm.station_id = :st and g.tenant_id = :t order by m.name, g.role, g.address limit 500", st=st.id, t=t)]
            out.append(SetupStation(name=st.name, machines=[m.name for m in ms], tags=tags))
        return RehearsalSetup(plant_id=str(p), plant_name=plant[0], stations=out)

    def latest_rehearsal(self, s: Any, tenant_id: UUID, plant_id: UUID) -> Optional[dict]:
        r = _one(s, "select report from go_live_rehearsal where tenant_id = :t and plant_id = :p order by created_at desc, id desc limit 1", t=tenant_id, p=plant_id)
        return None if r is None else (r.report if isinstance(r.report, dict) else json.loads(r.report))

    def save_rehearsal(self, s: Any, tenant_id: UUID, plant_id: UUID, user_id: Optional[UUID], report: dict, passed: int, total: int) -> None:
        from sqlalchemy import text

        s.conn.execute(text("insert into go_live_rehearsal (id, tenant_id, plant_id, report, passed, total, created_by) "
                            "values (:id, :t, :p, cast(:r as jsonb), :a, :b, :u)"),
                       {"id": uuid4(), "t": tenant_id, "p": plant_id, "r": json.dumps(report), "a": passed, "b": total, "u": user_id})

    def pilots(self, s: Any, now: datetime) -> list[PilotHealthRow]:
        rows = _rows(s, "select p.id, p.tenant_id, t.name as tenant, pl.id as plant_id, pl.name as plant, l.id as line_id, l.name as line, p.start_date "
                        "from plan p join tenant t on t.id = p.tenant_id join plant pl on pl.id = p.plant_id join line l on l.id = p.line_id "
                        "where p.kind = 'pilot' and p.status = 'active' order by t.name, pl.name, p.id limit :n", n=MAX_PILOTS)
        out: list[PilotHealthRow] = []
        for r in rows:
            one = lambda sql, **k: _one(s, sql, t=r.tenant_id, pl=r.plant_id, l=r.line_id, **k)  # noqa: E731
            last = one("select max(x.ts) from (select c.last_seen as ts from connection c where c.tenant_id = :t and c.line_id = :l "
                       "union all select sm.last_seen from signal_map sm join connection c on c.id = sm.connection_id and c.tenant_id = sm.tenant_id "
                       "where sm.tenant_id = :t and c.line_id = :l) x")[0]
            days = None if last is None else max(0, (now - (last if last.tzinfo else last.replace(tzinfo=timezone.utc))).days)
            shifts = int(one("select coalesce(max(jsonb_array_length(shifts)), 0) from line_shift_calendar where tenant_id = :t and line_id = :l")[0] or 0)
            data_shifts = int(one("select (count(distinct floor(extract(epoch from s.ts) / 3600)))::int / :hrs from " + HELD_TIMES + " s join connection c on c.id = s.connection_id "
                                  "and c.tenant_id = s.tenant_id where s.tenant_id = :t and c.line_id = :l and s.ts > now() - interval '60 days'", hrs=shift_seconds(shifts) // 3600)[0] or 0)
            tickets = int(one("select count(*) from ticket where tenant_id = :t and plant_id = :pl and status not in ('done','verified')")[0] or 0)
            people = int(one("select count(distinct user_id) from audit_log where tenant_id = :t and user_id is not null and at > now() - interval '7 days'")[0] or 0)
            oee = one("select avg(plant_oee) from production_run where tenant_id = :t and line_id = :l and plant_oee is not null and started_at > now() - interval '7 days'")[0]
            week_minutes, week_source = _downtime(s, [r.line_id], now - timedelta(days=7), now)
            sim = bool(one("select (select count(*) from line_setup where tenant_id = :t and line_id = :l and sample) + (select count(*) from connection c where c.tenant_id = :t "
                           "and c.line_id = :l and (c.endpoint_label ilike '%simulat%' or c.endpoint_label ilike '%plantsim%' or c.endpoint_label ilike '%plant in a box%'))")[0])
            age = max(0, (now.date() - r.start_date).days)
            why = quiet_reason(days, age)
            out.append(PilotHealthRow(plan_id=str(r.id), tenant=r.tenant, plant=r.plant, line=r.line, days_since_data=days, open_tickets=tickets,
                                      people_active_week=people, oee_pct=None if oee is None else round(float(oee) * 100, 1),
                                      downtime_minutes_week=week_minutes, downtime_source=week_source, shifts_with_data=data_shifts,
                                      quiet=why is not None and not sim, quiet_reason=None if sim else why, simulated=sim))
        return out


def _source() -> Source:
    return SqlSource()


@contextmanager
def admin_session() -> Iterator[Any]:
    """Service session: platform admins look across tenants, and every query names the tenant. Overridable in tests."""
    import store

    with store.service_session(get_engine()) as ss:
        yield ss


def get_now() -> datetime:
    """Overridable in tests."""
    return datetime.now(timezone.utc)


# ---- routes -----------------------------------------------------------------------------------------------------

def _need(principal: Any, scope: str) -> None:
    """Belt and braces: the dependency already checked the scope."""
    if not principal.has_scope(scope):
        raise HTTPException(403, "Not allowed to perform this action")


def _ids(principal: Any) -> tuple[UUID, Optional[UUID]]:
    uid = None if principal.user_id is None else UUID(str(principal.user_id))
    return UUID(str(principal.tenant_id)), uid


@router.get("/go-live/plants/{plant_id}/facts", response_model=GoLiveFacts)
def get_facts(plant_id: UUID = Path(...), principal=READ) -> GoLiveFacts:
    _need(principal, "plant:read")
    tenant_id, user_id = _ids(principal)
    with tenant_db(principal) as s:
        f = _source().facts(s, tenant_id, plant_id, user_id)
    if f is None:
        raise HTTPException(404, "No such plant")
    return f


@router.get("/go-live/plants/{plant_id}/rehearsal-setup", response_model=RehearsalSetup)
def get_setup(plant_id: UUID = Path(...), principal=READ) -> RehearsalSetup:
    _need(principal, "plant:read")
    tenant_id, _ = _ids(principal)
    with tenant_db(principal) as s:
        out = _source().setup(s, tenant_id, plant_id)
    if out is None:
        raise HTTPException(404, "No such plant")
    return out


@router.get("/go-live/plants/{plant_id}/rehearsal", response_model=RehearsalOut)
def get_rehearsal(plant_id: UUID = Path(...), principal=READ) -> RehearsalOut:
    _need(principal, "plant:read")
    tenant_id, _ = _ids(principal)
    with tenant_db(principal) as s:
        r = _source().latest_rehearsal(s, tenant_id, plant_id)
    return RehearsalOut(report=None if r is None else RehearsalReport(**r))


@router.post("/go-live/plants/{plant_id}/rehearsal", response_model=RehearsalOut, status_code=201)
def post_rehearsal(body: RehearsalReport, plant_id: UUID = Path(...), principal=WRITE) -> RehearsalOut:
    _need(principal, "plant:write")
    check_report(body, plant_id)
    tenant_id, user_id = _ids(principal)
    src = _source()
    with tenant_db(principal) as s:
        if src.setup(s, tenant_id, plant_id) is None:
            raise HTTPException(404, "No such plant")
        src.save_rehearsal(s, tenant_id, plant_id, user_id, body.model_dump(), body.passed, body.total)
    return RehearsalOut(report=body)


@router.get("/admin/pilot-health", response_model=PilotHealth)
def pilot_health(now: datetime = Depends(get_now), principal=ADMIN) -> PilotHealth:
    _need(principal, "admin")
    with admin_session() as s:
        rows = _source().pilots(s, now)
    rows.sort(key=lambda r: (not r.quiet, -(r.days_since_data if r.days_since_data is not None else 9999), r.plant))
    return PilotHealth(generated_at=now.isoformat(timespec="seconds"), pilots=rows)


__all__ = ["GoLiveFacts", "SqlSource", "check_report", "looks_simulated", "quiet_reason", "router", "shift_seconds"]
