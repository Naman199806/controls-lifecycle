"""Seed lists and source allowlist: shape, vendor names, normalization, no off-list domains."""
from __future__ import annotations

import bootstrap_fakes  # noqa: F401  (first: puts the repo root on sys.path)

import pytest

from scripts.catalog_bootstrap import seeds, sources
from scripts.catalog_bootstrap.seeds import SeedError, SeedPart


def test_shipped_seed_lists_cover_the_brief():
    parts = seeds.load_seeds()
    assert 300 <= len(parts) <= 450
    by_vendor = {}
    for p in parts:
        by_vendor.setdefault(p.vendor, set()).add(p.family)
    assert set(by_vendor) == {"Rockwell Automation", "Siemens", "Mitsubishi Electric"}
    assert {"ControlLogix", "CompactLogix", "SLC 500", "PLC-5", "PanelView", "PowerFlex"} <= by_vendor[
        "Rockwell Automation"]
    assert {"S7-300", "S7-400", "S7-1200", "S7-1500", "ET200"} <= by_vendor["Siemens"]
    assert {"MELSEC Q", "MELSEC L", "MELSEC iQ-R", "MELSEC FX"} <= by_vendor["Mitsubishi Electric"]
    assert len({p.key for p in parts}) == len(parts)


def test_catalog_numbers_are_normalized_bases():
    from parser import normalize_catalog_number

    for p in seeds.load_seeds():
        assert normalize_catalog_number(p.catalog_number)[0] == p.catalog_number


def test_vendor_filter_accepts_full_names_and_slugs():
    assert seeds.resolve_vendors(["siemens"]) == ["Siemens"]
    assert seeds.resolve_vendors(["Rockwell Automation", "mitsubishi"]) == [
        "Rockwell Automation", "Mitsubishi Electric"]
    assert seeds.resolve_vendors(None) == list(seeds.VENDORS)
    with pytest.raises(SeedError):
        seeds.resolve_vendors(["Allen-Bradley"])
    only = seeds.load_seeds(vendors=["Siemens"])
    assert only and {p.vendor for p in only} == {"Siemens"}


def test_bad_rows_are_refused(tmp_path):
    (tmp_path / "x.csv").write_text("vendor,catalog_number,family\nAB,1756-L61,ControlLogix\n")
    with pytest.raises(SeedError, match="vendor"):
        seeds.load_seeds(tmp_path)
    (tmp_path / "x.csv").write_text("vendor,catalog_number,family\nSiemens,,S7-300\n")
    with pytest.raises(SeedError, match="catalog_number"):
        seeds.load_seeds(tmp_path)
    (tmp_path / "x.csv").write_text("vendor,part\nSiemens,x\n")
    with pytest.raises(SeedError, match="columns"):
        seeds.load_seeds(tmp_path)


def test_duplicates_collapse_after_normalization(tmp_path):
    (tmp_path / "a.csv").write_text(
        "vendor,catalog_number,family\n"
        "Rockwell Automation,1756-L61/B,ControlLogix\n"
        "Rockwell Automation,1756-l61,ControlLogix\n"
        "Siemens,6ES7 315-2AH14-0AB0,S7-300\n")
    parts = seeds.load_seeds(tmp_path)
    assert parts == [SeedPart("Rockwell Automation", "1756-L61", "ControlLogix"),
                     SeedPart("Siemens", "6ES7315-2AH14-0AB0", "S7-300")]


def test_shipped_sources_are_https_on_allowlisted_domains():
    cfg = sources.load_sources()
    assert set(cfg) == set(seeds.VENDORS)
    for vendor, v in cfg.items():
        assert v.url_templates
        for t in v.url_templates:
            url = t.format(catalog_number="X")
            assert url.startswith("https://") and sources.host_allowed(url, v.allowed_domains)


def test_candidate_urls_encode_the_catalog_number():
    cfg = sources.load_sources()
    urls = sources.candidate_urls(cfg, SeedPart("Mitsubishi Electric", "FX3U-32MR/ES", "MELSEC FX"))
    assert urls and "FX3U-32MR%2FES" in urls[0]


@pytest.mark.parametrize("url,ok", [
    ("https://www.rockwellautomation.com/x", True),
    ("https://rockwellautomation.com/x", True),
    ("https://evilrockwellautomation.com/x", False),
    ("https://rockwellautomation.com.evil.test/x", False),
    ("http://www.rockwellautomation.com/x", False),
    ("https://user@rockwellautomation.com@evil.test/x", False),
])
def test_host_allowed(url, ok):
    assert sources.host_allowed(url, ["rockwellautomation.com"]) is ok


def test_sources_refuse_templates_off_the_allowlist(tmp_path):
    bad = tmp_path / "s.json"
    bad.write_text('{"vendors": {"Siemens": {"allowed_domains": ["siemens.com"], '
                   '"url_templates": ["https://example.test/{catalog_number}"]}}}')
    with pytest.raises(SeedError, match="allowlist"):
        sources.load_sources(bad)
