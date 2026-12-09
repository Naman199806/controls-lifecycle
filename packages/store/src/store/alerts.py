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
from datetime import date, datetime, timedelta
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



# ---- line-owner alerts on the phone (brief 129) -----------------------------------------------
# Rules, push subscriptions and the alert_event log (db/migrations/0058). The decision of what to send is
# ``rules.alerting`` (store never imports rules); the worker reads ``evaluation_inputs``, decides, and writes
# ``record_sends``. A person reads and acknowledges only their own events (RLS).

RULE_KINDS = frozenset({"line_down", "oee_below_target", "unapproved_plc_change", "review_waiting",
                        "critical_spare_below_min"})   # must match alert_rule.kind (0058); a test keeps them in sync
CHANNELS = frozenset({"push", "in_app"})
MAX_RULES_PER_SAVE = 20
MAX_PUSH_PER_USER = 10
FACT_LOOKBACK_HOURS = 24
STATE_LOOKBACK_DAYS = 7
EXISTING_LOOKBACK_HOURS = 48
MAX_EVENTS_PAGE = 100
_HHMM_OK = frozenset(f"{h:02d}:{m:02d}" for h in range(24) for m in range(60))


@dataclass(frozen=True)
class AlertRuleIn:
    kind: str
    threshold: float | None = None
    enabled: bool = True
    channel: str = "push"
    quiet_start: str | None = None
    quiet_end: str | None = None
    utc_offset_minutes: int = 0
    escalate_after_minutes: int = 15
    daily_cap: int = 10


@dataclass(frozen=True)
class AlertRule:
    id: UUID
    line_id: UUID
    user_id: UUID
    kind: str
    threshold: float | None
    enabled: bool
    channel: str
    quiet_start: str | None
    quiet_end: str | None
    utc_offset_minutes: int
    escalate_after_minutes: int
    daily_cap: int


@dataclass(frozen=True)
class AlertEvent:
    id: UUID
    line_id: UUID
    line_name: str | None
    recipient_id: UUID
    kind: str
    event_key: str
    title: str
    detail: str
    deep_link: str
    channel: str
    rule: str
    source: str
    reason_note: str
    escalated_from: str | None
    created_at: datetime
    acknowledged_at: datetime | None


@dataclass(frozen=True)
class PushTarget:
    endpoint: str
    p256dh: str
    auth: str


def _rule_check(r: AlertRuleIn) -> None:
    if r.kind not in RULE_KINDS:
        raise _bad("kind", f"unknown alert kind {r.kind!r}")
    if r.channel not in CHANNELS:
        raise _bad("channel", "channel must be push or in_app")
    if r.threshold is not None and not (0 <= r.threshold <= 100_000):
        raise _bad("threshold", "threshold must be between 0 and 100000")
    if (r.quiet_start is None) != (r.quiet_end is None):
        raise _bad("quiet_start", "set both quiet_start and quiet_end, or neither")
    for name in ("quiet_start", "quiet_end"):
        v = getattr(r, name)
        if v is not None and v not in _HHMM_OK:
            raise _bad(name, "quiet hours are HH:MM, 24 hour")
    if not -840 <= r.utc_offset_minutes <= 840:
        raise _bad("utc_offset_minutes", "must be between -840 and 840")
    if not 1 <= r.escalate_after_minutes <= 1440:
        raise _bad("escalate_after_minutes", "must be between 1 and 1440")
    if not 1 <= r.daily_cap <= 100:
        raise _bad("daily_cap", "must be between 1 and 100")


_R_COLS = ("id, line_id, user_id, kind, threshold::float8 as threshold, enabled, channel, quiet_start, quiet_end, "
           "utc_offset_minutes, escalate_after_minutes, daily_cap")


def _map_rule(r) -> AlertRule:
    return AlertRule(id=r.id, line_id=r.line_id, user_id=r.user_id, kind=r.kind, threshold=r.threshold,
                     enabled=r.enabled, channel=r.channel, quiet_start=r.quiet_start, quiet_end=r.quiet_end,
                     utc_offset_minutes=r.utc_offset_minutes, escalate_after_minutes=r.escalate_after_minutes,
                     daily_cap=r.daily_cap)


def list_alert_rules(s: TenantSession, line_id: UUID) -> list[AlertRule]:
    """My saved rules for a line (a kind with no row uses the role default in rules.alerting)."""
    return [_map_rule(r) for r in rows(
        s, f"select {_R_COLS} from alert_rule where line_id = :l and user_id = :u order by kind", l=line_id, u=s.user_id)]


