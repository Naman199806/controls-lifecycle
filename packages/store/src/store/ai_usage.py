"""AI usage and monthly budget (brief 130).

* ``record``: one row per AI answer path: a model call, a cache hit (no tokens, no cost) or a budget fallback (model not
  called). Usage and estimated cost only; prompts and answers are never stored. Works in a tenant session (RLS checks
  the tenant) and in the service session the worker uses.
* ``summary``: cost per line and per feature, cache hit rate and p50/p95 latency for a window. Latency percentiles are
  over real model calls only (a cache hit answers in microseconds and would hide the speed customers feel).
* ``set_budget`` / ``get_budget`` / ``clear_budget`` / ``budget_status``: one monthly cap per tenant in USD with an alert
  percentage; spend is the calendar month in UTC. No cap row means no cap.

Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Optional
from uuid import UUID

from ._sql import Session, execute, one_or_none, rows
from .errors import StoreInvalidInput
from .session import TenantSession
from .walkdowns import uuid7

DEFAULT_ALERT_PCT = 80
MAX_CAP_USD = Decimal("10000000")
MAX_FEATURE = 64
MAX_MODEL = 128


def _bad(name: str, message: str) -> StoreInvalidInput:
    return StoreInvalidInput(message, details={"field": name})


# ---- usage ----------------------------------------------------------------------------------------

@dataclass(frozen=True)
class UsageIn:
    tenant_id: UUID
    feature: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    cache_hit: bool
    budget_fallback: bool
    latency_ms: int
    at: Optional[datetime] = None
    line_id: Optional[UUID] = None


def record(s: Session, u: UsageIn) -> UUID:
    feature, model = (u.feature or "").strip(), (u.model or "").strip()
    if not feature or len(feature) > MAX_FEATURE:
        raise _bad("feature", f"feature is required (max {MAX_FEATURE} characters)")
    if not model or len(model) > MAX_MODEL:
        raise _bad("model", f"model is required (max {MAX_MODEL} characters)")
    if u.cache_hit and u.budget_fallback:
        raise _bad("cache_hit", "a call cannot be both a cache hit and a budget fallback")
    if min(u.input_tokens, u.output_tokens, u.latency_ms) < 0 or Decimal(u.cost_usd) < 0:
        raise _bad("tokens", "tokens, latency and cost cannot be negative")
    new_id = uuid7()
    execute(
        s,
        "insert into ai_usage (id, tenant_id, line_id, feature, model, input_tokens, output_tokens, cost_usd, "
        "cache_hit, budget_fallback, latency_ms, at) values (:id, :t, :l, :f, :m, :i, :o, :c, :h, :b, :ms, "
        "coalesce(:at, now()))",
        id=new_id, t=u.tenant_id, l=u.line_id, f=feature, m=model, i=u.input_tokens, o=u.output_tokens,
        c=Decimal(u.cost_usd), h=u.cache_hit, b=u.budget_fallback, ms=u.latency_ms, at=u.at,
    )
    return new_id


def month_start(now: datetime) -> datetime:
    n = now.astimezone(timezone.utc)
    return datetime(n.year, n.month, 1, tzinfo=timezone.utc)


def next_month_start(now: datetime) -> datetime:
    m = month_start(now)
    return datetime(m.year + (m.month == 12), m.month % 12 + 1, 1, tzinfo=timezone.utc)


# ---- summary --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class UsageGroup:
    calls: int
    model_calls: int
    cache_hits: int
    fallbacks: int
    cost_usd: float
    input_tokens: int
    output_tokens: int
    cache_hit_rate: Optional[float]
    p50_ms: Optional[int]
    p95_ms: Optional[int]


@dataclass(frozen=True)
class FeatureUsage(UsageGroup):
    feature: str = ""


@dataclass(frozen=True)
class LineUsage(UsageGroup):
    line_id: Optional[UUID] = None
    name: Optional[str] = None


@dataclass(frozen=True)
class UsageSummary(UsageGroup):
    since: datetime = datetime.min
    until: datetime = datetime.min
    by_feature: list[FeatureUsage] = None  # type: ignore[assignment]
    by_line: list[LineUsage] = None  # type: ignore[assignment]


def _agg(p: str = "") -> str:
    """The aggregate columns; ``p`` is the table alias prefix ("u." in the join)."""
    plain = f"not {p}cache_hit and not {p}budget_fallback"
    return (
        f"count(*) as calls, count(*) filter (where {plain}) as model_calls, "
        f"count(*) filter (where {p}cache_hit) as cache_hits, count(*) filter (where {p}budget_fallback) as fallbacks, "
        f"coalesce(sum({p}cost_usd), 0) as cost, coalesce(sum({p}input_tokens), 0) as tin, "
        f"coalesce(sum({p}output_tokens), 0) as tout, "
        f"percentile_cont(0.5) within group (order by {p}latency_ms) filter (where {plain}) as p50, "
        f"percentile_cont(0.95) within group (order by {p}latency_ms) filter (where {plain}) as p95"
    )


def _group(r: Any) -> dict[str, Any]:
    looked_up = r.model_calls + r.cache_hits
    return dict(calls=r.calls, model_calls=r.model_calls, cache_hits=r.cache_hits, fallbacks=r.fallbacks,
                cost_usd=float(r.cost), input_tokens=int(r.tin), output_tokens=int(r.tout),
                cache_hit_rate=(r.cache_hits / looked_up) if looked_up else None,
                p50_ms=None if r.p50 is None else round(r.p50), p95_ms=None if r.p95 is None else round(r.p95))


def summary(s: TenantSession, *, since: datetime, until: datetime) -> UsageSummary:
    """Everything the caller's tenant used in [since, until). Tenant sessions only: RLS keeps it to one customer."""
    w = {"since": since, "until": until}
    where = "where at >= :since and at < :until"
    total = one_or_none(s, f"select {_agg()} from ai_usage {where}", **w)
    by_feature = rows(s, f"select feature, {_agg()} from ai_usage {where} group by feature "
                         "order by sum(cost_usd) desc, feature", **w)
    by_line = rows(s, f"select u.line_id, l.name, {_agg('u.')} from ai_usage u left join line l on l.id = u.line_id "
                      "where u.at >= :since and u.at < :until group by u.line_id, l.name "
                      "order by sum(u.cost_usd) desc, l.name nulls last", **w)
    return UsageSummary(**_group(total), since=since, until=until,
                        by_feature=[FeatureUsage(**_group(r), feature=r.feature) for r in by_feature],
                        by_line=[LineUsage(**_group(r), line_id=r.line_id, name=r.name) for r in by_line])


