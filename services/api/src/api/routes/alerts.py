"""Alerts: what changed in the installed base, per-user unread state, and the weekly digest opt-out.

GET  /alerts                   newest first, with your read flag and unread count (cursor paged)
GET  /alerts/unread-count      the badge number
POST /alerts/read              mark some alerts read (for you only)
POST /alerts/read-all          mark every alert read (for you only)
GET  /alerts/preferences       your digest setting
PUT  /alerts/preferences       opt out of (or back into) the weekly digest email
POST /alerts/scan              run the alert scan now (202 + job); the worker also runs it weekly

Alerts are produced by a deterministic scan (worker.jobs_alerts): lifecycle changes from confirmed
catalog records with their source, spares that dropped to zero, and risk scores from the rules engine
crossing a threshold. No LLM decides anything here, and nothing is written to a PLC, MES or CMMS.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field

from ..db import tenant_db
from ..deps import require
from .jobs import JobAccepted, _accept, _idem

router = APIRouter(tags=["alerts"])

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
MAX_MARK = 500            # same as store.alerts.MAX_MARK
SCAN_JOB_KIND = "scan_alerts"

AlertKind = Literal["lifecycle_change", "spare_zero", "risk_threshold"]


class AlertOut(BaseModel):
    id: str
    kind: AlertKind
    title: str
    body: str
    old_value: Optional[str] = None
    new_value: str
    catalog_number: Optional[str] = None
    device_id: Optional[str] = None
    machine_id: Optional[str] = None
    storeroom_id: Optional[str] = None
    source_url: Optional[str] = Field(None, description="Cited source (lifecycle alerts always have one).")
    source_note: Optional[str] = Field(None, description="What the alert is based on, e.g. the risk weights version.")
    created_at: datetime
    read: bool


class AlertPage(BaseModel):
    items: list[AlertOut]
    next_cursor: Optional[str] = None
    unread_count: int


class UnreadOut(BaseModel):
    unread: int


class MarkRead(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=MAX_MARK)


class MarkOut(BaseModel):
    marked: int
    unread: int


class PreferencesIn(BaseModel):
    digest_opt_out: bool


class PreferencesOut(BaseModel):
    digest_opt_out: bool
    updated_at: Optional[datetime] = None


class ScanIn(BaseModel):
    risk_threshold: Optional[int] = Field(None, ge=1, le=100,
                                          description="Risk score that triggers an alert; default is the 'high' band.")


def _s(v) -> Optional[str]:
    return None if v is None else str(v)


def alert_out(a) -> AlertOut:
    return AlertOut(id=str(a.id), kind=a.kind, title=a.title, body=a.body, old_value=a.old_value,
                    new_value=a.new_value, catalog_number=a.catalog_number, device_id=_s(a.device_id),
                    machine_id=_s(a.machine_id), storeroom_id=_s(a.storeroom_id), source_url=a.source_url,
                    source_note=a.source_note, created_at=a.created_at, read=a.read)


@router.get("/alerts", response_model=AlertPage)
def list_alerts(
    unread_only: bool = False,
    kind: Optional[AlertKind] = None,
    cursor: Optional[str] = None,
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    principal=Depends(require("plant:read")),
) -> AlertPage:
    from store import alerts

    with tenant_db(principal) as s:
        page = alerts.list(s, unread_only=unread_only, kind=kind, cursor=cursor, limit=limit)
        return AlertPage(items=[alert_out(a) for a in page.items], next_cursor=page.next_cursor,
                         unread_count=alerts.unread_count(s))


@router.get("/alerts/unread-count", response_model=UnreadOut)
def unread_count(principal=Depends(require("plant:read"))) -> UnreadOut:
    from store import alerts

    with tenant_db(principal) as s:
        return UnreadOut(unread=alerts.unread_count(s))


@router.post("/alerts/read", response_model=MarkOut)
def mark_read(body: MarkRead, principal=Depends(require("plant:read"))) -> MarkOut:
    """Read receipts are yours alone; marking does not change what anyone else sees."""
    from store import alerts

    with tenant_db(principal) as s:
        n = alerts.mark_read(s, body.ids)
        return MarkOut(marked=n, unread=alerts.unread_count(s))


@router.post("/alerts/read-all", response_model=MarkOut)
def mark_all_read(principal=Depends(require("plant:read"))) -> MarkOut:
    from store import alerts

    with tenant_db(principal) as s:
        n = alerts.mark_all_read(s)
        return MarkOut(marked=n, unread=alerts.unread_count(s))


@router.get("/alerts/preferences", response_model=PreferencesOut)
def get_preferences(principal=Depends(require("plant:read"))) -> PreferencesOut:
    from store import alerts

    with tenant_db(principal) as s:
        p = alerts.get_preferences(s)
        return PreferencesOut(digest_opt_out=p.digest_opt_out, updated_at=p.updated_at)


@router.put("/alerts/preferences", response_model=PreferencesOut)
def set_preferences(body: PreferencesIn, principal=Depends(require("plant:read"))) -> PreferencesOut:
    """Your own setting only: anyone who can read the plant can stop their own digest."""
    from store import alerts

    with tenant_db(principal) as s:
        p = alerts.set_preferences(s, digest_opt_out=body.digest_opt_out)
        return PreferencesOut(digest_opt_out=p.digest_opt_out, updated_at=p.updated_at)


@router.post("/alerts/scan", status_code=202, response_model=JobAccepted)
async def scan_now(body: Optional[ScanIn] = None, idempotency_key: Optional[str] = Header(default=None),
                   principal=Depends(require("plant:write"))) -> JobAccepted:
    from ..db import check_owner

    check_owner(principal)
    idem = _idem(idempotency_key)
    params = {"user_id": principal.user_id}
    if body is not None and body.risk_threshold is not None:
        params["risk_threshold"] = body.risk_threshold
    return await _accept(SCAN_JOB_KIND, params, idem, principal.tenant_id)
