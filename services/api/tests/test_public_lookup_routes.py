"""Brief 80: GET /public/parts/lookup, the free no-login part lookup.

The route is unauthenticated and reads only confirmed shared-catalog facts (store.public_lookup); the
store call is replaced by an in-memory stand-in here (the real queries are tested in packages/store).
Replacement verdicts come from the deterministic rules engine (synthetic seed rules). No AI, no network.
"""
from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from rules import load_rules
from store.public_lookup import PublicPart, PublicReplacement

from api.core import install
from api.core.settings import Settings
from api.routes import public_lookup as route

RA = "Rockwell Automation"
SRC = "https://vendor.example.com/lifecycle/1756-enbt"
LINK_SRC = "https://vendor.example.com/migration/1756-enbt"


def part(catalog="1756-ENBT", series=None, status="discontinued", replacements=(), manufacturer=RA):
    return PublicPart(manufacturer=manufacturer, catalog_number=catalog, series=series, category="comms",
                      description="EtherNet/IP bridge", status=status, last_time_buy=date(2024, 3, 31),
                      end_of_service=None, source_url=SRC, checked_on=date(2026, 11, 2),
                      replacements=tuple(replacements))


EN2T = PublicReplacement(manufacturer=RA, catalog_number="1756-EN2T", series=None, kind="needs_migration",
                         source_url=LINK_SRC, status="active")
UNRULED = PublicReplacement(manufacturer=RA, catalog_number="1756-EN4TR", series=None, kind="needs_migration",
                            source_url=LINK_SRC, status=None)


class FakeCatalog:
    def __init__(self, parts):
        self.parts = parts
        self.calls: list[str] = []

    def __call__(self, raw: str):
        self.calls.append(raw)
        return [p for p in self.parts if p.catalog_number == route.normalize_query(raw)[0]]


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
    cat = FakeCatalog([part(replacements=[EN2T, UNRULED])])
    clock = Clock()
    limiter = route.PublicLookupLimiter(per_minute=3, clock=clock)
    app.dependency_overrides[route.get_catalog_lookup] = lambda: cat
    app.dependency_overrides[route.get_rules_dep] = lambda: load_rules(include_synthetic=True)
    app.dependency_overrides[route.get_limiter] = lambda: limiter
    client = TestClient(app, raise_server_exceptions=False)
    return type("Env", (), {"client": client, "cat": cat, "clock": clock, "limiter": limiter, "app": app})


def get(env, q, client=None):
    return (client or env.client).get("/public/parts/lookup", params={"q": q})


def test_hit_returns_status_dates_source_and_rule_verdicts_without_auth(env):
    r = get(env, "1756-ENBT")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["found"] is True and j["catalog_number"] == "1756-ENBT" and j["series"] is None
    (p,) = j["results"]
    assert p["manufacturer"] == RA and p["status"] == "discontinued" and p["status_label"] == "Discontinued"
    assert p["last_time_buy"] == "2024-03-31" and p["end_of_service"] is None
    assert p["last_checked"] == "2026-11-02"
    assert p["source"] == {"url": SRC, "quote": None}
    en2t, unruled = p["replacements"]
    assert en2t["catalog_number"] == "1756-EN2T" and en2t["status"] == "active"
    assert en2t["link"] == {"kind": "needs_migration", "source_url": LINK_SRC}
    v = en2t["verdict"]
    assert v["label"] == "Rule verdict"
    assert v["result"] == "needs_review"          # a successor alone is never proof of drop-in
    assert v["rule_ids"] and v["citations"][0]["source_url"].startswith("https://")
    assert v["citations"][0]["quote"]             # the rule's cited source note
    assert unruled["verdict"]["result"] == "needs_review" and unruled["verdict"]["rule_ids"] == []
    assert "compatible" not in {en2t["verdict"]["result"], unruled["verdict"]["result"]}


def test_hit_headers_cache_and_cors(env):
    r = get(env, "1756-ENBT")
    assert r.headers["cache-control"] == "public, max-age=3600"
    assert r.headers["access-control-allow-origin"] == "*"


