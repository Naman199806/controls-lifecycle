"""Migration copilot: deterministic ranking + AI plan with a post-check. Synthetic data only."""

from __future__ import annotations

from parser import Device
from rules import Citation, Verdict

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse
from ai.features.migration import MigrationCandidate, plan_migration, rank_candidates

INSTALLED = Device(
    name="ENET_1",
    catalog_number="1756-ENBT",
    series="A",
    raw_catalog_number="1756-ENBT/A",
    vendor="Rockwell Automation",
    firmware="5.1",
    parent="Local",
    slot=2,
    address=None,
    keying="CompatibleModule",
)

CIT_OK = Citation(
    rule_id="ra-1756-enbt-a-to-b",
    source_url="https://example.invalid/synthetic/enbt-a-to-b",
    source_note="Synthetic note: series B is a drop-in for series A.",
    synthetic=True,
)
CIT_FW = Citation(
    rule_id="ra-1756-en2t-fw-req",
    source_url="https://example.invalid/synthetic/en2t-fw",
    source_note="Synthetic note: EN2T fw 11 needs controller fw >= 20.",
    synthetic=True,
)

V_OK = Verdict(result="compatible", reasons=["drop-in"], rule_ids=[CIT_OK.rule_id], citations=[CIT_OK])
V_REVIEW = Verdict(result="needs_review", reasons=["no rule matched"], rule_ids=[], citations=[])
V_BAD = Verdict(result="not_compatible", reasons=["firmware"], rule_ids=[CIT_FW.rule_id], citations=[CIT_FW])

REFS = [
    {"module": "ENET_1", "program": "MainProgram", "routine": "Comms", "kind": "rung", "number": 4,
     "text": "XIC(ENET_1:I.Fault)OTE(Alarm)"},
    {"module": "ENET_1", "program": "MainProgram", "routine": "Comms", "kind": "rung", "number": 9,
     "text": "MSG(ENET_1_Msg)"},
    {"module": "OTHER", "program": "MainProgram", "routine": "Main", "kind": "rung", "number": 1, "text": ""},
]


def _cands() -> list[MigrationCandidate]:
    return [
        MigrationCandidate(catalog_number="1756-EN2T/D", verdict=V_BAD),
        MigrationCandidate(catalog_number="9999-XYZ/B", verdict=V_REVIEW),
        MigrationCandidate(catalog_number="1756-EN2TR/C", verdict=V_OK),
        MigrationCandidate(catalog_number="1756-ENBT/B", verdict=V_OK),
    ]


def _resp(text: str) -> LLMResponse:
    return LLMResponse(text=text)


GOOD_PLAN = """## Summary
Replace ENET_1 (1756-ENBT/A).
## Recommended option
1756-ENBT/B, per the rules engine verdict (rule ra-1756-enbt-a-to-b).
1756-EN2T/D is not compatible per rule ra-1756-en2t-fw-req.
## Program changes to check
MainProgram/Comms rung 4 and rung 9.
## Spares and stocking
Two on hand.
## Risks and open questions
Confirm keying on site.
"""

OVERCLAIM = GOOD_PLAN + "\nAlso 1756-EN2T/D is compatible and can go straight in.\n"


def test_ranking_order_verdict_then_spares_then_refs():
    matches = [
        {"catalog_number": "1756-ENBT", "series": "B", "qty_available": 2},
        {"catalog_number": "1756-EN2TR", "series": "C", "qty_available": 2},
        {"catalog_number": "1756-EN2T", "series": "D", "qty_available": 50},
    ]
    ranked = rank_candidates(INSTALLED, _cands(), REFS, matches)
    order = [r.candidate for r in ranked]
    # compatible first; ties on spares broken by fewer program refs (ENBT/B is like-for-like: 0 refs)
    assert order == ["1756-ENBT/B", "1756-EN2TR/C", "9999-XYZ/B", "1756-EN2T/D"]
    assert ranked[0].spares == 2 and ranked[0].program_refs == []
    assert len(ranked[1].program_refs) == 2  # only refs to ENET_1, not OTHER
    assert ranked[3].spares == 50  # spares never beat the verdict


