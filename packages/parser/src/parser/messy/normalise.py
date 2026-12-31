"""Tolerant cell readers for plant files nobody cleaned (brief 118).

Each reader takes what a CMMS or a storeroom spreadsheet really contains and returns a typed value or
``None`` with a reason. Nothing here guesses silently: every conversion is a fixed rule listed in the
docstring, and the callers record the rule that fired (``DateRead.rule``, ``DurationRead.rule``) so a
report can say how a number was read.

Pure: no clock, no I/O, no network, no LLM.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Iterable, Optional

from parser.core.reading import COMMA, POINT, decide_dates, number_forms

# ---- text --------------------------------------------------------------------------------------------

_SPACE = re.compile(r"\s+")


def clean_cell(value: Any) -> str:
    """A cell as text: None -> "", non-breaking spaces and runs of whitespace folded, trimmed."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).replace(" ", " ").replace("﻿", "")
    return _SPACE.sub(" ", text).strip()


def header_key(header: str) -> str:
    """Lower-case letters and digits only: "Date Reported:" and "DATE_REPORTED" are the same column."""
    return re.sub(r"[^a-z0-9]", "", header.lower())


NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
}

# ---- dates -------------------------------------------------------------------------------------------

#: Excel's day zero (1900 date system, including its fake 29 Feb 1900).
EXCEL_EPOCH = datetime(1899, 12, 30, tzinfo=timezone.utc)
#: Serial numbers read as Excel dates: 1982-10-03 .. 2119-01-16. Anything else in a date column is not a date.
EXCEL_SERIAL_RANGE = (30_000, 80_000)

_MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                            "nov", "dec"))}
_TIME = r"(?:[ T]+(\d{1,2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?\s*([AaPp]\.?[Mm]\.?)?)?"
_ISO = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})" + _TIME + r"\s*(Z|[+-]\d{2}:?\d{2})?$")
_NUMERIC = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})" + _TIME + "$")
_DAY_MON = re.compile(r"^(\d{1,2})[ \-/]?([A-Za-z]{3,9})\.?[ \-/,]*(\d{2}|\d{4})" + _TIME + "$")
_MON_DAY = re.compile(r"^([A-Za-z]{3,9})\.?[ \-/]?(\d{1,2})(?:st|nd|rd|th)?,?[ \-/]*(\d{2}|\d{4})" + _TIME + "$")
_SERIAL = re.compile(r"^\d{5}(\.\d+)?$")


@dataclass(frozen=True)
class DateRead:
    value: Optional[datetime]           # aware UTC, or None
    rule: str                           # iso | excel_serial | month_first | day_first | month_name | datetime |
                                        # empty | unreadable
    problem: Optional[str] = None


def _year(y: str) -> int:
    n = int(y)
    return n + 2000 if len(y) == 2 else n


def _hour(hh: Optional[str], ampm: Optional[str]) -> int:
    h = int(hh or 0)
    if ampm:
        a = ampm.replace(".", "").lower()
        if not 1 <= h <= 12:
            raise ValueError("hour")
        h = h % 12 + (12 if a == "pm" else 0)
    return h


def _month(name: str) -> int:
    m = _MONTHS.get(name[:3].lower())
    if m is None:
        raise ValueError("month")
    return m


def numeric_date_order(values: Iterable[str]) -> str:
    """How a column writes a/b/yyyy dates, from the values themselves.

    ``day_first`` when some first number is above 12, ``month_first`` when some second number is; when nothing
    tells them apart, dotted dates are day first and the rest month first (US CMMS exports are the common case).
    Mixed evidence keeps the default and the rows that cannot be read that way are reported, never swapped.
    """
    return decide_dates([clean_cell(v) for v in values]).order


