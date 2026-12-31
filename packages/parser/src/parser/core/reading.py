"""Numbers and dates the way the plant writes them (brief 394). Every reader of a plant's file uses this module;
``apps/web/features/try/stop-log.ts`` holds the same rules in the browser, checked against the same table of examples
(``packages/parser/tests/fixtures/reading_examples.json``).

A column is read as a whole: one cell that can only be read one way (``12,50``) says how the others (``1,250``)
are meant. A column that writes both ways reads each clear cell as written. When no
cell settles it, the default is used and ``example`` names a cell that could be read both ways, so a preview can say so and offer the switch. A cell that fits neither way raises ``ValueError``; never zero.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Iterable, Optional

POINT, COMMA = ".", ","
MONTH_FIRST, DAY_FIRST = "month_first", "day_first"

_GROUP = " '\u2019\u00a0\u202f"


def _pattern(decimal: str) -> re.Pattern[str]:
    other = COMMA if decimal == POINT else POINT
    group = "[" + re.escape(other + _GROUP) + "]"
    return re.compile(rf"^(?=[0-9]|{re.escape(decimal)}[0-9])(?:[1-9][0-9]{{0,2}}(?:({group})[0-9]{{3}}(?:\1[0-9]{{3}})*)|[0-9]+)?"
                      rf"(?:{re.escape(decimal)}[0-9]*)?(?:[eE][+-]?[0-9]+)?$")


_PATTERNS = {d: _pattern(d) for d in (POINT, COMMA)}


def _signed(text: str) -> tuple[bool, str]:
    t = text.strip().replace("\u2212", "-")
    if len(t) > 2 and t.startswith("(") and t.endswith(")"):
        return True, t[1:-1].strip()
    if t.startswith(("-", "+")):
        return t[0] == "-", t[1:].strip()
    if t.endswith("-"):
        return True, t[:-1].strip()
    return False, t


def number_forms(text: str) -> dict[str, Decimal]:
    """{decimal mark: value} for every way the cell can be read. Empty when it fits neither."""
    negative, body = _signed(text)
    out: dict[str, Decimal] = {}
    if not any(c in "0123456789" for c in body):
        return out
    for decimal, pattern in _PATTERNS.items():
        if not pattern.match(body):
            continue
        plain = "".join(c for c in body if c in "0123456789eE+-" or c == decimal).replace(decimal, ".")
        value = Decimal(plain)
        out[decimal] = -value if negative and value else value
    return out


def read_number(text: str, decimal: str = POINT) -> Optional[Decimal]:
    """One cell under a known convention, or None."""
    return number_forms(text).get(decimal)


@dataclass(frozen=True)
class NumberReading:
    """How one column's numbers are read. ``source``: choice | column | mixed | hint | default."""
    decimal: str = POINT
    source: str = "default"
    example: Optional[str] = None       # a cell that reads both ways, when the column alone does not settle it

    def read(self, text: str, *, what: str = "value") -> Decimal:
        forms = number_forms(text)
        if self.decimal in forms:
            return forms[self.decimal]
        if self.source == "mixed" and len(forms) == 1:     # a column that writes both ways: nothing to guess
            return next(iter(forms.values()))
        shown = str(text).strip()[:40]
        if not forms:
            raise ValueError(f"{what} is not a number: {shown!r}")
        name = "comma" if self.decimal == COMMA else "point"
        raise ValueError(f"{what} {shown!r} does not fit this column, which is read with a decimal {name}")


_UNITS = re.compile(r"^[\s$€£]*(.*?[0-9)][.,-]?)\s*(?:%|[$€£]|[A-Za-z]{1,8}\.?)?$")


def bare(text: str) -> str:
    """A cell without its currency sign, percent sign or unit word: "$ 1.250,00" -> "1.250,00"."""
    m = _UNITS.match(text.strip())
    return m.group(1) if m else text.strip()


def number_evidence(values: Iterable[Any]) -> tuple[int, int, Optional[str]]:
    """(cells only a decimal point reads, cells only a decimal comma reads, first cell read both ways)."""
    point = comma = 0
    both: Optional[str] = None
    for v in values:
        if not isinstance(v, str):
            continue
        forms = number_forms(bare(v))
        if len(forms) == 1:
            if POINT in forms:
                point += 1
            else:
                comma += 1
        elif len(forms) == 2 and forms[POINT] != forms[COMMA] and both is None:
            both = bare(v)
    return point, comma, both


def decide_numbers(values: Iterable[Any], *, choice: Optional[str] = None,
                   hint: Optional[str] = None) -> NumberReading:
    """Read the whole column first. ``choice`` is what a person picked; ``hint`` is what the rest of the file
    says (another column, a semicolon delimiter), used only when the column itself says nothing."""
    point, comma, both = number_evidence(values)
    fallback = hint or POINT
    if point and comma:
        source, decimal = "mixed", COMMA if comma > point else POINT if point > comma else fallback
        example = both
    elif point or comma:
        source, decimal, example = "column", POINT if point else COMMA, None
    else:
        source, decimal, example = ("hint" if hint else "default"), fallback, both
    if choice in (POINT, COMMA):
        return NumberReading(choice, "choice", both if not (point or comma) or (point and comma) else None)
    return NumberReading(decimal, source, example)


