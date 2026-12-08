"""OEM and integrator portal (brief 100): OEM orgs, members, products, publications, plant sharing, field stats.

Three kinds of session, three kinds of caller:

  * ``oem_session(engine, user_id)``: an OEM user. Postgres RLS shows the rows of the OEM orgs they belong to
    (``my_oem_org_ids()``); they are never tenant members, so tenant tables return nothing.
  * ``TenantSession`` (``store.tenant_session``): a plant user. Shares (``tenant_oem_share``) are theirs; they
    read published publications and product names to match their own machines by OEM name and model.
  * ``ServiceSession``: the operator (create an OEM org and its first invite), invite redemption, bulletin reach
    and the field-stats job. ``field_contributions`` reads the plants that opted in, per company, and only the
    shares they opted into; the API turns them into anonymous aggregates with ``rules.anonymise`` (at least
    3 plants per row) and ``replace_field_stats`` stores only those aggregates.

Publications: a manual (link + revision), a fault-code set (codes with meaning, causes, remedy) or a service
bulletin (summary, action, severity) for one product. Versions are insert-only; publishing makes the latest
version visible to plants. A fault code published by the OEM outranks one extracted by AI (``ORIGIN_RANK``).
Nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import builtins
import hashlib
import json
import re
import secrets
from collections import defaultdict
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from uuid import UUID

from sqlalchemy import Connection, Engine, text

from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import ServiceSession, TenantSession
from .tenants import TenantForbidden
from .walkdowns import uuid7

ROLES = ("owner", "publisher", "viewer")
WRITE_ROLES = ("owner", "publisher")
KINDS = ("manual", "fault_code_set", "service_bulletin")
SEVERITIES = ("info", "advisory", "urgent")
STATUSES = ("draft", "published", "withdrawn")
SHARE_FIELDS = ("fault_counts", "part_failures", "mtbf", "fixes")
STAT_KINDS = ("fault_code", "part_interval", "mtbf", "common_fix")
#: Fault-code origins, best first: the OEM's own publication outranks a confirmed rule extraction and AI.
ORIGIN_RANK = {"oem": 0, "rule": 1, "ai": 2}
INVITE_PREFIX = "oem_"
INVITE_DAYS = 14
MAX_CODES = 2000
MAX_WINDOW_DAYS = 3660
DEFAULT_WINDOW_DAYS = 365
PUB_COLS = ("p.id, p.oem_org_id, p.product_id, p.kind, p.title, p.status, p.severity, p.current_version, "
            "p.published_at, p.created_at, p.updated_at, pr.model, o.name as oem_name")


class OemForbidden(TenantForbidden):
    """Not a member of this OEM org, or the member's role cannot do this; or a plant user redeeming an OEM invite.
    Same code as TenantForbidden (STORE_FORBIDDEN, 403)."""


# ---- sessions ----------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class OemSession:
    conn: Connection
    user_id: UUID


def oem_claims_json(user_id: UUID | str) -> str:
    """JWT claims for an OEM user: a subject, no tenant."""
    return json.dumps({"sub": str(user_id), "role": "authenticated"}, sort_keys=True)


@contextmanager
def oem_session(engine: Engine, user_id: UUID | str) -> Iterator[OemSession]:
    """One transaction as OEM user ``user_id`` under RLS (role ``authenticated``, no tenant claim)."""
    uid = UUID(str(user_id))
    with engine.begin() as conn:
        conn.execute(text("select set_config('request.jwt.claims', :c, true)"), {"c": oem_claims_json(uid)})
        conn.execute(text("set local role authenticated"))
        yield OemSession(conn, uid)


# ---- records -----------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class OemOrg:
    id: UUID
    name: str
    status: str
    created_at: datetime
    activated_at: Optional[datetime]


@dataclass(frozen=True)
class Membership:
    org: OemOrg
    role: str


@dataclass(frozen=True)
class Invite:
    id: UUID
    oem_org_id: UUID
    role: str
    label: Optional[str]
    expires_at: datetime
    created_at: datetime
    used_at: Optional[datetime]


@dataclass(frozen=True)
class Product:
    id: UUID
    oem_org_id: UUID
    model: str
    family: Optional[str]
    category: Optional[str]
    created_at: datetime


@dataclass(frozen=True)
class Version:
    version: int
    body: dict[str, Any]
    notes: Optional[str]
    created_at: datetime


@dataclass(frozen=True)
class Publication:
    id: UUID
    oem_org_id: UUID
    oem_name: str
    product_id: UUID
    model: str
    kind: str
    title: str
    status: str
    severity: Optional[str]
    current_version: int
    published_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime
    body: Optional[dict[str, Any]] = None              # the current version's body, when loaded
    versions: tuple[Version, ...] = ()


@dataclass(frozen=True)
class Share:
    oem_org_id: UUID
    oem_name: str
    opted_in: bool
    fault_counts: bool
    part_failures: bool
    mtbf: bool
    fixes: bool
    opted_in_at: Optional[datetime]
    revoked_at: Optional[datetime]
    updated_at: Optional[datetime]


@dataclass(frozen=True)
class MatchedMachine:
    id: UUID
    name: str
    line_id: UUID


@dataclass(frozen=True)
class LinePublication:
    publication: Publication
    machines: tuple[MatchedMachine, ...]


@dataclass(frozen=True)
class OemFaultCode:
    code: str
    code_key: str
    meaning: Optional[str]
    causes: tuple[str, ...]
    remedy: Optional[str]
    origin: str                 # always "oem"
    rank: int                   # ORIGIN_RANK["oem"]
    oem_name: str
    model: str
    publication_id: UUID
    publication_title: str
    version: int


@dataclass(frozen=True)
class FieldStatRow:
    id: UUID
    product_id: UUID
    model: str
    kind: str
    key: str
    category: Optional[str]
    plant_count: int
    event_count: int
    value: Optional[float]
    window_days: int
    computed_at: datetime


@dataclass
class RawContribution:
    """One company's opted-in data about one product. Internal to the stats job; never returned to an OEM."""

    plant_key: str
    product_id: UUID
    model: str
    fault_counts: dict[str, int] = field(default_factory=dict)
    part_intervals_days: dict[str, list[float]] = field(default_factory=dict)
    failures: int = 0
    operating_days: float = 0.0
    fix_categories: dict[str, dict[str, int]] = field(default_factory=dict)


