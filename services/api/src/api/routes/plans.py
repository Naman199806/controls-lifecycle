"""Plans, pilot success criteria, quotes and integrator referrals (brief 115). No payment processing.

GET    /pricing?lines=n                          price book, what every price says, plan prices for n lines, criteria list
GET    /plants/{id}/plan                         the plant's current plan, plans, quotes, integrator and referral link
POST   /plants/{id}/pilot                        start a free 30-day pilot on one line with 2-3 agreed success criteria
GET    /plans/{id}                               a plan with its criteria (suggested + confirmed) and the results headline
POST   /plans/{id}/status                        proposed -> active -> ended | cancelled
PUT    /plans/{id}/criteria                      re-pick the criteria (only before any is confirmed)
POST   /plans/{id}/criteria/{key}/evidence       evidence (brief 107's tracker or a person); a value becomes "observed"
POST   /plans/{id}/criteria/{key}/confirm        a person confirms met / not met
DELETE /plans/{id}/criteria/{key}/confirm        undo a confirmation
GET    /plans/{id}/results.pdf?cobrand=          one-page pilot results for the budget holder (co-branded for the integrator)
POST   /plans/{id}/quotes                        a one-year quote from the pilot (start in the next budget year)
GET    /quotes/{id}                              the quote
GET    /quotes/{id}/pdf                          the quote PDF (sha256 kept as pdf_ref; same bytes every time)
GET    /quotes/{id}/order-form.pdf               the order form to sign (no card or bank fields, by design)
POST   /quotes/{id}/sign                         a person records who signed the order form and when
POST   /quotes/{id}/status                       declined | withdrawn
PUT    /plants/{id}/referral                     the plant's system integrator (name, referral code)
DELETE /plants/{id}/referral

Every price, date and "meets the target" comes from rules.pricing; a person confirms every criterion. Nothing here
takes a payment or writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

import hashlib
import io
from datetime import date, datetime, timezone
from typing import Any, Callable, Literal, Optional
from uuid import UUID
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from rules.pricing import (
    CALCULATOR_VERSION, CRITERIA, CRITERIA_BY_KEY, PRICE_BOOK, PRICING_SOURCE, PricingInputError, budget_year_start,
    build_quote, check_criteria, messaging, money, pilot_dates, pilot_summary, plan_price, recommend_plan, suggest_met,
)

from ..db import tenant_db
from ..reports.results_view import ResultsView, load_view
from ..deps import require

router = APIRouter(tags=["plans"])

LANDING_URL = "https://racklore.ai"
INTEGRATOR_PAGE = f"{LANDING_URL}/integrators.html"
SECURITY_PAGE = f"{LANDING_URL}/security.html"
KEY_PATTERN = r"^[a-z_]{3,40}$"
PAGE = 200
MAX_LIST = 50
PDF = "application/pdf"
READ_ONLY = "Read-only: Racklore reads your files and systems and never writes to a PLC, MES or CMMS."

PlanKind = Literal["pilot", "line", "plant"]
PaidKind = Literal["line", "plant"]
PlanStatus = Literal["proposed", "active", "ended", "cancelled"]
QuoteStatus = Literal["issued", "signed", "declined", "withdrawn"]


def _need(principal: Any, *scopes: str) -> None:
    for scope in scopes:
        if not principal.has_scope(scope):
            raise HTTPException(403, f"Missing scope: {scope}")


def _repo():
    from store import plans  # not re-exported by store/__init__ yet (see PR notes)

    return plans


def get_plans_today() -> date:
    """Overridable in tests: the issue date for quotes and the default pilot start."""
    return datetime.now(timezone.utc).date()


def _rules(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except PricingInputError as e:
        raise HTTPException(422, e.message) from None


# ---- schemas --------------------------------------------------------------------------------------

class PriceBookOut(BaseModel):
    first_line: int
    extra_line: int
    plant_cap: int
    pilot_days: int
    pilot_results_day: int
    quote_valid_days: int
    currency: str
    status_note: str


class PlanLineItemOut(BaseModel):
    label: str
    quantity: int
    unit_price: int
    amount: int


class PlanPriceOut(BaseModel):
    kind: PlanKind
    lines: int
    items: list[PlanLineItemOut]
    list_amount: int
    amount: int
    cap_applied: bool
    currency: str


class CriterionInfoOut(BaseModel):
    key: str
    label: str
    unit: str
    direction: str
    default_target: float
    max_target: float
    evidence_hint: str


class PricingOut(BaseModel):
    messaging: list[str]
    book: PriceBookOut
    lines: int
    plans: list[PlanPriceOut]
    recommended: PaidKind
    criteria: list[CriterionInfoOut]
    calculator_version: str = CALCULATOR_VERSION
    source: str = PRICING_SOURCE


class PlanOut(BaseModel):
    id: UUID
    plant_id: UUID
    line_id: Optional[UUID]
    kind: PlanKind
    lines: int
    start_date: date
    end_date: date
    status: PlanStatus
    amount: int
    currency: str
    calculator_version: str
    fiscal_year_start_month: int
    created_at: datetime


class PlanEvidenceOut(BaseModel):
    text: str
    value: Optional[float] = None
    ref: Optional[str] = None
    added_at: Optional[str] = None


class PlanCriterionOut(BaseModel):
    key: str
    label: str
    unit: str
    direction: str
    target: float
    observed: Optional[float]
    suggested_met: Optional[bool] = Field(description="Fixed comparison of observed with target; a person confirms")
    met: Optional[bool] = Field(description="What a person confirmed; null until then")
    confirmed_by: Optional[UUID]
    confirmed_at: Optional[datetime]
    evidence: list[PlanEvidenceOut]
    evidence_hint: str


class PlanSummaryOut(BaseModel):
    total: int
    confirmed: int
    met: int
    all_confirmed: bool
    all_met: bool
    headline: str


class PlanReferralOut(BaseModel):
    integrator: str
    code: Optional[str]
    status: Literal["referred", "pilot", "customer", "closed"]
    created_at: datetime


class PlanDetailOut(BaseModel):
    plan: PlanOut
    plant_name: str
    line_name: Optional[str]
    criteria: list[PlanCriterionOut]
    summary: PlanSummaryOut
    results_due: Optional[date]
    referral: Optional[PlanReferralOut]


class PlanQuoteOut(BaseModel):
    id: UUID
    plant_id: UUID
    plan_id: Optional[UUID]
    number: str
    kind: PaidKind
    lines: int
    amount: int
    currency: str
    issued_on: date
    start_date: date
    end_date: date
    valid_until: date
    items: list[PlanLineItemOut]
    notes: list[str]
    price_note: str
    pdf_ref: Optional[str]
    status: QuoteStatus
    signed_by_name: Optional[str]
    signed_on: Optional[date]
    calculator_version: str


class PlantPlanOut(BaseModel):
    plant_id: UUID
    plant_name: str
    lines: int
    current: Optional[PlanOut]
    plans: list[PlanOut]
    quotes: list[PlanQuoteOut]
    referral: Optional[PlanReferralOut]
    integrator_link: str = Field(default=INTEGRATOR_PAGE, description="Invite your system integrator to the program")
    referral_link: Optional[str] = Field(default=None, description="The integrator's referral link (with their code)")
    security_link: str = SECURITY_PAGE
    messaging: list[str]
    book: PriceBookOut
    recommended: PaidKind
    prices: list[PlanPriceOut]


class PlanCriterionIn(BaseModel):
    key: str = Field(pattern=KEY_PATTERN)
    target: Optional[float] = Field(default=None, description="Default target for the criterion when empty")


class PilotStartIn(BaseModel):
    line_id: UUID
    start_date: Optional[date] = Field(default=None, description="Day 1 of the pilot; today when empty")
    fiscal_year_start_month: int = Field(default=1, ge=1, le=12, description="First month of the plant's budget year")
    criteria: list[PlanCriterionIn] = Field(max_length=10)


class PlanCriteriaIn(BaseModel):
    criteria: list[PlanCriterionIn] = Field(max_length=10)


class PlanEvidenceIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    value: Optional[float] = None
    ref: Optional[str] = Field(default=None, max_length=200, description="e.g. pilot_result:<id> from the tracker")


class PlanConfirmIn(BaseModel):
    met: bool


class PlanStatusIn(BaseModel):
    status: PlanStatus


class PlanQuoteIn(BaseModel):
    kind: Optional[PlanKind] = Field(default=None, description="line or plant; the cheaper one when empty")
    lines: Optional[int] = Field(default=None, ge=1, le=200, description="The plant's line count when empty")
    start_date: Optional[date] = Field(default=None, description="The next budget year's first day when empty")
    fiscal_year_start_month: Optional[int] = Field(default=None, ge=1, le=12)


class PlanQuoteSignIn(BaseModel):
    signed_by_name: str = Field(min_length=1, max_length=120)
    signed_on: date


class PlanQuoteStatusIn(BaseModel):
    status: Literal["declined", "withdrawn"]


class PlanReferralIn(BaseModel):
    integrator: str = Field(min_length=1, max_length=120)
    code: Optional[str] = Field(default=None, max_length=40)


# ---- mapping --------------------------------------------------------------------------------------

def _book() -> PriceBookOut:
    b = PRICE_BOOK
    return PriceBookOut(first_line=b.first_line, extra_line=b.extra_line, plant_cap=b.plant_cap, pilot_days=b.pilot_days,
                        pilot_results_day=b.pilot_results_day, quote_valid_days=b.quote_valid_days, currency=b.currency,
                        status_note=b.status_note)


def _prices(lines: int) -> list[PlanPriceOut]:
    out = [PlanPriceOut.model_validate(plan_price("pilot", 1).model_dump())]
    out += [PlanPriceOut.model_validate(plan_price(k, lines).model_dump()) for k in ("line", "plant")]
    return out


def _plan_out(p: Any) -> PlanOut:
    return PlanOut(id=p.id, plant_id=p.plant_id, line_id=p.line_id, kind=p.kind, lines=p.lines, start_date=p.start_date,
                   end_date=p.end_date, status=p.status, amount=p.amount, currency=p.currency,
                   calculator_version=p.calculator_version, fiscal_year_start_month=p.fiscal_year_start_month,
                   created_at=p.created_at)


def _crit_out(c: Any) -> PlanCriterionOut:
    info = CRITERIA_BY_KEY.get(c.criterion)
    label = info.label(c.target) if info else c.criterion
    return PlanCriterionOut(
        key=c.criterion, label=label, unit=info.unit if info else "", direction=info.direction if info else "at_least",
        target=c.target, observed=c.observed,
        suggested_met=suggest_met(c.criterion, c.target, c.observed) if info else None, met=c.met,
        confirmed_by=c.confirmed_by, confirmed_at=c.confirmed_at,
        evidence=[PlanEvidenceOut(text=e.get("text", ""), value=e.get("value"), ref=e.get("ref"),
                                  added_at=e.get("added_at")) for e in c.evidence],
        evidence_hint=info.evidence_hint if info else "")


def _summary(crits: list[Any]) -> PlanSummaryOut:
    s = pilot_summary([{"criterion": c.criterion, "target": c.target, "observed": c.observed, "met": c.met,
                        "confirmed": c.confirmed_at is not None} for c in crits])
    return PlanSummaryOut(**s.model_dump())


def _ref_out(r: Any) -> Optional[PlanReferralOut]:
    return None if r is None else PlanReferralOut(integrator=r.integrator, code=r.code, status=r.status,
                                                  created_at=r.created_at)


def _quote_out(q: Any) -> PlanQuoteOut:
    b = q.body
    return PlanQuoteOut(
        id=q.id, plant_id=q.plant_id, plan_id=q.plan_id, number=q.number, kind=q.kind, lines=q.lines, amount=q.amount,
        currency=q.currency, issued_on=q.issued_on, start_date=q.start_date, end_date=q.end_date,
        valid_until=q.valid_until, items=[PlanLineItemOut(**i) for i in b.get("items", [])], notes=b.get("notes", []),
        price_note=b.get("price_note", ""), pdf_ref=q.pdf_ref, status=q.status, signed_by_name=q.signed_by_name,
        signed_on=q.signed_on, calculator_version=q.calculator_version)


def _drain(fetch: Callable[[Optional[str]], Any]) -> list:
    out, cursor = [], None
    for _ in range(1000):
        page = fetch(cursor)
        out.extend(page.items)
        cursor = page.next_cursor
        if cursor is None:
            break
    return out


def _plant_lines(s: Any, plant_id: UUID) -> int:
    import store

    store.plants.get(s, plant_id)                          # 404 for another tenant's plant
    return len(_drain(lambda c: store.lines.list(s, plant_id=plant_id, cursor=c, limit=PAGE)))


def _detail(s: Any, plan: Any) -> PlanDetailOut:
    import store

    plant = store.plants.get(s, plan.plant_id)
    line = store.lines.get(s, plan.line_id) if plan.line_id else None
    crits = _repo().criteria(s, plan.id)
    return PlanDetailOut(plan=_plan_out(plan), plant_name=plant.name, line_name=line.name if line else None,
                         criteria=[_crit_out(c) for c in crits], summary=_summary(crits),
                         results_due=pilot_dates(plan.start_date).results_due if plan.kind == "pilot" else None,
                         referral=_ref_out(_repo().get_referral(s, plan.plant_id)))


def _referral_link(ref: Any) -> Optional[str]:
    """The integrator's link for other plants: the landing page's waitlist with the referral code filled in."""
    return f"{LANDING_URL}/?ref={ref.code}#waitlist" if ref is not None and ref.code else None


def _picked(items: list[PlanCriterionIn]) -> list[tuple[str, float]]:
    return [(c.key, c.target) for c in _rules(lambda: check_criteria([(i.key, i.target) for i in items]))]


# ---- PDFs (reportlab, invariant: the same inputs give the same bytes) --------------------------------

def _styles():
    from reportlab.lib.styles import ParagraphStyle

    return {"h": ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=15, leading=19),
            "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=10.5, leading=14, spaceBefore=6),
            "b": ParagraphStyle("b", fontName="Helvetica", fontSize=9, leading=12),
            "s": ParagraphStyle("s", fontName="Helvetica", fontSize=7.5, leading=9.5),
            "big": ParagraphStyle("big", fontName="Helvetica-Bold", fontSize=12, leading=16)}


def _doc(title: str, story: list[Any]) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepInFrame, SimpleDocTemplate

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=title, author="Racklore", creator="Racklore",
                            producer="Racklore", subject=title, invariant=1)
    width, height = A4[0] - 32 * mm, A4[1] - 28 * mm
    doc.build([KeepInFrame(width, height, story, mode="shrink")])
    return buf.getvalue()


def _table(rows: list[list[Any]], widths: list[float], *, header: bool = True):
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle

    t = Table(rows, colWidths=widths, repeatRows=1 if header else 0)
    style = [("FONT", (0, 0), (-1, -1), "Helvetica", 8.5), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#d6d3d1"))]
    if header:
        style += [("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5), ("LINEBELOW", (0, 0), (-1, 0), 0.75, colors.grey)]
    t.setStyle(TableStyle(style))
    return t


def _num(v: Optional[float]) -> str:
    return "-" if v is None else f"{v:g}"


def _results_chart(view: Any, width: float, height: float):
    """Downtime minutes per day, baseline then pilot side by side, the pilot start marked. Plain reportlab shapes."""
    from reportlab.graphics.shapes import Drawing, Line, Rect, String
    from reportlab.lib import colors

    days = list(view.days)
    dr = Drawing(width, height)
    if not days:
        return dr
    top = max([d.minutes for d in days] + [1.0])
    left, bottom, gap = 26.0, 14.0, 10.0
    plot_w, plot_h = width - left - 4, height - bottom - 12
    bw = (plot_w - gap) / len(days)
    dr.add(String(0, height - 8, f"{top:g} min", fontName="Helvetica", fontSize=6.5, fillColor=colors.grey))
    dr.add(Line(left, bottom, width - 4, bottom, strokeColor=colors.grey, strokeWidth=0.5))
    x = left
    for i, d in enumerate(days):
        if i and d.window != days[i - 1].window:
            x += gap
            dr.add(Line(x - gap / 2, bottom, x - gap / 2, height - 10, strokeColor=colors.HexColor("#0f766e"), strokeWidth=0.8,
                        strokeDashArray=[2, 2]))
            dr.add(String(x - gap / 2 + 2, height - 8, f"Pilot starts {view.pilot_start:%d %b}", fontName="Helvetica-Bold",
                          fontSize=6.5, fillColor=colors.HexColor("#0f766e")))
        h = plot_h * d.minutes / top
        fill = colors.HexColor("#0f766e") if d.window == "pilot" else colors.HexColor("#a8a29e")
        dr.add(Rect(x, bottom, max(bw - 0.4, 0.5), h, fillColor=fill, strokeColor=None))
        x += bw
    dr.add(String(left, 3, f"Baseline {days[0].day:%d %b}", fontName="Helvetica", fontSize=6.5, fillColor=colors.grey))
    return dr


def _results_story(view: Any, st: dict, width: float) -> list[Any]:
    """Answer, chart, MTTR and stops, then the fairness box with every check in plain words."""
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Spacer

    r = view.impact
    out: list[Any] = []
    if view.sample:
        out.append(Paragraph("Sample data", st["s"]))
    out += [Paragraph(escape(view.answer), st["big"]), Spacer(1, 4)]
    if r.status == "ok":
        out.append(_results_chart(view, width, 70 * mm / 2))
        out.append(Paragraph(escape(
            f"MTTR {_num(r.baseline.mttr_minutes)} min before, {_num(r.pilot.mttr_minutes)} min in the pilot. "
            f"Stops {r.baseline.stops} before, {r.pilot.stops} in the pilot. Rule {r.method_version}."), st["b"]))
    out.append(Paragraph("Is this fair?", st["h2"]))
    for c in r.checks:
        out.append(Paragraph(escape(f"{'Pass' if c.ok else 'Warning'}: {c.message}"), st["b"]))
    out.append(Spacer(1, 3))
    return out


def render_results_pdf(d: PlanDetailOut, *, integrator: Optional[str] = None, view: Any = None) -> bytes:
    """One page for the budget holder: the answer, the chart, the fairness box, the agreed criteria, next step."""
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Spacer

    st = _styles()
    p = d.plan
    width = 178 * mm
    title = f"Pilot results: {d.line_name or 'line'} at {d.plant_name}"
    story: list[Any] = []
    if integrator:
        story.append(Paragraph(escape(f"Prepared with {integrator}, your system integrator, and Racklore"), st["s"]))
    story += [Paragraph(escape(title), st["h"]),
              Paragraph(escape(f"Free {PRICE_BOOK.pilot_days}-day pilot, {p.start_date:%d %b %Y} to {p.end_date:%d %b %Y}"
                               f" · results on day {PRICE_BOOK.pilot_results_day} ({d.results_due:%d %b %Y})"
                               if d.results_due else ""), st["s"]),
              Spacer(1, 6)]
    if view is not None:
        story += _results_story(view, st, width)
    else:
        story += [Paragraph(escape(d.summary.headline), st["big"]), Spacer(1, 4)]
    story.append(Paragraph("Success criteria agreed at the start", st["h2"]))
    if view is not None:
        story.append(Paragraph(escape(d.summary.headline), st["b"]))
    rows: list[list[Any]] = [["Criterion", "Target", "Found", "Confirmed by the plant"]]
    for c in d.criteria:
        if c.met is None:
            conf = "Not yet confirmed" + (" (evidence suggests met)" if c.suggested_met else
                                          " (evidence suggests not met)" if c.suggested_met is False else "")
        else:
            conf = ("Met" if c.met else "Not met") + (f", {c.confirmed_at:%d %b %Y}" if c.confirmed_at else "")
        rows.append([Paragraph(escape(c.label), st["b"]), f"{_num(c.target)} {c.unit}", f"{_num(c.observed)}",
                     Paragraph(escape(conf), st["b"])])
    story.append(_table(rows, [width * 0.5, width * 0.14, width * 0.1, width * 0.26]))
    ev = [(c.label, e.text) for c in d.criteria for e in c.evidence][:8]
    if ev:
        story.append(Paragraph("Evidence", st["h2"]))
        story += [Paragraph(escape(f"· {t}"), st["s"]) for _, t in ev]
    fy = budget_year_start(p.end_date, p.fiscal_year_start_month)
    nxt = plan_price("line", 1)
    story += [Paragraph("Next step", st["h2"]),
              Paragraph(escape(f"Keep this line on Racklore from {fy:%d %b %Y}, the start of your next budget year: "
                               f"{money(nxt.amount)} a year for the first line, {money(PRICE_BOOK.extra_line)} for each "
                               f"extra line, a whole plant capped at {money(PRICE_BOOK.plant_cap)} a year. "
                               "Works alongside your CMMS."), st["b"]),
              Spacer(1, 6),
              Paragraph(escape(f"{READ_ONLY} Every result above was confirmed by a person at the plant; numbers come "
                               "from fixed rules, not from AI. No part is declared compatible or safe to install here."),
                        st["s"])]
    return _doc(title, story)


def _quote_story(q: Any, st: dict, width: float) -> list[Any]:
    from reportlab.platypus import Paragraph, Spacer

    b = q.body
    rows: list[list[Any]] = [["Item", "Qty", "Unit price a year", "Amount a year"]]
    for i in b.get("items", []):
        rows.append([escape(i["label"]), str(i["quantity"]), money(i["unit_price"], q.currency),
                     money(i["amount"], q.currency)])
    rows.append(["Total a year", "", "", money(q.amount, q.currency)])
    t = _table(rows, [width * 0.5, width * 0.1, width * 0.2, width * 0.2])
    plan = {"line": "Per line", "plant": "Whole plant (capped)"}[q.kind]
    return [Paragraph(escape(f"Plan: {plan} · {q.lines} line{'s' if q.lines != 1 else ''} · "
                             f"term {q.start_date:%d %b %Y} to {q.end_date:%d %b %Y}"), st["b"]),
            Spacer(1, 4), t, Spacer(1, 4)]


def render_quote_pdf(q: Any) -> bytes:
    """The quote: plan, lines, price, a start date that fits next year's budget, valid for 60 days."""
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Spacer

    st = _styles()
    b = q.body
    width = 178 * mm
    title = f"Quote {q.number}"
    story: list[Any] = [Paragraph(escape(f"{title} for {b.get('plant_name', 'your plant')}"), st["h"]),
                        Paragraph(escape(f"Issued {q.issued_on:%d %b %Y} · valid until {q.valid_until:%d %b %Y}"),
                                  st["s"]), Spacer(1, 8)]
    story += _quote_story(q, st, width)
    story += [Paragraph(escape(n), st["b"]) for n in b.get("notes", [])]
    if b.get("pilot_headline"):
        story += [Spacer(1, 4), Paragraph(escape(f"From your pilot: {b['pilot_headline']}"), st["b"])]
    story += [Spacer(1, 6), Paragraph(escape(b.get("price_note", "")), st["s"]),
              Paragraph(escape("To accept, sign the order form. This quote is not an invoice and takes no payment."),
                        st["s"])]
    return _doc(title, story)


