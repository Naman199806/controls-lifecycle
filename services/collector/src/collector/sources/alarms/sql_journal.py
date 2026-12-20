"""Alarm history from a plant database, read-only: Ignition journal, FactoryTalk A&E, WinCC / TIA alarm logging.

Each runs one allow-listed SELECT (collector.sql) with the site's read-only login, taking `:since` (the newest event
time already read, minus a small overlap). The query text is the site's own view or SELECT, written by plant IT; the
presets below only say which column aliases and which state values to expect, and can be overridden. The state values
are the ones the products document, but sites vary: `collector doctor` style checks should confirm them on site
(an unmapped state is skipped and counted, never guessed).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional

from collector.sql.source import SqlSource
from collector.sources.alarms.model import AlarmEvent, AlarmSpec, rows_to_events

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
OVERLAP = timedelta(minutes=5)       # re-read a little, so a late-committed row is not missed; the cloud dedupes

# Ignition alarm journal (alarm_events): eventtype 0 = active, 1 = clear, 2 = acknowledged; eventid ties them.
IGNITION = AlarmSpec(source="ignition", key="eventid", ts="eventtime", state="eventtype", text="label",
                     severity="priority", area="source",
                     state_map={"0": "raised", "1": "cleared", "2": "acked"})
# FactoryTalk Alarms and Events history view: a Condition / State text per event.
FACTORYTALK = AlarmSpec(source="factorytalk", key="alarmname", ts="eventtime", state="condition", text="message",
                        severity="severity", area="area",
                        state_map={"active": "raised", "in alarm": "raised", "acknowledged": "acked", "acked": "acked",
                                   "inactive": "cleared", "return to normal": "cleared", "cleared": "cleared"})
# WinCC / TIA Portal alarm logging: MsgNr + State (1 came in, 2 went out, 4 acknowledged).
WINCC = AlarmSpec(source="wincc", key="msgnr", ts="datetime", state="state", text="text1", severity="class",
                  area="text2", state_map={"1": "raised", "2": "cleared", "4": "acked"})
PRESETS: Mapping[str, AlarmSpec] = {"ignition": IGNITION, "factorytalk": FACTORYTALK, "wincc": WINCC}


class SqlAlarmSource:
    """Read-only. Public surface: connect, check, close, read_since (tests/alarms/test_no_writes.py)."""

    def __init__(self, sql: SqlSource, query: str, spec: AlarmSpec, *, since_format: str = "iso") -> None:
        if since_format not in ("iso", "datetime"):
            raise ValueError("since_format must be iso or datetime")
        self._sql, self.query, self.spec, self.since_format = sql, query, spec, since_format
        self.skipped = 0

    @property
    def kind(self) -> str:
        return self.spec.source

    async def connect(self) -> None:
        await asyncio.to_thread(self._run, EPOCH + OVERLAP)       # proves the login and the allow list

    async def check(self) -> None:
        await asyncio.to_thread(self._run, datetime.now(timezone.utc))

    async def close(self) -> None:
        return None

    def _run(self, since: datetime) -> list[AlarmEvent]:
        arg: Any = since.isoformat() if self.since_format == "iso" else since
        headers, rows = self._sql.run(self.query, {"since": arg})
        events = rows_to_events(headers, rows, self.spec)
        self.skipped = len(rows) - len(events)
        return events

    async def read_since(self, since: Optional[datetime] = None) -> list[AlarmEvent]:
        """Events at or after `since` (minus the overlap), oldest first."""
        lo = (since - OVERLAP) if since else EPOCH
        return sorted(await asyncio.to_thread(self._run, lo), key=lambda e: (e.ts, e.key, e.kind))


def ignition_journal(sql: SqlSource, query: str, **kw: Any) -> SqlAlarmSource:
    return SqlAlarmSource(sql, query, IGNITION, **kw)


def factorytalk_events(sql: SqlSource, query: str, **kw: Any) -> SqlAlarmSource:
    return SqlAlarmSource(sql, query, FACTORYTALK, **kw)


def wincc_alarm_log(sql: SqlSource, query: str, **kw: Any) -> SqlAlarmSource:
    return SqlAlarmSource(sql, query, WINCC, **kw)


__all__ = ["FACTORYTALK", "IGNITION", "OVERLAP", "PRESETS", "SqlAlarmSource", "WINCC", "factorytalk_events",
           "ignition_journal", "wincc_alarm_log"]
