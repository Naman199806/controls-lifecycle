"""Alerts repository: what changed in a tenant's installed base, who has read it, digest bookkeeping.

The scan reads facts (``scan_facts``), the worker decides what changed (deterministic diff, no
LLM), and ``commit_scan`` stores the new state plus the alerts in the same transaction. Lifecycle
facts come from the shared catalog only: only confirmed records reach it, each with its source URL.
Read receipts and the digest opt-out are per user. Nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from parser import normalize_catalog_number

from ._sql import execute, one_or_none, rows
from .errors import StoreInvalidCursor, StoreInvalidInput
from .pagination import Page, clamp_limit
from .session import ServiceSession, TenantSession
from .walkdowns import uuid7

# Must match the CHECK constraint on alert.kind (db/migrations/0014). A test keeps them in sync.
KINDS = frozenset({"lifecycle_change", "spare_zero", "risk_threshold"})
MAX_SCAN_DEVICES = 50_000
MAX_SCAN_SPARES = 100_000
MAX_ALERTS_PER_SCAN = 5_000
MAX_MARK = 500
MAX_TITLE = 300
MAX_BODY = 2000
MAX_VALUE = 100
MAX_SUBJECT = 300
MAX_DIGEST_ALERTS = 200


# ---- facts the scan reads -------------------------------------------------------------------

@dataclass(frozen=True)
class DeviceFact:
    """One device of the installed base with its confirmed lifecycle (None = no catalog record)."""
    id: UUID
    name: str
    machine_id: UUID
    machine_name: str
    plant_id: UUID
    criticality: int | None
    downtime_cost_per_hour: float | None
    raw_catalog_number: str
    catalog_number: str          # normalized base
    series: str | None
    vendor: str
    is_controller: bool
    lifecycle_status: str | None
    lifecycle_source_url: str | None
    lifecycle_checked_on: date | None
    lifecycle_last_time_buy: date | None = None


@dataclass(frozen=True)
class SpareFact:
    """Quantity of one catalog number (base + series) in one storeroom, summed over its rows."""
    storeroom_id: UUID
    storeroom_name: str
    plant_id: UUID | None
    raw_catalog_number: str
    catalog_number: str
    series: str | None
    manufacturer: str | None
    quantity: int


@dataclass(frozen=True)
class ScanFacts:
    devices: tuple[DeviceFact, ...]
    spares: tuple[SpareFact, ...]


# ---- alerts ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class AlertIn:
    kind: str
    subject: str
    title: str
    body: str
    new_value: str
    old_value: str | None = None
    catalog_number: str | None = None
    device_id: UUID | None = None
    machine_id: UUID | None = None
    storeroom_id: UUID | None = None
    source_url: str | None = None
    source_note: str | None = None


@dataclass(frozen=True)
class Alert:
    id: UUID
    kind: str
    subject: str
    title: str
    body: str
    old_value: str | None
    new_value: str
    catalog_number: str | None
    device_id: UUID | None
    machine_id: UUID | None
    storeroom_id: UUID | None
    source_url: str | None
    source_note: str | None
    created_at: datetime
    read: bool


@dataclass(frozen=True)
class Preferences:
    digest_opt_out: bool
    updated_at: datetime | None


@dataclass(frozen=True)
class Recipient:
    user_id: UUID
    email: str | None


@dataclass(frozen=True)
class ScheduleTarget:
    tenant_id: UUID
    tenant_name: str
    user_id: UUID          # an owner: background jobs act as a member so RLS still applies


def _bad(field_name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name})


def _text(value: str | None, name: str, limit: int, *, required: bool = False) -> None:
    if value is None:
        if required:
            raise _bad(name, f"{name} is required")
        return
    if required and not value.strip():
        raise _bad(name, f"{name} is required")
    if len(value) > limit:
        raise _bad(name, f"{name} must be at most {limit} characters")


def validate(a: AlertIn) -> None:
    """Raise StoreInvalidInput before any SQL runs (mirrors the 0014 CHECK constraints)."""
    if a.kind not in KINDS:
        raise StoreInvalidInput(f"unknown alert kind {a.kind!r}",
                                details={"field": "kind", "allowed": sorted(KINDS)})
    _text(a.subject, "subject", MAX_SUBJECT, required=True)
    _text(a.title, "title", MAX_TITLE, required=True)
    _text(a.body, "body", MAX_BODY)
    _text(a.new_value, "new_value", MAX_VALUE, required=True)
    _text(a.old_value, "old_value", MAX_VALUE)
    _text(a.source_note, "source_note", MAX_TITLE)
    if a.source_url is not None and not a.source_url.lower().startswith(("https://", "http://")):
        raise _bad("source_url", "source_url must be an http(s) URL")
    if a.kind == "lifecycle_change" and not a.source_url:
        raise _bad("source_url", "a lifecycle alert must cite its source")


# ---- scan -----------------------------------------------------------------------------------

_DEVICES_SQL = """
select d.id, d.name, d.machine_id, m.name as machine_name, l.plant_id, m.criticality,
       m.downtime_cost_per_hour, d.raw_catalog_number, coalesce(d.vendor, '') as vendor,
       coalesce(d.is_controller, false) as is_controller, d.catalog_part_id
