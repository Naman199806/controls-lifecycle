"""Line readiness (brief 126): how well Racklore knows one line, and the short list that makes it better.

Pure and deterministic. The caller (the store's read-only queries) hands in plain counts per machine; this module
turns them into a 0-100 score built from eight weighted parts, a ranked list of fixes ("Top 10"), and a plain-words
"what I can answer today / what I can't yet" per machine. No LLM, no I/O. Nothing here says a part is compatible or
safe to install: it only measures how much data exists so a person knows what to add.

Score = sum(weight x ratio) over the parts below, rounded. A fix's ``points`` is exactly the score it would add if
done (before rounding), and ``unlocks`` is the number of answers it makes possible, so the list ranks the same way a
person would: most answers first, then biggest score gain, then machine name (stable order).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

FixKind = Literal["upload_manual", "load_plc", "match_parts", "add_spare_stock", "add_guide", "connect_kpi",
                  "set_stewards", "import_fault_history", "add_machines"]

# Weights are shown to the user and sum to 100.
PART_WEIGHTS: dict[str, int] = {
    "manuals": 20,          # machines with a manual we have read
    "plc": 15,              # machines with a PLC project loaded
    "catalog": 15,          # parts with a normalized catalog number
    "spares": 15,           # parts with a spare in stock and a shelf location
    "fault_history": 10,    # months of fault history (capped at HISTORY_TARGET_MONTHS)
    "guides": 10,           # machines with a line main guide
    "kpi": 10,              # KPI feed connected
    "stewards": 5,          # owner and backup set (brief 121)
}
PART_LABELS: dict[str, str] = {
    "manuals": "Machines with a manual",
    "plc": "Machines with a PLC project loaded",
    "catalog": "Parts with a catalog number",
    "spares": "Parts with a spare in stock and a location",
    "fault_history": "Months of fault history",
    "guides": "Machines with a line main guide",
    "kpi": "KPI feed connected",
    "stewards": "Owner and backup set",
}
HISTORY_TARGET_MONTHS = 6
MAX_FIXES = 10


@dataclass(frozen=True)
class MachineFacts:
    machine_id: str
    name: str
    has_manual: bool = False        # a manual that has been read (parsed), so answers can cite it
    has_plc: bool = False           # a PLC project version is loaded
    parts_total: int = 0            # devices recorded on the machine
    parts_matched: int = 0          # of those, with a normalized catalog number in the catalog
    parts_stocked: int = 0          # of the matched, with a spare in stock AND a shelf location
    fault_events: int = 0           # past faults on record (work orders + unplanned stops)
    fault_months: int = 0           # distinct months those faults span
    has_guide: bool = False         # a released line-main guide exists for the machine


@dataclass(frozen=True)
class LineFacts:
    line_id: str
    line_name: str
    machines: list[MachineFacts]
    kpi_feed: bool = False
    steward_owner: bool = False
    steward_backup: bool = False
    fault_months: int = 0           # months of fault history across the line


@dataclass(frozen=True)
class ReadinessPart:
    key: str
    label: str
    weight: int
    have: int
    total: int
    ratio: float
    points: float                   # weight x ratio


@dataclass(frozen=True)
class ReadinessFix:
    rank: int
    kind: FixKind
    machine_id: str | None
    machine_name: str | None
    text: str
    unlocks: int                    # answers it makes possible
    points: float                   # score it would add


@dataclass(frozen=True)
class Capability:
    text: str
    fix_kind: FixKind | None = None     # on "cannot" items: the fix that turns it into a "can"


@dataclass(frozen=True)
class MachineReadiness:
    machine_id: str
    name: str
    can: list[Capability]
    cannot: list[Capability]


@dataclass(frozen=True)
class ReadinessResult:
    line_id: str
    line_name: str
    score: int
    parts: list[ReadinessPart]
    fixes: list[ReadinessFix]               # top MAX_FIXES, ranked from 1
    fixes_total: int
    machines: list[MachineReadiness]
    all_fixes: list[ReadinessFix] = field(default_factory=list, repr=False)


@dataclass(frozen=True)
class ReadinessDelta:
    before: int
    after: int
    gain: int
    parts: dict[str, float]                 # part key -> points gained
    closed: list[str]                       # fixes that were open before and are done now


# ---- helpers ------------------------------------------------------------------------------------------------

def _clean(m: MachineFacts) -> MachineFacts:
    total = max(0, m.parts_total)
    matched = min(max(0, m.parts_matched), total)
    stocked = min(max(0, m.parts_stocked), matched)
    events = max(0, m.fault_events)
    return MachineFacts(m.machine_id, m.name, m.has_manual, m.has_plc, total, matched, stocked, events,
                        min(max(0, m.fault_months), HISTORY_TARGET_MONTHS), m.has_guide)


def _ratio(have: float, total: float) -> float:
    return 0.0 if total <= 0 else min(1.0, max(0.0, have / total))


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _parts(line: LineFacts, ms: list[MachineFacts]) -> list[ReadinessPart]:
    n = len(ms)
    parts_total = sum(m.parts_total for m in ms)
    months = min(max(0, line.fault_months), HISTORY_TARGET_MONTHS)
    owner_backup = int(line.steward_owner) + int(line.steward_backup)
    raw = {
        "manuals": (sum(m.has_manual for m in ms), n),
        "plc": (sum(m.has_plc for m in ms), n),
        "catalog": (sum(m.parts_matched for m in ms), parts_total),
        "spares": (sum(m.parts_stocked for m in ms), parts_total),
        "fault_history": (months, HISTORY_TARGET_MONTHS),
        "guides": (sum(m.has_guide for m in ms), n),
        "kpi": (int(line.kpi_feed), 1),
        "stewards": (owner_backup, 2),
    }
    out = []
    for key, weight in PART_WEIGHTS.items():
        have, total = raw[key]
        r = _ratio(have, total)
        out.append(ReadinessPart(key, PART_LABELS[key], weight, int(have), int(total), r, weight * r))
    return out


def _fixes(line: LineFacts, ms: list[MachineFacts]) -> list[ReadinessFix]:
    n = len(ms)
    parts_total = sum(m.parts_total for m in ms)
    cand: list[tuple[FixKind, str | None, str | None, str, int, float]] = []
    if n == 0:
        cand.append(("add_machines", None, None,
                     "Add the machines on this line: nothing else can be answered until they exist.", 1, 0.0))
    for m in ms:
        w = PART_WEIGHTS
        if not m.has_manual:
            if m.fault_events:
                why = f"{_plural(m.fault_events, 'past fault')} would get a cited answer"
            else:
                why = "its fault codes would get a cited answer"
            cand.append(("upload_manual", m.machine_id, m.name, f"Upload the manual for {m.name}: {why}.",
                         m.fault_events, w["manuals"] / n))
        if not m.has_plc:
            cand.append(("load_plc", m.machine_id, m.name,
                         f"Load the PLC project for {m.name}: faults could be traced through its logic.",
                         m.fault_events, w["plc"] / n))
        unmatched = m.parts_total - m.parts_matched
        if unmatched:
            cand.append(("match_parts", m.machine_id, m.name,
                         f"Match {_plural(unmatched, 'part')} on {m.name} to a catalog number: "
                         f"replacements could be checked.", unmatched, w["catalog"] * unmatched / parts_total))
        unstocked = m.parts_matched - m.parts_stocked
        if unstocked:
            cand.append(("add_spare_stock", m.machine_id, m.name,
                         f"Record stock and shelf location for {_plural(unstocked, 'part')} on {m.name}: "
                         f"'is it on the shelf and where' could be answered.", unstocked,
                         w["spares"] * unstocked / parts_total))
        if not m.has_guide:
            cand.append(("add_guide", m.machine_id, m.name,
                         f"Publish a line main guide for {m.name}: the floor would get one reviewed procedure.",
                         0, w["guides"] / n))
    if n and not line.kpi_feed:
        cand.append(("connect_kpi", None, None,
                     f"Connect the KPI feed: downtime and OEE answers for {_plural(n, 'machine')}.", n,
                     float(PART_WEIGHTS["kpi"])))
    if not (line.steward_owner and line.steward_backup):
        need = "owner and a backup" if not line.steward_owner and not line.steward_backup else (
            "an owner" if not line.steward_owner else "a backup")
        missing = int(not line.steward_owner) + int(not line.steward_backup)
        cand.append(("set_stewards", None, None, f"Name {need} for this line so reviews and questions have someone.",
                     0, PART_WEIGHTS["stewards"] * missing / 2))
    months = min(max(0, line.fault_months), HISTORY_TARGET_MONTHS)
    if n and months < HISTORY_TARGET_MONTHS:
        cand.append(("import_fault_history", None, None,
                     f"Import more fault history: {_plural(months, 'month')} on record, "
                     f"{HISTORY_TARGET_MONTHS} makes repeat faults visible.", 0,
                     PART_WEIGHTS["fault_history"] * (HISTORY_TARGET_MONTHS - months) / HISTORY_TARGET_MONTHS))
    cand.sort(key=lambda c: (-c[4], -c[5], c[2] or "", c[0]))
    return [ReadinessFix(i, k, mid, name, text, unlocks, round(points, 1))
            for i, (k, mid, name, text, unlocks, points) in enumerate(cand, start=1)]


def _machine(m: MachineFacts) -> MachineReadiness:
    can: list[Capability] = []
    cannot: list[Capability] = []

    def put(ok: bool, yes: str, no: str, fix: FixKind) -> None:
        (can if ok else cannot).append(Capability(yes) if ok else Capability(no, fix))

    put(m.has_manual, "Answer fault codes with a citation from the manual.",
        "Cite the manual on a fault code: no manual has been read yet.", "upload_manual")
    put(m.has_plc, "Trace a fault through the PLC logic.",
        "Trace a fault through the PLC logic: no PLC project is loaded.", "load_plc")
    if m.parts_total == 0:
        cannot.append(Capability("Check parts on this machine: none are recorded yet.", "load_plc"))
    else:
        put(m.parts_matched == m.parts_total,
            f"Check replacements for all {_plural(m.parts_total, 'part')}.",
            f"Check replacements for {_plural(m.parts_total - m.parts_matched, 'part')} "
            f"without a catalog number.", "match_parts")
    if m.parts_matched:
        put(m.parts_stocked == m.parts_matched, "Say which spares are on the shelf and where.",
            f"Say where the spare is for {_plural(m.parts_matched - m.parts_stocked, 'part')}: "
            f"no stock or location recorded.", "add_spare_stock")
    put(m.fault_events > 0, f"Answer from {_plural(m.fault_events, 'past fault')} on this machine.",
        "Answer from past faults: none are on record.", "import_fault_history")
    put(m.has_guide, "Point to the line main guide.", "Point to a line main guide: none is published.", "add_guide")
    return MachineReadiness(m.machine_id, m.name, can, cannot)


# ---- public API ---------------------------------------------------------------------------------------------

def score_line(line: LineFacts) -> ReadinessResult:
    ms = sorted((_clean(m) for m in line.machines), key=lambda m: (m.name.lower(), m.machine_id))
    parts = _parts(line, ms)
    fixes = _fixes(line, ms)
    return ReadinessResult(
        line_id=line.line_id, line_name=line.line_name,
        score=int(round(sum(p.points for p in parts))), parts=parts, fixes=fixes[:MAX_FIXES],
        fixes_total=len(fixes), machines=[_machine(m) for m in ms], all_fixes=fixes)


def readiness_delta(before: ReadinessResult, after: ReadinessResult) -> ReadinessDelta:
    """Before / after for the trial day-25 report: score gain, points per part, fixes that got done."""
    still = {(f.kind, f.machine_id) for f in after.all_fixes}
    gained = {a.key: round(a.points - b.points, 1) for b, a in zip(before.parts, after.parts)}
    closed = [f.text for f in before.all_fixes if (f.kind, f.machine_id) not in still]
    return ReadinessDelta(before.score, after.score, after.score - before.score, gained, closed)


__all__ = [
    "HISTORY_TARGET_MONTHS", "MAX_FIXES", "PART_LABELS", "PART_WEIGHTS", "Capability", "FixKind", "LineFacts",
    "MachineFacts", "MachineReadiness", "ReadinessDelta", "ReadinessFix", "ReadinessPart", "ReadinessResult",
    "readiness_delta", "score_line",
]
