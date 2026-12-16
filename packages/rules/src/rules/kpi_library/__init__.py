"""The KPI library of the 8 core departments (brief 224): fixed, cited formulas. No LLM, ever.

A KPI that has no data says "no data yet" and names what would feed it; it never shows a guess.
"""
from .catalog import DEFS, DEPARTMENTS, MODULES, KpiDef, get_def
from .compute import Data, Value, compute_all, department_owner_id
from .custom import (
    MEASURES, OPS, CustomSpec, KpiSpecError, Preview, custom_value, preview_custom, validate_custom,
)
from .formulas import evaluate, formula_line, parameter_capability, rollup
from .run import refresh

__all__ = [
    "DEFS", "DEPARTMENTS", "MODULES", "KpiDef", "get_def", "Data", "Value", "compute_all", "department_owner_id",
    "MEASURES", "OPS", "CustomSpec", "KpiSpecError", "Preview", "custom_value", "preview_custom", "validate_custom",
    "evaluate", "formula_line", "parameter_capability", "rollup", "refresh",
]