# ---- helpers -----------------------------------------------------------------------------------------------

def _bad(name: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name, **details})


def _text(v: Any, name: str, max_len: int, *, required: bool = False, min_len: int = 1) -> Optional[str]:
    t = " ".join(str(v).split()) if v is not None else ""
    if not t:
        if required:
            raise _bad(name, f"{name} is required")
        return None
    if len(t) < min_len or len(t) > max_len:
        raise _bad(name, f"{name} must be {min_len} to {max_len} characters")
    return t


def _para(v: Any, name: str, max_len: int) -> Optional[str]:
    t = str(v).strip() if v is not None else ""
    if not t:
        return None
    if len(t) > max_len:
        raise _bad(name, f"{name} must be at most {max_len} characters")
    return t


def hash_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def code_key(raw: str) -> str:
    """Fault-code lookup key, the fault-code library's: 'E-101' == 'e 101' -> 'E101'; 'AL.016' -> 'AL16'."""
    s = re.sub(r"[^A-Z0-9]", "", (raw or "").upper())
    return re.sub(r"(?<!\d)0+(?=\d)", "", s)


def _org(r) -> OemOrg:
    return OemOrg(id=r.id, name=r.name, status=r.status, created_at=r.created_at, activated_at=r.activated_at)


def _product(r) -> Product:
    return Product(id=r.id, oem_org_id=r.oem_org_id, model=r.model, family=r.family, category=r.category,
                   created_at=r.created_at)


def _pub(r, body=None, versions=()) -> Publication:
    return Publication(
        id=r.id, oem_org_id=r.oem_org_id, oem_name=r.oem_name, product_id=r.product_id, model=r.model, kind=r.kind,
        title=r.title, status=r.status, severity=r.severity, current_version=r.current_version,
        published_at=r.published_at, created_at=r.created_at, updated_at=r.updated_at, body=body,
        versions=tuple(versions))


def _invite(r) -> Invite:
    return Invite(id=r.id, oem_org_id=r.oem_org_id, role=r.role, label=r.label, expires_at=r.expires_at,
                  created_at=r.created_at, used_at=r.used_at)


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---- operator + invites (service session) ------------------------------------------------------------------

def _new_invite(s: ServiceSession, org_id: UUID, role: str, *, label: Optional[str], days: int,
                created_by: Optional[UUID]) -> tuple[Invite, str]:
    if role not in ROLES:
        raise _bad("role", "unknown role", allowed=list(ROLES))
    if not 1 <= int(days) <= 90:
        raise _bad("days", "an invite lasts 1 to 90 days")
    code = INVITE_PREFIX + secrets.token_urlsafe(24)
    r = one_or_none(
        s, "insert into oem_invite (id, oem_org_id, role, code_hash, label, expires_at, created_by) "
           "values (:id, :o, :r, :h, :l, now() + make_interval(days => :d), :by) "
           "returning id, oem_org_id, role, label, expires_at, created_at, used_at",
        id=uuid7(), o=org_id, r=role, h=hash_code(code), l=_text(label, "label", 200), d=int(days), by=created_by)
    return _invite(r), code


def create_org(s: ServiceSession, name: str, *, invite_days: int = INVITE_DAYS) -> tuple[OemOrg, str]:
    """Operator: an invited OEM org and its first (owner) invite code, shown once. Invite-only signup."""
    nm = _text(name, "name", 200, required=True, min_len=2)
    if one_or_none(s, "select 1 from oem_org where lower(name) = lower(:n)", n=nm) is not None:
        raise _bad("name", "an OEM org with this name exists")
    r = one_or_none(s, "insert into oem_org (id, name) values (:id, :n) "
                       "returning id, name, status, created_at, activated_at", id=uuid7(), n=nm)
    _inv, code = _new_invite(s, r.id, "owner", label="first owner", days=invite_days, created_by=None)
    return _org(r), code


