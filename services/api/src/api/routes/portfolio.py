"""Every plant at a glance (brief 301). Read-only toward plant systems; no model decides anything.

GET /portfolio?weeks=4|13&plant=<id>       every plant and line: OEE, top loss, open critical work, data freshness, trend
GET /portfolio/export.csv                  the same view as CSV (same query)
GET /portfolio/export.pdf                  the same view as a one-page PDF (same query)

Lines and plants are compared, never people. A line on another KPI library definition, with data that is not yet trusted
or stale, is marked with the reason and left out of the ranking and the plant figures (``store.portfolio.compare``).
Who sees what is the roll-up's rule (219): admins and the operations role see every plant, a plant manager the plants of
their teams, nobody else anything (403); a plant of another company looks like one that does not exist (404).
"""
from __future__ import annotations

import hashlib
import io
from datetime import datetime, timezone
from typing import Any, Optional, Protocol
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel

from .. import rollup_rules as R
from ..deps import require
from . import rollup as rollup_routes

router = APIRouter(tags=["portfolio"])

FOOTER = "Lines and plants are compared, never people. Figures from Racklore for discussion."
SAMPLE_NOTE = "Includes sample data: not from a real plant."


class PortfolioMark(BaseModel):
    kind: str                                          # definition | stale | untrusted | no_data | partial | no_comparable
    reason: str


class PortfolioLoss(BaseModel):
    label: str
    minutes: float


class PortfolioLine(BaseModel):
    plant_id: str
    plant_name: str
    line_id: str
    line_name: str
    sample: bool
    comparable: bool
    rank: Optional[int]
    marks: list[PortfolioMark]
    oee: Optional[float]
    trend: list[Optional[float]]                       # the last 4 or 13 weeks, oldest first
    change_points: Optional[float]                     # first to last week of the window, in OEE points
    top_loss: Optional[PortfolioLoss]
    critical_open: int
    freshness: str                                     # fresh | stale | none
    last_data_at: Optional[datetime]
    definition_id: str


class PortfolioPlant(BaseModel):
    plant_id: str
    plant_name: str
    lines: int
    ranked_lines: int
    rank: Optional[int]
    marks: list[PortfolioMark]
    oee: Optional[float]
    trend: list[Optional[float]]
    change_points: Optional[float]
    top_loss: Optional[PortfolioLoss]
    critical_open: int
    freshness: str
    last_data_at: Optional[datetime]


class PortfolioOut(BaseModel):
    weeks: int
    week: Optional[str]                                # label of the newest week shown
    definition_id: str                                 # the KPI library definition every ranked line is on
    scope: str                                         # company | plants
    plant_id: Optional[str]
    sample: bool
    plants: list[PortfolioPlant]
    lines: list[PortfolioLine]
    truncated: bool


class Source(Protocol):
    def access(self, principal: Any) -> dict[str, Any]: ...
    def lines(self, principal: Any, plant_ids: list[str], now: datetime, weeks: int) -> tuple[list[Any], bool, Optional[str]]: ...


def definition_id() -> str:
    """The id of the KPI library definition in force: a short hash of the OEE formulas, so it changes when they do."""
    from rules import kpi_library

    text = "|".join(f"{d.key}={d.formula_text}" for d in kpi_library.DEFS if d.key in ("oee", "availability", "performance", "quality_rate"))
    return "kpi-library-" + hashlib.sha1(text.encode()).hexdigest()[:8]


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---- the real source ---------------------------------------------------------------------------------------------------

