"""Which column is which in any table, and the rows as they will be stored (brief 145). Deterministic.

A plant without a CMMS stop log keeps its stops somewhere: an Excel sheet, a SQL table behind a homegrown
dashboard, an MES report. ``parser.tables`` reads it as it is; this module decides, with fixed rules that
each say why:

1. **Saved mapping**: the same source for the same line with the same headers maps the same way (a person
   confirmed it before). A changed header asks again.
2. **Header words** in English, Spanish, German, French and Portuguese (``parser.tables.vocabulary``).
3. **Value shapes**: timestamps, times of day next to a date column, durations with a unit ("1:30" in a
   duration column, "90 min", "1.5 h"), fault-code-like values ("E-102", "F004"), and machine names that match
   the line's machines.

Columns no rule could place are left for the AI to propose (``ai.features.table_mapping``) and a person to
confirm. Unknown columns are kept as notes, never dropped silently; a person may skip one, and the import
summary lists it.

``convert`` turns the confirmed mapping into records (stops, work orders, production counts) and lists every
row it did not import, with the reason. Pure: no I/O, no clock, no AI.
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Any, Literal, Mapping, Optional, Sequence

from parser.messy import match_machine_names, name_score, normalise_machine_name
from parser.messy import MachineRef as NameRef
from parser.mes import DowntimeEvent, ProductionRun, name_key, stop_class
from parser.tables import (
    LANGUAGES, SKIP_REASONS, AnyTable, as_text, column_date_order, combine, concept_of, duration_unit_for_header, fold_header,
    guess_plain_unit, has_time, is_blank, read_count, read_datetime, read_duration, read_number, read_time_of_day,
)
from parser import (
    ColumnNote, WorkOrder, date_note, decide_dates, decide_numbers, file_hint, normalize_catalog_number, number_forms,
    number_note,
)

Target = Literal["stops", "work_orders", "production"]
TARGETS: tuple[Target, ...] = ("stops", "work_orders", "production")
NOTES = "notes"
SKIP = "skip"
METHOD_VERSION = "table-mapping-2026-12"
PREVIEW_ROWS = 20
MAX_SAMPLES = 5
VALUE_SHARE = 0.8          # share of non-blank values that must have a shape for a value rule to place a column
MACHINE_SHARE = 0.6        # share of distinct values that must match the line's machines
MAX_STOP_MINUTES = 60 * 24 * 7   # a stop longer than a week is a typo or an open stop, reported, not imported
MAX_ROWS_LISTED = 200      # skipped rows listed one by one per import; the counts are always complete

TARGET_LABELS = {"stops": "Stops / downtime events", "work_orders": "Work orders",
                 "production": "Production counts"}

#: target -> field -> the vocabulary concepts that name it, most specific first
TARGET_FIELDS: dict[str, dict[str, tuple[str, ...]]] = {
    "stops": {"start": ("start",), "end": ("end",), "duration": ("duration",), "date": ("date",),
              "machine": ("machine",), "line": ("line",), "fault_code": ("fault_code",), "reason": ("reason",),
              "action": ("action",), "shift": ("shift",), "planned": ("planned",), "state": ("state",),
              NOTES: ("notes", "reason_group", "product")},
    "work_orders": {"external_id": ("external_id",), "opened_at": ("opened", "start"), "closed_at": ("closed", "end"),
                    "machine": ("machine",), "line": ("line",), "description": ("reason",),
                    "failure_code": ("fault_code",), "downtime": ("duration",), "type": ("wo_type", "planned"),
                    "part": ("part",), NOTES: ("notes", "action", "reason_group", "product")},
    "production": {"start": ("start",), "end": ("end",), "date": ("date",), "shift": ("shift",),
                   "machine": ("machine",), "line": ("line",), "good": ("good",), "bad": ("bad",),
                   "total": ("total",), "interval": ("duration",), "ideal_cycle_seconds": ("ideal_cycle",),
                   "ideal_rate_per_hour": ("ideal_rate",), NOTES: ("notes", "reason_group", "product")},
}

FIELD_LABELS: dict[str, str] = {
    "start": "Start", "end": "End", "duration": "Duration", "date": "Date", "machine": "Machine", "line": "Line",
    "fault_code": "Fault code", "reason": "Reason", "action": "Action taken", "shift": "Shift",
    "planned": "Planned / unplanned", "state": "Machine state (Running / Stopped)", NOTES: "Keep as note", SKIP: "Skip (not imported)",
    "external_id": "Work order number", "opened_at": "Opened", "closed_at": "Closed", "description": "Description",
    "failure_code": "Failure code", "downtime": "Downtime", "type": "Work type", "part": "Part used",
    "good": "Good parts", "bad": "Bad / scrap parts", "total": "Total parts", "interval": "Interval length",
    "ideal_cycle_seconds": "Ideal cycle time (s)", "ideal_rate_per_hour": "Rated speed (per hour)",
}

FIELD_HELP: dict[str, str] = {
    "start": "when the stop (or interval) began", "end": "when it ended / the machine ran again",
    "duration": "how long it lasted (1:30, 90 min, 1.5 h)", "date": "the day, when start and end are times only",
    "machine": "which machine", "line": "which line (rows of other lines are skipped)",
    "fault_code": "the fault, alarm or stop code", "reason": "the reason or description in words",
    "action": "what was done to fix it", "shift": "shift or crew", "planned": "planned or unplanned stop",
    "state": "one row per state change (Running / Stopped): a stop runs from Stopped to the next Running",
    "external_id": "the work order number", "opened_at": "when the work order was opened",
    "closed_at": "when it was completed", "description": "the problem in words", "failure_code": "failure code",
    "downtime": "downtime it caused", "type": "corrective, preventive, ...", "part": "part number used",
    "good": "good parts in the interval", "bad": "rejected / scrap parts", "total": "all parts made",
    "interval": "length of the counting interval", "ideal_cycle_seconds": "seconds per part at rated speed",
    "ideal_rate_per_hour": "parts per hour at rated speed",
}

#: at least one field of each group is needed (and they are what the import cannot do without)
REQUIRED: dict[str, tuple[tuple[str, ...], ...]] = {
    "stops": (("start",), ("end", "duration")),
    "work_orders": (("opened_at",),),
    "production": (("start", "date"), ("good", "total")),
}

#: concepts stored as notes, in words (brief 163)
_NOTE_CONCEPTS = {"reason_group": "the reason category", "product": "the product", "action": "the action taken"}

_DATE_FIELDS = {"start", "end", "date", "opened_at", "closed_at"}
_CODE = re.compile(r"^(?=.*\d)(?=.*[A-Za-z])[A-Za-z]{0,5}[-_ .]?\d{1,5}[A-Za-z]?$")


# ---- stop-log shapes (brief 171) ----------------------------------------------------------------------

#: headers of a machine-state column; "Status" alone is left to work orders.
_STATE_HEADERS = frozenset({"state", "machinestate", "machinestatus", "runstate", "runningstate", "status",
                            "machinestatename", "estado", "estadomaquina", "zustand", "maschinenzustand", "etat"})
_STOP_STATES = frozenset({"stopped", "stop", "stopping", "down", "fault", "faulted", "alarm", "estop", "parado",
                          "parada", "paro", "detenido", "stoerung", "storung", "stillstand", "gestoppt", "arret",
                          "arrete", "stopped(unplanned)"})
_RUN_STATES = frozenset({"running", "run", "runs", "producing", "production", "auto", "up", "enmarcha", "marcha",
                         "produciendo", "funcionando", "laeuft", "lauft", "enproduction", "enmarche", "ok"})

#: headers that name a person; the column is flagged whatever it holds
_PERSON_HEADERS = frozenset({
    "operator", "operatorname", "operators", "technician", "technicianname", "tech", "employee", "employeename",
    "employeeid", "fullname", "reportedby", "reporter", "supervisor", "worker", "staff", "signedoffby",
    "assignedto", "mechanic", "electrician", "repairedby", "person", "user", "username", "crewmember", "foreman",
    "operador", "tecnico", "mecanico", "empleado", "nombre", "responsable", "bediener", "mitarbeiter", "techniker",
    "monteur", "operateur", "technicien", "operatorid"})
#: first names common enough to tell "John Smith" (a person) from "Belt Jam" (a reason)
_FIRST_NAMES = frozenset("""
john james robert michael william david richard joseph thomas charles daniel matthew mark paul steven andrew
kevin brian george edward peter jason jeff gary eric scott larry frank jose juan carlos luis miguel pedro jorge
antonio manuel francisco javier ricardo fernando sergio hans peter klaus jurgen thomas stefan michael andreas
wolfgang uwe jean pierre luc marc nicolas olivier mary patricia jennifer linda elizabeth barbara susan jessica
sarah karen nancy lisa betty margaret sandra ashley kimberly emily donna michelle carol amanda melissa maria
ana carmen rosa laura sofia lucia isabel elena marta anna petra sabine monika julia claudia sophie camille
nathalie wei li ming jun hui yan xin lei jing chen yuki hiro kenji takashi akira raj amit priya anil sunil
ahmed mohammed ali omar hassan fatima aisha ivan sergei olga natasha dmitri tom tim jim bob bill joe sam ben
dan dave steve chris mike nick matt alex adam luke jake ryan kyle brandon justin tyler
""".split())
_NAME_TOKEN = re.compile(r"^[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’\-]+\.?$")
_INITIAL = re.compile(r"^[A-Z]\.?$")
PERSONAL_WARNING = ("Looks like people's names. Remove personal data from the file before importing; this column "
                    "is not imported unless you choose to.")
HIDDEN_SAMPLE = "(hidden: looks like people's names)"


def _is_person_name(v: Any) -> bool:
    """"John Smith", "Smith, John", "J. Smith": a first name from a fixed list, or an initial, plus a surname."""
    t = (as_text(v) or "").strip()
    if not t or len(t) > 40 or any(c.isdigit() for c in t):
        return False
    if "," in t:
        last, _, first = (x.strip() for x in t.partition(","))
        toks = [first.split(" ")[0] if first else "", *last.split(" ")]
    else:
        toks = t.split()
        if len(toks) < 2 or len(toks) > 3:
            return False
    toks = [x for x in toks if x]
    if len(toks) < 2 or not all(_NAME_TOKEN.match(x) or _INITIAL.match(x) for x in toks):
        return False
    head = toks[0].rstrip(".").lower()
    return head in _FIRST_NAMES or bool(_INITIAL.match(toks[0]))


def looks_like_person_column(header: str, vals: Sequence[Any]) -> bool:
    """A column of people's names: the header names a person, or most values read as names."""
    if not vals:
        return False
    key = fold_header(header)
    if key in _PERSON_HEADERS:
        return True
    return len(vals) >= 2 and _share(vals, _is_person_name) >= 0.6 or (len(vals) == 1 and _is_person_name(vals[0]))


