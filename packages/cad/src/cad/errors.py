"""Typed errors of the cad package (codes in docs/error-codes.md, see Integration notes of brief 83)."""
from __future__ import annotations

from parser.core.errors import AppError


class CadError(AppError):
    """Base of the cad errors; not raised directly."""
    code = "CAD_ERROR"


class CadTemplateUnknown(CadError):
    """No template with that key (``details.allowed`` lists the keys)."""
    code = "CAD_TEMPLATE_UNKNOWN"


class CadParamsInvalid(CadError):
    """Parameters are missing, of the wrong type or out of range (``details.errors``: [{param, message}])."""
    code = "CAD_PARAMS_INVALID"


class CadBuildUnavailable(CadError):
    """build123d (Open CASCADE) or reportlab is not installed here: install the worker's ``cad`` extra."""
    code = "CAD_BUILD_UNAVAILABLE"


class CadBuildFailed(CadError):
    """The geometry kernel could not build or export the part from these parameters."""
    code = "CAD_BUILD_FAILED"


__all__ = ["CadBuildFailed", "CadBuildUnavailable", "CadError", "CadParamsInvalid", "CadTemplateUnknown"]
