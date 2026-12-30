"""Per-tenant retention (brief 293): raw 30 days, minute data 13 months, hourly kept. Shown on the IT trust page."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .._sql import one_or_none
from ..errors import StoreInvalidInput
from ..session import TenantSession

DEFAULT_RAW_DAYS = 30
DEFAULT_MINUTE_DAYS = 395          # 13 months
MAX_RAW_DAYS = 60
MIN_MINUTE_DAYS, MAX_MINUTE_DAYS = 30, 800
MIN_HOUR_DAYS, MAX_HOUR_DAYS = 395, 3650


@dataclass(frozen=True)
class Retention:
    raw_days: int
    minute_days: int
    hour_days: Optional[int]          # None: hourly data is kept
    is_default: bool


def _bad(field: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": field})


def get_retention(s: TenantSession) -> Retention:
    r = one_or_none(s, "select raw_days, minute_days, hour_days from ts_settings where tenant_id = :t", t=s.tenant_id)
    if r is None:
        return Retention(DEFAULT_RAW_DAYS, DEFAULT_MINUTE_DAYS, None, True)
    return Retention(int(r.raw_days), int(r.minute_days), r.hour_days, False)


def set_retention(s: TenantSession, *, raw_days: int = DEFAULT_RAW_DAYS, minute_days: int = DEFAULT_MINUTE_DAYS,
                  hour_days: Optional[int] = None) -> Retention:
    """Change this tenant's retention. Raw 1-60 days, minute 30-800 days, hourly 395-3650 days or None (keep)."""
    if not 1 <= raw_days <= MAX_RAW_DAYS:
        raise _bad("raw_days", f"raw readings are kept for 1 to {MAX_RAW_DAYS} days")
    if not MIN_MINUTE_DAYS <= minute_days <= MAX_MINUTE_DAYS:
        raise _bad("minute_days", f"minute data is kept for {MIN_MINUTE_DAYS} to {MAX_MINUTE_DAYS} days")
    if hour_days is not None and not MIN_HOUR_DAYS <= hour_days <= MAX_HOUR_DAYS:
        raise _bad("hour_days", f"hourly data is kept for {MIN_HOUR_DAYS} to {MAX_HOUR_DAYS} days, or kept for good (null)")
    one_or_none(s, """
        insert into ts_settings (tenant_id, raw_days, minute_days, hour_days, updated_by)
        values (:t, :r, :m, :h, :u)
        on conflict (tenant_id) do update set raw_days = excluded.raw_days, minute_days = excluded.minute_days,
          hour_days = excluded.hour_days, updated_by = excluded.updated_by, updated_at = now()
        returning tenant_id""", t=s.tenant_id, r=raw_days, m=minute_days, h=hour_days, u=s.user_id)
    return Retention(raw_days, minute_days, hour_days, False)


def trust_summary(s: TenantSession) -> list[dict[str, str]]:
    """The retention lines for the IT trust page, in plain words (the page renders them as they are)."""
    r = get_retention(s)
    hourly = "kept" if r.hour_days is None else f"kept for {r.hour_days} days"
    return [
        {"data": "Raw readings", "kept": f"{r.raw_days} days",
         "detail": "Every value as it was read from the plant, then deleted. A live signal keeps its newest "
                   "value and the one in force at the limit."},
        {"data": "Per-minute values", "kept": f"{r.minute_days} days",
         "detail": "Count, average, minimum and maximum for each tag and minute."},
        {"data": "Per-hour values", "kept": hourly, "detail": "The same figures per hour, for long trends."},
        {"data": "Where the limits are set", "kept": "your plant's settings" if not r.is_default else "defaults",
         "detail": "Your administrator can shorten these. Imported history files are not removed by this schedule."},
    ]