def _is_code_header(h: str) -> bool:
    k = fold_header(h)
    return bool(re.search(r"(code|id|num|number|no|nr|tag)$", k)) and not k.endswith(("name", "desc", "description"))


def _is_negative(v: Any) -> bool:
    if isinstance(v, bool):
        return False
    if isinstance(v, (int, float)):
        return v < 0
    return bool(re.match(r"^\s*-\s*\d", str(v or "")))


def _state_of(v: Any) -> Optional[str]:
    """stop | run | None for a machine-state cell."""
    k = fold_header(as_text(v) or "")
    if k in _STOP_STATES:
        return "stop"
    if k in _RUN_STATES:
        return "run"
    return None


def _unit_of_header(header: str) -> Optional[str]:
    """The unit a duration header names. ``parser.tables`` misses "(s)" and "[sec]" at the end of a header."""
    u = duration_unit_for_header(header)
    if u:
        return u
    h = header.strip().lower()
    if re.search(r"[\(\[](s|sec|secs|seconds?)[\)\]]\s*$", h):
        return "seconds"
    if re.search(r"[\(\[](m|min|mins|minutes?)[\)\]]\s*$", h):
        return "minutes"
    if re.search(r"[\(\[](h|hr|hrs|hours?)[\)\]]\s*$", h):
        return "hours"
    return None


class MappingInvalid(ValueError):
    """The confirmed mapping cannot be imported (unknown field, a field twice, a required field missing)."""

    def __init__(self, message: str, *, missing: Sequence[str] = (), field_name: Optional[str] = None):
        super().__init__(message)
        self.missing = list(missing)
        self.field = field_name


# ---- proposal ------------------------------------------------------------------------------------------

Origin = Literal["saved", "header", "values", "unplaced", "ai", "person"]


@dataclass(frozen=True)
class ColumnProposal:
    index: int
    header: str
    field: Optional[str]            # None: no rule could place it (the AI may propose; default is a note)
    origin: Origin
    reason: str
    samples: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class MappingProposal:
    target: str
    columns: tuple[ColumnProposal, ...]
    signature: str
    date_order: str
    date_order_reason: str
    missing: tuple[str, ...]        # required groups no column fills, as "end or duration"
    target_reason: str

    @property
    def unplaced(self) -> list[ColumnProposal]:
        return [c for c in self.columns if c.field is None]

    def as_mapping(self) -> dict[str, str]:
        """header -> field with unplaced columns kept as notes (what a person confirms, column by column)."""
        return {c.header: c.field or NOTES for c in self.columns}


