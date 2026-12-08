"""HMI alarm history exports (FactoryTalk View alarm log CSV, WinCC alarm log CSV) -> alarm intervals.

Two shapes, found by header name:
  * transition rows: time (or date + time), alarm number and/or text, state. States are read by fixed
    keywords: In / Came in / Raised / Active / Alarm  -> active;  Out / Went out / Cleared / Normal /
    Return -> cleared;  Ack / Acknowledged -> ack (kept, ignored for intervals).
  * interval rows: an alarm time and a return / cleared time on the same row.
Times without a UTC offset are local HMI time: pass ``tz`` (an IANA name such as "Europe/Berlin") to
convert, else they are read as UTC and ``naive_times`` is set so the caller can warn.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ._table import find_header, norm, read_rows, to_bytes
from .model import (
    AlarmInterval, AlarmLog, AlarmLogEntry, HmiParseError, MAX_LOG_ROWS, MAX_NUMBER, MAX_TEXT,
)

_ALIASES = {
    "time": "time_only", "date": "date", "datetime": "time", "timestamp": "time", "eventtime": "time",
    "alarmtime": "time", "triggertime": "time", "intime": "time", "cametime": "time", "occurred": "time",
    "returntime": "end", "outtime": "end", "clearedtime": "end", "wentouttime": "end", "endtime": "end",
    "number": "number", "no": "number", "id": "number", "msgnumber": "number", "messagenumber": "number",
    "alarmnumber": "number", "alarmid": "number", "messageid": "number", "msgno": "number",
    "message": "text", "text": "text", "alarmtext": "text", "messagetext": "text", "alarmmessage": "text",
    "state": "state", "transition": "state", "event": "state", "status": "state", "alarmstate": "state",
    "eventtype": "state",
}
_STATE = {
    "in": "active", "camein": "active", "came": "active", "raised": "active", "active": "active",
    "alarm": "active", "inalarm": "active", "triggered": "active", "on": "active", "i": "active",
    "out": "cleared", "wentout": "cleared", "went": "cleared", "cleared": "cleared", "normal": "cleared",
    "return": "cleared", "outofalarm": "cleared", "inactive": "cleared", "off": "cleared", "o": "cleared",
    "ack": "ack", "acknowledged": "ack", "acked": "ack", "a": "ack", "io": "cleared",
}
_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M",
            "%m/%d/%Y %I:%M:%S %p", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d-%b-%Y %H:%M:%S",
            "%m/%d/%y %H:%M:%S")


def _zone(tz: Optional[str]):
    if not tz:
        return None
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HmiParseError(f"unknown time zone {tz!r}", details={"field": "tz"}) from exc


def _parse_time(value: str, zone) -> tuple[Optional[datetime], bool]:
    v = " ".join(value.strip().split())
    v = re.sub(r"[.,]\d{1,6}(?=$| )", "", v)                 # drop fractional seconds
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
        if zone is not None:
            return dt.replace(tzinfo=zone).astimezone(timezone.utc), False
        return dt.replace(tzinfo=timezone.utc), True
    return dt.astimezone(timezone.utc), False


def _format(keys: set[str]) -> str:
    if "transition" in keys or "msgnumber" in keys or "messagenumber" in keys:
        return "factorytalk_view"
    if "state" in keys or "number" in keys:
        return "wincc"
    return "generic"


def parse_alarm_log(data: bytes | str, *, tz: Optional[str] = None) -> AlarmLog:
    zone = _zone(tz)
    rows, _ = read_rows(to_bytes(data))
    idx, cols, keys = None, None, None
    for need in (("state",), ("end",)):
        try:
            idx, cols, keys = find_header(rows, _ALIASES, need)
            if "time" in cols or "time_only" in cols or "date" in cols:
                break
        except HmiParseError:
            continue
        idx = None
    if idx is None or not ({"number", "text"} & set(cols)):
        raise HmiParseError("no alarm log header found (expected Time, Number or Text, and State or Return time)")
    log = AlarmLog(format=_format(keys))
    body = [(n, r) for n, r in enumerate(rows[idx + 1:], start=idx + 2) if any(c.strip() for c in r)]
    if len(body) > MAX_LOG_ROWS:
        raise HmiParseError(f"more than {MAX_LOG_ROWS} rows in one alarm log", details={"max_rows": MAX_LOG_ROWS})

    def cell(row: list[str], name: str) -> str:
        p = cols.get(name)
        return row[p].strip() if p is not None and p < len(row) else ""

    def when(row: list[str]) -> str:
        if "time" in cols:
            return cell(row, "time")
        return f"{cell(row, 'date')} {cell(row, 'time_only')}".strip()

    for line, row in body:
        number = re.sub(r"\.0$", "", cell(row, "number"))[:MAX_NUMBER] or None
        text = " ".join(cell(row, "text").split())[:MAX_TEXT]
        if not number and not text:
            log.bad_rows.append({"row": line, "reason": "missing alarm number and text"})
            continue
        ts, naive = _parse_time(when(row), zone)
        if ts is None:
            log.bad_rows.append({"row": line, "reason": f"unreadable time {when(row)!r}"})
            continue
        log.naive_times = log.naive_times or naive
        if "state" in cols:
            state = _STATE.get(norm(cell(row, "state")))
            if state is None:
                log.bad_rows.append({"row": line, "reason": f"unknown state {cell(row, 'state')!r}"})
                continue
            log.entries.append(AlarmLogEntry(ts=ts, number=number, text=text, state=state, source_row=line))
        else:
            log.entries.append(AlarmLogEntry(ts=ts, number=number, text=text, state="active", source_row=line))
            end, naive = _parse_time(cell(row, "end"), zone)
            if end is not None and end >= ts:
                log.entries.append(AlarmLogEntry(ts=end, number=number, text=text, state="cleared", source_row=line))
    return log


def alarm_intervals(log: AlarmLog) -> list[AlarmInterval]:
    """Pair active -> cleared per alarm (number, else text), in time order. A repeated `active` while
    already active is the same interval; an alarm never cleared ends as None. Sorted by start."""
    open_: dict[str, AlarmLogEntry] = {}
    out: list[AlarmInterval] = []
    for e in sorted(log.entries, key=lambda x: (x.ts, x.source_row)):
        key = e.number or f"text:{e.text}"
        if e.state == "active":
            open_.setdefault(key, e)
        elif e.state == "cleared" and key in open_:
            s = open_.pop(key)
            out.append(AlarmInterval(number=s.number, text=s.text or e.text, start=s.ts, end=e.ts,
                                     source_row=s.source_row))
    for s in open_.values():
        out.append(AlarmInterval(number=s.number, text=s.text, start=s.ts, end=None, source_row=s.source_row))
    return sorted(out, key=lambda i: (i.start, i.source_row))


__all__ = ["alarm_intervals", "parse_alarm_log"]
