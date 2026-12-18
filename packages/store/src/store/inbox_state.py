"""Done and Snooze for the one inbox (brief 258). Table (0245): inbox_item_state.

The inbox lists items from other tables (alerts, deliveries, review queue, what changed). A person's choice about an
item (done, or snoozed until a time) is kept here, per person, so it follows them from phone to desk. Own rows only:
every query filters on the caller's user id. Done is kept for 30 days, a snooze until it ends; both are pruned on
write. Nothing here decides anything about parts. Read-only toward PLCs, MES and CMMS.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional, Sequence

from ._sql import execute, rows
from .errors import StoreInvalidInput
from .session import TenantSession
from .walkdowns import uuid7

UTC = timezone.utc
STATES = ("done", "snoozed", "open")      # "open" puts an item back in the inbox
DONE_DAYS = 30
MAX_SNOOZE_DAYS = 30
MAX_BATCH = 100
MAX_ROWS = 2000
MAX_ID = 200
MAX_SNAPSHOT = 2000


@dataclass(frozen=True)
class EntryIn:
    item_id: str
    state: str
    until: Optional[datetime] = None
    snapshot: Optional[Mapping[str, Any]] = None


@dataclass(frozen=True)
class Entry:
    item_id: str
    state: str
    until: Optional[datetime]
    at: datetime
    snapshot: Optional[dict[str, Any]]


def _bad(field_name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field_name})


def check_entry(e: EntryIn, now: datetime) -> EntryIn:
    if not e.item_id or len(e.item_id) > MAX_ID:
        raise _bad("item_id", f"An item id is 1 to {MAX_ID} characters")
    if e.state not in STATES:
        raise _bad("state", "State is done, snoozed or open")
    until = e.until
    if e.state == "snoozed":
        if until is None:
            raise _bad("until", "Say when the snooze ends")
        if until.tzinfo is None:
            until = until.replace(tzinfo=UTC)
        if until <= now:
            raise _bad("until", "A snooze must end in the future")
        if until > now + timedelta(days=MAX_SNOOZE_DAYS):
            raise _bad("until", f"A snooze lasts at most {MAX_SNOOZE_DAYS} days")
    else:
        until = None
    snap = e.snapshot
    if snap is not None and len(json.dumps(snap)) > MAX_SNAPSHOT:
        raise _bad("snapshot", "The item copy is too long")
    return EntryIn(e.item_id, e.state, until, snap)


def _map(r: Any) -> Entry:
    return Entry(r.item_id, r.state, r.until, r.updated_at, dict(r.snapshot) if r.snapshot else None)


def _prune(s: TenantSession, now: datetime) -> None:
    execute(s, "delete from inbox_item_state where tenant_id = :t and user_id = :u and "
               "((state = 'done' and updated_at < :done_cut) or (state = 'snoozed' and until < :now))",
            t=s.tenant_id, u=s.user_id, done_cut=now - timedelta(days=DONE_DAYS), now=now)


def list_state(s: TenantSession, now: Optional[datetime] = None) -> list[Entry]:
    """My done items (last 30 days) and my snoozes that have not ended."""
    now = now or datetime.now(UTC)
    got = rows(s, "select item_id, state, until, snapshot, updated_at from inbox_item_state "
                  "where tenant_id = :t and user_id = :u and "
                  "((state = 'done' and updated_at >= :cut) or (state = 'snoozed' and until >= :now)) "
                  "order by updated_at desc limit :n",
               t=s.tenant_id, u=s.user_id, cut=now - timedelta(days=DONE_DAYS), now=now, n=MAX_ROWS)
    return [_map(r) for r in got]


def put_state(s: TenantSession, entries: Sequence[EntryIn], now: Optional[datetime] = None) -> list[Entry]:
    """Set done / snoozed / open for these items (one batch, all or nothing). Returns my state afterwards."""
    now = now or datetime.now(UTC)
    if not entries or len(entries) > MAX_BATCH:
        raise _bad("entries", f"Send 1 to {MAX_BATCH} items at a time")
    clean = [check_entry(e, now) for e in entries]
    _prune(s, now)
    for e in clean:
        if e.state == "open":
            execute(s, "delete from inbox_item_state where tenant_id = :t and user_id = :u and item_id = :i",
                    t=s.tenant_id, u=s.user_id, i=e.item_id)
            continue
        execute(s, "insert into inbox_item_state (id, tenant_id, user_id, item_id, state, until, snapshot) "
                   "values (:id, :t, :u, :i, :st, :until, cast(:snap as jsonb)) "
                   "on conflict (tenant_id, user_id, item_id) do update set state = excluded.state, "
                   "until = excluded.until, snapshot = coalesce(excluded.snapshot, inbox_item_state.snapshot), "
                   "updated_at = now()",
                t=s.tenant_id, u=s.user_id, id=uuid7(), i=e.item_id, st=e.state, until=e.until,
                snap=json.dumps(e.snapshot) if e.snapshot is not None else None)
    kept = list_state(s, now)
    if len(kept) >= MAX_ROWS:
        raise _bad("entries", "Too many saved items; mark fewer done")
    return kept


__all__ = ["DONE_DAYS", "Entry", "EntryIn", "MAX_BATCH", "MAX_SNOOZE_DAYS", "STATES", "check_entry", "list_state",
           "put_state"]