def header_signature(headers: Sequence[str]) -> str:
    """The shape of a table: its folded headers in order. A changed header changes the signature."""
    return hashlib.sha256("|".join(fold_header(h) or f"#{i}" for i, h in enumerate(headers)).encode()).hexdigest()[:32]


def missing_for(target: str, placed: Sequence[Any] | set) -> list[str]:
    """The required groups no placed field fills, as "end or duration". A state column (one row per state
    change) ends each stop at the next Running row, so it stands in for the end and the duration."""
    have = set(placed) | ({"end", "duration"} if "state" in placed else set())
    return [" or ".join(g) for g in REQUIRED[target] if not have & set(g)]


def fields_for(target: str) -> list[str]:
    return [f for f in TARGET_FIELDS[target] if f != NOTES]


def _samples(t: AnyTable, i: int) -> tuple[str, ...]:
    out: list[str] = []
    for v in t.column(i):
        s = as_text(v)
        if s and s not in out:
            out.append(s[:60])
        if len(out) >= MAX_SAMPLES:
            break
    return tuple(out)


def _values(t: AnyTable, i: int) -> list[Any]:
    return [v for v in t.column(i) if not is_blank(v)]


def _share(vals: Sequence[Any], pred) -> float:
    return sum(1 for v in vals if pred(v)) / len(vals) if vals else 0.0


def _is_timestamp(v: Any, order: str) -> bool:
    return read_datetime(v, order=order).value is not None


def _is_date_only(v: Any, order: str) -> bool:
    return read_datetime(v, order=order).value is not None and not has_time(v)


def _is_time_only(v: Any) -> bool:
    return read_time_of_day(v) is not None and read_datetime(v).value is None


def _is_unit_duration(v: Any) -> bool:
    if not isinstance(v, str):
        return False
    r = read_duration(v)
    return r.minutes is not None and r.rule in ("unit_in_cell", "seconds")


def _concept_field(target: str, concept: str) -> Optional[str]:
    for fld, concepts in TARGET_FIELDS[target].items():
        if concept in concepts:
            return fld
    return None


def detect_target(t: AnyTable) -> tuple[str, str]:
    """The target the headers point to, with why. Counts first (good / bad / total: production), then
    work-order words (a work-order number, opened / closed), else stops."""
    concepts = [c[0] for c in (concept_of(h) for h in t.headers) if c]
    have = Counter(concepts)
    if have["good"] or have["bad"] or (have["total"] and not have["duration"]):
        return "production", "the headers carry part counts (good / bad / total)"
    if have["external_id"] or have["opened"] or have["closed"] or have["wo_type"]:
        return "work_orders", "the headers carry a work-order number or opened / closed dates"
    return "stops", "the headers carry start, end, duration or reason: a stop log"


def propose_mapping(t: AnyTable, target: str, *, machines: Sequence[str] = (), locale: Optional[str] = None,
                    saved: Optional[Mapping[str, str]] = None, saved_reason: str = "") -> MappingProposal:
    """One proposal per column. ``saved``: header -> field confirmed before for this source and line, used
    as is when the headers have not changed (the caller compares ``header_signature``)."""
    if target not in TARGET_FIELDS:
        raise MappingInvalid(f"unknown target {target!r}; one of {', '.join(TARGETS)}")
    sig = header_signature(t.headers)
    n = len(t.headers)
    field_of: dict[int, tuple[Optional[str], Origin, str, list[str]]] = {}
    taken: dict[str, int] = {}
    _, target_reason = detect_target(t)

    if saved is not None:
        for i, h in enumerate(t.headers):
            f = saved.get(h)
            if f is None:
                f = NOTES
            field_of[i] = (f, "saved", saved_reason or "saved mapping for this source", [])
            if f not in (NOTES, SKIP):
                taken[f] = i
    else:
        # 2. header words
        for i, h in enumerate(t.headers):
            c = concept_of(h)
            if not c and target == "stops" and fold_header(h) in _STATE_HEADERS and "state" not in taken \
                    and _share(_values(t, i), lambda v: _state_of(v) is not None) >= VALUE_SHARE:
                field_of[i] = ("state", "header", f"header {h!r} names the machine state and its values are "
                                                  "Running / Stopped: one row per state change", [])
                taken["state"] = i
                continue
            if not c:
                continue
            concept, lang, how = c
            f = _concept_field(target, concept)
            words = f"{LANGUAGES[lang]} header" if lang != "en" else "header"
            if f is None:
                if concept in ("action", "part", "external_id", "opened", "closed", "wo_type", "good", "bad",
                               "total", "ideal_cycle", "ideal_rate", "line", "shift", "planned"):
                    field_of[i] = (NOTES, "header", f"{words} {h!r} names {concept.replace('_', ' ')}, which "
                                                     f"{TARGET_LABELS[target].lower()} do not store: kept as a note", [])
                continue
            if f == NOTES:
                what = _NOTE_CONCEPTS.get(concept, "notes")
                field_of[i] = (NOTES, "header", f"{words} {h!r} means {what}" +
                               (", kept as a note" if concept in _NOTE_CONCEPTS else ""), [])
                continue
            if f in taken:
                j = taken[f]
                if f == "machine" and _is_code_header(t.headers[j]) != _is_code_header(h):
                    # a machine code next to a machine name: the name is matched to the line's machines, the code
                    # stays on the record as a note (brief 171)
                    code_i, name_i = (j, i) if _is_code_header(t.headers[j]) else (i, j)
                    field_of[code_i] = (NOTES, "header", f"{t.headers[code_i]!r} is the machine code; "
                                                         f"{t.headers[name_i]!r} (the name) is used to match machines, "
                                                         "the code is kept as a note", [])
                    field_of[name_i] = (f, "header", f"{words} {t.headers[name_i]!r} means machine (the name; the "
                                                     "code column is kept as a note)", [])
                    taken[f] = name_i
                    continue
                field_of[i] = (None, "unplaced", f"{words} {h!r} also reads as {FIELD_LABELS[f].lower()}, already "
                                                 f"taken by {t.headers[taken[f]]!r}", [])
                continue
            hint = "" if how == "exact" else " (starts with it)"
            field_of[i] = (f, "header", f"{words} {h!r} means {FIELD_LABELS[f].lower()}{hint}", [])
            taken[f] = i

    # date order from every date-ish column
    date_cols = [i for i, (f, *_rest) in field_of.items() if f in _DATE_FIELDS]
    if not date_cols:
        date_cols = list(range(n))
    order = column_date_order([v for i in date_cols for v in _values(t, i)], locale)

    if saved is None:
        # "Start Date" + "Start Time": the date-only one is the date
        for f in ("start", "end", "opened_at", "closed_at"):
            if f not in taken:
                continue
            i = taken[f]
            vals = _values(t, i)
            if vals and _share(vals, lambda v: _is_date_only(v, order.order)) >= VALUE_SHARE:
                twin = next((j for j, (g, o, *_r) in field_of.items() if g is None and o == "unplaced"
                             and j != i and concept_of(t.headers[j]) and concept_of(t.headers[j])[0]
                             in TARGET_FIELDS[target][f]), None)
                if twin is not None and "date" in TARGET_FIELDS[target] and "date" not in taken:
                    tv = _values(t, twin)
                    if tv and _share(tv, _is_time_only) >= VALUE_SHARE:
                        field_of[i] = ("date", "values", f"{t.headers[i]!r} holds dates only and "
                                                         f"{t.headers[twin]!r} the times: it is the date", [])
                        taken["date"] = i
                        field_of[twin] = (f, "values", f"{t.headers[twin]!r} holds the {FIELD_LABELS[f].lower()} "
                                                       "times of day", [])
                        taken[f] = twin

        # 3. value shapes for what the headers did not place
        refs = [NameRef(str(k), m) for k, m in enumerate(machines)]
        for i in range(n):
            if i in field_of and field_of[i][0] is not None:
                continue
            if target == "stops" and fold_header(t.headers[i]) in _PERSON_HEADERS:      # never placed by what the values look like
                continue
            vals = _values(t, i)
            if not vals:
                continue
            got = _by_values(t, i, vals, target, taken, refs, order.order)
            if got:
                f, why = got
                field_of[i] = (f, "values", why, [])
                taken[f] = i

    # shape checks on placed columns (warnings, never silent changes)
    cols: list[ColumnProposal] = []
    for i, h in enumerate(t.headers):
        f, origin, why, warn = field_of.get(i, (None, "unplaced", "no header word or value shape places it", []))
        vals = _values(t, i)
        w = list(warn)
        if f in ("start", "end", "opened_at", "closed_at") and vals:
            ok = _share(vals, lambda v: _is_timestamp(v, order.order) or _is_time_only(v))
            if ok < VALUE_SHARE:
                w.append(f"only {round(ok * 100)}% of the values read as dates or times")
            if _share(vals, _is_time_only) >= VALUE_SHARE and "date" not in taken:
                w.append("times of day only and no date column: map a date column")
        if f in ("duration", "downtime", "interval") and vals:
            unit = _unit_of_header(h)
            ok = _share(vals, lambda v: read_duration(v, unit=unit or "minutes").minutes is not None)
            if ok < VALUE_SHARE:
                w.append(f"only {round(ok * 100)}% of the values read as durations")
        if f in ("good", "bad", "total") and vals:
            ok = _share(vals, lambda v: read_count(v)[0] is not None)
            if ok < VALUE_SHARE:
                w.append(f"only {round(ok * 100)}% of the values read as whole counts")
        samples = _samples(t, i)
        if target == "stops" and f in (None, NOTES, "shift") and looks_like_person_column(h, vals):
            # Shift and crew are context, never a person; a column of names is flagged and left out by default.
            w.append(PERSONAL_WARNING)
            f, samples = SKIP, (HIDDEN_SAMPLE,)
            origin = "header" if fold_header(h) in _PERSON_HEADERS else "values"
            why = f"{h!r} looks like people's names: not imported, as personal data is never stored"
        cols.append(ColumnProposal(i, h, f, origin, why, samples, tuple(w)))

    missing = tuple(missing_for(target, {c.field for c in cols}))
    return MappingProposal(target, tuple(cols), sig, order.order, order.reason, missing, target_reason)


