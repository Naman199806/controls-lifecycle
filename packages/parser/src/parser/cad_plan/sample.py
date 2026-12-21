"""SAMPLE data: an invented floor plan of the sample plant's Juice line 3, and what is true about it.

Used by the tests and by the sample-plant file generator. Nothing here comes from a real plant.
"""
from __future__ import annotations

import json
from pathlib import Path

SAMPLE_MACHINES = ("Filler", "Capper", "Labeler", "Palletizer robot", "Case packer robot")
FILE_NAME = "L3_floor_plan.dxf"
_PLACES = ((2000, 3000, 3200, 2400), (7000, 3200, 1800, 1800), (11000, 3200, 2200, 1600),
           (19500, 2600, 3000, 3000), (15000, 3000, 2400, 2000))     # x, y, width, depth in mm


def write_sample_floor_plan(out_dir: str | Path) -> dict:
    """Write L3_floor_plan.dxf and floor_plan_truth.json into ``out_dir``; returns the truth."""
    import ezdxf

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for layer in ("WALLS", "MACHINES", "CONVEYORS", "TEXT"):
        doc.layers.add(layer)
    msp.add_lwpolyline([(0, 0), (25000, 0), (25000, 9000), (0, 9000)], close=True, dxfattribs={"layer": "WALLS"})
    for n, (name, (x, y, w, d)) in enumerate(zip(SAMPLE_MACHINES, _PLACES), 1):
        block = doc.blocks.new(f"L3_EQUIP_{n}")
        block.add_lwpolyline([(0, 0), (w, 0), (w, d), (0, d)], close=True)
        block.add_line((0, 0), (w, d))
        msp.add_blockref(block.name, (x, y), dxfattribs={"layer": "MACHINES"})
        msp.add_text(name, height=250, dxfattribs={"layer": "TEXT"}).set_placement((x + 200, y + d + 200))
    # filler -> capper -> labeler -> case packer -> palletizer
    runs = ((5200, 7000), (8800, 11000), (13200, 15000), (17400, 19500))
    for a, b in runs:
        msp.add_lwpolyline([(a, 4100), (b, 4100)], dxfattribs={"layer": "CONVEYORS"})
    msp.add_text("SAMPLE DATA - invented plant", height=300, dxfattribs={"layer": "TEXT"}).set_placement((500, 8400))
    doc.saveas(out / FILE_NAME)
    truth = {"label": "SAMPLE", "file": FILE_NAME, "units": "mm", "machines": list(SAMPLE_MACHINES),
             "conveyors": len(runs)}
    (out / "floor_plan_truth.json").write_text(json.dumps(truth, indent=2), encoding="utf-8")
    return truth
