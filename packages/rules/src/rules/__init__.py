"""Deterministic replacement-compatibility rules. No LLM calls here, ever."""

from .engine import evaluate_replacement
from .firmware import Firmware, FirmwareParseError, compare_firmware, firmware_at_least, parse_firmware
from .loader import DATA_DIR, RuleDataError, RuleSet, default_rules, load_rule_file, load_rules
from .models import CandidatePart, Citation, Context, Verdict
from .spares import InstalledUnit, ShelfStock, SparesReport, default_spares_policy, recommend_spares
from .taxonomy import Taxonomy, default_taxonomy, require_machine_category, require_part_category
from .risk import FailureHistory, KeyPart, failure_history, score_equipment, MachineRisk, RiskScore, RiskWeights, default_risk_weights, score_device, score_machine

__all__ = [
    "Taxonomy", "default_taxonomy", "require_machine_category", "require_part_category", "KeyPart", "score_equipment",
    "InstalledUnit", "ShelfStock", "SparesReport", "default_spares_policy", "recommend_spares",
    "FailureHistory", "failure_history", "MachineRisk", "RiskScore", "RiskWeights", "default_risk_weights", "score_device", "score_machine",
    "CandidatePart", "Citation", "Context", "DATA_DIR", "Firmware", "FirmwareParseError",
    "RuleDataError", "RuleSet", "Verdict", "compare_firmware", "default_rules",
    "evaluate_replacement", "firmware_at_least", "load_rule_file", "load_rules", "parse_firmware",
    "kpi", "spc", "payback", "selection", "spare_io", "wiring", "fault_trace",
    "shift", "reliability", "pfmea", "sop", "sourcing", "roadmap", "anonymise", "line_sim",
]
from . import (anonymise, line_health, fault_trace, kpi, line_sim, payback, pfmea, reliability, roadmap, selection, shift, sop,  # noqa: E402
               sourcing, spare_io, spc, wiring)  # noqa: E402  (names overlap with other rules modules, e.g. Citation)
