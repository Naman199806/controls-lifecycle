"""Pilot onboarding (brief 107): first line live in a day, and the pilot report that sells it.

GET    /pilot/layout                      the onboarding cards (what each reads, that we never write back),
                                          default cost of downtime and its source, result kinds and units
GET    /lines/{id}/onboarding             checklist for one line: each card ticked or not, with counts
POST   /lines/{id}/pilot                  start the line's pilot (cost of downtime, goals, start date);
                                          the baseline KPIs are captured from the work orders before the start
GET    /lines/{id}/pilot                  the line's pilot
GET    /pilots                            pilots of the tenant (cursor paged)
PATCH  /pilots/{id}                       cost of downtime and its source, goals, start date, status
POST   /pilots/{id}/baseline              capture the baseline again (the 30 days before the start date)
GET    /lines/{id}/review-queue           matches that need a person (machines, parts), biggest impact first
GET    /lines/{id}/health                 line health report: ?format=json | pdf | xlsx (PDF / XLSX co-branded
                                          with the plant's system integrator when it was referred, brief 115)
GET    /pilots/{id}/tracker               baseline vs pilot from ``rules.impact`` (MTTR, repeat stops, downtime
                                          minutes recovered, with how each was computed), results
POST   /pilots/{id}/results               record a result (waits for a person to confirm)
POST   /pilot-results/{id}/confirm        a person confirms it (review:write); only then it counts, and it
                                          becomes evidence on the matching criterion of the line's active
                                          pilot plan (brief 115); the plan's criterion is still confirmed by a person
DELETE /pilot-results/{id}                withdraw a result nobody confirmed
GET    /pilots/{id}/report.pdf            one-page pilot report for the plant manager

Files arrive through the existing importers (PLC / robot / HMI, manuals, storeroom, work orders); this
router only reads what they stored. The line health numbers come from ``rules.line_health``; the pilot's
before/after numbers (tracker and pilot report) come from ``rules.impact`` (brief 140), the same rule the case study
and project impact use. Headlines are fixed sentences, never written by an AI. Read-only toward PLCs, robots, HMIs, MES and CMMS.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone, time
from collections import Counter
from dataclasses import replace
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from rules import line_health as lh
from rules.impact import ImpactResult

from .. import downtime as downtime_api
from ..db import tenant_db
from ..deps import require
from .reports import get_company_namer
from ..reports.impact import pilot_impact
from ..reports.line_health import (
    LineTooLarge, ResultRow, build_pilot_report, gather_line, health_filename, line_context, orders_in,
    render_health_pdf, render_health_xlsx, render_pilot_pdf,
)

router = APIRouter(tags=["pilot"])

PDF = "application/pdf"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_LABELS = 5000
READ_ONLY = "Read-only: we read this file and never write anything back to your systems."


def get_pilot_today() -> date:
    """Today in UTC (overridden in tests so reports and their bytes are stable)."""
    return datetime.now(timezone.utc).date()


def _store():
    from store import pilot

    return pilot


def _plans():
    from store import plans

    return plans


# A confirmed tracker result (kind, unit) is evidence for this pilot-plan success criterion (rules.pricing.CRITERIA).
RESULT_CRITERIA: dict[tuple[str, str], str] = {
    ("parts_found", "parts"): "discontinued_no_spare",
    ("stop_avoided", "hours"): "stop_hours_avoided",
}
MAX_PLANS = 500
#: Goal doc (Q1 2027): the 30 days before the pilot against the 30 days of the pilot, on the same line.
BASELINE_DAYS = 30


def _integrator(s: Any, plant_id: UUID) -> Optional[str]:
    """The plant's system integrator when it was referred (brief 115), for the co-branded line health report."""
    ref = _plans().get_referral(s, plant_id)
    return ref.integrator if ref is not None else None


