"""The right number on the right label (brief 354). One guard for every place a model writes numbers for people.

Fixed rules, no model, no network. Each number in a sentence is read as a claim: what the sentence calls it
(``availability``), whose it is (a machine), when (this week, last week, Wednesday) and which way it moved. The
claim is compared with what the source holds. A source is a tool result (field names say what a number is) or
a fact written by fixed rules (the same reader says what its text calls each number).

* A KPI or percentage must be called by its own name, in English or Spanish. An unknown name is not shown.
* A number of one machine, or one period, is never given to another. A line figure is not a machine's.
* "Up" and "down" must agree with the figures the rules hold. If they do not say, the sentence is not shown.
* A total the model worked out is recomputed from the rows, or the sentence is not shown.

``Sources.check`` returns why a sentence may not be shown, or None. ``Sources.rows`` gives the figures as a
plain table with their sources, so a person still gets them when a sentence is dropped. It only refuses:
whether a number exists in a source at all stays with each feature's own check.

One ``Sources`` per request. It keeps no global state, so one company's figures never meet another's.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable, Optional, Sequence

from rules.kpi_library import get_def

# ---- the label table ----------------------------------------------------------------------

#: metric -> (name shown in the table, KPI library key, other English and Spanish ways of calling it).
#: Order matters: at one position the first row that matches wins, so longer phrases come first.
LABELS: tuple[tuple[str, str, Optional[str], str], ...] = (
    ("share", "Share of downtime", None,
     r"share|of (?:the )?(?:total )?(?:unplanned )?downtime|del (?:tiempo muerto|tiempo de paro)"),
    ("attainment", "Share of plan", None,
     r"attainment|cumplimiento|of(?: the)?(?= (?:[\d,]+ )?(?:units? )?plan(?:ned)?\b)|planned(?=\s*\()"
     r"|of plan\b|del plan"),
    ("oee", "OEE", "oee", r"overall equipment effectiveness|efectividad total(?: del equipo)?"),
    ("availability", "Availability", "availability", r"uptime|disponibilidad"),
    ("performance", "Performance", "performance", r"rendimiento|desempeño"),
    ("quality", "Quality", "quality_rate", r"quality|yield|(?:tasa de )?calidad"),
    ("scrap", "Scrap", "scrap_pct", r"scrapped|scrap rate|of (?:the )?output|rejects?|merma|desperdicio|chatarra"
                                    r"|rechazos?"),
    ("downtime", "Unplanned downtime", None,
     r"(?:unplanned )?down ?time|tiempo (?:muerto|de inactividad|de paro)"),
    ("cpk", "Cpk", "cpk", r""),
    ("good", "Good units", None, r"good (?:output|count|production)"),
    ("risk", "Risk score", None, r"risk(?: score)?|(?:puntaje de )?riesgo"),
    ("last_value", "Last value", None, r"last (?:value|reading)|último valor"),
    ("peak", "Peak", None, r"peak(?:ed)?|pico"),
    ("limit", "Limit", None, r"(?:upper |lower )?(?:spec(?:ification)? )?limit|límite|usl|lsl"),
    ("open_now", "Open now", None, r"(?:still )?open now|still open|abiertos? ahora"),
    ("opened", "Incidents opened", None, r"opened"),
    ("resolved", "Incidents resolved", None, r"resolved|resueltos?"),
    ("overdue", "Overdue", None, r"overdue|vencid[oa]s?"),
    ("due", "Due today", None, r"due today"),
    ("cost", "One-time cost", None, r"one[- ]time cost|costs?|costo|coste"),
    ("benefit", "Benefit", None, r"sav(?:es?|ings?)|benefit|net\b|ahorr\w+|beneficio"),
)
_UNIT_NAMES = {"minutes": ("Minutes", " min"), "hours": ("Hours", " h"), "stops": ("Stops", ""),
               "months": ("Payback months", ""), "points": ("Change", " points"), "on_shelf": ("On the shelf", ""),
               "good": ("Good units", ""), "planned_units": ("Planned units", ""), "scrap_units": ("Scrap units", "")}
NAMES = {**{m: name for m, name, _, _ in LABELS}, **{m: n for m, (n, _) in _UNIT_NAMES.items()}}


def _label_rx() -> re.Pattern:
    parts = []
    for metric, _, key, extra in LABELS:
        d = get_def(key) if key else None
        words = [re.escape(d.name)] if d else []
        if extra:
            words.append(extra)
        parts.append(rf"(?P<{metric}>(?<![\w-])(?:{'|'.join(words)})(?![\w-]))")
    return re.compile("|".join(parts), re.IGNORECASE)


_LABEL = _label_rx()

#: a unit written right after a number
_UNITS: tuple[tuple[str, str], ...] = (
    ("points", r"(?:percentage )?(?:points?|pts)\b|puntos?\b"),
    ("minutes", r"min(?:ute)?s?\b|minutos?\b"),
    ("hours", r"(?:h|hrs?|hours?|horas?)\b"),
    ("months", r"months?\b|meses\b"),
    ("scrap_units", r"(?:units? )?(?:scrap(?:ped)?|of scrap)\b"),
    ("good", r"good(?: (?:units?|bottles?|parts?))?\b|(?:unidades|piezas) buenas\b"),
    ("planned_units", r"(?:units? )?(?:planned|planeadas?)\b"),
    ("on_shelf", r"(?:exact )?(?:spares? )?(?:on (?:the )?(?:shelf|hand)|in stock|en (?:existencia|almacén))\b"
                 r"|exact spares?\b"),
    ("stops", r"(?:(?!(?:and|or|of|in|y|de|en)\b)[^\W\d]+ ){0,2}?(?:stops?|paradas?|paros?)\b"),
)
_UNIT = re.compile(r"\s?(?:" + "|".join(f"(?P<{m}>{rx})" for m, rx in _UNITS) + ")", re.IGNORECASE)

#: a measured unit written after a number: 40 min is not 40 bar
_SYMBOL = re.compile(r"\s?(bar|psi|kpa|mpa|n·m|nm|kw|kv|v|amps?|°c|°f|mm|cm|rpm|hz|kg|m/min)(?![\w/·])", re.IGNORECASE)
_COUNTED = frozenset({"minutes", "downtime", "hours", "stops", "months", "on_shelf", "good", "planned_units",
                      "scrap_units", "risk", "opened", "resolved", "open_now", "overdue", "due"})

#: metrics that are rates: only their own name will do
KPI = frozenset({"oee", "availability", "performance", "quality", "scrap", "attainment", "share"})
_MOVES = frozenset({"oee", "availability", "performance", "quality", "scrap", "downtime"})
_LOWER_IS_BETTER = frozenset({"scrap", "downtime"})
_COMPATIBLE = {"minutes": {"minutes", "downtime"}, "downtime": {"downtime", "minutes"},
               "scrap": {"scrap", "scrap_units"}, "scrap_units": {"scrap_units", "scrap"}}

#: tool-result field -> metric
_FIELDS = {
    "oee_pct": "oee", "availability_pct": "availability", "performance_pct": "performance",
    "quality_pct": "quality", "share_pct": "share", "minutes": "minutes", "downtime_minutes": "minutes",
    "unplanned_minutes": "downtime", "unplanned_downtime_minutes": "downtime", "planned_downtime_minutes": "minutes",
    "planned_production_minutes": "minutes", "good_count": "good", "scrap_count": "scrap_units",
    "stops": "stops", "unplanned_count": "stops", "qty_on_shelf": "on_shelf", "qty_on_hand": "on_shelf",
    "qty_available": "on_shelf", "stock_qty": "on_shelf", "risk_score": "risk", "cpk": "cpk",
    "last_value": "last_value", "peak": "peak", "limit": "limit", "lsl": "limit", "usl": "limit",
    "payback_months": "months", "one_time_cost": "cost", "weekly_benefit": "benefit", "annual_benefit": "benefit",
    "net_3yr": "benefit", "recovered_minutes_per_week": "minutes",
}
#: counted across a whole window, so already a total
_TOTAL_FIELDS = {"unplanned_minutes", "unplanned_downtime_minutes", "planned_downtime_minutes",
                 "planned_production_minutes", "unplanned_count", "count", "total_count", "good_count", "scrap_count",
                 "recovered_minutes_per_week"}

# ---- text ---------------------------------------------------------------------------------

_NUM = re.compile(r"(?<![\d.,])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?!\d)|(?<![\d.,])\d+(?:\.\d+)?")
_DECIMAL_COMMA = re.compile(r"(?<![\d,.])(\d+),(\d{1,2})(?![\d,]|\.\d)")
_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?)?"
                    r"|(?<![\d:])\d{1,2}:\d{2}(?::\d{2})?(?![\d:])")
#: codes and names with digits in them (E-415, 22F-D013N104, Filler_Line3, A-01-02), and ordinals
_CODE = re.compile(r"(?<![\w-])(?=[\w./-]*[^\W\d])(?=[\w./-]*\d)\w+(?:[-./]\w+)*"
                   r"|\b\d+(?:-\d+){2,}\b|\[[^\]]*\]"
                   r"|\b(?:top loss|rule|shift|line|page|slot|step|no\.|turno|línea|pérdida)\s?#?\d+\b|\bp\.\s?\d+\b",
                   re.IGNORECASE)
#: figures of speech with digits in them: "100% check", "24/7", "5 why"
_IDIOM = re.compile(r"\b100\s?%(?=\s+(?:check|inspect\w*|inspecci[oó]n|control))|\b24/7\b|\b5[- ]?whys?\b", re.IGNORECASE)
_PERCENT = re.compile(r"\s?(?:%|percent\b|per cent\b|por ciento\b)", re.IGNORECASE)
_MONEY_BEFORE = re.compile(r"(?:[$€£]|\b(?:usd|eur|gbp))\s?$", re.IGNORECASE)
_MONEY_AFTER = re.compile(r"\s?([km])?\s?(dollars|euros|pounds|usd|eur|gbp)\b|([km])\b", re.IGNORECASE)

_CLAUSE = re.compile(r"[;!?]|\.(?=\s|$)|,(?=\s)|\s(?:but|while|whereas|although|against|versus|vs\.?|"
                     r"compared (?:with|to)|pero|mientras|frente al?|contra)\s", re.IGNORECASE)
_SEGMENT = re.compile(_CLAUSE.pattern + r"|\(|\s(?:and|y|with|after|because|than|con|porque|que)\s", re.IGNORECASE)
#: "At 95.1%, availability ...": the name comes after the figure
_AHEAD = re.compile(r"\s*(?:at|with|con|a|al)\s+", re.IGNORECASE)
_TIGHT = re.compile(r"(?:\s|[:=(~]|\b(?:was|is|are|were|of|at|to|stood|about|around|just|only|score|rate|the|a|"
                    r"de|del|fue|es|era|fueron|en|el|la|un|una|to about|fell|rose|dropped|went|down|up|bajó|subió|"
                    r"cayó|value|now)\b)*", re.IGNORECASE)
_SUFFIX = re.compile(r"\s*(?:(?:of|de|in|en)\s+)?(?:(?:the|la|el)\s+)?", re.IGNORECASE)
_LIST_JOIN = re.compile(r"\s*(?:,|and|y|&|/|,\s*and)\s*", re.IGNORECASE)

_PERIOD = re.compile(
    r"(?P<this>\bthis (?:week|shift)\b|\b(?:esta semana|este turno)\b)"
    r"|(?P<lastweek>\b(?:last|previous|prior) week(?:'s)?\b|\bthe week before\b|\bsemana (?:pasada|anterior|previa)\b)"
    r"|(?P<prev>\bthe (?:day|shift|period) before\b|\bthe previous (?:day|period|shift)\b|\bpreviously\b"
    r"|\b(?:el )?(?:día|turno|periodo) anterior\b)"
    r"|(?P<today>\btoday\b|\bhoy\b)|(?P<yesterday>\byesterday\b|\bayer\b)"
    r"|(?P<monday>\bmonday\b|\blunes\b)|(?P<tuesday>\btuesday\b|\bmartes\b)"
    r"|(?P<wednesday>\bwednesday\b|\bmiércoles\b)|(?P<thursday>\bthursday\b|\bjueves\b)"
    r"|(?P<friday>\bfriday\b|\bviernes\b)|(?P<saturday>\bsaturday\b|\bsábado\b)|(?P<sunday>\bsunday\b|\bdomingo\b)",
    re.IGNORECASE)
_SHIFT = re.compile(r"\b(?:[Ss]hift|[Tt]urno) ([A-Z0-9])\b|\b([A-Z]) [Ss]hift\b")
#: how the fixed-rule fact writers name a machine or line (shift report, digest)
_NAMED = tuple(re.compile(rx) for rx in (
    r"Top loss(?: \d+)?: ([^,·]+?)\s*[,·]", r"^\d{2}:\d{2} ([^:]+):",
    r"(?:SPC flag|Out of spec) at \d{2}:\d{2}: ([^,]+),", r"^Most (?:unplanned downtime|incidents opened): ([^,]+),",
    r"^([^:]{2,60}): (?:Output|OEE|Unplanned downtime|Incidents|Critical faults|Voice|No production)"))
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_NIGHT = re.compile(r"\bnight\b|\bnoche\b", re.IGNORECASE)

_UP = r"up|soar\w*|jump(?:ed|s)?|grew|creció|rose|risen|ris(?:es|ing)|increas\w+|climb\w+|higher|gain(?:ed|s)?|subió|sube|aument\w+|más alt[oa]"
_DOWN = (r"down(?! ?time)|slip(?:ped|ping|s)?|slid|sank|plung\w*|descend\w*|descendió|fell|fallen|fall(?:s|ing)|dropp?(?:ed|s|ing)?|declin\w+|decreas\w+|lower|lost|bajó|baja(?:ron)?|"
         r"cayó|disminu\w+|más baj[oa]")
_BETTER = r"improv\w+|better|mejor[óa]\w*"
_WORSE = r"wors\w+|empeor\w+|peor"
_DIRECTION = re.compile(rf"\b(?:(?P<up>{_UP})|(?P<down>{_DOWN})|(?P<better>{_BETTER})|(?P<worse>{_WORSE}))(?![\w-])",
                        re.IGNORECASE)
_TOTAL = re.compile(r"\b(?:total(?:ling|ing|ed|s)?|combined|altogether|in all|together|en total|sumad[oa]s?)\b",
                    re.IGNORECASE)


@dataclass(frozen=True)
class Mention:
    """One number as a sentence presents it."""
    raw: str
    value: float
    metric: Optional[str]
    percent: bool = False
    money: bool = False
    sign: int = 0
    machine: Optional[str] = None
    period: Optional[str] = None
    night: bool = False
    total: bool = False
    shift: Optional[str] = None
    symbol: Optional[str] = None


@dataclass(frozen=True)
class Fact:
    """One number a source holds."""
    value: float
    metric: Optional[str]
    source: str
    percent: bool = False
    field: str = ""
    machine: Optional[str] = None
    slot: Optional[str] = None                          # current | previous
    window: Optional[tuple[date, date]] = None          # first and last day, inclusive
    row: bool = False                                   # one row of a list, so a total of rows can be recomputed
    shift: Optional[str] = None
    symbol: Optional[str] = None
    what: Optional[str] = None                          # the stop reason, part or parameter the record is about


@dataclass(frozen=True)
class Row:
    """A figure for the plain table shown when a sentence is dropped."""
    label: str
    value: str
    source: str
    machine: Optional[str] = None
    period: Optional[str] = None

    def text(self) -> str:
        head = " · ".join(x for x in (self.label, self.machine, self.period) if x)
        return f"{head}: {self.value}" if head else self.value

    def as_dict(self) -> dict[str, Any]:
        return {"label": self.label, "value": self.value, "source": self.source, "machine": self.machine,
                "period": self.period, "text": self.text()}


def normalize(text: str) -> str:
    """A decimal comma ("95,1 %") reads as a point, so Spanish figures are one number."""
    return _DECIMAL_COMMA.sub(r"\1.\2", text or "")


def number_matches(raw: str, value: float, have: float) -> bool:
    """``have`` rounded to the precision of ``value`` as written."""
    plain = raw.replace(",", "")
    decimals = len(plain.split(".", 1)[1]) if "." in plain else 0
    return abs(have - value) <= 0.5 * 10 ** (-decimals) + 1e-9


def names_in(texts: Iterable[str]) -> list[str]:
    """Machine and line names in facts written by fixed rules."""
    return list(dict.fromkeys(m.group(1).strip() for t in texts for rx in _NAMED for m in rx.finditer(t or "")))


def _aliases(names: Iterable[str]) -> list[tuple[str, re.Pattern]]:
    """(name, how a sentence may call it): the full name, without a bracketed model, and a first word only one
    machine has."""
    full = [n for n in dict.fromkeys(names) if n and len(n.strip()) > 1]
    firsts: dict[str, list[str]] = {}
    for n in full:
        firsts.setdefault(n.split()[0].casefold(), []).append(n)
    out = []
    for n in full:
        ways = {n, re.sub(r"\s*\(.*?\)", "", n).strip()}
        first = n.split()[0]
        if len(first) >= 5 and len(firsts[first.casefold()]) == 1 and first.isalpha() \
                and first.casefold() not in ("line", "cell", "station", "press", "robot", "machine"):
            ways.add(first)
        alt = "|".join(re.escape(w) for w in sorted(ways, key=len, reverse=True) if w)
        out.append((n, re.compile(rf"(?<!\w)(?:{alt})(?!\w)", re.IGNORECASE)))
    return out


def _spans(rx: re.Pattern, text: str) -> list[tuple[int, int]]:
    spans, start = [], 0
    for m in rx.finditer(text):
        spans.append((start, m.start()))
        start = m.end()
    spans.append((start, len(text)))
    return spans


def _within(pos: int, spans: Sequence[tuple[int, int]]) -> tuple[int, int]:
    for a, b in spans:
        if a <= pos <= b:
            return a, b
    return spans[-1]


def _context(pos: int, found: list[tuple[int, str]], segments: Sequence[tuple[int, int]],
             numbers: Sequence[int], clauses: Sequence[tuple[int, int]] = ()) -> Optional[str]:
    """The machine, shift or period a number belongs to: the one in its own segment, else the last one before
    it, else one named afterwards (in the same clause, when ``clauses`` are given) that no other number has a
    claim to."""
    a, b = _within(pos, segments)
    here = [(abs(p - pos), v) for p, v in found if a <= p < b]
    if here:
        return min(here)[1]
    before = [v for p, v in found if p < pos]
    if before:
        return before[-1]
    lo, hi = _within(pos, clauses) if clauses else (0, math.inf)
    for p, v in found:
        if not lo <= p < hi:
            continue
        a, b = _within(p, segments)
        if not any(a <= n < b for n in numbers):
            return v
    return None


class _Sentence:
    """A sentence with names, codes, dates and clock times blanked out, so only figures are left."""

    def __init__(self, text: str, names: Sequence[tuple[str, re.Pattern]], others: Sequence[re.Pattern] = ()) -> None:
        self.text = normalize(text)
        masked = list(self.text)

        def blank(a: int, b: int) -> None:
            masked[a:b] = "\x00" * (b - a)

        self.machines: list[tuple[int, str]] = []
        for rx in others:                                   # line and plant names hold digits too
            for m in rx.finditer(self.text):
                blank(*m.span())
        for name, rx in names:
            for m in rx.finditer("".join(masked)):
                self.machines.append((m.start(), name))
                blank(*m.span())
        for rx in (_IDIOM, _STAMP, _CODE):
            for m in rx.finditer("".join(masked)):
                blank(*m.span())
        self.masked = "".join(masked)
        self.machines.sort()
        self.shifts = [(m.start(), m.group(1) or m.group(2)) for m in _SHIFT.finditer(self.text)]
        self.periods = [(m.start(), m.lastgroup) for m in _PERIOD.finditer(self.text)]
        self.segments = _spans(_SEGMENT, self.masked)
        self.clauses = _spans(_CLAUSE, self.masked)
        self.labels = [(m.start(), m.end(), m.lastgroup) for m in _LABEL.finditer(self.text)
                       if "\x00" not in self.masked[m.start():m.end()]]

    def mentions(self) -> list[Mention]:
        t = self.masked
        nums = list(_NUM.finditer(t))
        starts = [n.start() for n in nums]
        listed = self._listed(nums)
        out: list[Mention] = []
        carried: Optional[str] = None                        # the last KPI named, for "62% now, 70% before"
        carried_end = 0
        for i, m in enumerate(nums):
            raw, end = m.group(0), m.end()
            value = float(raw.replace(",", ""))
            pct = _PERCENT.match(t, end)
            after = pct.end() if pct else end
            money = bool(_MONEY_BEFORE.search(t[:m.start()]))
            tail = _MONEY_AFTER.match(t, end)
            if tail and (money or tail.group(2)):
                money, after = True, tail.end()
            if money:
                value *= {"k": 1e3, "m": 1e6}.get((tail.group(1) or tail.group(3) or "").lower(), 1.0) if tail else 1.0
            unit = None if pct or money else _UNIT.match(t, end)
            unit_name = unit.lastgroup if unit else None
            symbol = None if pct or money or unit else _SYMBOL.match(t, end)
            lo, hi = _within(m.start(), self.clauses)
            prev_end = max([n.end() for n in nums[:i] if n.end() > lo], default=lo)
            before = [x for x in self.labels if x[0] >= prev_end and x[1] <= m.start()]
            tight = before[-1][2] if before and _TIGHT.fullmatch(t, before[-1][1], m.start()) else None
            gap = _SUFFIX.match(t, after).end()
            suffix = next((x[2] for x in self.labels if x[0] in (after, gap) or x[0] == after + 1), None)
            loose = before[-1][2] if before else None
            sign = 1 if t[:m.start()].endswith("+") else -1 if re.search(r"(?:^|\s|\()[-−]$", t[:m.start()]) else 0

            metric: Optional[str]
            if i in listed:
                metric = listed[i]
            elif unit_name and unit_name != "points":
                metric = unit_name
            elif money:
                metric = next((x for x in (tight, suffix, loose) if x in ("cost", "benefit")), None)
            elif tight:
                metric = tight
            elif pct and m.start() and re.search(r"(?:min|stops?)\s*\($", t[:m.start()]):
                metric = "share"
            elif suffix:
                metric = suffix
            elif loose:
                metric = loose
            elif out and re.fullmatch(r"\s*(?:to|a)\s+", t[nums[i - 1].end():m.start()]):
                metric = out[-1].metric
            elif (pct or unit_name == "points") and carried:
                metric = carried
            elif pct and _AHEAD.fullmatch(t, lo, m.start()) and after >= hi:
                metric = next((x[2] for x in self.labels if x[0] > hi), None)
            else:
                metric = None
            if metric in ("attainment", "share") and not pct:    # "3600 of 4000 planned" counts units, not a rate
                metric = None
            if unit_name == "points" and metric is None:
                metric = next((x[2] for x in reversed(self.labels) if x[0] < m.start() and x[2] in _MOVES), None)
            if unit_name == "points":
                metric = f"points:{metric or ''}"
            if metric in KPI:
                carried, carried_end = metric, end
            elif metric and end > carried_end and not metric.startswith("points"):
                carried = None
            out.append(Mention(
                raw=raw, value=value, symbol=symbol.group(1).lower() if symbol else None, metric=metric, percent=bool(pct), money=money, sign=sign,
                machine=_context(m.start(), self.machines, self.segments, starts, self.clauses),
                # a change runs from one period to another, so it is not either one's
                period=None if unit_name == "points" else _context(m.start(), self.periods, self.segments, starts,
                                                                       self.clauses),
                night=bool(_NIGHT.search(self.text)),
                shift=_context(m.start(), self.shifts, self.segments, starts),
                total=bool(_TOTAL.search(self.text[slice(*_within(m.start(), self.clauses))]))))
        return out

    def _listed(self, nums: list[re.Match]) -> dict[int, str]:
        """"Availability and quality were 95.1% and 98.1%": labels and numbers pair in order."""
        out: dict[int, str] = {}
        t = self.masked

        def joined(a: int, b: int) -> bool:
            return bool(_LIST_JOIN.fullmatch(t, a, b))

        for k in (3, 2):
            for i in range(len(self.labels) - k + 1):
                group = self.labels[i:i + k]
                if not all(joined(group[j][1], group[j + 1][0]) for j in range(k - 1)):
                    continue
                first = next((n for n, m in enumerate(nums) if m.start() >= group[-1][1]), None)
                if first is None or first + k > len(nums) or first in out \
                        or not _TIGHT.fullmatch(t, group[-1][1], nums[first].start()):
                    continue
                run = nums[first:first + k]
                if all(joined(_pct_end(t, run[j]), run[j + 1].start()) for j in range(k - 1)):
                    out.update({first + j: group[j][2] for j in range(k)})
        return out

    def directions(self) -> list[tuple[str, int]]:
        """(metric, +1 or -1) for each "up" or "down" said about a metric."""
        out = []
        for d in _DIRECTION.finditer(self.masked):
            a, b = _within(d.start(), self.segments)
            near = [(d.start() - e if e <= d.start() else s - d.end(), metric)
                    for s, e, metric in self.labels if a <= s < b and metric in _MOVES]
            near = [x for x in near if 0 <= x[0] <= 30]
            if not near:
                continue
            metric = min(near)[1]
            way = d.lastgroup
            if way in ("better", "worse"):
                up = (way == "better") != (metric in _LOWER_IS_BETTER)
            else:
                up = way == "up"
            out.append((metric, 1 if up else -1))
        return out


def _pct_end(text: str, m: re.Match) -> int:
    p = _PERCENT.match(text, m.end())
    return p.end() if p else m.end()


def _day(v: Any) -> Optional[date]:
    if not isinstance(v, str):
        return None
    try:
        return date.fromisoformat(v[:10])
    except ValueError:
        return None


class Sources:
    """What one request's sources hold. ``names`` are the machines a sentence may name; ``others`` are line and
    plant names (masked, never a machine)."""

    def __init__(self, names: Iterable[str] = (), *, others: Iterable[str] = (),
                 now: Optional[datetime] = None) -> None:
        self.names = _aliases(names)
        self.others = [re.compile(re.escape(o), re.IGNORECASE) for o in others if o]
        self.today = (now or datetime.now(timezone.utc)).date()
        self.facts: list[Fact] = []
        self.texts: dict[str, str] = {}
        self.stated: set[tuple[str, int, str]] = set()      # (metric, which way, source) a fact's own words say

    # ---- filling ----------------------------------------------------------------------

    def add_text(self, source: str, text: str, *, machine: Optional[str] = None, slot: Optional[str] = None,
                 window: Optional[tuple[date, date]] = None, shift: Optional[str] = None) -> None:
        """A fact written by fixed rules (or read from a document): the same reader says what each number is."""
        said_text = _Sentence(text, self.names, self.others)
        self.stated.update((metric, way, source) for metric, way in said_text.directions())
        downtime = "downtime" in said_text.text.lower()
        for m in said_text.mentions():
            said = "previous" if m.period in ("lastweek", "prev", "yesterday") else None
            self.facts.append(Fact(m.value, m.metric, source, m.percent, "", m.machine or machine, said or slot,
                                   window, m.metric in ("minutes", "stops") and not downtime, m.shift or shift,
                                   m.symbol))

    def add_fact(self, source: str, text: str, **kw: Any) -> None:
        """``add_text`` for a whole fact, kept so the table can quote it."""
        self.texts[source] = f"{self.texts[source]}; {text}" if source in self.texts else text
        self.add_text(source, text, **kw)

    def add_data(self, data: Any, source: Optional[str] = None) -> None:
        """A tool result. ``source_id`` in a record names its source; ``source`` is used where there is none."""
        top = data.get("window") if isinstance(data, dict) else None
        window = None
        if isinstance(top, dict) and _day(top.get("start")) and _day(top.get("end")):
            start, end = _day(top["start"]), datetime.fromisoformat(str(top["end"]).replace("Z", "+00:00"))
            window = (start, max(start, (end - timedelta(seconds=1)).date()))
        self._walk(data, source, window, "current", None, None, False)

    def _walk(self, node: Any, source: Optional[str], window: Optional[tuple[date, date]], slot: Optional[str],
              machine: Optional[str], shift: Optional[str], row: bool) -> None:
        if isinstance(node, list):
            for v in node:
                self._walk(v, source, window, slot, machine, shift, True)
            return
        if not isinstance(node, dict):
            return
        source = node["source_id"] if isinstance(node.get("source_id"), str) else source
        machine = node["machine"] if isinstance(node.get("machine"), str) else machine
        shift = str(node["shift"]) if isinstance(node.get("shift"), str) else shift
        what = next((str(node[k]) for k in ("reason_text", "reason_code", "catalog_number", "parameter")
                     if node.get(k)), None)
        day = _day(node.get("day")) or _day(node.get("start")) or _day(node.get("occurred_at")) \
            or _day(node.get("opened_at"))
        if day:
            window = (day, day)
        for k, v in node.items():
            if k == "formula":                               # how a figure was worked out, not a figure
                continue
            if k == "previous" and window and isinstance(v, dict):
                days = (window[1] - window[0]).days + 1
                self._walk(v, source, (window[0] - timedelta(days=days), window[0] - timedelta(days=1)),
                           "previous", machine, shift, row)
            elif k == "change_points" and isinstance(v, dict):
                for name, x in v.items():
                    if name in _MOVES and isinstance(x, (int, float)):
                        for sid in {source, self._current_id(node)} - {None}:
                            self.facts.append(Fact(float(x), f"points:{name}", sid, field=f"change_points.{name}",
                                                   slot="current", window=window))
            elif isinstance(v, (dict, list)) and not (k in _FIELDS and source is not None):
                self._walk(v, source, window, slot, machine, shift, row)
            elif source is None or isinstance(v, bool) or v is None:
                continue
            elif isinstance(v, (int, float)):
                if math.isfinite(v):
                    metric = _FIELDS.get(k) or ("stops" if k == "count" and "events" in node else None)
                    self.facts.append(Fact(float(v), metric, source, k.endswith("_pct"), k, machine, slot, window,
                                           row, shift, what=what))
            elif isinstance(v, str):
                if k not in ("source_id", "machine", "machine_id", "shift", "start", "end", "day", "lifecycle_source",
                             "source", "formula", "href"):
                    self.add_text(source, v, machine=machine, slot=slot, window=window, shift=shift)
            elif isinstance(v, dict):                        # {"low": .., "high": ..}
                for x in v.values():
                    if isinstance(x, (int, float)) and not isinstance(x, bool):
                        self.facts.append(Fact(float(x), _FIELDS[k], source, False, k, machine, slot, window, row,
                                               shift, what=what))

    @staticmethod
    def _current_id(node: dict) -> str:
        cur = node.get("current")
        return cur.get("source_id", "") if isinstance(cur, dict) else ""

    # ---- checking ---------------------------------------------------------------------

    def check(self, sentence: str, cited: Optional[Iterable[str]] = None) -> Optional[str]:
        """Why ``sentence`` may not be shown, against the ``cited`` sources (None: all of them)."""
        keep = None if cited is None else set(cited)
        pool = [f for f in self.facts if keep is None or f.source in keep]
        s = _Sentence(sentence, self.names, self.others)
        mentions = s.mentions()
        for i, m in enumerate(mentions):
            why = self._check_one(m, pool)
            if why:
                return why
            # "from 70% to 62%": the first is the earlier figure
            if i and m.metric in _MOVES and m.metric == mentions[i - 1].metric and re.search(
                    rf"\b(?:from|de)\s+{re.escape(mentions[i - 1].raw)}\s?%?\s+(?:to|a)\s+{re.escape(m.raw)}",
                    s.text, re.IGNORECASE):
                before = self._values(m.metric, "previous", pool) or self._values(m.metric, "previous", self.facts)
                if before and not any(number_matches(mentions[i - 1].raw, mentions[i - 1].value, x) for x in before):
                    return f"{mentions[i - 1].raw} is not the earlier {NAMES.get(m.metric, m.metric).lower()}"
        for metric, way in s.directions():
            truth = self._direction(metric, pool)
            if truth is None:
                truth = self._direction(metric, self.facts)
            if truth != way:
                name = NAMES.get(metric, metric).lower()
                return (f"says {name} went {'up' if way > 0 else 'down'} but it did not" if truth is not None else
                        f"says which way {name} moved and the sources do not")
        return None

    def check_claim(self, claim: Any, sentence: str, cited: Iterable[str]) -> Optional[str]:
        """A claim the model made about one number: {value, source, field, machine, period}. The field is looked
        up in the source; the model's word is never taken for it."""
        if not isinstance(claim, dict):
            return "a claim that is not an object"
        value, source, name = claim.get("value"), claim.get("source"), str(claim.get("field") or "")
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return "a claim with no number"
        if source not in set(cited):
            return "a claim from a source the line does not cite"
        found = [f for f in self.facts if f.source == source and f.field == name]
        found = [f for f in found if number_matches(str(value), abs(float(value)), abs(f.value))]
        if not found:
            return f"claims {value} is {name[:40]} of {source}, which the source does not say"
        machine, period = str(claim.get("machine") or "").casefold(), str(claim.get("period") or "").casefold()
        if machine and not any(f.machine is None or f.machine.casefold() == machine for f in found):
            return f"claims {value} for the wrong machine"
        if period in ("current", "previous") and not any(f.slot in (None, period) for f in found):
            return f"claims {value} for the wrong period"
        if _day(period) and not any(f.window == (_day(period), _day(period)) for f in found):
            return f"claims {value} for the wrong day"
        metric = found[0].metric
        for m in _Sentence(sentence, self.names, self.others).mentions():
            if number_matches(m.raw, m.value, abs(float(value))) and m.metric and metric \
                    and m.metric.split(":")[0] != "points" and metric not in _COMPATIBLE.get(m.metric, {m.metric}):
                return f"{m.raw} is called {NAMES.get(m.metric, m.metric).lower()}, claimed as {name[:40]}"
        return None

    def _check_one(self, m: Mention, pool: list[Fact]) -> Optional[str]:
        points = bool(m.metric and m.metric.startswith("points:"))
        metric = (m.metric.split(":", 1)[1] or None) if points else m.metric
        if m.money:
            same = [f for f in pool if abs(abs(f.value) - m.value) <= max(0.5, abs(f.value) * 0.05)]
        else:
            same = [f for f in pool if number_matches(m.raw, m.value, abs(f.value))]
        called = NAMES.get(metric or "", "a figure").lower()
        if m.symbol and same:
            same = [f for f in same if f.symbol in (None, m.symbol) and f.metric not in _COUNTED | KPI]
            if not same:
                return f"{m.raw} is not a figure in {m.symbol}"
        if points:
            changes = [f for f in pool if (f.metric or "").startswith("points:")] or \
                      [f for f in self.facts if (f.metric or "").startswith("points:")]
            hit = [f for f in changes if number_matches(m.raw, m.value, abs(f.value))
                   and (metric is None or f.metric == f"points:{metric}")]
            if changes and not hit:
                return f"{m.raw} points is not the change in {called}"
            if hit and m.sign and not any(f.value * m.sign >= 0 for f in hit):
                return f"{m.raw} points has the wrong sign"
            same = hit or same
        elif metric:
            ok = _COMPATIBLE.get(metric, {metric})
            named = [f for f in same if f.metric in ok]
            # a rate needs a source that calls it that; a count or unit may sit unnamed in a document's text
            if not named:
                unnamed = [f for f in same if f.metric is None]
                if metric in KPI or any(f.metric in ok for f in pool) or (same and not unnamed):
                    other = next((NAMES.get(f.metric, f.metric) for f in same if f.metric), None)
                    return (f"{m.raw} is called {called}, the source has it as {other.lower()}" if other else
                            f"{m.raw} is not a {called} figure in the sources")
                named = unnamed
            same = named
        elif m.percent and same:
            same = [f for f in same if f.metric is None]
            if not same:
                return f"{m.raw}% has no name the rules know"
        if same and m.shift and any(f.shift == m.shift for f in pool):
            same = [f for f in same if f.shift == m.shift]
            if not same:
                return f"{m.raw} is not shift {m.shift}'s {called}"
        elif same and not m.shift:
            same = [f for f in same if f.shift is None]
            if not same:
                return f"{m.raw} is one shift's {called}, not the whole period's"
        if not same:
            return None                                     # not held at all: the feature's number check decides
        if m.machine:
            mine = [f for f in same if f.machine is None and not (metric in KPI and metric != "share")
                    or f.machine and f.machine.casefold() == m.machine.casefold()]
            if not mine:
                return f"{m.raw} is not {m.machine}'s {called}"
            same = mine
        if m.period:
            timed = [f for f in same if self._in_period(f, m.period, m.night)]
            if not timed:
                return f"{m.raw} is not the {called} of that period"
            same = timed
        if m.total and metric and all(f.row and f.field not in _TOTAL_FIELDS for f in same):
            rows = [f for f in pool if f.row and f.metric == same[0].metric and f.field == same[0].field
                    and (not m.machine or (f.machine or "").casefold() == m.machine.casefold())]
            if not number_matches(m.raw, m.value, sum(f.value for f in rows)):
                return f"{m.raw} is one row, not the total of the rows"
        return None

    def _in_period(self, f: Fact, period: str, night: bool) -> bool:
        if period == "prev":
            return f.slot == "previous"
        if f.window is None:
            return f.slot != "previous" if period in ("this", "today") else \
                f.slot == "previous" if period in ("lastweek", "yesterday") else True
        start, end = f.window
        if period == "this":
            return end >= self.today - timedelta(days=7)
        if period == "lastweek":
            return end <= self.today - timedelta(days=7) + timedelta(days=self.today.weekday()) \
                and end >= self.today - timedelta(days=15)
        if period == "today":
            return start == end == self.today
        if period == "yesterday":
            return start == end == self.today - timedelta(days=1)
        days = {_WEEKDAYS[start.weekday()]}
        if night:                                            # "Wednesday night" runs over midnight
            days |= {_WEEKDAYS[(start.weekday() + 1) % 7], _WEEKDAYS[(start.weekday() - 1) % 7]}
        return start == end and period in days

    @staticmethod
    def _values(metric: str, slot: str, facts: list[Fact]) -> list[float]:
        return [f.value for f in facts if f.metric == metric and f.slot == slot and not f.row]

    def _direction(self, metric: str, facts: list[Fact]) -> Optional[int]:
        """Which way the rules say ``metric`` moved (+1, -1, 0), or None when they do not say one thing."""
        ways = {(f.value > 0) - (f.value < 0) for f in facts if f.metric == f"points:{metric}"}
        if not ways:
            now, was = self._values(metric, "current", facts), self._values(metric, "previous", facts)
            if now and was:
                ways = {(now[0] > was[0]) - (now[0] < was[0])}
        if not ways:
            held = {f.source for f in facts}
            ways = {way for name, way, source in self.stated if name == metric and source in held}
        return ways.pop() if len(ways) == 1 else None

    def unknown(self, sentence: str, cited: Optional[Iterable[str]] = None) -> list[str]:
        """Numbers in ``sentence`` that no cited source holds, for features with no check of their own."""
        keep = None if cited is None else set(cited)
        have = [abs(f.value) for f in self.facts if keep is None or f.source in keep]
        return [m.raw for m in _Sentence(sentence, self.names, self.others).mentions()
                if not any(number_matches(m.raw, m.value, x) for x in have)]

    def quoted(self, sources: Iterable[str]) -> list[Row]:
        """The table for facts that are sentences already: each cited fact as written, with its source."""
        return [Row("", self.texts[s], s) for s in dict.fromkeys(sources) if s in self.texts]

    # ---- the table --------------------------------------------------------------------

    def rows(self, sources: Optional[Iterable[str]] = None, sentence: str = "", limit: int = 12) -> list[Row]:
        """The named figures of ``sources`` as table rows. With ``sentence``, only what it spoke of: its kinds of
        figure, and the earlier period, a day or a shift only when it named one."""
        keep = None if sources is None else set(sources)
        said = _Sentence(sentence, self.names, self.others)
        about = {(m.metric or "").split(":")[-1] for m in said.mentions()} | {x[2] for x in said.labels}
        periods = {p for _, p in said.periods}
        facts = [f for f in self.facts if (keep is None or f.source in keep) and f.metric]
        facts = [f for f in facts if f.metric.split(":")[-1] in about] or facts
        if not said.shifts:
            facts = [f for f in facts if f.shift is None]
        if not periods & {"lastweek", "prev", "yesterday"}:
            facts = [f for f in facts if f.slot != "previous"] or facts
        if not periods & {*_WEEKDAYS, "today", "yesterday"}:
            days = lambda f: (f.window[1] - f.window[0]).days if f.window else 0
            longer = {(f.metric, f.machine) for f in facts if days(f)}
            facts = [f for f in facts if days(f) or (f.metric, f.machine) not in longer]
        facts.sort(key=lambda f: (f.row, f.slot == "previous"))
        out: list[Row] = []
        seen: set[tuple] = set()
        for f in facts:
            metric = f.metric.split(":")[-1]
            points = f.metric.startswith("points:")
            name = NAMES.get(metric, metric)
            value = f"{round(f.value, 1 if points else 2):g}" + ("%" if f.percent or (metric in KPI and not points) else
                                                _UNIT_NAMES.get("points" if points else metric, ("", ""))[1])
            period = None
            if f.window:
                start, end = f.window
                period = str(start) if start == end else f"{start} to {end}"
            if f.shift:
                period = " ".join(x for x in (f"shift {f.shift}", period) if x)
            label = f"{name} change" if points else f"{name} ({f.what})" if f.what else name
            row = Row(label, value, f.source, f.machine, period)
            key = (row.label, row.value, row.machine, row.period)
            if key not in seen:
                seen.add(key)
                out.append(row)
            if len(out) >= limit:
                break
        return out


__all__ = ["Fact", "KPI", "LABELS", "Mention", "NAMES", "Row", "Sources", "names_in", "normalize", "number_matches"]