from device d
join machine m on m.id = d.machine_id
join line l on l.id = m.line_id
where d.machine_id is not null
order by d.id
limit :lim
"""

_SPARES_SQL = """
select i.storeroom_id, r.name as storeroom_name, r.plant_id, i.raw_part_number, i.manufacturer,
       i.quantity
from storeroom_item i
join storeroom r on r.id = i.storeroom_id
where i.raw_part_number is not null and length(trim(i.raw_part_number)) > 0
order by i.storeroom_id, i.id
limit :lim
"""

# Newest confirmed lifecycle record per catalog part for the given base numbers.
_LIFECYCLE_SQL = """
select distinct on (p.id) p.id as part_id, p.catalog_number, p.series, mf.name as manufacturer,
       lr.status, lr.source_url, lr.checked_on, lr.last_time_buy
from catalog_part p
join manufacturer mf on mf.id = p.manufacturer_id
join lifecycle_record lr on lr.catalog_part_id = p.id
where p.catalog_number = any(:bases) or p.id = any(:ids)
order by p.id, lr.checked_on desc, lr.id desc
"""


def _too_many(what: str, limit: int) -> StoreInvalidInput:
    return StoreInvalidInput(f"too many {what} to scan in one run (limit {limit})",
                             details={"field": what, "limit": limit})


def _lifecycle_index(s: TenantSession, devs: Sequence) -> tuple[dict, dict]:
    bases = sorted({normalize_catalog_number(r.raw_catalog_number)[0] for r in devs} - {""})
    ids = sorted({r.catalog_part_id for r in devs if r.catalog_part_id}, key=str)
    if not bases and not ids:
        return {}, {}
    by_id: dict[UUID, object] = {}
    by_key: dict[tuple[str, str, str | None], object] = {}
    for r in rows(s, _LIFECYCLE_SQL, bases=bases, ids=ids):
        by_id[r.part_id] = r
        by_key[(r.manufacturer.casefold(), r.catalog_number, r.series)] = r
    return by_id, by_key


def _lifecycle_for(r, base: str, series: str | None, by_id: dict, by_key: dict):
    """Exact part link first, then same vendor + base + series, then the base-number record."""
    if r.catalog_part_id and r.catalog_part_id in by_id:
        return by_id[r.catalog_part_id]
    vendor = (r.vendor or "").casefold()
    return by_key.get((vendor, base, series)) or by_key.get((vendor, base, None))


def scan_facts(s: TenantSession) -> ScanFacts:
    """Every device of the tenant with its confirmed lifecycle, and every storeroom quantity."""
    devs = rows(s, _DEVICES_SQL, lim=MAX_SCAN_DEVICES + 1)
    if len(devs) > MAX_SCAN_DEVICES:
        raise _too_many("devices", MAX_SCAN_DEVICES)
    by_id, by_key = _lifecycle_index(s, devs)
    devices: list[DeviceFact] = []
    for r in devs:
        base, series = normalize_catalog_number(r.raw_catalog_number)
        lc = _lifecycle_for(r, base, series, by_id, by_key)
        devices.append(DeviceFact(
            id=r.id, name=r.name, machine_id=r.machine_id, machine_name=r.machine_name, plant_id=r.plant_id,
            criticality=r.criticality,
            downtime_cost_per_hour=None if r.downtime_cost_per_hour is None else float(r.downtime_cost_per_hour),
            raw_catalog_number=r.raw_catalog_number, catalog_number=base, series=series, vendor=r.vendor,
            is_controller=bool(r.is_controller),
            lifecycle_status=getattr(lc, "status", None), lifecycle_source_url=getattr(lc, "source_url", None),
            lifecycle_checked_on=getattr(lc, "checked_on", None),
            lifecycle_last_time_buy=getattr(lc, "last_time_buy", None)))
    items = rows(s, _SPARES_SQL, lim=MAX_SCAN_SPARES + 1)
    if len(items) > MAX_SCAN_SPARES:
        raise _too_many("spares", MAX_SCAN_SPARES)
    grouped: dict[tuple[UUID, str, str | None], dict] = {}
    for r in items:
        base, series = normalize_catalog_number(r.raw_part_number)
        if not base:
            continue
        g = grouped.setdefault((r.storeroom_id, base, series), {
            "storeroom_id": r.storeroom_id, "storeroom_name": r.storeroom_name, "plant_id": r.plant_id,
            "raw_catalog_number": r.raw_part_number.strip(), "catalog_number": base, "series": series,
            "manufacturer": r.manufacturer, "quantity": 0})
        g["quantity"] += max(0, int(r.quantity or 0))
    return ScanFacts(devices=tuple(devices), spares=tuple(SpareFact(**g) for g in grouped.values()))


def load_state(s: TenantSession) -> dict[str, str]:
    """Last seen value per subject. Takes a per-tenant lock so two scans never interleave."""
    one_or_none(s, "select pg_advisory_xact_lock(hashtextextended('alerts:' || :t, 0))", t=str(s.tenant_id))
    return {r.subject: r.value for r in rows(s, "select subject, value from alert_state")}


def commit_scan(s: TenantSession, state: dict[str, str], alerts: Iterable[AlertIn],
                *, removed: Iterable[str] = ()) -> list[Alert]:
    """Write the new state (upsert, delete ``removed``) and insert the alerts. Same transaction."""
    batch = [*alerts]
    if len(batch) > MAX_ALERTS_PER_SCAN:
        raise _too_many("alerts", MAX_ALERTS_PER_SCAN)
    for a in batch:
        validate(a)
    for subject, value in state.items():
        _text(subject, "subject", MAX_SUBJECT, required=True)
        _text(value, "value", MAX_VALUE)
    gone = [x for x in removed if x not in state]
    if gone:
        execute(s, "delete from alert_state where subject = any(:g)", g=gone)
    if state:
        subjects, values = zip(*sorted(state.items()))
        execute(
            s, "insert into alert_state (tenant_id, subject, value) "
               "select :t, x.subject, x.value from unnest(cast(:subs as text[]), cast(:vals as text[])) "
               "as x(subject, value) "
               "on conflict (tenant_id, subject) do update set value = excluded.value, updated_at = now() "
               "where alert_state.value is distinct from excluded.value",
            t=s.tenant_id, subs=[*subjects], vals=[*values])
    out: list[Alert] = []
    ids = sorted(uuid7() for _ in batch)   # ascending within the batch, so list order is stable
    for a, new_id in zip(batch, ids):
        r = one_or_none(
            s, f"insert into alert (id, tenant_id, kind, subject, title, body, old_value, new_value, "
               "catalog_number, device_id, machine_id, storeroom_id, source_url, source_note) "
               "values (:id, :t, :k, :sub, :title, :body, :old, :new, :cat, :d, :m, :r, :url, :note) "
               f"returning {_A_COLS}, false as read",
            id=new_id, t=s.tenant_id, k=a.kind, sub=a.subject, title=a.title, body=a.body, old=a.old_value,
            new=a.new_value, cat=a.catalog_number, d=a.device_id, m=a.machine_id, r=a.storeroom_id,
            url=a.source_url, note=a.source_note)
        out.append(_map(r))
    return out


# ---- reading and marking --------------------------------------------------------------------

_A_COLS = ("id, kind, subject, title, body, old_value, new_value, catalog_number, device_id, machine_id, "
           "storeroom_id, source_url, source_note, created_at")
_A_SELECT = (f"select {', '.join('a.' + c.strip() for c in _A_COLS.split(','))}, "
             "exists (select 1 from alert_read x where x.alert_id = a.id and x.user_id = :_u) as read "
             "from alert a")


def _map(r) -> Alert:
    return Alert(id=r.id, kind=r.kind, subject=r.subject, title=r.title, body=r.body, old_value=r.old_value,
                 new_value=r.new_value, catalog_number=r.catalog_number, device_id=r.device_id,
                 machine_id=r.machine_id, storeroom_id=r.storeroom_id, source_url=r.source_url,
                 source_note=r.source_note, created_at=r.created_at, read=bool(r.read))


def _cursor(id_: UUID) -> str:
    raw = json.dumps({"k": "alert", "v": str(id_)}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode(cursor: str) -> UUID:
    try:
        pad = "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(cursor + pad))
        if data.get("k") != "alert":
            raise ValueError("wrong list")
        return UUID(data["v"])
    except (ValueError, KeyError, TypeError, AttributeError, binascii.Error, json.JSONDecodeError):
        raise StoreInvalidCursor("invalid cursor for alert list", details={"kind": "alert"}) from None


def list(s: TenantSession, *, unread_only: bool = False, kind: str | None = None,  # noqa: A001
         cursor: str | None = None, limit: int | None = None) -> Page[Alert]:
    """Newest first (UUIDv7 ids sort by time), with this user's read flag."""
    n = clamp_limit(limit)
    where, params = [], {"_u": s.user_id, "_lim": n + 1}
    if unread_only:
        where.append("not exists (select 1 from alert_read x where x.alert_id = a.id and x.user_id = :_u)")
    if kind is not None:
        if kind not in KINDS:
            raise StoreInvalidInput(f"unknown alert kind {kind!r}", details={"field": "kind",
                                                                              "allowed": sorted(KINDS)})
        where.append("a.kind = :_k")
        params["_k"] = kind
    if cursor:
        where.append("a.id < :_before")
        params["_before"] = _decode(cursor)
    sql = _A_SELECT + (" where " + " and ".join(where) if where else "") + " order by a.id desc limit :_lim"
    got = rows(s, sql, **params)
    items = [_map(r) for r in got[:n]]
    return Page(items=items, next_cursor=_cursor(got[n - 1].id) if len(got) > n else None)


