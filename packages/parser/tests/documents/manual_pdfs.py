"""Synthetic OEM manuals for tests (reportlab). No customer data: every name and number is made up
or a public catalog number. Shared by parser, ai, api, worker and e2e tests (imported by path)."""
from __future__ import annotations

import io
from typing import Sequence, Union

Line = Union[str, Sequence[str]]
COLS = (60, 120, 260, 450, 500)   # x positions for table cells (points)


def build_pdf(pages: Sequence[Sequence[Line]], *, cols: Sequence[int] = COLS) -> bytes:
    """One page per entry. A str is drawn at the left margin; a list of cells is drawn at ``cols``."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, invariant=1)
    c.setTitle("Synthetic manual")
    for lines in pages:
        y = 800
        c.setFont("Courier", 9)
        for line in lines:
            if isinstance(line, str):
                c.drawString(cols[0], y, line)
            else:
                for x, cell in zip(cols, line):
                    c.drawString(x, y, cell)
            y -= 14
        c.showPage()
    c.save()
    return buf.getvalue()


def with_javascript(pdf: bytes) -> bytes:
    """Same PDF plus a document-level JavaScript action (must be reported, never run)."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, TextStringObject

    w = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf)))
    action = DictionaryObject({NameObject("/S"): NameObject("/JavaScript"),
                               NameObject("/JS"): TextStringObject("app.alert('synthetic');")})
    w._root_object[NameObject("/OpenAction")] = w._add_object(action)
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def encrypted(pdf: bytes, user_password: str = "secret") -> bytes:
    from pypdf import PdfReader, PdfWriter

    w = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf)))
    w.encrypt(user_password=user_password, owner_password="owner", algorithm="RC4-128")
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


HEADER = ["Item", "Part No.", "Description", "Qty", "Mfr"]

# A servo press manual: cover page, a clean parts table spanning two pages, and a page where the
# parts are named in running text (rules cannot read it: these go to the AI as candidates).
SERVO_PRESS_PAGES: list[list[Line]] = [
    ["Model SP-200 Servo Press", "Operating and maintenance manual", "Revision C, synthetic test document"],
    ["8 Recommended spare parts",
     HEADER,
     ["1", "1756-L61/B", "ControlLogix controller", "1", "Allen-Bradley"],
     ["2", "1756-IB16", "Digital input module 16 pt", "2", "Rockwell"],
     ["3", "6ES7 315-2AH14-0AB0", "CPU 315-2 DP", "1", "Siemens AG"],
     ["4", "SP-200-GRP-01", "Gripper finger set", "4 pcs", ""]],
    [HEADER,
     ["5", "FX3U-32M", "Compact PLC base unit", "1", "Mitsubishi"],
     ["6", "LS-4471", "Limit switch, roller lever", "2", ""],
     "Use only original spare parts."],
    ["9 Wear parts",
     "Replace the drive belt (order no. BLT-5521-A, 1 pc) every 2000 hours.",
     "The light curtain receiver uses part SICK C4P-EA06030A00 as spare."],
]


def servo_press_manual() -> bytes:
    return build_pdf(SERVO_PRESS_PAGES)