def _line_pilot_plans(s: Any, line_id: UUID) -> list[Any]:
    import store

    plant_id = store.lines.get(s, line_id).plant_id
    out, cursor = [], None
    while len(out) < MAX_PLANS:
        page = _plans().list_plans(s, plant_id=plant_id, cursor=cursor, limit=200)
        out += [p for p in page.items if p.kind == "pilot" and p.status == "active" and p.line_id == line_id]
        cursor = page.next_cursor
        if not cursor:
            break
    return out


def _post_to_plan(s: Any, pilot_id: UUID, result: Any) -> None:
    """Brief 107's tracker fills in brief 115's success criteria: a confirmed result is added as evidence to the
    matching criterion of the line's active pilot plan, with the total of the confirmed results of that kind as
    the observed value. Whether the criterion is met stays a person's call on the plan page."""
    key = RESULT_CRITERIA.get((result.kind, result.unit))
    if key is None:
        return
    st = _store()
    p = st.get_pilot(s, pilot_id)
    total = sum(r.value for r in st.list_results(s, pilot_id, confirmed_only=True)
                if (r.kind, r.unit) == (result.kind, result.unit))
    for plan in _line_pilot_plans(s, p.line_id):
        if any(c.criterion == key for c in _plans().criteria(s, plan.id)):
            _plans().add_evidence(s, plan.id, key, text=f"Pilot tracker, confirmed result: {result.summary}",
                                  value=float(total), ref=f"pilot_result:{result.id}")


# ---- schemas --------------------------------------------------------------------------------

CardKey = Literal["plc", "robot_hmi", "manuals", "spares", "work_orders"]
ResultKind = Literal["parts_found", "stop_avoided", "downtime_reduced", "repeat_fault_fixed", "knowledge_added",
                     "other"]
Unit = Literal["parts", "hours", "faults", "machines", "usd", "count"]

CARDS: dict[str, dict[str, str]] = {
    "plc": {"reads": "Controller, I/O modules, network cards and firmware from the PLC project "
                     "(.L5X, AutomationML, GX Works CSV).", "accepts": ".L5X .aml .csv"},
    "robot_hmi": {"reads": "Robot programs and alarm logs (FANUC .LS, ABB RAPID) and HMI alarm lists "
                           "(FactoryTalk, WinCC, Weintek, Pro-face).", "accepts": ".LS .mod .csv"},
    "manuals": {"reads": "OEM manuals (PDF): spare parts lists and fault codes with their page, for a person to "
                         "confirm.", "accepts": ".pdf"},
    "spares": {"reads": "Storeroom list: part number, quantity on hand and bin.", "accepts": ".csv .xlsx"},
    "work_orders": {"reads": "CMMS work-order export (Maximo, SAP PM, Fiix or any CSV): asset, dates, failure code "
                             "and downtime.", "accepts": ".csv"},
}


class CardLayout(BaseModel):
    key: CardKey
    label: str
    reads: str
    accepts: str
    never_writes: str = READ_ONLY


class PilotLayout(BaseModel):
    cards: list[CardLayout]
    default_cost_per_hour: float
    default_cost_source: str
    window_days: int
    result_kinds: list[ResultKind]
    units: list[Unit]
    headline_templates: dict[str, str]


class KpiOut(BaseModel):
    since: date
    until: date
    failures: int
    downtime_hours: float
    mttr_hours: Optional[float]
    repeat_faults: int


class PilotOut(BaseModel):
    id: UUID
    line_id: UUID
    start_date: date
    goals: list[str]
    baseline: dict[str, Any]
    cost_per_hour: float
    cost_source: str
    status: Literal["active", "closed"]
    created_at: datetime
    updated_at: datetime


class PilotPage(BaseModel):
    items: list[PilotOut]
    next_cursor: Optional[str] = None


class PilotIn(BaseModel):
    start_date: Optional[date] = None
    goals: list[str] = Field(default_factory=list, max_length=10)
    cost_per_hour: float = Field(default=lh.DEFAULT_COST_PER_HOUR, ge=0, le=10_000_000)
    cost_source: str = Field(default=lh.DEFAULT_COST_SOURCE, min_length=1, max_length=500)
    capture_baseline: bool = True


