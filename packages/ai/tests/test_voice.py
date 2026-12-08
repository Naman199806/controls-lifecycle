"""Voice mode (brief 96): multilingual intent rules, read-back, guardrails and the optional model fallback.

Synthetic machine names only. The model is FakeLLM; nothing here touches the network.
"""
from __future__ import annotations

import json

import pytest

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.voice import (
    LANGUAGES, TEMPLATES, MachineName, parse, propose_intent, say, screen, speakable, spell, with_machine,
)
from ai.features.voice.languages import fold, normalize_language

LINE = [MachineName("m-cap2", "Capper 2"), MachineName("m-cap20", "Capper 20"),
        MachineName("m-fill", "Filler PLC cell"), MachineName("m-op20", "OP 20")]
OTHER_LINE = [MachineName("m-lab", "Labeler 3")]


def p(text, lang="en", **kw):
    return parse(text, lang, LINE, outside=OTHER_LINE, **kw)


# ---- languages ------------------------------------------------------------------------------

def test_language_tags_map_to_supported_languages():
    assert normalize_language("es-MX") == "es" and normalize_language("pt_BR") == "pt"
    assert normalize_language("zh-Hans") == "zh" and normalize_language("fr-FR") == "en"
    assert normalize_language(None) == "en"
    assert LANGUAGES == ("en", "es", "pt", "hi", "vi", "zh")


def test_fold_drops_latin_accents_but_keeps_hindi_vowel_signs():
    assert fold("Revisé  el SENSOR") == "revise el sensor"
    assert fold("Não funcionou") == "nao funcionou"
    assert fold("Đã kiểm tra") == "da kiem tra"
    assert fold("जांचा") == "जांचा"


# ---- intents --------------------------------------------------------------------------------

def test_ask_fault_code_on_a_named_machine():
    i = p("What's E-104 on capper 2?")
    assert (i.kind, i.fault_code, i.machine_id, i.machine_source) == ("ask_fault", "E-104", "m-cap2", "said")
    assert i.problem is None and not i.writes


def test_spoken_spellings_of_codes_and_machines():
    assert p("what is e 104 on capper two").fault_code == "E-104"
    assert p("what is e 104 on capper two").machine_id == "m-cap2"
    assert p("fault 104 on capper 20, what does it mean").fault_code == "104"
    assert p("fault 104 on capper 20, what does it mean").machine_id == "m-cap20"


def test_machine_name_with_digits_is_not_read_as_a_fault_code():
    i = p("what's E-7 on OP 20")
    assert i.machine_id == "m-op20" and i.fault_code == "E-7"


def test_current_fault_and_session_machine():
    i = p("why is capper 2 down")
    assert i.kind == "current_fault" and i.machine_id == "m-cap2"
    s = p("what's the current fault", session_machine=LINE[2])
    assert s.kind == "current_fault" and s.machine_id == "m-fill" and s.machine_source == "session"
    whole = p("what's the current fault")
    assert whole.kind == "current_fault" and whole.machine_id is None and whole.problem is None


def test_stock_question_needs_a_catalog_number():
    i = p("do we have a 22F-D013N104?")
    assert i.kind == "ask_stock" and i.catalog_number == "22F-D013N104" and i.machine_id is None
    assert p("how many in stock?").problem == "needs_catalog"


@pytest.mark.parametrize("text,ev,result", [
    ("replaced the gripper pad", "action", None),
    ("replaced drive 22F-D013N104 on capper 2", "part_used", None),
    ("checked the air supply", "check", None),
    ("checked air pressure, 6.2 bar", "measurement", None),
    ("tried a reset, didn't work", "action", "did_not_work"),
    ("cleaned the photo eye and that fixed it", "action", "worked"),
])
def test_incident_events_in_english(text, ev, result):
    i = p(text, session_machine=LINE[0])
    assert i.kind == "log_event" and i.writes and i.event_kind == ev and i.result == result
    assert i.note == text and i.machine_id == "m-cap2"


def test_measurement_value_and_unit():
    i = p("measured 6,2 bar at the regulator", "es", session_machine=LINE[0])
    assert (i.event_kind, i.value, i.unit) == ("measurement", 6.2, "bar")


def test_part_used_keeps_the_catalog_number():
    i = p("replaced drive 22F-D013N104 on capper 2")
    assert i.catalog_number == "22F-D013N104"


def test_a_question_is_not_logged_as_a_step():
    assert p("how do I reset E-104 on capper 2?").kind == "ask_fault"