class SqlSource:
    def access(self, principal: Any) -> dict[str, Any]:
        return rollup_routes.SqlSource().access(principal)

    def lines(self, principal: Any, plant_ids: list[str], now: datetime, weeks: int) -> tuple[list[Any], bool, Optional[str]]:
        from rules import kpi
        from rules import weekly_review as wr
        from store import kpis, loss_tree as lt
        from store import portfolio as st
        from store import rollup as rollup_store
        from store import weekly_review as sw

        from ..db import tenant_db

        with tenant_db(principal) as s:
            names = dict(rollup_store.plants(s))
            lines = [x for x in sw.lines_with_tz(s) if str(x.plant_id) in set(plant_ids)]
            truncated = len(lines) > st.MAX_LINES
            lines = lines[:st.MAX_LINES]
            ids = [x.id for x in lines]
            critical, last, defs = st.critical_open(s, ids), st.last_data(s, ids), st.definitions(s, ids)
            trees: dict[UUID, dict[str, Any]] = {}
            out: list[Any] = []
            label: Optional[str] = None
            for line in lines:
                if line.plant_id not in trees:
                    trees[line.plant_id] = {"nodes": lt.read_tree(s, line.plant_id)["nodes"],
                                            "entries": lt.read_fault_map(s, line.plant_id)}
                facts = rollup_routes.line_facts(s, principal, line, names[str(line.plant_id)], now, trees[line.plant_id])
                label = max(label, facts.week) if label else facts.week
                series, parts = _weeks(s, line, wr, kpis, kpi, now, st.WEEK_WINDOWS[-1])
                losses = {k: v for k, v in facts.losses.items() if v > 0 and k not in R.NOT_A_LOSS}
                top = None
                if losses:
                    key, minutes = sorted(losses.items(), key=lambda kv: (-kv[1], kv[0]))[0]
                    top = (R.LOSS_LABEL.get(key, key), round(float(minutes), 1))
                lid = str(line.id)
                out.append(st.LineIn(
                    line_id=lid, line_name=line.name, plant_id=str(line.plant_id), plant_name=facts.plant_name,
                    sample=bool(line.sample), has_data=facts.has_data, trust_reasons=tuple(facts.trust_reasons),
                    oee=facts.oee, weeks=tuple(series), week_parts=tuple(parts), top_loss=top,
                    critical_open=critical.get(lid, 0), last_data_at=last.get(lid), definition_id=defs.get(lid)))
            return out, truncated, label


def _weeks(s: Any, line: Any, wr: Any, kpis: Any, kpi: Any, now: datetime, count: int) -> tuple[list[Optional[float]], list[dict[str, float]]]:
    """OEE and its inputs for each of the last ``count`` finished weeks of a line, oldest first."""
    week = wr.snapshot_week(now, line.tz)
    first = wr.shifted(week, -(count - 1))
    periods = wr.periods_from(kpis.runs_for_line(s, line.id, first.start, week.end))
    stops = wr.stops_from(kpis.events_for_line(s, line.id, first.start, week.end))
    values: list[Optional[float]] = []
    parts: list[dict[str, float]] = []
    for i in range(count - 1, -1, -1):
        w = wr.shifted(week, -i)
        mine = [p for p in periods if w.start <= p.start < w.end]
        o = kpi.oee(mine, stops) if mine else None
        values.append(o.oee if o else None)
        n = o.inputs if o else None
        parts.append({} if n is None else {"planned_production_minutes": n.planned_production_minutes,
                                           "run_minutes": n.run_minutes, "ideal_minutes": n.ideal_output_minutes,
                                           "good_count": n.good_count, "total_count": n.total_count})
    return values, parts


def _source() -> Source:
    return SqlSource()


# ---- the view ----------------------------------------------------------------------------------------------------------

def _marks(marks: Any) -> list[PortfolioMark]:
    return [PortfolioMark(kind=m.kind, reason=m.reason) for m in marks]


def _loss(v: Optional[tuple[str, float]]) -> Optional[PortfolioLoss]:
    return None if v is None else PortfolioLoss(label=v[0], minutes=v[1])


