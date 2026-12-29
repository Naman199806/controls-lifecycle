"""The stretches of a window that were not read (brief 358): the one read behind the KPI page, the shift handover, the
weekly review and the cockpit, so they all say the same thing about the same numbers.

A not-read value is ``{"gaps": [{"start", "end", "reason"}], "machines": [names]}`` with ISO 8601 UTC times, joined
and cut to the window, or None when nothing is missing. JSON as it is, so a signed handover and a frozen weekly review
can keep it.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Optional
from uuid import UUID

from . import connections, one_source
from .session import TenantSession

NotRead = Optional[dict[str, Any]]


def _joined(found: Iterable[tuple[datetime, datetime, str]]) -> list[tuple[datetime, datetime, str]]:
    out: list[tuple[datetime, datetime, str]] = []
    for a, b, reason in sorted(found, key=lambda g: g[0]):
        if b <= a:
            continue
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b), out[-1][2])
        else:
            out.append((a, b, reason))
    return out


def _less(gaps: list[tuple[datetime, datetime, str]],
          filled: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime, str]]:
    for x, y in filled:
        gaps = [(a, b, r) for g0, g1, r in gaps for a, b in ((g0, min(g1, x)), (max(g0, y), g1)) if a < b]
    return gaps


def _value(gaps: list[tuple[datetime, datetime, str]], machines: Iterable[str]) -> NotRead:
    if not gaps:
        return None
    iso = lambda t: t.astimezone(timezone.utc).isoformat()  # noqa: E731
    return {"gaps": [{"start": iso(a), "end": iso(b), "reason": r} for a, b, r in gaps],
            "machines": sorted(set(machines))}


def line_not_read(s: TenantSession, line_id: UUID, start: datetime, end: datetime, *, source: Any = None) -> NotRead:
    """What of [start, end) was not read on this line. ``source`` gives line_gaps, unread_now and unread_machines
    (default: this database)."""
    src = source or connections
    if source is None:                                  # one query (the cockpit's are capped)
        read = connections.line_unread(s, line_id, start, end)
    else:
        read = [(g.start, g.end, g.reason) for g in src.line_gaps(s, line_id, start, end)]
        read += [(last, None, name) for name, last in src.unread_now(s, line_id)]
    # a source that is down right now (no end): the collector posts its gap only when it answers again, which may be never
    found = [(a, b, what) if b is not None else (a, end, f"{what} cannot be read since its last value")
             for a, b, what in read]
    gaps = _joined((max(a, start), min(b, end), r) for a, b, r in found)
    if gaps and source is None:                         # brief 373: what the export fills is not missing
        gaps = _less(gaps, one_source.export_time(s, line_id, start, end))
    return _value(gaps, src.unread_machines(s, line_id, start, end)) if gaps else None


def merge_not_read(kept: NotRead, now: NotRead) -> NotRead:
    """What was not read when something was signed or frozen, plus what is known to be missing from it now."""
    both = [v for v in (kept, now) if v]
    if not both:
        return None
    gaps = _joined((datetime.fromisoformat(g["start"]), datetime.fromisoformat(g["end"]), g["reason"])
                   for v in both for g in v["gaps"])
    return _value(gaps, (m for v in both for m in v["machines"]))


def not_read_sentence(value: NotRead, what: str) -> Optional[str]:
    """One plain sentence for text that leaves the app (the handover's text, the morning digest)."""
    if not value:
        return None
    minutes = round(sum((datetime.fromisoformat(g["end"]) - datetime.fromisoformat(g["start"])).total_seconds()
                        for g in value["gaps"]) / 60)
    long = f"{minutes // 60} h {minutes % 60} min" if minutes >= 60 else f"{minutes} min"
    who = f" ({', '.join(value['machines'])})" if value["machines"] else ""
    return f"Part of {what} was not read: {long}{who}. The numbers are from the rest."


__all__ = ["NotRead", "line_not_read", "merge_not_read", "not_read_sentence"]
