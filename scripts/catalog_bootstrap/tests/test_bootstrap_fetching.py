"""PoliteFetcher: allowlist, robots.txt, per-host rate limit, page cache in the document store."""
from __future__ import annotations

import bootstrap_fakes  # noqa: F401  (first: puts the repo root on sys.path)

import json
from datetime import datetime, timedelta, timezone

import pytest
from bootstrap_fakes import FakeWeb, HttpError, clock, docs  # noqa: F401

from scripts.catalog_bootstrap.fetching import FetchRefused, PoliteFetcher

TENANT = "00000000-0000-0000-0000-0000000000c1"
A = "https://www.rockwellautomation.com/en-us/products/details.1756-L61.html"
B = "https://www.rockwellautomation.com/en-us/products/details.1756-L62.html"


def make(web, docs=None, clock=None, **kw):
    kw.setdefault("min_interval_s", 5.0)
    return PoliteFetcher(web, ["rockwellautomation.com"], documents=docs, cache_tenant=TENANT,
                         clock=clock or (lambda: 0.0), sleep=(clock.sleep if clock else (lambda s: None)), **kw)


def test_off_allowlist_url_is_refused_without_any_request():
    web = FakeWeb()
    f = make(web)
    with pytest.raises(FetchRefused, match="allowlist"):
        f.fetch("https://evil.test/page")
    with pytest.raises(FetchRefused):
        f.fetch("http://www.rockwellautomation.com/page")
    assert web.calls == [] and f.stats["refused_domain"] == 2


def test_robots_disallow_is_respected():
    web = FakeWeb({A: (200, "1756-L61 page")},
                  robots={"www.rockwellautomation.com": "User-agent: *\nDisallow: /en-us/products/\n"})
    f = make(web)
    with pytest.raises(FetchRefused, match="robots"):
        f.fetch(A)
    assert A not in web.calls and f.stats["refused_robots"] == 1


def test_robots_fetched_once_per_host_and_page_returned():
    web = FakeWeb({A: (200, "1756-L61 page"), B: (200, "1756-L62 page")},
                  robots={"www.rockwellautomation.com": "User-agent: *\nDisallow: /private/\n"})
    f = make(web)
    assert f.fetch(A).text == "1756-L61 page"
    assert f.fetch(B).status == 200
    assert web.calls.count("https://www.rockwellautomation.com/robots.txt") == 1


def test_missing_robots_allows_but_unreachable_robots_disallows():
    web = FakeWeb({A: (200, "ok")}, robots={"www.rockwellautomation.com": 404})
    assert make(web).fetch(A).text == "ok"
    web = FakeWeb({A: (200, "ok")}, robots={"www.rockwellautomation.com": HttpError(503)})
    with pytest.raises(FetchRefused, match="robots"):
        make(web).fetch(A)
    web = FakeWeb({A: (200, "ok")}, robots={"www.rockwellautomation.com": TimeoutError()})
    with pytest.raises(FetchRefused, match="robots"):
        make(web).fetch(A)


def test_rate_limit_spaces_requests_per_host(clock):
    web = FakeWeb({A: (200, "a"), B: (200, "b")})
    f = make(web, clock=clock, min_interval_s=5.0)
    f.fetch(A)
    f.fetch(B)
    # robots.txt, A, B: three requests to one host, each at least 5 s after the previous one.
    assert sum(clock.slept) == pytest.approx(10.0)


def test_crawl_delay_from_robots_wins_when_longer(clock):
    web = FakeWeb({A: (200, "a"), B: (200, "b")},
                  robots={"www.rockwellautomation.com": "User-agent: *\nCrawl-delay: 30\n"})
    f = make(web, clock=clock, min_interval_s=5.0)
    f.fetch(A)
    f.fetch(B)
    assert clock.slept[-1] == pytest.approx(30.0)


def test_pages_are_cached_in_the_document_store(docs):
    web = FakeWeb({A: (200, "1756-L61 is discontinued.")})
    f = make(web, docs=docs)
    first = f.fetch(A)
    web.pages.clear()  # a second fetch must not touch the network
    again = make(web, docs=docs).fetch(A)
    assert again.text == first.text and again.status == 200
    assert web.calls.count(A) == 1
    ((tenant, ref), blob), = docs.blobs.items()
    assert tenant == TENANT and ref.startswith("catalog-bootstrap/pages/")
    assert json.loads(blob)["url"] == A


def test_stale_cache_is_refetched(docs):
    web = FakeWeb({A: (200, "new")})
    old = datetime.now(timezone.utc) - timedelta(days=60)
    f = make(web, docs=docs, max_age_days=30)
    docs.put(f.cache_ref(A), TENANT, json.dumps(
        {"url": A, "status": 200, "text": "old", "fetched_at": old.isoformat()}).encode())
    assert f.fetch(A).text == "new"


def test_error_status_is_returned_not_cached(docs):
    web = FakeWeb({A: (500, "")})
    f = make(web, docs=docs)
    with pytest.raises(HttpError):
        f.fetch(A)
    assert docs.blobs == {}
