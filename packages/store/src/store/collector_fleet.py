"""Collector fleet (brief 302): collectors, versioned cloud config, diagnostics bundles and signed releases.

Functions take a tenant session (a plant's own admins and its collector's API key; RLS applies) or a service session
(Racklore staff, across tenants). Every change to a collector is written to that tenant's audit trail in the same
transaction. Publishing a config that carries a tag map also saves it as the connection's signal map, so the server
reads the values the same way the collector sends them. Read-only toward plant systems.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Optional
from uuid import UUID

from . import audit, connections
from ._sql import Session, execute, one_or_none, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .walkdowns import uuid7

_CURSOR = "fleet_collector"
RINGS = ("canary", "stable")
DIAGNOSTICS_DAYS = 30
MAX_DOCUMENT_BYTES = 256 * 1024
MAX_BUNDLE_BYTES = 1024 * 1024
#: A release's program file is kept in parts of this size (the last one is what remains).
FILE_PART_BYTES = 4 * 1024 * 1024
MAX_FILE_BYTES = 200 * 1024 * 1024          # the collector's own limit (collector.updater.MAX_EXE_BYTES)
_SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

#: The same allow-list the collector enforces (collector.updates.remote_config). There is no key that writes.
READ_LIMITS: dict[str, tuple[float, float]] = {
    "period_ms": (100, 60_000), "flush_interval_s": (1, 3600), "health_interval_s": (5, 3600),
    "map_refresh_s": (5, 3600),
}
SIGNAL_FIELDS = ("address", "machine_id", "machine_name", "role", "polarity", "ideal_cycle_seconds", "params")
SIGNAL_PARAMS = ("polarity", "ideal_cycle_seconds")
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


@dataclass(frozen=True)
class Collector:
    id: UUID
    tenant_id: UUID
    tenant_name: str
    site: str
    version: str
    ring: str
    applied_config_version: int
    latest_config_version: int
    config_error: Optional[str]
    update_status: Optional[str]
    update_version: Optional[str]
    update_detail: Optional[str]
    failed_versions: list[str]
    last_checkin_at: datetime
    updates_paused: bool = False
    key_id: Optional[UUID] = None          # brief 371: the key it checks in with
    opens_every_line: bool = False


@dataclass(frozen=True)
class ConfigVersion:
    version: int
    document: dict[str, Any]
    note: str
    reverted_from: Optional[int]
    created_by: Optional[UUID]
    created_at: datetime


@dataclass(frozen=True)
class Diagnostics:
    id: UUID
    requested_at: datetime
    received_at: Optional[datetime]
    expires_at: datetime


@dataclass(frozen=True)
class Release:
    version: str
    manifest: str
    signature: str
    stage: str
    published_at: datetime
    paused: bool = False
    file_parts: int = 0
    file_ready: bool = False

    @property
    def hosted(self) -> bool:
        """The signed manifest says to download it from us, so it is offered only once we hold the file."""
        try:
            url = str(json.loads(self.manifest)["url"])
        except (ValueError, KeyError, TypeError):
            return False
        return url.endswith(file_path(self.version))


def file_path(version: str) -> str:
    """Where the API serves a release's file; the signed manifest's url ends with this."""
    return f"/collector/releases/{version}/collector.exe"


def _bad(message: str, **details: Any) -> StoreInvalidInput:
    return StoreInvalidInput(message, details=details or None)


# ---- pure rules -----------------------------------------------------------------------------------------------------

def validate_document(doc: Any) -> dict[str, Any]:
    """The config document, normalised. Every key not on the allow-list is refused."""
    if not isinstance(doc, dict):
        raise _bad("the config must be an object")
    unknown = sorted(set(doc) - {"signals", "read", "blocked_windows"})
    if unknown:
        raise _bad(f"unknown config keys: {', '.join(unknown)} (no setting can write to a plant system)")
    signals = doc.get("signals") or {}
    if not isinstance(signals, dict):
        raise _bad("signals must map a connection id to its list")
    for items in signals.values():
        if not isinstance(items, list):
            raise _bad("signals must map a connection id to its list")
        for it in items:
            if not isinstance(it, dict) or set(it) - set(SIGNAL_FIELDS):
                raise _bad(f"a signal may only hold {', '.join(SIGNAL_FIELDS)}")
            params = it.get("params") or {}
            if not isinstance(params, dict) or set(params) - set(SIGNAL_PARAMS):
                raise _bad(f"signal params may only hold {', '.join(SIGNAL_PARAMS)}")
    read = doc.get("read") or {}
    if not isinstance(read, dict) or set(read) - set(READ_LIMITS):
        raise _bad(f"read may only hold {', '.join(READ_LIMITS)}")
    for key, value in read.items():
        lo, hi = READ_LIMITS[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
            raise _bad(f"read.{key} must be a number from {lo} to {hi}")
    windows = doc.get("blocked_windows") or []
    if not isinstance(windows, list) or len(windows) > 20:
        raise _bad("blocked_windows must be a list of at most 20")
    for w in windows:
        if not isinstance(w, dict) or set(w) - {"start", "end", "days"}:
            raise _bad("a blocked window holds start, end and optionally days")
        start, end, days = w.get("start"), w.get("end"), w.get("days")
        if not (isinstance(start, str) and isinstance(end, str) and _HHMM.match(start) and _HHMM.match(end)) \
                or start == end:
            raise _bad("a blocked window needs different start and end times as HH:MM")
        if days is not None and (not isinstance(days, list) or not days
                                 or not all(type(d) is int and 0 <= d <= 6 for d in days)):
            raise _bad("blocked window days must be 0 (Monday) to 6 (Sunday)")
    out = {"signals": signals, "read": read, "blocked_windows": windows}
    if len(json.dumps(out)) > MAX_DOCUMENT_BYTES:
        raise _bad("the config is too large")
    return out


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in version.split(".")) if _SEMVER.match(version) else (-1,)


def choose_release(releases: Iterable[Release], *, ring: str, current: str,
                   failed: Sequence[str] = ()) -> Optional[Release]:
    """The newest release this collector should install: canary sites get canary and general releases, the rest only
    general ones. Halted releases and versions that rolled back here are never offered."""
    ok = [r for r in releases
          if _on(r, ring) and r.version not in failed and version_key(r.version) > version_key(current)]
    return max(ok, key=lambda r: version_key(r.version), default=None)


def _on(release: Release, ring: str) -> bool:
    """Whether a release is switched on for a ring: its stage, not paused, and its file here if we host it."""
    staged = release.stage == "all" or (release.stage == "canary" and ring == "canary")
    return staged and not release.paused and (release.file_ready or not release.hosted)


def offered_to(releases: Iterable[Release], c: Collector) -> Optional[Release]:
    """What this collector is offered now; nothing while its updates are paused."""
    if c.updates_paused:
        return None
    return choose_release(releases, ring=c.ring, current=c.version, failed=c.failed_versions)


def may_download(release: Release, collectors: Iterable[Collector]) -> bool:
    """A plant may fetch a file that is switched on for one of its collectors. The version is not compared: an
    administrator there may be going back to an older one, which the collector itself allows or refuses."""
    return release.file_ready and any(not c.updates_paused and _on(release, c.ring) for c in collectors)


def promotion_blockers(collectors: Iterable[Collector], version: str) -> list[str]:
    """Why a release may not go to every site yet. Empty when at least one canary runs it and none rolled it back."""
    canaries = [c for c in collectors if c.ring == "canary"]
    out = [f"{c.site} rolled it back" for c in canaries if version in c.failed_versions]
    if not any(c.version == version for c in canaries):
        out.append("no canary site is running it yet")
    return out


# ---- sessions -------------------------------------------------------------------------------------------------------

def _mine(s: Session, alias: str) -> tuple[str, dict[str, Any]]:
    """A tenant session only ever sees its own tenant, even for a person who belongs to two."""
    return (f" and {alias}.tenant_id = :_tenant", {"_tenant": s.tenant_id}) if isinstance(s, TenantSession) else ("", {})


def _audit(s: Session, c: Collector, user_id: Optional[UUID], action: str, detail: dict[str, Any]) -> None:
    audit.record(TenantSession(s.conn, c.tenant_id, user_id), action, target_table="fleet_collector",
                 target_id=str(c.id), detail={"site": c.site, **detail})


# ---- collectors -----------------------------------------------------------------------------------------------------

_SELECT = ("select c.*, t.name as tenant_name, coalesce((select max(f.version) from fleet_config f "
           "where f.collector_id = c.id), 0) as latest_config_version, "
           "coalesce(k.line_ids is null and k.revoked_at is null, false) as opens_every_line "
           "from fleet_collector c join tenant t on t.id = c.tenant_id "
           "left join api_key k on k.id = c.key_id where true")


def _collector(r: Any) -> Collector:
    return Collector(r.id, r.tenant_id, r.tenant_name, r.site, r.version, r.ring, r.applied_config_version,
                     r.latest_config_version, r.config_error, r.update_status, r.update_version, r.update_detail,
                     list(r.failed_versions or []), r.last_checkin_at, r.updates_paused,
                     key_id=r.key_id, opens_every_line=bool(r.opens_every_line))


def get_collector(s: Session, collector_id: UUID) -> Collector:
    where, p = _mine(s, "c")
    r = one_or_none(s, f"{_SELECT} and c.id = :id{where}", id=collector_id, **p)
    if r is None:
        raise StoreNotFound(f"collector {collector_id} not found", details={"id": str(collector_id)})
    return _collector(r)


def list_collectors(s: Session, cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[Collector]:
    n = clamp_limit(limit)
    where, p = _mine(s, "c")
    key = decode_cursor(_CURSOR, cursor)
    if key is not None:
        where += " and c.id > :_after"
        p["_after"] = UUID(key[0])
    got = rows(s, f"{_SELECT}{where} order by c.id limit :_lim", **p, _lim=n + 1)
    return Page(items=[_collector(r) for r in got[:n]],
                next_cursor=encode_cursor(_CURSOR, [got[n - 1].id]) if len(got) > n else None)


def find_collector(s: TenantSession, site: str) -> Optional[Collector]:
    r = one_or_none(s, f"{_SELECT} and c.tenant_id = :t and c.site = :s", t=s.tenant_id, s=site)
    return _collector(r) if r else None


def tenant_collectors(s: TenantSession) -> list[Collector]:
    """Every collector of the session's company (bounded)."""
    return [_collector(r) for r in rows(s, f"{_SELECT} and c.tenant_id = :t order by c.id limit 500", t=s.tenant_id)]