def render_order_form_pdf(q: Any) -> bytes:
    """The order form to sign: the quote's terms and signature blocks. No card, bank or payment fields."""
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Spacer

    st = _styles()
    b = q.body
    width = 178 * mm
    title = f"Order form for quote {q.number}"
    story: list[Any] = [Paragraph(escape(title), st["h"]),
                        Paragraph(escape(f"Customer: {b.get('plant_name', '')} · quote valid until "
                                         f"{q.valid_until:%d %b %Y}"), st["s"]), Spacer(1, 8)]
    story += _quote_story(q, st, width)
    story += [Paragraph("Terms", st["h2"])]
    story += [Paragraph(escape(f"· {t}"), st["b"]) for t in (
        "Annual subscription for the term above, invoiced at the start date on your usual purchase-order terms.",
        READ_ONLY,
        "Your data is yours: export it at any time in documented formats (CSV, JSON, PDF). Source-code escrow can be "
        "discussed on request.",
        "Racklore proposes and explains; your people decide. It never declares a part compatible or safe to install.",
    )]
    sig = [["For the customer", "For Racklore"],
           ["Name: ______________________________", "Name: ______________________________"],
           ["Title: _____________________________", "Title: _____________________________"],
           ["Purchase order no.: ________________", ""],
           ["Signature: _________________________", "Signature: _________________________"],
           ["Date: ______________________________", "Date: ______________________________"]]
    story += [Spacer(1, 14), _table(sig, [width / 2, width / 2]), Spacer(1, 8),
              Paragraph(escape("No payment details are collected on this form."), st["s"])]
    return _doc(title, story)


