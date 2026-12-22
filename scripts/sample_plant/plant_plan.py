"""SAMPLE data: an invented floor plan of the whole of "Sample Juice Co.", with one outline per line, for the plant map.

    python scripts/sample_plant/plant_plan.py OUT_DIR

Writes ``plant_floor_plan.dxf`` (millimetres): walls, one closed outline per line on layer LINES, a name on each.
Needs ezdxf (parser extra ``cad``). Nothing here comes from a real plant.
"""
from __future__ import annotations

import sys
from pathlib import Path

FILE_NAME = "plant_floor_plan.dxf"
WIDTH_MM, DEPTH_MM = 80000, 40000
#: line name, x, y, width, depth (mm)
LINES = (("Juice line 1", 5000, 25000, 32000, 9000), ("Juice line 2", 43000, 25000, 32000, 9000),
         ("Juice line 3", 5000, 6000, 30000, 12000))


def write(out: Path) -> Path:
    import ezdxf

    out.mkdir(parents=True, exist_ok=True)
    fixed, ezdxf.options.write_fixed_meta_data_for_testing = ezdxf.options.write_fixed_meta_data_for_testing, True
    doc = ezdxf.new("R2010")
    doc.header["$INSUNITS"] = 4
    msp = doc.modelspace()
    for layer in ("WALLS", "LINES", "TEXT"):
        doc.layers.add(layer)

    def box(layer: str, x: int, y: int, w: int, d: int) -> None:
        msp.add_lwpolyline([(x, y), (x + w, y), (x + w, y + d), (x, y + d)], close=True, dxfattribs={"layer": layer})

    box("WALLS", 0, 0, WIDTH_MM, DEPTH_MM)
    box("WALLS", 60000, 2000, 18000, 16000)                 # warehouse
    for name, x, y, w, d in LINES:
        box("LINES", x, y, w, d)
        msp.add_text(name, height=900, dxfattribs={"layer": "TEXT"}).set_placement((x + 800, y + d / 2))
    msp.add_text("SAMPLE DATA - invented plant", height=900, dxfattribs={"layer": "TEXT"}).set_placement((2000, 1000))
    path = out / FILE_NAME
    doc.saveas(path)
    ezdxf.options.write_fixed_meta_data_for_testing = fixed           # the same run gives the same bytes
    return path


if __name__ == "__main__":
    print(write(Path(sys.argv[1] if len(sys.argv) > 1 else "sample_plant_files")))