def create_member_invite(s: ServiceSession, org_id: UUID, actor: UUID, role: str, *,
                         label: Optional[str] = None, days: int = INVITE_DAYS) -> tuple[Invite, str]:
    """An owner invites a colleague. The code is shown once; only its hash is stored."""
    _require_role(s, org_id, actor, ("owner",))
    return _new_invite(s, org_id, role, label=label, days=days, created_by=actor)


def redeem_invite(s: ServiceSession, code: str, user_id: UUID) -> Membership:
    """The signed-in user joins the invite's org. Unknown, used or expired codes are all 'not found'.

    A plant user (tenant member) cannot join an OEM org: OEM and plant identities stay separate."""
    c = (code or "").strip()
    if not c.startswith(INVITE_PREFIX) or len(c) > 200:
        raise StoreNotFound("invite not found")
    inv = one_or_none(s, "select id, oem_org_id, role, expires_at, used_at from oem_invite "
                         "where code_hash = :h for update", h=hash_code(c))
    if inv is None or inv.used_at is not None or inv.expires_at <= _now():
        raise StoreNotFound("invite not found")
    if one_or_none(s, "select 1 from tenant_member where user_id = :u", u=user_id) is not None:
        raise OemForbidden("a plant account cannot join an OEM org; sign in with a separate OEM account",
                           details={"reason": "plant_member"})
    org = one_or_none(s, "select status from oem_org where id = :o", o=inv.oem_org_id)
    if org is None or org.status == "suspended":
        raise StoreNotFound("invite not found")
    execute(s, "insert into oem_member (oem_org_id, user_id, role) values (:o, :u, :r) "
               "on conflict (oem_org_id, user_id) do update set role = excluded.role",
            o=inv.oem_org_id, u=user_id, r=inv.role)
    execute(s, "update oem_invite set used_by = :u, used_at = now() where id = :i", u=user_id, i=inv.id)
    execute(s, "update oem_org set status = 'active', activated_at = coalesce(activated_at, now()) "
               "where id = :o and status = 'invited'", o=inv.oem_org_id)
    r = one_or_none(s, "select id, name, status, created_at, activated_at from oem_org where id = :o", o=inv.oem_org_id)
    return Membership(org=_org(r), role=inv.role)


def is_oem_member(s: ServiceSession, user_id: UUID) -> bool:
    return one_or_none(s, "select 1 from oem_member where user_id = :u", u=user_id) is not None


def _require_role(s: OemSession | ServiceSession, org_id: UUID, user_id: UUID, allowed: Sequence[str]) -> str:
    r = one_or_none(s, "select m.role from oem_member m join oem_org o on o.id = m.oem_org_id "
                       "where m.oem_org_id = :o and m.user_id = :u and o.status = 'active'", o=org_id, u=user_id)
    if r is None:
        raise StoreNotFound("OEM org not found", details={"table": "oem_org", "id": str(org_id)})
    if r.role not in allowed:
        raise OemForbidden("your role in this OEM org cannot do this", details={"role": r.role})
    return r.role


# ---- OEM member (RLS) --------------------------------------------------------------------------------------

def my_orgs(s: OemSession) -> builtins.list[Membership]:
    got = rows(s, "select o.id, o.name, o.status, o.created_at, o.activated_at, m.role from oem_org o "
                  "join oem_member m on m.oem_org_id = o.id where m.user_id = :u order by o.name", u=s.user_id)
    return [Membership(org=_org(r), role=r.role) for r in got]


def role_in(s: OemSession, org_id: UUID) -> str:
    return _require_role(s, org_id, s.user_id, ROLES)


def require_writer(s: OemSession, org_id: UUID) -> str:
    """The caller's role, if it may publish in this org (owner or publisher); else OemForbidden / not found."""
    return _require_role(s, org_id, s.user_id, WRITE_ROLES)


def list_invites(s: OemSession, org_id: UUID) -> builtins.list[Invite]:
    _require_role(s, org_id, s.user_id, ("owner",))
    got = rows(s, "select id, oem_org_id, role, label, expires_at, created_at, used_at from oem_invite "
                  "where oem_org_id = :o order by id desc limit 200", o=org_id)
    return [_invite(r) for r in got]


def list_products(s: OemSession, org_id: UUID) -> builtins.list[Product]:
    role_in(s, org_id)
    got = rows(s, "select id, oem_org_id, model, family, category, created_at from oem_product "
                  "where oem_org_id = :o order by lower(model) limit 500", o=org_id)
    return [_product(r) for r in got]


