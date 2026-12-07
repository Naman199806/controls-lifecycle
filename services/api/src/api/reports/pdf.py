"""RiskReport -> PDF bytes (reportlab, pure Python). Landscape A4 or Letter, "Page X of Y" footer."""
from __future__ import annotations

import io
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, LETTER, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import (
    KeepTogether, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

from .model import RiskReport
from .tokens import INK, INK_MUTED, LINE, STATUS_FILLS, SUNKEN

PAPERS = {"a4": A4, "letter": LETTER}
MARGIN = 12 * mm


def _c(hex_: str) -> colors.Color:
    return colors.HexColor(f"#{hex_}")


_ss = getSampleStyleSheet()
H1 = ParagraphStyle("h1", parent=_ss["Title"], fontName="Helvetica-Bold", fontSize=20, leading=24,
                    alignment=TA_LEFT, textColor=_c(INK), spaceAfter=4)
H2 = ParagraphStyle("h2", parent=_ss["Heading2"], fontName="Helvetica-Bold", fontSize=12, leading=15,
                    textColor=_c(INK), spaceBefore=10, spaceAfter=4)
BODY = ParagraphStyle("body", parent=_ss["BodyText"], fontName="Helvetica", fontSize=9, leading=12,
                      textColor=_c(INK))
MUTED = ParagraphStyle("muted", parent=BODY, textColor=_c(INK_MUTED))
CELL = ParagraphStyle("cell", parent=BODY, fontSize=7.5, leading=9.5)
CELL_MONO = ParagraphStyle("cellmono", parent=CELL, fontName="Courier")
HEAD = ParagraphStyle("head", parent=CELL, fontName="Helvetica-Bold", textColor=_c(INK_MUTED))


def _p(text: object, style: ParagraphStyle = CELL) -> Paragraph:
    return Paragraph(escape("" if text is None else str(text)).replace("\n", "<br/>"), style)


class _NumberedCanvas(rl_canvas.Canvas):
    """Defers page output so the footer can say "Page X of Y"."""

    footer_left = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pages: list[dict] = []

    def showPage(self):  # noqa: N802 (reportlab API)
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._pages)
        for state in self._pages:
            self.__dict__.update(state)
            self._footer(total)
            super().showPage()
        super().save()

    def _footer(self, total: int) -> None:
        w, _ = self._pagesize
        self.setFont("Helvetica", 7.5)
        self.setFillColor(_c(INK_MUTED))
        self.drawString(MARGIN, 7 * mm, self.footer_left)
        self.drawRightString(w - MARGIN, 7 * mm, f"Page {self._pageNumber} of {total}")


def _summary_table(r: RiskReport) -> Table:
    s = r.summary
    tiles = [
        ("Devices", str(s.devices), INK),
        ("End of Life", str(s.end_of_life), STATUS_FILLS["end_of_life"][1]),
        ("Discontinued", str(s.discontinued), STATUS_FILLS["discontinued"][1]),
        ("No spare", str(s.no_spare) if s.spares_checked else "Not checked", INK),
        ("Top risk score", f"{s.top_risk_score} ({s.top_risk_band})", INK),
    ]
    labels = [_p(t[0], MUTED) for t in tiles]
    values = [Paragraph(escape(v), ParagraphStyle("v", parent=BODY, fontName="Helvetica-Bold", fontSize=16,
                                                  leading=20, textColor=_c(col))) for _, v, col in tiles]
    t = Table([labels, values], hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, _c(LINE)),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, _c(LINE)),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return t


