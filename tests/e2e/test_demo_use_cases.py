"""E2E (brief 133): five demo use cases grounded in public data.

The public benchmark file loads and validates, every use case cites only sources that exist and
fit the demo line's industry, and the Racklore numbers (minutes, dollars, OEE, payback) come from
fixed calculators on the seed's own machine settings, labelled "demo scenario on sample data".
Pure: no database, no network, no LLM.
"""
from __future__ import annotations

import importlib.util
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("seed_demo_133", ROOT / "scripts" / "seed_demo.py")
seed_demo = importlib.util.module_from_spec(_spec)
sys.modules["seed_demo_133"] = seed_demo
_spec.loader.exec_module(seed_demo)

GOOD = """\
version: 1
sources:
  - id: a
    figure: "Figure A."
    industry: all
    publisher: Pub
    title: "T"
    year: 2024
    url: https://example.com/a
    accessed: 2026-12-09
"""


def _write(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "sources.yml"
    p.write_text(body, encoding="utf-8")
    return p


# ---- the loader ----

def test_real_sources_file_loads_with_every_brief_figure():
    b = seed_demo.load_benchmarks()
    assert set(b) == {
        "siemens-tcod-2024", "siemens-tcod-2024-automotive", "siemens-tcod-2024-fmcg",
        "abb-value-of-reliability", "copia-code-downtime", "servicemax-user-error",
        "rockwell-1756-enbt", "deloitte-mi-workforce-2024",
    }
    for s in b.values():
        assert s.url.startswith("https://"), s.id
        assert isinstance(s.accessed, date) and isinstance(s.year, int)
        assert s.year <= s.accessed.year
    # Figures are quoted, not rounded up.
    assert "$1.4 trillion" in b["siemens-tcod-2024"].figure and "11%" in b["siemens-tcod-2024"].figure
    assert "$2.3 million" in b["siemens-tcod-2024-automotive"].figure
    assert "$36,000" in b["siemens-tcod-2024-fmcg"].figure
    assert "$10,000 to $500,000" in b["abb-value-of-reliability"].figure
    assert "23%" in b["servicemax-user-error"].figure
    assert "3.8 million" in b["deloitte-mi-workforce-2024"].figure and "1.9 million" in b["deloitte-mi-workforce-2024"].figure
    assert "1756-EN2T" in b["rockwell-1756-enbt"].figure
    assert b["siemens-tcod-2024-automotive"].industry == "automotive"
    assert b["siemens-tcod-2024-fmcg"].industry == "fmcg"


def test_loader_reads_a_minimal_file(tmp_path):
    b = seed_demo.load_benchmarks(_write(tmp_path, GOOD))
    assert b["a"].publisher == "Pub" and b["a"].accessed == date(2026, 12, 9)


@pytest.mark.parametrize("bad, why", [
    (GOOD.replace("    url: https://example.com/a\n", ""), "url"),
    (GOOD.replace("https://example.com/a", "http://example.com/a"), "https"),
    (GOOD.replace("industry: all", "industry: pharma"), "industry"),
    (GOOD.replace("year: 2024", "year: 2030"), "year"),
    (GOOD.replace("accessed: 2026-12-09", "accessed: soon"), "accessed"),
    (GOOD + GOOD.split("sources:\n")[1], "duplicate"),
    ("version: 1\nsources: []\n", "empty"),
    ("- not a mapping\n", "mapping"),
])
def test_loader_rejects_bad_files(tmp_path, bad, why):
    with pytest.raises(seed_demo.BenchmarkError) as e:
        seed_demo.load_benchmarks(_write(tmp_path, bad))
    assert why in str(e.value).lower()


# ---- the five use cases ----

def test_five_use_cases_cite_existing_sources_for_the_demo_industry():
    b = seed_demo.load_benchmarks()
    assert [u.id for u in seed_demo.USE_CASES] == [
        "night-shift-filler-stop", "discontinued-ethernet-bridge", "unapproved-plc-change",
        "retrofit-proves-itself", "new-tech-expert-retired"]
    seed_demo.check_use_cases(b)  # raises on a missing id or an off-industry figure
    cited = {s for u in seed_demo.USE_CASES for s in u.sources}
    assert "siemens-tcod-2024-automotive" not in cited  # a bottling line never quotes the automotive figure
    assert {"copia-code-downtime", "rockwell-1756-enbt", "deloitte-mi-workforce-2024"} <= cited


def test_off_industry_citation_is_refused():
    b = seed_demo.load_benchmarks()
    bad = seed_demo.USE_CASES[0].__class__(**{**seed_demo.USE_CASES[0].__dict__,
                                             "sources": ("siemens-tcod-2024-automotive",)})
    with pytest.raises(seed_demo.BenchmarkError, match="industry"):
        seed_demo.check_use_cases(b, [bad])
    ghost = seed_demo.USE_CASES[0].__class__(**{**seed_demo.USE_CASES[0].__dict__, "sources": ("nope",)})
    with pytest.raises(seed_demo.BenchmarkError, match="unknown"):
        seed_demo.check_use_cases(b, [ghost])


def test_results_use_the_plants_own_cost_and_label_every_number():
    """Brief 150: the numbers come from the one demo story's stops and the plant's own cost of downtime."""
    cost = seed_demo.COST_PER_HOUR
    assert cost == 21600
    results = seed_demo.use_case_results(cost)
    by_id = {r["id"]: r for r in results}
    assert len(results) == 5
    for r in results:
        assert r["numbers"], r["id"]
        assert seed_demo.STORY["pilot"]["start"] <= r["date"][:10] <= seed_demo.STORY["pilot"]["end"], r["id"]
        for n in r["numbers"]:
            assert n["source"] == seed_demo.DEMO_LABEL or n["source"] in seed_demo.load_benchmarks(), n

    night = {n["key"]: n["value"] for n in by_id["night-shift-filler-stop"]["numbers"]}
    assert night == {"minutes_with": 45, "minutes_before": 102.5, "minutes_saved": 57.5, "dollars_saved": 20700}

    enbt = {n["key"]: n for n in by_id["discontinued-ethernet-bridge"]["numbers"]}
    assert enbt["discontinued_on"]["value"] == "2021-12-31"
    assert enbt["discontinued_on"]["source"] == "rockwell-1756-enbt"
    assert enbt["on_shelf"]["value"] == 0 and enbt["exposure_dollars"]["value"] == 172800

    retro = {n["key"]: n["value"] for n in by_id["retrofit-proves-itself"]["numbers"]}
    assert retro == {"head4_before": 3, "head4_before_minutes": 230, "head4_after": 0,
                     "downtime_cost_before": 82800, "part_cost": 310}

    new = {n["key"]: n["value"] for n in by_id["new-tech-expert-retired"]["numbers"]}
    assert new["minutes_with"] == 40 and new["minutes_saved"] == 62.5 and new["cited_sources"] == 2


def test_baseline_mean_is_the_same_fault_before_the_pilot():
    assert seed_demo.baseline_mean("Filler", "F201") == 102.5   # (95 + 110 + 100 + 105) / 4
    with pytest.raises(ValueError):
        seed_demo.baseline_mean("Filler", "NOPE")


def test_enbt_scenario_matches_the_parsed_filler():
    """The discontinued bridge in story 2 is really installed in the story's filler (real L5X parser) and the
    storeroom (real importer) has none on the shelf."""
    data = seed_demo.load_demo_data()
    filler = next(m for specs in data.machines.values() for m in specs if m[0] == "Filler")
    assert any(d.catalog_number == "1756-ENBT" for d in filler[3])
    assert [i.qty_on_hand for i in data.items if i.catalog_number == "1756-ENBT"] == [0]


def test_talk_track_covers_every_story():
    doc = (ROOT / "docs" / "demo" / "use-cases.md").read_text(encoding="utf-8")
    for u in seed_demo.USE_CASES:
        assert u.title in doc, u.title
    assert seed_demo.DEMO_LABEL in doc
