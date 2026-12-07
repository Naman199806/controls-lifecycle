import json

import pytest
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse
from ai.features.nameplate import (
    NameplateExtractionError, NameplateInputError, NameplateProposal, extract_nameplate,
)

from nameplate_helpers import FIXTURES, make_png, reply

PNG = make_png(["Allen-Bradley", "1756-IB16/A"])


def fake(*texts):
    return FakeLLM([LLMResponse(text=t) for t in texts])


def test_clean_allen_bradley_card():
    llm = fake(reply(
        manufacturer="Allen-Bradley", catalog_number="1756-IB16/A", product_type="plc_module",
        serial_number="6034AB", firmware="3.1", voltage="10-31V DC",
        field_confidence={"manufacturer": 0.99, "catalog_number": 0.98},
        overall_confidence=0.95))
    p = extract_nameplate(llm, PNG, "image/png")
    assert isinstance(p, NameplateProposal)
    assert p.manufacturer == "Rockwell Automation"
    assert p.catalog_number == "1756-IB16/A"
    assert p.catalog_number_normalized == "1756-IB16" and p.series == "A"
    assert p.product_type == "plc_module"
    assert p.overall_confidence == pytest.approx(0.95)
    assert p.warnings == []
    assert len(llm.calls) == 1
    assert llm.calls[0]["messages"][0].images[0].media_type == "image/png"


def test_siemens_s7_1500_module():
    llm = fake(reply(
        manufacturer="Siemens", catalog_number="6ES7 511-1AK02-0AB0", product_type="plc_module",
        firmware="V2.9", field_confidence={"catalog_number": 0.9}, overall_confidence=0.9))
    p = extract_nameplate(llm, PNG, "image/png")
    assert p.manufacturer == "Siemens"
    assert p.catalog_number_normalized == "6ES7511-1AK02-0AB0"
    assert p.warnings == []


def test_blurry_label_nulls_and_low_confidence():
    llm = fake(reply(unreadable_fields=["catalog_number", "serial_number"],
                     overall_confidence=0.1, notes="too blurry"))
    p = extract_nameplate(llm, make_png(["x"], blur=True), "image/png")
    assert p.catalog_number is None and p.catalog_number_normalized is None
    assert p.overall_confidence <= 0.2
    assert "catalog_number" in p.unreadable_fields


def test_manufacturer_prefix_conflict_flagged_and_downgraded():
    llm = fake(reply(manufacturer="Siemens", catalog_number="1756-L61/B",
                     field_confidence={"manufacturer": 0.9, "catalog_number": 0.9},
                     overall_confidence=0.9))
    p = extract_nameplate(llm, PNG, "image/png")
    assert any("manufacturer" in w.lower() and "1756-" in w for w in p.warnings)
    assert p.overall_confidence <= 0.4
    assert p.field_confidence["manufacturer"] <= 0.3
    assert p.field_confidence["catalog_number"] <= 0.3


def test_impossible_characters_rejected():
    llm = fake(reply(manufacturer="Rockwell Automation", catalog_number="1756-<IB16>?",
                     field_confidence={"catalog_number": 0.9}, overall_confidence=0.8))
    p = extract_nameplate(llm, PNG, "image/png")
    assert p.catalog_number is None and p.catalog_number_normalized is None
    assert "catalog_number" in p.unreadable_fields
    assert p.overall_confidence <= 0.4
    assert p.warnings


def test_malformed_json_retries_once_then_succeeds():
    llm = fake("not json {", reply(manufacturer="Siemens", overall_confidence=0.5))
    p = extract_nameplate(llm, PNG, "image/png")
    assert p.manufacturer == "Siemens" and len(llm.calls) == 2


def test_malformed_json_twice_raises():
    llm = fake("nope", "```still nope```")
    with pytest.raises(NameplateExtractionError):
        extract_nameplate(llm, PNG, "image/png")
    assert len(llm.calls) == 2


def test_schema_invalid_counts_as_malformed():
    llm = fake(json.dumps({"product_type": "toaster"}), json.dumps({"product_type": "toaster"}))
    with pytest.raises(NameplateExtractionError):
        extract_nameplate(llm, PNG, "image/png")


def test_fenced_json_accepted():
    llm = fake("```json\n" + reply(manufacturer="Siemens") + "\n```")
    assert extract_nameplate(llm, PNG, "image/png").manufacturer == "Siemens"


def test_input_validation():
    llm = fake()
    with pytest.raises(NameplateInputError):
        extract_nameplate(llm, PNG, "image/gif")
    with pytest.raises(NameplateInputError):
        extract_nameplate(llm, b"x" * (10 * 1024 * 1024 + 1), "image/png")
    with pytest.raises(NameplateInputError):
        extract_nameplate(llm, b"", "image/png")
    assert llm.calls == []


def test_prompt_rules_and_hint():
    llm = fake(reply())
    extract_nameplate(llm, PNG, "image/png", hint="servo press controller")
    system = llm.calls[0]["system"].lower()
    assert "never guess" in system and "null" in system
    assert "compatib" in system and "safe to install" in system
    assert "servo press controller" in llm.calls[0]["messages"][0].text


def test_golden_set_shape():
    rows = [json.loads(l) for l in (FIXTURES.parent.parent / "evals" / "nameplate_golden.jsonl")
            .read_text().splitlines() if l.strip()]
    assert len(rows) == 30
    for r in rows:
        assert "expected" in r and "image" in r.get("input", r)
        assert "catalog_number" in r["expected"]
