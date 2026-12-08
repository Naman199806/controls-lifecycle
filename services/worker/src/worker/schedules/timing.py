"""When a schedule is due, its period key, and quiet hours. Pure: every function takes ``now`` (UTC).

A tick runs every few minutes. A schedule is due when its most recent occurrence (in the member's time zone) is
at most ``CATCH_UP`` ago: a tick that runs late still sends, one that runs twice sends once (the period key goes
into the delivery's dedupe key), and a worker that was down for a day does not flood people with stale reports.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

UTC = timezone.utc
CATCH_UP = timedelta(hours=2)


def zone(tz: str):
    from zoneinfo import ZoneInfo

    if not tz or tz.upper() in ("UTC", "ETC/UTC", "Z"):
        return UTC
    try:
        return ZoneInfo(tz)
    except Exception:  # noqa: BLE001 - unknown key or missing tzdata: fall back to UTC, never crash a tick
        return UTC


def _at(d: date, t: time, tz: str) -> datetime:
    return datetime.combine(d, t, zone(tz)).astimezone(UTC)


def last_occurrence(schedule, tz: str, now: datetime) -> Optional[datetime]:
    """The most recent scheduled moment at or before ``now`` (UTC). None for shift_end / immediate."""
    if schedule.every not in ("daily", "weekly", "monthly") or schedule.at is None:
        return None
    local = now.astimezone(zone(tz))
    today = local.date()
    for back in range(0, 63):
        d = today - timedelta(days=back)
        if schedule.every == "weekly" and d.weekday() != schedule.weekday:
            continue
        if schedule.every == "monthly" and d.day != schedule.day:
            continue
        moment = _at(d, schedule.at, tz)
        if moment <= now:
            return moment
    return None


def period_key(schedule, moment: datetime, tz: str) -> str:
    local = moment.astimezone(zone(tz)).date()
    if schedule.every == "weekly":
        y, w, _ = local.isocalendar()
        return f"{y}-W{w:02d}"
    if schedule.every == "monthly":
        return f"{local.year}-{local.month:02d}"
    return local.isoformat()


def due(schedule, tz: str, now: datetime, catch_up: timedelta = CATCH_UP) -> Optional[tuple[datetime, str]]:
    """(scheduled moment, period key) when the schedule fired within ``catch_up`` before ``now``."""
    moment = last_occurrence(schedule, tz, now)
    if moment is None or now - moment >= catch_up:
        return None
    return moment, period_key(schedule, moment, tz)


def in_quiet(now: datetime, start: Optional[time], end: Optional[time], tz: str) -> bool:
    """True inside [start, end) local time; a window may cross midnight (22:00-06:00)."""
    if start is None or end is None or start == end:
        return False
    t = now.astimezone(zone(tz)).time().replace(tzinfo=None)
    if start < end:
        return start <= t < end
    return t >= start or t < end


def local_date(now: datetime, tz: str) -> date:
    return now.astimezone(zone(tz)).date()


__all__ = ["CATCH_UP", "due", "in_quiet", "last_occurrence", "local_date", "period_key", "zone"]
