"""Document templates rendered to PDF and DOCX. Pure Python, no network, no database, no AI.

Brief 135: the design-partner letter of intent (``reports.loi``).
Brief 229: the contribution one-pager (``reports.one_pager``).
"""
from .loi import (
    LOI_CRITERIA, LOI_FOOTER, LoiCriterion, LoiCriterionSpec, LoiDoc, LoiEmail, LoiSection, LoiTemplateError,
    loi_email, loi_file_stem, loi_sections, render_loi_docx, render_loi_pdf,
)
from .one_pager import ONE_PAGER_FOOTER, one_pager_stem, render_one_pagers_pdf, render_one_pagers_zip

__all__ = [
    "LOI_CRITERIA", "LOI_FOOTER", "LoiCriterion", "LoiCriterionSpec", "LoiDoc", "LoiEmail", "LoiSection",
    "LoiTemplateError", "loi_email", "loi_file_stem", "loi_sections", "render_loi_docx", "render_loi_pdf",
    "ONE_PAGER_FOOTER", "one_pager_stem", "render_one_pagers_pdf", "render_one_pagers_zip",
]