def set_updates_paused(s: Session, collector_id: UUID, paused: bool, user_id: Optional[UUID]) -> Collector:
    c = get_collector(s, collector_id)
    execute(s, "update fleet_collector set updates_paused = :p where id = :id", p=paused, id=c.id)
    _audit(s, c, user_id, "collector.updates.paused" if paused else "collector.updates.resumed", {})
    return get_collector(s, c.id)


def all_collectors(s: Session) -> list[Collector]:
    """For the promotion rule: the canary collectors the session can see (bounded)."""
    where, p = _mine(s, "c")
    return [_collector(r) for r in rows(s, f"{_SELECT} and c.ring = 'canary'{where} order by c.id limit 500", **p)]


def check_in(s: TenantSession, *, site: str, version: str, config_version: int = 0,
             config_error: Optional[str] = None, update: Optional[Mapping[str, str]] = None) -> Collector:
    """Record one check-in (creating the collector on its first)."""
    status = (update or {}).get("status") or None
    if status not in (None, "updated", "rolled_back", "failed"):
        raise _bad("unknown update status")
    up_version = ((update or {}).get("version") or "")[:40] or None
    failed = [up_version] if status == "rolled_back" and up_version else []
    r = one_or_none(s, """
        insert into fleet_collector as c (id, tenant_id, site, version, applied_config_version, config_error,
            update_status, update_version, update_detail, failed_versions)
        values (:id, :t, :s, :v, :cv, :ce, :us, :uv, :ud, cast(:f as jsonb))
        on conflict (tenant_id, site) do update set version = excluded.version,
            applied_config_version = excluded.applied_config_version, config_error = excluded.config_error,
            update_status = excluded.update_status, update_version = excluded.update_version,
            update_detail = excluded.update_detail, last_checkin_at = now(),
            failed_versions = case when c.failed_versions @> excluded.failed_versions then c.failed_versions
                                   else c.failed_versions || excluded.failed_versions end
        returning c.id""",
                    id=uuid7(), t=s.tenant_id, s=site, v=version, cv=config_version,
                    ce=(config_error or "")[:300] or None, us=status, uv=up_version,
                    ud=((update or {}).get("detail") or "")[:300] or None, f=json.dumps(failed))
    return get_collector(s, r.id)


