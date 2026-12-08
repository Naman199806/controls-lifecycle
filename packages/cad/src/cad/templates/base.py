"""Template contract: typed parameters -> features for the checks, key dimensions, build123d geometry.

Geometry is code. ``build`` imports build123d lazily, so the parameter and check side of every template
works where the geometry kernel is not installed (the API); only the worker builds solids.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Mapping

from cad.core.features import Features
from cad.core.materials import MATERIALS, PROCESSES
from cad.core.params import ParamSpec, validate
from cad.errors import CadBuildUnavailable

Family = Literal["bracket", "plate", "clamp", "guard", "nest"]

GUARD_NOTE = ("Guard panel: this drawing does not make it a compliant guard. A qualified person must assess the "
              "guard against the machine's risk assessment (reach distances, fixings, openings) before use.")
DRAFT_NOTE = "DRAFT: verify before use. Generated from a template; check fit and strength on the machine."
NOT_SAFETY_RATED = "Not a safety-rated part."


@dataclass(frozen=True)
class Dimension:
    label: str
    value: float
    unit: str = "mm"
    prefix: str = ""

    def text(self) -> str:
        unit = {"mm": " mm", "deg": "°", "pcs": " pcs", "": ""}[self.unit]
        return f"{self.prefix}{self.value:g}{unit}"


@dataclass(frozen=True)
class Template:
    key: str
    label: str
    summary: str
    family: Family
    params: tuple[ParamSpec, ...]
    features: Callable[[dict[str, Any]], Features]
    dimensions: Callable[[dict[str, Any]], list[Dimension]]
    geometry: Callable[[dict[str, Any]], Any]
    version: str = "1"
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_guard(self) -> bool:
        return self.family == "guard"

    def validate(self, raw: Mapping[str, Any] | None) -> dict[str, Any]:
        return validate(self.params, raw)

    def all_notes(self) -> list[str]:
        out = [DRAFT_NOTE, NOT_SAFETY_RATED, *self.notes]
        if self.is_guard:
            out.append(GUARD_NOTE)
        return out

    def build(self, params: Mapping[str, Any]) -> Any:
        """A build123d Part for already validated parameters."""
        return self.geometry(dict(params))

    def to_dict(self) -> dict[str, Any]:
        spec = {p.name: p for p in self.params}
        return {"key": self.key, "label": self.label, "summary": self.summary, "family": self.family,
                "version": self.version, "is_guard": self.is_guard, "notes": self.all_notes(),
                "params": [p.to_dict() for p in self.params],
                "processes": [{"key": k, "label": PROCESSES[k].label} for k in spec["process"].choices],
                "materials": [{"key": k, "label": MATERIALS[k].label, "processes": list(MATERIALS[k].processes)}
                              for k in spec["material"].choices]}


# ---- shared parameters ------------------------------------------------------------------------

def process_param(choices: tuple[str, ...], default: str) -> ParamSpec:
    return ParamSpec("process", "Process", "choice", default, unit="", choices=choices,
                     help="How the shop makes it; the checks use this process's limits")


def material_param(choices: tuple[str, ...], default: str) -> ParamSpec:
    return ParamSpec("material", "Material", "choice", default, unit="", choices=choices)


QUANTITY = ParamSpec("quantity", "Quantity", "integer", 1, unit="pcs", min=1, max=1000)


def bolt_param(name: str, label: str, choices: tuple[str, ...], default: str, help: str = "") -> ParamSpec:
    return ParamSpec(name, label, "choice", default, unit="", choices=choices,
                     help=help or "Clearance hole per ISO 273 medium series")


# ---- geometry helpers (build123d imported lazily) ----------------------------------------------

def bd():
    try:
        import build123d
    except ImportError:  # pragma: no cover - exercised where the extra is missing
        raise CadBuildUnavailable("build123d is not installed: install the worker's cad extra") from None
    return build123d


def l_section(length_a: float, length_b: float, t: float, r: float, width: float):
    """Bent L: leg A stands up the Z axis, leg B runs along X, both ``t`` thick, inside radius ``r``,
    extruded ``width`` along Y (centred). Outer faces lie on x = 0 and z = 0."""
    b = bd()
    c = t + r
    ro = r + t
    from math import cos, radians, sin
    mid_o = (c + ro * cos(radians(225)), c + ro * sin(radians(225)))
    mid_i = (c + r * cos(radians(225)), c + r * sin(radians(225)))
    with b.BuildPart() as part:
        with b.BuildSketch(b.Plane.XZ):
            with b.BuildLine():
                b.Polyline((t, length_a), (0, length_a), (0, c))
                b.ThreePointArc((0, c), mid_o, (c, 0))
                b.Polyline((c, 0), (length_b, 0), (length_b, t), (c, t))
                b.ThreePointArc((c, t), mid_i, (t, c))
                b.Line((t, c), (t, length_a))
            b.make_face()
        b.extrude(amount=width / 2, both=True)
    return part.part


__all__ = ["DRAFT_NOTE", "GUARD_NOTE", "NOT_SAFETY_RATED", "QUANTITY", "Dimension", "Family", "Template", "bd",
           "bolt_param", "l_section", "material_param", "process_param"]