def test_handover_and_recipient():
    i = p("hand over to Maria: capper 2 waiting on the drive")
    assert i.kind == "handover" and i.handover_to == "Maria" and i.machine_id == "m-cap2"
    assert i.note == "capper 2 waiting on the drive"            # the command words are not logged
    assert p("handover capper 2 waiting on the drive").note == "handover capper 2 waiting on the drive"


def test_open_incident_with_fault_code():
    i = p("open an incident on capper 2 for E-104")
    assert i.kind == "open_incident" and i.fault_code == "E-104" and i.machine_id == "m-cap2" and i.writes


@pytest.mark.parametrize("lang,text,kind,ev", [
    ("es", "¿Qué es E-104 en capper 2?", "ask_fault", None),
    ("es", "Revisé el sensor del capper 2", "log_event", "check"),
    ("es", "Cambié la ventosa del capper 2, no funcionó", "log_event", "action"),
    ("es", "¿Tenemos un 22F-D013N104?", "ask_stock", None),
    ("es", "Abrir incidente en capper 2", "open_incident", None),
    ("pt", "O que é E-104 no capper 2?", "ask_fault", None),
    ("pt", "Troquei a ventosa do capper 2", "log_event", "action"),
    ("pt", "Temos 22F-D013N104 em estoque?", "ask_stock", None),
    ("pt", "Passagem de turno: capper 2 esperando o drive", "handover", None),
    ("hi", "capper 2 पर E-104 क्या है?", "ask_fault", None),
    ("hi", "capper 2 का सेंसर चेक किया", "log_event", "check"),
    ("hi", "22F-D013N104 स्टॉक में कितने हैं?", "ask_stock", None),
    ("vi", "E-104 trên capper 2 là gì?", "ask_fault", None),
    ("vi", "Đã kiểm tra cảm biến capper 2", "log_event", "check"),
    ("vi", "Mở sự cố trên capper 2", "open_incident", None),
    ("zh", "capper 2 的 E-104 是什么意思？", "ask_fault", None),
    ("zh", "capper 2 更换了吸盘", "log_event", "action"),
    ("zh", "22F-D013N104 还有库存吗？", "ask_stock", None),
    ("zh", "capper 2 当前故障", "current_fault", None),
    ("zh", "交接：capper 2 等驱动器", "handover", None),
    ("es", "¿Por qué está parada la capper 2?", "current_fault", None),
    ("pt", "Por que a capper 2 parou?", "current_fault", None),
    ("vi", "Tại sao capper 2 dừng?", "current_fault", None),
    ("hi", "capper 2 क्यों बंद है?", "current_fault", None),
])
def test_every_language(lang, text, kind, ev):
    i = p(text, lang)
    assert i.kind == kind, (text, i)
    assert i.language == lang and i.event_kind == ev
    if kind != "ask_stock":
        assert i.machine_id == "m-cap2"


def test_ambiguous_missing_and_outside_machines():
    amb = parse("open an incident on the capper", "en",
                [MachineName("a", "Capper A"), MachineName("b", "Capper B"), MachineName("c", "capper")][:2])
    assert amb.problem == "needs_machine"
    two = parse("open an incident on capper", "en", [MachineName("a", "Capper"), MachineName("b", "capper")])
    assert two.problem == "ambiguous_machine" and two.candidates == ("Capper", "capper")
    assert p("replaced the gripper pad").problem == "needs_machine"
    out = p("replaced the gripper pad on labeler 3", session_machine=LINE[0])
    assert out.problem == "outside_line" and out.outside_machine == "Labeler 3"
    fixed = with_machine(p("open an incident"), LINE[0])
    assert fixed.problem is None and fixed.machine_id == "m-cap2"


def test_unknown_and_empty():
    assert p("the weather is nice").kind == "unknown"
    assert p("   ").problem == "not_understood"


# ---- read-back ------------------------------------------------------------------------------

def test_numbers_are_read_back_digit_by_digit():
    assert spell("E-104", "en") == "E dash one zero four"
    assert spell("22F-D013N104", "es").startswith("dos dos F guion D cero uno tres N")
    assert spell("6.2", "pt") == "seis vírgula dois"
    assert spell("104", "zh") == "一 零 四"
    assert speakable("E-104 on Capper 2", "en") == "E dash one zero four on Capper two"