def unread_count(s: TenantSession) -> int:
    r = one_or_none(s, "select count(*) as n from alert a where not exists "
                       "(select 1 from alert_read x where x.alert_id = a.id and x.user_id = :u)", u=s.user_id)
    return int(r.n)


def mark_read(s: TenantSession, alert_ids: Iterable[UUID]) -> int:
    """Mark alerts read for this user. Unknown or other-tenant ids are ignored. Returns newly marked."""
    ids = [*dict.fromkeys(UUID(str(x)) for x in alert_ids)]
    if len(ids) > MAX_MARK:
        raise StoreInvalidInput(f"at most {MAX_MARK} alerts per request", details={"field": "ids",
                                                                                    "limit": MAX_MARK})
    if not ids:
        return 0
    return execute(s, "insert into alert_read (alert_id, user_id, tenant_id) "
                      "select a.id, :u, a.tenant_id from alert a where a.id = any(:ids) "
                      "on conflict do nothing", u=s.user_id, ids=ids)


def mark_all_read(s: TenantSession) -> int:
    return execute(s, "insert into alert_read (alert_id, user_id, tenant_id) "
                      "select a.id, :u, a.tenant_id from alert a on conflict do nothing", u=s.user_id)


# ---- preferences ----------------------------------------------------------------------------

