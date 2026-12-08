"""Read exported robot alarm / event logs (CSV) into a list of alarm events.

Stored as JSON on a `robot_alarm_csv` document attached to the machine (document.metadata),
newest first, so troubleshooting and KPIs can read the history without a new table.

Columns are found by header name (FANUC alarm history exports, ABB event log exports and generic
CSVs): code, text, time (or separate date + time), severity. Severity is mapped to four levels by
fixed keywords, never by AI:
  * fault   - FANUC SYSTEM, ABORT, SERVO, STOP, PAUSE (motion or program stops; FANUC alarm severity
              table in the controller operator manual); ABB "Error" (ABB event log categories).
  * warning - FANUC WARN; ABB "Warning".
  * info    - ABB "Information"; generic info/state/event.
  * unknown - anything else, or no severity column.
"""
from __future__ import annotations

import csv
import io
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Optional

from .common import RobotParseError, decode_text

KIND = "robot_alarm_csv"
MAX_ALARM_ROWS = 20_000
HEADER_SCAN_LINES = 20

_ALIASES = {
    "code": "code", "alarmcode": "code", "alarmid": "code", "alarmno": "code", "alarmnumber": "code",
    "errorcode": "code", "errornumber": "code", "eventcode": "code", "eventno": "code",
    "eventnumber": "code", "eventid": "code",
    "message": "text", "text": "text", "description": "text", "alarmtext": "text", "alarmmessage": "text",
    "title": "text", "eventtitle": "text", "eventtext": "text", "msg": "text",
    "datetime": "time", "timestamp": "time", "occurred": "time", "occurredat": "time",
    "eventtime": "time", "alarmtime": "time", "time": "time_only", "date": "date",
    "severity": "severity", "level": "severity", "type": "severity", "category": "severity",
    "alarmtype": "severity", "alarmlevel": "severity", "priority": "severity", "class": "severity",
}
_SEVERITY = {
    "system": "fault", "abort": "fault", "servo": "fault", "stop": "fault", "pause": "fault",
    "error": "fault", "fault": "fault", "alarm": "fault", "critical": "fault", "fatal": "fault",
    "warn": "warning", "warning": "warning", "caution": "warning",
    "info": "info", "information": "info", "informational": "info", "state": "info", "event": "info",
    "message": "info", "note": "info", "none": "info",
}
_FORMATS = ("%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M",
            "%d-%b-%y %H:%M:%S", "%d-%b-%Y %H:%M:%S", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M",
            "%m/%d/%Y %I:%M:%S %p", "%y/%m/%d %H:%M:%S")


@dataclass
class AlarmEvent:
    code: str
    text: str
    occurred_at: str                 # ISO 8601 UTC, "2026-12-02T06:30:00Z"
    severity: str                    # fault | warning | info | unknown
    raw_severity: Optional[str] = None


@dataclass
class AlarmResult:
    events: list[AlarmEvent] = field(default_factory=list)   # newest first
    bad_rows: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    devices: list = field(default_factory=list)              # alarm logs never create devices
    document_kind: str = KIND

    def metadata(self) -> dict:
        """JSON stored on the document: the events plus counts for the machine page and KPIs."""
        by_sev = Counter(e.severity for e in self.events)
        counts = Counter(e.code for e in self.events)
        latest_text = {}
        for e in reversed(self.events):  # oldest -> newest, so the newest text wins
            latest_text[e.code] = e.text
        top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        times = [e.occurred_at for e in self.events]
        return {
            "kind": KIND,
            "alarm_count": len(self.events),
            "by_severity": {k: by_sev[k] for k in ("fault", "warning", "info", "unknown") if by_sev[k]},
            "top_codes": [{"code": c, "text": latest_text[c], "count": n} for c, n in top],
            "first_at": min(times) if times else None,
            "last_at": max(times) if times else None,
            "bad_row_count": len(self.bad_rows),
            "alarms": [asdict(e) for e in self.events],
        }

    def to_dict(self) -> dict:
        return {"document_kind": KIND, "devices": [], "alarm_count": len(self.events),
                "bad_rows": list(self.bad_rows), "warnings": list(self.warnings)}


def _norm(cell: str) -> str:
    return re.sub(r"[\s_\-./]+", "", cell.strip().strip('"').lower())