def _device_table(r: RiskReport, width: float) -> LongTable:
    cols = [("Risk", 0.05), ("Status", 0.09), ("Catalog no.", 0.11), ("Description", 0.13), ("Vendor", 0.10),
            ("Machine", 0.10), ("Slot", 0.04), ("Lifecycle source / checked", 0.18), ("Spares", 0.07),
            ("Replacement candidates", 0.13)]
    data = [[_p(name, HEAD) for name, _ in cols]]
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), _c(SUNKEN)),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, _c(LINE)),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]
    for i, d in enumerate(r.devices, start=1):
        soft, strong = STATUS_FILLS.get(d.lifecycle.status, STATUS_FILLS["unknown"])
        status = Paragraph(escape(d.lifecycle.label),
                           ParagraphStyle(f"st{i}", parent=CELL, fontName="Helvetica-Bold", textColor=_c(strong)))
        src = d.lifecycle.source_label + (f"\nChecked {d.lifecycle.checked_on.isoformat()}"
                                          if d.lifecycle.checked_on else "")
        spares = "Not checked" if d.spares_on_shelf is None else f"{d.spares_on_shelf}\n{d.spare_note}"
        cands = "\n".join(f"{c.catalog_number}: {c.verdict_label}\nCites {', '.join(x.rule_id for x in c.citations) or 'no rule'}"
                          for c in d.candidates) or "None documented"
        data.append([
            _p(f"{d.risk_score}\n{d.risk_band}"), status, _p(d.catalog_number, CELL_MONO), _p(d.description or "—"),
            _p(d.vendor), _p(f"{d.machine}\n{d.device_name}"), _p("" if d.slot is None else d.slot),
            _p(src), _p(spares), _p(cands),
        ])
        style.append(("BACKGROUND", (1, i), (1, i), _c(soft)))
    t = LongTable(data, colWidths=[width * f for _, f in cols], repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle(style))
    return t


def _sources_table(r: RiskReport, width: float) -> LongTable:
    data = [[_p(h, HEAD) for h in ("Kind", "Reference", "Source", "Note", "Checked")]]
    for s in r.sources:
        data.append([_p(s.kind), _p(s.reference, CELL_MONO), _p(s.url or "—"), _p(s.note),
                     _p(s.checked_on.isoformat() if s.checked_on else "")])
    t = LongTable(data, colWidths=[width * f for f in (0.08, 0.16, 0.38, 0.30, 0.08)], repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), _c(SUNKEN)),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, _c(LINE)),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return t


def render_pdf(report: RiskReport, paper: str = "a4") -> bytes:
    if paper not in PAPERS:
        raise ValueError(f"paper must be one of {sorted(PAPERS)}, got {paper!r}")
    size = landscape(PAPERS[paper])
    buf = io.BytesIO()
    c = report.cover
    doc = SimpleDocTemplate(buf, pagesize=size, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN,
                            bottomMargin=14 * mm, title=f"{c.title}: {c.scope_name}", author=c.generated_by,
                            creator="Racklore")
    width = size[0] - 2 * MARGIN

    story: list = [
        _p(f"{c.company} · {c.plant_name}", MUTED),
        Paragraph(escape(f"{c.title}: {c.scope_name}"), H1),
        _p(f"{c.scope.capitalize()} report · {c.report_date.isoformat()} · Generated by {c.generated_by}", MUTED),
        Spacer(1, 6 * mm),
        _summary_table(report),
        Spacer(1, 2 * mm),
        _p("Risk scores are a planning signal for spares and lifecycle exposure. They do not say whether a "
           "part is compatible or safe to install.", MUTED),
        Paragraph("Devices by risk", H2),
    ]
    if report.devices:
        story.append(_device_table(report, width))
    else:
        story.append(_p("No devices in this scope yet. Upload a PLC project to list its hardware.", BODY))
    story.append(KeepTogether([Paragraph("How the score works", H2)] +
                              [_p(p, BODY) for p in report.method.paragraphs]))
    story += [Paragraph("Sources", H2), _sources_table(report, width)]

    class _Canvas(_NumberedCanvas):
        footer_left = f"Racklore · {c.company} · {c.scope_name} · {c.report_date.isoformat()}"

    doc.build(story, canvasmaker=_Canvas)
    return buf.getvalue()


__all__ = ["PAPERS", "render_pdf"]