def get_preferences(s: TenantSession) -> Preferences:
    r = one_or_none(s, "select digest_opt_out, updated_at from alert_preference "
                       "where tenant_id = :t and user_id = :u", t=s.tenant_id, u=s.user_id)
    return Preferences(digest_opt_out=False, updated_at=None) if r is None else \
        Preferences(digest_opt_out=bool(r.digest_opt_out), updated_at=r.updated_at)


def set_preferences(s: TenantSession, *, digest_opt_out: bool) -> Preferences:
    if not isinstance(digest_opt_out, bool):
        raise _bad("digest_opt_out", "digest_opt_out must be true or false")
    r = one_or_none(
        s, "insert into alert_preference (tenant_id, user_id, digest_opt_out) values (:t, :u, :o) "
           "on conflict (tenant_id, user_id) do update set digest_opt_out = excluded.digest_opt_out, "
           "updated_at = now() returning digest_opt_out, updated_at",
        t=s.tenant_id, u=s.user_id, o=digest_opt_out)
    return Preferences(digest_opt_out=bool(r.digest_opt_out), updated_at=r.updated_at)


# ---- digest ---------------------------------------------------------------------------------

def digest_recipients(s: ServiceSession, tenant_id: UUID | str) -> list[Recipient]:
    """Members of the tenant who have not opted out, with their sign-in email (service role).

    Goes through the ``alert_digest_recipients`` function (0014): auth.users is not readable directly.
    """
    got = rows(s, "select user_id, email from alert_digest_recipients(:t)", t=UUID(str(tenant_id)))
    return [Recipient(user_id=r.user_id, email=r.email) for r in got]


