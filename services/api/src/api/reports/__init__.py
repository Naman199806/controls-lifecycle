"""Risk report export: build a deterministic RiskReport from store data + rules, render xlsx/pdf/json.

No LLM anywhere in here. Risk points come from ``rules.score_device``; replacement candidates are shown
only with ``rules.evaluate_replacement``'s verdict and cited rules.
"""
from .build import STATUS_RANK, DeviceInput, MachineData, build_report, report_filename
from .gather import (
    MAX_REPORT_DEVICES, Gathered, LifecycleLookup, ReportTooLarge, gather_machine, gather_plant,
    store_lifecycle_lookup,
)
from .model import (
    CandidateRow, CitationRow, Cover, DeviceRow, FactorRow, LifecycleFact, MethodNote, RiskReport, SourceRow,
    Summary,
)
from .pdf import PAPERS, render_pdf
from .tokens import STATUS_FILLS
from .xlsx import render_xlsx

__all__ = [
    "MAX_REPORT_DEVICES", "PAPERS", "STATUS_FILLS", "STATUS_RANK",
    "CandidateRow", "CitationRow", "Cover", "DeviceInput", "DeviceRow", "FactorRow", "Gathered",
    "LifecycleFact", "LifecycleLookup", "MachineData", "MethodNote", "ReportTooLarge", "RiskReport",
    "SourceRow", "Summary", "build_report", "gather_machine", "gather_plant", "render_pdf", "render_xlsx",
    "report_filename", "store_lifecycle_lookup",
]