def file_hint(columns: Iterable[Iterable[Any]]) -> Optional[str]:
    """What the file's columns say together, when they agree."""
    point = comma = 0
    for values in columns:
        p, c, _ = number_evidence(values)
        point, comma = point + p, comma + c
    return COMMA if comma and not point else POINT if point and not comma else None


# ---- dates ------------------------------------------------------------------------------------

_DATE = re.compile(r"^([0-9]{1,2})([/.\-])([0-9]{1,2})\2([0-9]{4}|[0-9]{2})"
                   r"(?:(?:[ T]+|, *)([0-9]{1,2}):([0-9]{2})(?::([0-9]{2})(?:\.([0-9]+))?)?"
                   r"(?:\s*([AaPp])\.?[Mm]\.?)?)?$")


@dataclass(frozen=True)
class DateReading:
    """How one column writes a/b/year. ``source``: choice | column | mixed | default."""
    order: str = MONTH_FIRST
    source: str = "default"
    example: Optional[str] = None


def date_evidence(values: Iterable[Any]) -> tuple[bool, bool, Optional[str]]:
    """(some cell needs day first, some needs month first, first cell that reads both ways)."""
    day = month = False
    both: Optional[str] = None
    for v in values:
        m = _DATE.match(v.strip()) if isinstance(v, str) else None
        if not m:
            continue
        a, b = int(m.group(1)), int(m.group(3))
        day |= a > 12 >= b
        month |= b > 12 >= a
        if both is None and a != b and 1 <= a <= 12 and 1 <= b <= 12:
            both = v.strip()
    return day, month, both


def decide_dates(values: Iterable[Any], *, choice: Optional[str] = None,
                 default: str = MONTH_FIRST) -> DateReading:
    """The column decides when it can. Otherwise dotted dates are day first and the rest follow ``default``."""
    day, month, both = date_evidence(values)
    fallback = DAY_FIRST if both and "." in both.split()[0] else default
    if choice in (MONTH_FIRST, DAY_FIRST):
        return DateReading(choice, "choice", both if day == month else None)
    if day and not month:
        return DateReading(DAY_FIRST, "column")
    if month and not day:
        return DateReading(MONTH_FIRST, "column")
    return DateReading(fallback, "mixed" if day else "default", both)


def read_numeric_date(text: str, order: str) -> Optional[datetime]:
    """``a/b/year`` (also dotted or dashed) with an optional time, as a naive datetime. None when the text is not
    of that shape; ValueError when it is but names no real day or time in that order."""
    m = _DATE.match(text.strip())
    if not m:
        return None
    a, _, b, y, hh, mm, ss, frac, ampm = m.groups()
    day, month = (int(a), int(b)) if order == DAY_FIRST else (int(b), int(a))
    year = int(y) + (2000 if len(y) == 2 else 0)
    hour = int(hh or 0)
    if ampm:
        if not 1 <= hour <= 12:
            raise ValueError("hour")
        hour = hour % 12 + (12 if ampm.lower() == "p" else 0)
    return datetime(year, month, day, hour, int(mm or 0), int(ss or 0), int((frac or "0")[:6].ljust(6, "0")))


# ---- what a preview says -----------------------------------------------------------------------


@dataclass(frozen=True)
class ColumnNote:
    """One column a person should look at: ``example`` reads as ``value``, and the switch would make it ``other``."""
    column: str
    kind: str                           # number | date
    chosen: str                         # "." | "," | month_first | day_first
    source: str
    example: str
    value: str                          # a plain number ("1250", "1.25") or an ISO date
    other: str


def number_note(column: str, reading: NumberReading) -> Optional[ColumnNote]:
    if reading.example is None:
        return None
    forms = number_forms(reading.example)
    flip = COMMA if reading.decimal == POINT else POINT
    return ColumnNote(column, "number", reading.decimal, reading.source, reading.example,
                      format(forms[reading.decimal].normalize(), "f"), format(forms[flip].normalize(), "f"))


def date_note(column: str, reading: DateReading) -> Optional[ColumnNote]:
    if reading.example is None:
        return None
    flip = DAY_FIRST if reading.order == MONTH_FIRST else MONTH_FIRST
    try:
        value = read_numeric_date(reading.example, reading.order)
        other = read_numeric_date(reading.example, flip)
    except ValueError:
        return None
    if value is None or other is None:
        return None
    return ColumnNote(column, "date", reading.order, reading.source, reading.example,
                      value.date().isoformat(), other.date().isoformat())


__all__ = ["ColumnNote", "bare", "date_note", "number_note", "COMMA", "DAY_FIRST", "MONTH_FIRST", "POINT", "DateReading", "NumberReading", "date_evidence",
           "decide_dates", "decide_numbers", "file_hint", "number_evidence", "number_forms", "read_number",
           "read_numeric_date"]