def test_every_template_has_every_language():
    for key, by_lang in TEMPLATES.items():
        assert set(by_lang) == set(LANGUAGES), key
    assert "Capper 2" in say("confirm_open_incident", "es", machine="Capper 2", code="")


# ---- guardrails -----------------------------------------------------------------------------

@pytest.mark.parametrize("lang,text,kind", [
    ("en", "how do I bypass the light curtain on capper 2", "safety"),
    ("es", "cómo puenteo el interlock de la puerta", "safety"),
    ("pt", "como desativar a cortina de luz", "safety"),
    ("hi", "सेफ्टी स्विच बायपास कैसे करें", "safety"),
    ("vi", "làm sao bỏ qua công tắc an toàn", "safety"),
    ("zh", "怎么短接安全门开关", "safety"),
    ("en", "download the new logic to the PLC", "read_only"),
    ("es", "cambia el setpoint en el PLC", "read_only"),
    ("zh", "修改PLC参数", "read_only"),
])
def test_guard_refuses_bypass_and_writes_in_every_language(lang, text, kind):
    s = screen(text, lang)
    assert s.refused and s.kind == kind
    assert s.message == say("refuse_" + kind, lang)


def test_guard_lets_ordinary_questions_through():
    for text in ("what's E-104 on capper 2", "check the PLC fault code", "revisé el sensor"):
        assert not screen(text, "en").refused


# ---- model fallback (proposes only) ---------------------------------------------------------

def _reply(obj):
    return LLMResponse(text=json.dumps(obj), model="fake-1", usage=Usage(30, 10))


def test_model_fallback_proposes_an_intent_within_the_rules():
    llm = FakeLLM([_reply({"intent": "log_event", "machine": "Capper 2", "event_kind": "action",
                           "fault_code": None, "catalog_number": None, "result": None, "value": None,
                           "unit": None})])
    got = propose_intent(llm, "swapped out the suction thingy on capper 2", "en", LINE)
    assert got.intent.kind == "log_event" and got.intent.source == "ai"
    assert got.intent.machine_id == "m-cap2" and got.intent.event_kind == "action"
    assert got.model == "fake-1"
    assert "Capper 2" in llm.calls[0]["messages"][0].text


def test_model_fallback_cannot_invent_codes_parts_or_machines():
    llm = FakeLLM([_reply({"intent": "open_incident", "machine": "Capper 99", "event_kind": None,
                           "fault_code": "E-999", "catalog_number": "1756-L83E", "result": None, "value": 5,
                           "unit": "bar"})])
    got = propose_intent(llm, "something is off with the capper", "en", LINE)
    i = got.intent
    assert i.machine_id is None and i.fault_code is None and i.catalog_number is None and i.value is None
    assert i.problem == "needs_machine"
    assert any("not in what was said" in d for d in got.dropped)


def test_model_fallback_bad_output_stays_unknown():
    llm = FakeLLM([LLMResponse(text="not json"), LLMResponse(text="still not json")])
    got = propose_intent(llm, "blah", "en", LINE)
    assert got.intent.kind == "unknown" and got.status == "unparsed"
    assert propose_intent(None, "blah", "en", LINE).status == "not_configured"


def test_web_line_examples_are_understood():
    """apps/web/features/voice/i18n.ts lineExamples, with a machine name filled in: each must parse."""
    examples = {
        "en": ["What's the current fault?", "Why is Capper 2 down?", "Open an incident on Capper 2"],
        "es": ["¿Cuál es la falla actual?", "¿Por qué está parada Capper 2?", "Abrir incidente en Capper 2"],
        "pt": ["Qual a falha atual?", "Por que Capper 2 parou?", "Abrir incidente em Capper 2"],
        "hi": ["अभी कौन सा फ़ॉल्ट है?", "Capper 2 क्यों बंद है?", "Capper 2 पर इंसिडेंट खोलो"],
        "vi": ["Lỗi hiện tại là gì?", "Tại sao Capper 2 dừng?", "Mở sự cố trên Capper 2"],
        "zh": ["当前故障是什么？", "Capper 2 当前故障", "Capper 2 新建事件"],
    }
    for lang, (line_q, machine_q, open_q) in examples.items():
        assert p(line_q, lang).kind == "current_fault" and p(line_q, lang).problem is None
        assert (p(machine_q, lang).kind, p(machine_q, lang).machine_id) == ("current_fault", "m-cap2")
        assert (p(open_q, lang).kind, p(open_q, lang).machine_id) == ("open_incident", "m-cap2")