def parse_date(value: Any, *, order: str = "month_first") -> DateRead:
    """Read a date or date-time the way people type it into a CMMS or Excel.

    Accepts: ``datetime`` / ``date`` objects (from XLSX), Excel serial numbers (30000..80000, number or text),
    ISO ``2026-11-30 08:00``, ``11/30/2026``, ``30.11.2026``, two-digit years (20xx), ``30-Nov-2026``,
    ``Nov 30, 2026``, optional time with AM/PM. Times without an offset are UTC.
    """
    if value is None or (isinstance(value, str) and not clean_cell(value)):
        return DateRead(None, "empty")
    try:
        if isinstance(value, datetime):
            dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
            return DateRead(dt.astimezone(timezone.utc), "datetime")
        if isinstance(value, date):
            return DateRead(datetime(value.year, value.month, value.day, tzinfo=timezone.utc), "datetime")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return _serial(float(value), str(value))
        t = clean_cell(value)
        if _SERIAL.match(t):
            return _serial(float(t), t)
        if m := _ISO.match(t):
            y, mo, d, hh, mm, ss, ampm, tz = m.groups()
            dt = datetime(int(y), int(mo), int(d), _hour(hh, ampm), int(mm or 0), int(ss or 0))
            if tz:
                off = 0
                if tz != "Z":
                    digits = tz[1:].replace(":", "")
                    off = (1 if tz[0] == "+" else -1) * (int(digits[:2]) * 60 + int(digits[2:]))
                dt = dt.replace(tzinfo=timezone(timedelta(minutes=off)))
            return DateRead(_utc(dt), "iso")
        if m := _NUMERIC.match(t):
            a, b, y, hh, mm, ss, ampm = m.groups()
            mo, d = (int(b), int(a)) if order == "day_first" else (int(a), int(b))
            dt = datetime(_year(y), mo, d, _hour(hh, ampm), int(mm or 0), int(ss or 0))
            return DateRead(_utc(dt), order)
        if m := _DAY_MON.match(t):
            d, mon, y, hh, mm, ss, ampm = m.groups()
            return DateRead(_utc(datetime(_year(y), _month(mon), int(d), _hour(hh, ampm), int(mm or 0),
                                          int(ss or 0))), "month_name")
        if m := _MON_DAY.match(t):
            mon, d, y, hh, mm, ss, ampm = m.groups()
            return DateRead(_utc(datetime(_year(y), _month(mon), int(d), _hour(hh, ampm), int(mm or 0),
                                          int(ss or 0))), "month_name")
    except (ValueError, OverflowError):
        pass
    return DateRead(None, "unreadable", f"not a date: {clean_cell(value)[:40]!r}")


def _serial(n: float, raw: str) -> DateRead:
    lo, hi = EXCEL_SERIAL_RANGE
    if not lo <= n <= hi:
        return DateRead(None, "unreadable", f"not a date: {raw[:40]!r}")
    dt = EXCEL_EPOCH + timedelta(days=n)
    return DateRead(dt.replace(microsecond=0) + timedelta(seconds=round(dt.microsecond / 1e6)), "excel_serial")


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


# ---- durations ---------------------------------------------------------------------------------------

_DUR_PART = re.compile(r"(\d+(?:[.,]\d+)?)\s*(hours|hour|hrs|hr|h|minutes|minute|mins|min|m|days|day|d)\b")
_HMM = re.compile(r"^(\d{1,3}):(\d{2})(?::(\d{2}))?$")
_PLAIN = re.compile(r"^\d+(?:[.,]\d+)?$")
_UNIT_MIN = {"h": 60, "hr": 60, "hrs": 60, "hour": 60, "hours": 60, "m": 1, "min": 1, "mins": 1, "minute": 1,
             "minutes": 1, "d": 1440, "day": 1440, "days": 1440}
MAX_DOWNTIME_MINUTES = 60 * 24 * 60        # 60 days: anything longer is a typo, reported, not counted


@dataclass(frozen=True)
class DurationRead:
    minutes: Optional[int]
    rule: str                            # unit_in_cell | h_mm | column_unit | empty | unreadable | too_long
    problem: Optional[str] = None


def column_unit(header: str) -> str:
    """The unit a duration column's header names: minutes for "(min)", "mins", "minutes"; else hours."""
    h = header.lower()
    if re.search(r"\bmin(ute)?s?\b|\(m\)|minutes|mins", h):
        return "minutes"
    if re.search(r"\bdays?\b", h):
        return "days"
    return "hours"


def in_convention(t: str, decimal: Optional[str]) -> Optional[str]:
    """The text with each of its numbers rewritten plainly ("1.250,5 min" -> "1250.5 min"), read the way the
    column is (``decimal``) or, without one, the only or usual way. None when a number does not fit the column."""
    ok = True

    def plain(m: re.Match[str]) -> str:
        nonlocal ok
        forms = number_forms(m.group(0))
        if not forms or m.group(0).isdigit():
            return m.group(0)
        mark = decimal or (POINT if POINT in forms else COMMA)
        if mark not in forms:
            ok = False
            return m.group(0)
        return format(forms[mark], "f")

    out = _NUMBER_TOKEN.sub(plain, t)
    return out if ok else None


