"""One-page case study PDF (brief 136): the measured results, each with its data window and source, as the plant
approved them. Deterministic (invariant PDF, fixed fonts); no logo, no invented number, no LLM."""
from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import date
from typing import Any, Optional, Sequence
from xml.sax.saxutils import escape

from .tokens import INK, INK_MUTED, LINE, SUNKEN

FOOTER = ("Every number is a measured result from the plant's own records, shown with the dates it was measured "
          "over. No estimate is shown. Approved by the plant before publication. Racklore reads plant systems and "
          "never writes to a PLC, MES or CMMS.")


@dataclass(frozen=True)
class CaseStudyPage:
    """What the page shows; built by the route from the stored study."""
    who: str
    title: str
    summary: str
    metrics: Sequence[dict[str, Any]]
    quote: Optional[str]
    quote_by: Optional[str]
    status: str
    approved_on: Optional[date]
    source: str


def _fmt(v: Any) -> str:
    if v is None:
        return "-"
    f = float(v)
    return f"{int(f):,}" if f.is_integer() else f"{f:,.2f}".rstrip("0").rstrip(".")


def _window(w: Any) -> str:
    if not w:
        return ""
    a, b = date.fromisoformat(str(w["start"])), date.fromisoformat(str(w["end"]))
    return f"{a:%d %b %Y} to {b:%d %b %Y}"


def metric_value(m: dict[str, Any]) -> str:
    """'5 to 2 hours (-3)' for a before/after result, else '14 parts'."""
    unit = m.get("unit") or ""
    if m.get("before") is not None and m.get("after") is not None:
        d = float(m["value"])
        return f"{_fmt(m['before'])} to {_fmt(m['after'])} {unit} ({'+' if d > 0 else ''}{_fmt(d)})".strip()
    return f"{_fmt(m.get('value'))} {unit}".strip()


def metric_when(m: dict[str, Any]) -> str:
    after = _window(m.get("window"))
    before = _window(m.get("before_window"))
    return f"Before: {before}. After: {after}." if before else after


def render_case_study_pdf(page: CaseStudyPage) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepInFrame, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ink, muted = colors.HexColor(f"#{INK}"), colors.HexColor(f"#{INK_MUTED}")
    st = {"k": ParagraphStyle("k", fontName="Helvetica", fontSize=8.5, leading=11, textColor=muted),
          "h": ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=17, leading=21, textColor=ink),
          "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=10.5, leading=14, spaceBefore=8,
                               textColor=ink),
          "b": ParagraphStyle("b", fontName="Helvetica", fontSize=9.5, leading=13, textColor=ink),
          "q": ParagraphStyle("q", fontName="Helvetica-Oblique", fontSize=11, leading=15, textColor=ink),
          "s": ParagraphStyle("s", fontName="Helvetica", fontSize=7.5, leading=9.5, textColor=muted)}
    width = A4[0] - 32 * mm
    draft = page.status != "published"
    story: list[Any] = [Paragraph(escape(page.who), st["k"]), Spacer(1, 2), Paragraph(escape(page.title), st["h"])]
    if draft:
        story.append(Paragraph(escape(f"Not published: {page.status.replace('_', ' ')}. Do not share until the plant "
                                      "approves it and it is published."), st["s"]))
    if page.summary:
        story += [Spacer(1, 6), Paragraph(escape(page.summary), st["b"])]
    story.append(Paragraph("Measured results", st["h2"]))
    rows: list[list[Any]] = [["Result", "Measured", "When", "Source"]]
    for m in page.metrics:
        rows.append([Paragraph(escape(str(m.get("label", ""))), st["b"]), Paragraph(escape(metric_value(m)), st["b"]),
                     Paragraph(escape(metric_when(m)), st["s"]), Paragraph(escape(str(m.get("note") or "")), st["s"])])
    t = Table(rows, colWidths=[width * 0.24, width * 0.2, width * 0.26, width * 0.3], repeatRows=1)
    t.setStyle(TableStyle([("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{SUNKEN}")),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor(f"#{LINE}"))]))
    story.append(t)
    if page.quote:
        story += [Spacer(1, 10), Paragraph(escape(f"“{page.quote}”"), st["q"]),
                  Paragraph(escape(f"{page.quote_by or ''}, in their own words"), st["k"])]
    story += [Spacer(1, 10)]
    if page.approved_on:
        story.append(Paragraph(escape(f"Approved by the plant on {page.approved_on:%d %B %Y}."), st["s"]))
    story += [Paragraph(escape(FOOTER), st["s"]), Spacer(1, 3), Paragraph(escape(page.source), st["s"])]

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=16 * mm,
                            bottomMargin=14 * mm, title=page.title, author="Racklore", creator="Racklore",
                            producer="Racklore", subject="Case study", invariant=1)
    doc.build([KeepInFrame(width, A4[1] - 30 * mm, story, mode="shrink")])
    return buf.getvalue()


__all__ = ["CaseStudyPage", "FOOTER", "metric_value", "metric_when", "render_case_study_pdf"]
