"""Line health report (PDF + XLSX) and the one-page pilot report (PDF). Deterministic bytes.

PDFs are built with reportlab's ``invariant`` flag (no timestamp, no random id) and no page compression
(zlib builds differ), set per document so concurrent requests never touch global state. XLSX files are
re-zipped with fixed timestamps and stored entries, as ``scripts/sample_report.py`` does.
Every number shown names the rows it came from (the "Rows" columns), using ``labels`` to turn evidence
ids into what a person recognises (work-order numbers, machine / device names).
"""
from __future__ import annotations

import io
import re
import zipfile
from typing import Mapping, Optional, Sequence
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape, portrait
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, LongTable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from rules import line_health as lh

from ..tokens import INK, INK_MUTED, LINE, STATUS_FILLS, SUNKEN
from .model import PilotReport

MARGIN = 12 * mm
FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
FIXED_STAMP = "2026-01-01T00:00:00Z"
STATUS_LABELS = {"discontinued": "Discontinued", "end_of_life": "End of Life"}
MISSING_LABEL = "Not provided"
MAX_ROW_LABELS = 12            # rows named per cell; the rest are counted ("+ 4 more")


def _c(hex_: str) -> colors.Color:
    return colors.HexColor(f"#{hex_}")


_ss = getSampleStyleSheet()
H1 = ParagraphStyle("lh1", parent=_ss["Title"], fontName="Helvetica-Bold", fontSize=18, leading=22,
                    alignment=TA_LEFT, textColor=_c(INK), spaceAfter=2)
H2 = ParagraphStyle("lh2", parent=_ss["Heading2"], fontName="Helvetica-Bold", fontSize=11.5, leading=14,
                    textColor=_c(INK), spaceBefore=9, spaceAfter=3)
BODY = ParagraphStyle("lbody", parent=_ss["BodyText"], fontName="Helvetica", fontSize=9, leading=12, textColor=_c(INK))
LEAD = ParagraphStyle("llead", parent=BODY, fontName="Helvetica-Bold", fontSize=12.5, leading=16)
MUTED = ParagraphStyle("lmuted", parent=BODY, textColor=_c(INK_MUTED))
CELL = ParagraphStyle("lcell", parent=BODY, fontSize=7.5, leading=9.5)
MONO = ParagraphStyle("lmono", parent=CELL, fontName="Courier")
HEAD = ParagraphStyle("lhead", parent=CELL, fontName="Helvetica-Bold", textColor=_c(INK_MUTED))
TILE = ParagraphStyle("ltile", parent=BODY, fontName="Helvetica-Bold", fontSize=15, leading=19)


def _p(text: object, style: ParagraphStyle = CELL) -> Paragraph:
    return Paragraph(escape("" if text is None else str(text)).replace("\n", "<br/>"), style)


def _rows(evidence: Sequence[str], labels: Mapping[str, str]) -> str:
    named = [labels.get(e, e) for e in evidence]
    extra = len(named) - MAX_ROW_LABELS
    return ", ".join(named[:MAX_ROW_LABELS]) + (f" + {extra} more" if extra > 0 else "")


def _table(data: list[list], widths: list[float]) -> LongTable:
    t = LongTable(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), _c(SUNKEN)), ("LINEBELOW", (0, 0), (-1, -1), 0.4, _c(LINE)),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3)]))
    return t


def _tiles(items: Sequence[tuple[str, str]], width: float) -> Table:
    t = Table([[_p(k, MUTED) for k, _ in items], [_p(v, TILE) for _, v in items]],
              colWidths=[width / len(items)] * len(items), hAlign="LEFT")
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, _c(LINE)), ("INNERGRID", (0, 0), (-1, -1), 0.5, _c(LINE)),
                           ("LEFTPADDING", (0, 0), (-1, -1), 8), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return t


def _doc(buf: io.BytesIO, size, title: str, author: str) -> SimpleDocTemplate:
    return SimpleDocTemplate(buf, pagesize=size, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=MARGIN,
                             bottomMargin=14 * mm, title=title, author=author, creator="Racklore",
                             invariant=1, pageCompression=0)


