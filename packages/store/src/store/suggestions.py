"""The suggestions inbox (brief 154): cards a run proposed from existing rules, waiting in the Review queue.

* ``for_sync`` / ``apply_sync``: what a run needs to dedupe (the line's open cards and recent rejects) and the one
  transaction that writes its plan (create, refresh, expire). At most one OPEN card per finding per line: the partial
  unique index ``suggestion_open_uniq`` makes a racing second insert a no-op.
* ``list_page`` / ``get`` / ``counts``: the inbox, newest first, with the line's name to group by.
* ``accept`` / ``reject``: a person's decision, only from ``open`` (row lock + status check). Accepting records who
  and when; the action itself happens on the page the card opens. Reject needs a reason.

Tenant isolation is Postgres RLS (migration 0070). Read-only toward plant systems.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Optional, Sequence
from uuid import UUID

from ._sql import execute, one_or_none, require_visible, rows
from .errors import StoreInvalidInput, StoreInvalidTransition, StoreNotFound
from .pagination import Page, clamp_limit, decode_cursor, encode_cursor
from .session import TenantSession
from .walkdowns import uuid7

KINDS = ("repeat_stop", "pm_change", "spare_at_risk", "week_change")
STATUSES = ("open", "accepted", "rejected", "expired")
MAX_REASON = 500
RECENT_DECIDED_DAYS = 60          # rejects older than this cannot keep a finding quiet; not read by for_sync
MAX_SYNC_ROWS = 2_000


@dataclass(frozen=True)
class SuggestionIn:
    kind: str
    dedupe_key: str
    title: str
    why: str
    rule: str
    action: dict[str, str]
    citations: list[dict[str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class Suggestion:
    id: UUID
    line_id: UUID
    line_name: Optional[str]
    kind: str
    dedupe_key: str
    title: str
    why: str
    citations: list[dict[str, Any]]
    action: dict[str, Any]
    rule: str
    status: str
    reject_reason: Optional[str]
    expired_reason: Optional[str]
    decided_by: Optional[UUID]
    decided_at: Optional[datetime]
    expires_at: datetime
    last_seen_at: datetime
    created_at: datetime


@dataclass(frozen=True)
class SyncRow:
    """An existing card as a run sees it (``rules.suggestions.Existing``)."""
    id: UUID
    kind: str
    dedupe_key: str
    status: str
    expires_at: datetime
    decided_at: Optional[datetime]


@dataclass(frozen=True)
class SyncResult:
    created: int = 0
    refreshed: int = 0
    expired: int = 0


_COLS = ("s.id, s.line_id, l.name as line_name, s.kind, s.dedupe_key, s.title, s.why, s.citations, s.action, s.rule, "
         "s.status, s.reject_reason, s.expired_reason, s.decided_by, s.decided_at, s.expires_at, s.last_seen_at, "
         "s.created_at")
_FROM = "from suggestion s left join line l on l.id = s.line_id"


def _json(v: Any, default: Any) -> Any:
    if isinstance(v, (list, dict)):
        return v
    return json.loads(v) if v else default


def _map(r: Any) -> Suggestion:
    return Suggestion(id=r.id, line_id=r.line_id, line_name=r.line_name, kind=r.kind, dedupe_key=r.dedupe_key,
                      title=r.title, why=r.why, citations=_json(r.citations, []), action=_json(r.action, {}),
                      rule=r.rule, status=r.status, reject_reason=r.reject_reason, expired_reason=r.expired_reason,
                      decided_by=r.decided_by, decided_at=r.decided_at, expires_at=r.expires_at,
                      last_seen_at=r.last_seen_at, created_at=r.created_at)


def _check(item: SuggestionIn) -> None:
    if item.kind not in KINDS:
        raise StoreInvalidInput(f"unknown suggestion kind {item.kind!r}", details={"field": "kind"})
    if not (item.action or {}).get("href") or not (item.action or {}).get("label"):
        raise StoreInvalidInput("a suggestion needs an action with a label and a page", details={"field": "action"})


def get(s: TenantSession, suggestion_id: UUID) -> Suggestion:
    r = one_or_none(s, f"select {_COLS} {_FROM} where s.id = :id", id=suggestion_id)
    if r is None:
        raise StoreNotFound(f"suggestion {suggestion_id} not found",
                            details={"table": "suggestion", "id": str(suggestion_id)})
    return _map(r)


def list_page(s: TenantSession, *, status: Optional[str] = "open", line_id: Optional[UUID] = None,
              kind: Optional[str] = None, cursor: Optional[str] = None, limit: Optional[int] = None) -> Page[Suggestion]:
    """Newest first (UUIDv7 ids sort by creation). Keyset on id, descending."""
    if status is not None and status not in STATUSES:
        raise StoreInvalidInput(f"status must be one of {list(STATUSES)}", details={"field": "status"})
    if kind is not None and kind not in KINDS:
        raise StoreInvalidInput(f"kind must be one of {list(KINDS)}", details={"field": "kind"})
    n = clamp_limit(limit)
    where, params = [], {"_lim": n + 1}
    if status is not None:
        where.append("s.status = :st")
        params["st"] = status
    if line_id is not None:
        require_visible(s, "line", line_id)
        where.append("s.line_id = :l")
        params["l"] = line_id
    if kind is not None:
        where.append("s.kind = :k")
        params["k"] = kind
    key = decode_cursor("suggestion", cursor)
    if key is not None:
        where.append("s.id < :_before")
        params["_before"] = UUID(key[0])
    sql = f"select {_COLS} {_FROM}" + (" where " + " and ".join(where) if where else "") + " order by s.id desc limit :_lim"
    got = rows(s, sql, **params)
    items = [_map(r) for r in got[:n]]
    nxt = encode_cursor("suggestion", [got[n - 1].id]) if len(got) > n else None
    return Page(items=items, next_cursor=nxt)


def counts(s: TenantSession) -> dict[str, int]:
    """Open cards per kind (for the Review queue's filter chip)."""
    got = {k: 0 for k in KINDS}
    for r in rows(s, "select kind, count(*) as n from suggestion where status = 'open' group by kind"):
        got[r.kind] = int(r.n)
    return got


def for_sync(s: TenantSession, line_id: UUID, *, now: datetime,
             quiet_days: int = RECENT_DECIDED_DAYS) -> list[SyncRow]:
    """The line's open cards, and the cards decided in the last ``quiet_days`` (a reject keeps a finding quiet)."""
    require_visible(s, "line", line_id)
    got = rows(s, "select id, kind, dedupe_key, status, expires_at, decided_at from suggestion where line_id = :l and "
                  "(status = 'open' or (decided_at is not null and decided_at >= :since)) order by id limit :n",
               l=line_id, since=now - timedelta(days=quiet_days), n=MAX_SYNC_ROWS)
    return [SyncRow(r.id, r.kind, r.dedupe_key, r.status, r.expires_at, r.decided_at) for r in got]


def apply_sync(s: TenantSession, line_id: UUID, *, create: Sequence[SuggestionIn],
               refresh: Sequence[tuple[UUID, SuggestionIn]], expire: Sequence[tuple[UUID, str]],
               expires_at: datetime, now: datetime) -> SyncResult:
    """Write one run's plan for one line (the caller's transaction). Only open cards are refreshed or expired."""
    require_visible(s, "line", line_id)
    made = fresh = gone = 0
    for item in create:
        _check(item)
        r = one_or_none(
            s, "insert into suggestion (id, tenant_id, line_id, kind, dedupe_key, title, why, citations, action, rule, "
               "expires_at, last_seen_at, created_at, updated_at) values (:id, :t, :l, :k, :dk, :ti, :w, "
               "cast(:c as jsonb), cast(:a as jsonb), :r, :ex, :now, :now, :now) "
               "on conflict (tenant_id, line_id, dedupe_key) where status = 'open' do nothing returning id",
            id=uuid7(), t=s.tenant_id, l=line_id, k=item.kind, dk=item.dedupe_key, ti=item.title, w=item.why,
            c=json.dumps(list(item.citations)), a=json.dumps(dict(item.action)), r=item.rule, ex=expires_at, now=now)
        made += r is not None
    for sid, item in refresh:
        _check(item)
        fresh += execute(
            s, "update suggestion set title = :ti, why = :w, citations = cast(:c as jsonb), action = cast(:a as jsonb), "
               "rule = :r, expires_at = :ex, last_seen_at = :now, updated_at = :now "
               "where id = :id and line_id = :l and status = 'open'",
            id=sid, l=line_id, ti=item.title, w=item.why, c=json.dumps(list(item.citations)),
            a=json.dumps(dict(item.action)), r=item.rule, ex=expires_at, now=now)
    for sid, reason in expire:
        gone += execute(s, "update suggestion set status = 'expired', expired_reason = :why, updated_at = :now "
                           "where id = :id and line_id = :l and status = 'open'",
                        id=sid, l=line_id, why=str(reason)[:200], now=now)
    return SyncResult(created=made, refreshed=fresh, expired=gone)


def _decide(s: TenantSession, suggestion_id: UUID, to: str, reason: Optional[str]) -> Suggestion:
    cur = one_or_none(s, "select status from suggestion where id = :id for update", id=suggestion_id)
    if cur is None:
        raise StoreNotFound(f"suggestion {suggestion_id} not found",
                            details={"table": "suggestion", "id": str(suggestion_id)})
    if cur.status != "open":
        raise StoreInvalidTransition(f"suggestion is {cur.status}, not open",
                                     details={"id": str(suggestion_id), "from": cur.status, "to": to})
    execute(s, "update suggestion set status = :to, reject_reason = :why, decided_by = :u, decided_at = now(), "
               "updated_at = now() where id = :id", id=suggestion_id, to=to, why=reason, u=s.user_id)
    return get(s, suggestion_id)


def accept(s: TenantSession, suggestion_id: UUID) -> Suggestion:
    return _decide(s, suggestion_id, "accepted", None)


def reject(s: TenantSession, suggestion_id: UUID, *, reason: str) -> Suggestion:
    why = " ".join(str(reason or "").split())
    if not why:
        raise StoreInvalidInput("say why the suggestion is rejected", details={"field": "reason"})
    if len(why) > MAX_REASON:
        raise StoreInvalidInput(f"keep the reason under {MAX_REASON} characters", details={"field": "reason"})
    return _decide(s, suggestion_id, "rejected", why)


__all__ = ["KINDS", "STATUSES", "Suggestion", "SuggestionIn", "SyncResult", "SyncRow", "accept", "apply_sync",
           "counts", "for_sync", "get", "list_page", "reject"]
