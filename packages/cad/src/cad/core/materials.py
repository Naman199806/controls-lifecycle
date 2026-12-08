"""Shop data the templates and DFM checks read: processes, materials, clearance holes.

These are conservative defaults with their source named. A plant whose shop or supplier works to other
limits changes them here (one place, versioned with ``cad.dfm.CHECKS_VERSION``), never per part.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

ISO_273 = "ISO 273:1979, clearance holes for bolts and screws, medium series"


@dataclass(frozen=True)
class Process:
    key: str
    label: str
    min_wall: float               # thinnest wall or web, mm
    min_hole: float               # smallest hole, mm (laser: also at least the sheet thickness)
    min_slit: float               # narrowest slot or slit, mm
    sheet: bool                   # cut from sheet (and bent): thickness must be a stock gauge in range
    min_thickness: Optional[float] = None
    max_thickness: Optional[float] = None
    source: str = ""


PROCESSES: dict[str, Process] = {
    "laser_bend": Process(
        "laser_bend", "Laser cut + press-brake bend (sheet)", min_wall=1.0, min_hole=1.0, min_slit=1.0, sheet=True,
        min_thickness=0.8, max_thickness=6.0,
        source="Sheet-metal design guides (Protolabs, SendCutSend): hole diameter and webs at least 1x thickness; "
               "shop stock 0.8-6 mm for bent parts"),
    "3d_print": Process(
        "3d_print", "3D print (FDM / SLS)", min_wall=1.2, min_hole=2.0, min_slit=0.6, sheet=False,
        source="FDM/SLS design guides (Protolabs, Xometry): supported walls at least 1.2 mm, holes at least 2 mm, "
               "gaps at least 0.6 mm"),
    "cnc": Process(
        "cnc", "CNC milled", min_wall=1.0, min_hole=1.5, min_slit=1.0, sheet=False,
        source="CNC machining design guides (Protolabs, Xometry): metal walls at least 0.8 mm (1.0 mm used), "
               "1 mm slitting saw"),
}


@dataclass(frozen=True)
class Material:
    key: str
    label: str
    processes: tuple[str, ...]
    min_bend_ratio: Optional[float] = None    # inside bend radius / thickness; None = not bent in this shop
    bend_source: str = ""


MATERIALS: dict[str, Material] = {
    "steel_s235": Material("steel_s235", "Mild steel S235 / DC01", ("laser_bend", "cnc"), 1.0,
                           "DIN 6935:2011-10 cold bending of flat steel: inside radius at least 1x thickness"),
    "stainless_304": Material("stainless_304", "Stainless steel 1.4301 (304)", ("laser_bend", "cnc"), 1.0,
                              "EN 10088-2 / supplier bending tables for 1.4301: inside radius at least 1x thickness"),
    "aluminium_5754": Material("aluminium_5754", "Aluminium 5754-H22 sheet", ("laser_bend", "cnc"), 1.5,
                               "EN 485-2 minimum bend radii for 5754-H22: inside radius at least 1.5x thickness"),
    "aluminium_6082": Material("aluminium_6082", "Aluminium 6082-T6 plate / bar", ("cnc",)),
    "pom": Material("pom", "POM (acetal)", ("cnc",)),
    "petg": Material("petg", "PETG", ("3d_print",)),
    "pa12": Material("pa12", "PA12 (nylon)", ("3d_print",)),
}

# Clearance holes, medium series (ISO 273). Sensor threads are the barrel threads of cylindrical sensors.
CLEARANCE: dict[str, float] = {"M3": 3.4, "M4": 4.5, "M5": 5.5, "M6": 6.6, "M8": 9.0, "M10": 11.0, "M12": 13.5,
                               "M18": 20.0, "M30": 33.0}
SENSOR_THREADS = ("M8", "M12", "M18", "M30")


def clearance(thread: str) -> float:
    return CLEARANCE[thread]


__all__ = ["CLEARANCE", "ISO_273", "MATERIALS", "PROCESSES", "SENSOR_THREADS", "Material", "Process", "clearance"]
