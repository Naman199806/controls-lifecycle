"""Migration copilot, end to end, no network.

L5X upload -> pick the obsolete 1756-ENBT -> POST /migration/plan with two candidates.
Verdicts come from the rules engine (seed + synthetic rules); the AI only writes the plan (FakeLLM).
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from rules import load_rules

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "packages" / "parser" / "tests" / "fixtures"

PLAN = """## Summary
Replace the 1756-ENBT/A.
## Recommended option
1756-ENBT/B per the rules engine.
## Program changes to check
None expected for a like-for-like swap.
## Spares and stocking
Check the storeroom.
## Risks and open questions
9999-XYZ/B needs engineering review.
"""


@pytest.fixture()
def app(monkeypatch):
    monkeypatch.delenv("INGEST_API_KEY", raising=False)
    monkeypatch.setenv("APP_ENV", "dev")
    from api.deps import get_llm_dep
    from api.main import create_app
    from api.routes.migration import router as migration_router
    from api.routes.verdict import get_rules_dep

    app = create_app()
    if not any(getattr(r, "path", "") == "/migration/plan" for r in app.routes):
        app.include_router(migration_router)  # until main.py wires it
    app.dependency_overrides[get_rules_dep] = lambda: load_rules(include_synthetic=True)
    app.state.get_llm_dep = get_llm_dep
    return app


def _enbt(client) -> dict:
    data = (FIXTURES / "sample_controller.L5X").read_bytes()
    r = client.post("/ingest/file", files={"file": ("sample_controller.L5X", data)})
    assert r.status_code == 200, r.text
    dev = next(d for d in r.json()["devices"] if d["catalog_number"] == "1756-ENBT")
    return {k: dev.get(k) for k in ("name", "catalog_number", "series", "raw_catalog_number", "vendor",
                                     "firmware", "parent", "slot", "keying")}


def _body(installed: dict) -> dict:
    return {"installed": installed,
            "candidates": [{"catalog_number": "9999-XYZ/B"}, {"catalog_number": "1756-ENBT", "series": "B", "firmware": "6.001"}],
            "context": {"controller_firmware": "20.011"}}


def test_l5x_to_migration_plan_with_ai(app):
    llm = FakeLLM([LLMResponse(text=PLAN)])
    app.dependency_overrides[app.state.get_llm_dep] = lambda: llm
    client = TestClient(app)
    r = client.post("/migration/plan", json=_body(_enbt(client)))
    assert r.status_code == 200, r.text
    j = r.json()
    assert [(o["candidate"], o["verdict"]["result"]) for o in j["ranked"]] == [
        ("1756-ENBT/B", "compatible"), ("9999-XYZ/B", "needs_review")]
    assert "## Recommended option" in j["plan_markdown"]
    for cit in j["ranked"][0]["verdict"]["citations"]:
        assert cit["rule_id"] in j["plan_markdown"]
    assert len(llm.calls) == 1


def test_l5x_to_migration_plan_ai_down_still_gives_full_body(app):
    def _down():
        raise HTTPException(503, "AI provider not configured")

    app.dependency_overrides[app.state.get_llm_dep] = _down
    client = TestClient(app)
    r = client.post("/migration/plan", json=_body(_enbt(client)))
    assert r.status_code == 503
    j = r.json()
    assert j["ranked"][0]["candidate"] == "1756-ENBT/B"
    assert "## Summary" in j["plan_markdown"] and j["warnings"]