class PilotPatch(BaseModel):
    start_date: Optional[date] = None
    goals: Optional[list[str]] = Field(default=None, max_length=10)
    cost_per_hour: Optional[float] = Field(default=None, ge=0, le=10_000_000)
    cost_source: Optional[str] = Field(default=None, min_length=1, max_length=500)
    status: Optional[Literal["active", "closed"]] = None


class PilotCardOut(BaseModel):
    key: CardKey
    label: str
    done: bool
    count: int
    detail: str
    reads: str
    accepts: str
    never_writes: str = READ_ONLY


class OnboardingOut(BaseModel):
    line_id: UUID
    line: str
    plant_id: UUID
    plant: str
    machines: int
    pilot: Optional[PilotOut]
    cost_per_hour: float
    cost_source: str
    cost_is_default: bool
    cards: list[PilotCardOut]
    done: int
    missing: list[CardKey]
    ready_for_report: bool


class PilotReviewItemOut(BaseModel):
    kind: Literal["machine", "part"]
    ref: str
    label: str
    detail: str
    count: int
    impact_hours: float
    impact_cost: int
    machine_id: Optional[UUID]
    target: Literal["work_orders", "review"]


class ReviewQueueOut(BaseModel):
    line_id: UUID
    cost_per_hour: float
    items: list[PilotReviewItemOut]


class ObsoletePartOut(BaseModel):
    device_id: str
    machine_id: str
    machine: str
    device_name: str
    catalog_number: str
    lifecycle_status: Literal["discontinued", "end_of_life"]
    lifecycle_source: Optional[str]
    spares_on_shelf: Optional[int]
    evidence: list[str]


class ObsoleteOut(BaseModel):
    installed: int
    no_spare: Optional[int]
    spares_checked: bool
    unknown: int
    rows: list[ObsoletePartOut]
    evidence: list[str]
    no_spare_evidence: list[str]
    unknown_evidence: list[str]


class RepeatFaultOut(BaseModel):
    machine_id: Optional[str]
    machine: str
    fault: str
    by: Literal["failure_code", "description"]
    occurrences: int
    hours_lost: float
    cost: int
    without_downtime: int
    first_opened: date
    last_opened: date
    evidence: list[str]


class FaultsOut(BaseModel):
    window_days: int
    since: date
    until: date
    failures: int
    rows: list[RepeatFaultOut]
    total_hours: float
    total_cost: int
    evidence: list[str]


class PmGapOut(BaseModel):
    machine_id: str
    machine: str
    failures: int
    hours_lost: float
    evidence: list[str]


class KnowledgeGapOut(BaseModel):
    machine_id: str
    machine: str
    missing: list[Literal["manual", "fault_codes"]]
    evidence: list[str]


class HeadlineOut(BaseModel):
    template_id: str
    text: str
    values: dict[str, Any]


class LineHealthOut(BaseModel):
    line_id: UUID
    line: str
    plant: str
    as_of: date
    cost_per_hour: float
    cost_source: str
    machines: int
    obsolete: ObsoleteOut
    faults: FaultsOut
    pm_gaps: list[PmGapOut]
    knowledge_gaps: list[KnowledgeGapOut]
    kpis: KpiOut
    downtime: Optional[downtime_api.DowntimeOut] = Field(
        default=None, description="The line's downtime over the report's days (rules.downtime). The tables count work orders alone")
    headline: HeadlineOut
    missing: list[CardKey]
    method: list[str]
    method_version: str
    labels: dict[str, str]          # evidence id -> what a person recognises (WO number, machine / device)
    pdf_filename: str
    xlsx_filename: str


class ResultIn(BaseModel):
    kind: ResultKind
    value: float = Field(ge=0, lt=1e12)
    unit: Unit
    summary: str = Field(min_length=1, max_length=300)
    evidence_ids: list[str] = Field(default_factory=list, max_length=200)


