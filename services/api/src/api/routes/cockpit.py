"""Line owner cockpit (brief 123): one screen that says how the line is doing and what to do today.

GET /lines/{id}/cockpit           health strip, top 3 losses (minutes and dollars), "do today" (max 7, each with
                                  its reason), projects, what changed this week, and what to connect for empty cards
GET /lines/{id}/cockpit/digest    the same content as a short morning card (subject + text) for email / Teams

Every number comes from existing deterministic code: ``rules.kpi`` (OEE, losses), ``rules.line_health`` (discontinued
parts with no spare), ``rules.today`` (ranking, red/amber/green, dollars). Reads only: nothing is written to the
database and nothing to a PLC, MES or CMMS. No LLM is called here.
Each source loads on its own: one missing source empties its card (with what to connect), never the screen.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from rules import line_health as lh
from rules import today as td
from store import pilot as pilot_store

from .. import downtime as downtime_api
from ..db import tenant_db
from ..deps import require
from ..downtime import DowntimeOut
from ..schemas.not_read import NotReadOut
from ..reports.line_health import LineTooLarge, gather_line, line_context

router = APIRouter(tags=["cockpit"])

WEEK_DAYS = 7
HISTORY_DAYS = 14
MAX_CHANGES = 8
TARGET_SOURCE = ("Racklore default (85% OEE). Set your own target in line settings when your plant has one; "
                 "the rule is fixed: green at target, amber within 10 points, red below.")
EMPTY = {
    "kpi": "Upload a MES production and downtime export (Line > KPIs & losses) to see OEE and the biggest losses.",
    "today": "Nothing needs you today. Incidents, reviews, PMs, parts and meeting actions appear here as they come in.",
    "projects": "No open projects on this line.",
    "main": "Nothing was merged into line main this week.",
    "plc": "Upload a PLC project for a machine (or connect the collector) to see program changes.",
    "parameters": "Import process parameters for a machine to see drift and out-of-spec events.",
}


# ---- schemas ----------------------------------------------------------------------------------

class CockpitOeeOut(BaseModel):
    oee: Optional[float]
    availability: Optional[float]
    performance: Optional[float]
    quality: Optional[float]


class CockpitHealthOut(BaseModel):
    state: Literal["green", "amber", "red", "unknown"]
    label: str
    rule: str
    target: float
    target_source: str
    today: CockpitOeeOut
    week: CockpitOeeOut
    previous_week: CockpitOeeOut
    trend: Literal["up", "down", "flat", "unknown"]
    oee_points_change: Optional[float]
    has_data: bool
    empty: Optional[str] = None
    source: str


class CockpitLossOut(BaseModel):
    key: str
    label: str
    minutes: float
    dollars: int
    machine_id: Optional[str] = None
    machine_name: Optional[str] = None
    machine_href: Optional[str] = None
    history_href: Optional[str] = None


class CockpitLossesOut(BaseModel):
    rows: list[CockpitLossOut]
    cost_per_hour: float
    cost_source: str
    empty: Optional[str] = None
    downtime: Optional[DowntimeOut] = None


class CockpitTodayItemOut(BaseModel):
    rank: int
    kind: str
    ref: str
    title: str
    href: str
    why: str
    rule: str
    score: int
    machine: Optional[str] = None
    due_on: Optional[date] = None
    evidence: list[str] = []


class CockpitTodayOut(BaseModel):
    items: list[CockpitTodayItemOut]
    total: int
    hidden: int
    method_version: str
    notes: list[str] = Field(default_factory=list, description="Sources that could not be read, in plain words")
    empty: Optional[str] = None


class CockpitProjectOut(BaseModel):
    id: UUID
    title: str
    status: str
    due_on: Optional[date] = None
    owner: Optional[str] = None
    href: str


class CockpitProjectsOut(BaseModel):
    rows: list[CockpitProjectOut]
    empty: Optional[str] = None


class CockpitChangeOut(BaseModel):
    kind: Literal["main", "plc", "parameter"]
    id: str
    when: datetime
    title: str
    detail: Optional[str] = None
    machine: Optional[str] = None
    href: str


class CockpitChangedOut(BaseModel):
    since: datetime
    main: list[CockpitChangeOut]
    plc: list[CockpitChangeOut]
    parameters: list[CockpitChangeOut]
    empty_main: Optional[str] = None
    empty_plc: Optional[str] = None
    empty_parameters: Optional[str] = None


class CockpitOut(BaseModel):
    line_id: UUID
    line: str
    plant: str
    as_of: datetime
    health: CockpitHealthOut
    losses: CockpitLossesOut
    do_today: CockpitTodayOut
    not_read: Optional[NotReadOut] = Field(default=None, description="What of the last 7 days was not read; null = nothing")
    projects: Optional[CockpitProjectsOut] = Field(default=None, description="Null when projects are not set up: hide the card")
    changed: CockpitChangedOut


class CockpitDigestOut(BaseModel):
    subject: str
    text: str
    link: str
    as_of: datetime


# ---- clock ------------------------------------------------------------------------------------

def get_cockpit_now() -> datetime:
    """Now in UTC (overridden in tests so the screen and its digest are stable)."""
    return datetime.now(timezone.utc)


# ---- helpers ----------------------------------------------------------------------------------

def _enc(v: Any) -> str:
    from urllib.parse import quote
    return quote(str(v), safe="")


def _oee_out(o: Any) -> CockpitOeeOut:
    return CockpitOeeOut(oee=o.oee, availability=o.availability, performance=o.performance, quality=o.quality)


def _line_tz(s: Any, line_id: UUID) -> str:
    from store import weekly_review as sw

    return sw.line_ref(s, line_id).tz


def _kpis(s: Any, line_id: UUID, now: datetime, day_start: datetime, rate: float) -> tuple[CockpitHealthOut, CockpitLossesOut]:
    """OEE today and this week, the previous week, and the top losses of the week. Sources are the MES copies."""
    from rules import downtime as downtime_rule
    from store import downtime as downtime_read
    from store import kpis as kpi_store
    from rules.kpi import KPI_SOURCE, compare, oee, pareto

    from .kpis import _machine_names, _periods, _stops

    start = now - timedelta(days=WEEK_DAYS)
    prev_start = now - timedelta(days=HISTORY_DAYS)
    runs = kpi_store.period_rows(s, line_id, prev_start, now)
    # one read for both (brief 357): OEE takes the finished stops, as before; downtime takes the chosen record
    records = downtime_read.line_records(s, line_id, prev_start, now)
    events = [e for e in records.events if getattr(e, "id", None) not in records.open_ids]
    periods, stops = _periods(runs), _stops(events)
    week = [p for p in periods if start <= p.start < now]
    prev = [p for p in periods if prev_start <= p.start < start]
    today_p = [p for p in periods if day_start <= p.start < now]
    # Each OEE scans every stop against every period, so give each one only the stops that touch its window
    # (a stop outside it cannot change a period's time): the same numbers, a third of the work.
    def near(ps: list, lo: datetime) -> list:
        hi = max((p.end for p in ps), default=now)
        return [x for x in stops if x.end > lo and x.start < hi]

    wk = oee(week, near(week, start), key="week")
    pv = oee(prev, near(prev, prev_start), key="previous")
    tdy = oee(today_p, near(today_p, day_start), key="today")
    change = compare(wk, pv)
    down = downtime_rule.choose(records, start, now)
    wk_stops = downtime_api.kpi_stops(down)
    has_data = bool(week or wk_stops or any(x.end > start and x.start < now for x in stops))
    headline = wk.oee if wk.oee is not None else tdy.oee
    state = td.health_state(headline, None)
    health = CockpitHealthOut(
        state=state.state, label=state.label, rule=state.rule, target=state.target, target_source=TARGET_SOURCE,
        today=_oee_out(tdy), week=_oee_out(wk), previous_week=_oee_out(pv), trend=change.direction,
        oee_points_change=change.oee_points, has_data=has_data, empty=None if has_data else EMPTY["kpi"],
        source=KPI_SOURCE)
    rows: list[dict[str, Any]] = []
    if wk_stops:
        names = _machine_names(s, [e for e in events if e.ended_at > start and e.started_at < now])
        names.update({x.machine_id: x.machine_name for x in down.records if x.machine_name})
        for p in pareto(wk_stops, "machine_reason", start=start, end=now):
            mid = p.machine_id
            name = names.get(mid) if mid else None
            rows.append({"key": p.key, "label": p.reason_text or p.reason_code or p.label, "minutes": float(p.minutes),
                         "machine_id": mid, "machine_name": name})
    ranked = td.top_losses(rows, cost_per_hour=rate)
    losses = [CockpitLossOut(key=r["key"], label=r["label"], minutes=r["minutes"], dollars=r["dollars"],
                             machine_id=r["machine_id"], machine_name=r["machine_name"],
                             machine_href=f"/machines/{_enc(r['machine_id'])}" if r["machine_id"] else None,
                             history_href=f"/machines/{_enc(r['machine_id'])}/history" if r["machine_id"] else None)
              for r in ranked]
    return health, CockpitLossesOut(rows=losses, cost_per_hour=rate, cost_source="", empty=None if losses else EMPTY["kpi"],
                                    downtime=downtime_api.out(down))


def _candidates(s: Any, line_id: UUID, now: datetime, as_of: date, ctx: Any, notes: list[str]) -> list[td.Candidate]:
    from store import cockpit as ck

    base = f"/lines/{_enc(line_id)}"
    out: list[td.Candidate] = []
    for i in ck.open_incidents(s, line_id):
        out.append(td.Candidate(kind="incident", ref=str(i.id), title=i.title, href=f"/incidents/{_enc(i.id)}",
                                machine=i.machine, severity=i.severity,
                                since_days=max((now - i.started_at).days, 0), evidence=(f"incident:{i.id}",)))
    for r in ck.reviews_waiting(s, line_id):
        out.append(td.Candidate(kind="review_waiting", ref=str(r.id), title=r.title,
                                href=f"{base}/hub/changes/{_enc(r.id)}", safety=r.safety,
                                waiting_days=max((now - r.created_at).days, 0), evidence=(f"change_request:{r.id}",)))
    for p in ck.pm_due(s, line_id, as_of):
        out.append(td.Candidate(kind="pm_due", ref=str(p.id), title=p.title, href=f"/machines/{_enc(p.machine_id)}/pm",
                                machine=p.machine, due_on=p.due_on, evidence=(f"pm_task:{p.id}",)))
    for m in ck.meeting_actions(s, line_id):
        out.append(td.Candidate(kind="meeting_action", ref=str(m.id), title=m.title, href=f"{base}/meeting",
                                due_on=m.due_on, owner=m.owner_name, evidence=(f"meeting_action:{m.id}",)))
    ms = ck.milestones_due(s, line_id, as_of)
    for m in ms or []:
        out.append(td.Candidate(kind="milestone_due", ref=str(m.id), title=f"{m.project}: {m.title}",
                                href=f"{base}/projects", due_on=m.due_on, evidence=(f"milestone:{m.id}",)))
    out += _obsolete(s, line_id, as_of, ctx, notes)
    return out


def _obsolete(s: Any, line_id: UUID, as_of: date, ctx: Any, notes: list[str]) -> list[td.Candidate]:
    """Discontinued or end-of-life installed parts with no usable spare (only when a spares list was checked)."""
    try:
        g = gather_line(s, line_id, as_of=as_of, ctx=ctx)
    except LineTooLarge:
        notes.append("Parts were not checked: this line has too many devices for the cockpit. Open the line health report.")
        return []
    report = lh.line_health(g.inputs)
    if not report.obsolete.spares_checked:
        if report.obsolete.installed:
            notes.append("Add the spares list to see which discontinued or end-of-life parts have no spare.")
        return []
    crit = {str(m.id): m.criticality for m in pilot_store.line_machines(s, line_id)}
    out = []
    for p in report.obsolete.rows:
        if (p.spares_on_shelf or 0) > 0:
            continue
        out.append(td.Candidate(kind="obsolete_no_spare", ref=p.device_id, title=f"{p.catalog_number} ({p.device_name})",
                                href=f"/machines/{_enc(p.machine_id)}/parts", machine=p.machine,
                                status=p.lifecycle_status, criticality=crit.get(p.machine_id),
                                evidence=tuple(p.evidence)))
    return out


def _projects(s: Any, line_id: UUID) -> Optional[CockpitProjectsOut]:
    from store import cockpit as ck

    got = ck.projects(s, line_id)
    if got is None:
        return None
    rows = [CockpitProjectOut(id=p.id, title=p.title, status=p.status, due_on=p.due_on, owner=p.owner,
                              href=f"/lines/{_enc(line_id)}/projects") for p in got]
    return CockpitProjectsOut(rows=rows, empty=None if rows else EMPTY["projects"])


def _changed(s: Any, line_id: UUID, now: datetime) -> CockpitChangedOut:
    from store import cockpit as ck

    since = now - timedelta(days=WEEK_DAYS)
    base = f"/lines/{_enc(line_id)}"
    main = [CockpitChangeOut(kind="main", id=str(c.id), when=c.merged_at, title=c.title,
                             detail=f"Approved by {c.approver_name}" if c.approver_name else None,
                             href=f"{base}/hub/changes/{_enc(c.id)}")
            for c in ck.main_changes(s, line_id, since, limit=MAX_CHANGES)]
    plc = []
    for c in ck.plc_changes(s, line_id, since, limit=MAX_CHANGES):
        n = c.summary.get("rungs_changed") if isinstance(c.summary, dict) else None
        plc.append(CockpitChangeOut(kind="plc", id=str(c.id), when=c.created_at, machine=c.machine,
                                    title=f"{c.machine}: new PLC program version" + (f" ({c.filename})" if c.filename else ""),
                                    detail=f"{n} rungs changed" if isinstance(n, int) else None,
                                    href=f"/machines/{_enc(c.machine_id)}/changes"))
    par = [CockpitChangeOut(kind="parameter", id=str(e.id), when=e.start_ts, machine=e.machine,
                            title=f"{e.machine}: {e.title}",
                            detail="Out of spec" if e.kind == "out_of_spec" else "Control chart rule broken",
                            href=f"/machines/{_enc(e.machine_id)}/process")
           for e in ck.parameter_events(s, line_id, since, limit=MAX_CHANGES)]
    return CockpitChangedOut(since=since, main=main, plc=plc, parameters=par,
                             empty_main=None if main else EMPTY["main"], empty_plc=None if plc else EMPTY["plc"],
                             empty_parameters=None if par else EMPTY["parameters"])


def build_cockpit(s: Any, line_id: UUID, now: datetime) -> tuple[CockpitOut, td.TodayList]:
    ctx = line_context(s, line_id)                    # 404 for another company's line
    from rules import weekly_review as wr

    tz = _line_tz(s, line_id)                         # the plant's day, the same one the KPI library and weekly review use
    today_here = now.astimezone(wr.zone(tz)).date()
    health, losses = _kpis(s, line_id, now, wr.local_midnight(today_here, tz), ctx.cost_per_hour)
    losses.cost_source = ctx.cost_source
    notes: list[str] = []
    ranked = td.rank_today(_candidates(s, line_id, now, today_here, ctx, notes), as_of=today_here)
    today = CockpitTodayOut(
        items=[CockpitTodayItemOut(rank=i.rank, kind=i.kind, ref=i.ref, title=i.title, href=i.href, why=i.why, rule=i.rule,
                                   score=i.score, machine=i.machine, due_on=i.due_on, evidence=list(i.evidence))
               for i in ranked.items],
        total=ranked.total, hidden=ranked.hidden, method_version=ranked.method_version, notes=notes,
        empty=None if ranked.items else EMPTY["today"])
    from store.not_read import line_not_read

    unread = line_not_read(s, line_id, now - timedelta(days=WEEK_DAYS), now)
    out = CockpitOut(not_read=unread, line_id=ctx.line_id, line=ctx.line, plant=ctx.plant, as_of=now, health=health, losses=losses,
                     do_today=today, projects=_projects(s, line_id), changed=_changed(s, line_id, now))
    return out, ranked


# ---- routes -----------------------------------------------------------------------------------

@router.get("/lines/{line_id}/cockpit", response_model=CockpitOut)
def line_cockpit(line_id: UUID, principal=Depends(require("plant:read")),
                 now: datetime = Depends(get_cockpit_now)) -> CockpitOut:
    with tenant_db(principal) as s:
        out, _ = build_cockpit(s, line_id, now)
    return out


@router.get("/lines/{line_id}/cockpit/digest", response_model=CockpitDigestOut)
def line_cockpit_digest(line_id: UUID, base_url: str = Query("", max_length=300, description="Web app origin for the link"),
                        principal=Depends(require("plant:read")),
                        now: datetime = Depends(get_cockpit_now)) -> CockpitDigestOut:
    """The morning card: a short plain-text summary that links back to the cockpit. Same numbers as the screen."""
    if base_url and not base_url.startswith(("https://", "http://")):
        raise HTTPException(422, "base_url must start with https:// or http://")
    with tenant_db(principal) as s:
        out, ranked = build_cockpit(s, line_id, now)
    link = f"{base_url.rstrip('/')}/lines/{_enc(line_id)}"
    d = td.digest(line=out.line, as_of=now.date(), oee=out.health.week.oee, target=out.health.target, items=ranked,
                  losses=[{"label": x.label, "minutes": x.minutes, "dollars": x.dollars} for x in out.losses.rows],
                  link=link)
    from store.not_read import not_read_sentence

    unread = not_read_sentence(out.not_read.model_dump(mode="json") if out.not_read else None, "the last 7 days")
    return CockpitDigestOut(subject=d.subject, text=f"{unread}\n\n{d.text}" if unread else d.text, link=link, as_of=now)


__all__ = ["router", "get_cockpit_now", "build_cockpit"]
