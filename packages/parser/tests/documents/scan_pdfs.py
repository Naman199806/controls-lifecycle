"""Synthetic scanned manuals for tests: a text PDF drawn to pictures and bound again, so no page has any text.
Every name and number is made up or a public catalog number. Shared by parser, worker and e2e tests."""
from __future__ import annotations

import io

from manual_pdfs import HEADER, build_pdf

PART_ROWS = [["1", "1756-IB16", "Digital input module", "2", "Rockwell"],
             ["2", "CP-200-GRP-01", "Gripper finger set", "4", ""],
             ["3", "BLT-5521-A", "Drive belt", "1", ""]]
FAULT_HEADER = ["Code", "Meaning", "Cause", "Remedy"]
FAULT_ROWS = [["E-101", "Overload", "Jammed cam", "Clear jam"],
              ["E-102", "Guard open", "Door not shut", "Close door"]]


def scan(pdf: bytes, *, dpi: int = 200, text_pages: tuple[int, ...] = ()) -> bytes:
    """``pdf`` as pictures of its pages. Pages named in ``text_pages`` (1-based) keep their text."""
    import pypdfium2 as pdfium
    from pypdf import PdfReader, PdfWriter
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    src = pdfium.PdfDocument(pdf)
    buf = io.BytesIO()
    c = canvas.Canvas(buf, invariant=1)
    for i in range(len(src)):
        width, height = src[i].get_size()
        image = src[i].render(scale=dpi / 72, grayscale=True).to_pil()
        c.setPageSize((width, height))
        c.drawImage(ImageReader(image), 0, 0, width, height)
        c.showPage()
    c.save()
    src.close()
    scanned, original = PdfReader(io.BytesIO(buf.getvalue())), PdfReader(io.BytesIO(pdf))
    out = PdfWriter()
    for i in range(len(scanned.pages)):
        out.add_page((original if i + 1 in text_pages else scanned).pages[i])
    done = io.BytesIO()
    out.write(done)
    return done.getvalue()


def scanned_manual(**kw) -> bytes:
    """Cover, a parts table, a fault table, a blank page: all pictures."""
    return scan(build_pdf([["CP-200 Cap Press", "Operating and maintenance manual"],
                           ["Recommended spare parts", HEADER, *PART_ROWS],
                           ["Fault codes", FAULT_HEADER, *FAULT_ROWS],
                           []]), **kw)
