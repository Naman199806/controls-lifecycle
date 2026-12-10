"""Document templates rendered to PDF and DOCX. Pure Python, no network, no database, no AI.

Brief 135: the design-partner letter of intent (``reports.loi``).
"""
from .loi import (
    LOI_CRITERIA, LOI_FOOTER, LoiCriterion, LoiCriterionSpec, LoiDoc, LoiEmail, LoiSection, LoiTemplateError,
    loi_email, loi_file_stem, loi_sections, render_loi_docx, render_loi_pdf,
)

__all__ = [
    "LOI_CRITERIA", "LOI_FOOTER", "LoiCriterion", "LoiCriterionSpec", "LoiDoc", "LoiEmail", "LoiSection",
    "LoiTemplateError", "loi_email", "loi_file_stem", "loi_sections", "render_loi_docx", "render_loi_pdf",
]
