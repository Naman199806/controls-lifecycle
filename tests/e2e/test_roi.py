"""E2E (brief 134): a plant manager works out what downtime costs and what Racklore could save, then downloads the
one-pager for the budget holder. No login, nothing stored.

1. GET /public/roi/benchmarks: the industries with their cited cost per hour and the assumption label.
2. POST /public/roi with the FMCG benchmark: the cost per hour, its Siemens 2024 source and the per-line price from
   rules.pricing (the same price the price list shows), payback and the half-effect line.
3. The plant enters its own cost per hour and changes an assumption: the source becomes "your own figure", the
   saving moves and stays consistent with the formulas.
4. POST /public/roi/pdf: a one-page PDF with the same numbers, the assumption label and the sources.
5. Bad input is a clean 422; the per-IP limiter answers 429.

Runs the route on a bare app (until main.py registers the router: see the PR's integration notes). Synthetic inputs
only; no database, no LLM, no network.
"""
from __future__ import annotations

import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from rules import pricing, roi


@pytest.fixture
def client():
    from api.core import install
    from api.core.settings import Settings
    from api.routes import roi as route

    app = FastAPI()
    install(app, Settings(APP_ENV="test", RATE_LIMIT_PER_MIN=0))
    app.include_router(route.router)
    limiter = route.RoiLimiter(per_minute=4, clock=lambda: 0.0)
    app.dependency_overrides[route.get_roi_limiter] = lambda: limiter
    return TestClient(app, raise_server_exceptions=False)


def test_downtime_cost_saving_payback_and_one_pager(client):
    # 1. benchmarks
    b = client.get("/public/roi/benchmarks").json()
    fmcg = next(i for i in b["industries"] if i["key"] == "fmcg")
    assert fmcg["cost_per_hour"] == 36_000 and "Siemens" in fmcg["source"]["citation"]
    assert b["assumption_label"] == "assumption, adjust to your plant"

    # 2. the FMCG benchmark for a 3-line packaging plant
    plant = {"industry": "fmcg", "stops_per_month": 12, "minutes_to_fix": 45, "repeat_share_pct": 35, "lines": 3}
    r = client.post("/public/roi", json=plant)
    assert r.status_code == 200, r.text
    est = r.json()
    assert est["cost_per_hour"] == 36_000 and "2024" in est["cost_source"]["citation"]
    line_plan = next(p for p in pricing.price_list(3, pilot_over=False) if p.kind == "line")
    assert est["price_per_year"] == line_plan.amount == 12_000
    hours = 12 * 12 * 3 * 45 / 60
    assert est["downtime_hours_today"] == hours and est["downtime_cost_today"] == round(hours * 36_000)
    assert 0 < est["saving_per_year"] < est["downtime_cost_today"]
    assert est["payback_weeks"] is not None and est["payback_weeks"] > 0
    assert est["sensitivity"]["saving_per_year"] < est["saving_per_year"]
    assert est["sensitivity"]["text"].startswith("At half these effects (10% shorter fixes, 12.5% fewer repeat stops)")

    # 3. the plant's own cost per hour and a more cautious assumption
    own = {**plant, "cost_per_hour": 8_000, "fix_time_reduction_pct": 10}
    mine = client.post("/public/roi", json=own).json()
    assert mine["cost_source"]["source_id"] == "plant" and mine["sources"] == []
    assert mine["saving_per_year"] < est["saving_per_year"]
    assert {a["key"]: a["value"] for a in mine["assumptions"]} == {"fix_time_reduction_pct": 10,
                                                                    "repeat_reduction_pct": 25}
    # the API answer is the rules module's answer
    assert mine == roi.calculate(roi.RoiInputs(**{**own, "industry": "fmcg"})).model_dump(mode="json")

    # 4. the one-pager
    pdf = client.post("/public/roi/pdf", json=plant)
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    pypdf = pytest.importorskip("pypdf")
    pages = pypdf.PdfReader(io.BytesIO(pdf.content)).pages
    assert len(pages) == 1
    text = " ".join(pages[0].extract_text().split())
    assert roi.money(est["downtime_cost_today"]) in text and roi.money(est["saving_per_year"]) in text
    assert "assumption, adjust to your plant" in text and "blog.siemens.com" in text

    # 5. a clean 422, then the limiter (4 a minute: the 422 is the fourth)
    bad = client.post("/public/roi", json={**plant, "repeat_share_pct": 150})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "REQUEST_INVALID"
    assert client.post("/public/roi", json=plant).status_code == 429
