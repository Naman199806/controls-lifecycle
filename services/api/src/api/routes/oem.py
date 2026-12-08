"""OEM and integrator portal (brief 100). Two audiences, two auth scopes, one router.

OEM side (an OEM user: signed in, no tenant; scopes ``oem:read`` / ``oem:write`` in ``app_metadata.scopes``)
  POST /oem/orgs                                   operator (admin key): invited org + first owner code, once
  POST /oem/invites/redeem                         signed-in user joins the invite's org (not a plant user)
  GET  /oem/me                                     my orgs and role
  GET|POST /oem/orgs/{org_id}/invites              owner: invite a colleague (code shown once)
  GET|POST /oem/orgs/{org_id}/products             model families
  GET|POST /oem/orgs/{org_id}/publications         manuals, fault-code sets, service bulletins (drafts first)
  GET  /oem/publications/{id}                      with versions
  POST /oem/publications/{id}/versions|publish|withdraw
  GET  /oem/orgs/{org_id}/field-stats              anonymous aggregates (>= 3 plants per row, rules.anonymise)
  POST /oem/orgs/{org_id}/field-stats/refresh      recompute from the plants that opted in

Plant side (a plant user; plant:read / plant:write; tenant RLS). Line-first:
  GET    /oem-sharing                              every OEM and what this plant shares with it
  PUT    /oem-sharing/{org_id}                     opt in and choose (fault counts, part failures, MTBF, fixes)
  DELETE /oem-sharing/{org_id}                     revoke, at once
  GET    /lines/{line_id}/oem/publications         published OEM documents for this line's machines (by model)
  GET    /lines/{line_id}/oem/bulletins            service bulletins that affect this line's machines
  GET    /lines/{line_id}/oem/fault-codes          OEM-published fault codes for one machine (origin "oem")

An OEM user is never a tenant member, so tenant tables are empty for them under RLS; a plant user's token
lacks the oem scopes, so every /oem route answers 403. OEMs never see a plant's name, people, free text or
documents: field stats are aggregates only. Nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ..core.auth import Authenticator, get_authenticator
from ..db import get_engine, tenant_db
from ..deps import require

log = logging.getLogger("api.oem")

OEM_READ = "oem:read"
OEM_WRITE = "oem:write"
SIGNUP_PATH = "/oem/join"

router = APIRouter(tags=["oem"])

Kind = Literal["manual", "fault_code_set", "service_bulletin"]
Role = Literal["owner", "publisher", "viewer"]
Severity = Literal["info", "advisory", "urgent"]
StatKind = Literal["fault_code", "part_interval", "mtbf", "common_fix"]


# ---- who is calling (OEM side) -----------------------------------------------------------------------------

@dataclass(frozen=True)
class OemCaller:
    user_id: str
    scopes: frozenset[str]


def _verified_claims_without_tenant(authn: Authenticator, request: Request) -> Optional[dict]:
    """Verified JWT claims for a token that only lacks a tenant claim (OEM users have none); None otherwise."""
    from ..core import auth as core_auth

    cfg = authn.config
    scheme, _, token = (request.headers.get("authorization") or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip() or not (cfg.jwt_secret or cfg.jwks_url):
        return None
    try:
        if cfg.jwt_secret:
            claims = core_auth._decode_hs256(token.strip(), cfg.jwt_secret)
        else:
            claims = core_auth._decode_jwks(token.strip(), cfg.jwks_url, cfg.jwt_audience, cfg.jwt_issuer)
        core_auth._check_claims(claims, cfg)
    except core_auth._Invalid:
        return None
    return claims


def _uuid(v: Any) -> Optional[str]:
    try:
        return str(UUID(str(v)))
    except (TypeError, ValueError):
        return None


def oem_user(scope: Optional[str]):
    """Dependency: a signed-in user (JWT, with or without a tenant claim) holding ``scope`` (None: any user).

    API keys are refused (OEM access is personal). The scope comes from ``app_metadata.scopes``, which only
    the auth server sets; plant tokens do not carry oem scopes."""

    def dependency(request: Request, authn: Authenticator = Depends(get_authenticator)) -> OemCaller:
        try:
            p = authn.authenticate(request)
            kind, uid, scopes = p.kind, p.user_id, frozenset(p.scopes)
        except HTTPException as exc:
            if exc.status_code != 401:
                raise
            claims = _verified_claims_without_tenant(authn, request)
            if claims is None:
                raise
            meta = claims.get("app_metadata") if isinstance(claims.get("app_metadata"), dict) else {}
            raw = meta.get("scopes", [])
            scopes = frozenset(x for x in raw if isinstance(x, str)) if isinstance(raw, list) else frozenset()
            kind, uid = "user", claims.get("sub")
        uid = _uuid(uid)
        if kind != "user" or uid is None:
            raise HTTPException(403, "The OEM portal needs a signed-in person, not a key")
        if scope is not None and scope not in scopes:
            log.info("oem forbidden", extra={"scope": scope})
            raise HTTPException(403, "Not allowed to perform this action")
        request.state.user_id = uid
        return OemCaller(user_id=uid, scopes=scopes)

    return dependency


def _oem_db(caller: OemCaller):
    from store.oem import oem_session
    return oem_session(get_engine(), caller.user_id)


def _svc_db():
    from store import service_session
    return service_session(get_engine())


# ---- models ------------------------------------------------------------------------------------------------

class OrgCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=200, description="Full name, as plants write it on machines")
    invite_days: int = Field(14, ge=1, le=90)


class OrgOut(BaseModel):
    id: UUID
    name: str
    status: str
    created_at: datetime
    activated_at: Optional[datetime] = None


class OrgCreated(BaseModel):
    org: OrgOut
    invite_code: str = Field(description="Shown once. Only its hash is stored.")
    signup_path: str


class RedeemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=8, max_length=200)


class MembershipOut(BaseModel):
    org: OrgOut
    role: str


class MeOut(BaseModel):
    user_id: str
    can_write: bool
    orgs: list[MembershipOut]


class InviteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Role = "publisher"
    label: Optional[str] = Field(None, max_length=200)
    days: int = Field(14, ge=1, le=90)


class OemInviteOut(BaseModel):
    id: UUID
    role: str
    label: Optional[str] = None
    expires_at: datetime
    created_at: datetime
    used: bool


class OemInviteCreated(BaseModel):
    invite: OemInviteOut
    code: str = Field(description="Shown once. Only its hash is stored.")
    signup_path: str


class InviteList(BaseModel):
    items: list[OemInviteOut]


class ProductIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(min_length=1, max_length=200)
    family: Optional[str] = Field(None, max_length=200)
    category: Optional[str] = Field(None, max_length=60)


class ProductOut(BaseModel):
    id: UUID
    model: str
    family: Optional[str] = None
    category: Optional[str] = None
    created_at: datetime


class ProductList(BaseModel):
    items: list[ProductOut]


class PublicationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: UUID
    kind: Kind
    title: str = Field(min_length=1, max_length=300)
    severity: Optional[Severity] = None
    body: dict[str, Any] = Field(description="manual: {url, revision, language, pages}; fault_code_set: "
                                             "{codes: [{code, meaning, causes, remedy}]}; service_bulletin: "
                                             "{summary, action, url}")
    notes: Optional[str] = Field(None, max_length=2000)


class VersionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: dict[str, Any]
    notes: Optional[str] = Field(None, max_length=2000)
    title: Optional[str] = Field(None, max_length=300)


class OemVersionOut(BaseModel):
    version: int
    body: dict[str, Any]
    notes: Optional[str] = None
    created_at: datetime


class PublicationOut(BaseModel):
    id: UUID
    oem_org_id: UUID
    oem_name: str
    product_id: UUID
    model: str
    kind: str
    title: str
    status: str
    severity: Optional[str] = None
    current_version: int
    published_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    source_label: str = Field(description="Trust label: 'Published by <OEM>' (outranks AI extraction)")
    body: Optional[dict[str, Any]] = None
    versions: list[OemVersionOut] = []


class PublicationPage(BaseModel):
    items: list[PublicationOut]
    next_cursor: Optional[str] = None


class Reach(BaseModel):
    """How many plants (companies) run this model. A number only from k = 3 up, else just 'fewer than 3'."""
    k: int
    plants: Optional[int] = None
    fewer_than_k: bool


class PublishOut(BaseModel):
    publication: PublicationOut
    reach: Optional[Reach] = None


class FieldStatOut(BaseModel):
    product_id: UUID
    model: str
    kind: str
    key: str
    category: Optional[str] = None
    plant_count: int
    event_count: int
    value: Optional[float] = None
    window_days: int
    computed_at: datetime


class FieldStatsOut(BaseModel):
    k: int
    source: str
    computed_at: Optional[datetime] = None
    items: list[FieldStatOut]


class RefreshIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    window_days: int = Field(365, ge=30, le=3660)


class RefreshOut(BaseModel):
    k: int
    written: int
    suppressed: int
    enough_plants: bool = Field(description="True when at least k plants contributed to some model")
    window_days: int


class ShareIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fault_counts: bool = False
    part_failures: bool = False
    mtbf: bool = False
    fixes: bool = False


class ShareOut(BaseModel):
    oem_org_id: UUID
    oem_name: str
    opted_in: bool
    fault_counts: bool
    part_failures: bool
    mtbf: bool
    fixes: bool
    opted_in_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    never_shared: list[str] = Field(description="What is never shared, whatever the choices")


class ShareList(BaseModel):
    items: list[ShareOut]


class MachineRef(BaseModel):
    id: UUID
    name: str


class LinePublicationOut(BaseModel):
    publication: PublicationOut
    machines: list[MachineRef]


class LinePublicationList(BaseModel):
    line_id: UUID
    items: list[LinePublicationOut]


class OemFaultCodeOut(BaseModel):
    code: str
    code_key: str
    meaning: Optional[str] = None
    causes: list[str]
    remedy: Optional[str] = None
    origin: Literal["oem"]
    rank: int
    source_label: str
    oem_name: str
    model: str
    publication_id: UUID
    publication_title: str
    version: int


class OemFaultCodeList(BaseModel):
    machine_id: UUID
    items: list[OemFaultCodeOut]


NEVER_SHARED = ["plant, line and machine names", "people", "free text (notes, root-cause text, summaries)",
                "documents and files"]


def _org_out(o) -> OrgOut:
    return OrgOut(id=o.id, name=o.name, status=o.status, created_at=o.created_at, activated_at=o.activated_at)


def _pub_out(p, *, with_versions: bool = True) -> PublicationOut:
    return PublicationOut(
        id=p.id, oem_org_id=p.oem_org_id, oem_name=p.oem_name, product_id=p.product_id, model=p.model, kind=p.kind,
        title=p.title, status=p.status, severity=p.severity, current_version=p.current_version,
        published_at=p.published_at, created_at=p.created_at, updated_at=p.updated_at,
        source_label=f"Published by {p.oem_name}", body=p.body,
        versions=[OemVersionOut(version=v.version, body=v.body, notes=v.notes, created_at=v.created_at)
                  for v in p.versions] if with_versions else [])


def _invite_out(i) -> OemInviteOut:
    return OemInviteOut(id=i.id, role=i.role, label=i.label, expires_at=i.expires_at, created_at=i.created_at,
                     used=i.used_at is not None)


def _share_out(sh) -> ShareOut:
    return ShareOut(oem_org_id=sh.oem_org_id, oem_name=sh.oem_name, opted_in=sh.opted_in,
                    fault_counts=sh.fault_counts, part_failures=sh.part_failures, mtbf=sh.mtbf, fixes=sh.fixes,
                    opted_in_at=sh.opted_in_at, revoked_at=sh.revoked_at, updated_at=sh.updated_at,
                    never_shared=NEVER_SHARED)


# ---- operator + signup -------------------------------------------------------------------------------------

@router.post("/oem/orgs", response_model=OrgCreated, status_code=201)
def create_oem_org(body: OrgCreate, principal=Depends(require("admin"))) -> OrgCreated:
    """Operator only (an admin API key): OEM signup is invite-only for now."""
    from store import oem as store_oem

    with _svc_db() as s:
        org, code = store_oem.create_org(s, body.name, invite_days=body.invite_days)
    log.info("oem org invited", extra={"oem_org_id": str(org.id)})
    return OrgCreated(org=_org_out(org), invite_code=code, signup_path=SIGNUP_PATH)


@router.post("/oem/invites/redeem", response_model=MembershipOut)
def redeem_oem_invite(body: RedeemIn, caller: OemCaller = Depends(oem_user(None))) -> MembershipOut:
    from store import oem as store_oem

    with _svc_db() as s:
        m = store_oem.redeem_invite(s, body.code, UUID(caller.user_id))
    log.info("oem invite redeemed", extra={"oem_org_id": str(m.org.id)})
    return MembershipOut(org=_org_out(m.org), role=m.role)


@router.get("/oem/me", response_model=MeOut)
def oem_me(caller: OemCaller = Depends(oem_user(OEM_READ))) -> MeOut:
    from store import oem as store_oem

    with _oem_db(caller) as s:
        orgs = store_oem.my_orgs(s)
    return MeOut(user_id=caller.user_id, can_write=OEM_WRITE in caller.scopes,
                 orgs=[MembershipOut(org=_org_out(m.org), role=m.role) for m in orgs])


@router.get("/oem/orgs/{org_id}/invites", response_model=InviteList)
def list_oem_invites(org_id: UUID, caller: OemCaller = Depends(oem_user(OEM_READ))) -> InviteList:
    from store import oem as store_oem

    with _oem_db(caller) as s:
        return InviteList(items=[_invite_out(i) for i in store_oem.list_invites(s, org_id)])


@router.post("/oem/orgs/{org_id}/invites", response_model=OemInviteCreated, status_code=201)
def create_oem_invite(org_id: UUID, body: InviteIn,
                      caller: OemCaller = Depends(oem_user(OEM_WRITE))) -> OemInviteCreated:
    from store import oem as store_oem

    with _svc_db() as s:
        inv, code = store_oem.create_member_invite(s, org_id, UUID(caller.user_id), body.role, label=body.label,
                                                   days=body.days)
    return OemInviteCreated(invite=_invite_out(inv), code=code, signup_path=SIGNUP_PATH)


# ---- products and publications -----------------------------------------------------------------------------

@router.get("/oem/orgs/{org_id}/products", response_model=ProductList)
def list_oem_products(org_id: UUID, caller: OemCaller = Depends(oem_user(OEM_READ))) -> ProductList:
    from store import oem as store_oem

    with _oem_db(caller) as s:
        items = store_oem.list_products(s, org_id)
    return ProductList(items=[ProductOut(id=p.id, model=p.model, family=p.family, category=p.category,
                                         created_at=p.created_at) for p in items])


@router.post("/oem/orgs/{org_id}/products", response_model=ProductOut, status_code=201)
def create_oem_product(org_id: UUID, body: ProductIn, caller: OemCaller = Depends(oem_user(OEM_WRITE))) -> ProductOut:
    from store import oem as store_oem

    with _oem_db(caller) as s:
        p = store_oem.create_product(s, org_id, body.model, family=body.family, category=body.category)
    return ProductOut(id=p.id, model=p.model, family=p.family, category=p.category, created_at=p.created_at)


@router.get("/oem/orgs/{org_id}/publications", response_model=PublicationPage)
def list_oem_publications(org_id: UUID, kind: Optional[Kind] = None, product_id: Optional[UUID] = None,
                          cursor: Optional[str] = None, limit: int = Query(50, ge=1, le=200),
                          caller: OemCaller = Depends(oem_user(OEM_READ))) -> PublicationPage:
    from store import oem as store_oem

    with _oem_db(caller) as s:
        page = store_oem.list_publications(s, org_id, kind=kind, product_id=product_id, cursor=cursor, limit=limit)
    return PublicationPage(items=[_pub_out(p, with_versions=False) for p in page.items], next_cursor=page.next_cursor)


@router.post("/oem/orgs/{org_id}/publications", response_model=PublicationOut, status_code=201)
def create_oem_publication(org_id: UUID, body: PublicationIn,
                           caller: OemCaller = Depends(oem_user(OEM_WRITE))) -> PublicationOut:
    from store import oem as store_oem

    with _oem_db(caller) as s:
        p = store_oem.create_publication(s, org_id, body.product_id, body.kind, body.title, body.body,
                                         severity=body.severity, notes=body.notes)
    return _pub_out(p)


@router.get("/oem/publications/{publication_id}", response_model=PublicationOut)
def get_oem_publication(publication_id: UUID, caller: OemCaller = Depends(oem_user(OEM_READ))) -> PublicationOut:
    from store import oem as store_oem

    with _oem_db(caller) as s:
        return _pub_out(store_oem.get_publication(s, publication_id))


@router.post("/oem/publications/{publication_id}/versions", response_model=PublicationOut, status_code=201)
def add_oem_version(publication_id: UUID, body: VersionIn,
                    caller: OemCaller = Depends(oem_user(OEM_WRITE))) -> PublicationOut:
    from store import oem as store_oem

    with _oem_db(caller) as s:
        return _pub_out(store_oem.add_version(s, publication_id, body.body, notes=body.notes, title=body.title))


def _reach(publication_id: UUID) -> Reach:
    from rules import anonymise
    from store import oem as store_oem

    with _svc_db() as s:
        n = store_oem.bulletin_reach(s, publication_id)
    k = anonymise.K_MIN_PLANTS
    return Reach(k=k, plants=n if n >= k else None, fewer_than_k=n < k)


@router.post("/oem/publications/{publication_id}/publish", response_model=PublishOut)
def publish_oem_publication(publication_id: UUID, caller: OemCaller = Depends(oem_user(OEM_WRITE))) -> PublishOut:
    """Publish the draft. A service bulletin then shows on every plant line that runs the model (matched by
    OEM name and model); the OEM learns how many plants that is only from 3 up."""
    from store import oem as store_oem

    with _oem_db(caller) as s:
        p = store_oem.publish(s, publication_id)
    reach = _reach(publication_id) if p.kind == "service_bulletin" else None
    log.info("oem publication published", extra={"publication_id": str(publication_id), "kind": p.kind})
    return PublishOut(publication=_pub_out(p), reach=reach)


@router.post("/oem/publications/{publication_id}/withdraw", response_model=PublicationOut)
def withdraw_oem_publication(publication_id: UUID,
                             caller: OemCaller = Depends(oem_user(OEM_WRITE))) -> PublicationOut:
    from store import oem as store_oem

    with _oem_db(caller) as s:
        return _pub_out(store_oem.withdraw(s, publication_id))


# ---- field stats -------------------------------------------------------------------------------------------

@router.get("/oem/orgs/{org_id}/field-stats", response_model=FieldStatsOut)
def get_oem_field_stats(org_id: UUID, product_id: Optional[UUID] = None, kind: Optional[StatKind] = None,
                        caller: OemCaller = Depends(oem_user(OEM_READ))) -> FieldStatsOut:
    from rules import anonymise
    from store import oem as store_oem

    with _oem_db(caller) as s:
        got = store_oem.list_field_stats(s, org_id, product_id=product_id, kind=kind)
    items = [FieldStatOut(product_id=r.product_id, model=r.model, kind=r.kind, key=r.key, category=r.category,
                          plant_count=r.plant_count, event_count=r.event_count, value=r.value,
                          window_days=r.window_days, computed_at=r.computed_at) for r in got]
    return FieldStatsOut(k=anonymise.K_MIN_PLANTS, source=anonymise.ANONYMISE_SOURCE,
                         computed_at=max((r.computed_at for r in got), default=None), items=items)


def refresh_field_stats(engine, org_id: UUID, window_days: int) -> RefreshOut:
    """Contributions (per company, only what each opted into) -> rules.anonymise -> aggregates stored.
    Raw contributions never leave this function. Also callable from a worker job (integration notes)."""
    from rules import anonymise
    from store import oem as store_oem
    from store import service_session

    with service_session(engine) as s:
        raw = store_oem.field_contributions(s, org_id, window_days=window_days)
        product_ids = {c.model: c.product_id for c in raw}
        result = anonymise.aggregate(
            anonymise.PlantContribution(plant_key=c.plant_key, model=c.model, fault_counts=c.fault_counts,
                                        part_intervals_days=c.part_intervals_days, failures=c.failures,
                                        operating_days=c.operating_days, fix_categories=c.fix_categories)
            for c in raw)
        written = store_oem.replace_field_stats(s, org_id, result.stats, window_days=window_days,
                                                product_ids=product_ids)
    log.info("oem field stats refreshed", extra={"oem_org_id": str(org_id), "rows": written,
                                                  "suppressed": result.suppressed})
    return RefreshOut(k=result.k, written=written, suppressed=result.suppressed,
                      enough_plants=written > 0, window_days=window_days)


@router.post("/oem/orgs/{org_id}/field-stats/refresh", response_model=RefreshOut)
def refresh_oem_field_stats(org_id: UUID, body: Optional[RefreshIn] = None,
                            caller: OemCaller = Depends(oem_user(OEM_WRITE))) -> RefreshOut:
    from store import oem as store_oem

    with _oem_db(caller) as s:
        store_oem.require_writer(s, org_id)
    return refresh_field_stats(get_engine(), org_id, (body or RefreshIn()).window_days)


# ---- plant side --------------------------------------------------------------------------------------------

@router.get("/oem-sharing", response_model=ShareList)
def list_oem_sharing(principal=Depends(require("plant:read"))) -> ShareList:
    from store import oem as store_oem

    with tenant_db(principal) as s:
        return ShareList(items=[_share_out(sh) for sh in store_oem.list_shares(s)])


@router.put("/oem-sharing/{org_id}", response_model=ShareOut)
def set_oem_sharing(org_id: UUID, body: ShareIn, principal=Depends(require("plant:write"))) -> ShareOut:
    from store import oem as store_oem

    with tenant_db(principal) as s:
        sh = store_oem.set_share(s, org_id, fault_counts=body.fault_counts, part_failures=body.part_failures,
                                 mtbf=body.mtbf, fixes=body.fixes)
    log.info("oem sharing set", extra={"oem_org_id": str(org_id), "opted_in": sh.opted_in})
    return _share_out(sh)


@router.delete("/oem-sharing/{org_id}", response_model=ShareOut)
def revoke_oem_sharing(org_id: UUID, principal=Depends(require("plant:write"))) -> ShareOut:
    from store import oem as store_oem

    with tenant_db(principal) as s:
        sh = store_oem.revoke_share(s, org_id)
    log.info("oem sharing revoked", extra={"oem_org_id": str(org_id)})
    return _share_out(sh)


def _line_pubs(principal, line_id: UUID, kind: Optional[str]) -> LinePublicationList:
    from store import oem as store_oem

    with tenant_db(principal) as s:
        got = store_oem.line_publications(s, line_id, kind=kind)
    return LinePublicationList(line_id=line_id, items=[
        LinePublicationOut(publication=_pub_out(lp.publication, with_versions=False),
                           machines=[MachineRef(id=m.id, name=m.name) for m in lp.machines]) for lp in got])


@router.get("/lines/{line_id}/oem/publications", response_model=LinePublicationList)
def line_oem_publications(line_id: UUID, kind: Optional[Kind] = None,
                          principal=Depends(require("plant:read"))) -> LinePublicationList:
    return _line_pubs(principal, line_id, kind)


@router.get("/lines/{line_id}/oem/bulletins", response_model=LinePublicationList)
def line_oem_bulletins(line_id: UUID, principal=Depends(require("plant:read"))) -> LinePublicationList:
    return _line_pubs(principal, line_id, "service_bulletin")


@router.get("/lines/{line_id}/oem/fault-codes", response_model=OemFaultCodeList)
def line_oem_fault_codes(line_id: UUID, machine_id: UUID, code: Optional[str] = Query(None, max_length=40),
                         principal=Depends(require("plant:read"))) -> OemFaultCodeList:
    from store import oem as store_oem

    with tenant_db(principal) as s:
        got = store_oem.machine_fault_codes(s, machine_id, code=code, line_id=line_id)
    return OemFaultCodeList(machine_id=machine_id, items=[
        OemFaultCodeOut(code=f.code, code_key=f.code_key, meaning=f.meaning, causes=list(f.causes), remedy=f.remedy,
                        origin="oem", rank=f.rank, source_label=f"Published by {f.oem_name}", oem_name=f.oem_name,
                        model=f.model, publication_id=f.publication_id, publication_title=f.publication_title,
                        version=f.version) for f in got])

# Old names kept as aliases: the classes were renamed so OpenAPI schema names stay unique.
InviteCreated = OemInviteCreated
InviteOut = OemInviteOut
VersionOut = OemVersionOut