def _by_values(t: AnyTable, i: int, vals: Sequence[Any], target: str, taken: Mapping[str, int],
               refs: Sequence[NameRef], order: str) -> Optional[tuple[str, str]]:
    fields = TARGET_FIELDS[target]
    h = t.headers[i]
    if target == "stops" and "state" not in taken and fold_header(h) in _STATE_HEADERS \
            and _share(vals, lambda v: _state_of(v) is not None) >= VALUE_SHARE:
        return "state", f"{h!r} holds machine states such as {as_text(vals[0])!r}"
    # machine names of this line
    if "machine" in fields and "machine" not in taken and refs:
        distinct = sorted({str(as_text(v)) for v in vals})
        if distinct:
            hits = [d for d in distinct
                    if max(name_score(normalise_machine_name(d), normalise_machine_name(r.name)) for r in refs) >= 0.5]
            if len(hits) / len(distinct) >= MACHINE_SHARE:
                return "machine", (f"{len(hits)} of {len(distinct)} values match this line's machines "
                                   f"({', '.join(sorted({r.name for r in refs})[:3])}...)")
    # timestamps
    if _share(vals, lambda v: _is_timestamp(v, order)) >= VALUE_SHARE:
        for f in ("start", "end") if target != "work_orders" else ("opened_at", "closed_at"):
            if f not in taken:
                return f, f"{h!r} holds timestamps; first free time field: {FIELD_LABELS[f].lower()}"
    if _share(vals, _is_time_only) >= VALUE_SHARE and "date" in taken:
        for f in ("start", "end"):
            if f in fields and f not in taken:
                return f, f"{h!r} holds times of day next to the date column: {FIELD_LABELS[f].lower()}"
    # durations written with a unit
    dur = {"stops": "duration", "work_orders": "downtime", "production": "interval"}[target]
    if dur not in taken and _share(vals, _is_unit_duration) >= VALUE_SHARE:
        return dur, f"{h!r} holds durations with a unit (such as {as_text(vals[0])!r})"
    # fault codes
    code = {"stops": "fault_code", "work_orders": "failure_code"}.get(target)
    if code and code not in taken and _share(vals, lambda v: isinstance(v, str) and bool(_CODE.match(v.strip()))) \
            >= VALUE_SHARE:
        return code, f"{h!r} holds short codes such as {as_text(vals[0])!r}"
    return None


# ---- confirmed mapping ---------------------------------------------------------------------------------

