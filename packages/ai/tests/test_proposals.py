"""ai.features.proposals: AI proposes improvement options for top losses; fixed rules keep only cited, money-free,
safe options (brief 78). FakeLLM only, no network."""
from __future__ import annotations

import json

import pytest

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.proposals import (
    FEATURE, SYSTEM_PROMPT, LossContext, LossFacts, MachineFacts, Source, propose, propose_for_loss,
)

LOSS = LossFacts(key="m1|JAM", label="Filler · JAM · Bottle jam at infeed", machine_id="m1", machine_name="Filler",
                 reason_code="JAM", reason_text="Bottle jam at infeed", minutes=420, events=21, share=0.46,
                 window_days=14)
MACHINE = MachineFacts(machine_id="m1", name="Filler", oem="Krones", model="Modulfill", category="filler", sources=(
    Source(id="wo:WO-1001", kind="work_order", label="WO-1001 (2026-11-02)", detail="Replaced infeed star wheel guide"),
    Source(id="part:1", kind="part", label="Infeed photo eye 42KL-D1LB-F4", detail="lifecycle active, 0 on the shelf"),
    Source(id="drift:p1", kind="drift", label="Infeed conveyor speed drifting", detail="nelson_2 run above center"),
    Source(id="manual:ops.pdf#p12", kind="manual", label="ops.pdf p12", detail="E-21 Infeed jam: check guide rails"),
))
CTX = LossContext(loss=LOSS, machine=MACHINE)


def reply(options, model="fake-model-1"):
    return LLMResponse(text=json.dumps({"options": options}), model=model, usage=Usage(900, 200))


def opt(**kw):
    o = {"category": "fix", "horizon": "short", "title": "Realign the infeed guide rails",
         "what": "Set the guide rail gap to the bottle diameter plus 2 mm and lock it.",
         "why": "21 jams in 14 days at the infeed; WO-1001 replaced the star wheel guide for the same symptom.",
         "risks": ["Wrong gap for the other bottle sizes"], "sources": ["loss", "wo:WO-1001"]}
    o.update(kw)
    return o


def test_keeps_cited_options_with_horizon_from_category():
    llm = FakeLLM([reply([
        opt(),
        opt(category="poka_yoke", horizon="long", title="Add a fallen-bottle sensor before the star wheel",
            what="Photo eye stops the infeed before a fallen bottle reaches the star wheel.",
            sources=["loss", "part:1"], labour_hours=[6, 10], install_downtime_minutes=[60, 120]),
        opt(category="automation", horizon="long", title="Servo infeed with automatic format change",
            what="Replace the mechanical infeed with a servo infeed that changes format from the HMI.",
            sources=["loss", "manual:ops.pdf#p12", "drift:p1"]),
    ])])
    out = propose_for_loss(llm, CTX)
    assert out.ai_status == "ok" and out.model == "fake-model-1"
    assert [(o.category, o.horizon) for o in out.options] == [("fix", "short"), ("poka_yoke", "short"),
                                                             ("automation", "long")]
    first = out.options[0]
    assert [s.id for s in first.sources] == ["loss", "wo:WO-1001"]
    assert first.sources[0].kind == "loss" and "420" in first.sources[0].detail
    assert out.options[1].labour_hours == (6, 10) and out.options[1].install_downtime_minutes == (60, 120)
    assert out.options[0].labour_hours is None
    assert {s.kind for s in out.options[2].sources} == {"loss", "manual", "drift"}
    # the prompt carries the loss and every machine fact with its id, and the no-money rule
    sent = llm.calls[0]["messages"][0].text
    assert "[loss]" in sent and "[wo:WO-1001]" in sent and "[manual:ops.pdf#p12]" in sent and "420" in sent
    assert "money" in llm.calls[0]["system"].lower()
    assert out.usage.input_tokens == 900