def schedule_targets(s: ServiceSession, limit: int = 10_000) -> list[ScheduleTarget]:
    """One owner per tenant, so the weekly scheduler can run scans and digests as a member."""
    got = rows(
        s, "select distinct on (t.id) t.id, t.name, m.user_id from tenant t "
           "join tenant_member m on m.tenant_id = t.id where m.role = 'owner' "
           "order by t.id, m.user_id limit :n", n=max(1, min(int(limit), 10_000)))
    return [ScheduleTarget(tenant_id=r.id, tenant_name=r.name, user_id=r.user_id) for r in got]


def digest_alerts(s: TenantSession, since: datetime, limit: int = MAX_DIGEST_ALERTS) -> list[Alert]:
    """Alerts created since ``since`` (newest first), with this user's read flag."""
    if since.tzinfo is None:
        raise _bad("since", "since must include a timezone")
    n = max(1, min(int(limit), MAX_DIGEST_ALERTS))
    return [_map(r) for r in rows(s, _A_SELECT + " where a.created_at >= :since order by a.id desc limit :n",
                                  _u=s.user_id, since=since, n=n)]


def claim_digest(s: TenantSession, week_start: date, alert_count: int) -> bool:
    """Reserve this user's digest for the week. False when it was already sent (retry-safe)."""
    r = one_or_none(s, "insert into alert_digest (tenant_id, user_id, week_start, alert_count) "
                       "values (:t, :u, :w, :n) on conflict do nothing returning week_start",
                    t=s.tenant_id, u=s.user_id, w=week_start, n=max(0, int(alert_count)))
    return r is not None