class ResultOut(BaseModel):
    id: UUID
    pilot_id: UUID
    kind: ResultKind
    value: float
    unit: Unit
    summary: str
    evidence_ids: list[str]
    created_at: datetime
    confirmed: bool
    confirmed_by: Optional[UUID]
    confirmed_at: Optional[datetime]


class KpiCompareOut(BaseModel):
    key: str
    label: str
    baseline: Optional[float]
    now: Optional[float]
    change: Optional[float]


class TrackerOut(BaseModel):
    now_source: Optional[str] = Field(default=None, description="stop_log | work_orders | none")
    source_note: Optional[str] = None
    pilot: PilotOut
    line: str
    plant: str
    as_of: date
    now: KpiOut
    compare: list[KpiCompareOut]
    downtime_cost_change: Optional[int] = Field(
        description="Minus the value recovered per month (rules.impact dollars); null without a comparison")
    impact: ImpactResult = Field(description="rules.impact: the baseline and pilot windows, every number with "
                                             "its formula, and the comparability checks")
    results: list[ResultOut]
    confirmed: int
    waiting: int
    report_filename: str


# ---- mapping --------------------------------------------------------------------------------

def _pilot_out(p: Any) -> PilotOut:
    return PilotOut(id=p.id, line_id=p.line_id, start_date=p.start_date, goals=p.goals, baseline=p.baseline,
                    cost_per_hour=p.cost_per_hour, cost_source=p.cost_source, status=p.status,
                    created_at=p.created_at, updated_at=p.updated_at)


def _result_out(r: Any) -> ResultOut:
    return ResultOut(id=r.id, pilot_id=r.pilot_id, kind=r.kind, value=r.value, unit=r.unit, summary=r.summary,
                     evidence_ids=r.evidence_ids, created_at=r.created_at, confirmed=r.confirmed,
                     confirmed_by=r.confirmed_by, confirmed_at=r.confirmed_at)


def _kpi_out(k: lh.Kpis) -> KpiOut:
    return KpiOut(since=k.since, until=k.until, failures=k.failures, downtime_hours=k.downtime_hours,
                  mttr_hours=k.mttr_hours, repeat_faults=k.repeat_faults)


def _kpis_of(s: Any, line_id: UUID, since: date, until: date, prefer: Optional[str] = None) -> tuple[lh.Kpis, str]:
    """A pilot's KPIs for [since, until] (whole UTC days), counted from the source ``rules.downtime`` picks;
    ``prefer`` keeps the baseline's. Returns the KPIs and that source."""
    from rules import downtime as rule
    from store import downtime as read

    start = datetime.combine(since, time.min, timezone.utc)
    end = datetime.combine(until + timedelta(days=1), time.min, timezone.utc)
    records = read.line_records(s, line_id, start, end)
    d = rule.choose(records, start, end, prefer=prefer)
    k = lh.compute_kpis(orders_in(s, line_id, since, until), since=since, until=until)
    repeat = k.repeat_faults
    if d.source == rule.STOP_LOG:
        # the same meaning as on work orders: (machine, reason) pairs that happened REPEAT_MIN times or more
        pairs = Counter((x.machine_id, (x.reason_code or x.reason_text or "").strip().upper())
                        for x in d.records if x.machine_id and (x.reason_code or x.reason_text))
        repeat = sum(1 for n in pairs.values() if n >= lh.REPEAT_MIN)
    return replace(k, failures=d.stops, downtime_hours=round(d.minutes / 60, 2),
                   mttr_hours=None if d.mttr_minutes is None else round(d.mttr_minutes / 60, 2),
                   repeat_faults=repeat, evidence=k.evidence if d.source == rule.WORK_ORDERS else ()), d.source


