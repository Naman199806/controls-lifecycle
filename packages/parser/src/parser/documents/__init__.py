"""OEM manuals and spare-parts lists (PDF): text per page and rule-based parts tables.

Deterministic only. The AI side (ai.features.manual_parts) reads the lines these rules leave.
"""
from parser.documents.dimensions import SheetSize, read_size
from parser.documents.parts_table import (
    CandidateLine, PartRow, PartsExtraction, TableHeader, canonical_manufacturer, collapse, detect_header,
    extract_parts, is_part_number, parse_quantity,
)
from parser.documents.pdf import (
    MAX_PAGES, MAX_PDF_BYTES, ManualPdfEncrypted, ManualPdfError, ManualPdfTooLarge, PdfDocument, PdfPage,
    is_pdf, read_pdf,
)

__all__ = [
    "CandidateLine", "MAX_PAGES", "MAX_PDF_BYTES", "ManualPdfEncrypted", "ManualPdfError", "ManualPdfTooLarge",
    "PartRow", "PartsExtraction", "PdfDocument", "PdfPage", "SheetSize", "TableHeader", "canonical_manufacturer", "collapse",
    "detect_header", "extract_parts", "is_part_number", "is_pdf", "parse_quantity", "read_pdf",
    "read_size",
]
