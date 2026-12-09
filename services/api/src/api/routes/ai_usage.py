"""AI cost guardrails (brief 130): what AI costs this company, and the monthly budget that keeps it in check.

GET    /ai-usage?month=YYYY-MM   admin page: cost per line and per feature, cache hit rate, p50/p95 latency, budget
GET    /ai-usage/budget          this month's spend against the cap (anyone signed in: it drives the warning banner)
PUT    /ai-usage/budget          owner/admin: {monthly_cap_usd, alert_at_pct}
DELETE /ai-usage/budget          owner/admin: no cap

Cost is an estimate from the price table in ``ai.evals.cost`` (tokens x list price), not an invoice. Warn at the alert
level (80% by default); at 100% AI features return search results with citations and no generated text, and the rest
of the product keeps working. ``metered(llm, s, feature=...)`` wraps a provider client so a feature's calls are
recorded in ``ai_usage`` and checked against the budget. Read-only toward the plant: nothing here writes to a PLC, MES
or CMMS.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Literal, Optional
from uuid import UUID

from ai.core.llm import LLMClient
from ai.core.metering import BudgetStatus, MeteredLLM, UsageRecord
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from store import ai_usage as au
from store._sql import one_or_none

from ..db import tenant_db
from ..deps import require

router = APIRouter(tags=["ai-usage"])

NOTE = ("Cost is an estimate: tokens used x list price per model. Cache hits cost nothing. "
        "Latency percentiles cover real model calls only.")
_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
State = Literal["unlimited", "ok", "warn", "exhausted"]


# ---- schemas ----------------------------------------------------------------------------------------

class AiUsageGroupOut(BaseModel):
    calls: int = Field(description="Every AI answer path: model calls + cache hits + budget fallbacks")
    model_calls: int
    cache_hits: int
    fallbacks: int
    cost_usd: float
    input_tokens: int
    output_tokens: int
    cache_hit_rate: Optional[float] = Field(description="Cache hits / (cache hits + model calls); null with none")
    p50_ms: Optional[int]
    p95_ms: Optional[int]


class AiUsageFeatureOut(AiUsageGroupOut):
    feature: str


class AiUsageLineOut(AiUsageGroupOut):
    line_id: Optional[UUID] = Field(description="Null: usage not tied to one line")
    name: Optional[str]


class AiUsageBudgetOut(BaseModel):
    month: str
    monthly_cap_usd: Optional[float]
    alert_at_pct: int
    spent_usd: float
    pct: Optional[float]
    state: State
    message: str


class AiUsageSummaryOut(AiUsageGroupOut):
    month: str
    by_feature: list[AiUsageFeatureOut]
    by_line: list[AiUsageLineOut]
    budget: AiUsageBudgetOut
    note: str = NOTE


class AiUsageBudgetIn(BaseModel):
    monthly_cap_usd: float = Field(ge=0, le=10_000_000, description="USD per calendar month (UTC)")
    alert_at_pct: int = Field(default=au.DEFAULT_ALERT_PCT, ge=1, le=100)


# ---- helpers ----------------------------------------------------------------------------------------

def get_ai_usage_now() -> datetime:
    return datetime.now(timezone.utc)


def _message(state: State, pct: Optional[float], alert: int) -> str:
    if state == "unlimited":
        return "No monthly AI budget is set."
    if state == "exhausted":
        return ("This month's AI budget is used up. AI features show search results with citations and no AI-written "
                "text until next month or a higher budget; the rest of the app keeps working.")
    if state == "warn":
        return f"AI spend has passed {alert}% of this month's budget ({pct:.0f}% used)."
    return f"AI spend is within this month's budget ({pct:.0f}% used)."


def budget_out(snap: au.BudgetSnapshot) -> AiUsageBudgetOut:
    st = BudgetStatus(spent_usd=snap.spent_usd, cap_usd=snap.cap_usd, alert_at_pct=snap.alert_at_pct)
    return AiUsageBudgetOut(month=snap.month_start.strftime("%Y-%m"), monthly_cap_usd=snap.cap_usd,
                            alert_at_pct=snap.alert_at_pct, spent_usd=round(snap.spent_usd, 6), pct=st.pct,
                            state=st.state, message=_message(st.state, st.pct, snap.alert_at_pct))


def _is_admin(s: Any) -> bool:
    r = one_or_none(s, "select :t in (select my_admin_tenant_ids()) as ok", t=s.tenant_id)
    return bool(r and r.ok)


def _require_admin(s: Any) -> None:
    if not _is_admin(s):
        raise HTTPException(403, "Only an owner or admin can do this")


def _group(g: au.UsageGroup) -> dict[str, Any]:
    return dict(calls=g.calls, model_calls=g.model_calls, cache_hits=g.cache_hits, fallbacks=g.fallbacks,
                cost_usd=round(g.cost_usd, 6), input_tokens=g.input_tokens, output_tokens=g.output_tokens,
                cache_hit_rate=g.cache_hit_rate, p50_ms=g.p50_ms, p95_ms=g.p95_ms)


# ---- adapters: let features wrap their LLM client with the store behind it ---------------------------------

class StoreUsageSink:
    def __init__(self, s: Any):
        self.s = s

    def record(self, rec: UsageRecord) -> None:
        au.record(self.s, au.UsageIn(
            tenant_id=rec.tenant_id, feature=rec.feature, model=rec.model, input_tokens=rec.input_tokens,
            output_tokens=rec.output_tokens, cost_usd=Decimal(str(rec.cost_usd)), cache_hit=rec.cache_hit,
            budget_fallback=rec.budget_fallback, latency_ms=rec.latency_ms, at=rec.at, line_id=rec.line_id))


class StoreBudgetGate:
    def __init__(self, s: Any, now: Callable[[], datetime] = get_ai_usage_now):
        self.s, self._now = s, now

    def status(self) -> BudgetStatus:
        b = au.budget_status(self.s, self._now())
        return BudgetStatus(spent_usd=b.spent_usd, cap_usd=b.cap_usd, alert_at_pct=b.alert_at_pct)


def metered(llm: LLMClient, s: Any, *, feature: str, line_id: Optional[UUID] = None,
            now: Callable[[], datetime] = get_ai_usage_now) -> MeteredLLM:
    """Wrap ``llm`` for this tenant session: usage is written to ai_usage, the monthly budget is enforced."""
    return MeteredLLM(llm, tenant_id=s.tenant_id, feature=feature, sink=StoreUsageSink(s), line_id=line_id,
                      gate=StoreBudgetGate(s, now), now=now)


# ---- routes -----------------------------------------------------------------------------------------

def _window(month: Optional[str], now: datetime) -> tuple[datetime, datetime]:
    if month is None:
        return au.month_start(now), au.next_month_start(now)
    m = _MONTH.match(month)
    if not m:
        raise HTTPException(422, "month must look like 2026-12")
    start = datetime(int(m.group(1)), int(m.group(2)), 1, tzinfo=timezone.utc)
    return start, au.next_month_start(start)


@router.get("/ai-usage", response_model=AiUsageSummaryOut)
def get_usage(month: Optional[str] = Query(default=None, description="YYYY-MM, UTC; default this month"),
              principal=Depends(require("plant:read")), now: datetime = Depends(get_ai_usage_now)) -> AiUsageSummaryOut:
    since, until = _window(month, now)
    with tenant_db(principal) as s:
        _require_admin(s)
        got = au.summary(s, since=since, until=until)
        budget = budget_out(au.budget_status(s, since))
    return AiUsageSummaryOut(
        **_group(got), month=since.strftime("%Y-%m"), budget=budget,
        by_feature=[AiUsageFeatureOut(**_group(f), feature=f.feature) for f in got.by_feature],
        by_line=[AiUsageLineOut(**_group(x), line_id=x.line_id, name=x.name) for x in got.by_line])


@router.get("/ai-usage/budget", response_model=AiUsageBudgetOut)
def get_budget(principal=Depends(require("plant:read")), now: datetime = Depends(get_ai_usage_now)) -> AiUsageBudgetOut:
    with tenant_db(principal) as s:
        return budget_out(au.budget_status(s, now))


@router.put("/ai-usage/budget", response_model=AiUsageBudgetOut)
def put_budget(body: AiUsageBudgetIn, principal=Depends(require("plant:read")),
               now: datetime = Depends(get_ai_usage_now)) -> AiUsageBudgetOut:
    with tenant_db(principal) as s:
        _require_admin(s)
        au.set_budget(s, monthly_cap_usd=Decimal(str(body.monthly_cap_usd)), alert_at_pct=body.alert_at_pct)
        return budget_out(au.budget_status(s, now))


@router.delete("/ai-usage/budget", response_model=AiUsageBudgetOut)
def delete_budget(principal=Depends(require("plant:read")),
                  now: datetime = Depends(get_ai_usage_now)) -> AiUsageBudgetOut:
    with tenant_db(principal) as s:
        _require_admin(s)
        au.clear_budget(s)
        return budget_out(au.budget_status(s, now))
