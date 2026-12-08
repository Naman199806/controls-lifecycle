"""Sheet guard panel with one bent mounting flange and a row of fixing holes in the flange.

A guard made from this template is not thereby a compliant guard: the fixed note (``GUARD_NOTE``) says a
qualified person must assess it against the machine's risk assessment. Nothing here rates it.
Coordinates: the panel stands on x = 0 (height along Z), the flange runs along +X, width along Y.
"""
from __future__ import annotations

from typing import Any

from cad.core.features import Bend, Features, Hole, Web
from cad.core.materials import clearance
from cad.core.params import ParamSpec
from cad.templates.base import QUANTITY, Dimension, Template, bd, bolt_param, l_section, material_param, process_param

KEY = "guard_panel"


def hole_x(p: dict[str, Any]) -> float:
    """Hole centres sit in the middle of the flat part of the flange."""
    return (p["thickness"] + p["bend_radius"] + p["flange"]) / 2


def hole_ys(p: dict[str, Any]) -> list[float]:
    n, w = p["holes"], p["width"]
    pitch = w / n
    return [-w / 2 + pitch / 2 + i * pitch for i in range(n)]


def features(p: dict[str, Any]) -> Features:
    t, r, f, d = p["thickness"], p["bend_radius"], p["flange"], clearance(p["bolt"])
    c = hole_x(p)
    pitch = p["width"] / p["holes"]
    return Features(
        process=p["process"], material=p["material"], sheet_thickness=t,
        walls=(Web("Sheet thickness", t), Web("Web from fixing hole to flange edge", f - c - d / 2)),
        holes=(Hole("Fixing holes", d, edge=min(f - c, pitch / 2), to_bend=c - d / 2 - t, pitch=pitch),),
        bends=(Bend("Flange bend", r, t, (("Mounting flange", f), ("Panel", p["height"]))),),
    )


def dimensions(p: dict[str, Any]) -> list[Dimension]:
    return [Dimension("Panel height", p["height"]), Dimension("Width", p["width"]),
            Dimension("Mounting flange", p["flange"]), Dimension("Sheet thickness", p["thickness"]),
            Dimension("Inside bend radius", p["bend_radius"], prefix="R"),
            Dimension(f"Fixing holes ({p['holes']} x {p['bolt']})", clearance(p["bolt"]), prefix="Ø"),
            Dimension("Fixing hole pitch", round(p["width"] / p["holes"], 2)),
            Dimension("Quantity", p["quantity"], unit="pcs")]


def geometry(p: dict[str, Any]):
    b = bd()
    t = p["thickness"]
    part = l_section(p["height"], p["flange"], t, p["bend_radius"], p["width"])
    r = clearance(p["bolt"]) / 2
    for y in hole_ys(p):
        part = part - b.Pos(hole_x(p), y, t / 2) * b.Cylinder(r, t * 4)
    return part


PARAMS = (
    ParamSpec("width", "Width (along the bend)", "number", 300, min=50, max=1200),
    ParamSpec("height", "Panel height", "number", 400, min=50, max=1200),
    ParamSpec("flange", "Mounting flange", "number", 25, min=6, max=120),
    ParamSpec("thickness", "Sheet thickness", "number", 1.5, min=0.5, max=6, step=0.5),
    ParamSpec("bend_radius", "Inside bend radius", "number", 1.5, min=0.5, max=12, step=0.5),
    bolt_param("bolt", "Fixing bolts", ("M5", "M6", "M8"), "M6"),
    ParamSpec("holes", "Fixing holes", "integer", 3, unit="pcs", min=1, max=12),
    process_param(("laser_bend",), "laser_bend"),
    material_param(("steel_s235", "stainless_304", "aluminium_5754"), "steel_s235"),
    QUANTITY,
)

TEMPLATE = Template(
    key=KEY, label="Sheet guard panel with bend",
    summary="Sheet panel with a bent mounting flange and fixing holes (needs a qualified person's assessment)",
    family="guard", params=PARAMS, features=features, dimensions=dimensions, geometry=geometry)
