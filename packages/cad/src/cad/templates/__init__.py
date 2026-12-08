"""The parametric templates. Templates, not free-form CAD: geometry is code, the AI fills parameters only."""
from __future__ import annotations

from cad.errors import CadTemplateUnknown
from cad.templates import guard_panel, mounting_plate, sensor_bracket, sensor_clamp, v_block
from cad.templates.base import DRAFT_NOTE, GUARD_NOTE, NOT_SAFETY_RATED, Dimension, Template

TEMPLATES: dict[str, Template] = {t.key: t for t in (
    sensor_bracket.TEMPLATE, mounting_plate.TEMPLATE, sensor_clamp.TEMPLATE, guard_panel.TEMPLATE, v_block.TEMPLATE)}


def get_template(key: str) -> Template:
    try:
        return TEMPLATES[key]
    except KeyError:
        raise CadTemplateUnknown(f"Unknown template {key!r}", details={"allowed": sorted(TEMPLATES)}) from None


__all__ = ["DRAFT_NOTE", "GUARD_NOTE", "NOT_SAFETY_RATED", "TEMPLATES", "Dimension", "Template", "get_template"]