def test_query_is_normalized(env):
    j = get(env, "  1756-enbt / a ").json()
    assert (j["catalog_number"], j["series"], j["query"]) == ("1756-ENBT", "A", "1756-ENBT/A")
    assert j["found"] is True


def test_miss_is_cacheable_briefly_and_logged_without_ip(env, caplog):
    caplog.set_level(logging.INFO, logger="api.public_lookup")
    r = get(env, "1756-zz99")
    assert r.status_code == 200
    assert r.json() == {"query": "1756-ZZ99", "catalog_number": "1756-ZZ99", "series": None, "found": False,
                        "results": []}
    assert r.headers["cache-control"] == "public, max-age=300"
    rec = [x for x in caplog.records if x.getMessage() == "public lookup"]
    assert rec and rec[-1].outcome == "miss" and rec[-1].catalog_number == "1756-ZZ99"
    dumped = json.dumps({k: str(v) for k, v in rec[-1].__dict__.items()})
    assert "testclient" not in dumped and "ip" not in {k.lower() for k in rec[-1].__dict__}


def test_hit_is_logged_with_count(env, caplog):
    caplog.set_level(logging.INFO, logger="api.public_lookup")
    get(env, "1756-ENBT")
    rec = [x for x in caplog.records if x.getMessage() == "public lookup"][-1]
    assert (rec.outcome, rec.results) == ("hit", 1)


@pytest.mark.parametrize("q", ["", "   ", "X" * 41, "1756-*", "17%", "<script>", "a;drop", "1756 L61\n",
                               "ä1756"])
def test_bad_input_is_rejected_before_any_lookup(env, q):
    r = get(env, q)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "REQUEST_INVALID"
    assert r.headers["cache-control"] == "no-store"
    assert env.cat.calls == []


def test_missing_query_is_rejected(env):
    r = env.client.get("/public/parts/lookup")
    assert r.status_code == 422


def test_no_enumeration_endpoint(env):
    assert [(r.path, sorted(r.methods)) for r in route.router.routes] == [("/public/parts/lookup", ["GET"])]
    assert [p for p in env.app.openapi()["paths"] if p.startswith("/public")] == ["/public/parts/lookup"]
    assert env.client.get("/public/parts").status_code == 404


def test_rate_limit_per_ip_with_retry_after(env):
    for _ in range(3):
        assert get(env, "1756-ENBT").status_code == 200
    r = get(env, "1756-ENBT")
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "RATE_LIMITED"
    assert int(r.headers["retry-after"]) >= 1 and r.headers["cache-control"] == "no-store"
    other = TestClient(env.app, client=("203.0.113.9", 5000))
    assert get(env, "1756-ENBT", client=other).status_code == 200
    env.clock.t += 60                                       # a minute refills the bucket
    assert get(env, "1756-ENBT").status_code == 200


def test_limiter_bounds_memory():
    clock = Clock()
    lim = route.PublicLookupLimiter(per_minute=1, clock=clock, max_keys=50)
    for i in range(500):
        lim.take(f"10.0.{i // 250}.{i % 250}")
    assert len(lim.bucket._buckets) <= 50


def test_limit_zero_disables(env):
    lim = route.PublicLookupLimiter(per_minute=0)
    assert all(lim.take("x")[0] for _ in range(1000))


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("PUBLIC_LOOKUP_PER_MIN", "7")
    assert route.PublicLookupSettings().PUBLIC_LOOKUP_PER_MIN == 7


def test_database_not_configured_is_503(env, monkeypatch):
    from api.core.settings import get_settings
    env.app.dependency_overrides.pop(route.get_catalog_lookup)
    monkeypatch.setenv("DATABASE_URL", "")
    get_settings.cache_clear()
    try:
        r = get(env, "1756-ENBT")
    finally:
        get_settings.cache_clear()
    assert r.status_code == 503


def test_route_is_public_and_never_touches_tenants_or_ai():
    assert route.router.dependencies == []
    src = Path(route.__file__).read_text(encoding="utf-8")
    for banned in ("tenant_db", "tenant_session", "from ai", "import ai", "require("):
        assert banned not in src, banned