@pytest.mark.parametrize("bad,reason", [
    (opt(sources=[]), "cites no evidence"),
    (opt(sources=["wo:WO-9999"]), "cites no evidence"),
    (opt(what="Costs about $4,000 and pays for itself."), "money"),
    (opt(why="Saves 12 000 EUR a year."), "money"),
    (opt(title="Quick payback: realign rails"), "money"),
    (opt(what="Fit an equivalent sensor, it is compatible with the PLC."), "compatib"),
    (opt(what="Jumper out the infeed guard switch so it restarts faster."), "safety"),
    (opt(what="Download a new timer value to the PLC online."), "controller"),
    (opt(category="magic"), "category"),
    (opt(title=" "), "title"),
])
def test_post_checks_drop_bad_options(bad, reason):
    out = propose_for_loss(FakeLLM([reply([bad, opt(title="Keep me")])]), CTX)
    assert [o.title for o in out.options] == ["Keep me"]
    assert len(out.dropped) == 1 and reason in out.dropped[0].reason


def test_unknown_sources_are_removed_but_known_ones_keep_the_option():
    out = propose_for_loss(FakeLLM([reply([opt(sources=["loss", "wo:WO-404"])])]), CTX)
    assert [s.id for s in out.options[0].sources] == ["loss"]


def test_caps_options_dedupes_titles_and_bounds_text():
    opts = [opt(title="Same"), opt(title="same "), opt(title="B" * 400, what="x" * 5000),
            opt(title="C"), opt(title="D")]
    out = propose_for_loss(FakeLLM([reply(opts)]), CTX, max_options=3)
    assert len(out.options) == 3
    assert [o.title for o in out.options][0] == "Same"
    assert len(out.options[1].title) <= 160 and len(out.options[1].what) <= 1200
    assert any("duplicate" in d.reason for d in out.dropped)


def test_bad_effort_is_ignored():
    out = propose_for_loss(FakeLLM([reply([opt(labour_hours=[10, 2], install_downtime_minutes=[-5, 9e9])])]), CTX)
    assert out.options[0].labour_hours is None and out.options[0].install_downtime_minutes is None


def test_malformed_reply_is_retried_once_then_reported():
    llm = FakeLLM([LLMResponse(text="Sure! Here are ideas"), reply([opt()])])
    out = propose_for_loss(llm, CTX)
    assert out.ai_status == "ok" and len(out.options) == 1 and len(llm.calls) == 2
    llm = FakeLLM([LLMResponse(text="nope"), LLMResponse(text="```json\n{\"opts\": 1}\n```")])
    out = propose_for_loss(llm, CTX)
    assert out.ai_status == "failed" and out.options == () and "valid" in out.message


def test_fenced_json_is_accepted():
    llm = FakeLLM([LLMResponse(text="```json\n" + json.dumps({"options": [opt()]}) + "\n```")])
    assert len(propose_for_loss(llm, CTX).options) == 1


def test_no_provider_or_provider_error_degrades():
    out = propose_for_loss(None, CTX)
    assert out.ai_status == "not_configured" and out.options == () and out.loss == LOSS

    class Boom:
        def complete(self, *a, **k):
            raise TimeoutError("provider down")

    out = propose_for_loss(Boom(), CTX)
    assert out.ai_status == "failed" and out.options == ()


def test_line_level_loss_without_machine_facts():
    loss = LossFacts(key="|MAT", label="Line · MAT", machine_id=None, machine_name=None, reason_code="MAT",
                     reason_text=None, minutes=60, events=3, share=0.1, window_days=7)
    llm = FakeLLM([reply([opt(category="pm_change", sources=["loss"])])])
    out = propose_for_loss(llm, LossContext(loss=loss, machine=None))
    assert out.options[0].horizon == "short"
    assert "no machine" in llm.calls[0]["messages"][0].text.lower()


def test_propose_bounds_the_number_of_losses():
    ctxs = [LossContext(loss=LossFacts(key=f"k{i}", label=f"L{i}", machine_id=None, machine_name=None,
                                       reason_code=None, reason_text=None, minutes=10, events=1, share=0.1,
                                       window_days=7), machine=None) for i in range(6)]
    llm = FakeLLM([reply([opt(sources=["loss"])]) for _ in range(3)])
    res = propose(llm, ctxs, max_losses=3)
    assert len(res) == 3 and len(llm.calls) == 3 and all(r.options for r in res)


def test_prompt_rules():
    s = SYSTEM_PROMPT.lower()
    for words in ("never", "money", "source", "compatible", "short", "long", "poka_yoke", "retrofit"):
        assert words in s
    assert FEATURE == "improvement_proposals"
