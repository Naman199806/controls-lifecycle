"""Pilot proof documents (brief 278): the case-study draft and the LOI pack.

* ``case_study_blocks`` builds the draft from APPROVED snapshots only (``rules.pilot_scorecard.approved_snapshots``
  as plain dicts); with none it raises. Quotes are blanks for the customer to write themselves: this module has no
  parameter that takes quote text, and it draws no logo. The customer name is off by default (anonymous): the plant,
  the line names and the approver's name are then left out.
* ``loi_pack_blocks`` builds the printable one-pager (scope, success criteria from the scorecard, next step) and a
  template letter of intent with every commercial term left blank for the two sides to fill in. It names no price.

Both render to PDF and DOCX from the same blocks, so the two never drift. Pure Python, no network, no AI. The numbers
come from the scorecard rule; nothing here computes or rounds a result, and nothing says a part is compatible.
"""
from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Sequence
from xml.sax.saxutils import escape

from .loi import (
    INK, INK_MUTED, LINE, _CONTENT_TYPES, _DOC_RELS, _R_NS, _ROOT_RELS, _W_NS, _para,
)

CASE_STUDY_FOOTER = "Draft built from numbers the plant manager approved. Quotes are the customer's own words."
LOI_PACK_FOOTER = "Non-binding letter of intent. Not a contract. Review with your counsel."
QUOTE_BLANK = "[Quote: to be written by the customer, in their own words]"
BLANK = "______________________________"
READ_ONLY = "Racklore reads exports and data from your systems and never writes to a PLC, MES or CMMS."
ANONYMOUS_PLANT = "A pilot plant"


class PilotProofError(ValueError):
    def __init__(self, message: str, *, code: str = "REPORTS_PILOT_PROOF_INVALID"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Block:
    heading: str
    paragraphs: tuple[str, ...] = ()
    bullets: tuple[str, ...] = ()
    page_break_before: bool = False


def _num(v: float) -> str:
    return f"{v:,.1f}"


def _plural(n: int, w: str) -> str:
    return f"{n} {w}{'' if n == 1 else 's'}"


# ---- case-study draft -------------------------------------------------------------------------------

def case_study_blocks(snapshots: Sequence[Mapping[str, Any]], *, plant_name: str = "", show_name: bool = False,
                      pilot_window: Optional[tuple[str, str]] = None) -> list[Block]:
    """The one-page draft. ``show_name`` False (the default) leaves the plant and its line names out."""
    if not snapshots:
        raise PilotProofError("No approved lines: a case study uses approved numbers only.",
                              code="REPORTS_NO_APPROVED_NUMBERS")
    named = bool(show_name and plant_name.strip())
    who = plant_name.strip() if named else ANONYMOUS_PLANT
    total = sum(float(s["recovered_minutes"]) for s in snapshots)
    weeks = sum(int(s["clean_weeks"]) for s in snapshots)
    window = f" from {pilot_window[0]} to {pilot_window[1]}" if pilot_window else ""
    lines_txt = [
        f"{(s['name'] if named else f'Line {i}')}: {_num(float(s['recovered_minutes']))} minutes recovered over "
        f"{_plural(int(s['clean_weeks']), 'clean week')} (baseline {_num(float(s['baseline_weekly_minutes']))} minutes "
        f"of stops per week; {int(s['flagged_weeks'])} flagged week{'' if int(s['flagged_weeks']) == 1 else 's'} left out). "
        f"{s['confidence_words']}"
        for i, s in enumerate(snapshots, 1)]
    approvals = []
    for i, s in enumerate(snapshots, 1):
        on = str(s["approved_at"])[:10]
        by = f"{s['approved_by']}, {s['approved_role']}" if named else f"the {str(s['approved_role']).lower()}"
        approvals.append(f"{(s['name'] if named else f'Line {i}')}: approved by {by} on {on}.")
    return [
        Block(f"{who}: pilot results (draft)", (
            f"Over {_plural(len(snapshots), 'approved line')}{window}, the pilot recovered {_num(total)} minutes of "
            f"downtime against a baseline fixed before go-live, counting {_plural(weeks, 'clean week')}.",)),
        Block("Approved numbers", tuple(lines_txt)),
        Block("How these numbers were made", (
            "Each line's baseline was locked before go-live. A week counts only when production volume stayed within "
            "20% of the baseline and the line was not down for other reasons; other weeks are listed and left out. "
            "The numbers come from fixed rules, not from AI, and each line's plant manager approved or disputed them.",)),
        Block("In the customer's words", (
            "What was the problem before the pilot?", QUOTE_BLANK, "What changed on the floor?", QUOTE_BLANK,
            "Would you recommend it to another plant, and why?", QUOTE_BLANK)),
        Block("Sign-off", tuple(approvals)),
        Block("About this draft", (READ_ONLY, (
            "The customer name is shown because it was switched on for this draft. No logo is included." if named else
            "No logo is included. Add the customer's name or logo only with their written permission."))),
    ]


# ---- LOI pack ---------------------------------------------------------------------------------------

def loi_pack_blocks(*, plant_name: str = "", lines: Sequence[str] = (), pilot_start: str = "",
                    criteria: Sequence[Mapping[str, str]] = (), next_step: str = "") -> list[Block]:
    """Page 1 the one-pager, page 2 the template letter. ``criteria`` items: label, target, found (from the scorecard)."""
    plant = plant_name.strip() or BLANK
    scope = ", ".join(l.strip() for l in lines if l.strip()) or BLANK
    crit = tuple(
        f"{c['label']}: target {c['target']}; found so far {c.get('found') or 'not measured yet'}." for c in criteria
    ) or ("Success criteria: agree with the plant manager before the pilot starts.",)
    step = next_step.strip() or "Review the approved results together, then agree the next stage in writing."
    return [
        Block("Pilot one-pager", (
            f"Plant: {plant}", f"Scope: {scope}", f"Pilot start: {pilot_start.strip() or BLANK}", READ_ONLY)),
        Block("Success criteria", crit),
        Block("Next step", (step,)),
        Block("Letter of intent (template)", (
            f"This letter records that {plant} intends to continue with {COMPANY_NAME} after the pilot described above, "
            "if the success criteria are met. It is not a contract and binds neither side until a definitive "
            "agreement is signed.",), page_break_before=True),
        Block("Commercial terms (to be agreed and filled in by both sides)", (
            f"Term of the agreement: {BLANK}", f"Price: {BLANK}", f"Billing and payment: {BLANK}",
            f"Start date: {BLANK}", f"Who may see the results (internal, investors, public): {BLANK}")),
        Block("Signatures", (
            f"For {plant}   Name: {BLANK}   Title: {BLANK}   Signature: {BLANK}   Date: {BLANK}",
            f"For {COMPANY_NAME}   Name: {BLANK}   Title: {BLANK}   Signature: {BLANK}   Date: {BLANK}")),
    ]


COMPANY_NAME = "Racklore"


# ---- renderers --------------------------------------------------------------------------------------

def render_pdf(blocks: Sequence[Block], *, footer: str, title: str, compress: bool = True) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

    margin = 18 * mm
    ink, muted = colors.HexColor(INK), colors.HexColor(INK_MUTED)
    h1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=16, leading=20, textColor=ink, spaceAfter=6)
    h2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=ink, spaceBefore=9, spaceAfter=3)
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=9.5, leading=13, textColor=ink, spaceAfter=3)
    bullet = ParagraphStyle("bullet", parent=body, leftIndent=12, bulletIndent=2)
    story: list = []
    for i, b in enumerate(blocks):
        if b.page_break_before:
            story.append(PageBreak())
        story.append(Paragraph(escape(b.heading), h1 if i == 0 or b.page_break_before else h2))
        story.extend(Paragraph(escape(p), body) for p in b.paragraphs)
        story.extend(Paragraph(escape(x), bullet, bulletText="•") for x in b.bullets)
    story.append(Spacer(1, 1))

    def foot(canvas, _doc) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(muted)
        canvas.drawString(margin, 10 * mm, footer)
        canvas.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=LETTER, leftMargin=margin, rightMargin=margin, topMargin=margin, bottomMargin=margin,
                      title=title, author=COMPANY_NAME, pageCompression=1 if compress else 0,
                      invariant=1).build(story, onFirstPage=foot, onLaterPages=foot)
    return buf.getvalue()