def create_product(s: OemSession, org_id: UUID, model: str, *, family: Optional[str] = None,
                   category: Optional[str] = None) -> Product:
    _require_role(s, org_id, s.user_id, WRITE_ROLES)
    m = _text(model, "model", 200, required=True)
    if one_or_none(s, "select 1 from oem_product where oem_org_id = :o and lower(model) = lower(:m)",
                   o=org_id, m=m) is not None:
        raise _bad("model", "this model is already listed")
    r = one_or_none(
        s, "insert into oem_product (id, oem_org_id, model, family, category, created_by) "
           "values (:id, :o, :m, :f, :c, :by) returning id, oem_org_id, model, family, category, created_at",
        id=uuid7(), o=org_id, m=m, f=_text(family, "family", 200), c=_text(category, "category", 60), by=s.user_id)
    return _product(r)


def _https(v: Any, name: str) -> Optional[str]:
    t = _text(v, name, 2000)
    if t is None:
        return None
    if not re.match(r"^https://[^\s/$.?#][^\s]*$", t, re.I):
        raise _bad(name, f"{name} must be an https link")
    return t


def clean_body(kind: str, body: Any) -> dict[str, Any]:
    """Validate and normalize a publication body for its kind. Unknown keys are dropped."""
    if not isinstance(body, dict):
        raise _bad("body", "body must be an object")
    if kind == "manual":
        url = _https(body.get("url"), "body.url")
        if url is None:
            raise _bad("body.url", "a manual needs its https link")
        out: dict[str, Any] = {"url": url, "revision": _text(body.get("revision"), "body.revision", 60),
                               "language": _text(body.get("language"), "body.language", 20)}
        pages = body.get("pages")
        if pages is not None:
            if not isinstance(pages, int) or isinstance(pages, bool) or not 1 <= pages <= 20000:
                raise _bad("body.pages", "pages must be 1 to 20000")
            out["pages"] = pages
        return {k: v for k, v in out.items() if v is not None}
    if kind == "fault_code_set":
        codes = body.get("codes")
        if not isinstance(codes, list) or not codes:
            raise _bad("body.codes", "a fault-code set needs at least one code")
        if len(codes) > MAX_CODES:
            raise _bad("body.codes", f"at most {MAX_CODES} codes per set")
        seen: set[str] = set()
        out_codes = []
        for i, c in enumerate(codes):
            if not isinstance(c, dict):
                raise _bad(f"body.codes[{i}]", "each code is an object")
            code = _text(c.get("code"), f"body.codes[{i}].code", 40, required=True)
            key = code_key(code)
            if not key or len(key) > 40:
                raise _bad(f"body.codes[{i}].code", "a fault code needs letters or digits")
            if key in seen:
                raise _bad(f"body.codes[{i}].code", f"fault code {code} is listed twice")
            seen.add(key)
            causes_raw = c.get("causes") or []
            if not isinstance(causes_raw, list) or len(causes_raw) > 20:
                raise _bad(f"body.codes[{i}].causes", "causes is a list of at most 20")
            causes = [t for t in (_text(x, f"body.codes[{i}].causes", 300) for x in causes_raw) if t]
            meaning = _para(c.get("meaning"), f"body.codes[{i}].meaning", 1000)
            remedy = _para(c.get("remedy"), f"body.codes[{i}].remedy", 2000)
            if not (meaning or remedy or causes):
                raise _bad(f"body.codes[{i}]", "each code needs a meaning, causes or a remedy")
            out_codes.append({"code": code, "meaning": meaning, "causes": causes, "remedy": remedy})
        return {"codes": out_codes}
    if kind == "service_bulletin":
        summary = _para(body.get("summary"), "body.summary", 4000)
        if summary is None:
            raise _bad("body.summary", "a service bulletin needs a summary")
        out = {"summary": summary, "action": _para(body.get("action"), "body.action", 2000),
               "url": _https(body.get("url"), "body.url")}
        return {k: v for k, v in out.items() if v is not None}
    raise _bad("kind", "unknown publication kind", allowed=list(KINDS))


def _pub_row(s, publication_id: UUID):
    r = one_or_none(s, f"select {PUB_COLS} from oem_publication p join oem_product pr on pr.id = p.product_id "
                       "join oem_org o on o.id = p.oem_org_id where p.id = :id", id=publication_id)
    if r is None:
        raise StoreNotFound("publication not found", details={"table": "oem_publication", "id": str(publication_id)})
    return r


def create_publication(s: OemSession, org_id: UUID, product_id: UUID, kind: str, title: str, body: Any, *,
                       severity: Optional[str] = None, notes: Optional[str] = None) -> Publication:
    """A draft publication, version 1."""
    _require_role(s, org_id, s.user_id, WRITE_ROLES)
    if kind not in KINDS:
        raise _bad("kind", "unknown publication kind", allowed=list(KINDS))
    if one_or_none(s, "select 1 from oem_product where id = :p and oem_org_id = :o", p=product_id, o=org_id) is None:
        raise StoreNotFound("product not found", details={"table": "oem_product", "id": str(product_id)})
    if kind == "service_bulletin":
        if severity not in SEVERITIES:
            raise _bad("severity", "a service bulletin needs a severity", allowed=list(SEVERITIES))
    elif severity is not None:
        raise _bad("severity", "only service bulletins have a severity")
    clean = clean_body(kind, body)
    pid = uuid7()
    execute(s, "insert into oem_publication (id, oem_org_id, product_id, kind, title, severity, created_by) "
               "values (:id, :o, :p, :k, :t, :sev, :by)",
            id=pid, o=org_id, p=product_id, k=kind, t=_text(title, "title", 300, required=True), sev=severity,
            by=s.user_id)
    _insert_version(s, org_id, pid, 1, clean, notes)
    return get_publication(s, pid)


