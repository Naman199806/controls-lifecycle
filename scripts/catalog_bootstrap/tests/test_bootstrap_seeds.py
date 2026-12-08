"""Seed lists and source allowlist: shape, vendor names, normalization, no off-list domains."""
from __future__ import annotations

import bootstrap_fakes  # noqa: F401  (first: puts the repo root on sys.path)

import pytest

from scripts.catalog_bootstrap import seeds, sources
from scripts.catalog_bootstrap.seeds import SeedError, SeedPart


PLC_VENDORS = {"Rockwell Automation", "Siemens", "Mitsubishi Electric"}
EQUIPMENT_VENDORS = {
    "Atlas Copco", "Kaeser Kompressoren", "Ingersoll Rand", "FANUC", "ABB", "Yaskawa Electric", "KUKA",
    "Keyence", "SICK", "Cognex", "Festo", "SMC", "SEW-Eurodrive", "Danfoss", "Mitutoyo", "Fluke", "Zeiss",
    "Desoutter", "Haas Automation", "Yamazaki Mazak", "Parker Hannifin"}


def test_shipped_seed_lists_cover_the_brief():
    parts = seeds.load_seeds()
    by_vendor = {}
    for p in parts:
        by_vendor.setdefault(p.vendor, set()).add(p.family)
    assert set(by_vendor) == PLC_VENDORS | EQUIPMENT_VENDORS
    assert {"ControlLogix", "CompactLogix", "SLC 500", "PLC-5", "PanelView", "PowerFlex"} <= by_vendor[
        "Rockwell Automation"]
    assert {"S7-300", "S7-400", "S7-1200", "S7-1500", "ET200"} <= by_vendor["Siemens"]
    assert {"MELSEC Q", "MELSEC L", "MELSEC iQ-R", "MELSEC FX"} <= by_vendor["Mitsubishi Electric"]
    assert len({p.key for p in parts}) == len(parts)


def test_equipment_seeds_are_roughly_300_with_taxonomy_categories():
    parts = seeds.load_seeds()
    categories = seeds.part_categories()
    equipment = [p for p in parts if p.vendor in EQUIPMENT_VENDORS]
    assert 280 <= len(equipment) <= 450
    for p in equipment:
        assert p.category in categories, p
        assert p.family, p
    per_vendor = {}
    for p in equipment:
        per_vendor[p.vendor] = per_vendor.get(p.vendor, 0) + 1
    assert min(per_vendor.values()) >= 8, per_vendor
    cats = {(p.vendor, p.category) for p in parts}
    for want in [("Atlas Copco", "equipment"), ("Atlas Copco", "tool"), ("Kaeser Kompressoren", "equipment"),
                 ("FANUC", "equipment"), ("KUKA", "equipment"), ("Keyence", "sensor"), ("Cognex", "sensor"),
                 ("Festo", "pneumatic"), ("SMC", "pneumatic"), ("SEW-Eurodrive", "drive"), ("Danfoss", "drive"),
                 ("Yaskawa Electric", "drive"), ("Yaskawa Electric", "equipment"), ("Mitutoyo", "instrument"),
                 ("Fluke", "instrument"), ("Zeiss", "instrument"), ("Desoutter", "tool"),
                 ("Haas Automation", "equipment"), ("Yamazaki Mazak", "equipment"),
                 ("Parker Hannifin", "hydraulic"), ("Rockwell Automation", "drive")]:
        assert want in cats, want


def test_part_categories_come_from_the_taxonomy():
    cats = seeds.part_categories()
    assert {"cpu", "drive", "sensor", "pneumatic", "hydraulic", "instrument", "tool", "equipment"} <= cats