def save_alert_rules(s: TenantSession, line_id: UUID, items: Sequence[AlertRuleIn]) -> list[AlertRule]:
    """Upsert my rules for a line (other people's rules are never touched)."""
    if len(items) > MAX_RULES_PER_SAVE:
        raise _bad("rules", f"at most {MAX_RULES_PER_SAVE} rules per save")
    if len({i.kind for i in items}) != len(items):
        raise _bad("rules", "one rule per kind")
    for i in items:
        _rule_check(i)
    if one_or_none(s, "select 1 from line where id = :l", l=line_id) is None:
        from .errors import StoreNotFound
        raise StoreNotFound("line not found", details={"id": str(line_id)})
    for i in items:
        execute(s, "insert into alert_rule (id, tenant_id, line_id, user_id, kind, threshold, enabled, channel, "
                   "quiet_start, quiet_end, utc_offset_minutes, escalate_after_minutes, daily_cap) "
                   "values (:id, :t, :l, :u, :k, :thr, :en, :ch, :qs, :qe, :off, :esc, :cap) "
                   "on conflict (tenant_id, line_id, user_id, kind) do update set threshold = excluded.threshold, "
                   "enabled = excluded.enabled, channel = excluded.channel, quiet_start = excluded.quiet_start, "
                   "quiet_end = excluded.quiet_end, utc_offset_minutes = excluded.utc_offset_minutes, "
                   "escalate_after_minutes = excluded.escalate_after_minutes, daily_cap = excluded.daily_cap, "
                   "updated_at = now()",
                id=uuid7(), t=s.tenant_id, l=line_id, u=s.user_id, k=i.kind, thr=i.threshold, en=i.enabled,
                ch=i.channel, qs=i.quiet_start, qe=i.quiet_end, off=i.utc_offset_minutes,
                esc=i.escalate_after_minutes, cap=i.daily_cap)
    return list_alert_rules(s, line_id)


def add_push_subscription(s: TenantSession, *, endpoint: str, p256dh: str, auth: str,
                          user_agent: str | None = None) -> None:
    """Remember this browser for Web Push. Re-subscribing the same endpoint refreshes its keys."""
    if not (10 <= len(endpoint) <= 2000) or not endpoint.startswith("https://"):
        raise _bad("endpoint", "endpoint must be an https URL")
    if not p256dh or len(p256dh) > 200 or not auth or len(auth) > 100:
        raise _bad("keys", "p256dh and auth are required")
    mine = one_or_none(s, "select count(*) as n from push_subscription where user_id = :u and endpoint <> :e",
                       u=s.user_id, e=endpoint).n
    if mine >= MAX_PUSH_PER_USER:
        raise _bad("endpoint", f"at most {MAX_PUSH_PER_USER} devices per person")
    ua = user_agent[:300] if user_agent else None
    # Refresh my own row first; an UPSERT would trip RLS on someone else's endpoint instead of doing nothing.
    if execute(s, "update push_subscription set p256dh = :p, auth = :a, user_agent = :ua "
                  "where endpoint = :e and user_id = :u", p=p256dh, a=auth, ua=ua, e=endpoint, u=s.user_id) > 0:
        return
    execute(s, "insert into push_subscription (id, tenant_id, user_id, endpoint, p256dh, auth, user_agent) "
               "values (:id, :t, :u, :e, :p, :a, :ua) on conflict (endpoint) do nothing",
            id=uuid7(), t=s.tenant_id, u=s.user_id, e=endpoint, p=p256dh, a=auth, ua=ua)


def remove_push_subscription(s: TenantSession, endpoint: str) -> bool:
    return execute(s, "delete from push_subscription where user_id = :u and endpoint = :e", u=s.user_id, e=endpoint) > 0


_E_SELECT = ("select e.id, e.line_id, l.name as line_name, e.recipient_id, e.kind, e.event_key, e.title, e.detail, "
             "e.deep_link, e.channel, e.rule, e.source, e.reason_note, e.escalated_from, e.created_at, "
             "e.acknowledged_at from alert_event e left join line l on l.id = e.line_id")


def _map_event(r) -> AlertEvent:
    return AlertEvent(id=r.id, line_id=r.line_id, line_name=r.line_name, recipient_id=r.recipient_id, kind=r.kind,
                      event_key=r.event_key, title=r.title, detail=r.detail, deep_link=r.deep_link,
                      channel=r.channel, rule=r.rule, source=r.source, reason_note=r.reason_note,
                      escalated_from=r.escalated_from, created_at=r.created_at, acknowledged_at=r.acknowledged_at)