def _insert_version(s, org_id: UUID, pid: UUID, version: int, body: dict, notes: Optional[str]) -> None:
    execute(s, "insert into oem_publication_version (id, oem_org_id, publication_id, version, body, notes, created_by) "
               "values (:id, :o, :p, :v, cast(:b as jsonb), :n, :by)",
            id=uuid7(), o=org_id, p=pid, v=version, b=json.dumps(body, sort_keys=True),
            n=_para(notes, "notes", 2000), by=getattr(s, "user_id", None))


def get_publication(s: OemSession | TenantSession, publication_id: UUID) -> Publication:
    """With every version visible to the caller (OEM: all; plant: the published current one)."""
    r = _pub_row(s, publication_id)
    vs = rows(s, "select version, body, notes, created_at from oem_publication_version "
                 "where publication_id = :p order by version desc", p=publication_id)
    versions = [Version(version=v.version, body=v.body, notes=v.notes, created_at=v.created_at) for v in vs]
    body = next((v.body for v in versions if v.version == r.current_version), None)
    return _pub(r, body=body, versions=versions)


def list_publications(s: OemSession, org_id: UUID, *, kind: Optional[str] = None,
                      product_id: Optional[UUID] = None, cursor: Optional[str] = None,
                      limit: Optional[int] = None) -> Page[Publication]:
    role_in(s, org_id)
    if kind is not None and kind not in KINDS:
        raise _bad("kind", "unknown publication kind", allowed=list(KINDS))
    n = clamp_limit(limit)
    where, params = ["p.oem_org_id = :o"], {"o": org_id, "_lim": n + 1}
    if kind:
        where.append("p.kind = :k")
        params["k"] = kind
    if product_id:
        where.append("p.product_id = :pid")
        params["pid"] = product_id
    key = decode_cursor("oem_publication", cursor)
    if key is not None:
        where.append("p.id < :_after")
        params["_after"] = UUID(key[0])
    got = rows(s, f"select {PUB_COLS} from oem_publication p join oem_product pr on pr.id = p.product_id "
                  f"join oem_org o on o.id = p.oem_org_id where {' and '.join(where)} order by p.id desc limit :_lim",
               **params)
    items = [_pub(r) for r in got[:n]]
    nxt = encode_cursor("oem_publication", [got[n - 1].id]) if len(got) > n else None
    return Page(items=items, next_cursor=nxt)


def add_version(s: OemSession, publication_id: UUID, body: Any, *, notes: Optional[str] = None,
                title: Optional[str] = None) -> Publication:
    """A new version. A published publication stays published and plants see the new version at once."""
    r = _pub_row(s, publication_id)
    _require_role(s, r.oem_org_id, s.user_id, WRITE_ROLES)
    if r.status == "withdrawn":
        raise StoreInvalidTransition("a withdrawn publication cannot get a new version")
    clean = clean_body(r.kind, body)
    nxt = r.current_version + 1
    _insert_version(s, r.oem_org_id, publication_id, nxt, clean, notes)
    t = _text(title, "title", 300)
    execute(s, "update oem_publication set current_version = :v, title = coalesce(:t, title), updated_at = now() "
               "where id = :id", v=nxt, t=t, id=publication_id)
    return get_publication(s, publication_id)


def publish(s: OemSession, publication_id: UUID) -> Publication:
    r = _pub_row(s, publication_id)
    _require_role(s, r.oem_org_id, s.user_id, WRITE_ROLES)
    if r.status != "draft":
        raise StoreInvalidTransition(f"only a draft can be published (this one is {r.status})")
    execute(s, "update oem_publication set status = 'published', published_at = now(), updated_at = now() "
               "where id = :id", id=publication_id)
    return get_publication(s, publication_id)


def withdraw(s: OemSession, publication_id: UUID) -> Publication:
    r = _pub_row(s, publication_id)
    _require_role(s, r.oem_org_id, s.user_id, WRITE_ROLES)
    if r.status != "published":
        raise StoreInvalidTransition(f"only a published publication can be withdrawn (this one is {r.status})")
    execute(s, "update oem_publication set status = 'withdrawn', updated_at = now() where id = :id", id=publication_id)
    return get_publication(s, publication_id)


