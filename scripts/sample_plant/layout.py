"""The sample plant's line layout: "Sample Juice Co., Line 3" (invented), five machines in flow order.

    python scripts/sample_plant/layout.py OUT_DIR

Writes ``L3_layout.json``: a SAMPLE drawing in millimetres, ready for ``PUT /lines/{id}/layout/draft``. Ids are made
from names, so the same run gives the same bytes. Machine ids differ per database, so the file holds each machine's
name; ``drawing(machine_ids)`` fills them in.
"""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

WIDTH_MM, DEPTH_MM = 30000, 12000
#: key, machine name, x, y, width, depth, height (mm)
MACHINES = (("filler", "Filler", 2000, 4000, 3500, 3500, 2800),
            ("capper", "Capper", 7000, 4750, 1800, 2000, 2400),
            ("labeler", "Labeler", 11000, 4500, 2600, 2500, 2200),
            ("casepacker", "Case packer robot", 17000, 4000, 3200, 3500, 2600),
            ("palletizer", "Palletizer robot", 23000, 3500, 4500, 4500, 3200))


def _id(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"racklore-sample-layout/{name}"))


def _box(x: int, y: int, w: int, d: int) -> list[list[int]]:
    return [[x, y], [x + w, y], [x + w, y + d], [x, y + d]]


def _item(key: str, kind: str, label: str, box: tuple[int, int, int, int], height: int, z: int,
          machine: str | None = None) -> dict:
    out = {"id": _id(key), "kind": kind, "label": label, "footprint": _box(*box), "height_mm": height,
           "rotation_deg": 0, "z": z}
    if machine:
        out["machine_id"] = machine
    return out


def drawing(machine_ids: dict[str, str]) -> dict:
    """The request body, given ``{machine name: machine id}`` for the five machines."""
    items = [_item("zone", "zone", "Sample: Line 3 area", (1000, 2500, 28000, 7000), 0, -10),
             _item("wall", "wall", "North wall", (0, 11800, WIDTH_MM, 200), 3000, 0),
             _item("title", "label", "Sample layout, Juice line 3", (1000, 10000, 6000, 800), 0, 5)]
    links = []
    for key, name, x, y, w, d, h in MACHINES:
        items.append(_item(key, "machine", name, (x, y, w, d), h, 2, machine_ids[name]))
    for n, (a, b) in enumerate(zip(MACHINES, MACHINES[1:]), start=1):
        start, end = a[2] + a[4], b[2]
        items.append(_item(f"conveyor{n}", "conveyor", f"Conveyor {n}", (start, 5600, end - start, 500), 900, 1))
        links.append({"id": _id(f"link{n}"), "from_item": _id(a[0]), "to_item": _id(b[0]), "kind": "product",
                      "buffer_units": 40 * n, "path": [[start, 5850], [end, 5850]]})
    return {"units": "mm", "width_mm": WIDTH_MM, "depth_mm": DEPTH_MM, "note": "Sample data (invented plant)",
            "items": items, "links": links}


def write(out: Path) -> Path:
    """``L3_layout.json`` with machine names in place of machine ids."""
    out.mkdir(parents=True, exist_ok=True)
    path = out / "L3_layout.json"
    path.write_text(json.dumps(drawing({m[1]: m[1] for m in MACHINES}), indent=1) + "\n", encoding="utf-8",
                    newline="\n")
    return path


if __name__ == "__main__":
    print(write(Path(sys.argv[1] if len(sys.argv) > 1 else "sample_plant_files")))
