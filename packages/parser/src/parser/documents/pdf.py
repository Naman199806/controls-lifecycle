"""PDF manual -> text per page. Deterministic, read-only, no active content.

Safety:
- Only bytes that start with ``%PDF-`` are opened, and only up to ``MAX_PDF_BYTES``.
- pypdf is a pure parser: it never runs JavaScript, never opens launch actions, never fetches
  external references. We only ever call ``extract_text``. Active content markers are
  *reported* (``active_content``) so the UI can say so; they are never followed.
- Bounded work: at most ``MAX_PAGES`` pages and ``MAX_PAGE_CHARS`` characters per page.
"""
from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field

from parser.core.errors import AppError

MAX_PDF_BYTES = 25 * 1024 * 1024
MAX_PAGES = 500
MAX_PAGE_CHARS = 200_000

_MAGIC = b"%PDF-"
# Name objects that mark active content. Reported, never executed.
_ACTIVE = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFile|RichMedia|SubmitForm|ImportData)(?![A-Za-z])")


class ManualPdfError(AppError, ValueError):
    """Not a PDF, or a PDF we cannot read. ``details["reason"]``: not_pdf | too_large | encrypted | unreadable."""
    code = "PARSER_PDF_INVALID"

    def __init__(self, message: str = "", *, reason: str = "unreadable", details: dict | None = None):
        super().__init__(message, details={"reason": reason, **(details or {})})


class ManualPdfTooLarge(ManualPdfError):
    def __init__(self, message: str = "", *, details: dict | None = None):
        super().__init__(message, reason="too_large", details=details)


class ManualPdfEncrypted(ManualPdfError):
    def __init__(self, message: str = "", *, details: dict | None = None):
        super().__init__(message, reason="encrypted", details=details)


@dataclass(frozen=True)
class PdfPage:
    number: int                 # 1-based, as printed by a PDF viewer
    lines: tuple[str, ...]      # extracted lines, trailing whitespace removed; numbering is 1-based

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def line(self, n: int) -> str:
        return self.lines[n - 1]


@dataclass(frozen=True)
class PdfDocument:
    pages: tuple[PdfPage, ...]
    page_count: int                                  # pages in the file (may exceed len(pages))
    truncated: bool = False                          # True when only the first MAX_PAGES were read
    active_content: tuple[str, ...] = field(default=())  # e.g. ("JavaScript",): present, ignored

    def page(self, number: int) -> PdfPage:
        for p in self.pages:
            if p.number == number:
                return p
        raise KeyError(number)


def is_pdf(data: bytes) -> bool:
    """Cheap sniff used by the API before a file is stored."""
    return data[:1024].lstrip(b"\x00\t\r\n\f ").startswith(_MAGIC)


def _page_text(page) -> str:
    try:
        text = page.extract_text(extraction_mode="layout")
    except Exception:  # noqa: BLE001 - layout mode is fussy with odd fonts; plain mode is the fallback
        try:
            text = page.extract_text()
        except Exception:  # noqa: BLE001 - one unreadable page must not sink the manual
            text = ""
    return (text or "")[:MAX_PAGE_CHARS]


def read_pdf(data: bytes, *, max_bytes: int = MAX_PDF_BYTES, max_pages: int = MAX_PAGES) -> PdfDocument:
    """Extract text per page. Raises ManualPdfError (or a subclass) for unusable input."""
    if not data:
        raise ManualPdfError("empty file", reason="not_pdf")
    if len(data) > max_bytes:
        raise ManualPdfTooLarge(f"PDF larger than {max_bytes // (1024 * 1024)} MB",
                                details={"max_bytes": max_bytes, "size_bytes": len(data)})
    if not is_pdf(data):
        raise ManualPdfError("file is not a PDF", reason="not_pdf")

    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    logging.getLogger("pypdf").setLevel(logging.ERROR)  # malformed-file warnings are noise, not data
    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            # Many manuals carry only an owner password (no open password): try the empty one.
            try:
                ok = reader.decrypt("")
            except Exception:  # noqa: BLE001 - unsupported crypto is the same answer for the user
                ok = 0
            if not ok:
                raise ManualPdfEncrypted("PDF is password protected")
        total = len(reader.pages)
        pages = []
        for i in range(min(total, max_pages)):
            text = _page_text(reader.pages[i])
            lines = tuple(ln.rstrip() for ln in text.splitlines())
            pages.append(PdfPage(number=i + 1, lines=lines))
    except ManualPdfError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, IndexError, AttributeError,
            RecursionError, OSError) as exc:
        raise ManualPdfError(f"could not read PDF: {type(exc).__name__}") from exc

    active = sorted({m.decode() for m in _ACTIVE.findall(data)})
    return PdfDocument(pages=tuple(pages), page_count=total, truncated=total > max_pages,
                       active_content=tuple(active))


__all__ = ["MAX_PAGES", "MAX_PDF_BYTES", "ManualPdfEncrypted", "ManualPdfError", "ManualPdfTooLarge",
           "PdfDocument", "PdfPage", "is_pdf", "read_pdf"]