def check_mapping(headers: Sequence[str], mapping: Mapping[str, str], target: str) -> dict[int, str]:
    """index -> field for a person's confirmed mapping (header -> field). Every header must be confirmed;
    each field once (notes and skip any number of times); the required fields present."""
    if target not in TARGET_FIELDS:
        raise MappingInvalid(f"unknown target {target!r}")
    allowed = set(TARGET_FIELDS[target]) | {SKIP}
    out: dict[int, str] = {}
    used: dict[str, str] = {}
    for i, h in enumerate(headers):
        if h not in mapping:
            raise MappingInvalid(f"column {h!r} is not confirmed: choose a field, keep it as a note or skip it",
                                 field_name=h)
        f = mapping[h]
        if f not in allowed:
            raise MappingInvalid(f"{f!r} is not a field of {TARGET_LABELS[target].lower()}", field_name=h)
        if f not in (NOTES, SKIP):
            if f in used:
                raise MappingInvalid(f"{FIELD_LABELS[f]} is mapped twice ({used[f]!r} and {h!r})", field_name=f)
            used[f] = h
        out[i] = f
    missing = missing_for(target, set(used))
    if missing:
        raise MappingInvalid(f"map a column to: {'; '.join(missing)}", missing=missing)
    return out


# ---- convert -------------------------------------------------------------------------------------------

ROW_SKIPS: dict[str, str] = {
    "no_start": "no start time",
    "unreadable_start": "start time not readable",
    "no_end": "no end time and no duration (an open stop): not counted",
    "unreadable_end": "end time not readable",
    "end_before_start": "ends before it starts",
    "too_long": "lasts more than 7 days (a typo or an open stop)",
    "unreadable_duration": "duration not readable",
    "negative_duration": "negative duration",
    "unknown_state": "a machine state that is not Running or Stopped (not counted as a stop)",
    "repeat_state": "the machine was already in this state (the first row of the stop is kept)",
    "run_without_stop": "Running with no stop before it, so there is no stop to end",
    "other_line": "belongs to another line",
    "duplicate_event": "same machine and start as an earlier row",
    "no_counts": "no good or total count",
    "bad_count": "a count that is not a whole number",
    "no_interval": "no end of the counting interval",
    "no_opened": "no opened date",
    "unreadable_opened": "opened date not readable",
}


@dataclass(frozen=True)
class RowSkip:
    row: int
    code: str                       # parser.tables SKIP_REASONS key (file) or ROW_SKIPS key (rules)
    reason: str
    stage: str                      # file | rules


@dataclass(frozen=True)
class StopRecord:
    source_row: int
    start: datetime
    end: datetime
    minutes: int
    end_rule: str                   # end | duration | next_day (end time after midnight) | state_change
    machine: Optional[str]
    line: Optional[str]
    fault_code: Optional[str]
    reason: Optional[str]
    action: Optional[str]
    shift: Optional[str]
    planned: bool
    notes: Optional[str]
    oee_loss: Optional[bool] = None     # None -> not planned (brief 163: "Planned - Included in OEE" is both)

    def __post_init__(self) -> None:
        if self.oee_loss is None:
            object.__setattr__(self, "oee_loss", not self.planned)

    def reason_text(self) -> Optional[str]:
        """What the stop log said in words, with the action, shift and notes kept (nothing dropped)."""
        parts = [p for p in (self.reason, f"Action: {self.action}" if self.action else None,
                             f"Shift: {self.shift}" if self.shift else None, self.notes) if p]
        return " · ".join(parts)[:4000] or None

    def as_downtime_event(self, line_ref: Optional[str]) -> DowntimeEvent:
        return DowntimeEvent(start=self.start, end=self.end, machine_ref=self.machine, line_ref=line_ref,
                             reason_code=self.fault_code, reason_text=self.reason_text(), planned=self.planned,
                             oee_loss=self.oee_loss,
                             source_row=self.source_row)


@dataclass(frozen=True)
class CountRecord:
    source_row: int
    start: datetime
    end: datetime
    shift: Optional[str]
    machine: Optional[str]
    line: Optional[str]
    good: int
    bad: int
    ideal_cycle_seconds: Optional[float]
    notes: Optional[str]

    def as_production_run(self, line_ref: Optional[str], ideal_cycle_seconds: float) -> ProductionRun:
        return ProductionRun(start=self.start, end=self.end, shift=self.shift, line_ref=line_ref,
                             machine_ref=self.machine, good=self.good, scrap=self.bad,
                             ideal_cycle_seconds=self.ideal_cycle_seconds or ideal_cycle_seconds,
                             source_row=self.source_row)


@dataclass
class Conversion:
    target: str
    readings: list[ColumnNote] = field(default_factory=list)   # columns that read both ways (brief 394)
    stops: list[StopRecord] = field(default_factory=list)
    work_orders: list[WorkOrder] = field(default_factory=list)
    counts: list[CountRecord] = field(default_factory=list)
    skipped: list[RowSkip] = field(default_factory=list)
    notes_columns: list[str] = field(default_factory=list)
    skipped_columns: list[str] = field(default_factory=list)
    date_order: str = "month_first"
    duration_units: dict[str, str] = field(default_factory=dict)   # header -> unit and why
    data_rows: int = 0

    @property
    def records(self) -> list[Any]:
        return {"stops": self.stops, "work_orders": self.work_orders, "production": self.counts}[self.target]

    def summary(self) -> dict[str, Any]:
        """Counts by reason, file-level and row-level, so nothing is hidden."""
        by: dict[str, dict[str, Any]] = {}
        for s in self.skipped:
            base = ROW_SKIPS.get(s.code) or SKIP_REASONS.get(s.code) or s.code
            e = by.setdefault(s.code, {"code": s.code, "stage": s.stage, "reason": base,
                                       "count": 0, "rows": []})
            e["count"] += 1
            if len(e["rows"]) < MAX_ROWS_LISTED:
                e["rows"].append(s.row)
        return {"data_rows": self.data_rows, "imported": len(self.records), "skipped": sum(
            e["count"] for e in by.values()), "reasons": sorted(by.values(), key=lambda e: (-e["count"], e["code"])),
            "notes_columns": list(self.notes_columns), "skipped_columns": list(self.skipped_columns)}


def _text(v: Any, limit: int = 500) -> Optional[str]:
    s = as_text(v)
    return s[:limit] if s else None


_PLANNED_NO = ("unplanned", "not planned", "no planificado", "no programado", "ungeplant", "non planifie",
               "nao planejado", "breakdown", "failure", "fault", "falla", "averia", "no", "n", "false", "0", "u")
_PLANNED_YES = ("planned", "scheduled", "planificado", "programado", "geplant", "planifie", "planejado",
                "changeover", "setup", "cip", "break", "yes", "y", "si", "sí", "true", "1", "p", "cambio de formato")


_UNIT_MIN = {"seconds": 1 / 60, "minutes": 1.0, "hours": 60.0, "days": 1440.0}