def _baseline_from(s: Any, line_id: UUID, start: date, captured: date) -> dict[str, Any]:
    """KPIs of the 30 days before the pilot started (``BASELINE_DAYS``), with the source they were counted from."""
    until = start - timedelta(days=1)
    since = start - timedelta(days=BASELINE_DAYS)
    k, source = _kpis_of(s, line_id, since, until)
    return {"downtime_hours": k.downtime_hours, "mttr_hours": k.mttr_hours, "repeat_faults": k.repeat_faults,
            "failures": k.failures, "since": since.isoformat(), "until": until.isoformat(),
            "captured_at": captured.isoformat(), "source": source}


def _detail(key: str, c: Any) -> tuple[int, str]:
    if key == "plc":
        return c.plc_devices, f"{c.plc_devices} devices from {c.plc_files} PLC file(s)"
    if key == "robot_hmi":
        return c.robot_files + c.hmi_alarms, f"{c.robot_files} robot file(s), {c.hmi_alarms} HMI alarms"
    if key == "manuals":
        return c.manuals, f"{c.manuals} manual(s) on this line's machines"
    if key == "spares":
        return c.spare_items, f"{c.spare_items} storeroom rows in {c.storerooms} storeroom(s) of the plant"
    return c.work_orders, (f"{c.work_orders} work orders on this line's machines; "
                           f"{c.unmatched_work_orders} not matched to any machine yet")


# ---- routes ---------------------------------------------------------------------------------

@router.get("/pilot/layout", response_model=PilotLayout)
def pilot_layout(principal=Depends(require("plant:read"))) -> PilotLayout:
    return PilotLayout(
        cards=[CardLayout(key=k, label=lh.INPUT_LABELS[k], **CARDS[k]) for k in lh.INPUTS],
        default_cost_per_hour=lh.DEFAULT_COST_PER_HOUR, default_cost_source=lh.DEFAULT_COST_SOURCE,
        window_days=lh.WINDOW_DAYS, result_kinds=list(_store().RESULT_KINDS), units=list(_store().UNITS),
        headline_templates=dict(lh.HEADLINE_TEMPLATES))


@router.get("/lines/{line_id}/onboarding", response_model=OnboardingOut)
def onboarding(line_id: UUID, principal=Depends(require("plant:read"))) -> OnboardingOut:
    from ..reports.line_health import provided

    with tenant_db(principal) as s:
        ctx = line_context(s, line_id)
        c = _store().onboarding_counts(s, ctx.line_id)
    have = provided(c)
    cards = []
    for k in lh.INPUTS:
        n, detail = _detail(k, c)
        cards.append(PilotCardOut(key=k, label=lh.INPUT_LABELS[k], done=k in have, count=n, detail=detail, **CARDS[k]))
    return OnboardingOut(
        line_id=ctx.line_id, line=ctx.line, plant_id=ctx.plant_id, plant=ctx.plant, machines=c.machines,
        pilot=_pilot_out(ctx.pilot) if ctx.pilot else None, cost_per_hour=ctx.cost_per_hour,
        cost_source=ctx.cost_source, cost_is_default=ctx.pilot is None, cards=cards, done=len(have),
        missing=[k for k in lh.INPUTS if k not in have], ready_for_report=bool({"plc", "work_orders"} & have))


@router.post("/lines/{line_id}/pilot", status_code=201, response_model=PilotOut)
def start_pilot(line_id: UUID, body: PilotIn, principal=Depends(require("plant:write")),
                today: date = Depends(get_pilot_today)) -> PilotOut:
    start = body.start_date or today
    with tenant_db(principal) as s:
        ctx = line_context(s, line_id)
        baseline = _baseline_from(s, ctx.line_id, start, today) if body.capture_baseline else {}
        p = _store().create_pilot(s, ctx.line_id, start_date=start, cost_per_hour=body.cost_per_hour,
                                  cost_source=body.cost_source, goals=body.goals, baseline=baseline)
    return _pilot_out(p)