def test_new_format_rows_and_category_checks(tmp_path):
    head = "vendor,model_or_catalog_number,category,family\n"
    (tmp_path / "a.csv").write_text(head + "Atlas Copco,GA 37 VSD+,equipment,GA VSD+\n"
                                    "Atlas Copco,ga37vsd+,equipment,GA VSD+\n"
                                    "Festo,DSBC-32-100-PPVA-N3,pneumatic,DSBC\n")
    parts = seeds.load_seeds(tmp_path)
    assert parts == [SeedPart("Atlas Copco", "GA37VSD+", "GA VSD+", "equipment"),
                     SeedPart("Festo", "DSBC-32-100-PPVA-N3", "DSBC", "pneumatic")]
    for bad in ("Festo,DSBC-32,valve,DSBC\n", "Festo,DSBC-32,,DSBC\n"):
        (tmp_path / "a.csv").write_text(head + bad)
        with pytest.raises(SeedError, match="category"):
            seeds.load_seeds(tmp_path)


def test_legacy_three_column_lists_still_load(tmp_path):
    (tmp_path / "a.csv").write_text("vendor,catalog_number,family\nSiemens,6ES7315-2AH14-0AB0,S7-300\n")
    assert seeds.load_seeds(tmp_path) == [SeedPart("Siemens", "6ES7315-2AH14-0AB0", "S7-300", "")]


def test_catalog_numbers_are_normalized_bases():
    from parser import normalize_catalog_number

    for p in seeds.load_seeds():
        assert normalize_catalog_number(p.catalog_number)[0] == p.catalog_number


def test_vendor_filter_accepts_full_names_and_slugs():
    assert seeds.resolve_vendors(["siemens"]) == ["Siemens"]
    assert seeds.resolve_vendors(["Rockwell Automation", "mitsubishi"]) == [
        "Rockwell Automation", "Mitsubishi Electric"]
    assert seeds.resolve_vendors(None) == list(seeds.VENDORS)
    assert seeds.resolve_vendors(["fanuc", "sew", "Yaskawa Electric", "atlas-copco"]) == [
        "FANUC", "SEW-Eurodrive", "Yaskawa Electric", "Atlas Copco"]
    assert seeds.resolve_vendors(["mazak", "haas", "kaeser", "parker"]) == [
        "Yamazaki Mazak", "Haas Automation", "Kaeser Kompressoren", "Parker Hannifin"]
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
        assert v.url_templates and v.allowed_domains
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


def test_every_shipped_allowlist_is_the_vendors_own_domain():
    cfg = sources.load_sources()
    expect = {"Atlas Copco": "atlascopco.com", "Kaeser Kompressoren": "kaeser.com", "FANUC": "fanuc",
              "ABB": "abb.com", "KUKA": "kuka.com", "Keyence": "keyence", "SICK": "sick.com",
              "Cognex": "cognex.com", "Festo": "festo.com", "SMC": "smc", "SEW-Eurodrive": "sew-eurodrive",
              "Danfoss": "danfoss.com", "Mitutoyo": "mitutoyo", "Fluke": "fluke.com", "Zeiss": "zeiss",
              "Desoutter": "desouttertools.com", "Haas Automation": "haascnc.com", "Yamazaki Mazak": "mazak",
              "Parker Hannifin": "parker.com", "Ingersoll Rand": "ingersollrand.com",
              "Yaskawa Electric": "yaskawa"}
    for vendor, fragment in expect.items():
        assert all(fragment in d for d in cfg[vendor].allowed_domains), vendor
    no_wildcards = [d for v in cfg.values() for d in v.allowed_domains if "*" in d or "/" in d]
    assert no_wildcards == []


def test_unverified_templates_are_flagged(tmp_path):
    f = tmp_path / "s.json"
    f.write_text('{"vendors": {"Festo": {"allowed_domains": ["festo.com"], "verified": true, '
                 '"url_templates": ["https://www.festo.com/x/{catalog_number}"]}, '
                 '"SMC": {"allowed_domains": ["smcusa.com"], '
                 '"url_templates": ["https://www.smcusa.com/x/{catalog_number}"]}}}')
    cfg = sources.load_sources(f)
    assert cfg["Festo"].verified is True and cfg["SMC"].verified is False
    assert sources.unverified_vendors(cfg, ["Festo", "SMC", "Siemens"]) == ["SMC"]
