"""Partner integrations (brief 114): Copia and SPARETECH connections, object links and Copia revisions.

Read-only toward the partners: these rows record what we read. Our own records (machines, storeroom parts,
PLC versions) are never overwritten by partner data: SPARETECH values sit beside a part as a cited source in
``partner_object_link.attributes``, and a conflict waits in 'needs_review' for a person.

Secrets: the database never holds a token. ``secret_ref`` is ``env:PARTNER_...`` (a host secret an operator
set; only that prefix, so an admin cannot point a connector at another host secret) or ``vault:<uuid>``
(Supabase Vault, the same store the CMMS integrations use; see `store.integrations`).

Link states:
  Copia objects      unmatched -> proposed (fixed name rule) -> confirmed (a person) | rejected
  SPARETECH parts    linked (rule SPARETECH-MATCH-1, nothing disagrees) | needs_review (a conflict)
                     -> confirmed (a person) | rejected
"""
from __future__ import annotations

import builtins
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping, Optional, Sequence
from uuid import UUID

from parser import normalize_catalog_number

from . import integrations as _cmms
from ._sql import execute, one_or_none, paged_by_id, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page
from .session import ServiceSession, TenantSession
from .walkdowns import uuid7

PARTNERS = ("copia", "sparetech")
STATUSES = ("connected", "syncing", "ok", "error", "disconnected")
LINK_STATUSES = ("unmatched", "proposed", "linked", "needs_review", "confirmed", "rejected")
REVIEW_STATUSES = ("proposed", "needs_review")
ENV_NAME = re.compile(r"^PARTNER_[A-Z0-9_]{1,100}$")
VAULT_REF = re.compile(r"^vault:[0-9a-f-]{36}$")
SCOPE_KEYS = {"copia": ("base_url", "org"),
              "sparetech": ("environment", "field_map", "plants", "plant_id")}
MAX_ERROR = 500
MAX_DUE = 10_000
MAX_ITEMS = 50_000                  # storeroom parts read for one SPARETECH match
MAX_OBJECTS = 5_000                 # Copia objects kept per connection
MAX_ATTR_TEXT = 300

_C_COLS = ("id, partner, account_label, scope, status, secret_ref, sync_cursor, counts, last_sync_at, "
           "last_sync_started_at, last_error_code, last_error, connected_by, created_at, updated_at")
_L_COLS = ("id, connection_id, partner, object_kind, partner_ref, partner_name, machine_id, storeroom_item_id, status, "
           "match_score, match_reason, attributes, last_revision, last_revision_at, decided_by, decided_at, "
           "created_at, updated_at")
_R_COLS = ("id, link_id, machine_id, revision, message, author, committed_at, url, job_run_id, status, detail, "
           "plc_version_id, plc_change_id, created_at")


# ---- types ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Connection:
    id: UUID
    partner: str
    account_label: str
    scope: dict[str, Any]
    status: str
    secret_ref: Optional[str]           # a reference, never the token
    cursor: dict[str, Any]
    counts: dict[str, Any]
    last_sync_at: Optional[datetime]
    last_sync_started_at: Optional[datetime]
    last_error_code: Optional[str]
    last_error: Optional[str]
    connected_by: Optional[UUID]
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @property
    def secret_source(self) -> Optional[str]:
        return self.secret_ref.split(":", 1)[0] if self.secret_ref else None

    @property
    def secret_env(self) -> Optional[str]:
        return self.secret_ref.split(":", 1)[1] if self.secret_source == "env" else None


@dataclass(frozen=True)
class Link:
    id: UUID
    connection_id: UUID
    partner: str
    object_kind: str
    partner_ref: str
    partner_name: Optional[str]
    machine_id: Optional[UUID]
    storeroom_item_id: Optional[UUID]
    status: str
    match_score: Optional[float]
    match_reason: Optional[str]
    attributes: dict[str, Any]
    last_revision: Optional[str]
    last_revision_at: Optional[datetime]
    decided_by: Optional[UUID]
    decided_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Revision:
    id: UUID
    link_id: UUID
    machine_id: UUID
    revision: str
    message: Optional[str]
    author: Optional[str]
    committed_at: Optional[datetime]
    url: Optional[str]
    job_run_id: Optional[str]
    status: str
    detail: Optional[str]
    plc_version_id: Optional[UUID]
    plc_change_id: Optional[UUID]
    created_at: datetime


