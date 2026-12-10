"""Public downtime cost and ROI calculator (brief 134).

    POST /public/roi              the estimate: cost today, saving, price, payback, half-effect sensitivity
    GET  /public/roi/benchmarks   the industries with their cited cost per hour, defaults and sources
    POST /public/roi/pdf          the same estimate as a one-page PDF for the budget holder

Public on purpose: no auth dependency and no scope in ROUTE_SCOPES. Nothing is stored: no database, no cookies,
no tracking; the inputs are used for the answer and dropped. Every number comes from ``rules.roi`` (deterministic,
cited); this file only shapes HTTP. A per-IP token bucket (PUBLIC_ROI_PER_MIN, in memory) sits on top of the
app-wide limiter. Each call logs one line with the outcome only, never the inputs or the IP.
"""
from __future__ import annotations

import io
import logging
import math
import time
from collections.abc import Callable
from functools import lru_cache
from html import escape
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from rules import roi

from ..core.rate_limit import InMemoryTokenBucket

log = logging.getLogger("api.roi")

NO_STORE = "no-store"
BENCHMARK_CACHE = "public, max-age=3600"
PDF = "application/pdf"
PDF_NAME = "racklore-downtime-roi.pdf"


class RoiSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    PUBLIC_ROI_PER_MIN: int = 60       # calculations per IP per minute (bucket size too); 0 disables this limiter
    PUBLIC_ROI_MAX_IPS: int = 10_000   # buckets kept in memory; the oldest are dropped past this


class RoiLimiter:
    """Per-IP token bucket for the public calculator. In memory: each instance limits on its own."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic, max_keys: int = 10_000):
        self.per_minute = per_minute
        self.bucket = InMemoryTokenBucket(clock=clock, max_keys=max_keys)

    def take(self, ip: str) -> tuple[bool, float]:
        if self.per_minute <= 0:
            return True, 0.0
        return self.bucket.take("public-roi:" + ip, self.per_minute, self.per_minute / 60.0)


@lru_cache(maxsize=1)
def get_roi_limiter() -> RoiLimiter:
    cfg = RoiSettings()
    return RoiLimiter(cfg.PUBLIC_ROI_PER_MIN, max_keys=cfg.PUBLIC_ROI_MAX_IPS)


# ---- request / response ---------------------------------------------------------------------------

class RoiIn(BaseModel):
    """All per line except ``lines``. Leave ``cost_per_hour`` empty to use the industry's cited benchmark."""
    model_config = ConfigDict(extra="forbid")

    industry: str = Field(default="industrial", description="industrial, fmcg, automotive or custom")
    cost_per_hour: Optional[float] = Field(default=None, description="Your own cost per downtime hour (USD)")
    stops_per_month: float = Field(description="Unplanned stops per month, per line")
    minutes_to_fix: float = Field(description="Average minutes to fix a stop")
    repeat_share_pct: float = Field(description="Share of stops that are repeats, 0 to 100")
    lines: int = Field(default=1, description="Number of lines")
    fix_time_reduction_pct: float = Field(default=roi.DEFAULT_FIX_TIME_REDUCTION_PCT,
                                          description="Assumption, adjust to your plant: minutes to fix reduced by")
    repeat_reduction_pct: float = Field(default=roi.DEFAULT_REPEAT_REDUCTION_PCT,
                                        description="Assumption, adjust to your plant: repeat stops reduced by")


RoiOut = roi.RoiResult
RoiBenchmarksOut = roi.RoiBenchmarks


def _limit(request: Request, limiter: RoiLimiter) -> None:
    ip = request.client.host if request.client else "unknown"
    allowed, retry = limiter.take(ip)
    if not allowed:
        log.info("public roi", extra={"outcome": "rate_limited"})
        raise HTTPException(429, "Too many calculations; try again shortly",
                            headers={"Retry-After": str(max(1, math.ceil(retry))), "Cache-Control": NO_STORE})


def _calculate(body: RoiIn) -> roi.RoiResult:
    try:
        r = roi.calculate(roi.RoiInputs(**body.model_dump()))
    except roi.RoiInputError as e:
        log.info("public roi", extra={"outcome": "invalid", "field": e.field})
        raise HTTPException(422, e.message, headers={"Cache-Control": NO_STORE}) from None
    log.info("public roi", extra={"outcome": "ok"})
    return r


# ---- the one-page PDF -----------------------------------------------------------------------------

def _styles() -> dict[str, Any]:
    from reportlab.lib.styles import ParagraphStyle

    return {"h": ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=15, leading=19),
            "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=10.5, leading=14, spaceBefore=6),
            "b": ParagraphStyle("b", fontName="Helvetica", fontSize=9, leading=12),
            "s": ParagraphStyle("s", fontName="Helvetica", fontSize=7.5, leading=9.5)}