# ---- budget ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Budget:
    monthly_cap_usd: Decimal
    alert_at_pct: int
    updated_by: Optional[UUID]
    updated_at: datetime


@dataclass(frozen=True)
class BudgetSnapshot:
    spent_usd: float
    cap_usd: Optional[float]
    alert_at_pct: int
    month_start: datetime


def _budget(r: Any) -> Budget:
    return Budget(monthly_cap_usd=r.monthly_cap_usd, alert_at_pct=r.alert_at_pct, updated_by=r.updated_by,
                  updated_at=r.updated_at)


def get_budget(s: TenantSession) -> Optional[Budget]:
    r = one_or_none(s, "select monthly_cap_usd, alert_at_pct, updated_by, updated_at from ai_budget "
                       "where tenant_id = :t", t=s.tenant_id)
    return _budget(r) if r else None


def set_budget(s: TenantSession, *, monthly_cap_usd: Decimal, alert_at_pct: int = DEFAULT_ALERT_PCT) -> Budget:
    try:
        cap = Decimal(monthly_cap_usd).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise _bad("monthly_cap_usd", "monthly cap must be a number") from None
    if cap < 0 or cap > MAX_CAP_USD:
        raise _bad("monthly_cap_usd", "monthly cap must be between 0 and 10,000,000 USD")
    if not 1 <= alert_at_pct <= 100:
        raise _bad("alert_at_pct", "alert level must be between 1 and 100 percent")
    r = one_or_none(
        s,
        "insert into ai_budget (tenant_id, monthly_cap_usd, alert_at_pct, updated_by) values (:t, :c, :a, :u) "
        "on conflict (tenant_id) do update set monthly_cap_usd = excluded.monthly_cap_usd, "
        "alert_at_pct = excluded.alert_at_pct, updated_by = excluded.updated_by, updated_at = now() "
        "returning monthly_cap_usd, alert_at_pct, updated_by, updated_at",
        t=s.tenant_id, c=cap, a=alert_at_pct, u=s.user_id,
    )
    return _budget(r)


def clear_budget(s: TenantSession) -> bool:
    return execute(s, "delete from ai_budget where tenant_id = :t", t=s.tenant_id) > 0


def month_spend(s: TenantSession, now: datetime) -> float:
    r = one_or_none(s, "select coalesce(sum(cost_usd), 0) as c from ai_usage where at >= :a and at < :b",
                    a=month_start(now), b=next_month_start(now))
    return float(r.c)


def budget_status(s: TenantSession, now: Optional[datetime] = None) -> BudgetSnapshot:
    now = now or datetime.now(timezone.utc)
    b = get_budget(s)
    return BudgetSnapshot(spent_usd=month_spend(s, now), cap_usd=float(b.monthly_cap_usd) if b else None,
                          alert_at_pct=b.alert_at_pct if b else DEFAULT_ALERT_PCT, month_start=month_start(now))