def _pdf(data: bytes, name: str, *, ref: Optional[str] = None) -> Response:
    headers = {"Content-Disposition": f'attachment; filename="{name}"',
               "X-PDF-Ref": ref or "sha256:" + hashlib.sha256(data).hexdigest()}
    return Response(content=data, media_type=PDF, headers=headers)


_PDF = {200: {"description": "A PDF", "content": {PDF: {}}}}


# ---- routes: pricing ------------------------------------------------------------------------------

@router.get("/pricing", response_model=PricingOut)
def get_pricing(lines: int = Query(default=1, ge=1, le=200),
                principal=Depends(require("plant:read"))) -> PricingOut:
    return PricingOut(messaging=messaging(), book=_book(), lines=lines, plans=_prices(lines),
                      recommended=recommend_plan(lines),
                      criteria=[CriterionInfoOut(key=c.key, label=c.label(), unit=c.unit, direction=c.direction,
                                                 default_target=c.default_target, max_target=c.max_target,
                                                 evidence_hint=c.evidence_hint) for c in CRITERIA])


# ---- routes: plant plan ---------------------------------------------------------------------------

@router.get("/plants/{plant_id}/plan", response_model=PlantPlanOut)
def get_plant_plan(plant_id: UUID, principal=Depends(require("plant:read"))) -> PlantPlanOut:
    import store

    with tenant_db(principal) as s:
        n = _plant_lines(s, plant_id)
        plant = store.plants.get(s, plant_id)
        plans = _repo().list_plans(s, plant_id=plant_id, limit=MAX_LIST).items
        quotes = _repo().list_quotes(s, plant_id=plant_id, limit=MAX_LIST).items
        ref = _repo().get_referral(s, plant_id)
    live = [p for p in plans if p.status in ("proposed", "active")]
    current = (live or plans)[-1] if plans else None
    k = max(n, 1)
    return PlantPlanOut(plant_id=plant_id, plant_name=plant.name, lines=n,
                        current=_plan_out(current) if current else None, plans=[_plan_out(p) for p in plans],
                        quotes=[_quote_out(q) for q in quotes], referral=_ref_out(ref), referral_link=_referral_link(ref),
                        messaging=messaging(), book=_book(), recommended=recommend_plan(k), prices=_prices(k))