def list_my_events(s: TenantSession, *, open_only: bool = False, limit: int = 50,
                   cursor: str | None = None) -> Page[AlertEvent]:
    """My alerts, newest first, keyset-paged."""
    from .pagination import decode_cursor, encode_cursor
    n = min(clamp_limit(limit), MAX_EVENTS_PAGE)
    key = decode_cursor("alert_event", cursor)
    where = ["e.recipient_id = :u"]
    params: dict = {"u": s.user_id, "n": n + 1}
    if open_only:
        where.append("e.acknowledged_at is null")
    if key:
        where.append("(e.created_at, e.id) < (cast(:ca as timestamptz), cast(:ci as uuid))")
        params["ca"], params["ci"] = key[0], key[1]
    got = rows(s, f"{_E_SELECT} where {' and '.join(where)} order by e.created_at desc, e.id desc limit :n", **params)
    items = [_map_event(r) for r in got[:n]]
    nxt = encode_cursor("alert_event", [items[-1].created_at.isoformat(), items[-1].id]) if len(got) > n else None
    return Page(items=items, next_cursor=nxt)


def get_my_event(s: TenantSession, event_id: UUID) -> AlertEvent:
    from .errors import StoreNotFound
    r = one_or_none(s, f"{_E_SELECT} where e.id = :i and e.recipient_id = :u", i=event_id, u=s.user_id)
    if r is None:
        raise StoreNotFound("alert not found", details={"id": str(event_id)})
    return _map_event(r)


def acknowledge_event(s: TenantSession, event_id: UUID) -> AlertEvent:
    """Mark my alert as seen. Idempotent. An acknowledged alert is never escalated."""
    get_my_event(s, event_id)
    execute(s, "update alert_event set acknowledged_at = coalesce(acknowledged_at, now()) "
               "where id = :i and recipient_id = :u", i=event_id, u=s.user_id)
    return get_my_event(s, event_id)


def unread_alert_count(s: TenantSession) -> int:
    return int(one_or_none(s, "select count(*) as n from alert_event where recipient_id = :u and acknowledged_at is null",
                           u=s.user_id).n)


# ---- the worker side: inputs for rules.alerting, and writing what it decided ------------------------

@dataclass(frozen=True)
class FactRow:
    kind: str
    line_id: UUID
    key: str
    value: float
    limit: float | None
    occurred_at: datetime
    title: str
    detail: str
    deep_link: str


@dataclass(frozen=True)
class StewardFact:
    line_id: UUID
    user_id: UUID
    role: str
    display_name: str
    away_from: date | None
    away_until: date | None


@dataclass(frozen=True)
class ExistingEvent:
    line_id: UUID
    recipient_id: UUID
    event_key: str
    kind: str
    created_at: datetime
    acknowledged: bool
    is_escalation: bool
    escalated: bool
    title: str = ""
    deep_link: str = ""


@dataclass(frozen=True)
class EvalInputs:
    tenant_id: UUID
    stewards: tuple[StewardFact, ...]
    rules: tuple[AlertRule, ...]
    facts: tuple[FactRow, ...]
    existing: tuple[ExistingEvent, ...]


@dataclass(frozen=True)
class SendIn:
    recipient_id: UUID
    line_id: UUID
    kind: str
    event_key: str
    title: str
    detail: str
    deep_link: str
    channel: str
    rule: str
    source: str
    reason_note: str = ""
    escalated_from: str | None = None


def alert_tenants(s: ServiceSession, limit: int = 10_000) -> list[UUID]:
    """Tenants with at least one line steward: the only ones with someone to alert."""
    return [r.tenant_id for r in rows(
        s, "select distinct tenant_id from line_steward order by tenant_id limit :n", n=max(1, min(int(limit), 10_000)))]


