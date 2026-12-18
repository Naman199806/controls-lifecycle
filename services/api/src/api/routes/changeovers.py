"""Changeovers (brief 216): every changeover's real time, which steps ran long, and whether SMED work is shrinking it.

GET  /lines/{line_id}/changeovers            log, trend per product pair, step times, weekly minutes, SMED fix checks
GET  /lines/{line_id}/changeovers/floor      what the floor screen needs: step templates, products, changeovers running now
PUT  /lines/{line_id}/changeovers/settings   product tag, good counter, ideal rate (the end-of-changeover rule)
PUT  /lines/{line_id}/changeovers/templates  standard internal / external steps for a product pair
POST /lines/{line_id}/changeovers/projects   mark a project (brief 201) as the SMED work for a pair
POST /changeovers/sync                       start / step / undo / finish / details, from the phone's outbox (retry-safe)

Changeovers are detected when read, by fixed rules (``rules.changeovers``); nothing detected is stored and no model
decides anything. Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from rules import changeovers as rules
from rules import shift as shift_rules

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["changeovers"])
READ = Depends(require("plant:read"))
WRITE = Depends(require("plant:write"))

MATCH_BEFORE = timedelta(minutes=30)
MATCH_AFTER = timedelta(hours=12)
MAX_BATCH = 100
MAX_STEPS = 60
END_RULE = ("Starts at the last good part of the old product; ends at the first good part of the new product made at "
            "{pct:g}% or more of the ideal rate, held for {sustain:g} minutes.")


# ---- schemas ----------------------------------------------------------------------------------------------------------

class ChangeoverStepIn(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["internal", "external"] = Field(description="SMED: internal needs the machine stopped, external does not")
    target_minutes: Optional[float] = Field(default=None, gt=0, le=1440)


class ChangeoverTemplate(BaseModel):
    from_product: str = Field(default="", max_length=120, description="Empty with an empty to_product: the line's default")
    to_product: str = Field(default="", max_length=120)
    planned_minutes: Optional[float] = Field(default=None, gt=0, le=1440)
    steps: list[ChangeoverStepIn] = Field(max_length=MAX_STEPS)


class ChangeoverSetting(BaseModel):
    connection_id: Optional[UUID] = None
    product_address: Optional[str] = Field(default=None, max_length=500)
    count_address: Optional[str] = Field(default=None, max_length=500)
    ideal_rate_per_min: float = Field(gt=0, le=1_000_000)
    target_pct: float = Field(default=90, gt=0, le=100)
    sustain_minutes: float = Field(default=5, ge=1, le=120)
    ideal_by_product: dict[str, float] = Field(default_factory=dict, max_length=200)


class ChangeoverConnection(BaseModel):
    id: str
    label: str
    addresses: list[str]


class ChangeoverStepTime(BaseModel):
    id: str
    name: str
    kind: str
    target: Optional[float]
    minutes: Optional[float]


class ChangeoverEntry(BaseModel):
    key: str
    run_id: Optional[str]
    from_product: str
    to_product: str
    start: datetime
    end: Optional[datetime]
    minutes: Optional[float]
    planned_minutes: Optional[float]
    status: str = Field(description="done | in_progress | never_reached_rate | no_count_data")
    source: str = Field(description="data: detected from signals and stops; floor: only what was tapped")
    shift: str
    crew: str
    notes: str
    steps: list[ChangeoverStepTime]


class ChangeoverPair(BaseModel):
    from_product: str
    to_product: str
    count: int
    timed: int
    median_minutes: Optional[float]
    best_minutes: Optional[float]
    last_minutes: Optional[float]
    planned_minutes: Optional[float]
    steps: list[dict[str, Any]] = Field(description="Per step: samples, median, best, target, spread")
    most_variable: list[str] = Field(description="Ids of the 3 steps whose time varies most")


class ChangeoverProject(BaseModel):
    id: str
    title: str
    status: str
    completed_on: Optional[date]
    from_product: str
    to_product: str
    check: Optional[dict[str, Any]] = Field(description="Before/after fix check, once the project is done")


class ChangeoverOverview(BaseModel):
    line_id: str
    line_name: str
    days: int
    end_rule: str
    setting: Optional[ChangeoverSetting]
    connections: list[ChangeoverConnection]
    log: list[ChangeoverEntry] = Field(description="Newest first")
    pairs: list[ChangeoverPair]
    weekly: list[dict[str, Any]]
    templates: list[ChangeoverTemplate]
    projects: list[ChangeoverProject]


class ChangeoverRun(BaseModel):
    run_id: str
    from_product: str
    to_product: str
    started_at: datetime
    planned_minutes: Optional[float]
    steps: list[ChangeoverStepIn]
    done: dict[str, datetime] = Field(description="Step id -> when it was ticked")


class ChangeoverFloor(BaseModel):
    line_id: str
    line_name: str
    products: list[str]
    templates: list[ChangeoverTemplate]
    open_runs: list[ChangeoverRun]


class ChangeoverOp(BaseModel):
    client_id: str = Field(min_length=8, max_length=80, description="Made on the phone: a retry stores once")
    op: Literal["start", "step", "undo", "finish", "details"]
    run_id: UUID
    line_id: UUID
    at: datetime
    from_product: str = Field(default="", max_length=120)
    to_product: str = Field(default="", max_length=120)
    step_id: Optional[str] = Field(default=None, max_length=80)
    crew: Optional[str] = Field(default=None, max_length=200)
    notes: Optional[str] = Field(default=None, max_length=2000)
    planned_minutes: Optional[float] = Field(default=None, gt=0, le=1440)


class ChangeoverSyncIn(BaseModel):
    items: list[ChangeoverOp] = Field(min_length=1, max_length=MAX_BATCH)


class ChangeoverOpResult(BaseModel):
    client_id: str
    status: Literal["saved", "duplicate", "rejected"]
    message: Optional[str] = None


class ChangeoverSyncOut(BaseModel):
    results: list[ChangeoverOpResult]


class ChangeoverProjectLink(BaseModel):
    project_id: UUID
    from_product: str = Field(default="", max_length=120)
    to_product: str = Field(default="", max_length=120)


class ChangeoverSaved(BaseModel):
    saved: bool = True


# ---- pure assembly ----------------------------------------------------------------------------------------------------

def _shift_name(line: dict[str, Any], when: datetime) -> str:
    if not line.get("shifts"):
        return ""
    from datetime import time

    def hm(v: str) -> time:
        h, m = str(v).split(":")[:2]
        return time(int(h), int(m))

    try:
        cal = shift_rules.Calendar(tz=line["tz"], shifts=tuple(
            shift_rules.ShiftDef(name=str(x["name"]), start=hm(x["start"]), end=hm(x["end"])) for x in line["shifts"]))
        return next((w.name for w in shift_rules.shift_windows(cal, when, when + timedelta(seconds=1))
                     if w.start <= when < w.end), "")
    except Exception:  # noqa: BLE001 - a broken calendar leaves the shift blank, it never breaks the log
        return ""


def detect(data: dict[str, Any], now: datetime) -> list[rules.Changeover]:
    st = data.get("setting")
    stops = [rules.ChangeStop(x["id"], x["start"], x["end"]) for x in data.get("stops", [])]
    events = [rules.ProductEvent(t, str(int(v)) if isinstance(v, float) and v.is_integer() else str(v))
              for t, v in data.get("products", []) if v is not None]
    counts = [rules.Sample(t, float(v)) for t, v in data.get("counts", []) if isinstance(v, (int, float))]
    cfg = rules.Settings(
        ideal_rate_per_min=st["ideal_rate_per_min"], target_pct=st["target_pct"], sustain_minutes=st["sustain_minutes"],
        ideal_by_product=st["ideal_by_product"]) if st else rules.Settings(ideal_rate_per_min=1)
    # without a setting there is no rate, so stop-only changeovers cannot be timed (counts stay empty)
    return rules.detect(events, counts if st else [], stops, cfg, now=now)


def _steps_of(run: Optional[dict[str, Any]]) -> list[ChangeoverStepTime]:
    if not run:
        return []
    took = rules.step_minutes(run["started_at"], [rules.Tap(t["step_id"], t["at"], t["undo"]) for t in run["taps"]])
    return [ChangeoverStepTime(id=s["id"], name=s["name"], kind=s["kind"], target=s.get("target_minutes"),
                               minutes=took.get(s["id"])) for s in run["steps"]]


def build_log(data: dict[str, Any], now: datetime) -> list[ChangeoverEntry]:
    """Detected changeovers joined to what people recorded; a run nothing was detected for stands on its own."""
    line, free = data["line"], list(data.get("runs", []))
    templates = {(t["from_product"], t["to_product"]): t for t in data.get("templates", [])}

    def planned(a: str, b: str, run: Optional[dict[str, Any]]) -> Optional[float]:
        if run and run["planned_minutes"] is not None:
            return run["planned_minutes"]
        t = templates.get((a, b)) or templates.get(("", ""))
        return t["planned_minutes"] if t else None

    def entry(key: str, run: Optional[dict[str, Any]], a: str, b: str, start: datetime, end: Optional[datetime],
              status: str, source: str) -> ChangeoverEntry:
        return ChangeoverEntry(
            key=key, run_id=run["id"] if run else None, from_product=a, to_product=b, start=start, end=end,
            minutes=None if end is None else round((end - start).total_seconds() / 60, 1), planned_minutes=planned(a, b, run),
            status=status, source=source, shift=_shift_name(line, start), crew=run["crew"] if run else "",
            notes=run["notes"] if run else "", steps=_steps_of(run))

    out = []
    for c in detect(data, now):
        near = [r for r in free if c.start - MATCH_BEFORE <= r["started_at"] <= (c.end or c.start + MATCH_AFTER)]
        run = min(near, key=lambda r: abs((r["started_at"] - c.start).total_seconds()), default=None)
        if run:
            free.remove(run)
        a = c.from_product or (run["from_product"] if run else "") or ""
        b = c.to_product or (run["to_product"] if run else "") or ""
        out.append(entry(c.start.isoformat(), run, a, b, c.start, c.end, c.status, "data"))
    for r in free:
        out.append(entry(r["id"], r, r["from_product"], r["to_product"], r["started_at"], r["finished_at"],
                         "done" if r["finished_at"] else "in_progress", "floor"))
    return sorted(out, key=lambda e: e.start, reverse=True)


def build_pairs(log: list[ChangeoverEntry]) -> list[ChangeoverPair]:
    groups: dict[tuple[str, str], list[ChangeoverEntry]] = {}
    for e in log:                                                     # newest first
        groups.setdefault((e.from_product, e.to_product), []).append(e)
    out = []
    for (a, b), es in groups.items():
        timed = [e.minutes for e in es if e.minutes is not None]
        steps: dict[str, tuple[str, str, str, Optional[float]]] = {}
        for e in es:
            for st in e.steps:
                steps.setdefault(st.id, (st.id, st.name, st.kind, st.target))
        stats = rules.step_stats(list(steps.values()), [{s.id: s.minutes for s in e.steps if s.minutes is not None} for e in es])
        out.append(ChangeoverPair(
            from_product=a, to_product=b, count=len(es), timed=len(timed),
            median_minutes=round(median(timed), 1) if timed else None, best_minutes=min(timed) if timed else None,
            last_minutes=timed[0] if timed else None, planned_minutes=es[0].planned_minutes, steps=stats,
            most_variable=rules.most_variable(stats)))
    return sorted(out, key=lambda p: -p.count)


def build_overview(data: dict[str, Any], *, days: int, now: datetime) -> ChangeoverOverview:
    line, st = data["line"], data.get("setting")
    log = build_log(data, now)
    timed = [(e.start, e.minutes) for e in log if e.minutes is not None]
    projects = []
    for p in data.get("projects", []):
        check = None
        if p["status"] == "done" and p["completed_on"]:
            a, b = p["from_product"], p["to_product"]
            mine = [(e.start, e.minutes) for e in log
                    if e.minutes is not None and ((not a and not b) or (e.from_product, e.to_product) == (a, b))]
            check = rules.verify(mine, mine, p["completed_on"], now=now)
        projects.append(ChangeoverProject(**p, check=check))
    return ChangeoverOverview(
        line_id=line["id"], line_name=line["name"], days=days,
        end_rule=END_RULE.format(pct=st["target_pct"] if st else 90, sustain=st["sustain_minutes"] if st else 5),
        setting=ChangeoverSetting(**st) if st else None, connections=data.get("connections", []), log=log,
        pairs=build_pairs(log), weekly=rules.weekly(timed, line["tz"]), templates=data.get("templates", []),
        projects=projects)


def build_floor(line: dict[str, Any], templates: list[dict[str, Any]], runs: list[dict[str, Any]], now: datetime) -> ChangeoverFloor:
    products = sorted({p for x in [*templates, *runs] for p in (x["from_product"], x["to_product"]) if p})
    open_ = [ChangeoverRun(
        run_id=r["id"], from_product=r["from_product"], to_product=r["to_product"], started_at=r["started_at"],
        planned_minutes=r["planned_minutes"], steps=r["steps"],
        done=rules.done_times([rules.Tap(t["step_id"], t["at"], t["undo"]) for t in r["taps"]]))
        for r in runs if r["finished_at"] is None and now - r["started_at"] <= MATCH_AFTER]
    return ChangeoverFloor(line_id=line["id"], line_name=line["name"], products=products, templates=templates, open_runs=open_)


# ---- database ---------------------------------------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def load(s: Any, line_id: UUID, days: int, now: datetime) -> dict[str, Any]:
    from store import changeovers as db

    line = db.line_ref(s, line_id)
    start = now - timedelta(days=days)
    st = db.get_setting(s, line_id)
    products: list[Any] = []
    counts: list[Any] = []
    if st and st["connection_id"]:
        cid = UUID(st["connection_id"])
        if st["product_address"]:
            products = db.signals(s, cid, st["product_address"], start, now)
        if st["count_address"]:
            counts = db.signals(s, cid, st["count_address"], start, now)
    return {"line": line, "setting": st, "products": products, "counts": counts,
            "stops": db.changeover_stops(s, line_id, line["plant_id"], start, now), "runs": db.runs(s, line_id, start),
            "templates": db.templates(s, line_id), "projects": db.smed_projects(s, line_id),
            "connections": db.connection_options(s, line_id)}


def _user(principal: Any) -> Optional[UUID]:
    return None if principal.user_id is None else UUID(str(principal.user_id))


def _need(principal: Any, scope: str) -> None:
    """Belt and braces: the dependency already checked the scope."""
    if not principal.has_scope(scope):
        raise HTTPException(403, "Not allowed to perform this action")


# ---- routes -----------------------------------------------------------------------------------------------------------

@router.get("/lines/{line_id}/changeovers", response_model=ChangeoverOverview)
def overview(line_id: UUID, days: int = Query(90, ge=7, le=180), principal=READ) -> ChangeoverOverview:
    now = _now()
    with tenant_db(principal) as s:
        data = load(s, line_id, days, now)
    return build_overview(data, days=days, now=now)


@router.get("/lines/{line_id}/changeovers/floor", response_model=ChangeoverFloor)
def floor(line_id: UUID, principal=READ) -> ChangeoverFloor:
    from store import changeovers as db

    now = _now()
    with tenant_db(principal) as s:
        line = db.line_ref(s, line_id)
        return build_floor(line, db.templates(s, line_id), db.runs(s, line_id, now - timedelta(days=30)), now)


@router.put("/lines/{line_id}/changeovers/settings", response_model=ChangeoverSaved)
def save_settings(line_id: UUID, body: ChangeoverSetting, principal=WRITE) -> ChangeoverSaved:
    from store import changeovers as db

    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        db.save_setting(s, line_id, _user(principal), body.model_dump())
    return ChangeoverSaved()


@router.put("/lines/{line_id}/changeovers/templates", response_model=ChangeoverSaved)
def save_template(line_id: UUID, body: ChangeoverTemplate, principal=WRITE) -> ChangeoverSaved:
    from store import changeovers as db

    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        db.save_template(s, line_id, body.from_product.strip(), body.to_product.strip(), body.planned_minutes,
                         [x.model_dump() for x in body.steps])
    return ChangeoverSaved()


@router.post("/lines/{line_id}/changeovers/projects", response_model=ChangeoverSaved)
def link_project(line_id: UUID, body: ChangeoverProjectLink, principal=WRITE) -> ChangeoverSaved:
    from store import changeovers as db

    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        db.link_project(s, line_id, body.project_id, body.from_product, body.to_product)
    return ChangeoverSaved()


@router.post("/changeovers/sync", response_model=ChangeoverSyncOut)
def sync(body: ChangeoverSyncIn, principal=WRITE) -> ChangeoverSyncOut:
    from store import changeovers as db
    from store.errors import StoreError, StoreInvalidInput

    _need(principal, "plant:write")
    user, latest = _user(principal), _now() + timedelta(minutes=5)
    out = []
    with tenant_db(principal) as s:
        for i in body.items:
            status, message = "saved", None
            try:
                if i.at.tzinfo is None or i.at > latest:
                    raise StoreInvalidInput("That time is in the future or has no time zone.")
                if i.op == "start":
                    if not db.start_run(s, i.line_id, user, i.run_id, from_product=i.from_product.strip(),
                                        to_product=i.to_product.strip(), started_at=i.at):
                        status = "duplicate"
                elif i.op in ("step", "undo"):
                    if not i.step_id:
                        raise StoreInvalidInput("A step tick needs a step.")
                    if not db.add_tap(s, i.run_id, user, client_id=i.client_id, step_id=i.step_id, at=i.at, undo=i.op == "undo"):
                        status = "duplicate"
                else:
                    db.update_run(s, i.run_id, {"finished_at": i.at} if i.op == "finish" else
                                  {"crew": i.crew, "notes": i.notes, "planned_minutes": i.planned_minutes})
            except StoreError as e:
                status, message = "rejected", e.message
            out.append(ChangeoverOpResult(client_id=i.client_id, status=status, message=message))
    return ChangeoverSyncOut(results=out)