def build(src: Source, principal: Any, *, weeks: int, plant: Optional[str], now: datetime) -> PortfolioOut:
    from store import portfolio as st

    who = src.access(principal)
    names = dict(who["plants"])
    visible = R.visible_plants(list(names), is_admin=who["is_admin"], is_operations=who["is_operations"],
                               role=who["role"], team_plants=who["team_plants"])
    if not visible:
        raise HTTPException(403, "The portfolio is for operations, admins and plant managers. Ask a plant admin for the "
                                 "operations role or to add you to a plant team.")
    if plant is not None and plant not in visible:
        if plant not in names:
            raise HTTPException(404, "Plant not found")
        raise HTTPException(403, "You can only see the plants of your own teams.")
    scope_ids = [plant] if plant else visible
    got, truncated, label = src.lines(principal, scope_ids, now, weeks)
    current = definition_id()
    plants, lines = st.compare(got, current_definition=current, now=now, weeks=weeks)
    seen = {p.plant_id for p in plants}
    plant_rows = [PortfolioPlant(
        plant_id=p.plant_id, plant_name=p.plant_name, lines=len(p.lines), ranked_lines=p.ranked_lines, rank=p.rank,
        marks=_marks(p.marks), oee=p.oee, trend=list(p.weeks), change_points=st.change_points(p.weeks, weeks),
        top_loss=_loss(p.top_loss), critical_open=p.critical_open, freshness=st.freshness(p.last_data_at, now),
        last_data_at=p.last_data_at) for p in plants]
    for pid in scope_ids:                              # a plant with no lines is still a plant of the company
        if pid not in seen:
            plant_rows.append(PortfolioPlant(
                plant_id=pid, plant_name=names[pid], lines=0, ranked_lines=0, rank=None,
                marks=[PortfolioMark(kind="no_comparable", reason="No lines yet")], oee=None, trend=[None] * weeks,
                change_points=None, top_loss=None, critical_open=0, freshness="none", last_data_at=None))
    plant_rows.sort(key=lambda p: p.plant_name)
    line_rows = [PortfolioLine(
        plant_id=x.base.plant_id, plant_name=x.base.plant_name, line_id=x.base.line_id, line_name=x.base.line_name,
        sample=x.base.sample, comparable=x.comparable, rank=x.rank, marks=_marks(x.marks), oee=x.base.oee,
        trend=list(x.base.weeks[-weeks:]), change_points=st.change_points(x.base.weeks, weeks),
        top_loss=_loss(x.base.top_loss), critical_open=x.base.critical_open, freshness=x.freshness,
        last_data_at=x.base.last_data_at, definition_id=x.base.definition_id or current) for x in lines]
    return PortfolioOut(weeks=weeks, week=label, definition_id=current, scope="company" if R.company_allowed(
                            is_admin=who["is_admin"], is_operations=who["is_operations"]) else "plants", plant_id=plant, sample=any(x.sample for x in line_rows),
                        plants=plant_rows, lines=line_rows, truncated=truncated)


def _query(weeks: int = Query(13), plant: Optional[str] = Query(None, max_length=64)) -> tuple[int, Optional[str]]:
    from store import portfolio as st

    if weeks not in st.WEEK_WINDOWS:
        raise HTTPException(422, "weeks must be 4 or 13")
    return weeks, plant


def _view(principal: Any, weeks: int, plant: Optional[str]) -> PortfolioOut:
    return build(_source(), principal, weeks=weeks, plant=plant, now=_now())


@router.get("/portfolio", response_model=PortfolioOut)
def portfolio(q: tuple[int, Optional[str]] = Depends(_query), principal=Depends(require("plant:read"))) -> PortfolioOut:
    return _view(principal, *q)


# ---- exports -----------------------------------------------------------------------------------------------------------

def _pct(v: Optional[float]) -> str:
    return "" if v is None else f"{v * 100:.1f}"


def to_csv(view: PortfolioOut) -> str:
    """One row per line. Each line says whether it is ranked and why not; sample data is labelled."""
    from store.portfolio import csv_cell

    head = ["Plant", "Line", "Rank", "Compared", "Why not compared", "OEE %", f"Change over {view.weeks} weeks (points)",
            "Top loss", "Top loss minutes", "Open critical", "Data", "Last data (UTC)", "KPI definition", "Sample data"]
    out = [",".join(csv_cell(h) for h in head)]
    for x in view.lines:
        out.append(",".join(csv_cell(v) for v in (
            x.plant_name, x.line_name, x.rank, "yes" if x.comparable else "no", "; ".join(m.reason for m in x.marks),
            _pct(x.oee), x.change_points, x.top_loss.label if x.top_loss else "", x.top_loss.minutes if x.top_loss else "",
            x.critical_open, x.freshness, x.last_data_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M") if x.last_data_at else "",
            x.definition_id, "yes" if x.sample else "no")))
    return "\r\n".join(out) + "\r\n"


