"""POST /migration/plan: rules-engine verdicts, deterministic ranking, AI plan via FakeLLM only."""
from __future__ import annotations

import pytest
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse
from fastapi import HTTPException
from fastapi.testclient import TestClient
from rules import load_rules

from api.deps import get_llm_dep
from api.main import create_app
from api.routes.migration import router as migration_router
from api.routes.verdict import get_rules_dep

INSTALLED = {"name": "ENET1", "catalog_number": "1756-ENBT", "series": "A",
             "raw_catalog_number": "1756-ENBT/A", "vendor": "Rockwell Automation",
             "firmware": "6.001", "parent": "Local", "slot": 2, "keying": "Disabled"}
CANDIDATES = [{"catalog_number": "9999-XYZ/B"}, {"catalog_number": "1756-ENBT", "series": "B"}]
REFS = [{"module": "ENET1", "program": "MainProgram", "routine": "Comms", "kind": "rung",
         "number": 4, "text": "XIC(ENET1:I.Fault)OTE(Alarm)"}]
MATCHES = [{"catalog_number": "1756-ENBT", "series": "B", "qty_available": 3}]

GOOD = """## Summary
Replace ENET1 (1756-ENBT/A).
## Recommended option
1756-ENBT/B per the rules engine verdict.
## Program changes to check
None expected.
## Spares and stocking
Three on hand.
## Risks and open questions
9999-XYZ/B needs review.
"""


def _body(**kw):
    body = {"installed": INSTALLED, "candidates": CANDIDATES, "context": {"controller_firmware": "20.011"},
            "logic_refs": REFS, "matches": MATCHES}
    body.update(kw)
    return body


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("INGEST_API_KEY", "secret")
    monkeypatch.delenv("APP_ENV", raising=False)
    app = create_app()
    if not any(getattr(r, "path", "") == "/migration/plan" for r in app.routes):
        app.include_router(migration_router)  # until main.py wires it (see PR integration notes)
    app.dependency_overrides[get_rules_dep] = lambda: load_rules(include_synthetic=True)
    return app


def _client(app, llm):
    if llm is None:
        def _down():
            raise HTTPException(503, "AI provider not configured")
        app.dependency_overrides[get_llm_dep] = _down
    else:
        app.dependency_overrides[get_llm_dep] = lambda: llm
    return TestClient(app, raise_server_exceptions=False)


H = {"X-API-Key": "secret"}


def test_plan_ranks_by_rules_verdict_and_uses_ai(app):
    llm = FakeLLM([LLMResponse(text=GOOD)])
    r = _client(app, llm).post("/migration/plan", headers=H, json=_body())
    assert r.status_code == 200, r.text
    j = r.json()
    assert [o["candidate"] for o in j["ranked"]] == ["1756-ENBT/B", "9999-XYZ/B"]
    assert j["ranked"][0]["verdict"]["result"] == "compatible"
    assert j["ranked"][1]["verdict"]["result"] == "needs_review"
    assert j["ranked"][0]["spares"] == 3
    assert "## Summary" in j["plan_markdown"]
    # citations from the rules engine are appended verbatim
    for cit in j["ranked"][0]["verdict"]["citations"]:
        assert cit["source_url"] in j["plan_markdown"]
    assert j["warnings"] == []
    assert len(llm.calls) == 1


def test_ai_not_configured_returns_503_with_full_body(app):
    r = _client(app, None).post("/migration/plan", headers=H, json=_body())
    assert r.status_code == 503
    j = r.json()
    assert j["ranked"][0]["candidate"] == "1756-ENBT/B"
    assert "## Recommended option" in j["plan_markdown"]
    assert any("AI" in w for w in j["warnings"])


def test_overclaim_twice_falls_back_with_warning(app):
    bad = GOOD + "\n9999-XYZ/B is compatible too.\n"
    llm = FakeLLM([LLMResponse(text=bad), LLMResponse(text=bad)])
    r = _client(app, llm).post("/migration/plan", headers=H, json=_body())
    assert r.status_code == 200
    j = r.json()
    assert "9999-XYZ/B is compatible" not in j["plan_markdown"]
    assert any("post-check" in w for w in j["warnings"])


def test_requires_ai_use_scope(app):
    r = _client(app, FakeLLM([])).post("/migration/plan", json=_body())
    assert r.status_code in (401, 403)


def test_validation_limits(app):
    c = _client(app, FakeLLM([]))
    assert c.post("/migration/plan", headers=H, json=_body(candidates=[])).status_code == 422
    many = [{"catalog_number": f"1756-X{i}"} for i in range(21)]
    assert c.post("/migration/plan", headers=H, json=_body(candidates=many)).status_code == 422