def list_field_stats(s: OemSession, org_id: UUID, *, product_id: Optional[UUID] = None,
                     kind: Optional[str] = None) -> builtins.list[FieldStatRow]:
    role_in(s, org_id)
    where, params = ["f.oem_org_id = :o"], {"o": org_id}
    if product_id:
        where.append("f.product_id = :p")
        params["p"] = product_id
    if kind:
        if kind not in STAT_KINDS:
            raise _bad("kind", "unknown statistic kind", allowed=list(STAT_KINDS))
        where.append("f.kind = :k")
        params["k"] = kind
    got = rows(s, "select f.id, f.product_id, pr.model, f.kind, f.key, f.category, f.plant_count, f.event_count, "
                  "f.value, f.window_days, f.computed_at from oem_field_stat f join oem_product pr on pr.id = f.product_id "
                  f"where {' and '.join(where)} order by lower(pr.model), f.kind, f.event_count desc, f.key limit 2000",
               **params)
    return [FieldStatRow(id=r.id, product_id=r.product_id, model=r.model, kind=r.kind, key=r.key, category=r.category,
                         plant_count=r.plant_count, event_count=r.event_count,
                         value=float(r.value) if r.value is not None else None, window_days=r.window_days,
                         computed_at=r.computed_at) for r in got]


# ---- plant side (tenant session, RLS) ----------------------------------------------------------------------

def _share(r) -> Share:
    opted = r.opted_in_at is not None and r.revoked_at is None
    return Share(oem_org_id=r.id, oem_name=r.name, opted_in=opted,
                 fault_counts=bool(r.share_fault_counts) and opted, part_failures=bool(r.share_part_failures) and opted,
                 mtbf=bool(r.share_mtbf) and opted, fixes=bool(r.share_fixes) and opted,
                 opted_in_at=r.opted_in_at, revoked_at=r.revoked_at, updated_at=r.updated_at)


_SHARE_SELECT = ("select o.id, o.name, sh.share_fault_counts, sh.share_part_failures, sh.share_mtbf, sh.share_fixes, "
                 "sh.opted_in_at, sh.revoked_at, sh.updated_at from oem_org o "
                 "left join tenant_oem_share sh on sh.oem_org_id = o.id and sh.tenant_id = :t ")


def list_shares(s: TenantSession) -> builtins.list[Share]:
    """Every active OEM org with this plant's sharing state (opted out by default)."""
    return [_share(r) for r in rows(s, _SHARE_SELECT + "where o.status = 'active' order by o.name limit 500",
                                    t=s.tenant_id)]


def get_share(s: TenantSession, org_id: UUID) -> Share:
    r = one_or_none(s, _SHARE_SELECT + "where o.id = :o and o.status = 'active'", t=s.tenant_id, o=org_id)
    if r is None:
        raise StoreNotFound("OEM not found", details={"table": "oem_org", "id": str(org_id)})
    return _share(r)


def set_share(s: TenantSession, org_id: UUID, *, fault_counts: bool = False, part_failures: bool = False,
              mtbf: bool = False, fixes: bool = False) -> Share:
    """Opt in to this OEM and choose what to share. Sharing nothing is the same as revoking."""
    get_share(s, org_id)                                       # active and visible
    flags = dict(f=bool(fault_counts), p=bool(part_failures), m=bool(mtbf), x=bool(fixes))
    if not any(flags.values()):
        return revoke_share(s, org_id)
    execute(s, "insert into tenant_oem_share (tenant_id, oem_org_id, share_fault_counts, share_part_failures, "
               "share_mtbf, share_fixes, updated_by) values (:t, :o, :f, :p, :m, :x, :u) "
               "on conflict (tenant_id, oem_org_id) do update set share_fault_counts = excluded.share_fault_counts, "
               "share_part_failures = excluded.share_part_failures, share_mtbf = excluded.share_mtbf, "
               "share_fixes = excluded.share_fixes, updated_by = excluded.updated_by, updated_at = now(), "
               "opted_in_at = case when tenant_oem_share.revoked_at is null then tenant_oem_share.opted_in_at "
               "else now() end, revoked_at = null",
            t=s.tenant_id, o=org_id, u=s.user_id, **flags)
    return get_share(s, org_id)


def revoke_share(s: TenantSession, org_id: UUID) -> Share:
    """Stop sharing with this OEM, at once. The next stats run leaves this plant out."""
    get_share(s, org_id)
    execute(s, "update tenant_oem_share set share_fault_counts = false, share_part_failures = false, "
               "share_mtbf = false, share_fixes = false, revoked_at = coalesce(revoked_at, now()), "
               "updated_by = :u, updated_at = now() where tenant_id = :t and oem_org_id = :o",
            t=s.tenant_id, o=org_id, u=s.user_id)
    return get_share(s, org_id)


_MATCH = ("from machine m join oem_org o on lower(o.name) = lower(btrim(m.oem)) and o.status = 'active' "
          "join oem_product pr on pr.oem_org_id = o.id and lower(pr.model) = lower(btrim(m.model)) ")


