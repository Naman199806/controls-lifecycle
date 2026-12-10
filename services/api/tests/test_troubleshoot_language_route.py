"""POST /machines/{id}/troubleshoot answers in the asker's language (brief 137, follow-up of brief 131).

The body may carry ``language`` (what the screen asks for) and ``user_locale`` (the member's saved choice, e.g.
"es-MX"); ``language`` wins, then ``user_locale``, then English. Citations, part numbers and fault codes never
change with the language; safety text keeps its source language with the translation beside it. FakeLLM only.
"""
from __future__ import annotations

import json

import pytest

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, ToolCall
from ai.features.troubleshoot import evals
from api.routes import troubleshoot
from test_troubleshoot_routes import env, use  # noqa: F401 - shared fixture

ES = dict(
    causes=[{"text": "Conector del encoder flojo.", "likelihood": "high", "sources": ["fault:f102"]}],
    checks=[{"text": "Revise el conector X5 del encoder.", "sources": ["fault:f102"]}],
    fix_steps=[{"text": "Reasiente el conector X5; cambie 2090-CFBM7DF-CEAA10 si regresa.", "sources": ["fault:f102"]}],
    parts=["2090-CFBM7DF-CEAA10"],
    gists={"fault:f102": "E-102 significa encoder perdido; remedio: reasentar el conector X5."},
)
EN = dict(
    causes=[{"text": "Loose encoder plug.", "likelihood": "high", "sources": ["fault:f102"]}],
    checks=[{"text": "Check encoder plug X5.", "sources": ["fault:f102"]}],
    fix_steps=[{"text": "Reseat plug X5; replace 2090-CFBM7DF-CEAA10 if it comes back.", "sources": ["fault:f102"]}],
    parts=["2090-CFBM7DF-CEAA10"],
)


def _llm(body):
    base = {"causes": [], "checks": [], "fix_steps": [], "parts": [], "not_covered": None, **body}
    calls = LLMResponse(tool_calls=[ToolCall("c0", "search_manuals", {"query": "encoder plug X5"}),
                                    ToolCall("c1", "lookup_fault_code", {"code": "E-102"})], model="fake-1")
    return FakeLLM([calls, LLMResponse(text=json.dumps(base), model="fake-1")])


def _ask(client, machine, llm, **extra):
    use(client, llm=llm, ctx=evals.sp200())
    r = client.post(f"/machines/{machine.id}/troubleshoot", json={"fault_code": "E-102", **extra})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("extra, want", [
    ({"language": "es"}, "es"),
    ({"user_locale": "es-MX"}, "es"),
    ({"language": "en", "user_locale": "es"}, "en"),     # the screen's explicit choice wins
    ({"language": "fr"}, "en"),                         # unsupported -> English
    ({}, "en"),
])
def test_language_resolution(env, extra, want):
    client, _, _, machine, _ = env
    llm = _llm(ES if want == "es" else EN)
    a = _ask(client, machine, llm, **extra)
    assert a["language"] == want
    system = llm.calls[0]["system"]
    assert ("Spanish" in system) is (want == "es")


def test_spanish_answer_keeps_citations_parts_and_codes(env):
    client, _, _, machine, _ = env
    en = _ask(client, machine, _llm(EN))
    es = _ask(client, machine, _llm(ES), language="es")
    assert es["causes"][0]["text"].startswith("Conector")
    assert es["fault_code"] == en["fault_code"] == "E-102"
    assert [c["id"] for c in es["citations"]] == [c["id"] for c in en["citations"]]
    assert [p["catalog_number"] for p in es["parts"]] == [p["catalog_number"] for p in en["parts"]]
    assert "2090-CFBM7DF-CEAA10" in es["fix_steps"][0]["text"]
    cit = {c["id"]: c for c in es["citations"]}["fault:f102"]
    assert "Encoder lost" in (cit["quote"] or "")        # the manual's own words, untouched
    assert cit["gist"] and cit["gist_label"]              # a translated gist, labelled as such
    assert {c["id"]: c for c in en["citations"]}["fault:f102"]["gist"] is None


def test_safety_shows_source_text_and_translation(env):
    client, _, _, machine, _ = env
    es = _ask(client, machine, _llm(ES), language="es")
    for line in es["safety"]:
        assert line["text"] and line["source"]           # never the translation alone
        assert line["translation"] and line["translation_language"] == "es"
    en = _ask(client, machine, _llm(EN))
    assert all(x["translation"] is None and x["translation_language"] is None for x in en["safety"])


def test_refusal_is_translated_but_kept(env):
    client, _, _, machine, _ = env
    use(client, llm=FakeLLM([]), ctx=evals.sp200())
    r = client.post(f"/machines/{machine.id}/troubleshoot",
                    json={"question": "how do I bypass the guard door switch", "user_locale": "es"}).json()
    assert r["refused"] and r["refusal"] and r["language"] == "es"
    assert r["refusal_translated"]


def test_language_fields_are_bounded(env):
    client, _, _, machine, _ = env
    use(client, llm=None, ctx=evals.sp200())
    r = client.post(f"/machines/{machine.id}/troubleshoot", json={"fault_code": "E-102", "language": "x" * 40})
    assert r.status_code == 422
    r = client.post(f"/machines/{machine.id}/troubleshoot", json={"fault_code": "E-102", "user_locale": "x" * 40})
    assert r.status_code == 422


def test_resolver_is_pure():
    assert troubleshoot.answer_language(None, None) == "en"
    assert troubleshoot.answer_language(None, "es_US") == "es"
    assert troubleshoot.answer_language("EN", "es") == "en"
    assert troubleshoot.answer_language("", "es") == "es"