@dataclass(frozen=True)
class SyncTarget:
    tenant_id: UUID
    user_id: UUID
    connection_id: UUID
    partner: str


@dataclass(frozen=True)
class ObjectIn:
    """A Copia object seen in a sync, with the rule's proposal (if any)."""
    kind: str                                  # device | repo
    ref: str
    name: str
    attributes: Mapping[str, Any] = field(default_factory=dict)
    machine_id: Optional[UUID] = None          # proposed machine
    score: Optional[float] = None
    reason: Optional[str] = None


@dataclass(frozen=True)
class PartMatchIn:
    """A SPARETECH record matched to one of our storeroom parts by the fixed rule."""
    ref: str
    name: Optional[str]
    storeroom_item_id: UUID
    status: str                                # linked | needs_review
    reasons: Sequence[str] = ()
    attributes: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class StoreItemRow:
    id: UUID
    part_number: Optional[str]
    manufacturer: Optional[str]
    storeroom_id: Optional[UUID]


@dataclass(frozen=True)
class PartFact:
    """SPARETECH's values for one of our parts, with where they came from. Shown as a source; never a verdict."""
    link_id: UUID
    storeroom_item_id: UUID
    status: str
    attributes: dict[str, Any]


# ---- helpers -------------------------------------------------------------------------------------

def _j(v: Any) -> dict:
    if isinstance(v, dict):
        return v
    return json.loads(v or "{}")


def _conn(r: Any) -> Connection:
    return Connection(id=r.id, partner=r.partner, account_label=r.account_label, scope=_j(r.scope), status=r.status,
                      secret_ref=r.secret_ref, cursor=_j(r.sync_cursor), counts=_j(r.counts),
                      last_sync_at=r.last_sync_at, last_sync_started_at=r.last_sync_started_at,
                      last_error_code=r.last_error_code, last_error=r.last_error, connected_by=r.connected_by,
                      created_at=r.created_at, updated_at=r.updated_at)


def _link(r: Any) -> Link:
    return Link(id=r.id, connection_id=r.connection_id, partner=r.partner, object_kind=r.object_kind,
                partner_ref=r.partner_ref, partner_name=r.partner_name, machine_id=r.machine_id,
                storeroom_item_id=r.storeroom_item_id, status=r.status,
                match_score=float(r.match_score) if r.match_score is not None else None,
                match_reason=r.match_reason, attributes=_j(r.attributes), last_revision=r.last_revision,
                last_revision_at=r.last_revision_at, decided_by=r.decided_by, decided_at=r.decided_at,
                created_at=r.created_at, updated_at=r.updated_at)


def _rev(r: Any) -> Revision:
    return Revision(id=r.id, link_id=r.link_id, machine_id=r.machine_id, revision=r.revision, message=r.message,
                    author=r.author, committed_at=r.committed_at, url=r.url, job_run_id=r.job_run_id, status=r.status,
                    detail=r.detail, plc_version_id=r.plc_version_id, plc_change_id=r.plc_change_id,
                    created_at=r.created_at)


def _bad(field_: str, message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_, **details})


def _text(v: Any, limit: int) -> Optional[str]:
    if v is None:
        return None
    t = str(v).strip()
    return t[:limit] or None