@router.post("/plants/{plant_id}/pilot", response_model=PlanDetailOut, status_code=201)
def start_pilot(plant_id: UUID, body: PilotStartIn, principal=Depends(require("plant:write")),
                today: date = Depends(get_plans_today)) -> PlanDetailOut:
    _need(principal, "plant:write")
    picked = _picked(body.criteria)
    start = body.start_date or today
    dates = pilot_dates(start)
    with tenant_db(principal) as s:
        _plant_lines(s, plant_id)
        live = [p for p in _repo().list_plans(s, plant_id=plant_id, limit=MAX_LIST).items
                if p.kind == "pilot" and p.status in ("proposed", "active")]
        if live:
            raise HTTPException(409, "This plant already has a pilot running; end it before starting another.")
        price = plan_price("pilot", 1)
        plan = _repo().create_plan(s, plant_id=plant_id, line_id=body.line_id, kind="pilot", lines=1,
                                   start_date=dates.start, end_date=dates.end, amount=price.amount,
                                   currency=price.currency, calculator_version=CALCULATOR_VERSION,
                                   fiscal_year_start_month=body.fiscal_year_start_month)
        _repo().set_criteria(s, plan.id, picked)
        # Stays "proposed": the clock starts when IT review is approved or waived (brief 116, follow-up 132).
        return _detail(s, plan)


