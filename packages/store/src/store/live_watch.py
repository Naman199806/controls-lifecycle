"""The live watch list (brief 91 owns it; brief 92 adds tags through this module only).

A watch tag asks the machine's collector to subscribe one more PLC tag, read-only, on top of its
configured map: ``add`` puts tags on the list (for a fault trace, the HMI view or by hand, optionally
for a limited time), collectors fetch ``GET /collector/watchlist?machine_id=`` and subscribe them, the
values arrive through the existing ``POST /collector/samples`` and ``latest_values`` reads them back
(``process_parameter`` keeps the newest value per tag name).

Re-adding a tag that is already watched keeps its reason and extends its life: no expiry wins over an
expiry, otherwise the later expiry wins. An expired row is replaced. Every query runs under the
caller's tenant (RLS). Nothing here writes to a PLC: the collector only reads.
"""
from __future__ import annotations

import builtins
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput
from .session import TenantSession
from .walkdowns import uuid7

REASONS = ("fault_trace", "hmi", "manual")
MAX_TAG = 200
MAX_TAGS_PER_CALL = 200
MAX_TAGS_PER_MACHINE = 500
MAX_TTL_MINUTES = 60 * 24 * 30          # 30 days

_COLS = "id, machine_id, tag, reason, requested_by, expires_at, created_at"


@dataclass(frozen=True)
class WatchTag:
    id: UUID
    machine_id: UUID
    tag: str
    reason: str
    requested_by: Optional[UUID]
    expires_at: Optional[datetime]
    created_at: datetime


@dataclass(frozen=True)
class LatestValue:
    tag: str
    value: Optional[float]
    ts: Optional[datetime]
    unit: Optional[str]


def _bad(field_name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name})


def _map(r) -> WatchTag:
    return WatchTag(id=r.id, machine_id=r.machine_id, tag=r.tag, reason=r.reason, requested_by=r.requested_by,
                    expires_at=r.expires_at, created_at=r.created_at)


def _clean_tags(tags: Iterable[str]) -> builtins.list[str]:
    if isinstance(tags, str):
        tags = [tags]
    out: dict[str, None] = {}
    for t in tags:
        t = str(t).strip() if t is not None else ""
        if not t or len(t) > MAX_TAG:
            raise _bad("tags", f"tags must be 1 to {MAX_TAG} characters")
        out[t] = None
    if not out:
        raise _bad("tags", "give at least one tag")
    if len(out) > MAX_TAGS_PER_CALL:
        raise _bad("tags", f"at most {MAX_TAGS_PER_CALL} tags per call")
    return builtins.list(out)


def add(s: TenantSession, machine_id: UUID, tags: Iterable[str], reason: str,
        ttl_minutes: Optional[int] = None) -> builtins.list[WatchTag]:
    """Watch `tags` on the machine. Returns the rows for those tags (new or extended), by tag."""
    if reason not in REASONS:
        raise _bad("reason", f"reason must be one of {builtins.list(REASONS)}")
    if ttl_minutes is not None and (isinstance(ttl_minutes, bool) or not isinstance(ttl_minutes, int)
                                    or not 1 <= ttl_minutes <= MAX_TTL_MINUTES):
        raise _bad("ttl_minutes", f"ttl_minutes must be 1 to {MAX_TTL_MINUTES}")
    clean = _clean_tags(tags)
    require_visible(s, "machine", machine_id)
    execute(s, "delete from live_watch_tag where machine_id = :m and expires_at is not null and expires_at <= now()",
            m=machine_id)
    have = {r.tag for r in rows(s, "select tag from live_watch_tag where machine_id = :m", m=machine_id)}
    if len(have | set(clean)) > MAX_TAGS_PER_MACHINE:
        raise _bad("tags", f"a machine can watch at most {MAX_TAGS_PER_MACHINE} tags")
    for t in clean:
        execute(s, """
insert into live_watch_tag (id, tenant_id, machine_id, tag, reason, requested_by, expires_at)
values (:id, :t, :m, :tag, :reason, :u,
        case when cast(:ttl as integer) is null then null else now() + make_interval(mins => cast(:ttl as integer)) end)
on conflict (tenant_id, machine_id, tag) do update set
  expires_at = case when live_watch_tag.expires_at is null or excluded.expires_at is null then null
                    else greatest(live_watch_tag.expires_at, excluded.expires_at) end
""", id=uuid7(), t=s.tenant_id, m=machine_id, tag=t, reason=reason, u=s.user_id, ttl=ttl_minutes)
    got = rows(s, f"select {_COLS} from live_watch_tag where machine_id = :m and tag = any(:tags) order by tag",
               m=machine_id, tags=clean)
    return [_map(r) for r in got]


def list(s: TenantSession, machine_id: UUID) -> builtins.list[WatchTag]:  # noqa: A001
    """Tags the machine's collector should watch now (expired rows left out), by tag. Bounded."""
    got = rows(s, f"select {_COLS} from live_watch_tag where machine_id = :m "
                  "and (expires_at is null or expires_at > now()) order by tag limit :n",
               m=machine_id, n=MAX_TAGS_PER_MACHINE)
    return [_map(r) for r in got]


def remove(s: TenantSession, machine_id: UUID, tag: str) -> bool:
    return execute(s, "delete from live_watch_tag where machine_id = :m and tag = :tag",
                   m=machine_id, tag=str(tag).strip()) > 0


def latest_values(s: TenantSession, machine_id: UUID, tags: Iterable[str]) -> dict[str, LatestValue]:
    """Newest value per tag, as the collector uploaded it (process_parameter keeps the newest sample).
    Tags never seen are left out."""
    clean = _clean_tags(tags)
    got = rows(s, "select name, last_value, last_ts, unit from process_parameter "
                  "where machine_id = :m and name = any(:tags)", m=machine_id, tags=clean)
    return {r.name: LatestValue(tag=r.name, value=r.last_value, ts=r.last_ts, unit=r.unit) for r in got}


def get(s: TenantSession, machine_id: UUID, tag: str) -> Optional[WatchTag]:
    r = one_or_none(s, f"select {_COLS} from live_watch_tag where machine_id = :m and tag = :tag",
                    m=machine_id, tag=tag)
    return None if r is None else _map(r)


__all__ = ["LatestValue", "MAX_TAGS_PER_CALL", "MAX_TAGS_PER_MACHINE", "MAX_TTL_MINUTES", "REASONS", "WatchTag",
           "add", "get", "latest_values", "list", "remove"]