def _clean_attrs(attrs: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """Short scalar values only (partner data is untrusted text)."""
    out: dict[str, Any] = {}
    for k, v in (attrs or {}).items():
        if len(out) >= 40 or not isinstance(k, str) or len(k) > 60:
            continue
        if isinstance(v, bool) or isinstance(v, (int, float)):
            out[k] = v
        elif isinstance(v, str):
            out[k] = v[:MAX_ATTR_TEXT]
        elif isinstance(v, (list, tuple)):
            out[k] = [str(x)[:MAX_ATTR_TEXT] for x in v[:10]]
    return out


def check_partner(partner: str) -> str:
    if partner not in PARTNERS:
        raise _bad("partner", f"unknown partner {partner!r}", allowed=list(PARTNERS))
    return partner


def env_ref(name: str) -> str:
    """'env:PARTNER_...' for a host secret name. Other names are refused."""
    name = (name or "").strip()
    if not ENV_NAME.match(name):
        raise _bad("secret_env", "the environment variable must be named PARTNER_ followed by capitals, digits or _",
                   pattern=ENV_NAME.pattern)
    return f"env:{name}"


def _check_ref(ref: str) -> str:
    if ref.startswith("env:"):
        return env_ref(ref[4:])
    if VAULT_REF.match(ref):
        return ref
    raise _bad("secret_ref", "secret reference must be env:PARTNER_... or vault:<id>")


def _clean_scope(partner: str, scope: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    allowed = SCOPE_KEYS[partner]
    out: dict[str, Any] = {}
    for k, v in (scope or {}).items():
        if k not in allowed:
            raise _bad("scope", f"unknown setting {k!r} for {partner}", allowed=list(allowed))
        if v in (None, "", [], {}):
            continue
        if k == "plant_id":
            try:
                v = str(UUID(str(v)))
            except ValueError:
                raise _bad("plant_id", "plant_id must be a UUID") from None
        elif k == "field_map":
            if not isinstance(v, Mapping):
                raise _bad("field_map", "field_map must map our fields to attribute names")
            v = {str(a)[:40]: (str(b)[:100] if b not in (None, "") else None) for a, b in list(v.items())[:20]}
        elif k == "plants":
            if not isinstance(v, (list, tuple)):
                raise _bad("plants", "plants must be a list of plant codes")
            v = [str(x)[:40] for x in v[:50]]
        else:
            v = str(v)[:300]
        out[k] = v
    return out


# ---- connections ---------------------------------------------------------------------------------

def list_connections(s: TenantSession) -> builtins.list[Connection]:
    """Every partner connection of the tenant (at most one per partner, so bounded)."""
    return [_conn(r) for r in rows(s, f"select {_C_COLS} from partner_connection order by partner")]


def get(s: TenantSession, connection_id: UUID) -> Connection:
    r = one_or_none(s, f"select {_C_COLS} from partner_connection where id = :id", id=connection_id)
    if r is None:
        raise StoreNotFound(f"partner connection {connection_id} not found",
                            details={"table": "partner_connection", "id": str(connection_id)})
    return _conn(r)


def get_by_partner(s: TenantSession, partner: str) -> Optional[Connection]:
    r = one_or_none(s, f"select {_C_COLS} from partner_connection where partner = :p", p=check_partner(partner))
    return _conn(r) if r else None


def connect(s: TenantSession, partner: str, *, secret_ref: str, account_label: str,
            scope: Optional[Mapping[str, Any]] = None) -> tuple[Connection, Optional[str]]:
    """Create or replace the tenant's connection to `partner`. Returns it and the secret reference it replaced
    (the caller drops a replaced Vault secret). The cursor restarts; links and revisions already made stay."""
    check_partner(partner)
    ref = _check_ref(secret_ref)
    label = _text(account_label, 200)
    if not label:
        raise _bad("account_label", "give the account a name people recognise, e.g. the Copia organization")
    sc = _clean_scope(partner, scope)
    if "plant_id" in sc:
        require_visible(s, "plant", UUID(sc["plant_id"]))
    old = get_by_partner(s, partner)
    r = one_or_none(
        s, f"""insert into partner_connection (id, tenant_id, partner, account_label, scope, status, secret_ref,
                                               connected_by)
               values (:id, :t, :p, :label, cast(:sc as jsonb), 'connected', :ref, :u)
               on conflict (tenant_id, partner) do update set status = 'connected', account_label = excluded.account_label,
                 scope = excluded.scope, secret_ref = excluded.secret_ref, connected_by = excluded.connected_by,
                 sync_cursor = '{{}}'::jsonb, last_error_code = null, last_error = null, updated_at = now()
               returning {_C_COLS}""",
        id=uuid7(), t=s.tenant_id, p=partner, label=label, sc=json.dumps(sc), ref=ref, u=s.user_id)
    replaced = old.secret_ref if old and old.secret_ref and old.secret_ref != ref else None
    return _conn(r), replaced


def disconnect(s: TenantSession, connection_id: UUID) -> tuple[Connection, Optional[str]]:
    """Stop syncing and forget where the token is. Links, revisions and PLC versions stay."""
    cur = get(s, connection_id)
    r = one_or_none(s, f"update partner_connection set status = 'disconnected', secret_ref = null, updated_at = now() "
                       f"where id = :id returning {_C_COLS}", id=connection_id)
    return _conn(r), cur.secret_ref


def begin_sync(s: TenantSession, connection_id: UUID, *, stale_after_s: int = 3600) -> Connection:
    cur = get(s, connection_id)
    if cur.status == "disconnected" or not cur.secret_ref:
        raise StoreInvalidTransition("partner connection is disconnected; connect it again first",
                                     details={"id": str(connection_id), "from": cur.status, "to": "syncing"})
    r = one_or_none(
        s, f"""update partner_connection set status = 'syncing', last_sync_started_at = now(), updated_at = now()
               where id = :id and (status <> 'syncing' or last_sync_started_at is null
                                   or last_sync_started_at < now() - make_interval(secs => :stale))
               returning {_C_COLS}""", id=connection_id, stale=int(stale_after_s))
    if r is None:
        raise StoreInvalidTransition("a sync is already running for this partner",
                                     details={"id": str(connection_id), "from": "syncing", "to": "syncing"})
    return _conn(r)


def finish_sync(s: TenantSession, connection_id: UUID, *, cursor: Mapping[str, Any],
                counts: Mapping[str, int]) -> Connection:
    get(s, connection_id)
    r = one_or_none(
        s, f"""update partner_connection set status = case when status = 'disconnected' then status else 'ok' end,
                 sync_cursor = cast(:cur as jsonb), counts = cast(:cnt as jsonb), last_sync_at = now(),
                 last_error_code = null, last_error = null, updated_at = now()
               where id = :id returning {_C_COLS}""",
        id=connection_id, cur=json.dumps(dict(cursor), default=str),
        cnt=json.dumps({k: int(v) for k, v in counts.items()}))
    return _conn(r)


def fail_sync(s: TenantSession, connection_id: UUID, code: str, message: str) -> Connection:
    get(s, connection_id)
    r = one_or_none(
        s, f"""update partner_connection set status = case when status = 'disconnected' then status else 'error' end,
                 last_error_code = :code, last_error = :msg, updated_at = now()
               where id = :id returning {_C_COLS}""",
        id=connection_id, code=(code or "UNKNOWN")[:64], msg=(message or "")[:MAX_ERROR])
    return _conn(r)


# ---- Copia objects and revisions -----------------------------------------------------------------

def upsert_objects(s: TenantSession, connection_id: UUID, objects: Sequence[ObjectIn]) -> dict[str, int]:
    """Record the Copia objects a sync saw. New: 'proposed' (with the rule's machine) or 'unmatched'. Known:
    name and attributes refresh; a person's decision (confirmed / rejected) is never changed, and an
    'unmatched' object gains a proposal when the rule now finds one."""
    conn = get(s, connection_id)
    if conn.partner != "copia":
        raise _bad("connection_id", "objects belong to a Copia connection")
    if len(objects) > MAX_OBJECTS:
        raise _bad("objects", f"more than {MAX_OBJECTS} Copia objects in one sync", max=MAX_OBJECTS)
    counts = {"objects": 0, "proposed": 0}
    for o in objects:
        if o.kind not in ("device", "repo"):
            raise _bad("kind", "Copia objects are devices or repositories")
        if o.machine_id is not None:
            require_visible(s, "machine", o.machine_id)
        status = "proposed" if o.machine_id else "unmatched"
        r = one_or_none(
            s, f"""insert into partner_object_link (id, tenant_id, connection_id, partner, object_kind, partner_ref,
                                                     partner_name, machine_id, status, match_score, match_reason, attributes)
                   values (:id, :t, :c, 'copia', :k, :ref, :name, :m, :st, :score, :why, cast(:a as jsonb))
                   on conflict (connection_id, partner_ref) where object_kind <> 'material' do update set
                     partner_name = excluded.partner_name, attributes = excluded.attributes, updated_at = now(),
                     machine_id = case when partner_object_link.status = 'unmatched' then excluded.machine_id
                                       else partner_object_link.machine_id end,
                     match_score = case when partner_object_link.status = 'unmatched' then excluded.match_score
                                        else partner_object_link.match_score end,
                     match_reason = case when partner_object_link.status = 'unmatched' then excluded.match_reason
                                         else partner_object_link.match_reason end,
                     status = case when partner_object_link.status = 'unmatched' then excluded.status
                                   else partner_object_link.status end
                   returning (xmax = 0) as inserted, status""",
            id=uuid7(), t=s.tenant_id, c=connection_id, k=o.kind, ref=_text(o.ref, 300), name=_text(o.name, 300),
            m=o.machine_id, st=status, score=o.score, why=_text(o.reason, 1000), a=json.dumps(_clean_attrs(o.attributes)))
        counts["objects"] += 1
        counts["proposed"] += int(r.status == "proposed")
    return counts


def get_link(s: TenantSession, link_id: UUID) -> Link:
    r = one_or_none(s, f"select {_L_COLS} from partner_object_link where id = :id", id=link_id)
    if r is None:
        raise StoreNotFound(f"partner link {link_id} not found", details={"table": "partner_object_link", "id": str(link_id)})
    return _link(r)


def list_links(s: TenantSession, connection_id: UUID, *, statuses: Optional[Sequence[str]] = None,
               cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[Link]:
    get(s, connection_id)
    where, params = ["connection_id = :c"], {"c": connection_id}
    if statuses:
        bad = [x for x in statuses if x not in LINK_STATUSES]
        if bad:
            raise _bad("status", f"unknown link status {bad[0]!r}", allowed=list(LINK_STATUSES))
        where.append("status = any(:st)")
        params["st"] = list(statuses)
    return paged_by_id(s, "partner_object_link", f"select {_L_COLS} from partner_object_link", where, params,
                       cursor, limit, _link)


def review_count(s: TenantSession, connection_id: UUID) -> int:
    r = one_or_none(s, "select count(*) as n from partner_object_link where connection_id = :c and status = any(:st)",
                    c=connection_id, st=list(REVIEW_STATUSES))
    return int(r.n)


def confirm_link(s: TenantSession, link_id: UUID, *, machine_id: Optional[UUID] = None) -> Link:
    """A person confirms a link. Copia: to the proposed machine, or to the machine they pick. SPARETECH: the
    match as it stands (our part keeps its own values; SPARETECH's stay beside it as a source)."""
    cur = get_link(s, link_id)
    if cur.object_kind == "material":
        if machine_id is not None:
            raise _bad("machine_id", "a SPARETECH material links to a storeroom part, not a machine")
        target = None
    else:
        target = machine_id or cur.machine_id
        if target is None:
            raise _bad("machine_id", "pick the machine this Copia object belongs to")
        require_visible(s, "machine", target)
    r = one_or_none(
        s, f"""update partner_object_link set status = 'confirmed', decided_by = :u, decided_at = now(), updated_at = now(),
                 machine_id = coalesce(:m, machine_id)
               where id = :id returning {_L_COLS}""", id=link_id, u=s.user_id, m=target)
    return _link(r)


def reject_link(s: TenantSession, link_id: UUID) -> Link:
    """A person says no: the object stays unmapped (Copia) or the part keeps no SPARETECH source (SPARETECH).
    A later sync never brings a rejected link back on its own."""
    get_link(s, link_id)
    r = one_or_none(s, f"""update partner_object_link set status = 'rejected', decided_by = :u, decided_at = now(),
                             updated_at = now() where id = :id returning {_L_COLS}""", id=link_id, u=s.user_id)
    return _link(r)


def confirmed_links(s: TenantSession, connection_id: UUID, *, limit: int = MAX_OBJECTS) -> builtins.list[Link]:
    """Copia objects a person mapped to a machine: the ones a sync reads revisions for."""
    got = rows(s, f"select {_L_COLS} from partner_object_link where connection_id = :c and status = 'confirmed' "
                  f"and machine_id is not null order by id limit :n", c=connection_id, n=max(1, min(limit, MAX_OBJECTS)))
    return [_link(r) for r in got]


def set_last_revision(s: TenantSession, link_id: UUID, revision: str, at: Optional[datetime]) -> None:
    execute(s, "update partner_object_link set last_revision = :r, last_revision_at = coalesce(:at, now()), "
               "updated_at = now() where id = :id", id=link_id, r=_text(revision, 100), at=at)


def record_revision(s: TenantSession, link_id: UUID, *, revision: str, status: str, message: Optional[str] = None,
                    author: Optional[str] = None, committed_at: Optional[datetime] = None, url: Optional[str] = None,
                    job_run_id: Optional[str] = None, detail: Optional[str] = None,
                    plc_version_id: Optional[UUID] = None, plc_change_id: Optional[UUID] = None) -> tuple[Revision, bool]:
    """Keep one Copia revision of a mapped machine. Idempotent per (link, revision): (revision, created)."""
    link = get_link(s, link_id)
    if link.machine_id is None:
        raise _bad("link_id", "the Copia object is not mapped to a machine")
    if status not in ("imported", "no_program", "parse_failed"):
        raise _bad("status", "unknown revision status")
    if url is not None and not str(url).startswith("https://"):
        url = None
    rev = _text(revision, 100)
    if not rev:
        raise _bad("revision", "revision id is required")
    r = one_or_none(
        s, f"""insert into partner_revision (id, tenant_id, link_id, machine_id, revision, message, author, committed_at,
                                             url, job_run_id, status, detail, plc_version_id, plc_change_id)
               values (:id, :t, :l, :m, :rev, :msg, :au, :at, :url, :run, :st, :det, :v, :ch)
               on conflict (link_id, revision) do nothing returning {_R_COLS}""",
        id=uuid7(), t=s.tenant_id, l=link_id, m=link.machine_id, rev=rev, msg=_text(message, 2000),
        au=_text(author, 200), at=committed_at, url=_text(url, 1000), run=_text(job_run_id, 64), st=status,
        det=_text(detail, 500), v=plc_version_id, ch=plc_change_id)
    if r is not None:
        return _rev(r), True
    got = one_or_none(s, f"select {_R_COLS} from partner_revision where link_id = :l and revision = :rev", l=link_id, rev=rev)
    return _rev(got), False


def list_revisions(s: TenantSession, *, machine_id: Optional[UUID] = None, cursor: Optional[str] = None,
                   limit: Optional[int] = None) -> Page[Revision]:
    """Oldest first by id (UUIDv7). Optionally one machine's."""
    where, params = [], {}
    if machine_id is not None:
        require_visible(s, "machine", machine_id)
        where.append("machine_id = :m")
        params["m"] = machine_id
    return paged_by_id(s, "partner_revision", f"select {_R_COLS} from partner_revision", where, params, cursor, limit, _rev)


def revision_for_version(s: TenantSession, plc_version_id: UUID) -> Optional[Revision]:
    """The Copia revision a PLC version came from ("view in Copia" next to a cited rung), or None."""
    r = one_or_none(s, f"select {_R_COLS} from partner_revision where plc_version_id = :v order by id desc limit 1",
                    v=plc_version_id)
    return _rev(r) if r else None


def machine_names(s: TenantSession, *, limit: int = MAX_OBJECTS) -> builtins.list[tuple[UUID, str]]:
    """(id, name) of the tenant's machines, for the Copia name rule. Bounded."""
    got = rows(s, "select id, name from machine order by name, id limit :n", n=max(1, min(int(limit), MAX_OBJECTS)))
    return [(r.id, r.name) for r in got]


def machine_labels(s: TenantSession, ids: Sequence[UUID]) -> dict[UUID, str]:
    """Names of these machines (the ones links point at), for display."""
    ids = [i for i in dict.fromkeys(ids) if i is not None][:MAX_OBJECTS]
    if not ids:
        return {}
    return {r.id: r.name for r in rows(s, "select id, name from machine where id = any(:ids)", ids=ids)}


# ---- SPARETECH parts -----------------------------------------------------------------------------

def storeroom_items(s: TenantSession, *, plant_id: Optional[UUID] = None, limit: int = MAX_ITEMS) -> builtins.list[StoreItemRow]:
    """Our storeroom parts with a part number, optionally one plant's storerooms. Bounded."""
    n = max(1, min(int(limit), MAX_ITEMS))
    if plant_id is not None:
        require_visible(s, "plant", plant_id)
        got = rows(s, "select i.id, i.raw_part_number, i.manufacturer, i.storeroom_id from storeroom_item i "
                      "join storeroom r on r.id = i.storeroom_id where r.plant_id = :p and i.raw_part_number is not null "
                      "order by i.id limit :n", p=plant_id, n=n)
    else:
        got = rows(s, "select id, raw_part_number, manufacturer, storeroom_id from storeroom_item "
                      "where raw_part_number is not null order by id limit :n", n=n)
    return [StoreItemRow(r.id, r.raw_part_number, r.manufacturer, r.storeroom_id) for r in got]


_FACT_KEYS = ("manufacturer", "part_number", "catalog_number")


def apply_matches(s: TenantSession, connection_id: UUID, matches: Sequence[PartMatchIn]) -> dict[str, int]:
    """Record SPARETECH matches. Our storeroom rows are never changed. A new match is 'linked' or 'needs_review'
    as the rule said. An existing link keeps a person's decision, except that a confirmed link whose
    manufacturer or part number changed at SPARETECH goes back to 'needs_review' (never applied silently)."""
    conn = get(s, connection_id)
    if conn.partner != "sparetech":
        raise _bad("connection_id", "parts belong to a SPARETECH connection")
    counts = {"linked": 0, "needs_review": 0, "unchanged": 0, "back_to_review": 0}
    for m in matches:
        if m.status not in ("linked", "needs_review"):
            raise _bad("status", "a rule match is linked or needs_review")
        attrs = _clean_attrs(m.attributes)
        why = _text("; ".join(m.reasons), 1000)
        old = one_or_none(s, f"select {_L_COLS} from partner_object_link where connection_id = :c and partner_ref = :ref "
                             f"and storeroom_item_id = :i and object_kind = 'material'",
                          c=connection_id, ref=m.ref, i=m.storeroom_item_id)
        if old is None:
            require_visible(s, "storeroom_item", m.storeroom_item_id)
            execute(s, """insert into partner_object_link (id, tenant_id, connection_id, partner, object_kind, partner_ref,
                                                          partner_name, storeroom_item_id, status, match_reason, attributes)
                          values (:id, :t, :c, 'sparetech', 'material', :ref, :name, :i, :st, :why, cast(:a as jsonb))""",
                    id=uuid7(), t=s.tenant_id, c=connection_id, ref=_text(m.ref, 300), name=_text(m.name, 300),
                    i=m.storeroom_item_id, st=m.status, why=why, a=json.dumps(attrs))
            counts[m.status] += 1
            continue
        prev = _link(old)
        status, reason = prev.status, prev.match_reason
        changed = any(prev.attributes.get(k) != attrs.get(k) for k in _FACT_KEYS)
        if prev.status in ("linked", "needs_review"):
            status, reason = m.status, why
        elif prev.status == "confirmed" and changed:
            status = "needs_review"
            reason = _text("changed at SPARETECH since a person confirmed it" + (f"; {why}" if why else ""), 1000)
            counts["back_to_review"] += 1
        execute(s, """update partner_object_link set attributes = cast(:a as jsonb), partner_name = :name, status = :st,
                        match_reason = :why, updated_at = now() where id = :id""",
                id=prev.id, a=json.dumps(attrs), name=_text(m.name, 300), st=status, why=reason)
        if status != prev.status and status in ("linked", "needs_review") and not (prev.status == "confirmed"):
            counts[status] += 1
        elif status == prev.status and not changed:
            counts["unchanged"] += 1
        elif status in ("linked", "needs_review") and prev.status != "confirmed":
            counts[status] += 1
    return counts


def facts_for_item(s: TenantSession, storeroom_item_id: UUID) -> builtins.list[PartFact]:
    """SPARETECH's values for one storeroom part, as cited sources: links a rule made with nothing
    disagreeing, or a person confirmed. Conflicts in review are not shown as facts."""
    require_visible(s, "storeroom_item", storeroom_item_id)
    got = rows(s, f"select {_L_COLS} from partner_object_link where storeroom_item_id = :i and object_kind = 'material' "
                  f"and status in ('linked', 'confirmed') order by id limit 20", i=storeroom_item_id)
    return [PartFact(r.id, r.storeroom_item_id, r.status, _j(r.attributes)) for r in got]


def facts_for_catalog(s: TenantSession, catalog_number: str, *, limit: int = 50) -> builtins.list[PartFact]:
    """The same, for every storeroom part of a normalised catalog number (spares and risk views key on it)."""
    base, _ = normalize_catalog_number(catalog_number or "")
    if not base:
        raise _bad("catalog_number", "catalog number is required")
    got = rows(s, f"select {_L_COLS} from partner_object_link where object_kind = 'material' "
                  f"and status in ('linked', 'confirmed') and attributes->>'catalog_number' = :cat "
                  f"order by id limit :n", cat=base, n=max(1, min(limit, 200)))
    return [PartFact(r.id, r.storeroom_item_id, r.status, _j(r.attributes)) for r in got]


# ---- service role: schedule and secrets ----------------------------------------------------------

def due(svc: ServiceSession, limit: int = MAX_DUE) -> builtins.list[SyncTarget]:
    """Every connected partner connection with a member to sync as (who connected it, else an owner)."""
    got = rows(svc, """
        select c.id, c.tenant_id, c.partner,
               coalesce((select m.user_id from tenant_member m where m.tenant_id = c.tenant_id
                         and m.user_id = c.connected_by),
                        (select m.user_id from tenant_member m where m.tenant_id = c.tenant_id
                         and m.role = 'owner' order by m.user_id limit 1)) as user_id
        from partner_connection c where c.status <> 'disconnected' and c.secret_ref is not null
        order by c.tenant_id, c.partner limit :n""", n=max(1, min(int(limit), MAX_DUE)))
    return [SyncTarget(tenant_id=r.tenant_id, user_id=r.user_id, connection_id=r.id, partner=r.partner)
            for r in got if r.user_id is not None]


def vault_available(svc: ServiceSession) -> bool:
    return _cmms.vault_available(svc)


def put_secret(svc: ServiceSession, tenant_id: UUID, partner: str, value: str) -> str:
    """Store a token in Supabase Vault (the integrations secret store); returns 'vault:<id>'."""
    check_partner(partner)
    if not value or not value.strip():
        raise _bad("api_key", "the token is empty")
    if not vault_available(svc):
        raise StoreInvalidInput("Supabase Vault is not available here; set the token as a host secret "
                                "(an environment variable named PARTNER_...) and connect with its name",
                                details={"field": "api_key", "vault": False})
    r = one_or_none(svc, "select vault.create_secret(:v, :n, :d) as id", v=value.strip(),
                    n=f"partner:{tenant_id}:{partner}:{uuid7()}", d=f"{partner} token (read-only connector)")
    return f"vault:{r.id}"


def drop_secret(svc: ServiceSession, ref: Optional[str]) -> None:
    """Delete a Vault secret we created. Host secrets (env:) are the operator's: left alone."""
    _cmms.drop_secret(svc, ref)


def resolve_secret(svc: Optional[ServiceSession], ref: Optional[str], environ: Mapping[str, str]) -> str:
    """The token behind a reference. `environ` is passed in (libraries never read env themselves)."""
    if not ref:
        raise _bad("secret_ref", "partner connection has no token; connect it again")
    if ref.startswith("env:"):
        name = env_ref(ref[4:])[4:]
        value = environ.get(name)
        if not value:
            raise _bad("secret_ref", f"host secret {name} is not set on this server", env=name)
        return value
    if VAULT_REF.match(ref):
        return _cmms.resolve_secret(svc, ref, environ)
    raise _bad("secret_ref", "secret reference must be env:PARTNER_... or vault:<id>")


__all__ = [
    "ENV_NAME", "LINK_STATUSES", "MAX_ITEMS", "MAX_OBJECTS", "PARTNERS", "REVIEW_STATUSES", "SCOPE_KEYS", "STATUSES",
    "Connection", "Link", "ObjectIn", "PartFact", "PartMatchIn", "Revision", "StoreItemRow", "SyncTarget",
    "apply_matches", "begin_sync", "check_partner", "confirm_link", "confirmed_links", "connect", "disconnect",
    "drop_secret", "due", "env_ref", "facts_for_catalog", "facts_for_item", "fail_sync", "finish_sync", "get",
    "get_by_partner", "get_link", "list_connections", "machine_labels", "machine_names", "list_links", "list_revisions", "put_secret", "record_revision",
    "reject_link", "resolve_secret", "review_count", "revision_for_version", "set_last_revision", "storeroom_items",
    "upsert_objects", "vault_available",
]
