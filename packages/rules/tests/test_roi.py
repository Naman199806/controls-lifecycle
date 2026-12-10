"""Brief 134: the downtime cost and ROI calculator (rules.roi). Deterministic, no I/O."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from rules import pricing, roi

ROOT = Path(__file__).resolve().parents[3]
VECTOR_FILES = [ROOT / "apps" / "landing" / "tests" / "fixtures" / "roi_vectors.json",
                ROOT / "apps" / "web" / "features" / "roi" / "roi-vectors.json"]


def base(**kw):
    args = dict(industry="custom", cost_per_hour=10_000, stops_per_month=20, minutes_to_fix=30,
                repeat_share_pct=40, lines=2)
    args.update(kw)
    return roi.RoiInputs(**args)


def test_worked_example_numbers():
    r = roi.calculate(base())
    # 20 stops x 12 months x 2 lines = 480 stops a year; x 30 min = 240 hours; x $10,000
    assert r.stops_per_year == 480
    assert r.downtime_hours_today == 240
    assert r.downtime_cost_today == 2_400_000
    # repeat stops cut 25% of the 40% that repeat: 480 x (1 - 0.4 x 0.25) = 432 stops; 30 min x 0.8 = 24 min
    assert r.stops_after == 432
    assert r.minutes_to_fix_after == 24
    assert r.downtime_hours_after == pytest.approx(172.8)
    assert r.hours_saved == pytest.approx(67.2)
    assert r.saving_per_year == 672_000
    assert r.price_per_year == pricing.line_price(2) == 9_000
    # 9,000 / (672,000 / 52) = 0.696 weeks, rounded up to one decimal
    assert r.payback_weeks == 0.7


def test_formulas_show_the_numbers_filled_in():
    r = roi.calculate(base())
    text = " ".join(f.filled for f in r.formulas)
    assert "$2,400,000" in text and "$672,000" in text and "$9,000" in text
    assert {f.key for f in r.formulas} >= {"downtime_cost_today", "saving_per_year", "payback_weeks"}


def test_effects_are_labelled_assumptions_never_results():
    r = roi.calculate(base())
    labels = {a.key: a for a in r.assumptions}
    assert labels["fix_time_reduction_pct"].value == 20 and labels["repeat_reduction_pct"].value == 25
    for a in r.assumptions:
        assert a.label == "assumption, adjust to your plant"
    blob = json.dumps(r.model_dump(mode="json")).lower()
    for banned in ("guarantee", "up to ", "proven", "will save"):
        assert banned not in blob.replace("no guarantee", "").replace("not a guarantee", ""), banned


def test_sensitivity_at_half_the_effects():
    r = roi.calculate(base())
    s = r.sensitivity
    assert s.fix_time_reduction_pct == 10 and s.repeat_reduction_pct == 12.5
    # 480 x (1 - 0.4 x 0.125) = 456 stops x 27 min = 205.2 h; saved 34.8 h x $10,000
    assert s.saving_per_year == 348_000
    assert s.payback_weeks == 1.4                     # 9,000 / (348,000/52) = 1.345 -> 1.4
    assert s.text.startswith("At half these effects")
    assert "$348,000" in s.text


def test_industry_default_cost_is_cited_and_tied_to_its_industry():
    auto = roi.calculate(base(industry="automotive", cost_per_hour=None))
    assert auto.cost_per_hour == 2_300_000
    assert auto.cost_source.source_id == "siemens-tcod-2024" and auto.cost_source.url.startswith("https://")
    assert "2024" in auto.cost_source.citation and "Automotive" in auto.cost_source.citation
    fmcg = roi.calculate(base(industry="fmcg", cost_per_hour=None))
    assert fmcg.cost_per_hour == 36_000 and fmcg.cost_source.source_id == "siemens-tcod-2024-fmcg"
    ind = roi.calculate(base(industry="industrial", cost_per_hour=None))
    assert ind.cost_per_hour == 10_000 and ind.cost_source.source_id == "abb-value-of-reliability"


def test_own_cost_overrides_the_industry_default():
    r = roi.calculate(base(industry="automotive", cost_per_hour=50_000))
    assert r.cost_per_hour == 50_000
    assert r.cost_source.source_id == "plant" and r.cost_source.url is None


def test_custom_industry_needs_a_cost():
    with pytest.raises(roi.RoiInputError) as e:
        roi.calculate(base(industry="custom", cost_per_hour=None))
    assert e.value.field == "cost_per_hour"


@pytest.mark.parametrize("field,value", [
    ("stops_per_month", -1), ("minutes_to_fix", -5), ("repeat_share_pct", 101), ("lines", 0), ("lines", 201),
    ("fix_time_reduction_pct", 100.5), ("repeat_reduction_pct", -1), ("cost_per_hour", -10),
    ("industry", "aerospace"), ("stops_per_month", float("nan")),
])
def test_bad_inputs_name_their_field(field, value):
    with pytest.raises(roi.RoiInputError) as e:
        roi.calculate(base(**{field: value}))
    assert e.value.field == field


def test_no_saving_gives_no_payback():
    r = roi.calculate(base(fix_time_reduction_pct=0, repeat_reduction_pct=0))
    assert r.saving_per_year == 0 and r.payback_weeks is None
    assert "no payback" in r.payback_text.lower()


def test_zero_stops_gives_no_cost():
    r = roi.calculate(base(stops_per_month=0))
    assert r.downtime_cost_today == 0 and r.payback_weeks is None


def test_price_is_the_per_line_price_from_the_price_book():
    for n in (1, 3, 10):
        assert roi.calculate(base(lines=n)).price_per_year == pricing.line_price(n)
    r = roi.calculate(base())
    assert r.price_plan == "line" and "pilot" in r.price_note.lower()


def test_benchmarks_list_every_industry_with_its_source():
    b = roi.benchmarks()
    keys = [i.key for i in b.industries]
    assert keys == ["industrial", "fmcg", "automotive", "custom"]
    for i in b.industries:
        if i.key != "custom":
            assert i.cost_per_hour and i.source.url and i.source.citation
    assert b.defaults.fix_time_reduction_pct == 20 and b.defaults.repeat_reduction_pct == 25


def test_benchmarks_match_data_benchmarks_sources_yml():
    import yaml

    data = yaml.safe_load((ROOT / "data" / "benchmarks" / "sources.yml").read_text(encoding="utf-8"))
    by_id = {s["id"]: s for s in data["sources"]}
    for src in roi.SOURCES.values():
        assert src.source_id in by_id, src.source_id
        assert by_id[src.source_id]["url"] == src.url


def test_same_inputs_same_answer():
    assert roi.calculate(base()) == roi.calculate(base())


def test_golden_vectors_for_the_web_and_landing_mirrors():
    """The landing page and the app's offline mode mirror this module; both check these vectors."""
    for path in VECTOR_FILES:
        vectors = json.loads(path.read_text(encoding="utf-8"))
        assert vectors == roi.golden_vectors(), f"{path} is stale: regenerate with python -m rules.roi"
