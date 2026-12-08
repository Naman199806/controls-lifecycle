"""AI fills CAD template parameters only (brief 83). FakeLLM, no network."""
import json

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.cad_params import ParamBrief, TemplateBrief, suggest_parameters

BRACKET = TemplateBrief(
    key="sensor_bracket", label="Sensor L-bracket", summary="Bent L-bracket for a cylindrical sensor",
    params=(ParamBrief("sensor_thread", "Sensor thread", "choice", "M18", choices=("M8", "M12", "M18", "M30"), unit=""),
            ParamBrief("standoff", "Standoff", "number", 40, unit="mm", min=10, max=200),
            ParamBrief("width", "Width", "number", 50, unit="mm", min=15, max=120),
            ParamBrief("quantity", "Quantity", "integer", 1, unit="pcs", min=1, max=1000)))
PLATE = TemplateBrief(key="mounting_plate", label="Flat mounting plate", summary="Flat plate with holes",
                      params=(ParamBrief("length", "Length", "number", 120, unit="mm", min=20, max=500),))


def reply(obj, model="fake-model-1"):
    return LLMResponse(text=json.dumps(obj), model=model, usage=Usage(500, 80))


def test_picks_a_template_and_proposes_values_with_reasons():
    llm = FakeLLM([reply({"template": "sensor_bracket", "template_reason": "An M18 prox needs a bracket",
                          "values": [{"name": "sensor_thread", "value": "M18", "reason": "M18 prox in the request"},
                                     {"name": "standoff", "value": 40, "reason": "40 mm standoff asked for"},
                                     {"name": "quantity", "value": "2", "reason": "two stations"}]})])
    s = suggest_parameters(llm, "bracket for an M18 prox, 40 mm standoff, bolt to 30x30 profile", [BRACKET, PLATE])
    assert s.ai_status == "ok" and s.template == "sensor_bracket" and s.model == "fake-model-1"
    assert [(v.name, v.value) for v in s.values] == [("sensor_thread", "M18"), ("standoff", 40), ("quantity", 2)]
    assert s.values[1].reason == "40 mm standoff asked for"
    prompt = llm.calls[0]["messages"][0].text
    assert "sensor_bracket" in prompt and "10-200 mm" in prompt and "30x30 profile" in prompt
    assert "Never" in llm.calls[0]["system"]


def test_fixed_rules_drop_what_the_model_may_not_say():
    llm = FakeLLM([reply({"template": "sensor_bracket",
                          "values": [{"name": "standoff", "value": 900, "reason": "far"},           # out of range
                                     {"name": "width", "value": 60, "reason": "This bracket is safety-rated"},
                                     {"name": "sensor_thread", "value": "M10", "reason": "?"},     # not a choice
                                     {"name": "colour", "value": "red", "reason": "nice"},          # unknown
                                     {"name": "quantity", "value": 1.5, "reason": "?"},            # not whole
                                     {"name": "standoff", "value": 50, "reason": "dup after drop"},
                                     {"name": "standoff", "value": 60, "reason": "duplicate"}]})])
    s = suggest_parameters(llm, "a bracket", [BRACKET])
    assert [(v.name, v.value) for v in s.values] == [("standoff", 50)]
    why = {}
    for d in s.dropped:
        why.setdefault(d.name, d.reason)
    assert "range" in why["standoff"] and "safety" in why["width"] and "choice" in why["sensor_thread"]
    assert "unknown" in why["colour"] and "whole" in why["quantity"]


def test_the_template_the_person_chose_wins():
    llm = FakeLLM([reply({"template": "mounting_plate", "values": [{"name": "width", "value": 30, "reason": "r"}]})])
    s = suggest_parameters(llm, "bracket", [BRACKET, PLATE], template="sensor_bracket")
    assert s.template == "sensor_bracket" and [v.name for v in s.values] == ["width"]
    assert "sensor_bracket" in llm.calls[0]["messages"][0].text
    assert "mounting_plate" not in llm.calls[0]["messages"][0].text


def test_unknown_template_from_the_model_gives_no_values():
    s = suggest_parameters(FakeLLM([reply({"template": "rocket", "values": []})]), "x", [BRACKET])
    assert s.ai_status == "ok" and s.template is None and not s.values and s.message


def test_retries_once_on_bad_json_then_fails_cleanly():
    bad = LLMResponse(text="not json", model="m", usage=Usage(1, 1))
    s = suggest_parameters(FakeLLM([bad, bad]), "x", [BRACKET])
    assert s.ai_status == "failed" and s.calls == 2 and not s.values
    ok = suggest_parameters(FakeLLM([bad, reply({"template": "sensor_bracket", "values": []})]), "x", [BRACKET])
    assert ok.ai_status == "ok" and ok.calls == 2 and ok.usage.input_tokens == 501


def test_no_provider_and_provider_outage_degrade():
    assert suggest_parameters(None, "x", [BRACKET]).ai_status == "not_configured"

    class Down:
        def complete(self, *a, **k):
            raise RuntimeError("503")

    assert suggest_parameters(Down(), "x", [BRACKET]).ai_status == "failed"


def test_request_is_bounded():
    llm = FakeLLM([reply({"template": "sensor_bracket", "values": []})])
    suggest_parameters(llm, "x" * 10_000, [BRACKET])
    assert len(llm.calls[0]["messages"][0].text) < 4000
