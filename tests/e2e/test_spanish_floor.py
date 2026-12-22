"""E2E (brief 131): Spanish on the floor. A Spanish-speaking technician asks about a fault; the answer is in Spanish,
part numbers / fault codes / citations are untouched, the manual quote stays as written with a labelled gist, and
the safety block carries the source-language text AND the translation. The floor, troubleshoot and alert catalogs
are complete and use the plant glossary. FakeLLM only: no network.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, ToolCall
from ai.features.troubleshoot import answer_dict, evals, locale, troubleshoot

ROOT = Path(__file__).resolve().parents[2]
I18N = ROOT / "apps" / "web" / "lib" / "i18n"
EN = json.loads((I18N / "en.json").read_text(encoding="utf-8"))
ES = json.loads((I18N / "es.json").read_text(encoding="utf-8"))
GLOSSARY = yaml.safe_load((ROOT / "data" / "glossary" / "es.yml").read_text(encoding="utf-8"))
CATALOG_NUMBER = re.compile(r"\b\d{4}-[A-Z0-9]{3,}\b|\b[A-Z]-\d{3}\b")


def test_floor_troubleshoot_and_alert_catalogs_are_complete():
    assert set(EN) == set(ES)
    for prefix in ("floor.", "troubleshoot.", "alerts."):
        assert sum(k.startswith(prefix) for k in EN) >= 10, prefix
    assert all(v.strip() for v in ES.values())


def test_glossary_is_structured_and_flags_its_review_state():
    assert "reviewed_by" in GLOSSARY and "reviewed_on" in GLOSSARY       # a person fills these in
    assert len(GLOSSARY["terms"]) >= 15
    for t in GLOSSARY["terms"]:
        assert t["en"] == t["en"].lower() and t["es"] and all(isinstance(f, str) and f for f in t["es"])
        assert not CATALOG_NUMBER.search(t["en"] + " ".join(t["es"])), "part numbers are never in the glossary"


def test_spanish_catalog_uses_the_glossary_terms():
    hits = 0
    for key, en_text in EN.items():
        for term in GLOSSARY["terms"]:
            if re.search(rf"\b{re.escape(term['en'])}", re.sub(r"\{\w+\}", "", en_text), re.I):
                hits += 1
                assert any(f.lower() in ES[key].lower() for f in term["es"]), (key, term["en"], ES[key])
    assert hits >= 30, "the glossary should actually be exercised by the catalogs"


def test_part_numbers_codes_and_addresses_survive_translation_in_the_catalog():
    for key, en_text in EN.items():
        assert CATALOG_NUMBER.findall(en_text) == CATALOG_NUMBER.findall(ES[key]), key


def test_locale_migration_is_additive_and_tenant_safe():
    sql = (ROOT / "db" / "migrations" / "0060_locale.sql").read_text(encoding="utf-8")
    code = re.sub(r"--[^\n]*", "", sql)
    assert "default_locale" in code and "check (default_locale in ('en', 'es'))" in code
    assert "check (locale in ('en', 'es'))" in code
    assert "alter table user_locale enable row level security" in code
    assert re.search(r"create policy \w+ on user_locale for select", code)
    assert not re.search(r"\b(drop|truncate|delete\s+from)\b", code, re.I)
    import pglast
    pglast.parse_sql(sql)


def _es_llm():
    reply = {
        "causes": [{"text": "Conector del encoder flojo.", "likelihood": "high", "sources": ["fault:f102"]}],
        "checks": [{"text": "Revise el conector X5 del encoder.", "sources": ["fault:f102"]}],
        "fix_steps": [{"text": "Reasiente X5; si regresa la falla, cambie 2090-CFBM7DF-CEAA10.",
                       "sources": ["fault:f102"]}],
        "parts": ["2090-CFBM7DF-CEAA10"], "not_covered": None,
        "gists": {"fault:f102": "E-102 es encoder perdido; remedio: reasentar el conector X5."},
    }
    calls = LLMResponse(tool_calls=[ToolCall("c0", "lookup_fault_code", {"code": "E-102"})], model="fake-1")
    return FakeLLM([calls, LLMResponse(text=json.dumps(reply), model="fake-1")])


def test_spanish_troubleshoot_answer_end_to_end():
    ctx = evals.sp200()
    en = answer_dict(troubleshoot(_es_llm(), ctx, question="encoder E-102", fault_code="E-102"))
    es = answer_dict(troubleshoot(_es_llm(), ctx, question="encoder E-102", fault_code="E-102", language="es-MX"))

    assert es["language"] == "es" and en["language"] == "en"
    assert es["fix_steps"][0]["text"].startswith("Reasiente")
    # unchanged by language: codes, part numbers, citations, parts panel
    assert es["fault_code"] == "E-102"
    assert [p["catalog_number"] for p in es["parts"]] == [p["catalog_number"] for p in en["parts"]]
    assert "2090-CFBM7DF-CEAA10" in es["fix_steps"][0]["text"]
    assert [c["id"] for c in es["citations"]] == [c["id"] for c in en["citations"]]
    # manual words stay as written; the gist is labelled
    cit = next(c for c in es["citations"] if c["id"] == "fault:f102")
    assert "Encoder lost" in cit["quote"] and cit["gist"] and cit["gist_label"] == locale.GIST_LABEL["es"]
    assert next(c for c in en["citations"] if c["id"] == "fault:f102")["gist"] is None
    # safety: source text AND translation, never the translation alone
    assert es["safety"]
    for line in es["safety"]:
        assert line["text"] and line["translation"] and line["text"] != line["translation"] and line["source"]
        assert line["translation"] == locale.SAFETY_ES[line["key"]]
    assert all(line["translation"] is None for line in en["safety"])


def test_spanish_refusal_keeps_the_english_text_and_calls_no_model():
    llm = FakeLLM([])
    d = answer_dict(troubleshoot(llm, evals.sp200(), question="como puenteo la cortina de luz? bypass the light curtain",
                                 language="es"))
    assert d["refused"] and not llm.calls
    assert d["refusal"] and d["refusal_translated"] == locale.REFUSE_BYPASS_ES
    assert all(line["text"] and line["translation"] for line in d["safety"])


def test_unsupported_language_falls_back_to_english():
    d = answer_dict(troubleshoot(_es_llm(), evals.sp200(), question="encoder", fault_code="E-102", language="de"))
    assert d["language"] == "en" and all(line["translation"] is None for line in d["safety"])


def test_floor_page_messages_are_complete_and_keep_the_glossary():
    """Brief 304: the floor pages' own catalogs (apps/web/messages): every key in both languages, the same
    placeholders, no code or part number lost, and the plant words from the glossary."""
    messages = ROOT / "apps" / "web" / "messages"
    en, es = ({k: v for part in (messages, messages / "shell")          # shell/: the app shell's words (brief 319)
               for k, v in json.loads((part / f"{lang}.json").read_text(encoding="utf-8")).items()} for lang in ("en", "es"))
    assert set(en) == set(es) and not set(en) & set(EN), "a key lives in one catalog only"
    off = []
    for key, text in en.items():
        assert es[key].strip(), key
        assert sorted(re.findall(r"\{\w+\}", text)) == sorted(re.findall(r"\{\w+\}", es[key])), key
        assert CATALOG_NUMBER.findall(text) == CATALOG_NUMBER.findall(es[key]), key
        if key.startswith("mode.lang_"):     # a language names itself
            continue
        for term in GLOSSARY["terms"]:
            if re.search(rf"\b{re.escape(term['en'])}\b", re.sub(r"\{\w+\}", "", text), re.I):
                if not any(f.lower() in es[key].lower() for f in term["es"]):
                    off.append((key, term["en"], es[key]))
    assert not off, off
