"""Coverage for api.routes.ai_usage (brief 267). No Postgres: the ai_usage store is a small per-tenant fake."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.core.metering import UsageRecord
from store import ai_usage as au

from api.routes import ai_usage as routes
from v3_harness import TENANT_A, TENANT_B, USER_B, install_fake_store, make_client, principal

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
SCOPES = frozenset({"plant:read"})
LINE = uuid.uuid4()


def _group(**kw):
    d = dict(calls=4, model_calls=2, cache_hits=1, fallbacks=1, cost_usd=1.234567891, input_tokens=100,
             output_tokens=50, cache_hit_rate=0.33, p50_ms=120, p95_ms=900)
    d.update(kw)
    return d


class FakeAi:
    """Budget and usage rows kept per tenant; only the owner/admin check is a switch."""

    def __init__(self):
        self.admin = True
        self.caps: dict[str, tuple[Decimal, int]] = {}
        self.spent: dict[str, float] = {}
        self.recorded: list[au.UsageIn] = []

    def budget_status(self, s, now=None):
        cap, pct = self.caps.get(s.tenant_id, (None, au.DEFAULT_ALERT_PCT))
        return au.BudgetSnapshot(spent_usd=self.spent.get(s.tenant_id, 0.0), cap_usd=None if cap is None else float(cap),
                                 alert_at_pct=pct, month_start=au.month_start(now or NOW))

    def set_budget(self, s, *, monthly_cap_usd, alert_at_pct):
        self.caps[s.tenant_id] = (monthly_cap_usd, alert_at_pct)

    def clear_budget(self, s):
        return self.caps.pop(s.tenant_id, None) is not None

    def summary(self, s, *, since, until):
        self.window = (since, until)
        return au.UsageSummary(**_group(), since=since, until=until,
                               by_feature=[au.FeatureUsage(**_group(calls=3), feature="explain")],
                               by_line=[au.LineUsage(**_group(calls=1), line_id=LINE, name="Line 1"),
                                        au.LineUsage(**_group(calls=2), line_id=None, name=None)])

    def record(self, s, u):
        self.recorded.append(u)


@pytest.fixture
def env(monkeypatch):
    install_fake_store(monkeypatch)
    fake = FakeAi()
    for name in ("budget_status", "set_budget", "clear_budget", "summary", "record"):
        monkeypatch.setattr(routes.au, name, getattr(fake, name))
    monkeypatch.setattr(routes, "_is_admin", lambda s: fake.admin)
    c, who = make_client(routes.router)
    c.app.dependency_overrides[routes.get_ai_usage_now] = lambda: NOW
    who.current = principal(scopes=SCOPES)
    return c, who, fake


def test_summary_groups_by_feature_and_line(env):
    c, _, fake = env
    r = c.get("/ai-usage")
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["month"] == "2026-12" and b["cost_usd"] == 1.234568 and b["note"].startswith("Cost is an estimate")
    assert b["by_feature"][0]["feature"] == "explain" and b["by_line"][0]["name"] == "Line 1"
    assert b["by_line"][1]["line_id"] is None and b["budget"]["state"] == "unlimited"
    assert fake.window == (datetime(2026, 12, 1, tzinfo=timezone.utc), datetime(2027, 1, 1, tzinfo=timezone.utc))


def test_summary_for_a_chosen_month_including_year_end(env):
    c, _, fake = env
    assert c.get("/ai-usage", params={"month": "2026-11"}).json()["month"] == "2026-11"
    assert fake.window[1] == datetime(2026, 12, 1, tzinfo=timezone.utc)
    c.get("/ai-usage", params={"month": "2025-12"})
    assert fake.window[1] == datetime(2026, 1, 1, tzinfo=timezone.utc)
    for bad in ("2026-00", "2026-13", "26-12", "2026-1", "soon", ""):
        assert c.get("/ai-usage", params={"month": bad}).status_code == 422, bad


def test_only_an_admin_sees_the_summary_or_changes_the_budget(env):
    c, _, fake = env
    fake.admin = False
    assert c.get("/ai-usage").status_code == 403
    assert c.put("/ai-usage/budget", json={"monthly_cap_usd": 10}).status_code == 403
    assert c.delete("/ai-usage/budget").status_code == 403
    assert c.get("/ai-usage/budget").status_code == 200          # anyone signed in sees the banner state
    assert fake.caps == {}


def test_budget_put_get_delete_and_states(env):
    c, _, fake = env
    assert c.get("/ai-usage/budget").json()["state"] == "unlimited"
    put = c.put("/ai-usage/budget", json={"monthly_cap_usd": 100})
    assert put.status_code == 200 and put.json()["alert_at_pct"] == 80 and put.json()["state"] == "ok"
    fake.spent[TENANT_A] = 85
    warn = c.get("/ai-usage/budget").json()
    assert warn["state"] == "warn" and warn["pct"] == 85.0 and "80%" in warn["message"]
    fake.spent[TENANT_A] = 100
    assert c.put("/ai-usage/budget", json={"monthly_cap_usd": 100, "alert_at_pct": 50}).json()["state"] == "exhausted"
    gone = c.delete("/ai-usage/budget").json()
    assert gone["state"] == "unlimited" and gone["monthly_cap_usd"] is None


def test_budget_of_one_company_is_not_the_budget_of_another(env):
    c, who, fake = env
    c.put("/ai-usage/budget", json={"monthly_cap_usd": 5})
    who.current = principal(tenant=TENANT_B, user=USER_B, scopes=SCOPES)
    assert c.get("/ai-usage/budget").json()["monthly_cap_usd"] is None
    c.put("/ai-usage/budget", json={"monthly_cap_usd": 9})
    who.current = principal(scopes=SCOPES)
    assert c.get("/ai-usage/budget").json()["monthly_cap_usd"] == 5.0


def test_budget_edge_values_validate(env):
    c, _, _ = env
    assert c.put("/ai-usage/budget", json={"monthly_cap_usd": 0}).status_code == 200
    assert c.put("/ai-usage/budget", json={"monthly_cap_usd": 10_000_001}).status_code == 422
    assert c.put("/ai-usage/budget", json={"monthly_cap_usd": 1, "alert_at_pct": 100}).status_code == 200
    assert c.put("/ai-usage/budget", json={"monthly_cap_usd": "lots"}).status_code == 422


def test_get_ai_usage_now_is_utc():
    assert routes.get_ai_usage_now().tzinfo == timezone.utc


def test_store_adapters_and_metered_wrapper_record_and_gate(env):
    _, _, fake = env
    s = type("S", (), {"tenant_id": TENANT_A})()
    sink = routes.StoreUsageSink(s)
    sink.record(UsageRecord(tenant_id=uuid.UUID(TENANT_A), feature="explain", model="m", input_tokens=10,
                            output_tokens=5, cost_usd=0.5, cache_hit=False, latency_ms=30, at=NOW, line_id=LINE))
    got = fake.recorded[0]
    assert got.cost_usd == Decimal("0.5") and got.line_id == LINE and got.budget_fallback is False
    fake.caps[TENANT_A] = (Decimal(10), 80)
    fake.spent[TENANT_A] = 12
    gate = routes.StoreBudgetGate(s, now=lambda: NOW)
    assert gate.status().state == "exhausted"
    fake.spent[TENANT_A] = 1
    model = FakeLLM([LLMResponse(text="hi", model="fake-1", usage=Usage(10, 5))])
    llm = routes.metered(model, s, feature="explain", line_id=LINE, now=lambda: NOW)
    from ai.core.llm import Message
    out = llm.complete([Message(role="user", text="hello")])
    assert out.text == "hi" and fake.recorded[-1].feature == "explain" and fake.recorded[-1].line_id == LINE