def line_publications(s: TenantSession, line_id: UUID, *, kind: Optional[str] = None,
                      limit: int = 200) -> builtins.list[LinePublication]:
    """Published OEM publications for the machines on one line, matched by OEM name and model."""
    if one_or_none(s, "select 1 from line where id = :l", l=line_id) is None:
        raise StoreNotFound("line not found", details={"table": "line", "id": str(line_id)})
    if kind is not None and kind not in KINDS:
        raise _bad("kind", "unknown publication kind", allowed=list(KINDS))
    got = rows(s, f"select m.id as machine_id, m.name as machine_name, m.line_id, {PUB_COLS}, v.body "
                  f"{_MATCH} join oem_publication p on p.product_id = pr.id and p.status = 'published' "
                  "join oem_publication_version v on v.publication_id = p.id and v.version = p.current_version "
                  "where m.line_id = :l and (cast(:k as text) is null or p.kind = :k) "
                  "order by p.published_at desc, p.id desc, m.name limit 2000", l=line_id, k=kind)
    by_pub: dict[UUID, tuple[Any, list[MatchedMachine]]] = {}
    for r in got:
        entry = by_pub.setdefault(r.id, (r, []))
        entry[1].append(MatchedMachine(id=r.machine_id, name=r.machine_name, line_id=r.line_id))
    out = [LinePublication(publication=_pub(r, body=r.body), machines=tuple(ms)) for r, ms in by_pub.values()]
    return out[: max(1, min(int(limit), 500))]


def machine_fault_codes(s: TenantSession, machine_id: UUID, *, code: Optional[str] = None,
                        line_id: Optional[UUID] = None) -> builtins.list[OemFaultCode]:
    """Fault codes the machine's OEM published for its model (origin 'oem', outranks AI extraction).
    With ``line_id``, the machine must be on that line."""
    if one_or_none(s, "select 1 from machine where id = :m and (cast(:l as uuid) is null or line_id = :l)",
                   m=machine_id, l=line_id) is None:
        raise StoreNotFound("machine not found", details={"table": "machine", "id": str(machine_id)})
    want = code_key(code) if code else None
    got = rows(s, f"select o.name as oem_name, pr.model, p.id, p.title, p.current_version, v.body {_MATCH} "
                  "join oem_publication p on p.product_id = pr.id and p.status = 'published' and p.kind = 'fault_code_set' "
                  "join oem_publication_version v on v.publication_id = p.id and v.version = p.current_version "
                  "where m.id = :m order by p.published_at desc, p.id desc", m=machine_id)
    out: builtins.list[OemFaultCode] = []
    seen: set[str] = set()
    for r in got:                                   # newest set first wins for a code listed twice
        for c in (r.body or {}).get("codes", []):
            key = code_key(c.get("code", ""))
            if not key or key in seen or (want and key != want):
                continue
            seen.add(key)
            out.append(OemFaultCode(code=c["code"], code_key=key, meaning=c.get("meaning"),
                                    causes=tuple(c.get("causes") or ()), remedy=c.get("remedy"), origin="oem",
                                    rank=ORIGIN_RANK["oem"], oem_name=r.oem_name, model=r.model,
                                    publication_id=r.id, publication_title=r.title, version=r.current_version))
    out.sort(key=lambda f: f.code_key)
    return out


# ---- service: bulletin reach and field stats ---------------------------------------------------------------

def bulletin_reach(s: ServiceSession, publication_id: UUID) -> int:
    """How many companies (tenants) run a machine of the bulletin's model. The API shows it only when >= k."""
    r = one_or_none(s, "select p.product_id, p.kind from oem_publication p where p.id = :id", id=publication_id)
    if r is None:
        raise StoreNotFound("publication not found")
    got = one_or_none(s, f"select count(distinct m.tenant_id) as n {_MATCH} where pr.id = :p", p=r.product_id)
    return int(got.n or 0)


