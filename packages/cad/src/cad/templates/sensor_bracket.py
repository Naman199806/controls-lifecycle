"""L-bracket for an M8 / M12 / M18 / M30 cylindrical sensor, with a slot in the base for adjustment.

Coordinates: the base leg lies on z = 0 and runs along +X; the upright stands on x = 0 and carries the
sensor hole, axis along X at height ``standoff`` above the mounting face. Width is along Y, centred.
"""
from __future__ import annotations

from typing import Any

from cad.core.features import Bend, Features, Fit, Hole, Slot, Web
from cad.core.materials import SENSOR_THREADS, clearance
from cad.core.params import ParamSpec
from cad.templates.base import (
    QUANTITY, Dimension, Template, bd, bolt_param, l_section, material_param, process_param,
)

KEY = "sensor_bracket"


def derived(p: dict[str, Any]) -> dict[str, float]:
    t, r = p["thickness"], p["bend_radius"]
    ds, db = clearance(p["sensor_thread"]), clearance(p["mount_bolt"])
    height = p["standoff"] + 1.5 * ds                       # upright: hole centre + 1.5 d above it
    slot_len = p["slot_length"] + db                        # end to end
    flat0 = t + r                                           # where the flat part of the base starts
    slot_c = flat0 + (p["base_length"] - flat0) / 2         # slot centred on the flat part of the base
    return {"t": t, "r": r, "ds": ds, "db": db, "height": height, "slot_len": slot_len, "slot_c": slot_c,
            "flat0": flat0}


def features(p: dict[str, Any]) -> Features:
    d = derived(p)
    t, ds, db, w = d["t"], d["ds"], d["db"], p["width"]
    s_lo = d["slot_c"] - p["slot_length"] / 2              # centre of the slot end nearest the bend
    s_hi = d["slot_c"] + p["slot_length"] / 2              # centre of the far end
    sheet = p["process"] == "laser_bend"
    return Features(
        process=p["process"], material=p["material"], sheet_thickness=t if sheet else None,
        walls=(Web("Bracket thickness", t),
               Web("Web beside the sensor hole", w / 2 - ds / 2),
               Web("Web beside the slot", w / 2 - db / 2)),
        holes=(Hole("Sensor hole", ds, edge=min(w / 2, d["height"] - p["standoff"]),
                    to_bend=p["standoff"] - ds / 2 - t),
               Hole("Mounting slot", db, edge=min(w / 2, p["base_length"] - s_hi),
                    to_bend=s_lo - db / 2 - t)),
        bends=(Bend("Bend", d["r"], t, (("Upright", d["height"]), ("Base leg", p["base_length"]))),),
        slots=(Slot("Mounting slot", p["slot_length"], p["adjustment_needed"]),),
        fits=(Fit("Sensor clears the base leg", p["standoff"] - ds / 2 >= t + d["r"],
                  p["standoff"] - ds / 2, t + d["r"],
                  "The sensor hole must sit above the bend so the sensor barrel clears the base leg"),
              Fit("Slot fits on the base leg", s_lo - db / 2 >= d["flat0"], s_lo - db / 2, d["flat0"],
                  "The slot must lie on the flat part of the base leg, past the bend")),
    )


def dimensions(p: dict[str, Any]) -> list[Dimension]:
    d = derived(p)
    return [Dimension("Sensor axis above mounting face (standoff)", p["standoff"]),
            Dimension("Sensor hole", d["ds"], prefix="Ø"),
            Dimension("Upright height", round(d["height"], 2)),
            Dimension("Base leg length", p["base_length"]),
            Dimension("Width", p["width"]),
            Dimension("Thickness", p["thickness"]),
            Dimension("Inside bend radius", p["bend_radius"], prefix="R"),
            Dimension("Mounting slot width", d["db"]),
            Dimension("Mounting slot length (end to end)", round(d["slot_len"], 2)),
            Dimension("Quantity", p["quantity"], unit="pcs")]


def geometry(p: dict[str, Any]):
    b = bd()
    d = derived(p)
    t, w = d["t"], p["width"]
    part = l_section(d["height"], p["base_length"], t, d["r"], w)
    hole = b.Location((t / 2, 0, p["standoff"]), (0, 90, 0)) * b.Cylinder(d["ds"] / 2, t * 4)
    part = part - hole
    if p["slot_length"] > 0:
        slot = b.extrude(b.Plane.XY * b.Pos(d["slot_c"], 0) * b.SlotCenterToCenter(p["slot_length"], d["db"]),
                         amount=t * 3, both=True)
    else:
        slot = b.Pos(d["slot_c"], 0, 0) * b.Cylinder(d["db"] / 2, t * 6)
    return part - slot


PARAMS = (
    ParamSpec("sensor_thread", "Sensor thread", "choice", "M18", unit="", choices=SENSOR_THREADS,
              help="Barrel thread of the cylindrical sensor; hole per ISO 273 medium series"),
    ParamSpec("standoff", "Standoff", "number", 40, min=10, max=200,
              help="Sensor axis height above the mounting face"),
    ParamSpec("width", "Width", "number", 50, min=15, max=120),
    ParamSpec("thickness", "Thickness", "number", 3, min=1, max=8, step=0.5),
    ParamSpec("base_length", "Base leg length", "number", 50, min=20, max=200),
    bolt_param("mount_bolt", "Mounting bolt", ("M4", "M5", "M6", "M8"), "M6"),
    ParamSpec("slot_length", "Slot travel", "number", 20, min=0, max=80,
              help="Slot length beyond the bolt clearance (0 = round hole)"),
    ParamSpec("adjustment_needed", "Adjustment needed", "number", 10, min=0, max=80,
              help="How far the sensor must be adjustable; the slot travel must cover it"),
    ParamSpec("bend_radius", "Inside bend radius", "number", 3, min=0.5, max=16, step=0.5),
    process_param(("laser_bend", "3d_print", "cnc"), "laser_bend"),
    material_param(("stainless_304", "steel_s235", "aluminium_5754", "aluminium_6082", "petg", "pa12"),
                   "stainless_304"),
    QUANTITY,
)

TEMPLATE = Template(
    key=KEY, label="Sensor L-bracket (M8-M30)",
    summary="Bent L-bracket for a cylindrical proximity / photo sensor, slotted base for adjustment",
    family="bracket", params=PARAMS, features=features, dimensions=dimensions, geometry=geometry)
