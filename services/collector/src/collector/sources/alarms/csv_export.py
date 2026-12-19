"""Alarm history from a CSV export (generic fallback, and WinCC CSV archives). Read-only: the file is only opened to read.

The delimiter is sniffed (comma, semicolon, tab); an unmapped column name fails loudly with the columns found.
Limits: file size and row count, so a wrong file cannot exhaust the collector.
"""
from __future__ import annotations

import asyncio
import csv
import io
from datetime import datetime
from pathlib import Path
from typing import Optional

from collector.errors import CollectorConfigError
from collector.sources.alarms.model import AlarmEvent, AlarmSpec, rows_to_events

MAX_BYTES = 50 * 1024 * 1024
MAX_ROWS = 500_000


def read_table(path: Path) -> tuple[list[str], list[list[str]]]:
    if not path.is_file():
        raise CollectorConfigError(f"alarm export {path.name!r} not found")
    if path.stat().st_size > MAX_BYTES:
        raise CollectorConfigError(f"alarm export {path.name!r} is over {MAX_BYTES // 1024 // 1024} MB; export a shorter period")
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")      # WinCC / Excel exports on Windows
    head = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(head, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    rows = [r for r in reader if any(c.strip() for c in r)]
    if not rows:
        return [], []
    if len(rows) - 1 > MAX_ROWS:
        raise CollectorConfigError(f"alarm export {path.name!r} has more than {MAX_ROWS} rows; export a shorter period")
    return [h.strip() for h in rows[0]], rows[1:]


class CsvAlarmSource:
    """Read-only. Public surface: connect, check, close, read_since."""
    kind = "csv"

    def __init__(self, path: str | Path, spec: AlarmSpec) -> None:
        self.path, self.spec = Path(path), spec

    async def connect(self) -> None:
        await self.check()

    async def check(self) -> None:
        events = await asyncio.to_thread(self._events)
        del events

    async def close(self) -> None:
        return None

    def _events(self) -> list[AlarmEvent]:
        headers, rows = read_table(self.path)
        return rows_to_events(headers, rows, self.spec) if headers else []

    async def read_since(self, since: Optional[datetime] = None) -> list[AlarmEvent]:
        events = await asyncio.to_thread(self._events)
        return sorted((e for e in events if since is None or e.ts >= since), key=lambda e: (e.ts, e.key, e.kind))


__all__ = ["CsvAlarmSource", "MAX_BYTES", "MAX_ROWS", "read_table"]
