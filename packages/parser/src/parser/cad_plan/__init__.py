"""CAD floor-plan import (brief 308): DXF (and image / PDF backgrounds) -> proposed footprints for a person to
confirm. Read-only, deterministic, no network, no external references followed. Needs the ``cad`` extra (ezdxf)."""
from .errors import CadPlanDwg, CadPlanError, CadPlanTooLarge
from .model import LayoutDraft, LayoutItem, to_draft
from .preview import preview_plan
from .raster import calibrate
from .reader import MAX_BYTES, UNIT_MM, read_dxf
from .sample import SAMPLE_MACHINES, write_sample_floor_plan
from .suggest import DEFAULT_MACHINE_LAYERS

__all__ = ["CadPlanDwg", "CadPlanError", "CadPlanTooLarge", "DEFAULT_MACHINE_LAYERS", "LayoutDraft", "LayoutItem",
           "MAX_BYTES", "SAMPLE_MACHINES", "UNIT_MM", "calibrate", "preview_plan", "read_dxf", "to_draft",
           "write_sample_floor_plan"]
