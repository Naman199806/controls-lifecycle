"""AI usage + budget store (brief 130) against a real Postgres with RLS. Skipped without a DB."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from store import ai_usage as au
from store import lines, plants
from store.errors import StoreInvalidInput

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)


def a_line(s, name="Capper line"):
    p = plants.create(s, f"AI plant {uuid.uuid4().hex[:6]}")
    return lines.create(s, p.id, name)


def use(s, feature="troubleshoot", *, line=None, cost="0.01", ms=800, hit=False, fb=False, at=NOW, model="claude-haiku-5-5",
        i=1000, o=200):
    return au.record(s, au.UsageIn(tenant_id=s.tenant_id, feature=feature, model=model, input_tokens=i, output_tokens=o,
                                   cost_usd=Decimal(cost), cache_hit=hit, budget_fallback=fb, latency_ms=ms, at=at,
                                   line_id=line))


def test_record_and_summarise_per_feature_per_line_with_hit_rate_and_percentiles(a):
    with a() as s:
        l1, l2 = a_line(s, "Line one"), a_line(s, "Line two")
        for ms in (100, 200, 300, 400, 1000):
            use(s, "troubleshoot", line=l1.id, ms=ms, cost="0.02")
        use(s, "troubleshoot", line=l1.id, hit=True, cost="0", ms=2, i=0, o=0)
        use(s, "troubleshoot", line=l1.id, hit=True, cost="0", ms=2, i=0, o=0)
        use(s, "nameplate", line=l2.id, ms=50, cost="0.005")
        use(s, "voice", line=None, ms=60, cost="0.001")
        use(s, "troubleshoot", line=l2.id, fb=True, cost="0", ms=0, i=0, o=0, model="none")
        use(s, "troubleshoot", line=l1.id, cost="9", at=datetime(2026, 11, 30, 23, tzinfo=timezone.utc))   # last month
        got = au.summary(s, since=au.month_start(NOW), until=au.next_month_start(NOW))
        assert (got.calls, got.model_calls, got.cache_hits, got.fallbacks) == (10, 7, 2, 1)
        assert got.cache_hit_rate == pytest.approx(2 / 9)
        assert got.cost_usd == pytest.approx(0.1 + 0.005 + 0.001)
        assert (got.p50_ms, got.p95_ms) == (200, 820)       # the seven model calls: 50, 60, 100, 200, 300, 400, 1000
        f = {x.feature: x for x in got.by_feature}
        assert f["troubleshoot"].calls == 8 and f["troubleshoot"].cache_hits == 2 and f["troubleshoot"].fallbacks == 1
        assert f["troubleshoot"].p50_ms == 300 and f["troubleshoot"].p95_ms == 880      # five model calls
        assert f["troubleshoot"].cost_usd == pytest.approx(0.1)
        assert list(f) == sorted(f, key=lambda k: -f[k].cost_usd) and f["voice"].calls == 1
        by_line = {x.line_id: x for x in got.by_line}
        assert by_line[l1.id].name == "Line one" and by_line[l1.id].cost_usd == pytest.approx(0.1)
        assert by_line[l2.id].cost_usd == pytest.approx(0.005) and by_line[None].name is None
        assert got.by_line[0].line_id == l1.id                                  # most expensive first


def test_empty_summary_is_zeros_not_errors(b):
    with b() as s:
        got = au.summary(s, since=datetime(2020, 1, 1, tzinfo=timezone.utc), until=datetime(2020, 2, 1, tzinfo=timezone.utc))
        assert (got.calls, got.cost_usd, got.cache_hit_rate, got.p50_ms, got.p95_ms) == (0, 0.0, None, None, None)
        assert got.by_feature == [] and got.by_line == []


def test_month_boundaries_are_utc():
    assert au.month_start(NOW) == datetime(2026, 12, 1, tzinfo=timezone.utc)
    assert au.next_month_start(NOW) == datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert au.next_month_start(datetime(2026, 1, 31, 23, 59, tzinfo=timezone.utc)) == datetime(2026, 2, 1, tzinfo=timezone.utc)


def test_budget_set_get_status_and_month_spend(a):
    with a() as s:
        assert au.get_budget(s) is None
        st = au.budget_status(s, NOW)
        assert st.cap_usd is None and st.alert_at_pct == 80
        base = st.spent_usd                                                   # other tests share this tenant
        use(s, cost="30", at=datetime(2026, 12, 2, tzinfo=timezone.utc))
        use(s, cost="55", at=datetime(2026, 12, 14, tzinfo=timezone.utc))
        use(s, cost="500", at=datetime(2026, 11, 28, tzinfo=timezone.utc))
        b = au.set_budget(s, monthly_cap_usd=Decimal("100"), alert_at_pct=75)
        assert (b.monthly_cap_usd, b.alert_at_pct, b.updated_by) == (Decimal("100.00"), 75, s.user_id)
        st = au.budget_status(s, NOW)
        assert (st.spent_usd, st.cap_usd, st.alert_at_pct) == (pytest.approx(base + 85.0), 100.0, 75)
        b2 = au.set_budget(s, monthly_cap_usd=Decimal("250.5"))                 # a second save replaces the first
        assert b2.monthly_cap_usd == Decimal("250.50") and b2.alert_at_pct == 80
        assert au.clear_budget(s) is True and au.get_budget(s) is None and au.clear_budget(s) is False


def test_budget_validation(a):
    with a() as s:
        for cap, pct in ((Decimal("-1"), 80), (Decimal("1e12"), 80), (Decimal("10"), 0), (Decimal("10"), 101)):
            with pytest.raises(StoreInvalidInput):
                au.set_budget(s, monthly_cap_usd=cap, alert_at_pct=pct)


def test_usage_validation(a):
    with a() as s:
        with pytest.raises(StoreInvalidInput):
            use(s, feature="  ")
        with pytest.raises(StoreInvalidInput):
            use(s, hit=True, fb=True)
        with pytest.raises(StoreInvalidInput):
            use(s, i=-1)


def test_tenants_never_see_or_write_each_others_usage(a, b, tenants):
    with a() as sa:
        use(sa, "troubleshoot", cost="1.5", at=NOW)
        au.set_budget(sa, monthly_cap_usd=Decimal("10"))
    with b() as sb:
        got = au.summary(sb, since=au.month_start(NOW), until=au.next_month_start(NOW))
        assert got.calls == 0 and au.get_budget(sb) is None
        assert au.budget_status(sb, NOW).spent_usd == 0
        with pytest.raises(DBAPIError):                                          # RLS: cannot add a row for tenant A
            use_as = au.UsageIn(tenant_id=tenants[0].tenant_id, feature="x", model="m", input_tokens=1, output_tokens=1,
                                cost_usd=Decimal("1"), cache_hit=False, budget_fallback=False, latency_ms=1, at=NOW)
            au.record(sb, use_as)


def test_a_tenant_cannot_rewrite_or_delete_its_usage(a):
    with a() as s:
        use(s, cost="2")
    with a() as s:
        assert s.conn.execute(text("update ai_usage set cost_usd = 0")).rowcount == 0
        assert s.conn.execute(text("delete from ai_usage")).rowcount == 0


def test_the_service_role_can_record_for_a_tenant_from_the_worker(svc, a, tenants):
    with svc() as s:
        au.record(s, au.UsageIn(tenant_id=tenants[0].tenant_id, feature="digest", model="claude-haiku-5-5",
                                input_tokens=10, output_tokens=5, cost_usd=Decimal("0.0001"), cache_hit=False,
                                budget_fallback=False, latency_ms=5, at=NOW))
    with a() as s:
        got = au.summary(s, since=au.month_start(NOW), until=au.next_month_start(NOW))
        assert any(f.feature == "digest" for f in got.by_feature)