def field_contributions(s: ServiceSession, org_id: UUID, *, window_days: int = DEFAULT_WINDOW_DAYS,
                        now: Optional[datetime] = None) -> builtins.list[RawContribution]:
    """Per company and product, only what each company opted into. Internal: feed it to rules.anonymise.

    * fault counts: incidents with a fault code on matching machines in the window;
    * part failures: days between successive 'part used' events of one catalog number on one machine;
    * MTBF: incidents (failures) over machine-days in the window (window x matching machines);
    * fixes: approved problem reports' root-cause category (6M) per fault code. Never the root-cause text.
    """
    if not 1 <= int(window_days) <= MAX_WINDOW_DAYS:
        raise _bad("window_days", f"window_days must be 1 to {MAX_WINDOW_DAYS}")
    end = now or _now()
    start = end - timedelta(days=int(window_days))
    shares = rows(s, "select tenant_id, share_fault_counts, share_part_failures, share_mtbf, share_fixes "
                     "from tenant_oem_share where oem_org_id = :o and revoked_at is null", o=org_id)
    out: builtins.list[RawContribution] = []
    for sh in shares:
        machines = rows(s, f"select m.id, pr.id as product_id, pr.model {_MATCH} "
                           "where o.id = :o and m.tenant_id = :t", o=org_id, t=sh.tenant_id)
        by_product: dict[UUID, tuple[str, list[UUID]]] = {}
        for m in machines:
            by_product.setdefault(m.product_id, (m.model, []))[1].append(m.id)
        for product_id, (model, mids) in by_product.items():
            c = RawContribution(plant_key=str(sh.tenant_id), product_id=product_id, model=model)
            p = dict(t=sh.tenant_id, ms=mids, a=start, b=end)
            if sh.share_fault_counts:
                for r in rows(s, "select upper(btrim(fault_code)) as code, count(*) as n from incident "
                                 "where tenant_id = :t and machine_id = any(:ms) and fault_code is not null "
                                 "and started_at >= :a and started_at < :b group by 1", **p):
                    c.fault_counts[r.code] = int(r.n)
            if sh.share_part_failures:
                seq: dict[tuple[UUID, str], list[datetime]] = defaultdict(list)
                for r in rows(s, "select i.machine_id, e.data->>'catalog' as catalog, e.ts from incident_event e "
                                 "join incident i on i.tenant_id = e.tenant_id and i.id = e.incident_id "
                                 "where e.tenant_id = :t and i.machine_id = any(:ms) and e.kind = 'part_used' "
                                 "and e.ts >= :a and e.ts < :b and e.data->>'catalog' is not null "
                                 "and not exists (select 1 from incident_event x where x.corrects = e.id) "
                                 "order by e.ts", **p):
                    seq[(r.machine_id, r.catalog)].append(r.ts)
                for (_mid, catalog), stamps in seq.items():
                    gaps = [(b - a).total_seconds() / 86400 for a, b in zip(stamps, stamps[1:])]
                    gaps = [g for g in gaps if g > 0]
                    if gaps:
                        c.part_intervals_days.setdefault(catalog, []).extend(gaps)
            if sh.share_mtbf:
                r = one_or_none(s, "select count(*) as n from incident where tenant_id = :t and machine_id = any(:ms) "
                                   "and started_at >= :a and started_at < :b", **p)
                c.failures = int(r.n or 0)
                c.operating_days = float(int(window_days) * len(mids))
            if sh.share_fixes:
                for r in rows(s, "select upper(btrim(fault_code)) as code, root_cause_category as cat, count(*) as n "
                                 "from problem_report where tenant_id = :t and machine_id = any(:ms) "
                                 "and status = 'approved' and fault_code is not null and root_cause_category is not null "
                                 "and approved_at >= :a and approved_at < :b group by 1, 2", **p):
                    c.fix_categories.setdefault(r.code, {})[r.cat] = int(r.n)
            out.append(c)
    return out


def replace_field_stats(s: ServiceSession, org_id: UUID, stats: Sequence[Any], *, window_days: int,
                        product_ids: dict[str, UUID]) -> int:
    """Replace the org's stats with these aggregates (rules.anonymise.FieldStat-shaped: kind, model, key,
    category, plant_count, count, value). ``product_ids`` maps model -> product id. Returns rows written."""
    execute(s, "delete from oem_field_stat where oem_org_id = :o", o=org_id)
    n = 0
    for st in stats:
        pid = product_ids.get(st.model)
        if pid is None:
            continue
        if st.plant_count < 3 or st.kind not in STAT_KINDS:     # the table refuses it too
            raise _bad("stats", "only aggregates over at least 3 plants can be stored")
        execute(s, "insert into oem_field_stat (id, oem_org_id, product_id, kind, key, category, plant_count, "
                   "event_count, value, window_days) values (:id, :o, :p, :k, :key, :c, :pc, :n, :v, :w)",
                id=uuid7(), o=org_id, p=pid, k=st.kind, key=st.key, c=st.category, pc=int(st.plant_count),
                n=int(st.count), v=st.value, w=int(window_days))
        n += 1
    return n


def active_org_ids(s: ServiceSession) -> builtins.list[UUID]:
    return [r.id for r in rows(s, "select id from oem_org where status = 'active' order by id")]


__all__ = [
    "FieldStatRow", "Invite", "KINDS", "LinePublication", "MatchedMachine", "Membership", "ORIGIN_RANK",
    "OemFaultCode", "OemForbidden", "OemOrg", "OemSession", "Product", "Publication", "RawContribution", "ROLES",
    "SEVERITIES", "SHARE_FIELDS", "STAT_KINDS", "Share", "Version", "active_org_ids", "add_version",
    "bulletin_reach", "clean_body", "code_key", "create_member_invite", "create_org", "create_product",
    "create_publication", "field_contributions", "get_publication", "get_share", "is_oem_member", "line_publications",
    "list_field_stats", "list_invites", "list_products", "list_publications", "list_shares", "machine_fault_codes",
    "my_orgs", "oem_session", "publish", "redeem_invite", "replace_field_stats", "require_writer",
    "revoke_share", "role_in",
    "set_share", "withdraw",
]
