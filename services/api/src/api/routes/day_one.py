"""Day-one report (brief 118): results from the plant's messy CMMS export, as it is, in one upload.

POST   /lines/{id}/day-one                one upload: the CMMS work-order export and / or the spares sheet
                                          (CSV or XLSX, as exported: junk rows, merged cells, mixed dates and
                                          units, free-text machine names). Returns the day-one report: parts with
                                          no spare, top repeat faults with hours and cost, machine names matched
                                          (applied and to review, biggest impact first), suggested failure codes,
                                          how much history there is, and what more data would add. Every number
                                          cites file rows. Missing data never blocks it. Suggested failure codes
                                          are recorded as suggestions (they apply only once a person confirms).
GET    /lines/{id}/machine-aliases        names a person confirmed for this line's machines
POST   /lines/{id}/machine-aliases        a person confirms "Rbt 4 cell" is Robot 4 (reused on every upload)
DELETE /machine-aliases/{id}              withdraw an alias
GET    /failure-codes                     the tenant's failure-code map (?source=suggested|confirmed)
POST   /failure-codes                     a person adds a confirmed entry (pattern -> code)
POST   /failure-codes/{id}/confirm        a person confirms a suggestion (optionally with their own code)
DELETE /failure-codes/{id}                remove an entry

The uploaded files are read in memory and not kept. Numbers come from ``rules.line_health`` and
``rules.repeat_faults`` (deterministic, no AI); matching from ``parser.messy``. Read-only toward PLCs,
robots, HMIs, MES and CMMS: nothing is written back to any plant system.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from dataclasses import replace as dc_replace
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Mapping, Optional, Sequence
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile
from parser import match_installed_base
from parser.messy import (
    MAX_BYTES, MachineRef, MessyLimitError, MessySpares, MessyWorkOrders, NameMatch, match_machine_names,
    read_messy_spares, read_messy_work_orders, review_list,
)
from pydantic import BaseModel, Field
from rules import line_health as lh
from rules import repeat_faults as rf

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["day-one"])

MAX_ISSUES = 50
MAX_REVIEW = 25
MAX_LABELS = 5000
METHOD_VERSION = "day-one-2026-12"


def get_day_one_today() -> date:
    """Today in UTC (overridden in tests so reports are stable)."""
    return datetime.now(timezone.utc).date()


def _fc():
    from store import failure_codes

    return failure_codes


# ---- what more data would add: fixed sentences ---------------------------------------------------------

MORE_DATA: dict[str, str] = {
    "work_orders": "A CMMS work-order export (any CSV or XLSX, as it is) would show the repeat faults with "
                   "hours and cost.",
    "downtime_column": "The work-order export has no downtime column: repeat faults are counted, but their "
                       "hours and cost read 0. An export with downtime would price them.",
    "downtime_rows": "{n} failure work {orders_word} in the window {has} no downtime recorded and {count} 0 hours.",
    "plc": "A PLC project (.L5X, AutomationML, GX Works CSV) would list the installed parts and which are "
           "discontinued.",
    "lifecycle": "{n} installed {parts_word} {has} no lifecycle record yet; they are listed apart, never "
                 "counted as safe.",
    "spares": "A spares sheet (any CSV or XLSX) would show which discontinued parts have no spare on the shelf.",
    "spares_qty": "{n} spares {rows_word} {has} no quantity and {count} not counted as spares on the shelf.",
    "machines": "{n} machine {names_word} from the CMMS {need} a person to say which machine {it} {verb}; "
                "{orders} work {orders_word} wait on {them}.",
    "history": "The export covers {days} days before {as_of}. An export from {since} on would complete the "
               "{window}-day baseline.",
    "failure_codes": "Confirm {n} suggested failure {codes_word} so the same faults group the same way every "
                     "time.",
    "manuals": "OEM manuals would add fault codes and spare-parts lists to the machines.",
    "robot_hmi": "Robot and HMI backups would add alarm history to the repeat faults.",
}


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


# ---- the pure builder ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class DayOne:
    report: lh.LineHealth
    matches: list[NameMatch]
    review: list[NameMatch]
    suggestions: list[rf.CodeSuggestion]
    more_data: list[tuple[str, str]]
    labels: dict[str, str]
    spare_rows: dict[str, list[str]]                  # device id -> spares evidence ids
    issues: list[dict[str, Any]]
    files: dict[str, Optional[dict[str, Any]]]
    as_of: date
    method: list[str] = field(default_factory=list)


def _wo_id(row: int) -> str:
    return f"r{row}"


def build_day_one(*, line: str, as_of: date, cost_per_hour: float, cost_source: str,
                  machines: Sequence[lh.MachineIn], parts: Sequence[lh.PartIn], devices: Mapping[str, Any],
                  provided: frozenset, orders: Optional[MessyWorkOrders] = None,
                  spares: Optional[MessySpares] = None, aliases: Mapping[str, str] | None = None,
                  code_map: Sequence[tuple[str, str]] = (), labels: Mapping[str, str] | None = None,
                  stored_orders: Sequence[lh.WorkOrderIn] = ()) -> DayOne:
    """The day-one report from what the line has and what was just uploaded. Pure: no I/O, no clock.

    ``parts``: installed parts with their lifecycle (from the line's PLC projects). ``devices``: device id ->
    ``parser.Device`` for spare matching. ``spares``: an uploaded spares sheet; when given, it is the shelf
    (``parser.match_installed_base``, exact spares only), otherwise ``PartIn.spares_on_shelf`` is used as is.
    ``stored_orders``: the line's work orders already imported, used when no export is uploaded.
    """
    labels = dict(labels or {})
    since = as_of - timedelta(days=lh.WINDOW_DAYS)

    # 1. spares: the uploaded sheet is the shelf
    spare_rows: dict[str, list[str]] = {}
    parts = list(parts)
    if spares is not None:
        items = spares.storeroom_items()
        rows_by_cat: dict[str, list[str]] = defaultdict(list)
        for it in spares.items:
            ev = f"spares:r{it.source_row}"
            rows_by_cat[it.catalog_number].append(ev)
            qty = "unknown qty" if it.qty_on_hand is None else f"qty {it.qty_on_hand}"
            labels[ev] = f"{spares.filename} row {it.source_row} ({it.raw_catalog_number}, {qty})"
        ids = [p.device_id for p in parts if p.device_id in devices]
        matched = dict(zip(ids, match_installed_base([devices[i] for i in ids], items))) if ids else {}
        new_parts = []
        for p in parts:
            m = matched.get(p.device_id)
            on_shelf = m.qty_available if m is not None and m.match_type == "exact" else 0
            spare_rows[p.device_id] = sorted(rows_by_cat.get(p.catalog_number, []))
            new_parts.append(dc_replace(p, spares_on_shelf=on_shelf))
        parts = new_parts
        provided = provided | {"spares"}

    # 2. work orders: free-text machine names matched (confirmed aliases first)
    wos: list[lh.WorkOrderIn] = [] if orders is not None else list(stored_orders)
    matches: list[NameMatch] = []
    if orders is not None:
        rows, minutes = Counter(), Counter()
        for o in orders.orders:
            if o.asset:
                rows[o.asset] += 1
                if o.is_failure and o.opened_at.date() >= since:
                    minutes[o.asset] += o.downtime_minutes or 0
        refs = [MachineRef(m.id, m.name) for m in machines]
        matches = match_machine_names(rows, refs, aliases=aliases or {}, rows=rows, impact_minutes=minutes)
        by_raw = {m.raw: m for m in matches}
        for o in orders.orders:
            nm = by_raw.get(o.asset) if o.asset else None
            applied = nm is not None and nm.applied
            wos.append(lh.WorkOrderIn(
                id=_wo_id(o.source_row), machine_id=nm.machine_id if applied else None,
                machine=nm.machine if applied else o.asset, opened_at=o.opened_at, closed_at=o.closed_at,
                failure_code=o.failure_code, description=o.description, downtime_minutes=o.downtime_minutes,
                type=o.type, part_refs=o.part_refs))
            labels[f"work_order:{_wo_id(o.source_row)}"] = f"{orders.filename} row {o.source_row}, WO {o.external_id}"
        if orders.orders:
            provided = provided | {"work_orders"}

    history_from = min((o.opened_at.date() for o in orders.orders), default=None) if orders else None
    cmap = tuple(rf.CodeMapEntry(p, c) for p, c in code_map)
    report = lh.line_health(lh.LineHealthInputs(
        line=line, machines=tuple(machines), parts=tuple(parts), work_orders=tuple(wos),
        cost_per_hour=cost_per_hour, cost_source=cost_source, as_of=as_of, provided=frozenset(provided),
        fault_map=cmap, history_from=history_from))

    # 3. failure-code suggestions from the repeat description groups in the window
    fails = [w for w in wos if w.is_failure and since <= w.opened_at.date() <= as_of]
    suggestions = rf.suggest_failure_codes(rf.group_orders(fails, code_map=cmap))

    review = review_list(matches, MAX_REVIEW)
    more = _more_data(report, orders, spares, review, suggestions, as_of)
    issues = []
    for name, f in (("work_orders", orders), ("spares", spares)):
        if f is None:
            continue
        for i in f.issues:
            issues.append({"file": f.filename, "kind": name, "row": i.source_row, "field": i.field,
                           "problem": i.problem, "kept": i.kept})
    files = {"work_orders": orders.summary() if orders else None, "spares": spares.summary() if spares else None}
    method = [
        "Files are read as exported: report titles above the header, merged cells, repeated headers, totals and "
        "duplicated rows are skipped and counted; dates are read in the column's own order (day or month "
        "first) and Excel serial dates are converted; downtime units are read per cell (2 hrs, 90 min, 1:30) or "
        "from the column header.",
        f"Machine names are matched with fixed rules (abbreviations, number words, leading zeros). A score of "
        f"0.9 or more with one best machine is applied and listed; anything lower goes to one review list, "
        f"biggest downtime first. Names a person confirmed are reused on every upload.",
        "Failure-code suggestions come from repeat faults grouped by description; they apply only after a "
        "person confirms them.",
        "When a spares sheet is uploaded, it is the shelf: a part has a spare only with an exact match (same "
        "catalog number and series) and a quantity above zero. Unknown quantities are not counted.",
        f"Method version {METHOD_VERSION}. Uploaded files are not kept and nothing is written back to any "
        "plant system.",
    ]
    return DayOne(report=report, matches=matches, review=review, suggestions=suggestions, more_data=more,
                  labels=labels, spare_rows=spare_rows, issues=issues, files=files, as_of=as_of, method=method)


def _more_data(report: lh.LineHealth, orders: Optional[MessyWorkOrders], spares: Optional[MessySpares],
               review: list[NameMatch], suggestions: list[rf.CodeSuggestion], as_of: date) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    has, have = "has", "have"
    if orders is None or not orders.orders:
        out.append(("work_orders", MORE_DATA["work_orders"]))
    else:
        if "downtime" not in orders.columns:
            out.append(("downtime_column", MORE_DATA["downtime_column"]))
        else:
            n = sum(r.without_downtime for r in report.faults.rows)
            if n:
                out.append(("downtime_rows", MORE_DATA["downtime_rows"].format(
                    n=n, orders_word=_plural(n, "order", "orders"), has=has if n == 1 else have,
                    count="counts" if n == 1 else "count")))
        if review:
            n, k = len(review), sum(m.rows for m in review)
            out.append(("machines", MORE_DATA["machines"].format(
                n=n, names_word=_plural(n, "name", "names"), need=_plural(n, "needs", "need"),
                it=_plural(n, "it", "they"), verb=_plural(n, "is", "are"), orders=k,
                orders_word=_plural(k, "order", "orders"), them=_plural(n, "it", "them"))))
        h = report.history
        if h is not None and not h.enough:
            out.append(("history", MORE_DATA["history"].format(
                days=h.days, as_of=as_of.isoformat(), since=(as_of - timedelta(days=lh.WINDOW_DAYS)).isoformat(),
                window=lh.WINDOW_DAYS)))
        if suggestions:
            n = len(suggestions)
            out.append(("failure_codes", MORE_DATA["failure_codes"].format(n=n, codes_word=_plural(n, "code",
                                                                                                    "codes"))))
    if "plc" not in report.missing:
        n = report.obsolete.unknown
        if n:
            out.append(("lifecycle", MORE_DATA["lifecycle"].format(n=n, parts_word=_plural(n, "part", "parts"),
                                                                   has=has if n == 1 else have)))
    else:
        out.append(("plc", MORE_DATA["plc"]))
    if spares is None and "spares" in report.missing:
        out.append(("spares", MORE_DATA["spares"]))
    elif spares is not None:
        n = sum(1 for i in spares.items if i.qty_on_hand is None)
        if n:
            out.append(("spares_qty", MORE_DATA["spares_qty"].format(
                n=n, rows_word=_plural(n, "row", "rows"), has=has if n == 1 else have,
                count="is" if n == 1 else "are")))
    for k in ("manuals", "robot_hmi"):
        if k in report.missing:
            out.append((k, MORE_DATA[k]))
    return out


# ---- schemas --------------------------------------------------------------------------------------------

class CandidateOut(BaseModel):
    machine_id: str
    machine: str
    score: float


class NameMatchOut(BaseModel):
    raw: str
    normalised: str
    status: Literal["alias", "auto", "review", "none"]
    machine_id: Optional[str]
    machine: Optional[str]
    score: float
    candidates: list[CandidateOut]
    rows: int
    impact_hours: float
    impact_cost: int


class DayOnePartOut(BaseModel):
    device_id: str
    machine_id: str
    machine: str
    device_name: str
    catalog_number: str
    lifecycle_status: Literal["discontinued", "end_of_life"]
    lifecycle_source: Optional[str]
    spares_on_shelf: Optional[int]
    evidence: list[str]
    spare_evidence: list[str]


class DayOnePartsOut(BaseModel):
    checked: bool
    installed: int
    no_spare: Optional[int]
    unknown: int
    rows: list[DayOnePartOut]
    no_spare_evidence: list[str]


class DayOneFaultOut(BaseModel):
    machine_id: Optional[str]
    machine: str
    fault: str
    label: str
    basis: Literal["failure_code", "fault_code_in_text", "failure_code_map", "description"]
    occurrences: int
    hours_lost: float
    cost: int
    without_downtime: int
    first_opened: date
    last_opened: date
    parts: list[str]
    suggested_code: Optional[str]
    evidence: list[str]


class DayOneFaultsOut(BaseModel):
    window_days: int
    since: date
    until: date
    failures: int
    rows: list[DayOneFaultOut]
    total_hours: float
    total_cost: int


class DayOneSuggestionOut(BaseModel):
    id: Optional[UUID] = None
    pattern: str
    code: str
    label: str
    occurrences: int
    machines: list[str]
    evidence: list[str]


class DayOneHistoryOut(BaseModel):
    first: date
    days: int
    enough: bool
    template_id: Literal["short", "full", "none"]
    text: str


class DayOneHeadlineOut(BaseModel):
    template_id: str
    text: str


class MoreDataOut(BaseModel):
    key: str
    text: str


class IssueOut(BaseModel):
    file: str
    kind: Literal["work_orders", "spares"]
    row: int
    field: str
    problem: str
    kept: bool


class DayOneOut(BaseModel):
    line_id: UUID
    line: str
    plant: str
    as_of: date
    cost_per_hour: float
    cost_source: str
    headline: DayOneHeadlineOut
    history: Optional[DayOneHistoryOut]
    parts: DayOnePartsOut
    faults: DayOneFaultsOut
    machines_applied: list[NameMatchOut]
    machines_review: list[NameMatchOut]
    suggestions: list[DayOneSuggestionOut]
    more_data: list[MoreDataOut]
    files: dict[str, Optional[dict[str, Any]]]
    issues: list[IssueOut]
    issues_total: int
    missing: list[str]
    labels: dict[str, str]
    method: list[str]
    method_version: str


class AliasIn(BaseModel):
    raw_name: str = Field(min_length=1, max_length=200)
    machine_id: UUID


class AliasOut(BaseModel):
    id: UUID
    line_id: UUID
    machine_id: UUID
    machine: str
    raw_name: str
    normalised: str
    confirmed_by: Optional[UUID]
    created_at: datetime


class AliasPage(BaseModel):
    items: list[AliasOut]
    next_cursor: Optional[str] = None


class FailureCodeIn(BaseModel):
    pattern: str = Field(min_length=1, max_length=300)
    code: str = Field(min_length=1, max_length=40)
    label: Optional[str] = Field(default=None, max_length=200)
    evidence_ids: list[str] = Field(default_factory=list, max_length=200)


class DayOneConfirmIn(BaseModel):
    code: Optional[str] = Field(default=None, min_length=1, max_length=40)
    label: Optional[str] = Field(default=None, max_length=200)


class FailureCodeOut(BaseModel):
    id: UUID
    pattern: str
    code: str
    label: Optional[str]
    source: Literal["suggested", "confirmed"]
    occurrences: int
    evidence_ids: list[str]
    created_at: datetime
    confirmed_by: Optional[UUID]
    confirmed_at: Optional[datetime]


class FailureCodePage(BaseModel):
    items: list[FailureCodeOut]
    next_cursor: Optional[str] = None


# ---- mapping --------------------------------------------------------------------------------------------

def _match_out(m: NameMatch, rate: float) -> NameMatchOut:
    hours = round(m.impact_minutes / 60.0, 2)
    return NameMatchOut(raw=m.raw, normalised=m.normalised, status=m.status, machine_id=m.machine_id,
                        machine=m.machine, score=m.score,
                        candidates=[CandidateOut(machine_id=c.machine_id, machine=c.machine, score=c.score)
                                    for c in m.candidates],
                        rows=m.rows, impact_hours=hours, impact_cost=int(round(hours * rate)))


def day_one_out(d: DayOne, *, line_id: Any, plant: str, saved: Mapping[str, Any] | None = None) -> DayOneOut:
    r = d.report
    o = r.obsolete
    parts = DayOnePartsOut(
        checked=o.spares_checked, installed=o.installed, no_spare=o.no_spare, unknown=o.unknown,
        no_spare_evidence=list(o.no_spare_evidence),
        rows=[DayOnePartOut(device_id=p.device_id, machine_id=p.machine_id, machine=p.machine,
                            device_name=p.device_name, catalog_number=p.catalog_number,
                            lifecycle_status=p.lifecycle_status, lifecycle_source=p.lifecycle_source,
                            spares_on_shelf=p.spares_on_shelf, evidence=list(p.evidence),
                            spare_evidence=d.spare_rows.get(p.device_id, [])) for p in o.rows[:lh.MAX_ROWS]])
    f = r.faults
    faults = DayOneFaultsOut(
        window_days=f.window_days, since=f.since, until=f.until, failures=f.failures, total_hours=f.total_hours,
        total_cost=f.total_cost,
        rows=[DayOneFaultOut(machine_id=x.machine_id, machine=x.machine, fault=x.fault, label=x.label or x.fault,
                             basis=x.basis, occurrences=x.occurrences, hours_lost=x.hours_lost, cost=x.cost,
                             without_downtime=x.without_downtime, first_opened=x.first_opened,
                             last_opened=x.last_opened, parts=list(x.parts), suggested_code=x.suggested_code,
                             evidence=list(x.evidence)) for x in f.rows[:lh.MAX_ROWS]])
    rate = r.cost_per_hour
    saved = saved or {}
    cited: set[str] = set(o.evidence) | set(f.evidence)
    for rows in d.spare_rows.values():
        cited |= set(rows)
    for s in d.suggestions:
        cited |= {f"work_order:{i}" for i in s.order_ids}
    h = r.history
    return DayOneOut(
        line_id=line_id, line=r.line, plant=plant, as_of=r.as_of, cost_per_hour=rate, cost_source=r.cost_source,
        headline=DayOneHeadlineOut(template_id=r.headline.template_id, text=r.headline.text),
        history=DayOneHistoryOut(first=h.first, days=h.days, enough=h.enough, template_id=h.template_id, text=h.text)
        if h else None,
        parts=parts, faults=faults,
        machines_applied=[_match_out(m, rate) for m in d.matches if m.applied],
        machines_review=[_match_out(m, rate) for m in d.review],
        suggestions=[DayOneSuggestionOut(id=saved.get(s.pattern), pattern=s.pattern, code=s.code, label=s.label,
                                   occurrences=s.occurrences, machines=list(s.machines),
                                   evidence=[f"work_order:{i}" for i in s.order_ids]) for s in d.suggestions],
        more_data=[MoreDataOut(key=k, text=t) for k, t in d.more_data],
        files=d.files, issues=[IssueOut(**i) for i in d.issues[:MAX_ISSUES]], issues_total=len(d.issues),
        missing=list(r.missing), labels={e: d.labels[e] for e in sorted(cited)[:MAX_LABELS] if e in d.labels},
        method=list(d.method) + list(r.method), method_version=METHOD_VERSION)


def _alias_out(a: Any) -> AliasOut:
    return AliasOut(id=a.id, line_id=a.line_id, machine_id=a.machine_id, machine=a.machine, raw_name=a.raw_name,
                    normalised=a.normalised, confirmed_by=a.confirmed_by, created_at=a.created_at)


def _code_out(e: Any) -> FailureCodeOut:
    return FailureCodeOut(id=e.id, pattern=e.pattern, code=e.code, label=e.label, source=e.source,
                          occurrences=e.occurrences, evidence_ids=e.evidence_ids, created_at=e.created_at,
                          confirmed_by=e.confirmed_by, confirmed_at=e.confirmed_at)


# ---- routes ---------------------------------------------------------------------------------------------

def _read(f: Optional[UploadFile]) -> Optional[tuple[bytes, str]]:
    if f is None:
        return None
    data = f.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"files above {MAX_BYTES // (1024 * 1024)} MB are not read; split the export")
    return data, (f.filename or "upload")[:200]


def _devices(s: Any, machine_ids: Sequence[Any]) -> dict[str, Any]:
    import store

    from ..reports.line_health.gather import PAGE, _drain

    out = {}
    for mid in machine_ids:
        for d in _drain(lambda c, mid=mid: store.devices.list_by_machine(s, mid, cursor=c, limit=PAGE)):
            out[str(d.id)] = d.device
    return out


@router.post("/lines/{line_id}/day-one", response_model=DayOneOut)
def day_one(line_id: UUID, work_orders: Optional[UploadFile] = File(None), spares: Optional[UploadFile] = File(None),
            principal=Depends(require("ingest:write")), today: date = Depends(get_day_one_today)) -> DayOneOut:
    from ..reports.line_health import LineTooLarge, gather_line

    wo_file, sp_file = _read(work_orders), _read(spares)
    try:
        orders = read_messy_work_orders(*wo_file) if wo_file else None
    except MessyLimitError as exc:
        raise HTTPException(413, str(exc)) from None
    fc = _fc()
    with tenant_db(principal) as s:
        try:
            g = gather_line(s, line_id, as_of=today)
        except LineTooLarge as exc:
            raise HTTPException(413, str(exc)) from None
        ctx = g.ctx
        as_of = ctx.pilot.start_date if ctx.pilot is not None and ctx.pilot.start_date <= today else today
        if as_of != today:
            g = gather_line(s, line_id, as_of=as_of)
        devices = {}
        sp = None
        if sp_file:
            try:
                sp = read_messy_spares(*sp_file, installed=[p.catalog_number for p in g.inputs.parts])
            except MessyLimitError as exc:
                raise HTTPException(413, str(exc)) from None
            devices = _devices(s, [m.id for m in g.inputs.machines])
        aliases = fc.aliases_for_line(s, ctx.line_id)
        code_map = fc.confirmed_map(s)
        provided = frozenset(g.inputs.provided) - ({"work_orders"} if orders is not None else set())
        d = build_day_one(
            line=ctx.line, as_of=as_of, cost_per_hour=ctx.cost_per_hour, cost_source=ctx.cost_source,
            machines=g.inputs.machines, parts=g.inputs.parts, devices=devices, provided=provided, orders=orders,
            spares=sp, aliases=aliases, code_map=code_map, labels=g.labels, stored_orders=g.inputs.work_orders)
        saved = {}
        for sug in d.suggestions:
            e = fc.suggest(s, sug.pattern, sug.code, label=sug.label[:200], occurrences=sug.occurrences,
                           evidence_ids=[f"work_order:{i}" for i in sug.order_ids][:200])
            saved[sug.pattern] = e.id
    return day_one_out(d, line_id=ctx.line_id, plant=ctx.plant, saved=saved)


@router.get("/lines/{line_id}/machine-aliases", response_model=AliasPage)
def list_aliases(line_id: UUID, cursor: Optional[str] = None, limit: int = Query(50, ge=1, le=200),
                 principal=Depends(require("plant:read"))) -> AliasPage:
    with tenant_db(principal) as s:
        page = _fc().list_aliases(s, line_id, cursor=cursor, limit=limit)
    return AliasPage(items=[_alias_out(a) for a in page.items], next_cursor=page.next_cursor)


@router.post("/lines/{line_id}/machine-aliases", status_code=201, response_model=AliasOut)
def save_alias(line_id: UUID, body: AliasIn, principal=Depends(require("review:write"))) -> AliasOut:
    with tenant_db(principal) as s:
        a = _fc().save_alias(s, line_id, body.machine_id, body.raw_name)
    return _alias_out(a)


@router.delete("/machine-aliases/{alias_id}", status_code=204)
def delete_alias(alias_id: UUID, principal=Depends(require("review:write"))) -> Response:
    with tenant_db(principal) as s:
        _fc().delete_alias(s, alias_id)
    return Response(status_code=204)


@router.get("/failure-codes", response_model=FailureCodePage)
def list_codes(source: Optional[Literal["suggested", "confirmed"]] = None, cursor: Optional[str] = None,
               limit: int = Query(50, ge=1, le=200), principal=Depends(require("plant:read"))) -> FailureCodePage:
    with tenant_db(principal) as s:
        page = _fc().list_codes(s, source=source, cursor=cursor, limit=limit)
    return FailureCodePage(items=[_code_out(e) for e in page.items], next_cursor=page.next_cursor)


@router.post("/failure-codes", status_code=201, response_model=FailureCodeOut)
def add_code(body: FailureCodeIn, principal=Depends(require("review:write"))) -> FailureCodeOut:
    with tenant_db(principal) as s:
        e = _fc().add_confirmed(s, body.pattern, body.code, label=body.label, evidence_ids=body.evidence_ids)
    return _code_out(e)


@router.post("/failure-codes/{entry_id}/confirm", response_model=FailureCodeOut)
def confirm_code(entry_id: UUID, body: DayOneConfirmIn, principal=Depends(require("review:write"))) -> FailureCodeOut:
    with tenant_db(principal) as s:
        e = _fc().confirm(s, entry_id, code=body.code, label=body.label)
    return _code_out(e)


@router.delete("/failure-codes/{entry_id}", status_code=204)
def delete_code(entry_id: UUID, principal=Depends(require("review:write"))) -> Response:
    with tenant_db(principal) as s:
        _fc().delete_code(s, entry_id)
    return Response(status_code=204)


__all__ = ["MORE_DATA", "DayOne", "build_day_one", "day_one_out", "get_day_one_today", "router"]

# Old names, kept for imports (OpenAPI uses the prefixed names).
ConfirmIn = DayOneConfirmIn
HeadlineOut = DayOneHeadlineOut
HistoryOut = DayOneHistoryOut
SuggestionOut = DayOneSuggestionOut