# ---- routes: plan ---------------------------------------------------------------------------------

@router.get("/plans/{plan_id}", response_model=PlanDetailOut)
def get_plan(plan_id: UUID, principal=Depends(require("plant:read"))) -> PlanDetailOut:
    with tenant_db(principal) as s:
        return _detail(s, _repo().get_plan(s, plan_id))


@router.post("/plans/{plan_id}/status", response_model=PlanDetailOut)
def set_plan_status(plan_id: UUID, body: PlanStatusIn, principal=Depends(require("plant:write"))) -> PlanDetailOut:
    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        return _detail(s, _repo().set_status(s, plan_id, body.status))


@router.put("/plans/{plan_id}/criteria", response_model=PlanDetailOut)
def put_plan_criteria(plan_id: UUID, body: PlanCriteriaIn, principal=Depends(require("plant:write"))) -> PlanDetailOut:
    _need(principal, "plant:write")
    picked = _picked(body.criteria)
    with tenant_db(principal) as s:
        _repo().set_criteria(s, plan_id, picked)
        return _detail(s, _repo().get_plan(s, plan_id))


@router.post("/plans/{plan_id}/criteria/{key}/evidence", response_model=PlanCriterionOut)
def add_plan_evidence(plan_id: UUID, body: PlanEvidenceIn, key: str = Path(pattern=KEY_PATTERN),
                      principal=Depends(require("plant:write"))) -> PlanCriterionOut:
    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        return _crit_out(_repo().add_evidence(s, plan_id, key, text=body.text, value=body.value,
                                              ref=(body.ref or "").strip() or None))