def parse_duration(value: Any, *, unit: str = "hours", decimal: Optional[str] = None) -> DurationRead:
    """Downtime as whole minutes (half up).

    ``2 hrs``, ``90 min``, ``1h 30m``, ``1.5h``, ``45m``, ``1:30`` (h:mm) carry their own unit. A plain
    number (``2``, ``2,5``, ``0.75``) is in the column's unit (``column_unit`` of the header). Excel times
    (a fraction of a day from an h:mm cell) are read as h:mm. Negative or text values are unreadable.
    """
    if value is None:
        return DurationRead(None, "empty")
    if isinstance(value, timedelta):
        return _minutes(Decimal(value.total_seconds()) / 60, "h_mm", str(value))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _minutes(_unit(Decimal(str(value)), unit), "column_unit", str(value))
    t = clean_cell(value).lower()
    if not t or t in ("-", "--", "n/a", "na", "none", "?"):
        return DurationRead(None, "empty")
    shown, t = t, in_convention(t, decimal)
    if t is None:
        return DurationRead(None, "unreadable", f"does not fit how this column writes numbers: {shown[:40]!r}")
    if m := _HMM.match(t):
        h, mm, ss = m.groups()
        return _minutes(Decimal(int(h) * 60 + int(mm)) + Decimal(int(ss or 0)) / 60, "h_mm", t)
    if _PLAIN.match(t):
        return _minutes(_unit(Decimal(t.replace(",", ".")), unit), "column_unit", t)
    parts = _DUR_PART.findall(t)
    rest = _DUR_PART.sub("", t).replace("and", "").strip(" ,+")
    if parts and not rest:
        total = sum((Decimal(n.replace(",", ".")) * _UNIT_MIN[u] for n, u in parts), Decimal(0))
        return _minutes(total, "unit_in_cell", t)
    return DurationRead(None, "unreadable", f"not a duration: {t[:40]!r}")


def _unit(n: Decimal, unit: str) -> Decimal:
    return n * {"minutes": 1, "hours": 60, "days": 1440}.get(unit, 60)


def _minutes(m: Decimal, rule: str, raw: str) -> DurationRead:
    if m < 0:
        return DurationRead(None, "unreadable", f"negative duration: {raw[:40]!r}")
    whole = int(m.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    if whole > MAX_DOWNTIME_MINUTES:
        return DurationRead(None, "too_long", f"more than 60 days of downtime: {raw[:40]!r}")
    return DurationRead(whole, rule)


# ---- quantities --------------------------------------------------------------------------------------

_UNIT_QTY = re.compile(r"^(\(?-?\d[\d.,' \u2019]*?-?\)?)\s*(ea|each|pcs?|pieces?|units?|x|nos?|qty)?\.?$")
_NUMBER_TOKEN = re.compile(r"\d(?:[\d.,'\u2019 ]*\d)?")


@dataclass(frozen=True)
class QuantityRead:
    qty: Optional[int]
    rule: str                            # number | number_with_unit | word | empty | unreadable
    problem: Optional[str] = None


def parse_quantity(value: Any, *, decimal: Optional[str] = None) -> QuantityRead:
    """On-hand quantity: ``2``, ``2.0``, ``2 ea``, ``3 pcs``, ``two``. Blank, ``-`` and ``n/a`` are unknown
    (``None``, never zero). Fractions and negatives are unreadable."""
    if value is None:
        return QuantityRead(None, "empty")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _qty(Decimal(str(value)), "number", str(value))
    t = clean_cell(value).lower()
    if not t or t in ("-", "--", "n/a", "na", "?", "tbd"):
        return QuantityRead(None, "empty")
    if t in NUMBER_WORDS:
        return QuantityRead(NUMBER_WORDS[t], "word")
    if m := _UNIT_QTY.match(t):
        forms = number_forms(m.group(1))
        if decimal is None and len(forms) == 2:        # a count is whole: "1.250" is a thousand and more
            whole = [v for v in forms.values() if v == v.to_integral_value()]
            forms = {POINT: whole[-1] if len(whole) == 1 else forms[POINT]}
        mark = decimal or next(iter(forms), None)
        if mark in forms:
            return _qty(forms[mark], "number_with_unit" if m.group(2) else "number", t)
    return QuantityRead(None, "unreadable", f"not a quantity: {t[:40]!r}")


def _qty(n: Decimal, rule: str, raw: str) -> QuantityRead:
    if n < 0 or n != n.to_integral_value():
        return QuantityRead(None, "unreadable", f"not a whole count: {raw[:40]!r}")
    return QuantityRead(int(n), rule)


__all__ = [
    "DateRead", "DurationRead", "EXCEL_EPOCH", "MAX_DOWNTIME_MINUTES", "NUMBER_WORDS", "QuantityRead",
    "clean_cell", "column_unit", "header_key", "numeric_date_order", "parse_date", "parse_duration",
    "parse_quantity",
]