def _exact_minutes(v: Any, unit: str, decimal: Optional[str] = None) -> Optional[float]:
    """A plain number of minutes (or seconds, hours, days) kept to the second: read_duration rounds to whole
    minutes, which loses about 0.3 min per stop on exports with decimal durations. None for anything else."""
    if isinstance(v, bool):
        return None
    if isinstance(v, time):
        return round(v.hour * 60 + v.minute + v.second / 60, 4)
    if isinstance(v, (int, float)):
        n = float(v)
    else:
        t = (as_text(v) or "").strip()
        if m := re.fullmatch(r"(\d+):([0-5]\d):([0-5]\d)", t):      # hh:mm:ss keeps its seconds
            return round(int(m[1]) * 60 + int(m[2]) + int(m[3]) / 60, 4)
        forms = number_forms(t)
        got = forms.get(decimal or ("." if "." in forms else ","))
        if got is None or t.startswith(("-", "(")) or t.endswith("-"):
            return None
        n = float(got)
    k = _UNIT_MIN.get(unit)
    return round(n * k, 4) if k and n >= 0 else None


def read_stop_class(v: Any) -> tuple[bool, bool]:
    """(planned, oee_loss) of a stop type cell (brief 163). ``read_planned`` decides planned; a planned stop is an
    OEE loss only when the label says so ("Planned - Included in OEE", ``parser.mes.stop_class``'s fixed wording);
    an unplanned stop always is."""
    planned = read_planned(v)
    if not planned:
        return False, True
    try:
        return stop_class(as_text(v) or "")
    except ValueError:
        return True, False


def read_planned(v: Any) -> bool:
    """Planned stop? Unplanned words are checked first; anything else (and blank) is unplanned, the
    conservative reading for downtime (a stop is not taken out of the count unless the log says planned)."""
    t = (as_text(v) or "").strip().lower()
    if not t or t in _PLANNED_NO or t.startswith(("unplanned", "not planned", "no plan", "un")):
        return False
    return t in _PLANNED_YES or t.startswith(("planned", "scheduled", "planif", "program", "geplant"))


def _when(v: Any, day: Optional[datetime], order: str) -> tuple[Optional[datetime], str]:
    """(timestamp, how): a full date-time, or a time of day on the row's date."""
    if is_blank(v):
        return None, "empty"
    d = read_datetime(v, order=order)
    if d.value is not None:
        if day is not None and not has_time(v) and d.value.date() == day.date():
            return d.value, "datetime"
        return d.value, "datetime"
    at = read_time_of_day(v)
    if at is not None and day is not None:
        return combine(day, at), "time_on_date"
    return None, "unreadable"


def _line_ok(value: Optional[str], line_name: Optional[str]) -> bool:
    if not value or not line_name:
        return True
    return name_score(normalise_machine_name(value), normalise_machine_name(line_name)) >= 0.75


def _wo_type(v: Any) -> str:
    t = (as_text(v) or "").lower()
    if not t:
        return "corrective"
    if re.search(r"\b(pm|prev|preventiv|preventive|preventivo|wartung|inspection|insp|lub)", t):
        return "preventive" if "insp" not in t else "inspection"
    if re.search(r"\b(cm|em|brk|corr|correctiv|breakdown|emerg|repair|falla|averia|stoer|stor)", t):
        return "corrective"
    return "other"


_NUMERIC_FIELDS = ("duration", "downtime", "interval", "good", "bad", "total", "ideal_cycle_seconds",
                   "ideal_rate_per_hour")


