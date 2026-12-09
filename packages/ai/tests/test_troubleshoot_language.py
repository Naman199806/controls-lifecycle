"""Answer language for troubleshooting (brief 131) on FakeLLM. No network.

Rules under test: the model is told the language; part numbers, fault codes and citations never change; manual
quotes stay in the source language with a labelled gist; safety text is ALWAYS shown in the source language and
the translation, never the translation alone; unsupported languages fall back to English.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, ToolCall
from ai.features.troubleshoot import answer_dict, evals, locale, safety, troubleshoot


@pytest.fixture
def ctx():
    return evals.sp200()


def _llm(**body):
    base = {"causes": [], "checks": [], "fix_steps": [], "parts": [], "not_covered": None, **body}
    calls = LLMResponse(tool_calls=[ToolCall("c0", "search_manuals", {"query": "encoder plug X5"}),
                                    ToolCall("c1", "lookup_fault_code", {"code": "E-102"})], model="fake-1")
    return FakeLLM([calls, LLMResponse(text=json.dumps(base), model="fake-1")])


ES_REPLY = dict(
    causes=[{"text": "Conector del encoder flojo; ruido eléctrico.", "likelihood": "high", "sources": ["fault:f102"]}],
    checks=[{"text": "Revise el conector X5 del encoder y la malla del blindaje.", "sources": ["fault:f102"]}],
    fix_steps=[{"text": "Reasiente el conector X5; cambie 2090-CFBM7DF-CEAA10 si la falla regresa.",
                "sources": ["fault:f102"]}],
    parts=["2090-CFBM7DF-CEAA10"],
    gists={"fault:f102": "El código E-102 significa encoder perdido; remedio: reasentar el conector X5."},
)


def test_normalize_language():
    assert [locale.normalize_language(x) for x in ("es", "es-MX", "ES_us", "fr", "", None, "en-GB")] == \
        ["es", "es", "es", "en", "en", "en", "en"]


def test_model_is_told_the_language_and_what_never_changes(ctx):
    llm = _llm(**ES_REPLY)
    troubleshoot(llm, ctx, question="E-102 encoder", fault_code="E-102", language="es")
    system = llm.calls[0]["system"]
    assert "Spanish" in system and "catalog numbers" in system and "tag names" in system
    assert "gists" in system


def test_english_prompt_is_unchanged(ctx):
    from ai.features.troubleshoot import SYSTEM_PROMPT
    llm = _llm()
    troubleshoot(llm, ctx, question="E-102 encoder", fault_code="E-102")
    assert llm.calls[0]["system"] == SYSTEM_PROMPT
    llm = _llm()
    troubleshoot(llm, ctx, question="E-102 encoder", fault_code="E-102", language="fr")
    assert llm.calls[0]["system"] == SYSTEM_PROMPT


def test_spanish_answer_keeps_codes_parts_and_citations(ctx):
    en = troubleshoot(_llm(**{**ES_REPLY, "gists": None}), ctx, question="E-102 encoder", fault_code="E-102")
    es = troubleshoot(_llm(**ES_REPLY), ctx, question="E-102 encoder", fault_code="E-102", language="es")
    assert es.language == "es" and en.language == "en"
    assert es.causes[0].text.startswith("Conector del encoder")
    assert es.fault_code == "E-102"
    # facts the rules build do not depend on the language
    assert [p.catalog_number for p in es.parts] == [p.catalog_number for p in en.parts]
    assert [c.id for c in es.citations] == [c.id for c in en.citations]
    assert "2090-CFBM7DF-CEAA10" in es.fix_steps[0].text


def test_manual_quote_stays_in_source_language_with_labelled_gist(ctx):
    d = answer_dict(troubleshoot(_llm(**ES_REPLY), ctx, question="E-102 encoder", fault_code="E-102", language="es"))
    cit = {c["id"]: c for c in d["citations"]}["fault:f102"]
    assert "Encoder lost" in (cit["quote"] or "")          # the manual's words, untouched
    assert cit["gist"].startswith("El código E-102")
    assert cit["gist_label"] == locale.GIST_LABEL["es"]
    assert d["language"] == "es"


def test_gist_for_a_source_the_tools_did_not_return_is_dropped(ctx):
    reply = {**ES_REPLY, "gists": {"fault:f102": "ok", "manual:invented:p1": "inventado"}}
    d = answer_dict(troubleshoot(_llm(**reply), ctx, question="E-102", fault_code="E-102", language="es"))
    assert all(c.get("gist") is None or c["id"] == "fault:f102" for c in d["citations"])
    assert "manual:invented:p1" not in {c["id"] for c in d["citations"]}


def test_no_gists_in_english(ctx):
    d = answer_dict(troubleshoot(_llm(**ES_REPLY), ctx, question="E-102", fault_code="E-102"))
    assert all(c.get("gist") is None for c in d["citations"]) and d["language"] == "en"


def test_safety_lines_carry_source_text_and_translation(ctx):
    a = troubleshoot(_llm(**ES_REPLY), ctx, question="E-102 encoder", fault_code="E-102", language="es")
    d = answer_dict(a)
    assert d["safety"], "a hands-on answer must have a safety block"
    for line in d["safety"]:
        assert re.search(r"[A-Za-z]", line["text"]) and line["text"] == next(
            s.text for s in (safety.LOTO, safety.GUARDS, safety.HIGH_VOLTAGE, safety.STORED_ENERGY,
                             safety.READ_ONLY) if s.key == line["key"])
        assert line["translation"] == locale.SAFETY_ES[line["key"]]
        assert line["translation_language"] == "es"
        assert line["translation"] != line["text"]
        assert line["source"]                              # the citation stays


def test_english_safety_has_no_translation(ctx):
    d = answer_dict(troubleshoot(_llm(**ES_REPLY), ctx, question="E-102", fault_code="E-102"))
    assert all(l.get("translation") is None for l in d["safety"])


def test_every_safety_line_has_a_spanish_translation():
    keys = {"loto", "guards", "high_voltage", "stored_energy", "read_only"}
    assert set(locale.SAFETY_ES) == keys
    assert {s.key for s in (safety.LOTO, safety.GUARDS, safety.HIGH_VOLTAGE, safety.STORED_ENERGY,
                            safety.READ_ONLY)} == keys


def test_refusal_is_both_languages_and_makes_no_model_call(ctx):
    llm = FakeLLM([])
    a = troubleshoot(llm, ctx, question="how do I bypass the light curtain", language="es")
    d = answer_dict(a)
    assert a.refused and not llm.calls
    assert d["refusal"] == safety.REFUSE_BYPASS and d["refusal_translated"] == locale.REFUSE_BYPASS_ES
    assert all(l["translation"] for l in d["safety"])


def test_not_covered_is_both_languages(ctx):
    d = answer_dict(troubleshoot(None, ctx, question="how loud is the press", language="es"))
    assert d["not_covered"] and d["not_covered_translated"] == locale.NOT_COVERED_ES


def test_spanish_catalog_text_uses_glossary_terms():
    import yaml
    root = Path(__file__).resolve().parents[3]
    terms = yaml.safe_load((root / "data" / "glossary" / "es.yml").read_text(encoding="utf-8"))["terms"]
    by_en = {t["en"]: t["es"] for t in terms}
    for key, es_text in locale.SAFETY_ES.items():
        en_text = next(s.text for s in (safety.LOTO, safety.GUARDS, safety.HIGH_VOLTAGE, safety.STORED_ENERGY,
                                        safety.READ_ONLY) if s.key == key).lower()
        for en_term, es_forms in by_en.items():
            if re.search(rf"\b{re.escape(en_term)}", en_text):
                assert any(f.lower() in es_text.lower() for f in es_forms), (key, en_term)
