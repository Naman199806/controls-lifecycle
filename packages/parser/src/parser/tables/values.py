"""Cell readers for any table (brief 145): timestamps in the plant's locale, times of day, durations with
their unit ("1:30", "90 min", "1.5 h", "1800" in a seconds column), counts, and the NULLs SQL exports write.

Built on ``parser.messy`` (brief 118's tolerant readers) and adds what stop logs and SQL results need: the
plant's locale for a/b/yyyy dates nobody can tell apart, Spanish / German / French month and unit words,
seconds, bare times next to a date column, and "NULL". Every reader returns the value or ``None`` with a
problem, and the rule that fired, so a preview can say how a value was read. Pure: no clock, no I/O.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Iterable, Optional

from parser.core.reading import COMMA, POINT, date_evidence, decide_dates, number_forms
from parser.messy.normalise import DateRead, DurationRead, clean_cell, in_convention, parse_date, parse_duration

#: Text that means "no value" in exports: SQL NULL, Excel errors, dashes.
NULLS = frozenset({"", "null", "none", "nil", "n/a", "na", "#n/a", "nan", "-", "--", "—", "?", "(null)",
                   "#value!", "#ref!"})

#: Locales that write month first (a/b/yyyy = month/day). Every other locale writes day first.
MONTH_FIRST_LOCALES = frozenset({"en", "en-us", "en-ph", "en-ca", "es-us"})

_MONTH_WORDS = {
    # Spanish / Portuguese / German / French month abbreviations that differ from English
    "ene": "jan", "enero": "jan", "febrero": "feb", "marzo": "mar", "abr": "apr", "abril": "apr", "mayo": "may",
    "junio": "jun", "julio": "jul", "ago": "aug", "agosto": "aug", "set": "sep", "septiembre": "sep",
    "setiembre": "sep", "octubre": "oct", "noviembre": "nov", "dic": "dec", "diciembre": "dec",
    "fev": "feb", "mai": "may", "out": "oct", "dez": "dec", "mrz": "mar", "mär": "mar", "okt": "oct",
    "janv": "jan", "févr": "feb", "fevr": "feb", "mars": "mar", "avr": "apr", "juin": "jun", "juil": "jul",
    "août": "aug", "aout": "aug", "déc": "dec",
}
_MONTH_RE = re.compile(r"(?<![a-zà-ÿ])(" + "|".join(sorted(map(re.escape, _MONTH_WORDS), key=len, reverse=True))
                       + r")\.?(?![a-zà-ÿ])", re.IGNORECASE)
_NUMERIC = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})")
_TIME_ONLY = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?(?:[.,]\d+)?\s*([AaPp]\.?\s?[Mm]\.?)?$")
_UNIT_WORDS = (
    (re.compile(r"\b(segundos?|sekunden|secondes?|secs?|seg|s)\b\.?", re.I), " sec"),
    (re.compile(r"\b(minutos?|minuten|minutes?|mins?|min)\b\.?", re.I), " min"),
    (re.compile(r"\b(horas?|stunden|std|heures?|hrs?|hours?|h)\b\.?", re.I), " h"),
)
_SECONDS_IN_CELL = re.compile(r"^(\d+(?:[.,]\d+)?)\s*sec$")


def is_blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and value != value:     # NaN
        return True
    return isinstance(value, str) and clean_cell(value).lower() in NULLS


def date_order_for_locale(locale: Optional[str]) -> str:
    """``month_first`` for US-style locales (and when no locale is known), else ``day_first``."""
    if not locale:
        return "month_first"
    loc = locale.strip().lower().replace("_", "-")
    return "month_first" if loc in MONTH_FIRST_LOCALES else "day_first"


@dataclass(frozen=True)
class DateOrder:
    order: str              # month_first | day_first
    rule: str               # values | locale
    reason: str


def column_date_order(values: Iterable[Any], locale: Optional[str], choice: Optional[str] = None) -> DateOrder:
    """How a column writes a/b/yyyy dates. The values decide when they can (a first number above 12 means day
    first; a second number above 12 means month first); otherwise the plant's locale does. When values point
    both ways the locale decides and the rows that cannot be read that way are reported, never swapped."""
    cells = [clean_cell(v) for v in values if isinstance(v, str)]
    first_big, second_big, _ = date_evidence(cells)
    loc = date_order_for_locale(locale)
    got = decide_dates(cells, choice=choice, default=loc)
    if got.source == "choice":
        return DateOrder(got.order, "choice", "chosen by a person")
    loc = got.order
    if first_big and not second_big:
        return DateOrder("day_first", "values", "a first number above 12 (such as 13/11) means day first")
    if second_big and not first_big:
        return DateOrder("month_first", "values", "a second number above 12 (such as 11/13) means month first")
    why = "values point both ways" if first_big and second_big else "the values fit either order"
    return DateOrder(loc, "locale", f"{why}; the plant's locale ({locale or 'not set'}) writes "
                                    f"{'month' if loc == 'month_first' else 'day'} first")


def _months(text: str) -> str:
    return _MONTH_RE.sub(lambda m: _MONTH_WORDS[m.group(1).lower()], text)


def read_datetime(value: Any, *, order: str = "month_first") -> DateRead:
    """A date or date-time (see ``parser.messy.parse_date``) plus NULLs and non-English month names."""
    if is_blank(value):
        return DateRead(None, "empty")
    if isinstance(value, time):
        return DateRead(None, "unreadable", "a time of day without a date")
    if isinstance(value, str):
        t = clean_cell(value)
        if _TIME_ONLY.match(t):
            return DateRead(None, "unreadable", f"a time of day without a date: {t[:20]!r}")
        got = parse_date(t, order=order)
        if got.value is None:
            alt = _months(t)
            if alt != t:
                got2 = parse_date(alt, order=order)
                if got2.value is not None:
                    return got2
        return got
    return parse_date(value, order=order)


def has_time(value: Any) -> bool:
    """True when a cell carries a time of day (not just a date)."""
    if isinstance(value, datetime):
        return (value.hour, value.minute, value.second) != (0, 0, 0)
    if isinstance(value, (time, timedelta)):
        return True
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) != int(value)
    if isinstance(value, str):
        return bool(re.search(r"\d:\d\d", value))
    return False


def read_time_of_day(value: Any) -> Optional[time]:
    """A time of day alone: an Excel time cell, a fraction of a day (0.25 = 06:00), "6:10", "06:10:00",
    "6:10 PM". A full date-time is not a time of day (``None``)."""
    if is_blank(value):
        return None
    if isinstance(value, time):
        return value.replace(tzinfo=None, microsecond=0)
    if isinstance(value, timedelta) and value < timedelta(days=1):
        secs = int(value.total_seconds())
        return time(secs // 3600, secs % 3600 // 60, secs % 60)
    if isinstance(value, datetime) and value.date() in (date(1899, 12, 30), date(1899, 12, 31), date(1900, 1, 1)):
        return value.time().replace(microsecond=0)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= float(value) < 1:
        secs = int(round(float(value) * 86400)) % 86400
        return time(secs // 3600, secs % 3600 // 60, secs % 60)
    if isinstance(value, str):
        m = _TIME_ONLY.match(clean_cell(value))
        if m:
            hh, mm, ss, ampm = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0), m.group(4)
            if ampm:
                if not 1 <= hh <= 12:
                    return None
                hh = hh % 12 + (12 if ampm.lower().startswith("p") else 0)
            if hh < 24 and mm < 60 and ss < 60:
                return time(hh, mm, ss)
    return None


def combine(day: datetime, at: time) -> datetime:
    return datetime(day.year, day.month, day.day, at.hour, at.minute, at.second, tzinfo=timezone.utc)


# ---- durations ---------------------------------------------------------------------------------------

def duration_unit_for_header(header: str) -> Optional[str]:
    """The unit a duration header names (seconds, minutes, hours, days), or None when it names none."""
    h = header.lower()
    if re.search(r"(sec|secs|seconds?|segundos?|sekunden|\(s\))\b|sec$", h):
        return "seconds"
    if re.search(r"\bmin(ute)?s?\b|minutes|mins|minutos|minuten|\(m\)|min\)", h) or h.endswith("min"):
        return "minutes"
    if re.search(r"\b(h|hr|hrs|hours?|horas?|stunden|std|heures?)\b|\(h\)|hrs\)|hours$|hrs$", h):
        return "hours"
    if re.search(r"\bdays?\b|\bd[ií]as?\b|\btage\b", h):
        return "days"
    return None


def guess_plain_unit(values: Iterable[Any]) -> tuple[str, str]:
    """Unit for plain numbers in a duration column whose header names none: minutes when the median plain
    number is above 12 (nobody logs a 30-hour stop as routine), else hours. Returns (unit, reason)."""
    nums: list[float] = []
    for v in values:
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)):
            nums.append(float(v))
        elif isinstance(v, str) and (got := read_number(v)) is not None and got >= 0:
            nums.append(got)
    if not nums:
        return "minutes", "no plain numbers: minutes"
    nums.sort()
    med = nums[len(nums) // 2]
    if med > 12:
        return "minutes", f"plain numbers with no unit, median {med:g}: read as minutes"
    return "hours", f"plain numbers with no unit, median {med:g}: read as hours"


def read_duration(value: Any, *, unit: str = "minutes", decimal: Optional[str] = None) -> DurationRead:
    """Whole minutes from "1:30", "90 min", "90 minutos", "1,5 h", "1.5 Std", "1800 sec", an Excel time cell,
    or a plain number in ``unit`` (seconds | minutes | hours | days)."""
    if is_blank(value):
        return DurationRead(None, "empty")
    if isinstance(value, time):
        return DurationRead(value.hour * 60 + value.minute + (1 if value.second >= 30 else 0), "h_mm")
    if isinstance(value, datetime):
        return DurationRead(None, "unreadable", "a date, not a duration")
    if unit == "seconds":
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return _seconds(Decimal(str(value)), str(value))
        t = clean_cell(value)
        plain = in_convention(t, decimal)
        if plain is not None and re.fullmatch(r"\d+(?:\.\d+)?", plain):
            return _seconds(Decimal(plain), t)
    if isinstance(value, str):
        t = clean_cell(value).lower()
        for pat, rep in _UNIT_WORDS:
            t = pat.sub(rep, t)
        t = re.sub(r"\s+", " ", t).strip()
        shown, t = t, in_convention(t, decimal)
        if t is None:
            return DurationRead(None, "unreadable", f"does not fit how this column writes numbers: {shown[:40]!r}")
        if m := _SECONDS_IN_CELL.match(t):
            return _seconds(Decimal(m.group(1)), t)
        t = re.sub(r"(\d) (min|h)\b", r"\1\2", t)
        return parse_duration(t, unit=unit if unit != "seconds" else "minutes", decimal=POINT)
    return parse_duration(value, unit=unit if unit != "seconds" else "minutes")


def _seconds(n: Decimal, raw: str) -> DurationRead:
    if n < 0:
        return DurationRead(None, "unreadable", f"negative duration: {raw[:40]!r}")
    return DurationRead(int((n / 60).quantize(Decimal(1), rounding=ROUND_HALF_UP)), "seconds")


# ---- counts ------------------------------------------------------------------------------------------

def read_count(value: Any, *, decimal: Optional[str] = None) -> tuple[Optional[int], Optional[str]]:
    """A whole, non-negative count: 41250, "41,250", "41.250", "41 250", 41250.0. Returns (count, problem).
    `decimal` is how the column writes numbers, when its other cells say so."""
    if is_blank(value):
        return None, None
    if isinstance(value, bool):
        return None, "not a count"
    if isinstance(value, (int, float)):
        n = Decimal(str(value))
    else:
        forms = number_forms(clean_cell(value))
        if not forms:
            return None, f"not a count: {clean_cell(value)[:30]!r}"
        if decimal is None:          # a count is whole, so only one of two readings can be meant
            whole = [x for x in forms.values() if x == x.to_integral_value()]
            n = max(whole) if whole else next(iter(forms.values()))
        elif decimal in forms:
            n = forms[decimal]
        else:
            return None, f"does not fit how this column writes numbers: {clean_cell(value)[:30]!r}"
    if n < 0 or n != n.to_integral_value():
        return None, f"not a whole count: {clean_cell(value)[:30]!r}"
    return int(n), None


def read_number(value: Any, *, decimal: Optional[str] = None) -> Optional[float]:
    if is_blank(value) or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    forms = number_forms(clean_cell(value))
    got = forms.get(decimal or (POINT if POINT in forms else COMMA))
    return None if got is None else float(got)


def as_text(value: Any) -> Optional[str]:
    """A cell as display text (None for blanks/NULL). Dates as ISO, whole floats without ".0"."""
    if is_blank(value):
        return None
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="minutes") if has_time(value) else value.date().isoformat()
    if isinstance(value, (date, time)):
        return value.isoformat()
    return clean_cell(value) or None


__all__ = [
    "DateOrder", "DateRead", "DurationRead", "MONTH_FIRST_LOCALES", "NULLS", "as_text", "column_date_order",
    "combine", "date_order_for_locale", "duration_unit_for_header", "guess_plain_unit", "has_time", "is_blank",
    "read_count", "read_datetime", "read_duration", "read_number", "read_time_of_day",
]