def to_pdf(view: PortfolioOut) -> bytes:
    """One Letter page: the plants, then as many lines as fit; the page shrinks to fit and never spills onto a second."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepInFrame, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    ink, muted = colors.HexColor("#121820"), colors.HexColor("#556171")
    h1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=15, leading=18, textColor=ink)
    h2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=10, leading=13, textColor=ink, spaceBefore=8, spaceAfter=3)
    small = ParagraphStyle("small", fontName="Helvetica", fontSize=7.5, leading=9.5, textColor=muted)
    cell = ParagraphStyle("cell", fontName="Helvetica", fontSize=7.5, leading=9, textColor=ink)

    def p(text: str, style: ParagraphStyle = cell) -> Paragraph:
        return Paragraph(escape(text), style)

    def grid(head: list[str], body: list[list[str]], widths: list[float]) -> Table:
        t = Table([[p(h, ParagraphStyle("hd", parent=cell, fontName="Helvetica-Bold")) for h in head]]
                  + [[p(c) for c in r] for r in body], colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.HexColor("#DDE1E7")),
                               ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                               ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]))
        return t

    def loss(x: Any) -> str:
        return "" if x.top_loss is None else f"{x.top_loss.label} ({x.top_loss.minutes:.0f} min)"

    def change(x: Any) -> str:
        return "" if x.change_points is None else f"{x.change_points:+.1f}"

    def freshness(x: Any) -> str:
        return {"fresh": "Fresh", "stale": "Stale", "none": "No data"}[x.freshness]

    margin = 14 * mm
    width, height = LETTER[0] - 2 * margin, LETTER[1] - 2 * margin
    story: list[Any] = [
        p("Every plant at a glance", h1),
        p(f"Last {view.weeks} weeks, newest week {view.week or 'n/a'}. KPI definition {view.definition_id}. "
          "Only lines on that definition, with trusted and fresh data, are ranked; the others are marked.", small),
    ]
    if view.sample:
        story.append(p(SAMPLE_NOTE, small))
    story += [p("Plants", h2), grid(
        ["Rank", "Plant", "OEE %", f"{view.weeks}-week change", "Top loss", "Open critical", "Data", "Lines ranked"],
        [[str(x.rank or "-"), x.plant_name, _pct(x.oee) or "-", change(x) or "-", loss(x) or "-", str(x.critical_open),
          freshness(x), f"{x.ranked_lines} of {x.lines}"] for x in view.plants],
        [width * f for f in (0.07, 0.2, 0.08, 0.13, 0.26, 0.09, 0.08, 0.09)])]
    shown = view.lines[:45]
    story += [p("Lines", h2), grid(
        ["Rank", "Plant", "Line", "OEE %", "Change", "Top loss", "Crit.", "Data", "Marked because"],
        [[str(x.rank or "-"), x.plant_name, x.line_name, _pct(x.oee) or "-", change(x) or "-", loss(x) or "-",
          str(x.critical_open), freshness(x), "; ".join(m.reason for m in x.marks)] for x in shown],
        [width * f for f in (0.05, 0.12, 0.14, 0.06, 0.07, 0.16, 0.05, 0.07, 0.28)])]
    if len(view.lines) > len(shown):
        story += [Spacer(1, 3), p(f"and {len(view.lines) - len(shown)} more lines in the CSV export", small)]

    def footer(canvas: Any, _doc: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(muted)
        canvas.drawString(margin, 8 * mm, FOOTER)
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=LETTER, leftMargin=margin, rightMargin=margin, topMargin=margin,
                            bottomMargin=margin, title="Every plant at a glance", author="Racklore", invariant=1)
    doc.build([KeepInFrame(width, height - 14, story, mode="shrink")], onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


@router.get("/portfolio/export.csv")
def export_csv(q: tuple[int, Optional[str]] = Depends(_query), principal=Depends(require("plant:read"))) -> Response:
    return Response(to_csv(_view(principal, *q)), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="portfolio-{q[0]}-weeks.csv"'})


@router.get("/portfolio/export.pdf")
def export_pdf(q: tuple[int, Optional[str]] = Depends(_query), principal=Depends(require("plant:read"))) -> Response:
    return Response(to_pdf(_view(principal, *q)), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="portfolio-{q[0]}-weeks.pdf"'})


__all__ = ["build", "definition_id", "router", "to_csv", "to_pdf"]
