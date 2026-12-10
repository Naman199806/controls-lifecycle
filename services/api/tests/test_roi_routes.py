"""Brief 134: the public downtime cost and ROI calculator. No auth, no storage, rate limited per IP.

The numbers come from rules.roi; these tests check the HTTP edge: shape, labels, errors, limits, headers and the
one-page PDF. No network, no LLM, no database.
"""
from __future__ import annotations

import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.core import install
from api.core.settings import Settings
from api.routes import roi as route

BODY = {"industry": "custom", "cost_per_hour": 10000, "stops_per_month": 20, "minutes_to_fix": 30,
        "repeat_share_pct": 40, "lines": 2}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def env():
    app = FastAPI()
    install(app, Settings(APP_ENV="test", RATE_LIMIT_PER_MIN=0))
    app.include_router(route.router)
    clock = Clock()
    limiter = route.RoiLimiter(per_minute=3, clock=clock)
    app.dependency_overrides[route.get_roi_limiter] = lambda: limiter
    client = TestClient(app, raise_server_exceptions=False)
    return type("Env", (), {"client": client, "clock": clock, "app": app})


def test_calculate_without_auth_returns_the_numbers_and_assumptions(env):
    r = env.client.post("/public/roi", json=BODY)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["downtime_cost_today"] == 2_400_000 and j["saving_per_year"] == 672_000
    assert j["price_per_year"] == 9_000 and j["payback_weeks"] == 0.7
    assert j["sensitivity"]["text"].startswith("At half these effects")
    assert {a["label"] for a in j["assumptions"]} == {"assumption, adjust to your plant"}
    assert j["formulas"] and j["calculator_version"] == "roi-1.0"
    assert r.headers["cache-control"] == "no-store"
    assert "set-cookie" not in r.headers


def test_defaults_fill_the_racklore_assumptions(env):
    j = env.client.post("/public/roi", json=BODY).json()
    vals = {a["key"]: a["value"] for a in j["assumptions"]}
    assert vals == {"fix_time_reduction_pct": 20, "repeat_reduction_pct": 25}


def test_industry_benchmark_is_cited(env):
    body = {**BODY, "industry": "fmcg", "cost_per_hour": None}
    j = env.client.post("/public/roi", json=body).json()
    assert j["cost_per_hour"] == 36000
    assert j["cost_source"]["url"].startswith("https://blog.siemens.com/")
    assert j["sources"][0]["publisher"] == "Siemens"


def test_benchmarks_endpoint(env):
    r = env.client.get("/public/roi/benchmarks")
    assert r.status_code == 200
    j = r.json()
    assert [i["key"] for i in j["industries"]] == ["industrial", "fmcg", "automotive", "custom"]
    assert j["defaults"]["fix_time_reduction_pct"] == 20
    assert j["assumption_label"] == "assumption, adjust to your plant"
    assert r.headers["cache-control"].startswith("public")


@pytest.mark.parametrize("patch,field", [({"repeat_share_pct": 140}, "repeat_share_pct"),
                                         ({"industry": "aerospace"}, "industry"),
                                         ({"cost_per_hour": None}, "cost_per_hour"),
                                         ({"lines": 0}, "lines")])
def test_bad_input_is_a_clean_422(env, patch, field):
    r = env.client.post("/public/roi", json={**BODY, **patch})
    assert r.status_code == 422
    j = r.json()
    assert j["error"]["code"] == "REQUEST_INVALID"
    assert field.replace("_", " ") in j["error"]["message"] or field in j["error"]["message"]


def test_unknown_fields_are_rejected(env):
    r = env.client.post("/public/roi", json={**BODY, "email": "someone@example.com"})
    assert r.status_code == 422


def test_rate_limited_per_ip(env):
    for _ in range(3):
        assert env.client.post("/public/roi", json=BODY).status_code == 200
    r = env.client.post("/public/roi", json=BODY)
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    env.clock.t += 60
    assert env.client.post("/public/roi", json=BODY).status_code == 200


def test_pdf_one_pager_for_the_budget_holder(env):
    r = env.client.post("/public/roi/pdf", json={**BODY, "industry": "industrial", "cost_per_hour": None})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert 'filename="racklore-downtime-roi.pdf"' in r.headers["content-disposition"]
    pypdf = pytest.importorskip("pypdf")
    pages = pypdf.PdfReader(io.BytesIO(r.content)).pages
    assert len(pages) == 1
    text = " ".join(pages[0].extract_text().split())
    assert "Downtime cost" in text and "assumption, adjust to your plant" in text
    assert "At half these effects" in text and "new.abb.com" in text
    assert "not a guarantee" in text


def test_pdf_is_deterministic(env):
    a = env.client.post("/public/roi/pdf", json=BODY).content
    b = env.client.post("/public/roi/pdf", json=BODY).content
    assert a == b


def test_no_storage_dependency():
    src = route.__file__
    text = open(src, encoding="utf-8").read()
    assert "import store" not in text and "from store" not in text and "tenant_db" not in text
