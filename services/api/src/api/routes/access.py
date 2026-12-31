"""Access by role and department (brief 230).

GET    /access/me          who you are (department, level, admin) and what every page key is for you
GET    /access/matrix      the whole fixed table, the plant admins' widenings and whether you may change them
PUT    /access/grants      admin: widen one page for a department (and level); audited, never narrows
DELETE /access/grants      admin: back to the fixed table for one widening; audited
POST   /access/requests    anyone: a ticket for an admin asking to open a page

Server enforcement: ``enforce_access`` runs on every request of the app and acts only on the read routes listed in
``READ_RULES``: a department's data, another person's data and admin-only pages are answered by the same matrix as
the web (``rules.access``), people through ``can_see`` (brief 223). Other read routes are shared plant records or
check for themselves; ``tests/test_read_route_access.py`` keeps a reviewed decision for every one of them.
Writes stay with the 206 matrix. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from dataclasses import asdict
from typing import Any, Iterator, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from rules import access as R
from store import access as store_access
from store import org as store_org

from .. import access_reads
from ..core.auth import DEV_USER_ID, Principal, get_authenticator
from ..core.permissions import require_permission
from ..core.settings import get_settings
from ..db import tenant_db
from ..deps import require

router = APIRouter(prefix="/access", tags=["access"])
log = logging.getLogger("api.access")
Access = Literal["open", "read-only", "none"]

#: GET route template -> what decides it. "page:<key>" | "department:<path param>" | "person:<path param>".
READ_RULES: dict[str, str] = {
    "/departments/{department_key}/work": "department:department_key",
    "/departments/{department_key}/work-counts": "department:department_key",
    "/line-hub/members/{user_id}/owned": "person:user_id",
    "/settings/links": "page:audit",
    "/ai-usage": "page:settings",
    "/ai-usage/budget": "page:settings",
    "/api-keys": "page:settings",
    # Brief 246: specialist tools of another department refuse (the matrix says none); the web shows "Request access".
    "/cad/parts": "page:cad",
    "/cad/parts/{part_id}": "page:cad",
    "/cad/parts/{part_id}/files/{kind}": "page:cad",
    "/cad/templates": "page:cad",
    "/collector/connections": "page:connect-data",
    "/connections": "page:connect-data",
    "/connections/{connection_id}": "page:connect-data",
    "/connections/{connection_id}/browse": "page:connect-data",
    "/connections/{connection_id}/collector/map": "page:connect-data",
    "/connections/{connection_id}/counters": "page:connect-data",
    "/connections/{connection_id}/events": "page:connect-data",
    "/connections/{connection_id}/health": "page:data-health",
    "/connections/{connection_id}/identity": "page:connect-data",
    "/connections/{connection_id}/map": "page:connect-data",
    "/connections/{connection_id}/preview": "page:connect-data",
    "/migration/projects": "page:migrate",
    "/migration/projects/{project_id}": "page:migrate",
    "/migration/projects/{project_id}/steps": "page:migrate",
    "/migration/sources": "page:migrate",
    "/migration/templates": "page:migrate",
    "/sourcing/policy": "page:sourcing",
    "/sourcing/rfqs/{rfq_id}": "page:sourcing",
    "/sourcing/rfqs/{rfq_id}/messages": "page:sourcing",
    "/sourcing/suppliers": "page:sourcing",
    "/spares/stock/{stock_id}/movements": "page:spares",
}


class AccessRole(BaseModel):
    department: Optional[str]
    level: str
    admin: bool
    legacy_role: str
    org_configured: bool
    has_reports: bool
    contribution_off: bool


class AccessMe(BaseModel):
    user_id: str
    role: AccessRole
    pages: dict[str, Access]
    departments: dict[str, Access]
    department_ids: dict[str, str]
    visible_people: Optional[list[str]]          # None: everyone
    admin_name: str
    refused: list[str] = Field(default_factory=list)   # reads this person would be refused (api/access_reads.py)


class AccessGrant(BaseModel):
    page_key: str = Field(max_length=40)
    department: str = Field(max_length=40)
    level: Optional[str] = Field(default=None, max_length=20)
    access: Literal["read-only", "open"]


class AccessGrantKey(BaseModel):
    page_key: str = Field(max_length=40)
    department: str = Field(max_length=40)
    level: Optional[str] = Field(default=None, max_length=20)


class AccessRow(BaseModel):
    key: str
    label: str
    why: str
    widen: bool
    cells: dict[str, dict[str, Access]]


class AccessMatrix(BaseModel):
    rows: list[AccessRow]
    grants: list[AccessGrant]
    may_edit: bool


class AccessRequestIn(BaseModel):
    page_key: str = Field(max_length=40)
    your_name: str = Field(default="", max_length=120)


class AccessRequestOut(BaseModel):
    ticket_id: str
    number: int
    admin_name: str
    already: bool


class SqlSource:
    """One tenant session per request. Tests swap the factory for a fake with the same methods."""

    def __init__(self, s: Any):
        self.s = s
        self._chart = store_org.Org(s)

    def facts(self) -> store_access.Facts:
        return store_access.facts(self.s, self._chart)

    def grants(self) -> list[Any]:
        return store_access.grants(self.s)

    def views(self, me: str, admin: bool) -> dict[str, Any]:
        return access_reads.plant_views(self.s, me, admin)

    def add_grant(self, g: store_access.Grant) -> None:
        store_access.add_grant(self.s, g)

    def remove_grant(self, page: str, department: str, level: Optional[str]) -> None:
        store_access.remove_grant(self.s, page, department, level)

    def department_key(self, id_or_key: str) -> Optional[str]:
        return store_access.department_key(self.s, id_or_key, self._chart)

    def department_ids(self) -> dict[str, str]:
        return {d.id: d.key for d in self._chart.departments}

    def admin_name(self) -> str:
        found = store_access.admins(self.s)
        return found[0][1] if found else "your plant admin"

    def request_access(self, label: str, your_name: str) -> dict[str, Any]:
        return store_access.request_access(self.s, label=label, your_name=your_name)


@contextmanager
def _sql_source(principal: Any) -> Iterator[Any]:
    with tenant_db(principal) as s:
        yield SqlSource(s)


def get_source_factory() -> Any:
    return _sql_source


def _person_only(principal: Any) -> None:
    if principal.kind != "user" or principal.user_id is None:
        raise HTTPException(403, "These pages are for signed-in people.")


def viewer_of(f: store_access.Facts) -> R.Viewer:
    return R.viewer_for(department=f.department, level=f.level, persona=f.persona, org_configured=f.org_configured,
                        admin=f.admin, has_reports=f.has_reports, contribution_off=f.contribution_off)


def _grants(src: Any) -> list[R.Grant]:
    return [R.Grant(g.page_key, g.department, g.level, g.access) for g in src.grants()]


@router.get("/me", response_model=AccessMe)
def me(request: Request, principal=Depends(require("plant:read")),
       factory=Depends(get_source_factory)) -> AccessMe:
    _person_only(principal)
    with factory(principal) as src:
        f, grants = src.facts(), _grants(src)
        v = viewer_of(f)
        views = src.views(f.user_id, v.admin) if hasattr(src, "views") else None
        registered = set(access_reads.route_paths(request.app.routes))
        return AccessMe(
            user_id=f.user_id,
            role=AccessRole(department=v.department, level=v.level, admin=v.admin,
                            legacy_role=R.legacy_role(v.department), org_configured=f.org_configured,
                            has_reports=v.has_reports, contribution_off=v.contribution_off),
            pages={p.key: R.access_for(p.key, v, grants) for p in R.PAGES},
            departments={d: R.may_open_department(v, d, grants) for d in R.DEPARTMENTS},
            department_ids=src.department_ids(),
            visible_people=None if f.visible_people is None else list(f.visible_people),
            admin_name=src.admin_name(),
            refused=access_reads.refused_reads(principal, f, grants, registered, views))


def _matrix(src: Any, admin: bool) -> AccessMatrix:
    return AccessMatrix(rows=[AccessRow(**{k: r[k] for k in AccessRow.model_fields}) for r in R.table()],
                        grants=[AccessGrant(**asdict(g)) for g in src.grants()], may_edit=admin)


@router.get("/matrix", response_model=AccessMatrix)
def matrix(principal=Depends(require("plant:read")), factory=Depends(get_source_factory)) -> AccessMatrix:
    _person_only(principal)
    with factory(principal) as src:
        return _matrix(src, src.facts().admin)


admin_only = require_permission("permissions.edit")          # owners and admins only; nobody can be given it


@router.put("/grants", response_model=AccessMatrix)
def put_grant(body: AccessGrant, principal=Depends(admin_only), factory=Depends(get_source_factory)) -> AccessMatrix:
    try:
        R.check_grant(R.Grant(body.page_key, body.department, body.level, body.access))
    except R.CannotWiden as e:
        raise HTTPException(422, str(e))
    with factory(principal) as src:
        src.add_grant(store_access.Grant(body.page_key, body.department, body.level, body.access))
        return _matrix(src, True)


@router.delete("/grants", response_model=AccessMatrix)
def delete_grant(body: AccessGrantKey, principal=Depends(admin_only),
                 factory=Depends(get_source_factory)) -> AccessMatrix:
    with factory(principal) as src:
        src.remove_grant(body.page_key, body.department, body.level)
        return _matrix(src, True)


@router.post("/requests", response_model=AccessRequestOut, status_code=201)
def request_access(body: AccessRequestIn, principal=Depends(require("plant:read")),
                   factory=Depends(get_source_factory)) -> AccessRequestOut:
    _person_only(principal)
    page = R.BY_KEY.get(body.page_key)
    if page is None:
        raise HTTPException(422, "Unknown page")
    with factory(principal) as src:
        return AccessRequestOut(**src.request_access(page.label, body.your_name))


# ---- server enforcement ---------------------------------------------------------------------------------------------

def _decide(rule: str, src: Any, f: store_access.Facts, params: dict[str, str]) -> bool:
    kind, _, arg = rule.partition(":")
    v = viewer_of(f)
    if v.admin:
        return True
    if kind == "page":
        # Without an org chart there is no position to judge by; admin-only pages are still admin only.
        if not f.org_configured and R.BY_KEY[arg].widen:
            return True
        return R.access_for(arg, v, _grants(src)) != R.NONE
    if not f.org_configured:
        return True                                          # nothing to derive a department or a chain from
    if kind == "department":
        return R.may_open_department(v, src.department_key(params[arg]), _grants(src)) != R.NONE
    person = params[arg]
    return f.visible_people is None or person in f.visible_people


def enforce_access(request: Request, factory: Any = Depends(get_source_factory)) -> None:
    """App-wide. Routes not in ``READ_RULES`` return at once: no authentication, no database."""
    route = request.scope.get("route")
    rule = READ_RULES.get(getattr(route, "path", "")) if request.method == "GET" else None
    if rule is None:
        return
    authn = request.app.dependency_overrides.get(get_authenticator, get_authenticator)()
    principal: Principal = authn.authenticate(request)       # 401 as the route itself would
    # API keys are decided by their scopes; the local dev principal acts as an admin (as in core.permissions).
    if principal.kind == "service" or (principal.user_id == DEV_USER_ID and get_settings().APP_ENV == "dev"):
        return
    if factory is _sql_source and not get_settings().DATABASE_URL:
        return                                               # no database: the route answers for itself
    with factory(principal) as src:
        allowed = _decide(rule, src, src.facts(), request.path_params)
    if not allowed:
        log.info("access refused", extra={"rule": rule, "tenant_id_checked": principal.tenant_id})
        raise HTTPException(403, "You don't have access to this. Ask a plant admin if you need it.")


__all__ = ["READ_RULES", "enforce_access", "get_source_factory", "router", "viewer_of"]
