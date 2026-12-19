"""OPC UA Alarms & Conditions subscription -> alarm events. Read-only.

The server pushes a condition event whenever an alarm's state changes. Fields come by browse name (ConditionName,
SourceName, Message, Severity, Time, EventId, ActiveState, AckedState). We keep the last state per condition and
emit an event only on a change: active -> raised, inactive -> cleared, acknowledged -> acked. Nothing is acknowledged,
confirmed, enabled or disabled from here: the feed only subscribes. `start` first checks that the feed says it cannot
write (the same rule as collector.opcua.alarms) and refuses otherwise.
"""
from __future__ import annotations

import logging
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Optional, Protocol

from collector.errors import CollectorConfigError
from collector.sources.alarms.model import MAX_KEY, MAX_TEXT, AlarmEvent

log = logging.getLogger("collector.sources.alarms.opcua_ac")
MAX_PENDING = 10_000


class EventFeed(Protocol):
    """What a read-only OPC UA session offers: subscribe to condition events, and say whether it could write."""
    async def subscribe_events(self, interval_ms: int, callback: Callable[[Mapping[str, Any]], None]) -> None: ...
    async def can_write(self) -> bool: ...


def _flag(v: Any) -> Optional[bool]:
    """ActiveState / AckedState arrive as a bool, a LocalizedText ('Active'/'Inactive', 'Acknowledged'), or a number."""
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if v is None:
        return None
    t = str(getattr(v, "Text", v)).strip().casefold()
    if t in ("true", "active", "acknowledged", "acked", "1"):
        return True
    if t in ("false", "inactive", "unacknowledged", "not acknowledged", "0"):
        return False
    return None


def _ts(v: Any) -> datetime:
    if isinstance(v, datetime):
        return v.astimezone(timezone.utc) if v.tzinfo else v.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


class OpcuaAlarmSource:
    """Read-only. Public surface: start, stop, handle_condition, drain, check (tests/alarms/test_no_writes.py)."""
    kind = "opcua_ac"

    def __init__(self, area: str = "") -> None:
        self.area = area
        self._state: dict[str, tuple[Optional[bool], Optional[bool]]] = {}
        self._pending: deque[AlarmEvent] = deque(maxlen=MAX_PENDING)
        self.ignored = 0
        self._feed: Optional[EventFeed] = None

    async def start(self, feed: EventFeed, interval_ms: int = 1000) -> None:
        if await feed.can_write():
            raise CollectorConfigError("the OPC UA session could write; alarm reading needs a read-only login")
        self._feed = feed
        await feed.subscribe_events(interval_ms, self.handle_condition)

    async def check(self) -> None:
        if self._feed is None:
            raise CollectorConfigError("the alarm subscription is not started")

    async def stop(self) -> None:
        self._feed = None

    def handle_condition(self, fields: Mapping[str, Any]) -> None:
        name = str(fields.get("ConditionName") or fields.get("SourceName") or "").strip()
        message = str(getattr(fields.get("Message"), "Text", fields.get("Message")) or "").strip()
        key = (str(fields.get("ConditionId") or "") or name or message)[:MAX_KEY]
        active, acked = _flag(fields.get("ActiveState")), _flag(fields.get("AckedState"))
        if not key or (active is None and acked is None):
            self.ignored += 1
            return
        ts = _ts(fields.get("Time"))
        text = (message or name)[:MAX_TEXT]
        try:
            sev: Optional[int] = int(fields.get("Severity"))
        except (TypeError, ValueError):
            sev = None
        prev_active, prev_acked = self._state.get(key, (None, None))
        area = str(fields.get("SourceName") or self.area or "")[:MAX_KEY]

        def emit(kind: str) -> None:
            self._pending.append(AlarmEvent("opcua_ac", key, kind, ts, text, sev, area))

        cur_active, cur_acked = prev_active, prev_acked
        if active is not None and active != prev_active:
            emit("raised" if active else "cleared")
            cur_active = active
            if active:
                cur_acked = False                      # a new activation needs a new acknowledgement
        if acked and not cur_acked:
            emit("acked")
            cur_acked = True
        elif acked is False:
            cur_acked = False
        self._state[key] = (cur_active, cur_acked)

    def drain(self) -> list[AlarmEvent]:
        out = list(self._pending)
        self._pending.clear()
        return out


__all__ = ["EventFeed", "OpcuaAlarmSource"]
