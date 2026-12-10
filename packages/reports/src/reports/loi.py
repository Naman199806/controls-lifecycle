"""Design-partner letter of intent (brief 135): one page, plain words, non-binding.

``loi_sections`` is the one place the wording lives; the PDF, the DOCX and the plant's link page all render it, so
the three never drift. ``loi_email`` prepares the email text for the founder to send by hand: nothing here sends
anything. The template needs a lawyer's review before first use (docs/legal/loi-template.md).

The letter says what Racklore does on the plant floor: it reads exports and data and never writes to a PLC, MES or
CMMS. It never says a part is compatible or safe to install.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date
from typing import Optional
from xml.sax.saxutils import escape

LOI_FOOTER = "Non-binding letter of intent. Not a contract. Review with your counsel."
COMPANY = "Racklore"
MAX_TEXT = 200


class LoiTemplateError(ValueError):
    """A value the letter cannot be written with (unknown criterion, target out of range, empty name)."""

    def __init__(self, message: str, *, field: Optional[str] = None):
        super().__init__(message)
        self.field = field


@dataclass(frozen=True)
class LoiCriterionSpec:
    key: str
    label: str
    sentence: str          # "{target}" is replaced by the target
    unit: str
    max_target: float


#: The success criteria a plant picks from (brief 135). Order is the order on the letter and in the form.
LOI_CRITERIA: dict[str, LoiCriterionSpec] = {
    "time_to_fix": LoiCriterionSpec("time_to_fix", "Time to fix a stop",
                                    "Time to fix a stop falls by at least {target}%", "%", 100),
    "repeat_stops": LoiCriterionSpec("repeat_stops", "Repeat stops",
                                     "Repeat stops on the line fall by at least {target}%", "%", 100),
    "discontinued_parts": LoiCriterionSpec("discontinued_parts", "Discontinued parts found",
                                           "At least {target} discontinued parts found on the line", "parts", 10000),
    "oee_change": LoiCriterionSpec("oee_change", "OEE change",
                                   "OEE on the line rises by at least {target} points", "points", 100),
}


@dataclass(frozen=True)
class LoiCriterion:
    key: str
    target: float


def _num(v: float) -> str:
    return f"{int(v):,}" if float(v).is_integer() else f"{v:g}"


def _day(d: date) -> str:
    return f"{d:%B} {d.day}, {d.year}"


def _money(v: int, currency: str) -> str:
    return f"${v:,}" if currency == "USD" else f"{v:,} {currency}"


@dataclass(frozen=True)
class LoiDoc:
    plant_name: str
    contact_name: str
    contact_email: str
    line_name: str
    pilot_start: date
    price_after_pilot: int
    contact_title: Optional[str] = None
    criteria: tuple[LoiCriterion, ...] = ()
    pilot_days: int = 30
    currency: str = "USD"
    founder_name: str = "Founder"
    letter_date: Optional[date] = None

    def __post_init__(self) -> None:
        for name in ("plant_name", "contact_name", "contact_email", "line_name", "founder_name"):
            v = (getattr(self, name) or "").strip()
            if not v or len(v) > MAX_TEXT:
                raise LoiTemplateError(f"{name.replace('_', ' ')} is required (max {MAX_TEXT} characters)", field=name)
        if self.contact_title is not None and len(self.contact_title) > MAX_TEXT:
            raise LoiTemplateError(f"contact title is at most {MAX_TEXT} characters", field="contact_title")
        if not 1 <= self.pilot_days <= 90:
            raise LoiTemplateError("a pilot runs 1 to 90 days", field="pilot_days")
        if self.price_after_pilot < 0:
            raise LoiTemplateError("the price cannot be negative", field="price_after_pilot")
        seen: set[str] = set()
        for c in self.criteria:
            spec = LOI_CRITERIA.get(c.key)
            if spec is None:
                raise LoiTemplateError(f"unknown success criterion: {c.key}", field="criteria")
            if c.key in seen:
                raise LoiTemplateError(f"success criterion listed twice: {c.key}", field="criteria")
            seen.add(c.key)
            if not 0 < float(c.target) <= spec.max_target:
                raise LoiTemplateError(f"{spec.label}: the target must be above 0 and at most {_num(spec.max_target)}",
                                       field="criteria")


@dataclass(frozen=True)
class LoiSection:
    heading: str
    paragraphs: tuple[str, ...] = ()
    bullets: tuple[str, ...] = ()
    #: (for whom, printed name) per signature block; only the last section has them
    signatures: tuple[tuple[str, str], ...] = ()


def _contact(d: LoiDoc) -> str:
    t = (d.contact_title or "").strip()
    return f"{d.contact_name.strip()}, {t}" if t else d.contact_name.strip()


def criterion_sentence(c: LoiCriterion) -> str:
    return LOI_CRITERIA[c.key].sentence.format(target=_num(float(c.target)))


def loi_sections(d: LoiDoc) -> list[LoiSection]:
    """The letter, top to bottom. Plain words; every renderer uses exactly this."""
    plant, line = d.plant_name.strip(), d.line_name.strip()
    dated = f" Date: {_day(d.letter_date)}." if d.letter_date else ""
    crit = tuple(criterion_sentence(c) for c in d.criteria)
    return [
        LoiSection("Letter of intent: design-partner pilot", paragraphs=(
            f"Between {plant} (\"the plant\") and {COMPANY}.{dated}",
            "This letter records what both sides intend. It is not a contract and creates no obligation to buy.",
        )),
        LoiSection("The pilot", paragraphs=(
            f"The plant intends to run a free {d.pilot_days}-day pilot of {COMPANY} on one line: {line}. "
            f"The pilot starts on {_day(d.pilot_start)}.",
        )),
        LoiSection("How we will judge it", paragraphs=() if crit else (
            "The plant and Racklore will agree the success criteria before the pilot starts.",), bullets=crit),
        LoiSection("After the pilot", paragraphs=(
            "If the criteria are met, the plant intends to consider a paid plan at the published price of "
            f"{_money(d.price_after_pilot, d.currency)} a year for the line. There is no obligation to buy, "
            "and the plant can stop the pilot at any time.",
        )),
        LoiSection(f"What {COMPANY} provides", bullets=(
            f"Read-only setup: {COMPANY} reads exports and data and never writes to a PLC, MES or CMMS.",
            "The security pack for the plant's IT and OT review, before any data moves.",
            "A weekly check-in with the plant contact during the pilot.",
            "Data export and deletion at the end of the pilot: the plant gets its data back and we delete our copy.",
        )),
        LoiSection("Signatures", signatures=((f"For {plant}", _contact(d)), (f"For {COMPANY}", d.founder_name.strip()))),
    ]


# ---- email (prepared for the founder; never sent from here) ---------------------------------------------------

@dataclass(frozen=True)
class LoiEmail:
    to: str
    subject: str
    body: str


def loi_email(d: LoiDoc, link: str) -> LoiEmail:
    first = d.contact_name.strip().split()[0]
    crit = "".join(f"\n- {criterion_sentence(c)}" for c in d.criteria) or "\n- to agree together before we start"
    body = (
        f"Hi {first},\n\n"
        f"Thank you for the call. As promised, here is a short, non-binding letter of intent for a free "
        f"{d.pilot_days}-day pilot of {COMPANY} on {d.line_name.strip()}, starting {_day(d.pilot_start)}.\n\n"
        f"You can read it and download the PDF or Word file here:\n{link}\n\n"
        f"How we would judge the pilot:{crit}\n\n"
        "It is one page and not a contract. Please review it with your counsel. If it looks right, sign it and "
        "send it back to me; if anything should change, tell me and I will update it.\n\n"
        f"Best regards,\n{d.founder_name.strip()}"
    )
    return LoiEmail(to=d.contact_email.strip(), subject=f"Letter of intent: {COMPANY} pilot at {d.plant_name.strip()}",
                    body=body)


def loi_file_stem(d: LoiDoc) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", d.plant_name).strip("-")[:60].strip("-")
    return f"LOI-{slug or 'plant'}"


# ---- PDF ------------------------------------------------------------------------------------------------------

INK, INK_MUTED, LINE = "#121820", "#556171", "#DDE1E7"      # apps/web/app/globals.css tokens


def render_loi_pdf(d: LoiDoc, *, compress: bool = True) -> bytes:
    """One Letter-size page. Very long values shrink the type until it fits. ``compress=False`` keeps page streams
    readable (tests)."""
    out = b""
    for scale in (1.0, 0.9, 0.8, 0.7, 0.6):
        out, pages = _pdf(d, scale, compress)
        if pages == 1:
            break
    return out


def _pdf(d: LoiDoc, k: float, compress: bool) -> tuple[bytes, int]:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    margin = 18 * mm
    ink, muted = colors.HexColor(INK), colors.HexColor(INK_MUTED)
    h1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=16 * k, leading=20 * k, textColor=ink,
                        spaceAfter=6 * k)
    h2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=11 * k, leading=14 * k, textColor=ink,
                        spaceBefore=8 * k, spaceAfter=3 * k)
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=9.5 * k, leading=13 * k, textColor=ink,
                          spaceAfter=3 * k)
    bullet = ParagraphStyle("bullet", parent=body, leftIndent=12, bulletIndent=2, spaceAfter=1.5 * k)
    small = ParagraphStyle("small", parent=body, fontSize=8.5 * k, leading=11 * k, textColor=muted)

    def p(text: str, style: ParagraphStyle) -> Paragraph:
        return Paragraph(escape(text), style)

    story: list = []
    for i, s in enumerate(loi_sections(d)):
        if s.signatures:
            story.append(Spacer(1, 10 * k))
            cells = []
            for who, name in s.signatures:
                cells.append([p(who, h2), Spacer(1, 18 * k), p("Signature: ______________________________", body),
                              p(f"Name: {name}", body), p("Date: ____________________", body)])
            t = Table([cells], colWidths=[(LETTER[0] - 2 * margin) / 2] * 2)
            t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                   ("LINEABOVE", (0, 0), (-1, 0), 0.5, colors.HexColor(LINE))]))
            story.append(KeepTogether(t))
            continue
        story.append(p(s.heading, h1 if i == 0 else h2))
        story.extend(p(x, small if i == 0 and j else body) for j, x in enumerate(s.paragraphs))
        story.extend(Paragraph(escape(b), bullet, bulletText="•") for b in s.bullets)

    pages = [0]

    def footer(canvas, _doc) -> None:
        pages[0] += 1
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(muted)
        canvas.drawString(margin, 10 * mm, LOI_FOOTER)
        canvas.restoreState()

    buf = io.BytesIO()
    pdf = SimpleDocTemplate(buf, pagesize=LETTER, leftMargin=margin, rightMargin=margin, topMargin=margin,
                            bottomMargin=margin, title=f"Letter of intent: {d.plant_name.strip()}", author=COMPANY,
                            pageCompression=1 if compress else 0, invariant=1)
    pdf.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue(), pages[0]


# ---- DOCX (hand-written WordprocessingML: no extra dependency) --------------------------------------------------

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/word/footer1.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
    '</Types>'
)
_ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="word/document.xml"/></Relationships>'
)
_DOC_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rIdFooter1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="footer1.xml"/>'
    '</Relationships>'
)


def _run(text: str, *, bold: bool = False, size: int = 20, color: str | None = None) -> str:
    props = ("<w:b/>" if bold else "") + (f'<w:color w:val="{color}"/>' if color else "") + f'<w:sz w:val="{size}"/>'
    return f'<w:r><w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial"/>{props}</w:rPr>' \
           f'<w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def _para(text: str, *, bold: bool = False, size: int = 20, before: int = 0, after: int = 80,
          indent: int = 0, color: str | None = None) -> str:
    ind = f'<w:ind w:left="{indent}" w:hanging="200"/>' if indent else ""
    return f'<w:p><w:pPr><w:spacing w:before="{before}" w:after="{after}"/>{ind}</w:pPr>' \
           f'{_run(text, bold=bold, size=size, color=color)}</w:p>'


def render_loi_docx(d: LoiDoc) -> bytes:
    """The same letter as a Word file, so a plant's counsel can mark it up."""
    parts: list[str] = []
    for i, s in enumerate(loi_sections(d)):
        if s.signatures:
            cells = []
            for who, name in s.signatures:
                inner = "".join([_para(who, bold=True, size=22, before=120, after=360),
                                 _para("Signature: ______________________________"),
                                 _para(f"Name: {name}"), _para("Date: ____________________")])
                cells.append(f'<w:tc><w:tcPr><w:tcW w:w="4500" w:type="dxa"/></w:tcPr>{inner}</w:tc>')
            parts.append('<w:tbl><w:tblPr><w:tblW w:w="9000" w:type="dxa"/></w:tblPr>'
                         '<w:tblGrid><w:gridCol w:w="4500"/><w:gridCol w:w="4500"/></w:tblGrid>'
                         f'<w:tr>{"".join(cells)}</w:tr></w:tbl>')
            continue
        parts.append(_para(s.heading, bold=True, size=32 if i == 0 else 22, before=0 if i == 0 else 200))
        parts.extend(_para(x, color="556171" if i == 0 and j else None) for j, x in enumerate(s.paragraphs))
        parts.extend(_para(f"• {b}", indent=360) for b in s.bullets)
    sect = ('<w:sectPr><w:footerReference w:type="default" r:id="rIdFooter1"/>'
            '<w:pgSz w:w="12240" w:h="15840"/>'
            '<w:pgMar w:top="1020" w:right="1020" w:bottom="1020" w:left="1020" w:header="500" w:footer="500" '
            'w:gutter="0"/></w:sectPr>')
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w:document xmlns:w="{_W_NS}" xmlns:r="{_R_NS}"><w:body>{"".join(parts)}{sect}</w:body></w:document>')
    footer = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              f'<w:ftr xmlns:w="{_W_NS}" xmlns:r="{_R_NS}">{_para(LOI_FOOTER, size=16, color="556171", after=0)}</w:ftr>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in (("[Content_Types].xml", _CONTENT_TYPES), ("_rels/.rels", _ROOT_RELS),
                           ("word/document.xml", document), ("word/_rels/document.xml.rels", _DOC_RELS),
                           ("word/footer1.xml", footer)):
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data.encode("utf-8"))
    return buf.getvalue()


__all__ = [
    "LOI_CRITERIA", "LOI_FOOTER", "LoiCriterion", "LoiCriterionSpec", "LoiDoc", "LoiEmail", "LoiSection",
    "LoiTemplateError", "criterion_sentence", "loi_email", "loi_file_stem", "loi_sections", "render_loi_docx",
    "render_loi_pdf",
]
