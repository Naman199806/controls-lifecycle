"""Document templates rendered to PDF and DOCX. Pure Python, no network, no database, no AI.

Brief 135: the design-partner letter of intent (``reports.loi``).
Brief 229: the contribution one-pager (``reports.one_pager``).
Brief 278: the pilot case-study draft and LOI pack (``reports.pilot_proof``).
"""
from .loi import (
    LOI_CRITERIA, LOI_FOOTER, LoiCriterion, LoiCriterionSpec, LoiDoc, LoiEmail, LoiSection, LoiTemplateError,
    loi_email, loi_file_stem, loi_sections, render_loi_docx, render_loi_pdf,
)
from .pilot_proof import (
    Block, PilotProofError, case_study_blocks, loi_pack_blocks, render_case_study_docx, render_case_study_pdf,
    render_loi_pack_docx, render_loi_pack_pdf,
)
from .one_pager import ONE_PAGER_FOOTER, one_pager_stem, render_one_pagers_pdf, render_one_pagers_zip

__all__ = [
    "LOI_CRITERIA", "LOI_FOOTER", "LoiCriterion", "LoiCriterionSpec", "LoiDoc", "LoiEmail", "LoiSection",
    "LoiTemplateError", "loi_email", "loi_file_stem", "loi_sections", "render_loi_docx", "render_loi_pdf",
    "Block", "PilotProofError", "case_study_blocks", "loi_pack_blocks", "render_case_study_docx",
    "render_case_study_pdf", "render_loi_pack_docx", "render_loi_pack_pdf",
    "ONE_PAGER_FOOTER", "one_pager_stem", "render_one_pagers_pdf", "render_one_pagers_zip",
]