def set_ring(s: Session, collector_id: UUID, ring: str, user_id: Optional[UUID]) -> Collector:
    if ring not in RINGS:
        raise _bad("ring must be canary or stable")
    c = get_collector(s, collector_id)
    execute(s, "update fleet_collector set ring = :r where id = :id", r=ring, id=c.id)
    _audit(s, c, user_id, "collector.ring.changed", {"from": c.ring, "to": ring})
    return get_collector(s, c.id)


# ---- config versions ------------------------------------------------------------------------------------------------

def _config(r: Any) -> ConfigVersion:
    return ConfigVersion(r.version, r.document, r.note, r.reverted_from, r.created_by, r.created_at)


def list_configs(s: Session, collector_id: UUID, limit: int = 20) -> list[ConfigVersion]:
    c = get_collector(s, collector_id)
    return [_config(r) for r in rows(s, "select * from fleet_config where collector_id = :c order by version desc "
                                        "limit :n", c=c.id, n=min(limit, 100))]


def get_config(s: Session, collector_id: UUID, version: int) -> ConfigVersion:
    r = one_or_none(s, "select * from fleet_config where collector_id = :c and version = :v",
                    c=get_collector(s, collector_id).id, v=version)
    if r is None:
        raise StoreNotFound(f"config version {version} not found", details={"version": version})
    return _config(r)


