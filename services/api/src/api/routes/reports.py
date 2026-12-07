"""Risk report export (brief 52).

  GET /plants/{plant_id}/report?format=xlsx|pdf|json[&paper=a4|letter][&storeroom_id=...]
  GET /machines/{machine_id}/report?format=xlsx|pdf|json[&paper=a4|letter][&storeroom_id=...]

Scope ``plant:read``. Reads run in one tenant session (RLS): another tenant's id is a 404 envelope.
``storeroom_id`` (repeatable, same plant) counts spares on the shelf; without it the report says
spares were not checked. ``json`` is the RiskReport model the web print page renders.
Deterministic: risk from ``rules.score_device``, candidates only with a cited rule verdict. No LLM.
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Callable, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, Response
from rules import RuleSet

from ..core.auth import Principal
from ..db import tenant_db
from ..deps import require
from ..reports import (
    LifecycleLookup, ReportTooLarge, build_report, gather_machine, gather_plant, render_pdf, render_xlsx,
    report_filename, store_lifecycle_lookup,
)
from ..reports.gather import MAX_REPORT_DEVICES as _DEFAULT_MAX
from .verdict import get_rules_dep

log = logging.getLogger("api.reports")
router = APIRouter(tags=["reports"])

MAX_REPORT_DEVICES = _DEFAULT_MAX
MAX_STOREROOMS = 20
DEFAULT_COMPANY = "Your company"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

Format = Literal["xlsx", "pdf", "json"]
Paper = Literal["a4", "letter"]

_RESPONSES = {200: {"description": "The risk report", "content": {
    XLSX_TYPE: {}, "application/pdf": {}, "application/json": {}}}}


def get_report_date() -> date:
    """Today in UTC (overridden in tests so filenames and snapshots are stable)."""
    return datetime.now(timezone.utc).date()


def get_lifecycle_lookup() -> LifecycleLookup:
    return store_lifecycle_lookup


def _company_from_memberships(principal: Principal) -> str:
    """The tenant's display name for the cover. Cosmetic: any failure falls back to a neutral label."""
    from .tenants import get_tenant_repo

    try:
        for m in get_tenant_repo().list_for_user(principal.user_id):
            if str(m.tenant_id) == str(principal.tenant_id):
                return m.tenant_name
    except Exception as exc:  # noqa: BLE001  never fail a report over its cover name
        log.info("report company name unavailable", extra={"reason": type(exc).__name__})
    return DEFAULT_COMPANY


def get_company_namer() -> Callable[[Principal], str]:
    return _company_from_memberships


def _respond(report, fmt: str, paper: str, plant_name: str, machine_name: str | None, today: date) -> Response:
    if fmt == "json":
        return JSONResponse(report.to_dict())
    if fmt == "pdf":
        body, media = render_pdf(report, paper=paper), "application/pdf"
    else:
        body, media = render_xlsx(report), XLSX_TYPE
    name = report_filename(plant_name, machine_name, today, fmt)
    return Response(content=body, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{name}"',
        "Cache-Control": "no-store",
    })


def _report(scope: str, gather, target: UUID, fmt: str, paper: str, storeroom_id: list[UUID],
            principal: Principal, rules: RuleSet, namer, today: date, lookup) -> Response:
    if len(storeroom_id) > MAX_STOREROOMS:
        raise HTTPException(422, f"At most {MAX_STOREROOMS} storerooms per report")
    try:
        with tenant_db(principal) as s:
            g = gather(s, target, storeroom_ids=storeroom_id, lookup=lookup, max_devices=MAX_REPORT_DEVICES)
    except ReportTooLarge as exc:
        raise HTTPException(422, str(exc)) from exc
    report = build_report(company=namer(principal), scope=scope, scope_name=g.scope_name,
                          plant_name=g.plant_name, report_date=today, machines=g.machines, rules=rules)
    log.info("risk report built", extra={"scope": scope, "format": fmt, "devices": report.summary.devices})
    return _respond(report, fmt, paper, g.plant_name, g.machine_name, today)


@router.get("/plants/{plant_id}/report", responses=_RESPONSES, response_class=Response)
def plant_report(
    plant_id: UUID,
    format: Format = "xlsx",  # noqa: A002  (public query name)
    paper: Paper = "a4",
    storeroom_id: list[UUID] = Query(default=[]),
    principal=Depends(require("plant:read")),
    rules: RuleSet = Depends(get_rules_dep),
    namer=Depends(get_company_namer),
    today: date = Depends(get_report_date),
    lookup=Depends(get_lifecycle_lookup),
) -> Response:
    return _report("plant", gather_plant, plant_id, format, paper, storeroom_id, principal, rules, namer,
                   today, lookup)


@router.get("/machines/{machine_id}/report", responses=_RESPONSES, response_class=Response)
def machine_report(
    machine_id: UUID,
    format: Format = "xlsx",  # noqa: A002
    paper: Paper = "a4",
    storeroom_id: list[UUID] = Query(default=[]),
    principal=Depends(require("plant:read")),
    rules: RuleSet = Depends(get_rules_dep),
    namer=Depends(get_company_namer),
    today: date = Depends(get_report_date),
    lookup=Depends(get_lifecycle_lookup),
) -> Response:
    return _report("machine", gather_machine, machine_id, format, paper, storeroom_id, principal, rules, namer,
                   today, lookup)