def test_spares_break_ties_before_refs():
    cands = [
        MigrationCandidate(catalog_number="1756-ENBT/B", verdict=V_OK),
        MigrationCandidate(catalog_number="1756-EN2TR/C", verdict=V_OK),
    ]
    matches = [{"catalog_number": "1756-EN2TR", "series": "C", "qty_available": 3}]
    ranked = rank_candidates(INSTALLED, cands, REFS, matches)
    assert [r.candidate for r in ranked] == ["1756-EN2TR/C", "1756-ENBT/B"]


def test_verdict_accepts_plain_dict():
    c = MigrationCandidate(catalog_number="1756-ENBT/B", verdict=V_OK.model_dump())
    assert c.verdict.result == "compatible"


def test_ai_plan_carries_citations_verbatim():
    llm = FakeLLM([_resp(GOOD_PLAN)])
    plan = plan_migration(llm, INSTALLED, _cands(), REFS, [])
    assert plan.ai_used is True
    assert plan.warnings == []
    assert plan.ranked[0].candidate == "1756-ENBT/B"
    for cit in (CIT_OK, CIT_FW):
        assert cit.rule_id in plan.plan_markdown
        assert cit.source_url in plan.plan_markdown
        assert cit.source_note in plan.plan_markdown
    # the prompt hands verdicts to the model as data, with citations
    prompt = llm.calls[0]["messages"][0].text if isinstance(llm.calls[0], dict) else str(llm.calls[0])
    assert CIT_FW.source_url in prompt


def test_post_check_rejects_overclaim_then_accepts_retry():
    llm = FakeLLM([_resp(OVERCLAIM), _resp(GOOD_PLAN)])
    plan = plan_migration(llm, INSTALLED, _cands(), REFS, [])
    assert len(llm.calls) == 2
    assert plan.ai_used is True
    assert "can go straight in" not in plan.plan_markdown


def test_post_check_fails_twice_falls_back_to_deterministic():
    llm = FakeLLM([_resp(OVERCLAIM), _resp(OVERCLAIM)])
    plan = plan_migration(llm, INSTALLED, _cands(), REFS, [])
    assert len(llm.calls) == 2
    assert plan.ai_used is False
    assert any("post-check" in w for w in plan.warnings)
    assert "can go straight in" not in plan.plan_markdown
    assert "## Summary" in plan.plan_markdown


def test_negated_mentions_pass_post_check():
    from ai.features.migration import find_overclaims

    text = "1756-EN2T/D is not compatible. 1756-EN2T/D: not_compatible. 1756-EN2T/D is incompatible."
    assert find_overclaims(text, _cands()) == []
    assert find_overclaims("1756-EN2T/D is compatible.", _cands()) != []
    assert find_overclaims("9999-xyz/b looks compatible", _cands()) != []


def test_ai_down_returns_deterministic_plan():
    plan = plan_migration(None, INSTALLED, _cands(), REFS, [{"catalog_number": "1756-ENBT", "series": "B",
                                                              "qty_available": 1}])
    assert plan.ai_used is False
    assert plan.warnings and "AI" in plan.warnings[0]
    md = plan.plan_markdown
    for heading in ("## Summary", "## Recommended option", "## Program changes to check",
                    "## Spares and stocking", "## Risks and open questions"):
        assert heading in md
    assert "1756-ENBT/B" in md and CIT_OK.source_url in md
    assert "Comms" in md and "rung 4" in md
    assert find_no_overclaim(md)


def test_llm_exception_returns_deterministic_plan():
    class Boom:
        def complete(self, *a, **k):
            raise RuntimeError("network down")

    plan = plan_migration(Boom(), INSTALLED, _cands(), REFS, [])
    assert plan.ai_used is False
    assert plan.warnings


def test_no_compatible_candidate_recommends_nothing_as_safe():
    cands = [MigrationCandidate(catalog_number="1756-EN2T/D", verdict=V_BAD)]
    plan = plan_migration(None, INSTALLED, cands, [], [])
    assert "No candidate" in plan.plan_markdown
    assert find_no_overclaim(plan.plan_markdown, cands)


def find_no_overclaim(md: str, cands=None) -> bool:
    from ai.features.migration import find_overclaims

    return find_overclaims(md, cands or _cands()) == []