def convert(t: AnyTable, target: str, mapping: Mapping[int, str], *, locale: Optional[str] = None,
            line_name: Optional[str] = None, source_name: str = "table",
            duration_units: Optional[Mapping[str, str]] = None, decimal: Optional[str] = None,
            date_order: Optional[str] = None) -> Conversion:
    """Records from a confirmed mapping (``check_mapping``). Rows that cannot be imported are listed with
    their reason; the file's own skipped rows (titles, totals, blanks, duplicates) are listed first."""
    cols: dict[str, int] = {f: i for i, f in mapping.items() if f not in (NOTES, SKIP)}
    note_cols = [i for i, f in mapping.items() if f == NOTES]
    out = Conversion(target=target, data_rows=len(t.rows))
    out.notes_columns = [t.headers[i] for i in note_cols]
    out.skipped_columns = [t.headers[i] for i, f in mapping.items() if f == SKIP]
    out.skipped = [RowSkip(s.row, s.code, s.reason, "file") for s in t.skipped]
    date_idx = [cols[f] for f in ("start", "end", "date", "opened_at", "closed_at") if f in cols]
    dated = [v for i in date_idx for v in t.column(i) if not is_blank(v)]
    order = column_date_order(dated, locale, date_order).order
    out.date_order = order
    if date_idx and (note := date_note(t.headers[date_idx[0]], decide_dates(
            [v for v in dated if isinstance(v, str)], choice=date_order, default=order))):
        out.readings.append(note)
    numeric = {f: [v for v in t.column(cols[f]) if isinstance(v, str)] for f in _NUMERIC_FIELDS if f in cols}
    hint = file_hint(numeric.values())
    marks: dict[str, str] = {}
    for f, values in numeric.items():
        reading = decide_numbers(values, choice=decimal, hint=hint)
        counts = f in ("good", "bad", "total")
        if reading.source != "mixed" and (not counts or reading.source in ("choice", "column")):
            marks[f] = reading.decimal
        if not counts and (note := number_note(t.headers[cols[f]], reading)):
            out.readings.append(note)
    units: dict[str, str] = {}
    for f in ("duration", "downtime", "interval"):
        if f in cols:
            h = t.headers[cols[f]]
            u = (duration_units or {}).get(h) or _unit_of_header(h)
            why = "named in the header" if u else ""
            if not u:
                u, why = guess_plain_unit(t.column(cols[f]))
            units[f] = u
            out.duration_units[h] = f"{u} ({why})" if why else u

    def get(row, f):
        i = cols.get(f)
        return row.cells[i] if i is not None and i < len(row.cells) else None

    def notes(row) -> Optional[str]:
        bits = [f"{t.headers[i]}: {_text(row.cells[i], 300)}" for i in note_cols
                if i < len(row.cells) and not is_blank(row.cells[i])]
        return "; ".join(bits)[:2000] or None

    def skip(row, code, detail: Optional[str] = None):
        reason = ROW_SKIPS[code] + (f" ({detail})" if detail else "")
        out.skipped.append(RowSkip(row.source_row, code, reason, "rules"))

    seen: dict[tuple, int] = {}
    pair_states = target == "stops" and "state" in cols and "end" not in cols and "duration" not in cols
    state_rows: list[tuple[Any, datetime, str]] = []      # (row, when, stop | run), for pairing
    for row in t.rows:
        line = _text(get(row, "line"), 200)
        if line and not _line_ok(line, line_name):
            skip(row, "other_line", line[:40])
            continue
        day_v = get(row, "date")
        day = read_datetime(day_v, order=order).value if not is_blank(day_v) else None
        if target == "work_orders":
            _work_order(out, row, get, notes, skip, day, order, units, source_name, marks)
            continue
        start_v = get(row, "start")
        if pair_states:
            when, how = _when(start_v, day, order)
            if when is None:
                skip(row, "no_start" if how == "empty" else "unreadable_start",
                     None if how == "empty" else str(_text(start_v, 30)))
                continue
            kind = _state_of(get(row, "state"))
            if kind is None:
                skip(row, "unknown_state", str(_text(get(row, "state"), 30)))
                continue
            state_rows.append((row, when, kind))
            continue
        if is_blank(start_v) and target == "production" and day is not None:
            start, how = day, "date"
        else:
            start, how = _when(start_v, day, order)
        if start is None:
            skip(row, "no_start" if how == "empty" else "unreadable_start",
                 None if how == "empty" else str(_text(start_v, 30)))
            continue
        end_v = get(row, "end")
        end, end_how = _when(end_v, day or start.replace(hour=0, minute=0, second=0), order)
        if end_how == "unreadable":
            skip(row, "unreadable_end", str(_text(end_v, 30)))
            continue
        end_rule = "end"
        if end is not None and end < start and end_how == "time_on_date":
            end, end_rule = end + timedelta(days=1), "next_day"
        dur_f = {"stops": "duration", "production": "interval"}[target]
        if end is not None and target == "stops" and dur_f in cols and not is_blank(get(row, dur_f)):
            # Exports such as Evocon cut end times to the minute but give the exact duration: when the two
            # agree within a minute, the duration wins (brief 160 measured a 24.6% gap without this).
            exact = _exact_minutes(get(row, dur_f), units.get(dur_f, "minutes"), marks.get(dur_f))
            if exact is not None and abs((end - start).total_seconds() / 60 - exact) <= 1:
                end, end_rule = start + timedelta(minutes=exact), "duration"
        if end is None and dur_f in cols and _is_negative(get(row, dur_f)):
            skip(row, "negative_duration", str(_text(get(row, dur_f), 30)))
            continue
        if end is None and dur_f in cols and not is_blank(get(row, dur_f)):
            d = read_duration(get(row, dur_f), unit=units.get(dur_f, "minutes"), decimal=marks.get(dur_f))
            if d.minutes is None:
                skip(row, "unreadable_duration", str(_text(get(row, dur_f), 30)))
                continue
            exact = _exact_minutes(get(row, dur_f), units.get(dur_f, "minutes"), marks.get(dur_f)) if target == "stops" else None
            end, end_rule = start + timedelta(minutes=exact if exact is not None else d.minutes), "duration"
        if end is None:
            if target == "production" and how == "date":
                end, end_rule = start + timedelta(days=1), "duration"
            else:
                skip(row, "no_end" if target == "stops" else "no_interval")
                continue
        if end < start:
            skip(row, "end_before_start")
            continue
        minutes = int(round((end - start).total_seconds() / 60))
        machine = _text(get(row, "machine"), 200)
        if target == "stops":
            if minutes > MAX_STOP_MINUTES:
                skip(row, "too_long")
                continue
            key = ((machine or "").lower(), start)
            if key in seen:
                skip(row, "duplicate_event", f"row {seen[key]}")
                continue
            seen[key] = row.source_row
            planned, oee_loss = read_stop_class(get(row, "planned"))
            out.stops.append(StopRecord(
                source_row=row.source_row, start=start, end=end, minutes=minutes, end_rule=end_rule,
                machine=machine, line=line, fault_code=_text(get(row, "fault_code"), 40),
                reason=_text(get(row, "reason"), 1000), action=_text(get(row, "action"), 1000),
                shift=_text(get(row, "shift"), 40), planned=planned, oee_loss=oee_loss, notes=notes(row)))
        else:
            good, p1 = read_count(get(row, "good"), decimal=marks.get("good"))
            bad, p2 = read_count(get(row, "bad"), decimal=marks.get("bad"))
            total, p3 = read_count(get(row, "total"), decimal=marks.get("total"))
            if p1 or p2 or p3:
                skip(row, "bad_count", p1 or p2 or p3)
                continue
            if good is None and total is not None:
                good = max(total - (bad or 0), 0)
            if good is None:
                skip(row, "no_counts")
                continue
            ideal = read_number(get(row, "ideal_cycle_seconds"), decimal=marks.get("ideal_cycle_seconds"))
            rate = read_number(get(row, "ideal_rate_per_hour"), decimal=marks.get("ideal_rate_per_hour"))
            if ideal is None and rate:
                ideal = 3600 / rate
            out.counts.append(CountRecord(row.source_row, start, end, _text(get(row, "shift"), 40), machine, line,
                                          good, bad or 0, ideal if ideal and ideal > 0 else None, notes(row)))
    if pair_states:
        _pair_states(out, state_rows, get, notes, skip)
    return out


def _pair_states(out: Conversion, rows: list, get, notes, skip) -> None:
    """One row per state change (Running / Stopped / Running): a stop runs from a Stopped row to the next Running
    row of the same machine. A Stopped row with no Running after it is an open stop (listed, not counted); a
    Running row with no stop before it and a second Stopped row in a row are listed too. Nothing is dropped
    silently."""
    by_machine: dict[str, list] = {}
    for row, when, kind in rows:
        by_machine.setdefault((_text(get(row, "machine"), 200) or "").lower(), []).append((when, row.source_row, row, kind))
    stops: list[StopRecord] = []
    for items in by_machine.values():
        open_: Optional[tuple[datetime, Any]] = None
        for when, _n, row, kind in sorted(items, key=lambda x: (x[0], x[1])):
            if kind == "stop":
                if open_ is not None:
                    skip(row, "repeat_state", f"already stopped since row {open_[1].source_row}")
                else:
                    open_ = (when, row)
                continue
            if open_ is None:
                skip(row, "run_without_stop")
                continue
            start, srow = open_
            open_ = None
            minutes = int(round((when - start).total_seconds() / 60))
            if minutes > MAX_STOP_MINUTES:
                skip(srow, "too_long")
                continue
            planned, oee_loss = read_stop_class(get(srow, "planned"))
            stops.append(StopRecord(
                source_row=srow.source_row, start=start, end=when, minutes=minutes, end_rule="state_change",
                machine=_text(get(srow, "machine"), 200), line=_text(get(srow, "line"), 200),
                fault_code=_text(get(srow, "fault_code"), 40), reason=_text(get(srow, "reason"), 1000),
                action=_text(get(srow, "action"), 1000), shift=_text(get(srow, "shift"), 40), planned=planned,
                oee_loss=oee_loss, notes=notes(srow)))
        if open_ is not None:
            skip(open_[1], "no_end", "still stopped at the last row of the file")
    out.stops.extend(sorted(stops, key=lambda r: r.source_row))
    out.skipped.sort(key=lambda r: (r.stage != "file", r.row))


