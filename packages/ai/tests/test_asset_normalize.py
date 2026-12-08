"""AI asset normalisation (brief 64) on FakeLLM: proposals, evidence, post-checks, batching, caps."""
from __future__ import annotations

import json

import pytest

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.asset_normalize import (
    FEATURE, MAX_ITEMS, AssetText, NormalizeResult, normalize_assets,
)


def reply(items, model="fake-1", tokens=(100, 50)) -> LLMResponse:
    return LLMResponse(text=json.dumps({"items": items}), usage=Usage(*tokens), model=model)


def item(key, manufacturer="Atlas Copco", model="GA37", category="compressor", confidence=0.9, notes=None):
    return {"key": key, "manufacturer": manufacturer, "model": model, "category": category,
            "confidence": confidence, "notes": notes}


def test_proposes_full_vendor_model_and_category_with_input_as_evidence():
    llm = FakeLLM([reply([item("CMP-002", manufacturer="ATLAS COPCO")])])
    res = normalize_assets(llm, [AssetText("CMP-002", "description: ATLAS GA37 COMP #2")])
    assert isinstance(res, NormalizeResult) and len(res.proposals) == 1
    p = res.proposals[0]
    assert (p.key, p.manufacturer, p.model, p.category) == ("CMP-002", "Atlas Copco", "GA37", "compressor")
    assert p.confidence == pytest.approx(0.9) and p.evidence == "description: ATLAS GA37 COMP #2"
    assert not p.warnings
    # the input text is sent; a person decides later
    sent = llm.calls[0]["messages"][0].text
    assert "ATLAS GA37 COMP #2" in sent and "CMP-002" in sent
    assert "never" in llm.calls[0]["system"].lower()
    assert res.calls[0].feature == FEATURE and res.calls[0].input_tokens == 100 and res.calls[0].model == "fake-1"


def test_model_not_in_the_text_is_capped_and_flagged():
    llm = FakeLLM([reply([item("A", model="GA75 VSD", confidence=0.95)])])
    p = normalize_assets(llm, [AssetText("A", "ATLAS GA37 COMP #2")]).proposals[0]
    assert p.confidence <= 0.4 and any("not in the source text" in w for w in p.warnings)


def test_model_matching_ignores_case_and_punctuation():
    llm = FakeLLM([reply([item("A", model="IV3-500CA")])])
    p = normalize_assets(llm, [AssetText("A", "KEYENCE IV3 500CA SENSOR STN4")]).proposals[0]
    assert not p.warnings and p.confidence == pytest.approx(0.9)


def test_unknown_category_becomes_other_with_low_confidence():
    llm = FakeLLM([reply([item("A", category="spaceship")])])
    p = normalize_assets(llm, [AssetText("A", "ATLAS GA37")]).proposals[0]
    assert p.category == "other" and p.confidence <= 0.4 and any("category" in w for w in p.warnings)


def test_unrecognised_manufacturer_kept_but_flagged():
    llm = FakeLLM([reply([item("A", manufacturer="Acme Widgets")])])
    p = normalize_assets(llm, [AssetText("A", "Acme GA37 thing")]).proposals[0]
    assert p.manufacturer == "Acme Widgets" and p.confidence <= 0.6
    assert any("not a known vendor" in w for w in p.warnings)


def test_null_fields_and_confidence_clamped():
    llm = FakeLLM([reply([item("A", manufacturer=None, model=None, category=None, confidence=7)])])
    p = normalize_assets(llm, [AssetText("A", "thing")]).proposals[0]
    assert p.manufacturer is None and p.model is None and p.category == "other" and p.confidence <= 0.4


def test_unknown_keys_dropped_and_missing_keys_reported():
    llm = FakeLLM([reply([item("ZZZ"), item("A")])])
    res = normalize_assets(llm, [AssetText("A", "ATLAS GA37"), AssetText("B", "mystery GA37")])
    assert [p.key for p in res.proposals] == ["A"] and res.unanswered == ["B"]


def test_batches_and_cap():
    texts = [AssetText(f"K{i}", f"thing GA37 {i}") for i in range(7)]
    llm = FakeLLM([reply([item(f"K{i}") for i in range(0, 3)]), reply([item(f"K{i}") for i in range(3, 5)])])
    res = normalize_assets(llm, texts, batch_size=3, max_items=5)
    assert len(llm.calls) == 2 and [p.key for p in res.proposals] == [f"K{i}" for i in range(5)]
    assert res.skipped == ["K5", "K6"] and len(res.calls) == 2
    assert MAX_ITEMS <= 500


def test_one_repair_then_batch_failure_is_reported_not_raised():
    bad = LLMResponse(text="not json", usage=Usage(10, 5), model="fake-1")
    llm = FakeLLM([bad, bad, reply([item("B")])])
    res = normalize_assets(llm, [AssetText("A", "x GA37"), AssetText("B", "y GA37")], batch_size=1)
    assert [p.key for p in res.proposals] == ["B"] and res.failed == ["A"]
    assert len(res.calls) == 2 and res.calls[0].input_tokens == 20   # both attempts counted


def test_empty_input_makes_no_call():
    llm = FakeLLM([])
    assert normalize_assets(llm, []).proposals == [] and llm.calls == []


def test_input_text_is_capped():
    llm = FakeLLM([reply([item("A")])])
    normalize_assets(llm, [AssetText("A", "GA37 " + "x" * 5000)])
    assert len(llm.calls[0]["messages"][0].text) < 2000


def test_never_claims_compatibility():
    llm = FakeLLM([reply([item("A", notes="Compatible and safe to install as a replacement")])])
    p = normalize_assets(llm, [AssetText("A", "ATLAS GA37")]).proposals[0]
    assert p.notes is None and any("removed" in w for w in p.warnings)
