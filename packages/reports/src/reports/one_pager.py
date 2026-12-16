"""The one-pager (brief 229): one Letter page per person, from the record ``rules.contribution`` built.

Nothing is written here about a person: every line on the page is a value or a template sentence from the record, plus
the two notes people typed themselves. No score, no ranking, no comparison between people, no AI.
"""
from __future__ import annotations

import io
import re
import zipfile
from typing import Any, Mapping, Sequence
from xml.sax.saxutils import escape

ONE_PAGER_FOOTER = ("Facts from Racklore for discussion. Decisions about people are made by managers and HR, "
                    "not by this software.")
INK, MUTED, LINE, BAR, PLANT = "#121820", "#556171", "#DDE1E7", "#2563EB", "#94A3B8"   # apps/web/app/globals.css


def one_pager_stem(record: Mapping[str, Any]) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", record["person"]["name"]).strip("-")[:60].strip("-")
    return f"one-pager-{slug or 'person'}-{record['period']['key']}"


def _bars(title: str, data: Sequence[Mapping[str, Any]], width: float, height: float) -> Any:
    from reportlab.graphics.shapes import Drawing, Line, Rect, String
    from reportlab.lib import colors

    d = Drawing(width, height)
    d.add(String(0, height - 8, title, fontName="Helvetica-Bold", fontSize=8.5, fillColor=colors.HexColor(INK)))
    if not any(x["value"] for x in data):
        d.add(String(0, height / 2, "no data yet", fontName="Helvetica", fontSize=8,
                     fillColor=colors.HexColor(MUTED)))
        return d
    top = max(x["value"] for x in data)
    step = width / len(data)
    base, room = 12.0, height - 34
    d.add(Line(0, base, width, base, strokeColor=colors.HexColor(LINE)))
    for i, x in enumerate(data):
        h = room * x["value"] / top
        mid = step * i + step / 2
        d.add(Rect(mid - min(step * 0.3, 14), base, min(step * 0.6, 28), h, fillColor=colors.HexColor(BAR),
                   strokeColor=None))
        d.add(String(mid, base + h + 2, f"{x['value']:g}", textAnchor="middle", fontName="Helvetica", fontSize=7.5,
                     fillColor=colors.HexColor(INK)))
        d.add(String(mid, 3, str(x["label"])[:max(4, int(step / 3.8))], textAnchor="middle", fontName="Helvetica",
                     fontSize=6.5, fillColor=colors.HexColor(MUTED)))
    return d


def _trend(title: str, data: Sequence[Mapping[str, Any]], width: float, height: float) -> Any:
    from reportlab.graphics.shapes import Circle, Drawing, Line, String
    from reportlab.lib import colors

    d = Drawing(width, height)
    d.add(String(0, height - 8, title, fontName="Helvetica-Bold", fontSize=8.5, fillColor=colors.HexColor(INK)))
    if not any(x["lines"] is not None or x["plant"] is not None for x in data):
        d.add(String(0, height / 2, "no data yet", fontName="Helvetica", fontSize=8,
                     fillColor=colors.HexColor(MUTED)))
        return d
    base, room = 12.0, height - 34
    left = 20.0
    step = (width - left) / len(data)
    for share in (0.0, 0.5, 1.0):
        y = base + room * share
        d.add(Line(left, y, width, y, strokeColor=colors.HexColor(LINE)))
        d.add(String(0, y - 2, f"{share * 100:.0f}%", fontName="Helvetica", fontSize=6.5,
                     fillColor=colors.HexColor(MUTED)))
    for key, colour, dash in (("plant", PLANT, [3, 2]), ("lines", BAR, None)):
        last = None
        for i, x in enumerate(data):
            v = x[key]
            if v is None:
                last = None
                continue
            point = (left + step * i + step / 2, base + room * min(v, 1.0))
            if last:
                d.add(Line(*last, *point, strokeColor=colors.HexColor(colour), strokeWidth=1.4, strokeDashArray=dash))
            d.add(Circle(*point, 1.6, fillColor=colors.HexColor(colour), strokeColor=None))
            last = point
    for i, x in enumerate(data):
        if len(data) <= 6 or i % 2 == 0:
            d.add(String(left + step * i + step / 2, 3, x["label"], textAnchor="middle", fontName="Helvetica",
                         fontSize=6.5, fillColor=colors.HexColor(MUTED)))
    d.add(String(width, height - 18, "their lines: solid   plant: dashed", textAnchor="end", fontName="Helvetica",
                 fontSize=6.5, fillColor=colors.HexColor(MUTED)))
    return d


