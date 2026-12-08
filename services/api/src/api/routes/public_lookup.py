"""GET /public/parts/lookup?q=<catalog number>: the free part lookup, no login (brief 80).

Public on purpose: no auth dependency and no scope in ROUTE_SCOPES. It returns only confirmed
shared-catalog facts (status, dates, cited source) and, for each documented successor, the
deterministic rules-engine verdict with its citations. No tenant data, no AI, no proposals.

Abuse limits: a per-IP token bucket for this route only (PUBLIC_LOOKUP_PER_MIN, in memory, bounded),
on top of the app-wide limiter; a short query with a strict character set; exact match only (no
wildcard, prefix or list endpoint); cache headers so a CDN or browser absorbs repeats.
Each lookup logs one line (event "public lookup", outcome hit/miss, normalized catalog number);
no IP is logged or stored beyond the limiter's window.
"""
from __future__ import annotations

import logging
import math
import re
import time
from collections.abc import Callable
from datetime import date
from functools import lru_cache
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from parser import Device, normalize_catalog_number
from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict
from rules import CandidatePart, RuleSet, default_rules, evaluate_replacement
from store.public_lookup import MAX_QUERY_LENGTH, PublicPart, PublicReplacement

from ..core.rate_limit import InMemoryTokenBucket

log = logging.getLogger("api.public_lookup")

PATH = "/public/parts/lookup"
#: Letters, digits, space and - / . _ + : enough for every vendor format we know (1756-L61/B,
#: 6ES7 315-2AG10-0AB0, FX3U-32MR/ES, R-2000iC/165F). Nothing that could be a wildcard or markup.
_ALLOWED = re.compile(r"[A-Za-z0-9 ./_+-]+")
HIT_CACHE = "public, max-age=3600"
MISS_CACHE = "public, max-age=300"
NO_STORE = "no-store"
STATUS_LABEL = {"active": "Active", "active_mature": "Active Mature", "end_of_life": "End of Life",
                "discontinued": "Discontinued", "unknown": "Unknown"}


class PublicLookupSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    PUBLIC_LOOKUP_PER_MIN: int = 30  # lookups per IP per minute (bucket size too); 0 disables this limiter
    PUBLIC_LOOKUP_MAX_IPS: int = 10_000  # buckets kept in memory; the oldest are dropped past this


class PublicLookupLimiter:
    """Per-IP token bucket for the public route. In memory: each instance limits on its own."""

    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic, max_keys: int = 10_000):
        self.per_minute = per_minute
        self.bucket = InMemoryTokenBucket(clock=clock, max_keys=max_keys)

    def take(self, ip: str) -> tuple[bool, float]:
        if self.per_minute <= 0:
            return True, 0.0
        return self.bucket.take("public-lookup:" + ip, self.per_minute, self.per_minute / 60.0)


@lru_cache(maxsize=1)
def get_limiter() -> PublicLookupLimiter:
    cfg = PublicLookupSettings()
    return PublicLookupLimiter(cfg.PUBLIC_LOOKUP_PER_MIN, max_keys=cfg.PUBLIC_LOOKUP_MAX_IPS)


@lru_cache(maxsize=1)
def get_rules_dep() -> RuleSet:
    """Production rules only; tests override this to supply the synthetic seed."""
    return default_rules()


def _lookup_catalog(raw: str) -> list[PublicPart]:
    from store.public_lookup import lookup, public_session

    from ..db import get_engine
    with public_session(get_engine()) as s:
        return lookup(s, raw)


def get_catalog_lookup() -> Callable[[str], list[PublicPart]]:
    return _lookup_catalog


# --------------------------------------------------------------------------- response


class SourceOut(BaseModel):
    url: str
    quote: str | None = None  # the catalog does not store quotes yet (see docs/runbooks/public-lookup.md)


class CitationOut(BaseModel):
    rule_id: str
    source_url: str
    quote: str
    synthetic: bool = False


class VerdictOut(BaseModel):
    label: Literal["Rule verdict"] = "Rule verdict"
    result: Literal["compatible", "not_compatible", "needs_review"]
    reasons: list[str]
    rule_ids: list[str]
    citations: list[CitationOut]


class LinkOut(BaseModel):
    kind: str
    source_url: str


