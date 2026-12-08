"""Scheduled digest wording (brief 109): the numbers come from rules; the model only words them and cites the
figure ids. FakeLLM, no network."""
from __future__ import annotations

import json

from ai.core.fake import FakeLLM as _Fake
from ai.core.llm import LLMResponse, Usage
from ai.features.digest import LABEL, MAX_LINES, DigestInput, Figure, fallback_lines, write_digest

FIGS = (
    Figure(id="output", label="Output", text="Output 3600 good units of 4000 planned (90.0%)"),
    Figure(id="downtime", label="Unplanned downtime", text="Unplanned downtime 40 min in 2 stops"),
    Figure(id="incidents", label="Incidents", text="Incidents opened 2, resolved 1, open now 1"),
    Figure(id="voice", label="Voice entries", text="Voice entries 3"),
)


def inp(figs=FIGS):
    return DigestInput(kind="plant_weekly", title="Weekly plant story: Plant 1", period="2026-W50", figures=figs)


def FakeLLM(texts):
    return _Fake([LLMResponse(text=t, model="fake-digest-1", usage=Usage(150, 30)) for t in texts])


def reply(lines):
    return json.dumps({"lines": lines})


def test_words_the_figures_and_maps_cites():
    llm = FakeLLM([reply([
        {"text": "The plant made 3600 good units, 90.0% of the 4000 planned.", "cites": ["F1"]},
        {"text": "Two stops cost 40 min; one of two incidents is still open.", "cites": ["F2", "F3"]},
    ])])
    r = write_digest(llm, inp())
    assert r.ai_status == "ok" and r.label == LABEL and r.model == "fake-digest-1"
    assert [ln.cites for ln in r.lines] == [("output",), ("downtime", "incidents")]
    prompt = llm.calls[0]["messages"][0].text
    assert "[F1] Output 3600 good units of 4000 planned (90.0%)" in prompt and "Weekly plant story" in prompt
    assert "never compute" in llm.calls[0]["system"].lower()


def test_invented_numbers_and_uncited_lines_are_dropped():
    llm = FakeLLM([reply([
        {"text": "Output was 3700 units.", "cites": ["F1"]},                          # not the rules' number
        {"text": "Downtime was 40 min.", "cites": ["F9"]},                             # unknown id
        {"text": "Downtime was 40 min.", "cites": []},
        {"text": "The team logged 3 entries by voice.", "cites": ["F4"]},
        {"text": "Downtime was 40 min, about 0.7 h.", "cites": ["F2"]},                # computed number
    ])])
    r = write_digest(llm, inp())
    assert [ln.text for ln in r.lines] == ["The team logged 3 entries by voice."]
    assert len(r.dropped) == 4 and any("3700" in d for d in r.dropped)


def test_unsafe_lines_are_dropped():
    llm = FakeLLM([reply([
        {"text": "The 2 stops were a compatible drop-in fix away.", "cites": ["F2"]},
        {"text": "Bypass the interlock to avoid the 2 stops.", "cites": ["F2"]},
        {"text": "Download to the PLC to fix the 2 stops.", "cites": ["F2"]},
        {"text": "Output reached 3600 units.", "cites": ["F1"]},
    ])])
    r = write_digest(llm, inp())
    assert [ln.text for ln in r.lines] == ["Output reached 3600 units."]
    assert len(r.dropped) == 3


def test_at_most_five_lines_and_one_retry_on_bad_json():
    many = [{"text": f"Output reached 3600 units ({i}).", "cites": ["F1"]} for i in range(9)]
    llm = FakeLLM(["not json", reply([{**ln, "text": "Output reached 3600 units."} if i == 0 else ln
                                      for i, ln in enumerate(many)])])
    r = write_digest(llm, inp())
    # "(1)" .. "(8)" carry numbers not in the facts and are dropped; the first is kept
    assert r.ai_status == "ok" and len(r.lines) <= MAX_LINES and len(llm.calls) == 2
    assert r.lines[0].text == "Output reached 3600 units."


def test_no_provider_or_failure_falls_back_to_the_rules_text():
    r = write_digest(None, inp())
    assert r.ai_status == "not_configured" and r.lines == ()
    assert [ln.text for ln in fallback_lines(inp())] == [f.text for f in FIGS]
    assert [ln.cites for ln in fallback_lines(inp())] == [(f.id,) for f in FIGS]

    class Down:
        def complete(self, *a, **k):
            raise TimeoutError("provider down")

    assert write_digest(Down(), inp()).ai_status == "failed"
    assert write_digest(FakeLLM(["nope", "still nope"]), inp()).ai_status == "failed"
    assert write_digest(FakeLLM([]), inp(())).ai_status == "no_figures"