def _table(rows: list[list[Any]], widths: list[float]):
    from reportlab.lib import colors
    from reportlab.platypus import Table, TableStyle

    t = Table(rows, colWidths=widths)
    t.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "Helvetica", 8.5), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#d6d3d1")),
                           ("LINEBELOW", (0, 0), (-1, 0), 0.75, colors.grey)]))
    return t


def render_roi_pdf(body: RoiIn, r: roi.RoiResult) -> bytes:
    """One page: the inputs, the assumptions (labelled), the result with its formulas, the sources."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import KeepInFrame, Paragraph, SimpleDocTemplate, Spacer

    st = _styles()
    width = A4[0] - 32 * mm
    m = roi.money
    P = lambda text, style="b": Paragraph(escape(text), st[style])  # noqa: E731
    lines = f"{r.lines} line{'' if r.lines == 1 else 's'}"
    inputs = [["Your plant", "Value"],
              ["Cost per downtime hour", f"{m(r.cost_per_hour)} ({r.cost_source.citation})"],
              ["Unplanned stops per month, per line", f"{body.stops_per_month:g}"],
              ["Average minutes to fix", f"{body.minutes_to_fix:g}"],
              ["Share of stops that are repeats", f"{body.repeat_share_pct:g}%"],
              ["Lines", str(r.lines)]]
    assumptions = [["Racklore effect", "Value", "Label"]] + [
        [a.name, f"{a.value:g}%", a.label] for a in r.assumptions]
    results = [["Result", "A year"],
               ["Downtime cost today", m(r.downtime_cost_today)],
               ["Estimated saving", m(r.saving_per_year)],
               [f"Racklore price for {lines}", m(r.price_per_year)],
               ["Payback", r.payback_text]]
    wrap = lambda rows: [[Paragraph(escape(str(c)), st["b"]) for c in row] for row in rows]  # noqa: E731
    story: list[Any] = [
        P("What unplanned downtime costs, and what Racklore could save", "h"),
        P(f"An estimate for {lines}. Calculator {r.calculator_version}. Every input and assumption is editable "
          "on racklore.ai/roi.html.", "s"), Spacer(1, 6),
        _table(wrap(inputs), [width * 0.4, width * 0.6]), Spacer(1, 6),
        _table(wrap(assumptions), [width * 0.4, width * 0.15, width * 0.45]), Spacer(1, 6),
        _table(wrap(results), [width * 0.6, width * 0.4]), Spacer(1, 4),
        P(r.sensitivity.text), P(r.price_note, "s"),
        P("How it is calculated", "h2")]
    story += [P(f"{f.label}: {f.filled}", "s") for f in r.formulas]
    story += [P("Sources", "h2")]
    story += [P(f"{s.publisher}, {s.title}" + (f" ({s.year})" if s.year else "") + f": {s.url}", "s")
              for s in r.sources] or [P("Your own cost per downtime hour.", "s")]
    story += [Spacer(1, 4)] + [P(n, "s") for n in r.notes]
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title="Downtime cost and ROI estimate", author="Racklore",
                            creator="Racklore", producer="Racklore", subject="Downtime cost and ROI estimate",
                            invariant=1)
    doc.build([KeepInFrame(width, A4[1] - 28 * mm, story, mode="shrink")])
    return buf.getvalue()


# ---- routes ---------------------------------------------------------------------------------------

router = APIRouter(tags=["public"])


@router.post("/public/roi", response_model=RoiOut)
def public_roi(body: RoiIn, request: Request, response: Response,
               limiter: RoiLimiter = Depends(get_roi_limiter)) -> roi.RoiResult:
    """Downtime cost a year, the estimated saving, the price for these lines, payback and the half-effect line."""
    _limit(request, limiter)
    r = _calculate(body)
    response.headers["Cache-Control"] = NO_STORE
    return r


@router.get("/public/roi/benchmarks", response_model=RoiBenchmarksOut)
def public_roi_benchmarks(response: Response) -> roi.RoiBenchmarks:
    """Industries with their cited cost per downtime hour, the example defaults and the assumption label."""
    response.headers["Cache-Control"] = BENCHMARK_CACHE
    response.headers["Access-Control-Allow-Origin"] = "*"
    return roi.benchmarks()


@router.post("/public/roi/pdf", responses={200: {"description": "A one-page PDF", "content": {PDF: {}}}})
def public_roi_pdf(body: RoiIn, request: Request, limiter: RoiLimiter = Depends(get_roi_limiter)) -> Response:
    """The estimate as a one-page PDF for the budget holder. Nothing is stored."""
    _limit(request, limiter)
    data = render_roi_pdf(body, _calculate(body))
    return Response(content=data, media_type=PDF,
                    headers={"Content-Disposition": f'attachment; filename="{PDF_NAME}"', "Cache-Control": NO_STORE})
