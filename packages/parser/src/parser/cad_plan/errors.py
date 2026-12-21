"""Typed errors for floor-plan files. Messages never quote file contents."""
from __future__ import annotations

from ..core.errors import AppError


class CadPlanError(AppError):
    code = "PARSER_CAD_INVALID"


class CadPlanTooLarge(CadPlanError):
    code = "PARSER_CAD_TOO_LARGE"


class CadPlanDwg(CadPlanError):
    code = "PARSER_CAD_DWG"