def _page(record: Mapping[str, Any], width: float) -> list[Any]:
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    ink, muted = colors.HexColor(INK), colors.HexColor(MUTED)
    h1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=15, leading=18, textColor=ink)
    h2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=10, leading=13, textColor=ink, spaceBefore=6,
                        spaceAfter=2)
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=8.5, leading=11, textColor=ink)
    small = ParagraphStyle("small", parent=body, fontSize=7.5, leading=9.5, textColor=muted)

    def p(text: str, style: ParagraphStyle = body) -> Paragraph:
        return Paragraph(escape(text), style)

    def grid(cells: list[list[Any]], widths: list[float]) -> Table:
        t = Table(cells, colWidths=widths)
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                               ("RIGHTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 1),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        return t

    who, period = record["person"], record["period"]
    story: list[Any] = [
        p(who["name"], h1),
        p(" · ".join(x for x in (who.get("title"), who.get("department"),
                                  f"Manager: {who['manager']}" if who.get("manager") else None,
                                  f"{period['label']} ({period['start']} to {period['end']})") if x), small),
    ]
    context = record["context"]
    story.append(p("Context for every number on this page", h2))
    story.extend(p(x, small) for x in (context["workload"]["sentence"], *(ln["sentence"] for ln in context["lines"])))

    charts, half = record["charts"], width / 2
    story.append(Spacer(1, 6))
    story.append(grid([
        [_bars("Verified wins over time", charts["wins_over_time"], half - 8, 84),
         _bars("Goals by status", charts["goals_status"], half - 8, 84)],
        [_bars("Work done by kind", charts["work_by_kind"], half - 8, 84),
         _trend("OEE: their lines and the plant", charts["line_trend"], half - 8, 84)],
    ], [half, half]))

    story.append(p("Numbers", h2))
    cells = [p(f"{m['label']}: {m['display']}") for m in record["metrics"]]
    rows = [cells[i:i + 3] + [""] * (3 - len(cells[i:i + 3])) for i in range(0, len(cells), 3)]
    if rows:
        story.append(grid(rows, [width / 3] * 3))

    story.append(p("Top verified wins", h2))
    for w in record["top_wins"]:
        saved = "" if w["savings_per_month"] is None else f", ${w['savings_per_month']:,.0f} a month saved"
        story.append(p(f"{w['title']} ({w['role']}, {w['on']}): {w['minutes_per_month']:,.0f} min a month "
                       f"recovered{saved}"))
    if not record["top_wins"]:
        story.append(p("No verified win in this period.", small))

    story.append(p("Open goals", h2))
    for g in record["open_goals"][:6]:
        story.append(p(f"{g['title']} (due {g['due']})"))
    if len(record["open_goals"]) > 6:
        story.append(p(f"and {len(record['open_goals']) - 6} more", small))
    if not record["open_goals"]:
        story.append(p("No open goal.", small))

    notes = record.get("notes") or {}
    for side, heading in (("person", f"Note from {who['name']}"), ("manager", "Manager's note")):
        note = notes.get(side)
        story.append(p(heading, h2))
        story.append(p(note["text"]) if note else p("No note.", small))
    return story


def render_one_pagers_pdf(records: Sequence[Mapping[str, Any]], *, compress: bool = True) -> bytes:
    """One page per record, in the order given. A crowded page shrinks to fit; it never spills onto a second."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepInFrame, PageBreak, Paragraph, SimpleDocTemplate
    from reportlab.lib.styles import ParagraphStyle

    margin = 14 * mm
    width, height = LETTER[0] - 2 * margin, LETTER[1] - 2 * margin
    story: list[Any] = []
    for i, record in enumerate(records):
        if i:
            story.append(PageBreak())
        story.append(KeepInFrame(width, height - 14, _page(record, width), mode="shrink"))
    if not story:
        story.append(Paragraph("No one to report on.", ParagraphStyle("x", fontName="Helvetica", fontSize=10)))

    def footer(canvas: Any, _doc: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor(MUTED))
        canvas.drawString(margin, 8 * mm, ONE_PAGER_FOOTER)
        canvas.restoreState()

    title = f"One-pager: {records[0]['person']['name']}" if len(records) == 1 else "One-pagers"
    buf = io.BytesIO()
    pdf = SimpleDocTemplate(buf, pagesize=LETTER, leftMargin=margin, rightMargin=margin, topMargin=margin,
                            bottomMargin=margin, title=title, author="Racklore",
                            pageCompression=1 if compress else 0, invariant=1)
    pdf.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def render_one_pagers_zip(records: Sequence[Mapping[str, Any]]) -> bytes:
    """One PDF per person, in the order given."""
    buf = io.BytesIO()
    seen: dict[str, int] = {}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for record in records:
            stem = one_pager_stem(record)
            seen[stem] = seen.get(stem, 0) + 1
            name = stem if seen[stem] == 1 else f"{stem}-{seen[stem]}"
            z.writestr(f"{name}.pdf", render_one_pagers_pdf([record]))
    return buf.getvalue()


__all__ = ["ONE_PAGER_FOOTER", "one_pager_stem", "render_one_pagers_pdf", "render_one_pagers_zip"]
