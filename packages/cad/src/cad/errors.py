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


class CadModelUnsupported(CadError):
    """The upload is not a STEP or IGES file (by extension and first line)."""
    code = "CAD_MODEL_UNSUPPORTED"


class CadModelTooLarge(CadError):
    """The model file is over the size limit."""
    code = "CAD_MODEL_TOO_LARGE"


class CadModelTooComplex(CadError):
    """Too many faces or triangles, or the conversion ran out of memory."""
    code = "CAD_MODEL_TOO_COMPLEX"


class CadModelTimeout(CadError):
    """The conversion did not finish in time and was stopped."""
    code = "CAD_MODEL_TIMEOUT"


class CadModelUnreadable(CadError):
    """Open CASCADE found no surfaces it could read in the file."""
    code = "CAD_MODEL_UNREADABLE"


__all__ = ["CadBuildFailed", "CadBuildUnavailable", "CadError", "CadModelTimeout", "CadModelTooComplex",
           "CadModelTooLarge", "CadModelUnreadable", "CadModelUnsupported", "CadParamsInvalid", "CadTemplateUnknown"]
