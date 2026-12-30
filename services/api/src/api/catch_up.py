"""A collector that was offline sends what it kept (brief 363): the decisions, apart from the routes.

* While a connection is behind, its values are stored as they come and worked into the numbers once for each hour of
  the plant (and at the end), not once for each batch of a few minutes. The numbers only ever come from the stored
  values, so what is shown at the end is what the same values give without an outage.
* The time left comes from the rate measured so far. No measured rate, no time.
* Backlog uploads take turns: one at a time for each company, in the order they ask, so live values and other
  companies are never stuck behind one plant's week.

Nothing here writes to anything in the plant.
"""
from __future__ import annotations

import asyncio
import contextlib
import weakref
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, AsyncIterator, Optional

LATE = timedelta(minutes=5)              # the collector's own line between "live" and "from before"
BESIDE = timedelta(seconds=60)           # values this long before the link came back are part of what waited
RECENT = timedelta(hours=2, minutes=15)  # a collector sends what it read in its last hours beside the backlog
AHEAD = timedelta(minutes=30)            # ... and that is this far past where the backlog has got
QUIET = timedelta(minutes=2)             # no upload for this long: work out what is stored without waiting for more
STALLED = timedelta(minutes=10)          # no upload for this long: the measured rate says nothing any more
RATE_BATCHES = 3
RATE_SECONDS = 20.0
WAITING_HEARTBEAT = 5_000                # values waiting on a heartbeat that make it a catch-up


def _parse(value: Any) -> Optional[datetime]:
    try:
        got = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return got if got.tzinfo else None


def oldest_waiting(edge: Any, now: datetime, more_than: int) -> Optional[datetime]:
    """The time of the oldest value the collector still holds, when that is old and more than `more_than` values wait."""
    if edge is None or edge.buffer_depth is None or edge.buffer_depth <= more_than:
        return None
    oldest = _parse(edge.oldest_buffered_ts)
    return oldest if oldest is not None and now - oldest > LATE else None


def oldest_held(edge: Any) -> Optional[datetime]:
    """The time of the oldest value the collector still holds; None when it holds none or does not say."""
    if edge is None or not edge.buffer_depth:
        return None
    return _parse(edge.oldest_buffered_ts)


def all_sent(edge: Any, in_this_upload: int) -> bool:
    return edge is not None and edge.buffer_depth is not None and edge.buffer_depth <= in_this_upload


def from_before(row: Any, first_ts: datetime) -> bool:
    return first_ts < row.reconnected_at - BESIDE


def ahead(row: Any, first_ts: datetime) -> bool:
    """Newer values sent beside the backlog: an older collector's live lane holds up to two hours when the link comes
    back. Taken for backlog, they would stretch one rebuild over the whole outage."""
    return first_ts >= row.reconnected_at - RECENT and first_ts > (row.last_pos or row.from_ts) + AHEAD


def noted(row: Any, first_ts: datetime, last_ts: datetime, now: datetime) -> Any:
    """The row after one more backlog batch was stored."""
    return replace(row, batches=row.batches + 1, last_at=now,
                   first_pos=row.first_pos or last_ts, first_at=row.first_at or now,
                   last_pos=max(row.last_pos or last_ts, last_ts),
                   pending_from=min(row.pending_from or first_ts, first_ts),
                   pending_to=max(row.pending_to or last_ts, last_ts))


def reached(row: Any, last_ts: datetime) -> bool:
    """The backlog has got to where the link came back."""
    return last_ts >= row.reconnected_at - LATE


def _hour(ts: datetime) -> datetime:
    return ts.replace(minute=0, second=0, microsecond=0)


def hour_completed(row: Any) -> bool:
    return row.pending_to is not None and _hour(row.pending_to) > _hour(row.pending_from)


def seconds_left(row: Any, now: datetime) -> Optional[int]:
    """From the rate measured between the first backlog batch and the newest one; None while there is none."""
    if row.batches < RATE_BATCHES or row.first_at is None or now - row.last_at > STALLED:
        return None
    wall = (row.last_at - row.first_at).total_seconds()
    covered = (row.last_pos - row.first_pos).total_seconds()
    if wall < RATE_SECONDS or covered <= 0:
        return None
    end = min(row.ahead_from or row.reconnected_at, row.reconnected_at)      # where the backlog ends
    return round(max((end - row.last_pos).total_seconds(), 0.0) * wall / covered)


@dataclass(frozen=True)
class LineCatchUp:
    catching_up: bool
    upto: Optional[datetime] = None
    seconds_left: Optional[int] = None


def line_summary(rows: list[Any], now: datetime) -> LineCatchUp:
    """One line's answer over its connections: the numbers are only as far as the one furthest behind."""
    if not rows:
        return LineCatchUp(False)
    left = [seconds_left(r, now) for r in rows]
    return LineCatchUp(True, upto=min(r.upto or r.from_ts for r in rows),
                       seconds_left=None if any(x is None for x in left) else max(left))


# ---- turns --------------------------------------------------------------------------------------

BACKLOG_SLOTS = 1                        # backlog uploads worked on at once by one API process


class _Turns:
    def __init__(self) -> None:
        self.all = asyncio.Semaphore(BACKLOG_SLOTS)        # waiters are served in the order they came
        self.company: dict[str, asyncio.Lock] = {}


_turns: "weakref.WeakKeyDictionary[Any, _Turns]" = weakref.WeakKeyDictionary()


@contextlib.asynccontextmanager
async def backlog_turn(tenant: str) -> AsyncIterator[None]:
    """Wait for this company's turn. A company holds at most one place in the common queue, so several that came back
    together take strict turns however many connections each has. Live uploads do not come through here."""
    loop = asyncio.get_running_loop()
    turns = _turns.get(loop)
    if turns is None:
        turns = _turns[loop] = _Turns()
    async with turns.company.setdefault(tenant, asyncio.Lock()):
        async with turns.all:
            yield


__all__ = ["BACKLOG_SLOTS", "LineCatchUp", "WAITING_HEARTBEAT", "ahead", "all_sent", "backlog_turn", "from_before",
           "hour_completed", "line_summary", "noted", "oldest_held",
           "oldest_waiting", "reached", "seconds_left"]
