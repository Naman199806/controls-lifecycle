"""Deterministic design-for-manufacture checks. Every check names its rule and the source of the limit.

A failed check means the part cannot be approved. Checks never call a model and never judge safety: a
passing part is manufacturable by these shop rules, nothing more. ``CHECKS_VERSION`` is stored with each
part so a later rule change is visible.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal, Optional, Sequence

from cad.core.features import Features
from cad.core.materials import MATERIALS, PROCESSES

CHECKS_VERSION = "cad-dfm-1.0"
Status = Literal["pass", "fail"]

EN_1993 = "EN 1993-1-8:2005 Table 3.3 (bolted connections)"
SHEET_GUIDES = "Sheet-metal design guides (Protolabs, SendCutSend)"


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    source: str


RULES: dict[str, Rule] = {r.id: r for r in (
    Rule("CAD-MAT-1", "Material suits the process", "Material / process table (cad.core.materials)"),
    Rule("CAD-SHEET-1", "Sheet thickness within shop stock", "Process table (cad.core.materials)"),
    Rule("CAD-WALL-1", "Minimum wall / web", "Process table (cad.core.materials)"),
    Rule("CAD-HOLE-1", "Minimum hole diameter", "Process table (cad.core.materials)"),
    Rule("CAD-HOLE-2", "Hole centre to edge at least 1.2 x hole diameter", f"{EN_1993}: e1, e2 >= 1.2 d0"),
    Rule("CAD-HOLE-3", "Hole pitch at least 2.2 x hole diameter", f"{EN_1993}: p1 >= 2.2 d0"),
    Rule("CAD-HOLE-4", "Hole clear of the bend (2.5 x T + R)",
         f"{SHEET_GUIDES}: holes at least 2.5 x thickness + bend radius from a bend, or they distort"),
    Rule("CAD-BEND-1", "Inside bend radius vs thickness", "Material table (cad.core.materials)"),
    Rule("CAD-BEND-2", "Flange at least 4 x thickness", f"{SHEET_GUIDES}: minimum flange length 4 x thickness"),
    Rule("CAD-SLOT-1", "Slot travel covers the adjustment needed",
         "Template geometry: slot length beyond the bolt clearance"),
    Rule("CAD-SLIT-1", "Clamp slit width", "Process table (cad.core.materials)"),
    Rule("CAD-FIT-1", "Template geometry fits", "Template geometry (cad.templates)"),
)}


@dataclass(frozen=True)
class Check:
    rule_id: str
    title: str
    subject: str
    status: Status
    measured: Optional[float]
    required: Optional[float]
    unit: str
    message: str
    source: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _r(x: float) -> float:
    return round(float(x), 2)


def _mk(rule_id: str, subject: str, ok: bool, measured: Optional[float], required: Optional[float], message: str,
        *, unit: str = "mm", source: Optional[str] = None) -> Check:
    rule = RULES[rule_id]
    return Check(rule_id=rule_id, title=rule.title, subject=subject, status="pass" if ok else "fail",
                 measured=None if measured is None else _r(measured),
                 required=None if required is None else _r(required), unit=unit, message=message,
                 source=source or rule.source)


def run_checks(f: Features) -> list[Check]:
    """All checks for one feature set, in a stable order."""
    proc, mat = PROCESSES[f.process], MATERIALS[f.material]
    out: list[Check] = []
    ok = proc.key in mat.processes
    out.append(_mk("CAD-MAT-1", f"{mat.label} by {proc.label}", ok, None, None,
                   "Supported combination" if ok else
                   f"{mat.label} is not made by {proc.label} in this shop; use "
                   + " or ".join(PROCESSES[p].label for p in mat.processes), unit=""))
    if proc.sheet and f.sheet_thickness is not None:
        lo, hi = proc.min_thickness or 0, proc.max_thickness or 1e9
        t = f.sheet_thickness
        out.append(_mk("CAD-SHEET-1", "Sheet thickness", lo <= t <= hi, t, lo if t < lo else hi,
                       f"{t:g} mm is within {lo:g}-{hi:g} mm" if lo <= t <= hi
                       else f"{t:g} mm is outside the {lo:g}-{hi:g} mm stock for {proc.label}", source=proc.source))
    for w in f.walls:
        ok = w.width >= proc.min_wall
        out.append(_mk("CAD-WALL-1", w.name, ok, w.width, proc.min_wall,
                       f"{w.width:.2f} mm {'>=' if ok else '<'} {proc.min_wall:g} mm minimum for {proc.label}",
                       source=proc.source))
    for h in f.holes:
        need = max(proc.min_hole, f.sheet_thickness or 0) if proc.sheet else proc.min_hole
        ok = h.diameter >= need
        out.append(_mk("CAD-HOLE-1", h.name, ok, h.diameter, need,
                       f"Ø{h.diameter:g} mm {'>=' if ok else '<'} Ø{need:g} mm minimum", source=proc.source))
        need = 1.2 * h.diameter
        ok = h.edge >= need
        out.append(_mk("CAD-HOLE-2", h.name, ok, h.edge, need,
                       f"centre {h.edge:.2f} mm from the edge; needs {need:.2f} mm"
                       + ("" if ok else ": move the hole in or make the part bigger")))
        if h.pitch is not None:
            need = 2.2 * h.diameter
            ok = h.pitch >= need
            out.append(_mk("CAD-HOLE-3", h.name, ok, h.pitch, need,
                           f"pitch {h.pitch:.2f} mm; needs {need:.2f} mm"))
        if proc.sheet and h.to_bend is not None and f.bends:
            b = f.bends[0]
            need = 2.5 * b.thickness + b.inside_radius
            ok = h.to_bend >= need
            out.append(_mk("CAD-HOLE-4", h.name, ok, h.to_bend, need,
                           f"hole edge {h.to_bend:.2f} mm from the inside of the bend; needs {need:.2f} mm"))
    if proc.sheet:
        for b in f.bends:
            ratio = mat.min_bend_ratio
            if ratio is None:
                continue   # CAD-MAT-1 already fails: this material is not bent here
            need = ratio * b.thickness
            ok = b.inside_radius >= need
            out.append(_mk("CAD-BEND-1", b.name, ok, b.inside_radius, need,
                           f"inside radius {b.inside_radius:g} mm for {b.thickness:g} mm {mat.label}; needs "
                           f"{need:g} mm ({ratio:g} x T)", source=mat.bend_source))
            need = 4 * b.thickness
            for name, length in b.flanges:
                ok = length >= need
                out.append(_mk("CAD-BEND-2", name, ok, length, need,
                               f"flange {length:g} mm; needs {need:g} mm for a {b.thickness:g} mm sheet"))
    for s in f.slots:
        ok = s.travel >= s.needed
        out.append(_mk("CAD-SLOT-1", s.name, ok, s.travel, s.needed,
                       f"{s.travel:g} mm of travel for {s.needed:g} mm of adjustment"
                       + ("" if ok else ": lengthen the slot")))
    for sl in f.slits:
        ok = sl.width >= proc.min_slit
        out.append(_mk("CAD-SLIT-1", sl.name, ok, sl.width, proc.min_slit,
                       f"{sl.width:g} mm {'>=' if ok else '<'} {proc.min_slit:g} mm for {proc.label}",
                       source=proc.source))
    for fit in f.fits:
        out.append(_mk("CAD-FIT-1", fit.name, fit.ok, fit.measured, fit.required, fit.message, unit=fit.unit))
    return out


def passed(checks: Sequence[Check | dict]) -> bool:
    """True when no check failed (a part with a failed check cannot be approved)."""
    return all((c["status"] if isinstance(c, dict) else c.status) == "pass" for c in checks)


__all__ = ["CHECKS_VERSION", "RULES", "Check", "Rule", "passed", "run_checks"]