@router.post("/plans/{plan_id}/criteria/{key}/confirm", response_model=PlanCriterionOut)
def confirm_plan_criterion(plan_id: UUID, body: PlanConfirmIn, key: str = Path(pattern=KEY_PATTERN),
                           principal=Depends(require("plant:write"))) -> PlanCriterionOut:
    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        return _crit_out(_repo().confirm(s, plan_id, key, met=body.met))


@router.delete("/plans/{plan_id}/criteria/{key}/confirm", response_model=PlanCriterionOut)
def unconfirm_plan_criterion(plan_id: UUID, key: str = Path(pattern=KEY_PATTERN),
                             principal=Depends(require("plant:write"))) -> PlanCriterionOut:
    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        return _crit_out(_repo().unconfirm(s, plan_id, key))


@router.get("/plans/{plan_id}/results", response_model=Optional[ResultsView])
def plan_results(plan_id: UUID, principal=Depends(require("plant:read")),
                 today: date = Depends(get_plans_today)) -> Optional[ResultsView]:
    """The Results page: the answer, the per-day picture, every fairness check and the stops behind the numbers."""
    with tenant_db(principal) as s:
        plan = _repo().get_plan(s, plan_id)
        if plan.kind != "pilot":
            raise HTTPException(422, "Pilot results exist for a pilot plan only")
        d = _detail(s, plan)
        return load_view(s, plan, plant_name=d.plant_name, line_name=d.line_name, as_of=today)