def evaluation_inputs(s: ServiceSession, tenant_id: UUID, now: datetime) -> EvalInputs:
    """Everything ``rules.alerting.plan`` needs for one tenant. Read-only: nothing is written to the plant."""
    if now.tzinfo is None:
        raise _bad("now", "now must include a timezone")
    t = UUID(str(tenant_id))
    stw = [StewardFact(r.line_id, r.user_id, r.role, r.display_name, r.away_from, r.away_until) for r in rows(
        s, "select line_id, user_id, role, display_name, away_from, away_until from line_steward "
           "where tenant_id = :t order by line_id, role, user_id", t=t)]
    lines = sorted({x.line_id for x in stw}, key=str)
    if not lines:
        return EvalInputs(t, (), (), (), ())
    rules_ = tuple(_map_rule(r) for r in rows(
        s, f"select {_R_COLS} from alert_rule where tenant_id = :t order by line_id, user_id, kind", t=t))
    since = now - timedelta(hours=FACT_LOOKBACK_HOURS)
    state_since = now - timedelta(days=STATE_LOOKBACK_DAYS)
    p = {"t": t, "lines": lines, "since": since, "ssince": state_since, "now": now}
    facts: list[FactRow] = []
    for r in rows(s, "select d.id, coalesce(d.line_id, m.line_id) as line_id, d.started_at, l.name as line_name, "
                     "m.name as machine_name, d.reason_text, i.id as incident_id, "
                     "extract(epoch from (d.ended_at - d.started_at)) / 60.0 as minutes "
                     "from downtime_event d left join machine m on m.id = d.machine_id "
                     "join line l on l.id = coalesce(d.line_id, m.line_id) "
                     "left join incident i on i.downtime_event_id = d.id "
                     "where d.tenant_id = :t and not d.planned and d.ended_at >= :since "
                     "and coalesce(d.line_id, m.line_id) = any(cast(:lines as uuid[])) order by d.started_at, d.id", **p):
        mins = float(r.minutes)
        what = f"{r.machine_name}: " if r.machine_name else ""
        facts.append(FactRow("line_down", r.line_id, f"downtime:{r.id}", mins, None, r.started_at,
                             f"{r.line_name} was down {round(mins)} min",
                             f"{what}{r.reason_text or 'unplanned stop'}",
                             f"/incidents/{r.incident_id}" if r.incident_id else f"/lines/{r.line_id}"))
    for r in rows(s, "select distinct on (r.line_id) r.id, r.line_id, r.shift_name, r.end_at, l.name as line_name, "
                     "(r.sections->'numbers'->>'oee')::float8 as oee from shift_report r join line l on l.id = r.line_id "
                     "where r.tenant_id = :t and r.line_id = any(cast(:lines as uuid[])) and r.end_at >= :since "
                     "and r.end_at <= :now order by r.line_id, r.end_at desc", **p):
        if r.oee is None:
            continue
        pct = r.oee * 100 if r.oee <= 1.0 else r.oee
        facts.append(FactRow("oee_below_target", r.line_id, f"oee:{r.id}", round(pct, 1), None, r.end_at,
                             f"{r.line_name} OEE {round(pct)}% on {r.shift_name}", "", f"/lines/{r.line_id}"))
    for r in rows(s, "select c.id, m.line_id, m.id as machine_id, m.name as machine_name, c.created_at, "
                     "extract(epoch from (cast(:now as timestamptz) - c.created_at)) / 3600.0 as hours "
                     "from plc_change c join machine m on m.id = c.machine_id "
                     "where c.tenant_id = :t and m.line_id = any(cast(:lines as uuid[])) and c.created_at >= :ssince "
                     "and not exists (select 1 from plc_change_link k where k.change_id = c.id) "
                     "order by c.created_at, c.id", **p):
        facts.append(FactRow("unapproved_plc_change", r.line_id, f"plc_change:{r.id}", float(r.hours), None, r.created_at,
                             f"PLC change on {r.machine_name} not approved",
                             f"Open {round(float(r.hours))} h with no incident or review linked",
                             f"/machines/{r.machine_id}"))
    for r in rows(s, "select c.id, c.line_id, c.title, c.created_at, l.name as line_name, "
                     "extract(epoch from (cast(:now as timestamptz) - c.updated_at)) / 3600.0 as hours "
                     "from change_request c join line l on l.id = c.line_id "
                     "where c.tenant_id = :t and c.line_id = any(cast(:lines as uuid[])) and c.status = 'open' "
                     "and c.updated_at >= :ssince order by c.created_at, c.id", **p):
        facts.append(FactRow("review_waiting", r.line_id, f"change_request:{r.id}", float(r.hours), None, r.created_at,
                             f"Review waiting: {r.title}", f"{r.line_name}, {round(float(r.hours))} h",
                             f"/lines/{r.line_id}/hub/changes/{r.id}"))
    for r in rows(s, "select distinct on (si.id, m.line_id) si.id, m.line_id, l.name as line_name, si.quantity, "
                     "si.min_qty, coalesce(si.raw_part_number, si.raw_description, 'spare') as label "
                     "from storeroom_item si join device d on d.catalog_part_id = si.catalog_part_id "
                     "and d.tenant_id = si.tenant_id join panel pn on pn.id = d.panel_id "
                     "join machine m on m.id = pn.machine_id join line l on l.id = m.line_id "
                     "where si.tenant_id = :t and si.catalog_part_id is not null and si.min_qty is not null "
                     "and si.quantity < si.min_qty and m.criticality >= 4 "
                     "and m.line_id = any(cast(:lines as uuid[])) order by si.id, m.line_id", **p):
        facts.append(FactRow("critical_spare_below_min", r.line_id, f"spare:{r.id}:{r.quantity}", float(r.quantity),
                             float(r.min_qty), now, f"Critical spare low: {r.label}",
                             f"{r.quantity} on the shelf, minimum {r.min_qty} ({r.line_name})", "/spares"))
    existing = tuple(ExistingEvent(r.line_id, r.recipient_id, r.event_key, r.kind, r.created_at, r.acknowledged,
                                   r.escalation, r.escalated, r.title, r.deep_link) for r in rows(
        s, "select e.line_id, e.recipient_id, e.event_key, e.kind, e.title, e.deep_link, e.created_at, e.acknowledged_at is not null as acknowledged, "
           "e.escalated_from is not null as escalation, exists (select 1 from alert_event x where x.tenant_id = e.tenant_id "
           "and x.escalated_from = e.event_key) as escalated from alert_event e "
           "where e.tenant_id = :t and e.created_at >= :ex order by e.created_at, e.id",
        t=t, ex=now - timedelta(hours=EXISTING_LOOKBACK_HOURS)))
    return EvalInputs(t, tuple(stw), rules_, tuple(facts), existing)


