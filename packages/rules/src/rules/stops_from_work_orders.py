"""Stops found in work orders (brief 149): a stop list for plants that never log stops separately.

Many plants' only record of a breakdown is a CMMS work order ("Filler down, jammed star wheel", opened 02:14,
completed 03:05). This module finds those breakdowns with fixed rules, times them, merges overlaps, and hands the
result to the impact rule (``rules.impact``, brief 140) in the same shape as a stop log (``start``, ``end``,
``machine``, ``fault_code``, ``ref``). The plain-English method is in ``docs/impact-method.md``, section
"Stops found in work orders".

Everything here is labelled "stops found in work orders", never "stop log", so nobody mistakes one for the other.

**Which work orders were breakdowns** (``classify``). Each rule that fires keeps its reason.

* Against (any one excludes the order): the type says preventive, inspection or planned work; the order came from
  a PM schedule (a PM / schedule / recurrence reference); the asset is not on the line (when the line's assets are
  given); the order has no asset.
* For (at least one is needed): the type says corrective, emergency or breakdown; the priority says emergency,
  urgent or critical; the title or notes use a stop word in English or Spanish (down, stopped, jam, fault,
  tripped, no arranca, parado, ...).

**How long each stop was** (``time_order``), from fields in order of trust; the method is kept per stop:

1. ``downtime_field``: the order's own downtime minutes (a 0 is read as "not filled in"), counted from the time
   work started, or the time the order was opened.
2. ``started_completed``: work started to work completed.
3. ``opened_completed_capped``: opened to completed, at most ``CAP_MINUTES`` (one 8-hour shift), because orders
   are often closed hours after the machine runs again.
4. ``no_end``: none of the above; the stop has no end and the impact rule leaves it out and counts it.

**Overlaps.** Breakdown orders on the same machine whose times overlap are one stop: from the earliest start to
the latest end. A merged stop carries the least trusted method among its orders, so it never looks more precise
than its weakest part. An order with no end that opened inside another stop on the same machine joins that stop.

**A person confirms** the list once (``review``): every stop is included unless the reviewer excludes it.

Deterministic: no LLM, no randomness, no network. Read-only: we read an export, we never write to a CMMS.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Iterable, Literal, Mapping, Optional, Sequence

from parser.workorders import WorkOrderParseError, detect_format, import_work_orders_csv, preview_csv

METHOD_VERSION = "wo-stops-1"
LABEL = "Stops found in work orders"
NOT_A_STOP_LOG = ("Found in CMMS work orders by fixed rules and confirmed by a person. Not a stop log: times come "
                  "from work-order fields, so they are less exact than a stop log from the line.")
METHOD_DOC = "docs/impact-method.md#stops-found-in-work-orders"
CAP_MINUTES = 480  # one 8-hour shift: an order opened-to-completed longer than this is cut to it

DurationMethod = Literal["downtime_field", "started_completed", "opened_completed_capped", "no_end"]
TRUST_ORDER: tuple[DurationMethod, ...] = ("downtime_field", "started_completed", "opened_completed_capped", "no_end")
METHOD_LABELS: dict[str, str] = {
    "downtime_field": "downtime field on the work order",
    "started_completed": "work started to work completed",
    "opened_completed_capped": f"opened to completed, capped at {CAP_MINUTES // 60} hours",
    "no_end": "no end time (left out of the impact numbers)",
}


# ---- the words the rules look for -------------------------------------------------------------------
# Compared after lower-casing and removing accents ("avería" == "averia"), on whole words.

BREAKDOWN_TYPES = frozenset({
    "cm", "em", "bd", "brk", "pm01", "corrective", "correctivo", "correctiva", "emergency", "emergencia",
    "breakdown", "averia", "repair", "reparacion", "failure", "falla", "reactive", "reactivo", "unplanned",
    "no planificado", "no programado",
})
PLANNED_TYPES = frozenset({
    "pm", "pm02", "pm03", "pdm", "preventive", "preventative", "preventivo", "preventiva", "planned", "scheduled",
    "programado", "planificado", "predictive", "predictivo", "inspection", "inspeccion", "insp", "ins", "check",
    "calibration", "calibracion", "lubrication", "lubricacion", "routine", "rutina",
})
URGENT_PRIORITIES = frozenset({"emergency", "emergencia", "urgent", "urgente", "critical", "critica", "critico",
                               "breakdown", "averia"})
STOP_WORDS_EN = ("down", "stopped", "stoppage", "jam", "jammed", "jamming", "fault", "faulted", "tripped", "trip",
                 "breakdown", "broke", "broken", "failed", "seized", "crashed", "won't start", "wont start",
                 "will not start", "not running", "not starting")
STOP_WORDS_ES = ("parado", "parada", "paro", "detenido", "detenida", "no arranca", "no enciende", "no funciona",
                 "atasco", "atascado", "atascada", "atorado", "atorada", "trabado", "trabada", "falla", "fallo",
                 "averia", "averiado", "averiada", "disparo", "disparado", "disparada", "se disparo", "caido",
                 "caida", "fuera de servicio")
_NO_REF = frozenset({"", "none", "no", "0", "na", "false", "never", "nunca", "ninguno"})  # compared letters and digits only


def _fold(text: str) -> str:
    """Lower case, accents removed, apostrophes kept (won't), everything else that is not a letter or digit
    turned into a space."""
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()
    t = t.replace("’", "'")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9']+", " ", t)).strip()


def _key(text: Optional[str]) -> str:
    """Asset key: letters and digits only, so "Case packer" == "CASEPACKER"."""
    return re.sub(r"[^a-z0-9]", "", _fold(text or ""))


def _has(phrase: str, folded: str) -> bool:
    return re.search(r"(?<![a-z0-9'])" + re.escape(phrase) + r"(?![a-z0-9'])", folded) is not None


def _tokens(text: str) -> list[str]:
    """A type or category field may hold several values ("Damage, Electrical")."""
    return [_fold(p) for p in re.split(r"[,;/|]", text or "") if _fold(p)]


# ---- inputs -----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class WorkOrderRecord:
    """One work order as the CMMS exported it. Times are UTC. Only ``id`` and ``opened_at`` are required."""
    id: str
    opened_at: datetime
    asset: Optional[str] = None
    title: str = ""
    notes: str = ""
    type_text: str = ""              # work type / maintenance type / categories, as written
    priority: str = ""
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    downtime_minutes: Optional[float] = None
    pm_ref: str = ""                 # the PM schedule / recurrence that generated the order, if any
    failure_code: Optional[str] = None
    source_row: Optional[int] = None


# ---- outputs ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Reason:
    rule: str                        # type | priority | words | pm_schedule | asset_not_on_line | no_asset | no_signal
    text: str                        # plain words a planner can check against the order
    for_breakdown: bool              # True: points to a breakdown; False: points away


@dataclass(frozen=True)
class Classification:
    work_order_id: str
    asset: Optional[str]
    is_breakdown: bool
    reasons: tuple[Reason, ...]
    source_row: Optional[int] = None


@dataclass(frozen=True)
class TimedOrder:
    work_order_id: str
    start: datetime
    end: Optional[datetime]
    method: DurationMethod
    capped: bool
    note: str


@dataclass(frozen=True)
class DerivedStop:
    """One stop found in work orders. Same field names as a stop-log stop (``rules.impact.ImpactStop``):
    ``start``, ``end``, ``machine``, ``fault_code``, ``ref``, so the impact rule takes it like any stop."""
    ref: str
    machine: str
    start: datetime
    end: Optional[datetime]
    fault_code: Optional[str]
    duration_method: DurationMethod
    capped: bool
    work_orders: tuple[str, ...]
    methods: tuple[DurationMethod, ...]
    reasons: tuple[Reason, ...]
    notes: tuple[str, ...]

    @property
    def minutes(self) -> Optional[float]:
        if self.end is None:
            return None
        return round((self.end - self.start).total_seconds() / 60.0, 1)


@dataclass
class Derivation:
    stops: list[DerivedStop]
    considered: list[Classification]
    cap_minutes: int
    line_checked: bool
    label: str = LABEL
    method_version: str = METHOD_VERSION

    @property
    def breakdown_orders(self) -> int:
        return sum(1 for c in self.considered if c.is_breakdown)

    @property
    def method_counts(self) -> dict[str, int]:
        return method_counts(self.stops)


@dataclass
class Review:
    """The list a person confirmed: what goes to the impact rule, what was left out, and the method note."""
    included: list[DerivedStop]
    excluded: list[DerivedStop]
    reviewed_by: str
    method_note: str
    label: str = LABEL
    method_version: str = METHOD_VERSION
    unknown_refs: list[str] = field(default_factory=list)


# ---- rules ------------------------------------------------------------------------------------------

def classify(wo: WorkOrderRecord, line_assets: Optional[Iterable[str]] = None) -> Classification:
    """Was this work order a breakdown? Every rule that fires adds a reason; any reason against excludes it."""
    reasons: list[Reason] = []
    types = _tokens(wo.type_text)
    for t in types:
        if t in PLANNED_TYPES:
            reasons.append(Reason("type", f'type "{wo.type_text.strip()}" is planned work', False))
            break
    for t in types:
        if t in BREAKDOWN_TYPES:
            reasons.append(Reason("type", f'type "{wo.type_text.strip()}" is breakdown work', True))
            break
    if _key(wo.pm_ref) not in _NO_REF:
        reasons.append(Reason("pm_schedule", f'opened by a PM schedule ("{wo.pm_ref.strip()}")', False))
    if not _key(wo.asset):
        reasons.append(Reason("no_asset", "no asset on the order, so no machine to stop", False))
    elif line_assets is not None:
        keys = {_key(a) for a in line_assets if _key(a)}
        if _key(wo.asset) not in keys:
            reasons.append(Reason("asset_not_on_line", f'asset "{wo.asset}" is not on this line', False))
    if any(t in URGENT_PRIORITIES for t in _tokens(wo.priority)):
        reasons.append(Reason("priority", f'priority "{wo.priority.strip()}"', True))
    for where, text in (("title", wo.title), ("notes", wo.notes)):
        folded = _fold(text)
        hits = [w for w in STOP_WORDS_EN if _has(w, folded)]
        hits_es = [w for w in STOP_WORDS_ES if _has(w, folded)]
        if hits:
            reasons.append(Reason("words", f'{where} says "{hits[0]}" (English stop word)', True))
        if hits_es:
            reasons.append(Reason("words", f'{where} says "{hits_es[0]}" (Spanish stop word)', True))
    against = any(not r.for_breakdown for r in reasons)
    supporting = any(r.for_breakdown for r in reasons)
    if not reasons:
        reasons.append(Reason("no_signal", "no breakdown type, urgent priority or stop word", False))
    return Classification(wo.id, wo.asset, supporting and not against, tuple(reasons), wo.source_row)


def time_order(wo: WorkOrderRecord, cap_minutes: int = CAP_MINUTES) -> TimedOrder:
    """Start, end and the method used, from fields in order of trust."""
    if wo.downtime_minutes is not None and wo.downtime_minutes > 0:
        start = wo.started_at or wo.opened_at
        frm = "work started" if wo.started_at else "opened"
        return TimedOrder(wo.id, start, start + timedelta(minutes=float(wo.downtime_minutes)), "downtime_field",
                          False, f"{_num(wo.downtime_minutes)} min downtime recorded, from {frm}")
    zero = " (downtime 0 read as not filled in)" if wo.downtime_minutes == 0 else ""
    if wo.started_at and wo.completed_at and wo.completed_at >= wo.started_at:
        return TimedOrder(wo.id, wo.started_at, wo.completed_at, "started_completed", False,
                          "work started to work completed" + zero)
    if wo.completed_at and wo.completed_at >= wo.opened_at:
        minutes = (wo.completed_at - wo.opened_at).total_seconds() / 60.0
        if minutes > cap_minutes:
            return TimedOrder(wo.id, wo.opened_at, wo.opened_at + timedelta(minutes=cap_minutes),
                              "opened_completed_capped", True,
                              f"opened to completed was {_num(minutes)} min, capped at {cap_minutes}" + zero)
        return TimedOrder(wo.id, wo.opened_at, wo.completed_at, "opened_completed_capped", False,
                          "opened to completed" + zero)
    return TimedOrder(wo.id, wo.started_at or wo.opened_at, None, "no_end",
                      False, "no downtime, no completion time" + zero)


def _num(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:.1f}"


def _least_trusted(methods: Iterable[DurationMethod]) -> DurationMethod:
    return max(methods, key=TRUST_ORDER.index)


@dataclass
class _Group:
    machine: str
    start: datetime
    end: Optional[datetime]
    orders: list[WorkOrderRecord]
    timed: list[TimedOrder]
    reasons: list[Reason]


def derive_stops(orders: Sequence[WorkOrderRecord], *, line_assets: Optional[Iterable[str]] = None,
                 cap_minutes: int = CAP_MINUTES) -> Derivation:
    """Classify every order, time the breakdowns, merge overlaps per machine. Output is sorted by start."""
    if cap_minutes <= 0:
        raise ValueError("cap_minutes must be positive")
    assets = list(line_assets) if line_assets is not None else None
    considered: list[Classification] = []
    picked: list[tuple[WorkOrderRecord, TimedOrder, Classification]] = []
    for wo in orders:
        c = classify(wo, assets)
        considered.append(c)
        if c.is_breakdown:
            picked.append((wo, time_order(wo, cap_minutes), c))

    by_machine: dict[str, list[tuple[WorkOrderRecord, TimedOrder, Classification]]] = {}
    for item in picked:
        by_machine.setdefault(_key(item[0].asset), []).append(item)

    stops: list[DerivedStop] = []
    for items in by_machine.values():
        timed = sorted((i for i in items if i[1].end is not None), key=lambda i: (i[1].start, i[0].id))
        open_ = sorted((i for i in items if i[1].end is None), key=lambda i: (i[1].start, i[0].id))
        groups: list[_Group] = []
        for wo, t, c in timed:
            g = groups[-1] if groups else None
            if g is not None and g.end is not None and t.start < g.end:
                g.end = max(g.end, t.end)  # type: ignore[type-var]
                g.orders.append(wo); g.timed.append(t); g.reasons.extend(c.reasons)
            else:
                groups.append(_Group(wo.asset or "", t.start, t.end, [wo], [t], list(c.reasons)))
        for wo, t, c in open_:
            home = next((g for g in groups if g.end is not None and g.start <= t.start < g.end), None)
            if home is not None:
                home.orders.append(wo); home.timed.append(t); home.reasons.extend(c.reasons)
            else:
                groups.append(_Group(wo.asset or "", t.start, None, [wo], [t], list(c.reasons)))
        for g in groups:
            ids = tuple(o.id for o in g.orders)
            methods = tuple(t.method for t in g.timed)
            ended = [m for m in methods if m != "no_end"] if g.end is not None else ["no_end"]
            stops.append(DerivedStop(
                ref="wo:" + "+".join(ids), machine=g.machine, start=g.start, end=g.end,
                fault_code=next((o.failure_code for o in g.orders if o.failure_code), None),
                duration_method=_least_trusted(ended),  # type: ignore[arg-type]
                capped=any(t.capped for t in g.timed), work_orders=ids, methods=methods,
                reasons=_dedupe(g.reasons), notes=tuple(f"{t.work_order_id}: {t.note}" for t in g.timed)))
    stops.sort(key=lambda s: (s.start, s.machine, s.ref))
    return Derivation(stops=stops, considered=considered, cap_minutes=cap_minutes, line_checked=assets is not None)


def _dedupe(reasons: Iterable[Reason]) -> tuple[Reason, ...]:
    seen: list[Reason] = []
    for r in reasons:
        if r not in seen:
            seen.append(r)
    return tuple(seen)


def method_counts(stops: Iterable[DerivedStop]) -> dict[str, int]:
    out = {m: 0 for m in TRUST_ORDER}
    for s in stops:
        out[s.duration_method] += 1
    return out


def method_note(stops: Sequence[DerivedStop]) -> str:
    """The sentence the pilot report prints next to any number built on these stops."""
    if not stops:
        return f"{LABEL}: none confirmed."
    counts = method_counts(stops)
    parts = [f"{n} timed by {METHOD_LABELS[m]}" for m, n in counts.items() if n and m != "no_end"]
    if counts["no_end"]:
        parts.append(f"{counts['no_end']} with no end time, left out of the impact numbers")
    capped = sum(1 for s in stops if s.capped)
    tail = f"; {capped} capped at {CAP_MINUTES // 60} hours" if capped else ""
    word = "stop" if len(stops) == 1 else "stops"
    return f"{LABEL} ({len(stops)} {word}, not a stop log): " + ", ".join(parts) + tail + "."


def review(derivation: Derivation, excluded_refs: Iterable[str], reviewed_by: str) -> Review:
    """A person confirms the list: every stop is in unless they excluded it. Unknown refs are reported, not
    silently dropped."""
    who = (reviewed_by or "").strip()
    if not who:
        raise ValueError("a person must confirm the list: reviewed_by is required")
    out = set(excluded_refs)
    known = {s.ref for s in derivation.stops}
    included = [s for s in derivation.stops if s.ref not in out]
    excluded = [s for s in derivation.stops if s.ref in out]
    return Review(included=included, excluded=excluded, reviewed_by=who, method_note=method_note(included),
                  unknown_refs=sorted(out - known))


# ---- reading a CMMS export --------------------------------------------------------------------------
# The core fields (id, opened, completed, asset, description, failure code, downtime) come from the work-order
# importer (parser.workorders), so dates and numbers read exactly as in a normal import. The extra fields this
# rule needs (title / notes, priority, raw type, started, PM reference) are read from the same rows by header.

_EXTRA: dict[str, tuple[str, ...]] = {
    "title": ("title", "summaryofissue", "description", "shorttext"),
    "notes": ("longdescription", "completionnotes", "description", "notes", "workperformed", "comments",
              "notas", "observaciones"),
    "priority": ("priority", "wopriority", "prioritylevel", "prioridad"),
    "type_text": ("worktype", "maintenancetype", "ordertype", "categories", "category", "type", "tipo"),
    "started": ("actstart", "startedon", "datestarted", "actualstart", "malfunctionstart", "workstarted",
                "startedat", "inicio"),
    "pm_ref": ("pmnum", "scheduledmaintenance", "scheduledmaintenancecode", "recurrence", "repeating",
               "pmschedule", "maintenanceplan", "maintplan", "pm"),
}

# MaintainX-style CSV exports are not one of the importer's built-in formats; this mapping reads them.
MAINTAINX_COLUMNS = {"external_id": "ID", "opened_at": "Created On", "closed_at": "Completed On",
                     "asset_ref": "Asset", "description": "Title", "downtime_minutes": "Downtime Minutes"}
_MAINTAINX_SIGNATURE = ("id", "title", "createdon", "asset")


def _hkey(h: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (h or "").lower())


@dataclass
class ExportRead:
    format: str
    records: list[WorkOrderRecord]
    rejected: list[tuple[int, str]]


def read_export(source: bytes | str, *, format: Optional[str] = None,  # noqa: A002
                column_map: Optional[Mapping[str, str]] = None, day_first: Optional[bool] = None) -> ExportRead:
    """Read a Maximo-, Fiix-, SAP PM- or MaintainX-style CSV export (or any CSV with a column map) into
    records. Rows the importer rejects are returned with their row number and reason."""
    cmap = dict(column_map) if column_map else None
    label: Optional[str] = None
    if format is None and cmap is None:
        cmap, label = _detect(source)
    first = import_work_orders_csv(source, format="generic" if label == "maintainx" else format,
                                   column_map=cmap, day_first=day_first)
    by_key: dict[str, str] = {}
    for h in first.headers:
        by_key.setdefault(_hkey(h), h)

    def pick(field_: str, avoid: set[Optional[str]]) -> Optional[str]:
        for k in _EXTRA[field_]:
            h = by_key.get(k)
            if h is not None and h not in avoid:
                return h
        return None

    title_h = first.column_map.get("description") or pick("title", set())
    notes_h = pick("notes", {title_h})
    prio_h = pick("priority", set())
    type_h = pick("type_text", set())
    pm_h = pick("pm_ref", set())
    start_h = pick("started", {first.column_map.get("opened_at")})

    started: dict[str, datetime] = {}
    if start_h is not None:
        # The same importer reads the start column as if it were the open date: identical date rules, and no
        # second date parser to drift from the first.
        again = import_work_orders_csv(source, format=first.format,
                                       column_map={**(cmap or {}), "opened_at": start_h, "closed_at": ""},
                                       day_first=day_first)
        started = {o.external_id: o.opened_at for o in again.orders}
    raw_by_row = dict(first.raw_rows)
    records: list[WorkOrderRecord] = []
    for o in first.orders:
        raw = raw_by_row.get(o.source_row, {})

        def cell(h: Optional[str]) -> str:
            return (raw.get(h) or "").strip() if h else ""

        records.append(WorkOrderRecord(
            id=o.external_id, opened_at=o.opened_at, asset=o.asset_ref, title=cell(title_h) or (o.description or ""),
            notes=cell(notes_h), type_text=cell(type_h), priority=cell(prio_h), started_at=started.get(o.external_id),
            completed_at=o.closed_at,
            downtime_minutes=float(o.downtime_minutes) if o.downtime_minutes is not None else None,
            pm_ref=cell(pm_h), failure_code=o.failure_code, source_row=o.source_row))
    return ExportRead(format=label or first.format, records=records,
                      rejected=[(r.row_number, r.reason) for r in first.rejected])


def _detect(source: bytes | str) -> tuple[Optional[dict[str, str]], Optional[str]]:
    """A built-in importer format needs no map; a MaintainX-style export gets ``MAINTAINX_COLUMNS``."""
    try:
        headers, _ = preview_csv(source, n=0)
    except WorkOrderParseError:
        return None, None
    if detect_format(headers):
        return None, None
    keys = {_hkey(h) for h in headers}
    if all(k in keys for k in _MAINTAINX_SIGNATURE):
        return {f: h for f, h in MAINTAINX_COLUMNS.items() if _hkey(h) in keys}, "maintainx"
    return None, None


__all__ = [
    "CAP_MINUTES", "Classification", "Derivation", "DerivedStop", "DurationMethod", "ExportRead", "LABEL",
    "MAINTAINX_COLUMNS", "METHOD_DOC", "METHOD_LABELS", "METHOD_VERSION", "NOT_A_STOP_LOG", "Reason", "Review",
    "TRUST_ORDER", "TimedOrder", "WorkOrderRecord", "classify", "derive_stops", "method_counts", "method_note",
    "read_export", "review", "time_order",
]