def render_docx(blocks: Sequence[Block], *, footer: str) -> bytes:
    parts: list[str] = []
    for i, b in enumerate(blocks):
        if b.page_break_before:
            parts.append('<w:p><w:r><w:br w:type="page"/></w:r></w:p>')
        parts.append(_para(b.heading, bold=True, size=32 if i == 0 or b.page_break_before else 22, before=0 if i == 0 else 200))
        parts.extend(_para(p) for p in b.paragraphs)
        parts.extend(_para(f"• {x}", indent=360) for x in b.bullets)
    sect = ('<w:sectPr><w:footerReference w:type="default" r:id="rIdFooter1"/><w:pgSz w:w="12240" w:h="15840"/>'
            '<w:pgMar w:top="1020" w:right="1020" w:bottom="1020" w:left="1020" w:header="500" w:footer="500" '
            'w:gutter="0"/></w:sectPr>')
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<w:document xmlns:w="{_W_NS}" xmlns:r="{_R_NS}"><w:body>{"".join(parts)}{sect}</w:body></w:document>')
    ftr = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           f'<w:ftr xmlns:w="{_W_NS}" xmlns:r="{_R_NS}">{_para(footer, size=16, color="556171", after=0)}</w:ftr>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in (("[Content_Types].xml", _CONTENT_TYPES), ("_rels/.rels", _ROOT_RELS),
                           ("word/document.xml", document), ("word/_rels/document.xml.rels", _DOC_RELS),
                           ("word/footer1.xml", ftr)):
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, data.encode("utf-8"))
    return buf.getvalue()


def render_case_study_pdf(snapshots: Sequence[Mapping[str, Any]], **kw: Any) -> bytes:
    compress = kw.pop("compress", True)
    return render_pdf(case_study_blocks(snapshots, **kw), footer=CASE_STUDY_FOOTER, title="Pilot case study (draft)",
                      compress=compress)


def render_case_study_docx(snapshots: Sequence[Mapping[str, Any]], **kw: Any) -> bytes:
    return render_docx(case_study_blocks(snapshots, **kw), footer=CASE_STUDY_FOOTER)


def render_loi_pack_pdf(*, compress: bool = True, **kw: Any) -> bytes:
    return render_pdf(loi_pack_blocks(**kw), footer=LOI_PACK_FOOTER, title="Pilot one-pager and letter of intent",
                      compress=compress)


def render_loi_pack_docx(**kw: Any) -> bytes:
    return render_docx(loi_pack_blocks(**kw), footer=LOI_PACK_FOOTER)


__all__ = ["ANONYMOUS_PLANT", "Block", "CASE_STUDY_FOOTER", "LOI_PACK_FOOTER", "PilotProofError", "QUOTE_BLANK",
           "case_study_blocks", "loi_pack_blocks", "render_case_study_docx", "render_case_study_pdf", "render_docx",
           "render_loi_pack_docx", "render_loi_pack_pdf", "render_pdf"]
