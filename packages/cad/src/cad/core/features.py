"""What a template tells the DFM checks about one parameter set: walls, holes, bends, slots, fits.

Templates compute these with plain arithmetic from their parameters (no geometry kernel), so checks run
in the API on every keystroke and in tests without build123d.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Web:
    """Material left between a feature and an edge or another feature (or a plain wall)."""
    name: str
    width: float


@dataclass(frozen=True)
class Hole:
    name: str
    diameter: float
    edge: float                        # hole centre to the nearest part edge
    to_bend: Optional[float] = None    # sheet: hole edge to the inside face of the other leg
    pitch: Optional[float] = None      # centre-to-centre distance to the nearest hole of the same pattern


@dataclass(frozen=True)
class Bend:
    name: str
    inside_radius: float
    thickness: float
    flanges: tuple[tuple[str, float], ...]   # (name, length from the outer face of the other leg)


@dataclass(frozen=True)
class Slot:
    name: str
    travel: float     # how far the bolt can move in the slot
    needed: float     # adjustment the person asked for


@dataclass(frozen=True)
class Slit:
    name: str
    width: float


@dataclass(frozen=True)
class Fit:
    """A template-specific geometric condition (the part seats on the V flanks, the sensor clears the base...)."""
    name: str
    ok: bool
    measured: float
    required: float
    message: str
    unit: str = "mm"


@dataclass(frozen=True)
class Features:
    process: str
    material: str
    walls: tuple[Web, ...] = ()
    holes: tuple[Hole, ...] = ()
    bends: tuple[Bend, ...] = ()
    slots: tuple[Slot, ...] = ()
    slits: tuple[Slit, ...] = ()
    fits: tuple[Fit, ...] = ()
    sheet_thickness: Optional[float] = None


__all__ = ["Bend", "Features", "Fit", "Hole", "Slit", "Slot", "Web"]
