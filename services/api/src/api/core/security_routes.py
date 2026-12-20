"""Security routes for plant IT (brief 295). Wire with ``app.include_router(security_routes.router)`` (integration note).

GET  /security/audit-log/export?format=csv|json&category=&since=&until=   admin, recent sign-in; the export is itself audited
GET  /security/audit-log/retention                                         admin: how long audit rows are kept
PUT  /security/audit-log/retention                                         admin, recent sign-in: change it (365 to 36500 days)
POST /security/sign-in-events                                              the web app reports a completed sign-in (method only)

Reads the append-only audit trail (store.audit); nothing is written to a plant system. A sign-in is recorded after the
fact by the signed-in person; failed sign-ins happen at the identity provider and are in its log (docs/security/asvs.md V2).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal, Optional, Protocol

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field

from .audit_context import client_detail
from .auth import require
from .permissions import require_permission
from .request_id import get_request_id
from .security import recent_auth
from .security_audit import CATEGORIES, MIN_RETENTION_DAYS, entries_to_csv, entries_to_json, select_entries

router = APIRouter(tags=["security"])
EXPORT_MAX_ROWS = 100_000

Category = Literal["admin_change", "permission_change", "sign_in", "data_export"]

user_principal = require("plant:read")
admin_principal = require_permission("permissions.edit")          # owners and admins only
fresh_admin_principal = recent_auth(admin_principal)               # ... who signed in within the last 15 minutes


class AuditRepo(Protocol):
    def entries_for(self, principal, since: Optional[datetime], until: Optional[datetime]) -> list[Any]: ...
    def record(self, principal, action: str, **kw: Any) -> None: ...
    def get_retention(self, principal) -> int: ...
    def set_retention(self, principal, days: int) -> int: ...


class StoreRepo:
    """The real thing: store.audit as the calling user (row-level security keeps it to one tenant)."""

    def entries_for(self, principal, since, until):
        from store import audit

        from ..db import tenant_db
        with tenant_db(principal) as s:
            return list(audit.iter_entries(s, audit.AuditFilter(since=since, until=until), max_rows=EXPORT_MAX_ROWS))

    def record(self, principal, action, **kw):
        from store import audit

        from ..db import tenant_db
        with tenant_db(principal) as s:
            audit.record(s, action, source="app", request_id=get_request_id(), **kw)

    def get_retention(self, principal) -> int:
        from store import audit

        from ..db import tenant_db
        with tenant_db(principal) as s:
            return audit.get_settings(s).audit_retention_days

    def set_retention(self, principal, days: int) -> int:
        from store import audit

        from ..db import tenant_db
        with tenant_db(principal) as s:
            return audit.put_settings(s, audit_retention_days=days).audit_retention_days


def get_repo() -> AuditRepo:
    return StoreRepo()


def _day(d: Optional[date], plus: int = 0) -> Optional[datetime]:
    return None if d is None else datetime(d.year, d.month, d.day, tzinfo=timezone.utc) + timedelta(days=plus)


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


class RetentionIn(BaseModel):
    audit_retention_days: int = Field(ge=MIN_RETENTION_DAYS, le=36500)


class RetentionOut(BaseModel):
    audit_retention_days: int
    min_days: int = MIN_RETENTION_DAYS


class SignInIn(BaseModel):
    method: Literal["password", "sso", "magic_link", "other"]


@router.get("/security/audit-log/export", response_class=Response,
            responses={200: {"content": {"text/csv": {}, "application/json": {}}, "description": "Security audit log"}})
def export_audit_log(format: Literal["csv", "json"] = "csv", category: Optional[Category] = None,
                     since: Optional[date] = None, until: Optional[date] = None,
                     principal=Depends(fresh_admin_principal), repo: AuditRepo = Depends(get_repo)) -> Response:
    cats = {category} if category else set(CATEGORIES)
    selected = select_entries(repo.entries_for(principal, _day(since), _day(until, 1)), cats)
    retention = repo.get_retention(principal)
    now = datetime.now(timezone.utc)
    if format == "csv":
        body, media = entries_to_csv(selected), "text/csv; charset=utf-8"
    else:
        body = entries_to_json(selected, tenant_id=str(principal.tenant_id), retention_days=retention, generated_at=now)
        media = "application/json"
    repo.record(principal, "audit_log.export", detail={"format": format, "rows": len(selected),
                                                      "category": category or "all"})
    return Response(body, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="audit-log-{_stamp()}.{format}"',
        "X-Retention-Days": str(retention), "Cache-Control": "no-store"})


@router.get("/security/audit-log/retention", response_model=RetentionOut)
def get_retention(principal=Depends(admin_principal), repo: AuditRepo = Depends(get_repo)) -> RetentionOut:
    return RetentionOut(audit_retention_days=repo.get_retention(principal))


@router.put("/security/audit-log/retention", response_model=RetentionOut)
def put_retention(body: RetentionIn, principal=Depends(fresh_admin_principal),
                  repo: AuditRepo = Depends(get_repo)) -> RetentionOut:
    before = repo.get_retention(principal)
    after = repo.set_retention(principal, body.audit_retention_days)
    repo.record(principal, "audit_log.retention_changed", detail={"before": before, "after": after})
    return RetentionOut(audit_retention_days=after)


@router.post("/security/sign-in-events", status_code=201)
def sign_in_event(body: SignInIn, request: Request, principal=Depends(user_principal),
                  repo: AuditRepo = Depends(get_repo)) -> dict[str, bool]:
    if principal.kind != "user":
        return {"recorded": False}                 # API keys do not sign in
    repo.record(principal, "auth.sign_in", detail={"method": body.method, **client_detail(request.scope)})
    return {"recorded": True}


__all__ = ["router", "get_repo", "admin_principal", "fresh_admin_principal", "user_principal"]