@router.get("/lines/{line_id}/pilot", response_model=PilotOut)
def line_pilot(line_id: UUID, principal=Depends(require("plant:read"))) -> PilotOut:
    with tenant_db(principal) as s:
        ctx = line_context(s, line_id)
    if ctx.pilot is None:
        raise HTTPException(404, "This line has no pilot yet")
    return _pilot_out(ctx.pilot)


@router.get("/pilots", response_model=PilotPage)
def list_pilots(cursor: Optional[str] = None, limit: int = Query(50, ge=1, le=200),
                principal=Depends(require("plant:read"))) -> PilotPage:
    with tenant_db(principal) as s:
        page = _store().list_pilots(s, cursor=cursor, limit=limit)
    return PilotPage(items=[_pilot_out(p) for p in page.items], next_cursor=page.next_cursor)


@router.patch("/pilots/{pilot_id}", response_model=PilotOut)
def update_pilot(pilot_id: UUID, body: PilotPatch, principal=Depends(require("plant:write"))) -> PilotOut:
    with tenant_db(principal) as s:
        p = _store().update_pilot(s, pilot_id, start_date=body.start_date, goals=body.goals,
                                  cost_per_hour=body.cost_per_hour, cost_source=body.cost_source, status=body.status)
    return _pilot_out(p)


@router.post("/pilots/{pilot_id}/baseline", response_model=PilotOut)
def capture_baseline(pilot_id: UUID, principal=Depends(require("plant:write")),
                     today: date = Depends(get_pilot_today)) -> PilotOut:
    st = _store()
    with tenant_db(principal) as s:
        p = st.get_pilot(s, pilot_id)
        p = st.set_baseline(s, p.id, _baseline_from(s, p.line_id, p.start_date, today))
    return _pilot_out(p)


@router.get("/lines/{line_id}/review-queue", response_model=ReviewQueueOut)
def review_queue(line_id: UUID, principal=Depends(require("plant:read")),
                 today: date = Depends(get_pilot_today)) -> ReviewQueueOut:
    since = datetime.combine(today - timedelta(days=lh.WINDOW_DAYS), datetime.min.time(), tzinfo=timezone.utc)
    with tenant_db(principal) as s:
        ctx = line_context(s, line_id)
        items = _store().review_queue(s, ctx.line_id, since=since)
    rate = ctx.cost_per_hour
    out = [PilotReviewItemOut(kind=i.kind, ref=i.ref, label=i.label, detail=i.detail, count=i.count,
                         impact_hours=round(i.impact_minutes / 60.0, 2),
                         impact_cost=int(round(i.impact_minutes / 60.0 * rate)), machine_id=i.machine_id,
                         target=i.target) for i in items]
    return ReviewQueueOut(line_id=ctx.line_id, cost_per_hour=rate, items=out)


def _cited(report: lh.LineHealth) -> set[str]:
    o = report.obsolete
    ev = set(o.evidence) | set(o.unknown_evidence) | set(report.faults.evidence)
    for g in report.pm_gaps:
        ev |= set(g.evidence)
    for k in report.knowledge_gaps:
        ev |= set(k.evidence)
    return ev


@router.get("/lines/{line_id}/health", response_model=LineHealthOut,
            responses={200: {"content": {PDF: {}, XLSX: {}}}})
