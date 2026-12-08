"""Where each vendor's lifecycle pages may be fetched from: allowlisted domains + URL templates.

Each vendor entry: ``allowed_domains`` (the vendor's own domains only), ``url_templates`` and
``verified`` (true once someone opened a template URL by hand and saw the product's page).
"""
from __future__ import annotations

import json
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from scripts.catalog_bootstrap.seeds import SEED_DIR, SeedError, SeedPart

SOURCES_FILE = SEED_DIR / "sources.json"


@dataclass(frozen=True)
class VendorSources:
    allowed_domains: list[str]
    url_templates: list[str]
    verified: bool = False


def host_allowed(url: str, allowed_domains: list[str]) -> bool:
    """https only, and the host is an allowlisted domain or one of its subdomains."""
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme.lower() != "https" or not host or parts.username or parts.password:
        return False
    return any(host == d or host.endswith("." + d) for d in (x.lower() for x in allowed_domains))


def load_sources(path: Path = SOURCES_FILE) -> dict[str, VendorSources]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    out: dict[str, VendorSources] = {}
    for vendor, cfg in raw.get("vendors", {}).items():
        v = VendorSources(list(cfg.get("allowed_domains", [])), list(cfg.get("url_templates", [])),
                          cfg.get("verified") is True)
        for t in v.url_templates:
            if not host_allowed(t.format(catalog_number="X"), v.allowed_domains):
                raise SeedError(f"{vendor}: template {t!r} is not https on the vendor's allowlist")
        out[vendor] = v
    return out


def unverified_vendors(sources: dict[str, VendorSources], vendors: Iterable[str]) -> list[str]:
    """Vendors among ``vendors`` that have templates nobody has checked by hand yet."""
    return [v for v in vendors if v in sources and sources[v].url_templates and not sources[v].verified]


def candidate_urls(sources: dict[str, VendorSources], part: SeedPart) -> list[str]:
    cfg = sources.get(part.vendor)
    if cfg is None:
        return []
    quoted = urllib.parse.quote(part.catalog_number, safe="-._")
    return [t.format(catalog_number=quoted) for t in cfg.url_templates]
