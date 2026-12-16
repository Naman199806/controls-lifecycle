"""The KPI library (brief 224): definitions by department, values per owner, and custom KPIs.

GET    /kpi-library                       every KPI (and custom ones) with its citation and how many owners have data
GET    /kpi-library/{key}                 one KPI: definition, data status per owner, weekly trend of one owner
GET    /me/kpis                           the KPIs of what I own (needs the org chart, brief 223)
POST   /kpi-library/refresh               recompute now (owners and admins); the worker does it on a schedule
POST   /kpi-library/custom/preview        a custom formula against last month's data
POST   /kpi-library/custom                save a custom KPI (owners and admins)
DELETE /kpi-library/custom/{key}

Every number comes from fixed, cited formulas in ``rules.kpi_library``; no LLM. Read-only toward plant systems.
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime, timezone
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from rules import kpi_library as lib

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["kpi-library"])
TREND_WEEKS = 8

Status = Literal["live", "partial", "no_data"]


def _now() -> datetime:   # patched in tests
    return datetime.now(timezone.utc)


def _store():
    from store import kpi_values
    return kpi_values


class KpiStatusCounts(BaseModel):
    live: int = 0
    partial: int = 0
    no_data: int = 0


class KpiDefOut(BaseModel):
    key: str
    name: str
    department_key: str
    unit: str
    direction: Literal["up", "down"]
    grain: Literal["day", "week"]
    owner_kind: str
    owner_kinds: list[str]
    formula_text: str
    source: str
    data_needed: str
    module: str
    module_name: str
    module_href: str
    feed_hint: str
    custom: bool = False
    definition: Optional[str] = None
    counts: KpiStatusCounts = Field(default_factory=KpiStatusCounts)


class KpiDepartmentOut(BaseModel):
    key: str
    name: str


class KpiLibraryOut(BaseModel):
    departments: list[KpiDepartmentOut]
    kpis: list[KpiDefOut]
    measures: dict[str, str]
    computed_at: Optional[datetime]
    can_admin: bool


class KpiValueOut(BaseModel):
    kpi_key: str
    owner_kind: str
    owner_id: str
    owner_name: str
    plant_id: Optional[str]
    period_start: date
    value: Optional[float]
    status: Status
    coverage_pct: float
    feed_hint: str
    inputs: str = ""


class KpiDetailOut(BaseModel):
    kpi: KpiDefOut
    owners: list[KpiValueOut]
    selected_owner_id: Optional[str]
    trend: list[KpiValueOut] = Field(description="Weekly values of the selected owner, oldest first")


class KpiCustomIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    definition: str = Field(max_length=1000, description="What it means, in words. Required.")
    department_key: str
    unit: str = Field(default="", max_length=20)
    direction: Literal["up", "down"]
    owner_kind: Literal["line", "machine", "department"] = "line"
    op: Literal["sum", "ratio", "average", "per_unit"]
    measures: list[str] = Field(min_length=1, max_length=6)


class KpiPreviewOwnerOut(BaseModel):
    owner_id: str
    name: str
    value: Optional[float]
    days_with_data: int
    formula: str


class KpiCustomPreviewOut(BaseModel):
    month_start: date
    month_end: date
    formula_text: str
    owners: list[KpiPreviewOwnerOut]


class KpiRefreshOut(BaseModel):
    values: int


def _out(d: lib.KpiDef, counts: Optional[dict[str, int]] = None) -> KpiDefOut:
    name, href = lib.MODULES[d.module]
    return KpiDefOut(**{**asdict(d), "owner_kinds": list(d.owner_kinds)}, module_name=name, module_href=href,
                     counts=KpiStatusCounts(**(counts or {})))


def _custom_out(c: dict[str, Any], counts: Optional[dict[str, int]] = None) -> KpiDefOut:
    spec = lib.CustomSpec(**c)
    name, href = lib.MODULES["line_data"]
    needs = "production counts and the stop log"
    return KpiDefOut(key=spec.key, name=spec.name, department_key=spec.department_key, unit=spec.unit,
                     direction=spec.direction, grain="day", owner_kind=spec.owner_kind,
                     owner_kinds=[spec.owner_kind], formula_text=spec.formula_text,
                     source="Custom KPI of your company (not a published standard)", data_needed=needs,
                     module="line_data", module_name=name, module_href=href, feed_hint=f"Fed by {name}: {needs}.",
                     custom=True, definition=spec.definition, counts=KpiStatusCounts(**(counts or {})))


def _value(v: Any) -> KpiValueOut:
    custom = v.kpi_key.startswith("custom_")
    inputs = "" if custom or v.value is None else lib.formula_line(v.kpi_key, v.parts)
    return KpiValueOut(kpi_key=v.kpi_key, owner_kind=v.owner_kind, owner_id=v.owner_id, owner_name=v.owner_name,
                       plant_id=v.plant_id, period_start=v.period_start, value=v.value, status=v.status,
                       coverage_pct=v.coverage_pct, feed_hint=v.feed_hint, inputs=inputs)


def _is_admin(s: Any) -> bool:
    from store import permissions
    return permissions.context(s).tenant_admin


@router.get("/kpi-library", response_model=KpiLibraryOut)
async def kpi_library(principal=Depends(require("plant:read"))) -> KpiLibraryOut:
    def go() -> KpiLibraryOut:
        with tenant_db(principal) as s:
            store = _store()
            counts: dict[str, dict[str, int]] = {}
            for v in store.latest(s):
                c = counts.setdefault(v.kpi_key, {})
                c[v.status] = c.get(v.status, 0) + 1
            kpis = [_out(d, counts.get(d.key)) for d in lib.DEFS]
            kpis += [_custom_out(c, counts.get(c["key"])) for c in store.custom_specs(s)]
            return KpiLibraryOut(departments=[KpiDepartmentOut(key=k, name=n) for k, n in lib.DEPARTMENTS.items()],
                                 kpis=kpis, measures=lib.MEASURES, computed_at=store.computed_at(s),
                                 can_admin=_is_admin(s))
    return await run_in_threadpool(go)


@router.get("/kpi-library/{key}", response_model=KpiDetailOut)
async def kpi_detail(key: str, owner_id: Optional[UUID] = Query(default=None),
                     principal=Depends(require("plant:read"))) -> KpiDetailOut:
    def go() -> KpiDetailOut:
        with tenant_db(principal) as s:
            store = _store()
            d = lib.get_def(key)
            if d is None:
                mine = next((c for c in store.custom_specs(s) if c["key"] == key), None)
                if mine is None:
                    raise HTTPException(404, "No such KPI")
                out = _custom_out(mine)
            else:
                out = _out(d)
            owners = sorted(store.latest(s, kpi_key=key),
                            key=lambda v: (v.value is None, v.owner_kind, v.owner_name, v.owner_id))
            for v in owners:
                setattr(out.counts, v.status, getattr(out.counts, v.status) + 1)
            pick = next((v for v in owners if owner_id is None or v.owner_id == str(owner_id)), None)
            trend = store.kpi_series(s, key, pick.owner_kind, pick.owner_id, TREND_WEEKS) if pick else []
            return KpiDetailOut(kpi=out, owners=[_value(v) for v in owners],
                                selected_owner_id=pick.owner_id if pick else None,
                                trend=[_value(v) for v in trend])
    return await run_in_threadpool(go)


@router.get("/me/kpis", response_model=list[KpiValueOut])
async def my_kpis(principal=Depends(require("plant:read"))) -> list[KpiValueOut]:
    def go() -> list[KpiValueOut]:
        with tenant_db(principal) as s:
            return [_value(v) for v in _store().kpis_for(s, s.user_id)]
    return await run_in_threadpool(go)


@router.post("/kpi-library/refresh", response_model=KpiRefreshOut)
async def refresh_kpis(principal=Depends(require("plant:write"))) -> KpiRefreshOut:
    def go() -> KpiRefreshOut:
        with tenant_db(principal) as s:
            from store import permissions
            permissions.require_admin(s, "recompute the KPIs")
            store = _store()
            return KpiRefreshOut(values=lib.refresh(s, store=store, now=_now(), goals=store.goal_statuses(s),
                                                    work_counts=store.work_counts(s)))
    return await run_in_threadpool(go)


def _spec(body: KpiCustomIn) -> lib.CustomSpec:
    spec = lib.CustomSpec(key="custom_preview", **{**body.model_dump(), "name": body.name.strip(),
                                                   "definition": body.definition.strip(),
                                                   "measures": tuple(body.measures)})
    try:
        lib.validate_custom(spec)
    except lib.KpiSpecError as e:
        raise HTTPException(422, e.message) from None
    return spec


@router.post("/kpi-library/custom/preview", response_model=KpiCustomPreviewOut)
async def preview_custom_kpi(body: KpiCustomIn, principal=Depends(require("plant:read"))) -> KpiCustomPreviewOut:
    spec = _spec(body)

    def go() -> KpiCustomPreviewOut:
        with tenant_db(principal) as s:
            loaded = _store().load_data(s, now=_now(), weeks=10)
            loaded.pop("trust_inputs", None)
            p = lib.preview_custom(spec, lib.Data(**loaded), now=_now(), tenant_id=s.tenant_id)
            return KpiCustomPreviewOut(**asdict(p))
    return await run_in_threadpool(go)


@router.post("/kpi-library/custom", response_model=KpiDefOut, status_code=201)
async def create_custom_kpi(body: KpiCustomIn, principal=Depends(require("plant:write"))) -> KpiDefOut:
    spec = _spec(body)

    def go() -> KpiDefOut:
        with tenant_db(principal) as s:
            store = _store()
            fields = asdict(spec)
            fields.pop("key")
            key = store.create_custom(s, **fields)
            lib.refresh(s, store=store, now=_now(), goals=store.goal_statuses(s), work_counts=store.work_counts(s))
            return _custom_out(next(c for c in store.custom_specs(s) if c["key"] == key))
    return await run_in_threadpool(go)


@router.delete("/kpi-library/custom/{key}", status_code=204)
async def delete_custom_kpi(key: str, principal=Depends(require("plant:write"))) -> Response:
    def go() -> None:
        with tenant_db(principal) as s:
            _store().delete_custom(s, key)
    await run_in_threadpool(go)
    return Response(status_code=204)
