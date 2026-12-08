"""Flat mounting plate with a rectangular bolt-hole pattern and an optional centre hole.

Coordinates: the plate lies on z = 0..thickness, centred on the origin in X (length) and Y (width).
"""
from __future__ import annotations

from math import hypot
from typing import Any

from cad.core.features import Features, Fit, Hole, Web
from cad.core.materials import clearance
from cad.core.params import ParamSpec
from cad.templates.base import QUANTITY, Dimension, Template, bd, bolt_param, material_param, process_param

KEY = "mounting_plate"


def hole_centres(p: dict[str, Any]) -> list[tuple[float, float]]:
    nx, ny = p["holes_x"], p["holes_y"]
    px = p["pitch_x"] if nx > 1 else 0
    py = p["pitch_y"] if ny > 1 else 0
    return [(-px * (nx - 1) / 2 + i * px, -py * (ny - 1) / 2 + j * py) for i in range(nx) for j in range(ny)]


def features(p: dict[str, Any]) -> Features:
    t, d = p["thickness"], clearance(p["bolt"])
    nx, ny = p["holes_x"], p["holes_y"]
    span_x = p["pitch_x"] * (nx - 1) if nx > 1 else 0
    span_y = p["pitch_y"] * (ny - 1) if ny > 1 else 0
    edge = min((p["length"] - span_x) / 2, (p["width"] - span_y) / 2)
    pitches = [x for x, n in ((p["pitch_x"], nx), (p["pitch_y"], ny)) if n > 1]
    pitch = min(pitches) if pitches else None
    holes = [Hole("Bolt holes", d, edge=edge, pitch=pitch)]
    walls = [Web("Plate thickness", t), Web("Web from bolt hole to edge", edge - d / 2)]
    if pitch is not None:
        walls.append(Web("Web between bolt holes", pitch - d))
    fits: list[Fit] = []
    c = p["center_hole"]
    if c > 0:
        holes.append(Hole("Centre hole", c, edge=min(p["length"], p["width"]) / 2))
        gap = min(hypot(x, y) for x, y in hole_centres(p)) - c / 2 - d / 2
        fits.append(Fit("Centre hole clears the bolt holes", gap >= 0, gap, 0,
                        "The centre hole must not run into the bolt pattern"))
        walls.append(Web("Web from centre hole to bolt holes", gap))
    sheet = p["process"] == "laser_bend"
    return Features(process=p["process"], material=p["material"], sheet_thickness=t if sheet else None,
                    walls=tuple(walls), holes=tuple(holes), fits=tuple(fits))


def dimensions(p: dict[str, Any]) -> list[Dimension]:
    out = [Dimension("Length", p["length"]), Dimension("Width", p["width"]), Dimension("Thickness", p["thickness"]),
           Dimension(f"Bolt holes ({p['holes_x']} x {p['holes_y']}, {p['bolt']})", clearance(p["bolt"]), prefix="Ø")]
    if p["holes_x"] > 1:
        out.append(Dimension("Hole pitch along length", p["pitch_x"]))
    if p["holes_y"] > 1:
        out.append(Dimension("Hole pitch along width", p["pitch_y"]))
    if p["center_hole"] > 0:
        out.append(Dimension("Centre hole", p["center_hole"], prefix="Ø"))
    out.append(Dimension("Quantity", p["quantity"], unit="pcs"))
    return out


def geometry(p: dict[str, Any]):
    b = bd()
    t = p["thickness"]
    part = b.Pos(0, 0, t / 2) * b.Box(p["length"], p["width"], t)
    r = clearance(p["bolt"]) / 2
    for x, y in hole_centres(p):
        part = part - b.Pos(x, y, t / 2) * b.Cylinder(r, t * 3)
    if p["center_hole"] > 0:
        part = part - b.Pos(0, 0, t / 2) * b.Cylinder(p["center_hole"] / 2, t * 3)
    return part


PARAMS = (
    ParamSpec("length", "Length", "number", 120, min=20, max=500),
    ParamSpec("width", "Width", "number", 80, min=20, max=500),
    ParamSpec("thickness", "Thickness", "number", 6, min=1, max=25, step=0.5),
    bolt_param("bolt", "Bolt", ("M3", "M4", "M5", "M6", "M8", "M10", "M12"), "M6"),
    ParamSpec("holes_x", "Holes along length", "integer", 2, unit="pcs", min=1, max=10),
    ParamSpec("holes_y", "Holes along width", "integer", 2, unit="pcs", min=1, max=10),
    ParamSpec("pitch_x", "Pitch along length", "number", 90, min=0, max=480),
    ParamSpec("pitch_y", "Pitch along width", "number", 50, min=0, max=480),
    ParamSpec("center_hole", "Centre hole", "number", 0, min=0, max=200, help="Diameter; 0 = none"),
    process_param(("laser_bend", "cnc", "3d_print"), "laser_bend"),
    material_param(("steel_s235", "stainless_304", "aluminium_5754", "aluminium_6082", "pom", "petg", "pa12"),
                   "steel_s235"),
    QUANTITY,
)

TEMPLATE = Template(
    key=KEY, label="Flat mounting plate", summary="Flat plate with a rectangular bolt pattern and optional centre hole",
    family="plate", params=PARAMS, features=features, dimensions=dimensions, geometry=geometry)