@router.get("/plans/{plan_id}/results.pdf", response_class=Response, responses=_PDF)
def plan_results_pdf(plan_id: UUID, cobrand: bool = Query(default=False, description="Add the integrator's name"),
                     principal=Depends(require("plant:read")), today: date = Depends(get_plans_today)) -> Response:
    with tenant_db(principal) as s:
        plan = _repo().get_plan(s, plan_id)
        if plan.kind != "pilot":
            raise HTTPException(422, "Pilot results exist for a pilot plan only")
        d = _detail(s, plan)
        view = load_view(s, plan, plant_name=d.plant_name, line_name=d.line_name, as_of=today)
    if cobrand and d.referral is None:
        raise HTTPException(409, "No system integrator is recorded for this plant; add one to co-brand the report")
    data = render_results_pdf(d, integrator=d.referral.integrator if cobrand and d.referral else None, view=view)
    return _pdf(data, f"pilot-results{'-cobranded' if cobrand else ''}.pdf")


# ---- routes: quotes -------------------------------------------------------------------------------

@router.post("/plans/{plan_id}/quotes", response_model=PlanQuoteOut, status_code=201)
def create_plan_quote(plan_id: UUID, body: PlanQuoteIn, principal=Depends(require("plant:write")),
                      today: date = Depends(get_plans_today)) -> PlanQuoteOut:
    import store

    _need(principal, "plant:write")
    if body.kind == "pilot":
        raise HTTPException(422, "A pilot is free and needs no quote; quote a line or plant plan")
    with tenant_db(principal) as s:
        plan = _repo().get_plan(s, plan_id)
        n = _plant_lines(s, plan.plant_id)
        plant = store.plants.get(s, plan.plant_id)
        lines = body.lines or max(n, 1)
        if lines > max(n, 1):
            raise HTTPException(422, f"This plant has {n} line{'s' if n != 1 else ''}; quote at most that many")
        kind = body.kind or recommend_plan(lines)
        if kind == "plant":
            lines = max(n, 1)                      # a plant plan covers every line
        fy = body.fiscal_year_start_month or plan.fiscal_year_start_month
        q = _rules(lambda: build_quote(kind, lines, issued_on=today, start=body.start_date, fiscal_year_start_month=fy))
        headline = _summary(_repo().criteria(s, plan.id)).headline if plan.kind == "pilot" else None
        payload = {**q.model_dump(mode="json"), "plant_name": plant.name, "pilot_headline": headline}
        row = _repo().create_quote(s, plant_id=plan.plant_id, plan_id=plan.id, kind=kind, lines=q.lines,
                                   amount=q.amount, currency=q.currency, issued_on=q.issued_on, start_date=q.start,
                                   end_date=q.end, valid_until=q.valid_until, body=payload,
                                   calculator_version=q.calculator_version)
        ref = "sha256:" + hashlib.sha256(render_quote_pdf(row)).hexdigest()
        return _quote_out(_repo().set_pdf_ref(s, row.id, ref))


