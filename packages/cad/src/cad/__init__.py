"""Fixture and bracket generator (brief 83): parametric templates, deterministic DFM checks, exporters.

Templates, not free-form CAD. Geometry is built by code from typed, range-checked parameters (mm); an AI
may propose parameter values, a person edits them, fixed DFM rules decide whether the part can be approved.
Nothing here labels a part safety-rated or a guard compliant. ``build_outputs`` needs the ``build`` extra.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from cad.core.materials import CLEARANCE, MATERIALS, PROCESSES, SENSOR_THREADS
from cad.core.params import ParamSpec
from cad.dfm import CHECKS_VERSION, RULES, Check, passed, run_checks
from cad.errors import (CadBuildFailed, CadBuildUnavailable, CadError, CadModelTimeout, CadModelTooComplex,
                        CadModelTooLarge, CadModelUnreadable, CadModelUnsupported, CadParamsInvalid, CadTemplateUnknown)
from cad.model_convert import (LOD_BUDGETS, MAX_MODEL_BYTES, ConvertedModel, Lod, check_model_source, convert_model,
                               kernel_available)
from cad.templates import DRAFT_NOTE, GUARD_NOTE, NOT_SAFETY_RATED, TEMPLATES, Dimension, Template, get_template


@dataclass(frozen=True)
class Evaluation:
    template: Template
    params: dict[str, Any]
    checks: list[Check]
    passed: bool
    notes: list[str]
    dimensions: list[Dimension]


def evaluate(template_key: str, raw: Mapping[str, Any] | None) -> Evaluation:
    """Validate parameters and run every DFM check. Raises CadTemplateUnknown / CadParamsInvalid."""
    t = get_template(template_key)
    params = t.validate(raw)
    checks = run_checks(t.features(params))
    return Evaluation(template=t, params=params, checks=checks, passed=passed(checks), notes=t.all_notes(),
                      dimensions=t.dimensions(params))


def build_outputs(template_key: str, params: Mapping[str, Any], **kw: Any):
    """STEP / STL / GLB / PDF bytes (see cad.export). Parameters are validated again first."""
    from cad.export import build_outputs as _build

    t = get_template(template_key)
    return _build(t, t.validate(params), **kw)


def geometry_available() -> bool:
    try:
        import build123d  # noqa: F401
        import reportlab  # noqa: F401
    except ImportError:
        return False
    return True


FILE_KINDS = ("step", "stl", "glb", "pdf")

__all__ = ["CHECKS_VERSION", "CLEARANCE", "DRAFT_NOTE", "FILE_KINDS", "GUARD_NOTE", "MATERIALS", "NOT_SAFETY_RATED",
           "PROCESSES", "RULES", "LOD_BUDGETS", "MAX_MODEL_BYTES", "ConvertedModel", "Lod", "check_model_source",
           "convert_model", "kernel_available", "CadModelTimeout", "CadModelTooComplex", "CadModelTooLarge",
           "CadModelUnreadable", "CadModelUnsupported", "SENSOR_THREADS", "TEMPLATES", "CadBuildFailed", "CadBuildUnavailable", "CadError",
           "CadParamsInvalid", "CadTemplateUnknown", "Check", "Dimension", "Evaluation", "ParamSpec", "Template",
           "build_outputs", "evaluate", "geometry_available", "get_template", "passed", "run_checks"]
