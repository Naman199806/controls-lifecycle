"""V-nest / locating block for round parts: a V groove along the block, two vertical fixing holes beside it.

Coordinates: width along X (centred), groove axis along Y (length centred), height along Z from 0.
"""
from __future__ import annotations

from math import radians, sin, tan
from typing import Any

from cad.core.features import Features, Fit, Hole, Web
from cad.core.materials import clearance
from cad.core.params import ParamSpec
from cad.templates.base import QUANTITY, Dimension, Template, bd, bolt_param, material_param, process_param

KEY = "v_block"


def geometry_numbers(p: dict[str, Any]) -> dict[str, float]:
    half = radians(float(p["v_angle"]) / 2)
    r = p["part_diameter"] / 2
    centre = r / sin(half)                    # part axis above the V apex
    return {"opening": 2 * p["v_depth"] * tan(half), "contact": centre - r * sin(half), "centre": centre, "r": r}


def features(p: dict[str, Any]) -> Features:
    g = geometry_numbers(p)
    d, off, w = clearance(p["mount_bolt"]), p["mount_offset"], p["width"]
    return Features(
        process=p["process"], material=p["material"],
        walls=(Web("Floor under the V", p["height"] - p["v_depth"]),
               Web("Web from V to fixing holes", off - d / 2 - g["opening"] / 2),
               Web("Wall beside the V", (w - g["opening"]) / 2)),
        holes=(Hole("Fixing holes", d, edge=min(w / 2 - off, p["length"] / 2), pitch=2 * off),),
        fits=(Fit("Part seats on the V flanks", g["contact"] <= p["v_depth"], g["contact"], p["v_depth"],
                  "The part must touch both flanks below the top edge of the V; deepen the V or widen its angle"),
              Fit("Part stands above the block", g["centre"] + g["r"] > p["v_depth"], g["centre"] + g["r"],
                  p["v_depth"], "The part should stand proud of the block so it can be clamped and removed")),
    )


def dimensions(p: dict[str, Any]) -> list[Dimension]:
    g = geometry_numbers(p)
    return [Dimension("Length", p["length"]), Dimension("Width", p["width"]), Dimension("Height", p["height"]),
            Dimension("V angle", float(p["v_angle"]), unit="deg"), Dimension("V depth", p["v_depth"]),
            Dimension("V opening at top", round(g["opening"], 2)),
            Dimension("For part diameter", p["part_diameter"], prefix="Ø"),
            Dimension(f"Fixing holes ({p['mount_bolt']}), centre distance", 2 * p["mount_offset"]),
            Dimension("Quantity", p["quantity"], unit="pcs")]


def geometry(p: dict[str, Any]):
    b = bd()
    g = geometry_numbers(p)
    w, ln, h, vd = p["width"], p["length"], p["height"], p["v_depth"]
    part = b.Pos(0, 0, h / 2) * b.Box(w, ln, h)
    half = g["opening"] / 2
    groove = b.extrude(b.Plane.XZ * b.Polygon((-half, h + 1), (half, h + 1), (half, h), (0, h - vd), (-half, h),
                                              align=None), amount=ln, both=True)
    part = part - groove
    for x in (-p["mount_offset"], p["mount_offset"]):
        part = part - b.Pos(x, 0, h / 2) * b.Cylinder(clearance(p["mount_bolt"]) / 2, h * 2)
    return part


PARAMS = (
    ParamSpec("length", "Length (along the V)", "number", 60, min=15, max=300),
    ParamSpec("width", "Width", "number", 64, min=20, max=250),
    ParamSpec("height", "Height", "number", 40, min=10, max=150),
    ParamSpec("v_angle", "V angle", "choice", "90", unit="deg", choices=("60", "90", "120")),
    ParamSpec("v_depth", "V depth", "number", 15, min=2, max=120),
    ParamSpec("part_diameter", "Part diameter", "number", 20, min=2, max=200, help="Diameter of the part it locates"),
    bolt_param("mount_bolt", "Fixing bolts", ("M4", "M5", "M6", "M8"), "M6"),
    ParamSpec("mount_offset", "Fixing hole offset", "number", 22, min=4, max=120,
              help="Distance from the V axis to each fixing hole"),
    process_param(("cnc", "3d_print"), "cnc"),
    material_param(("aluminium_6082", "pom", "steel_s235", "petg", "pa12"), "aluminium_6082"),
    QUANTITY,
)

TEMPLATE = Template(
    key=KEY, label="V-nest / locating block", summary="Block with a V groove that locates a round part, bolted down",
    family="nest", params=PARAMS, features=features, dimensions=dimensions, geometry=geometry)