def _footer(text: str):
    def draw(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(_c(INK_MUTED))
        canvas.drawString(MARGIN, 7 * mm, text)
        canvas.drawRightString(doc.pagesize[0] - MARGIN, 7 * mm, f"Page {doc.page}")
        canvas.restoreState()
    return draw


def _summary_pairs(r: lh.LineHealth) -> list[tuple[str, str]]:
    o, f = r.obsolete, r.faults
    return [
        ("Discontinued / End of Life", str(o.installed)),
        ("With no spare", str(o.no_spare) if o.spares_checked else "Not checked"),
        (f"Repeat faults ({f.window_days} days)", str(len(f.rows))),
        ("Hours lost / cost", f"{lh.format_hours(f.total_hours)} h / {lh.format_money(f.total_cost)}"),
        ("PM gaps", str(len(r.pm_gaps))),
        ("Knowledge gaps", str(len(r.knowledge_gaps))),
    ]


def _missing(r: lh.LineHealth) -> str:
    return ", ".join(lh.INPUT_LABELS[m] for m in r.missing) or "None"


# ---- line health PDF ------------------------------------------------------------------------

def _cobrand(integrator: Optional[str]) -> list:
    """Brief 115: a plant referred by its system integrator gets the integrator's name on the report."""
    return [_p(f"Prepared with {integrator}, your system integrator, and Racklore", MUTED)] if integrator else []


def render_health_pdf(r: lh.LineHealth, *, plant: str, company: str, labels: Mapping[str, str],
                      integrator: Optional[str] = None, downtime_note: Optional[str] = None) -> bytes:
    size = landscape(A4)
    width = size[0] - 2 * MARGIN
    buf = io.BytesIO()
    doc = _doc(buf, size, f"Line health: {r.line}", "Racklore")
    o, f = r.obsolete, r.faults
    story: list = [
        _p(f"{company} · {plant}", MUTED),
        Paragraph(escape(f"Line health: {r.line}"), H1),
        _p(f"{r.as_of.isoformat()} · {r.machines} machines · cost of downtime {lh.format_money(r.cost_per_hour)} "
           f"an hour (source: {r.cost_source}) · Generated by Racklore", MUTED),
        *_cobrand(integrator),
        Spacer(1, 4 * mm),
        _p(r.headline.text, LEAD),
        _p(f"Headline template {r.headline.template_id} (fixed sentence, filled from the sections below).", MUTED),
        Spacer(1, 3 * mm),
        _tiles(_summary_pairs(r), width),
        Spacer(1, 1 * mm),
        _p(f"Missing inputs: {_missing(r)}. Read-only: nothing is ever written back to a PLC, robot, HMI or CMMS.",
           MUTED),
        *([_p(downtime_note, BODY)] if downtime_note else []),
    ]

    story.append(Paragraph("Discontinued and end-of-life parts installed", H2))
    if o.rows:
        data = [[_p(h, HEAD) for h in ("Machine", "Device", "Catalog no.", "Status", "Lifecycle source",
                                       "Spares on shelf", "Rows")]]
        for x in o.rows[:lh.MAX_ROWS]:
            soft, strong = STATUS_FILLS[x.lifecycle_status]
            data.append([_p(x.machine), _p(x.device_name), _p(x.catalog_number, MONO),
                         Paragraph(escape(STATUS_LABELS[x.lifecycle_status]),
                                   ParagraphStyle(f"st-{x.lifecycle_status}", parent=CELL, fontName="Helvetica-Bold",
                                                  textColor=_c(strong))),
                         _p(x.lifecycle_source or "—"),
                         _p("Not checked" if x.spares_on_shelf is None else x.spares_on_shelf),
                         _p(_rows(x.evidence, labels))])
        story.append(_table(data, [width * w for w in (0.13, 0.12, 0.12, 0.09, 0.28, 0.08, 0.18)]))
        if len(o.rows) > lh.MAX_ROWS:
            story.append(_p(f"{len(o.rows) - lh.MAX_ROWS} more in the Excel export.", MUTED))
    else:
        story.append(_p("None found in the files provided.", BODY))
    if o.unknown:
        story.append(_p(f"{o.unknown} installed parts have no lifecycle record yet (Unknown). They are not counted "
                        "as safe; request research from the machine page.", MUTED))

    story.append(Paragraph(f"Repeat faults, last {f.window_days} days ({f.since.isoformat()} to {f.until.isoformat()})",
                           H2))
    if f.rows:
        data = [[_p(h, HEAD) for h in ("Machine", "Fault", "Times", "Hours lost", "Cost", "First / last", "Rows")]]
        for x in f.rows[:lh.MAX_ROWS]:
            note = f"\n{x.without_downtime} with no downtime recorded: open to close" if x.without_downtime else ""
            data.append([_p(x.machine), _p(x.fault, MONO), _p(x.occurrences), _p(lh.format_hours(x.hours_lost) + note),
                         _p(lh.format_money(x.cost)), _p(f"{x.first_opened.isoformat()}\n{x.last_opened.isoformat()}"),
                         _p(_rows(x.evidence, labels))])
        story.append(_table(data, [width * w for w in (0.14, 0.16, 0.06, 0.12, 0.08, 0.10, 0.34)]))
        story.append(_p(f"Total: {lh.format_hours(f.total_hours)} hours lost, {lh.format_money(f.total_cost)} at "
                        f"{lh.format_money(r.cost_per_hour)} an hour.", MUTED))
    else:
        story.append(_p("No repeat faults in the work orders provided.", BODY))

    story.append(Paragraph("PM gaps: machines with failures and no PM plan", H2))
    if r.pm_gaps:
        data = [[_p(h, HEAD) for h in ("Machine", "Failures", "Hours lost", "Rows")]]
        data += [[_p(g.machine), _p(g.failures), _p(lh.format_hours(g.hours_lost)), _p(_rows(g.evidence, labels))]
                 for g in r.pm_gaps[:lh.MAX_ROWS]]
        story.append(_table(data, [width * w for w in (0.25, 0.1, 0.1, 0.55)]))
    else:
        story.append(_p("None: every machine with failures has a PM plan.", BODY))

    story.append(Paragraph("Knowledge gaps: machines with no manual or no fault codes", H2))
    if r.knowledge_gaps:
        data = [[_p(h, HEAD) for h in ("Machine", "Missing", "Rows")]]
        data += [[_p(g.machine), _p(", ".join("manual" if m == "manual" else "fault codes" for m in g.missing)),
                  _p(_rows(g.evidence, labels))] for g in r.knowledge_gaps[:lh.MAX_ROWS]]
        story.append(_table(data, [width * w for w in (0.3, 0.3, 0.4)]))
    else:
        story.append(_p("None.", BODY))

    story.append(KeepTogether([Paragraph("How this report is built", H2)] + [_p(p, BODY) for p in r.method]))
    doc.build(story, onFirstPage=_footer(f"Racklore · {company} · {r.line} · {r.as_of.isoformat()}"),
              onLaterPages=_footer(f"Racklore · {company} · {r.line} · {r.as_of.isoformat()}"))
    return buf.getvalue()


# ---- line health XLSX -----------------------------------------------------------------------

_HFONT = Font(bold=True, color=INK_MUTED, size=10)
_HFILL = PatternFill("solid", fgColor=SUNKEN)
_HBORDER = Border(bottom=Side(style="thin", color=LINE))
_WRAP = Alignment(wrap_text=True, vertical="top")


def _sheet(wb: Workbook, title: str, cols: Sequence[tuple[str, int]], data: Sequence[Sequence[object]]) -> None:
    ws = wb.create_sheet(title)
    for i, (name, w) in enumerate(cols, start=1):
        c = ws.cell(row=1, column=i, value=name)
        c.font, c.fill, c.border = _HFONT, _HFILL, _HBORDER
        ws.column_dimensions[get_column_letter(i)].width = w
    for r, row in enumerate(data, start=2):
        for i, v in enumerate(row, start=1):
            ws.cell(row=r, column=i, value=v).alignment = _WRAP
    ws.freeze_panes = "A2"
    if data:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{len(data) + 1}"


def _fixed_zip(data: bytes) -> bytes:
    """openpyxl stamps 'now' into docProps/core.xml and the zip entries: pin both."""
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as dst:
        for info in src.infolist():
            body = src.read(info.filename)
            if info.filename == "docProps/core.xml":
                body = re.sub(rb"(<dcterms:(?:created|modified)[^>]*>)[^<]*(</dcterms:)",
                              rb"\g<1>" + FIXED_STAMP.encode() + rb"\g<2>", body)
            fixed = zipfile.ZipInfo(info.filename, date_time=FIXED_ZIP_TIME)
            fixed.compress_type = zipfile.ZIP_STORED
            fixed.external_attr = 0o600 << 16
            fixed.create_system = 3
            dst.writestr(fixed, body)
    return out.getvalue()


def render_health_xlsx(r: lh.LineHealth, *, plant: str, company: str, labels: Mapping[str, str],
                       integrator: Optional[str] = None, downtime_note: Optional[str] = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 110
    o, f = r.obsolete, r.faults
    pairs: list[tuple[str, object]] = [
        ("Line health", r.line), ("Company", company), ("Plant", plant), ("Date", r.as_of.isoformat()),
        ("Headline", r.headline.text), ("Headline template", r.headline.template_id),
        ("Cost of downtime per hour", r.cost_per_hour), ("Cost source", r.cost_source), ("Machines", r.machines),
        ("Discontinued / End of Life installed", o.installed),
        ("With no spare", o.no_spare if o.spares_checked else "Not checked (no spares list)"),
        ("Unknown lifecycle (not researched)", o.unknown),
        (f"Repeat faults ({f.window_days} days)", len(f.rows)), ("Failures in window", f.failures),
        ("Hours lost to repeat faults", f.total_hours), ("Cost of repeat faults", f.total_cost),
        ("PM gaps", len(r.pm_gaps)), ("Knowledge gaps", len(r.knowledge_gaps)),
        ("Missing inputs", _missing(r)), ("Method version", r.method_version),
    ]
    if downtime_note:
        pairs.insert(5, ("Line downtime", downtime_note))
    if integrator:
        pairs.insert(3, ("System integrator", integrator))
    for i, (k, v) in enumerate(pairs, start=1):
        ws.cell(row=i, column=1, value=k).font = Font(bold=True, color=INK)
        ws.cell(row=i, column=2, value=v).alignment = _WRAP
    _sheet(wb, "Obsolete parts", [("Machine", 20), ("Device", 18), ("Catalog no.", 20), ("Status", 14),
                                  ("Lifecycle source", 44), ("Spares on shelf", 12), ("Rows", 40)],
           [(x.machine, x.device_name, x.catalog_number, STATUS_LABELS[x.lifecycle_status], x.lifecycle_source,
             x.spares_on_shelf, _rows(x.evidence, labels)) for x in o.rows])
    _sheet(wb, "Repeat faults", [("Machine", 20), ("Fault", 20), ("Times", 8), ("Hours lost", 11), ("Cost", 12),
                                 ("Grouped by", 14), ("Without downtime", 12), ("First opened", 13),
                                 ("Last opened", 13), ("Rows", 60)],
           [(x.machine, x.fault, x.occurrences, x.hours_lost, x.cost, x.by.replace("_", " "), x.without_downtime,
             x.first_opened.isoformat(), x.last_opened.isoformat(), _rows(x.evidence, labels)) for x in f.rows])
    _sheet(wb, "PM gaps", [("Machine", 24), ("Failures", 10), ("Hours lost", 11), ("Rows", 70)],
           [(g.machine, g.failures, g.hours_lost, _rows(g.evidence, labels)) for g in r.pm_gaps])
    _sheet(wb, "Knowledge gaps", [("Machine", 24), ("Missing", 24), ("Rows", 40)],
           [(g.machine, ", ".join(g.missing).replace("_", " "), _rows(g.evidence, labels)) for g in r.knowledge_gaps])
    _sheet(wb, "Method", [("How this report is built", 140)], [(p,) for p in r.method])
    wb.properties.creator = "Racklore"
    buf = io.BytesIO()
    wb.save(buf)
    return _fixed_zip(buf.getvalue())


# ---- pilot report PDF (one page) -----------------------------------------------------------

def _fmt(v: Optional[float], unit: str = "") -> str:
    if v is None:
        return "Not captured"
    return f"{lh.format_hours(v) if isinstance(v, float) else v}{unit}"


def _fmt2(v: Optional[float]) -> str:
    return "Not captured" if v is None else f"{v:.2f}"


def _change(v: Optional[float]) -> str:
    if v is None:
        return "—"
    s = lh.format_hours(abs(v)) if isinstance(v, float) else str(abs(v))
    return "no change" if v == 0 else (f"down {s}" if v < 0 else f"up {s}")


def render_pilot_pdf(rep: PilotReport) -> bytes:
    size = portrait(A4)
    width = size[0] - 2 * MARGIN
    buf = io.BytesIO()
    doc = _doc(buf, size, f"Pilot report: {rep.line}", "Racklore")
    story: list = [
        _p(f"{rep.company} · {rep.plant}", MUTED),
        Paragraph(escape(f"Pilot report: {rep.line}"), H1),
        _p(f"Started {rep.start_date.isoformat()} · report {rep.report_date.isoformat()} · cost of downtime "
           f"{lh.format_money(rep.cost_per_hour)} an hour ({rep.cost_source})", MUTED),
        Spacer(1, 3 * mm),
        _p(rep.headline, LEAD),
        Paragraph("Goals agreed up front", H2),
    ]
    story += [_p(f"• {g}", BODY) for g in rep.goals] or [_p("No goals recorded.", MUTED)]
    im = rep.impact
    if im is not None:
        b, pw = im.baseline, im.pilot
        story.append(Paragraph(f"Baseline vs pilot ({b.start.isoformat()} to {b.end.isoformat()} against "
                               f"{pw.start.isoformat()} to {pw.end.isoformat()})", H2))
    elif rep.baseline_window and rep.now_window:
        story.append(Paragraph("Baseline vs now (work orders)", H2))
        story.append(_p(f"Baseline {rep.baseline_window[0]} to {rep.baseline_window[1]} (before the start) · "
                        f"now {rep.now_window[0]} to {rep.now_window[1]} (since the start)", MUTED))
    else:
        story.append(Paragraph(f"Baseline vs now (each over {rep.window_days} days of work orders)", H2))
    data = [[_p(h, HEAD) for h in ("Measure", "Baseline", "Now" if im is None else "Pilot", "Change")]]
    for k in rep.kpis:
        f = _fmt2 if k.key == "mttr_hours" else _fmt     # MTTR as the tracker and a hand check give it
        data.append([_p(k.label), _p(f(k.baseline)), _p(f(k.now)), _p(_change(k.change))])
    story.append(_table(data, [width * w for w in (0.4, 0.2, 0.2, 0.2)]))
    if im is not None:
        story.append(_p(im.message, LEAD))
        if rep.downtime_cost_change is not None:
            verb = "recovered" if rep.downtime_cost_change <= 0 else "lost"
            basis = ("the plant's own cost per hour" if im.cost.basis == "plant"
                     else "a public benchmark, not this plant's figure")
            story.append(_p(f"Value {verb}: {lh.format_money(abs(rep.downtime_cost_change))} a month "
                            f"({lh.format_money(im.cost.cost_per_hour)} an hour, {basis}).", MUTED))
        story.append(Paragraph("How we got this number", H2))
        story += [_p(f"{f.label}: {f.formula}", MUTED) for f in im.figures]
        story += [_p(f"{'OK' if c.ok else 'Check'}: {c.message}", MUTED) for c in im.checks]
        story.append(_p(f"Method {im.method_version}: {im.method_source}", MUTED))
    elif rep.downtime_cost_change is not None:
        verb = "saved" if rep.downtime_cost_change < 0 else "added"
        story.append(_p(f"Downtime cost {verb}: {lh.format_money(abs(rep.downtime_cost_change))} "
                        f"(change in downtime hours x {lh.format_money(rep.cost_per_hour)} an hour).", MUTED))
    if rep.live_check:
        story.append(Paragraph("Our live numbers beside the plant's", H2))
        story += [_p(line, BODY) for line in rep.live_check]
    story.append(Paragraph("Results confirmed by the plant", H2))
    if rep.results:
        data = [[_p(h, HEAD) for h in ("Result", "Value", "Confirmed", "Evidence rows")]]
        for x in rep.results:
            val = f"{lh.format_hours(float(x.value))} {x.unit}"
            data.append([_p(f"{x.label}: {x.summary}"), _p(val),
                         _p(x.confirmed_on.isoformat() if x.confirmed_on else ""), _p(len(x.evidence))])
        story.append(_table(data, [width * w for w in (0.55, 0.15, 0.15, 0.15)]))
    else:
        story.append(_p("No results confirmed yet.", MUTED))
    story.append(Spacer(1, 4 * mm))
    story.append(_p("Every number above comes from the plant's own files and fixed rules. A result counts only "
                    "after a person at the plant confirmed it. Racklore never writes to a PLC, robot, HMI or CMMS.",
                    MUTED))
    doc.build(story, onFirstPage=_footer(f"Racklore · {rep.company} · {rep.line} · {rep.report_date.isoformat()}"))
    return buf.getvalue()


__all__ = ["render_health_pdf", "render_health_xlsx", "render_pilot_pdf"]