def pending_config(s: Session, c: Collector) -> Optional[ConfigVersion]:
    """The newest config when the collector has not applied it yet."""
    if c.latest_config_version <= c.applied_config_version:
        return None
    return get_config(s, c.id, c.latest_config_version)


def _save_maps(s: Session, c: Collector, signals: Mapping[str, list], user_id: Optional[UUID]) -> None:
    ts = TenantSession(s.conn, c.tenant_id, user_id)
    for raw_id, items in signals.items():
        try:
            cid = UUID(str(raw_id))
            mapped = [connections.MapIn(str(i.get("address") or ""), UUID(str(i.get("machine_id"))),
                                        str(i.get("role") or ""),
                                        {**{k: i[k] for k in SIGNAL_PARAMS if i.get(k) is not None},
                                         **(i.get("params") or {})}) for i in items]
        except (ValueError, TypeError) as e:
            raise _bad("each signal needs a connection id, an address, a machine_id and a role") from e
        owner = one_or_none(s, "select tenant_id from connection where id = :c", c=cid)
        if owner is None or owner.tenant_id != c.tenant_id:       # a service session sees every tenant: check here
            raise StoreNotFound(f"connection {cid} not found", details={"id": str(cid)})
        connections.save_map(ts, cid, mapped)


def publish_config(s: Session, collector_id: UUID, document: Any, *, note: str = "", user_id: Optional[UUID] = None,
                   reverted_from: Optional[int] = None) -> ConfigVersion:
    """A new version of the whole document. The collector pulls it on its next check-in."""
    c = get_collector(s, collector_id)
    doc = validate_document(document)
    if len(note) > 300:
        raise _bad("note is at most 300 characters")
    execute(s, "select id from fleet_collector where id = :id for update", id=c.id)    # one writer per collector
    version = one_or_none(s, "select coalesce(max(version), 0) + 1 as v from fleet_config where collector_id = :c",
                          c=c.id).v
    _save_maps(s, c, doc["signals"], user_id)
    r = one_or_none(s, "insert into fleet_config (id, tenant_id, collector_id, version, document, note, "
                       "reverted_from, created_by) values (:id, :t, :c, :v, cast(:d as jsonb), :n, :rf, :u) "
                       "returning *",
                    id=uuid7(), t=c.tenant_id, c=c.id, v=version, d=json.dumps(doc), n=note, rf=reverted_from,
                    u=user_id)
    _audit(s, c, user_id, "collector.config.reverted" if reverted_from else "collector.config.published",
           {"version": version, **({"reverted_from": reverted_from} if reverted_from else {})})
    return _config(r)


