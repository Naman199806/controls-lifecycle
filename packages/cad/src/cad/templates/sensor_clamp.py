"""Split clamp block for a smooth-bodied sensor or rod: bore, slit to the top, one clamp screw across the
slit, two mounting holes parallel to the bore (the block bolts to a face the sensor looks out of).

Coordinates: width along X (centred), bore axis along Y (length centred), height along Z from 0.
"""
from __future__ import annotations

from typing import Any

from cad.core.features import Features, Fit, Hole, Slit, Web
from cad.core.materials import clearance
from cad.core.params import ParamSpec
from cad.templates.base import QUANTITY, Dimension, Template, bd, bolt_param, material_param, process_param

KEY = "sensor_clamp"


def screw_z(p: dict[str, Any]) -> float:
    top_of_bore = p["bore_height"] + p["bore_diameter"] / 2
    return top_of_bore + (p["height"] - top_of_bore) / 2


def features(p: dict[str, Any]) -> Features:
    bore, bh, w, h = p["bore_diameter"], p["bore_height"], p["width"], p["height"]
    dc, dm, off = clearance(p["clamp_screw"]), clearance(p["mount_bolt"]), p["mount_offset"]
    zs = screw_z(p)
    top_of_bore = bh + bore / 2
    return Features(
        process=p["process"], material=p["material"],
        walls=(Web("Wall under the bore", bh - bore / 2),
               Web("Web from bore to mounting holes", off - dm / 2 - bore / 2),
               Web("Web from bore to clamp screw", zs - dc / 2 - top_of_bore),
               Web("Web from clamp screw to mounting holes", zs - bh - dc / 2 - dm / 2)),
        holes=(Hole("Mounting holes", dm, edge=min(w / 2 - off, bh, h - bh), pitch=2 * off),
               Hole("Clamp screw hole", dc, edge=min(h - zs, p["length"] / 2))),
        slits=(Slit("Clamp slit", p["slit_width"]),),
        fits=(Fit("Bore inside the block", top_of_bore < h and bore < w, h - top_of_bore, 0,
                  "The bore must sit fully inside the block, below the top face"),),
    )


def dimensions(p: dict[str, Any]) -> list[Dimension]:
    return [Dimension("Bore", p["bore_diameter"], prefix="Ø"),
            Dimension("Bore axis above base", p["bore_height"]),
            Dimension("Width", p["width"]),
            Dimension("Length", p["length"]), Dimension("Height", p["height"]),
            Dimension("Clamp slit", p["slit_width"]),
            Dimension(f"Clamp screw hole ({p['clamp_screw']} with nut)", clearance(p["clamp_screw"]), prefix="Ø"),
            Dimension(f"Mounting holes ({p['mount_bolt']}), centre distance", 2 * p["mount_offset"]),
            Dimension("Quantity", p["quantity"], unit="pcs")]


def geometry(p: dict[str, Any]):
    b = bd()
    w, ln, h, bh = p["width"], p["length"], p["height"], p["bore_height"]
    part = b.Pos(0, 0, h / 2) * b.Box(w, ln, h)
    along_y = (90, 0, 0)
    part = part - b.Location((0, 0, bh), along_y) * b.Cylinder(p["bore_diameter"] / 2, ln * 2)
    slit_h = h - bh
    part = part - b.Pos(0, 0, bh + slit_h / 2 + 0.5) * b.Box(p["slit_width"], ln * 2, slit_h + 1)
    part = part - b.Location((0, 0, screw_z(p)), (0, 90, 0)) * b.Cylinder(clearance(p["clamp_screw"]) / 2, w * 2)
    for x in (-p["mount_offset"], p["mount_offset"]):
        part = part - b.Location((x, 0, bh), along_y) * b.Cylinder(clearance(p["mount_bolt"]) / 2, ln * 2)
    return part


PARAMS = (
    ParamSpec("bore_diameter", "Bore", "number", 12.2, min=3, max=40, step=0.1,
              help="Sensor body diameter + 0.1-0.3 mm"),
    ParamSpec("length", "Length (along the bore)", "number", 20, min=8, max=100),
    ParamSpec("width", "Width", "number", 36, min=12, max=120),
    ParamSpec("height", "Height", "number", 32, min=10, max=120),
    ParamSpec("bore_height", "Bore axis above base", "number", 14, min=3, max=110),
    ParamSpec("slit_width", "Clamp slit", "number", 1, min=0.3, max=5, step=0.1),
    bolt_param("clamp_screw", "Clamp screw", ("M3", "M4", "M5"), "M4"),
    bolt_param("mount_bolt", "Mounting bolts", ("M3", "M4", "M5", "M6"), "M4"),
    ParamSpec("mount_offset", "Mounting hole offset", "number", 12, min=3, max=60,
              help="Distance from the bore axis to each mounting hole"),
    process_param(("3d_print", "cnc"), "3d_print"),
    material_param(("petg", "pa12", "pom", "aluminium_6082"), "petg"),
    QUANTITY,
)

TEMPLATE = Template(
    key=KEY, label="Sensor clamp block", summary="Split clamp block for a smooth sensor body or rod, flange-mounted",
    family="clamp", params=PARAMS, features=features, dimensions=dimensions, geometry=geometry)