def _columns(row: list[str]) -> dict[str, int]:
    cols: dict[str, int] = {}
    for pos, cell in enumerate(row):
        canon = _ALIASES.get(_norm(cell))
        if canon and canon not in cols:
            cols[canon] = pos
    return cols


def _has_time(cols: dict[str, int]) -> bool:
    return "time" in cols or "time_only" in cols or "date" in cols


def _rows(text: str) -> list[list[str]]:
    head = text.split("\n", HEADER_SCAN_LINES)[:HEADER_SCAN_LINES]
    joined = "\n".join(head)
    delimiter = max((",", ";", "\t"), key=joined.count)
    try:
        return [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=delimiter)]
    except csv.Error as exc:
        raise RobotParseError(f"Malformed CSV: {exc}") from exc


def _find_header(rows: list[list[str]], *, need_text: bool) -> tuple[int, dict[str, int]]:
    for idx, row in enumerate(rows[:HEADER_SCAN_LINES]):
        cols = _columns(row)
        if "code" in cols and _has_time(cols) and (not need_text or "text" in cols or "severity" in cols):
            return idx, cols
    raise RobotParseError("No alarm header found (expected columns like Time, Code, Message, Severity)")


def looks_like_robot_alarm_csv(data: bytes) -> bool:
    """True when the first lines hold an alarm-log header (code + time + text or severity)."""
    try:
        _find_header(_rows(decode_text(data[:64 * 1024], "CSV")), need_text=True)
        return True
    except RobotParseError:
        return False


def _parse_time(value: str) -> tuple[Optional[datetime], bool]:
    """Return (UTC datetime, was_naive)."""
    v = " ".join(value.strip().split())
    if not v:
        return None, False
    dt: Optional[datetime] = None
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        for fmt in _FORMATS:
            try:
                dt = datetime.strptime(v, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        return None, False
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc), True
    return dt.astimezone(timezone.utc), False


def _severity(raw: str) -> str:
    word = re.split(r"[^a-z]+", raw.strip().lower())
    first = next((w for w in word if w), "")
    return _SEVERITY.get(first, "unknown")


def parse_robot_alarm_csv(data: bytes | str) -> AlarmResult:
    """Parse an exported robot alarm log. Bad rows are reported, not fatal; no good rows is an error."""
    rows = _rows(decode_text(data, "Alarm log"))
    header_idx, cols = _find_header(rows, need_text=False)
    result = AlarmResult()
    naive = False
    parsed: list[tuple[datetime, int, AlarmEvent]] = []

    def cell(row: list[str], name: str) -> str:
        pos = cols.get(name)
        return row[pos].strip() if pos is not None and pos < len(row) else ""

    body = [(n, r) for n, r in enumerate(rows[header_idx + 1:], start=header_idx + 2) if any(c.strip() for c in r)]
    if len(body) > MAX_ALARM_ROWS:
        raise RobotParseError(f"Alarm log has {len(body)} rows; the limit is {MAX_ALARM_ROWS}",
                              details={"limit": MAX_ALARM_ROWS, "rows": len(body)})
    for line_no, row in body:
        code = cell(row, "code")
        if not code:
            result.bad_rows.append({"row": line_no, "reason": "missing code"})
            continue
        if "time" in cols:
            when_text = cell(row, "time")
        elif "date" in cols and "time_only" in cols:
            when_text = f"{cell(row, 'date')} {cell(row, 'time_only')}"
        else:
            when_text = cell(row, "time_only") or cell(row, "date")
        when, was_naive = _parse_time(when_text)
        if when is None:
            result.bad_rows.append({"row": line_no, "reason": f"unreadable time {when_text.strip()!r}"})
            continue
        naive = naive or was_naive
        raw_sev = cell(row, "severity") or None
        event = AlarmEvent(code=code, text=cell(row, "text"),
                           occurred_at=when.strftime("%Y-%m-%dT%H:%M:%SZ"),
                           severity=_severity(raw_sev) if raw_sev else "unknown", raw_severity=raw_sev)
        parsed.append((when, line_no, event))
    if not parsed:
        raise RobotParseError("No readable alarm rows", details={"bad_rows": len(result.bad_rows)})
    parsed.sort(key=lambda t: (t[0], t[1]), reverse=True)
    result.events = [e for _, _, e in parsed]
    if naive:
        result.warnings.append("Alarm times have no time zone; they were read as UTC")
    if result.bad_rows:
        result.warnings.append(f"{len(result.bad_rows)} row(s) skipped (see bad_rows)")
    return result