def line_health(line_id: UUID, format: Literal["json", "pdf", "xlsx"] = "json",  # noqa: A002
                principal=Depends(require("plant:read")), today: date = Depends(get_pilot_today),
                namer=Depends(get_company_namer)):
    with tenant_db(principal) as s:
        try:
            g = gather_line(s, line_id, as_of=today)
        except LineTooLarge as exc:
            raise HTTPException(413, str(exc)) from None
        integrator = _integrator(s, g.ctx.plant_id) if format != "json" else None
        since = today - timedelta(days=lh.WINDOW_DAYS)
        down = downtime_api.of_line(s, line_id, datetime.combine(since, time.min, timezone.utc),
                                    datetime.combine(today + timedelta(days=1), time.min, timezone.utc))
    report = lh.line_health(g.inputs)
    note = _downtime_note(down, since, today)
    pdf_name = health_filename(g.ctx.plant, g.ctx.line, today, "pdf")
    xlsx_name = health_filename(g.ctx.plant, g.ctx.line, today, "xlsx")
    if format == "pdf":
        body = render_health_pdf(report, plant=g.ctx.plant, company=namer(principal), labels=g.labels,
                                 integrator=integrator, downtime_note=note)
        return Response(body, media_type=PDF, headers={"Content-Disposition": f'attachment; filename="{pdf_name}"'})
    if format == "xlsx":
        body = render_health_xlsx(report, plant=g.ctx.plant, company=namer(principal), labels=g.labels,
                                  integrator=integrator, downtime_note=note)
        return Response(body, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{xlsx_name}"'})
    cited = sorted(_cited(report))[:MAX_LABELS]
    return LineHealthOut(line_id=g.ctx.line_id, plant=g.ctx.plant, **report.to_dict(),
                         labels={e: g.labels[e] for e in cited if e in g.labels},
                         pdf_filename=pdf_name, xlsx_filename=xlsx_name,
                         downtime=None if down.source == "none" else downtime_api.out(down))


def _downtime_note(down: Any, since: date, until: date) -> Optional[str]:
    """The line health report's headline downtime, beside tables that count work orders alone."""
    from rules.downtime import source_words

    if down.source == "none":
        return None
    return (f"Line downtime, {since.isoformat()} to {until.isoformat()}: {lh.format_hours(round(down.minutes / 60, 2))} "
            f"hours in {down.stops} stops, {source_words([down.source])}. The tables below count work orders alone.")


def _source_note(baseline: dict[str, Any], now_source: str) -> Optional[str]:
    from rules.downtime import source_words

    was = (baseline or {}).get("source")
    if not was or "none" in (was, now_source) or was == now_source:
        return None
    return (f"The source changed: the baseline was counted {source_words([was])}, now {source_words([now_source])}. "
            "Nothing is converted.")


def _tracker(s: Any, pilot_id: UUID, today: date) -> tuple[Any, Any, list, lh.Kpis, ImpactResult]:
    st = _store()
    p = st.get_pilot(s, pilot_id)
    ctx = line_context(s, p.line_id)
    # "now" is the pilot's own days (at most the window): it must not overlap the baseline before the start
    since = max(today - timedelta(days=lh.WINDOW_DAYS), p.start_date)
    now, now_source = _kpis_of(s, p.line_id, since, today, prefer=(getattr(p, "baseline", None) or {}).get("source"))
    imp = pilot_impact(s, p.line_id, start=p.start_date, as_of=today, cost_per_hour=p.cost_per_hour,
                       cost_source=p.cost_source)
    return p, ctx, st.list_results(s, p.id), now, imp, now_source


def _rows(results: list) -> tuple[ResultRow, ...]:
    return tuple(ResultRow(kind=r.kind, value=r.value, unit=r.unit, summary=r.summary, confirmed=r.confirmed,
                           confirmed_on=r.confirmed_at.date() if r.confirmed_at else None,
                           evidence=tuple(r.evidence_ids)) for r in results)


@router.get("/pilots/{pilot_id}/tracker", response_model=TrackerOut)
def tracker(pilot_id: UUID, principal=Depends(require("plant:read")),
            today: date = Depends(get_pilot_today)) -> TrackerOut:
    with tenant_db(principal) as s:
        p, ctx, results, now, imp, now_source = _tracker(s, pilot_id, today)
    rep = build_pilot_report(line=ctx.line, plant=ctx.plant, company="", start_date=p.start_date, goals=p.goals,
                             cost_per_hour=p.cost_per_hour, cost_source=p.cost_source, baseline=p.baseline, now=now,
                             results=_rows(results), headline="", report_date=today, impact=imp)
    confirmed = sum(1 for r in results if r.confirmed)
    return TrackerOut(
        pilot=_pilot_out(p), line=ctx.line, plant=ctx.plant, as_of=today, now=_kpi_out(now),
        now_source=now_source, source_note=_source_note(p.baseline, now_source),
        compare=[KpiCompareOut(key=k.key, label=k.label, baseline=k.baseline, now=k.now, change=k.change)
                 for k in rep.kpis],
        downtime_cost_change=rep.downtime_cost_change, impact=imp, results=[_result_out(r) for r in results],
        confirmed=confirmed, waiting=len(results) - confirmed,
        report_filename=health_filename(ctx.plant, ctx.line, today, "pdf", kind="pilot"))


@router.post("/pilots/{pilot_id}/results", status_code=201, response_model=ResultOut)
def add_result(pilot_id: UUID, body: ResultIn, principal=Depends(require("plant:write"))) -> ResultOut:
    with tenant_db(principal) as s:
        r = _store().add_result(s, pilot_id, kind=body.kind, value=body.value, unit=body.unit, summary=body.summary,
                                evidence_ids=body.evidence_ids)
    return _result_out(r)


@router.post("/pilot-results/{result_id}/confirm", response_model=ResultOut)
def confirm_result(result_id: UUID, principal=Depends(require("review:write"))) -> ResultOut:
    with tenant_db(principal) as s:
        r = _store().confirm_result(s, result_id)
        _post_to_plan(s, r.pilot_id, r)
    return _result_out(r)


@router.delete("/pilot-results/{result_id}", status_code=204)
def withdraw_result(result_id: UUID, principal=Depends(require("plant:write"))) -> Response:
    with tenant_db(principal) as s:
        _store().delete_result(s, result_id)
    return Response(status_code=204)


def _live_check_lines(s: Any, line_id: UUID, started: date, today: date) -> tuple[str, ...]:
    """The report's "our live numbers beside theirs" sentences (brief 369): the pilot's shifts, the last 92 days."""
    from .kpi_check import LIVE_MAX_DAYS, compare_line, report_lines

    end = datetime.combine(today + timedelta(days=1), time.min, timezone.utc)
    start = max(datetime.combine(started, time.min, timezone.utc), end - timedelta(days=LIVE_MAX_DAYS))
    if start >= end:
        return ()
    return report_lines(compare_line(s, line_id, start, end, now=min(end, datetime.now(timezone.utc))))


@router.get("/pilots/{pilot_id}/report.pdf", response_class=Response, responses={200: {"content": {PDF: {}}}})
def pilot_report(pilot_id: UUID, principal=Depends(require("plant:read")),
                 today: date = Depends(get_pilot_today), namer=Depends(get_company_namer)) -> Response:
    with tenant_db(principal) as s:
        p, ctx, results, now, imp, _ = _tracker(s, pilot_id, today)
        try:
            g = gather_line(s, p.line_id, as_of=today)
        except LineTooLarge as exc:
            raise HTTPException(413, str(exc)) from None
        live = _live_check_lines(s, p.line_id, p.start_date, today)
    headline = lh.line_health(g.inputs).headline.text
    rep = build_pilot_report(line=ctx.line, plant=ctx.plant, company=namer(principal), start_date=p.start_date,
                             goals=p.goals, cost_per_hour=p.cost_per_hour, cost_source=p.cost_source,
                             baseline=p.baseline, now=now, results=_rows(results), headline=headline,
                             report_date=today, impact=imp)
    name = health_filename(ctx.plant, ctx.line, today, "pdf", kind="pilot")
    rep = replace(rep, live_check=live or None)
    return Response(render_pilot_pdf(rep), media_type=PDF,
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


__all__ = ["get_pilot_today", "router"]

# Old names, kept for imports (OpenAPI uses the prefixed names).
CardOut = PilotCardOut
ReviewItemOut = PilotReviewItemOut