class ReplacementOut(BaseModel):
    manufacturer: str
    catalog_number: str
    series: str | None
    status: str | None
    status_label: str | None
    link: LinkOut
    verdict: VerdictOut


class PublicPartOut(BaseModel):
    manufacturer: str
    catalog_number: str
    series: str | None
    category: str | None
    description: str | None
    status: str
    status_label: str
    last_time_buy: date | None
    end_of_service: date | None
    last_checked: date
    source: SourceOut
    replacements: list[ReplacementOut]


class PublicLookupOut(BaseModel):
    query: str
    catalog_number: str
    series: str | None
    found: bool
    results: list[PublicPartOut]


# --------------------------------------------------------------------------- route


def normalize_query(raw: str) -> tuple[str, str | None]:
    """Validate and normalize the q parameter. HTTP 422 REQUEST_INVALID when it is not a catalog number."""
    if not raw or len(raw) > MAX_QUERY_LENGTH or not _ALLOWED.fullmatch(raw) or not raw.strip():
        raise HTTPException(422, f"Enter a catalog number: up to {MAX_QUERY_LENGTH} letters, digits, "
                                 "spaces and - / . _ +", headers={"Cache-Control": NO_STORE})
    return normalize_catalog_number(raw)


def _verdict(p: PublicPart, r: PublicReplacement, rules: RuleSet) -> VerdictOut:
    installed = Device(name=p.catalog_number, catalog_number=p.catalog_number, series=p.series,
                       raw_catalog_number=p.catalog_number, vendor=p.manufacturer, firmware=None, parent=None,
                       slot=None, address=None, keying=None)
    candidate = CandidatePart(catalog_number=r.catalog_number, series=r.series, vendor=r.manufacturer)
    v = evaluate_replacement(installed, candidate, rules=rules)
    return VerdictOut(result=v.result, reasons=v.reasons, rule_ids=v.rule_ids,
                      citations=[CitationOut(rule_id=c.rule_id, source_url=c.source_url, quote=c.source_note,
                                             synthetic=c.synthetic) for c in v.citations])


def _part_out(p: PublicPart, rules: RuleSet) -> PublicPartOut:
    return PublicPartOut(
        manufacturer=p.manufacturer, catalog_number=p.catalog_number, series=p.series, category=p.category,
        description=p.description, status=p.status, status_label=STATUS_LABEL.get(p.status, "Unknown"),
        last_time_buy=p.last_time_buy, end_of_service=p.end_of_service, last_checked=p.checked_on,
        source=SourceOut(url=p.source_url),
        replacements=[ReplacementOut(
            manufacturer=r.manufacturer, catalog_number=r.catalog_number, series=r.series, status=r.status,
            status_label=None if r.status is None else STATUS_LABEL.get(r.status, "Unknown"),
            link=LinkOut(kind=r.kind, source_url=r.source_url), verdict=_verdict(p, r, rules))
            for r in p.replacements])


router = APIRouter(tags=["public"])


@router.get(PATH, response_model=PublicLookupOut)
def public_part_lookup(
    request: Request,
    response: Response,
    q: str = Query(..., description="Catalog number, e.g. 1756-L61/B", max_length=200),
    limiter: PublicLookupLimiter = Depends(get_limiter),
    catalog_lookup: Callable[[str], list[PublicPart]] = Depends(get_catalog_lookup),
    rules: RuleSet = Depends(get_rules_dep),
) -> PublicLookupOut:
    """Lifecycle status, cited source and rule-verdict replacements for one catalog number. No login."""
    ip = request.client.host if request.client else "unknown"
    allowed, retry = limiter.take(ip)
    if not allowed:
        raise HTTPException(429, "Too many lookups; try again shortly",
                            headers={"Retry-After": str(max(1, math.ceil(retry))), "Cache-Control": NO_STORE})
    base, series = normalize_query(q)
    query = f"{base}/{series}" if series else base
    parts = catalog_lookup(query)
    log.info("public lookup", extra={"outcome": "hit" if parts else "miss", "catalog_number": query,
                                     "results": len(parts)})
    response.headers["Cache-Control"] = HIT_CACHE if parts else MISS_CACHE
    response.headers["Access-Control-Allow-Origin"] = "*"
    return PublicLookupOut(query=query, catalog_number=base, series=series, found=bool(parts),
                           results=[_part_out(p, rules) for p in parts])