def revert_config(s: Session, collector_id: UUID, version: int, *, user_id: Optional[UUID] = None) -> ConfigVersion:
    old = get_config(s, collector_id, version)
    return publish_config(s, collector_id, old.document, note=f"Revert to version {version}", user_id=user_id,
                          reverted_from=version)


# ---- diagnostics ----------------------------------------------------------------------------------------------------

def purge_diagnostics(s: Session, now: datetime) -> int:
    where, p = _mine(s, "fleet_diagnostics")
    return execute(s, f"delete from fleet_diagnostics where expires_at <= :now{where}", now=now, **p)


def request_diagnostics(s: Session, collector_id: UUID, *, now: datetime, user_id: Optional[UUID] = None) -> Diagnostics:
    """Ask for a bundle. A request still waiting is returned instead of queueing a second one."""
    c = get_collector(s, collector_id)
    purge_diagnostics(s, now)
    waiting = pending_diagnostics(s, c)
    if waiting:
        return next(d for d in list_diagnostics(s, c.id, now=now) if d.id == waiting)
    r = one_or_none(s, "insert into fleet_diagnostics (id, tenant_id, collector_id, requested_by, requested_at, "
                       "expires_at) values (:id, :t, :c, :u, :now, :exp) returning *",
                    id=uuid7(), t=c.tenant_id, c=c.id, u=user_id, now=now,
                    exp=now + timedelta(days=DIAGNOSTICS_DAYS))
    _audit(s, c, user_id, "collector.diagnostics.requested", {"request_id": str(r.id)})
    return Diagnostics(r.id, r.requested_at, r.received_at, r.expires_at)


def pending_diagnostics(s: Session, c: Collector) -> Optional[UUID]:
    r = one_or_none(s, "select id from fleet_diagnostics where collector_id = :c and received_at is null "
                       "order by requested_at limit 1", c=c.id)
    return r.id if r else None


def save_diagnostics(s: Session, request_id: UUID, bundle: Mapping[str, Any], *, now: datetime) -> None:
    doc = json.dumps(bundle, default=str)
    if len(doc) > MAX_BUNDLE_BYTES:
        raise _bad("the diagnostics bundle is larger than 1 MB")
    where, p = _mine(s, "fleet_diagnostics")
    n = execute(s, "update fleet_diagnostics set bundle = cast(:b as jsonb), received_at = :now, expires_at = :exp "
                   f"where id = :id and received_at is null{where}",
                b=doc, now=now, exp=now + timedelta(days=DIAGNOSTICS_DAYS), id=request_id, **p)
    if not n:
        raise StoreNotFound(f"diagnostics request {request_id} not found or already answered",
                            details={"id": str(request_id)})


def list_diagnostics(s: Session, collector_id: UUID, *, now: datetime) -> list[Diagnostics]:
    c = get_collector(s, collector_id)
    return [Diagnostics(r.id, r.requested_at, r.received_at, r.expires_at) for r in rows(
        s, "select id, requested_at, received_at, expires_at from fleet_diagnostics where collector_id = :c "
           "and expires_at > :now order by requested_at desc limit 20", c=c.id, now=now)]


def get_bundle(s: Session, collector_id: UUID, diagnostics_id: UUID, *, now: datetime) -> dict[str, Any]:
    c = get_collector(s, collector_id)
    r = one_or_none(s, "select bundle from fleet_diagnostics where id = :id and collector_id = :c "
                       "and expires_at > :now and received_at is not null", id=diagnostics_id, c=c.id, now=now)
    if r is None:
        raise StoreNotFound("diagnostics bundle not found", details={"id": str(diagnostics_id)})
    return r.bundle