def _work_order(out: Conversion, row, get, notes, skip, day, order, units, source_name, marks) -> None:
    opened_v = get(row, "opened_at")
    opened, how = _when(opened_v, day, order)
    if opened is None:
        skip(row, "no_opened" if how == "empty" else "unreadable_opened",
             None if how == "empty" else str(_text(opened_v, 30)))
        return
    closed, c_how = _when(get(row, "closed_at"), day or opened, order)
    if closed is not None and closed < opened:
        if c_how == "time_on_date":
            closed += timedelta(days=1)
        else:
            skip(row, "end_before_start")
            return
    dt = None
    if not is_blank(get(row, "downtime")):
        d = read_duration(get(row, "downtime"), unit=units.get("downtime", "hours"), decimal=marks.get("downtime"))
        dt = d.minutes
    machine = _text(get(row, "machine"), 200)
    desc = _text(get(row, "description"), 2000)
    extra = notes(row)
    description = " · ".join(p for p in (desc, extra) if p)[:4000] or None
    ext = _text(get(row, "external_id"), 100)
    if not ext:
        h = hashlib.sha256(f"{source_name}|{machine}|{opened.isoformat()}|{desc}".encode()).hexdigest()[:12]
        ext = f"T-{h.upper()}"
    part_raw = _text(get(row, "part"), 100)
    part = None
    if part_raw:

        part = normalize_catalog_number(part_raw)[0] or None
    out.work_orders.append(WorkOrder(
        external_id=ext, opened_at=opened, closed_at=closed, asset_ref=machine, part_ref=part, description=description,
        failure_code=_text(get(row, "failure_code"), 40), downtime_minutes=dt, type=_wo_type(get(row, "type")),
        source_row=row.source_row, raw_part_ref=part_raw))


# ---- machines ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class MachineMatch:
    raw: str
    machine: Optional[str]          # the line's machine name when applied
    status: str                     # alias | auto | review | none
    score: float
    rows: int
    machine_id: Optional[str] = None


def match_machines(raw_names: Sequence[Optional[str]], machines: Sequence[tuple[str, str]],
                   aliases: Mapping[str, str] | None = None) -> dict[str, MachineMatch]:
    """raw name -> match against the line's machines ((id, name) pairs) with ``parser.messy``'s fixed scoring;
    a person's confirmed alias wins. Only alias and high-score matches are applied; the rest are kept as
    written and listed for review.

    Names in any script (brief 163): before the scoring, which reads Latin letters only, a raw name whose
    Unicode-normalised, case-folded words (``parser.mes.name_key``) equal exactly one machine's is applied
    (``auto``, score 1). Accents count only when two machines differ by them alone; a tie is left to review."""
    counts = Counter(n for n in raw_names if n)
    alias = aliases or {}
    accented: dict[str, list[tuple[str, str]]] = {}
    plain: dict[str, list[tuple[str, str]]] = {}
    for mid, name in sorted(machines):
        if name_key(name, accents=True, words=True):
            accented.setdefault(name_key(name, accents=True, words=True), []).append((mid, name))
            plain.setdefault(name_key(name, words=True), []).append((mid, name))
    out: dict[str, MachineMatch] = {}
    rest: Counter = Counter()
    for raw, n in counts.items():
        hits = accented.get(name_key(raw, accents=True, words=True)) or plain.get(name_key(raw, words=True)) or []
        if len(hits) == 1 and normalise_machine_name(raw) not in alias:
            out[raw] = MachineMatch(raw, hits[0][1], "auto", 1.0, n, hits[0][0])
        else:
            rest[raw] = n
    refs = [NameRef(i, n) for i, n in machines]
    got = match_machine_names(rest, refs, aliases=alias, rows=rest)
    out.update({m.raw: MachineMatch(m.raw, m.machine if m.applied else None, m.status, m.score, m.rows,
                                    m.machine_id if m.applied else None) for m in got})
    return out


# ---- preview -------------------------------------------------------------------------------------------

def _iso(d: Optional[datetime]) -> Optional[str]:
    return d.isoformat().replace("+00:00", "Z") if d else None


def preview_rows(conv: Conversion, *, machines: Mapping[str, MachineMatch] | None = None,
                 ideal_cycle_seconds: Optional[float] = None, n: int = PREVIEW_ROWS) -> list[dict[str, Any]]:
    """The first ``n`` records exactly as they will be stored."""
    ms = machines or {}

    def mach(raw: Optional[str]) -> dict[str, Any]:
        m = ms.get(raw or "")
        return {"machine_raw": raw, "machine": m.machine if m and m.machine else None,
                "machine_status": m.status if m else ("none" if raw else "missing")}

    out: list[dict[str, Any]] = []
    for r in conv.records[:n]:
        if conv.target == "stops":
            out.append({"source_row": r.source_row, "started_at": _iso(r.start), "ended_at": _iso(r.end),
                        "minutes": r.minutes, "end_rule": r.end_rule, **mach(r.machine), "fault_code": r.fault_code,
                        "reason_text": r.reason_text(), "planned": r.planned, "oee_loss": r.oee_loss})
        elif conv.target == "work_orders":
            out.append({"source_row": r.source_row, "external_id": r.external_id, "opened_at": _iso(r.opened_at),
                        "closed_at": _iso(r.closed_at), **mach(r.asset_ref), "description": r.description,
                        "failure_code": r.failure_code, "downtime_minutes": r.downtime_minutes, "type": r.type,
                        "part": r.raw_part_ref})
        else:
            out.append({"source_row": r.source_row, "started_at": _iso(r.start), "ended_at": _iso(r.end),
                        "shift": r.shift, **mach(r.machine), "good": r.good, "bad": r.bad,
                        "ideal_cycle_seconds": r.ideal_cycle_seconds or ideal_cycle_seconds, "notes": r.notes})
    return out


__all__ = [
    "FIELD_HELP", "FIELD_LABELS", "METHOD_VERSION", "NOTES", "PREVIEW_ROWS", "REQUIRED", "ROW_SKIPS", "SKIP",
    "TARGETS", "TARGET_FIELDS", "TARGET_LABELS", "ColumnProposal", "Conversion", "CountRecord", "MachineMatch",
    "MappingInvalid", "MappingProposal", "RowSkip", "StopRecord", "Target", "check_mapping", "convert",
    "detect_target", "fields_for", "header_signature", "match_machines", "missing_for", "preview_rows", "propose_mapping",
    "read_planned", "read_stop_class",
]