def record_sends(s: ServiceSession, tenant_id: UUID, sends: Sequence[SendIn], now: datetime) -> list[AlertEvent]:
    """Store what ``rules.alerting`` decided. unique (tenant, recipient, event_key) makes a re-run or a retried job
    harmless: only rows that were new come back, and only those get a push."""
    if len(sends) > MAX_ALERTS_PER_SCAN:
        raise _bad("sends", f"at most {MAX_ALERTS_PER_SCAN} alerts per run")
    out: list[AlertEvent] = []
    for x in sends:
        r = one_or_none(
            s, "insert into alert_event (id, tenant_id, line_id, recipient_id, kind, event_key, title, detail, deep_link, "
               "channel, rule, source, reason_note, escalated_from, push_status, created_at) "
               "values (:id, :t, :l, :u, :k, :key, :ti, :de, :dl, :ch, :ru, :so, :rn, :ef, :ps, :now) "
               "on conflict (tenant_id, recipient_id, event_key) do nothing returning id",
            id=uuid7(), t=UUID(str(tenant_id)), l=x.line_id, u=x.recipient_id, k=x.kind, key=x.event_key[:300],
            ti=x.title[:MAX_TITLE], de=x.detail[:MAX_BODY], dl=x.deep_link[:500], ch=x.channel, ru=x.rule,
            so=x.source[:600], rn=x.reason_note[:200], ef=x.escalated_from,
            ps="pending" if x.channel == "push" else "none", now=now)
        if r is not None:
            e = one_or_none(s, f"{_E_SELECT} where e.id = :i", i=r.id)
            out.append(_map_event(e))
    return out


def push_targets(s: ServiceSession, tenant_id: UUID, user_id: UUID) -> list[PushTarget]:
    return [PushTarget(r.endpoint, r.p256dh, r.auth) for r in rows(
        s, "select endpoint, p256dh, auth from push_subscription where tenant_id = :t and user_id = :u order by created_at",
        t=UUID(str(tenant_id)), u=user_id)]


def mark_push(s: ServiceSession, event_id: UUID, status: str) -> None:
    if status not in ("sent", "failed", "none"):
        raise _bad("status", "status must be sent, failed or none")
    execute(s, "update alert_event set push_status = :st where id = :i", st=status, i=event_id)


def drop_push_endpoint(s: ServiceSession, endpoint: str) -> None:
    """A push service said the subscription is gone (404/410): forget it."""
    execute(s, "delete from push_subscription where endpoint = :e", e=endpoint)