# ---- releases -------------------------------------------------------------------------------------------------------

def list_releases(s: Session) -> list[Release]:
    got = rows(s, "select version, manifest, signature, stage, published_at, paused, file_parts, "
                  "file_ready_at is not null as file_ready from collector_release order by published_at desc limit 100")
    return [Release(r.version, r.manifest, r.signature, r.stage, r.published_at, r.paused, r.file_parts, r.file_ready)
            for r in got]


def get_release(s: Session, version: str) -> Release:
    found = next((r for r in list_releases(s) if r.version == version), None)
    if found is None:
        raise StoreNotFound(f"release {version} not found", details={"version": version})
    return found


def publish_release(s: Session, manifest: str, signature: str) -> Release:
    """Store a signed manifest, to canary sites only. The signature is checked by each collector, which holds the key."""
    try:
        m = json.loads(manifest)
        version, url, sha, size = str(m["version"]), str(m["url"]), str(m["sha256"]), int(m["size"])
    except (ValueError, KeyError, TypeError) as e:
        raise _bad("the manifest needs version, url, sha256 and size") from e
    if not (_SEMVER.match(version) and url.startswith("https://") and _SHA256.match(sha.lower()) and size > 0):
        raise _bad("the manifest needs a x.y.z version, an https url, a sha256 and a size")
    if one_or_none(s, "select 1 from collector_release where version = :v", v=version):
        raise StoreInvalidTransition(f"release {version} is already published; publish a new version",
                                     details={"version": version})
    execute(s, "insert into collector_release (version, manifest, signature) values (:v, :m, :s)",
            v=version, m=manifest, s=signature)
    return get_release(s, version)


def set_paused(s: Session, version: str, paused: bool) -> Release:
    """Stop offering a release until resumed. Sites already on it stay on it."""
    get_release(s, version)
    execute(s, "update collector_release set paused = :p where version = :v", p=paused, v=version)
    return get_release(s, version)


def set_file_progress(s: Session, version: str, *, parts: int, ready: bool) -> None:
    """How many parts of the file are stored; ``ready`` once they hash to the signed sha256. Never un-readied."""
    execute(s, "update collector_release set file_parts = :n, file_ready_at = case when :r then now() end "
               "where version = :v and file_ready_at is null", n=parts, r=ready, v=version)


def set_stage(s: Session, version: str, stage: str) -> Release:
    """canary -> all (only when the canary rule allows) or -> halted. A halted release stays halted."""
    r = get_release(s, version)
    if stage not in ("all", "halted"):
        raise _bad("stage must be all or halted")
    if r.stage == "halted" and stage != "halted":
        raise StoreInvalidTransition("a halted release stays halted; publish a new version",
                                     details={"version": version})
    if stage == "all":
        blockers = promotion_blockers(all_collectors(s), version)
        if blockers:
            raise StoreInvalidTransition(f"not ready for every site: {'; '.join(blockers)}",
                                         details={"version": version, "blockers": blockers})
    execute(s, "update collector_release set stage = :st where version = :v", st=stage, v=version)
    return get_release(s, version)


__all__ = ["Collector", "ConfigVersion", "DIAGNOSTICS_DAYS", "Diagnostics", "FILE_PART_BYTES",
           "MAX_FILE_BYTES", "RINGS", "Release", "all_collectors", "file_path", "find_collector", "may_download",
           "offered_to", "set_file_progress", "set_paused", "set_updates_paused", "tenant_collectors",
           "check_in", "choose_release", "get_bundle", "get_collector", "get_config", "get_release",
           "list_collectors", "list_configs", "list_diagnostics", "list_releases", "pending_config",
           "pending_diagnostics", "promotion_blockers", "publish_config", "publish_release", "purge_diagnostics",
           "request_diagnostics", "revert_config", "save_diagnostics", "set_ring", "set_stage", "validate_document",
           "version_key"]