@router.get("/quotes/{quote_id}", response_model=PlanQuoteOut)
def get_plan_quote(quote_id: UUID, principal=Depends(require("plant:read"))) -> PlanQuoteOut:
    with tenant_db(principal) as s:
        return _quote_out(_repo().get_quote(s, quote_id))


@router.get("/quotes/{quote_id}/pdf", response_class=Response, responses=_PDF)
def plan_quote_pdf(quote_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    with tenant_db(principal) as s:
        q = _repo().get_quote(s, quote_id)
    return _pdf(render_quote_pdf(q), f"{q.number}.pdf")


@router.get("/quotes/{quote_id}/order-form.pdf", response_class=Response, responses=_PDF)
def plan_order_form_pdf(quote_id: UUID, principal=Depends(require("plant:read"))) -> Response:
    with tenant_db(principal) as s:
        q = _repo().get_quote(s, quote_id)
    return _pdf(render_order_form_pdf(q), f"{q.number}-order-form.pdf")


@router.post("/quotes/{quote_id}/sign", response_model=PlanQuoteOut)
def sign_plan_quote(quote_id: UUID, body: PlanQuoteSignIn, principal=Depends(require("plant:write"))) -> PlanQuoteOut:
    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        return _quote_out(_repo().sign_quote(s, quote_id, signed_by_name=body.signed_by_name, signed_on=body.signed_on))


@router.post("/quotes/{quote_id}/status", response_model=PlanQuoteOut)
def set_plan_quote_status(quote_id: UUID, body: PlanQuoteStatusIn,
                          principal=Depends(require("plant:write"))) -> PlanQuoteOut:
    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        return _quote_out(_repo().set_quote_status(s, quote_id, body.status))


# ---- routes: referral -----------------------------------------------------------------------------

@router.put("/plants/{plant_id}/referral", response_model=PlanReferralOut)
def put_plant_referral(plant_id: UUID, body: PlanReferralIn,
                       principal=Depends(require("plant:write"))) -> PlanReferralOut:
    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        out = _ref_out(_repo().set_referral(s, plant_id, integrator=body.integrator, code=body.code))
    assert out is not None
    return out


@router.delete("/plants/{plant_id}/referral", status_code=204, response_class=Response)
def delete_plant_referral(plant_id: UUID, principal=Depends(require("plant:write"))) -> Response:
    import store

    _need(principal, "plant:write")
    with tenant_db(principal) as s:
        store.plants.get(s, plant_id)
        _repo().clear_referral(s, plant_id)
    return Response(status_code=204)


__all__ = ["INTEGRATOR_PAGE", "get_plans_today", "render_order_form_pdf", "render_quote_pdf", "render_results_pdf",
           "router"]
