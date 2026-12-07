"""A polite fetcher in front of the worker's https-only fetcher.

- Only allowlisted vendor domains (https). Anything else is refused before any request.
- robots.txt is honored per host (RFC 9309: a 4xx robots.txt allows all; an unreachable
  one or a 5xx disallows all). A longer ``Crawl-delay`` wins over our own interval.
- One request per host every ``min_interval_s`` seconds.
- 200 pages are cached in the document store under the bootstrap tenant, so a re-run or a
  resume does not hit the vendor again until the cache is ``max_age_days`` old.
"""
from __future__ import annotations

import hashlib
import json
import time
import urllib.parse
import urllib.robotparser
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from ai.features.lifecycle_research import FetchedPage, Fetcher

from scripts.catalog_bootstrap.sources import host_allowed

# Must match the User-Agent the worker's UrllibFetcher sends, so robots rules apply to it.
USER_AGENT = "controls-lifecycle-worker"
CACHE_PREFIX = "catalog-bootstrap/pages/"


class FetchRefused(Exception):
    """The URL is off the allowlist or robots.txt disallows it. Nothing was requested."""


def _status_of(exc: BaseException) -> Optional[int]:
    code = getattr(exc, "code", None)
    return code if isinstance(code, int) else None


class PoliteFetcher:
    def __init__(self, inner: Fetcher, allowed_domains: list[str], *, documents=None,
                 cache_tenant: Optional[str] = None, user_agent: str = USER_AGENT,
                 min_interval_s: float = 5.0, max_age_days: int = 30,
                 clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.inner = inner
        self.allowed_domains = list(allowed_domains)
        self.documents = documents
        self.cache_tenant = cache_tenant
        self.user_agent = user_agent
        self.min_interval_s = min_interval_s
        self.max_age = timedelta(days=max_age_days)
        self._clock, self._sleep, self._now = clock, sleep, now
        self._robots: dict[str, Optional[urllib.robotparser.RobotFileParser]] = {}
        self._last: dict[str, float] = {}
        self._delay: dict[str, float] = {}
        self.stats = {"network": 0, "cache_hits": 0, "refused_domain": 0, "refused_robots": 0}

    # ------------------------------------------------------------------ cache
    @staticmethod
    def cache_ref(url: str) -> str:
        return CACHE_PREFIX + hashlib.sha256(url.encode("utf-8")).hexdigest() + ".json"

    def _cached(self, url: str) -> Optional[FetchedPage]:
        if self.documents is None or not self.cache_tenant:
            return None
        try:
            data = json.loads(self.documents.get(self.cache_ref(url), self.cache_tenant))
            fetched_at = datetime.fromisoformat(data["fetched_at"])
        except Exception:  # missing, unreadable or malformed entry: just fetch again
            return None
        if data.get("url") != url or self._now() - fetched_at > self.max_age:
            return None
        return FetchedPage(url, int(data["status"]), str(data["text"]), fetched_at)

    def _store(self, page: FetchedPage) -> None:
        if self.documents is None or not self.cache_tenant or page.status != 200:
            return
        blob = {"url": page.url, "status": page.status, "text": page.text,
                "fetched_at": page.fetched_at.isoformat()}
        self.documents.put(self.cache_ref(page.url), self.cache_tenant, json.dumps(blob).encode("utf-8"))

    # ------------------------------------------------------------------ politeness
    def _wait_turn(self, host: str) -> None:
        interval = max(self.min_interval_s, self._delay.get(host, 0.0))
        last = self._last.get(host)
        if last is not None:
            wait = last + interval - self._clock()
            if wait > 0:
                self._sleep(wait)
        self._last[host] = self._clock()

    def _get(self, host: str, url: str) -> FetchedPage:
        self._wait_turn(host)
        self.stats["network"] += 1
        return self.inner.fetch(url)

    def _robots_for(self, scheme: str, host: str) -> Optional[urllib.robotparser.RobotFileParser]:
        """Parsed robots.txt, or None when the host must be treated as disallow-all."""
        if host in self._robots:
            return self._robots[host]
        rp: Optional[urllib.robotparser.RobotFileParser] = urllib.robotparser.RobotFileParser()
        try:
            page = self._get(host, f"{scheme}://{host}/robots.txt")
            if page.status >= 500:
                rp = None
            elif page.status >= 400:
                rp.parse([])
            else:
                rp.parse(page.text.splitlines())
        except Exception as exc:  # noqa: BLE001 - classified by HTTP status below
            status = _status_of(exc)
            if status is not None and 400 <= status < 500:
                rp.parse([])
            else:
                rp = None
        if rp is not None:
            delay = rp.crawl_delay(self.user_agent)
            if delay:
                self._delay[host] = float(delay)
        self._robots[host] = rp
        return rp

    # ------------------------------------------------------------------ Fetcher
    def fetch(self, url: str) -> FetchedPage:
        if not host_allowed(url, self.allowed_domains):
            self.stats["refused_domain"] += 1
            raise FetchRefused("URL is not on the vendor allowlist")
        cached = self._cached(url)
        if cached is not None:
            self.stats["cache_hits"] += 1
            return cached
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname or ""
        rp = self._robots_for(parts.scheme, host)
        if rp is None or not rp.can_fetch(self.user_agent, url):
            self.stats["refused_robots"] += 1
            raise FetchRefused("robots.txt does not allow this URL")
        page = self._get(host, url)
        self._store(page)
        return page
