"""Note translation and problem names (brief 165): display only. FakeLLM only, never the network.

Fixed post-checks drop a translation or a name that invents a number or talks about ranking, minutes or safety."""
from __future__ import annotations

import json

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Usage
from ai.features.note_translate import FEATURE, LABEL, check, label_group, translate

SLIP = "ΠΑΤΙΝΑΡΕΙ Ο ΜΕΤΑΦ. ΕΞΟΔΟΥ ΣΤΗ ΓΡΑΜΜΗ 5-6"
BRICKS = "ΣΠΑΣΜΕΝΑ ΤΟΥΒΛΑ"


def reply(obj, model="fake-model-1"):
    return LLMResponse(text=json.dumps(obj, ensure_ascii=False), model=model, usage=Usage(300, 60))


def test_translates_each_note_and_keeps_the_notes_order_and_spelling():
    llm = FakeLLM([reply({"translations": [{"id": "N2", "text": "Broken bricks"},
                                           {"id": "N1", "text": "Exit transfer car slipping on lines 5-6"}]})])
    out = translate(llm, [SLIP, BRICKS, SLIP, "  "])
    assert out.ai_status == "ok" and out.model == "fake-model-1"
    assert [(t.note, t.text) for t in out.translations] == [
        (SLIP, "Exit transfer car slipping on lines 5-6"), (BRICKS, "Broken bricks")]
    prompt = llm.calls[0]["messages"][0].text
    assert f"[N1] {SLIP}" in prompt and f"[N2] {BRICKS}" in prompt and "Greek" in prompt
    assert FEATURE == "note_translate" and "display only" in LABEL


def test_drops_a_translation_that_invents_a_number_or_ranks_and_keeps_the_rest():
    llm = FakeLLM([reply({"translations": [{"id": "N1", "text": "Exit transfer car slipping on line 7"},
                                           {"id": "N2", "text": "Broken bricks, top priority"}]})])
    out = translate(llm, [SLIP, BRICKS, "ΚΑΔΕΝΑ"])
    a, b, c = out.translations
    assert a.text is None and "7" in a.message
    assert b.text is None and "priority" in b.message
    assert c.text is None and c.message == "no translation returned"
    assert out.ai_status == "ok"                           # the notes are simply shown as written


def test_no_provider_or_a_bad_reply_leaves_the_notes_as_written():
    assert translate(None, [BRICKS]).ai_status == "not_configured"
    assert translate(FakeLLM([LLMResponse(text="not json")]), [BRICKS]).ai_status == "failed"

    class Down:
        def complete(self, *a, **k):
            raise TimeoutError("provider down")

    assert translate(Down(), [BRICKS]).ai_status == "failed"


def test_names_a_group_in_plain_words():
    llm = FakeLLM([reply({"label": "Dryer exit transfer car slipping, lines 5 and 6"})])
    out = label_group(llm, [SLIP, "ΠΑΤΙΝΑΡΕΙ Ο ΜΕΤΑΦ. ΕΞΟΔΟΥ ΣΤΗ ΘΕΣΗ 5-6"], where="DRYER")
    assert out.ai_status == "ok" and out.text == "Dryer exit transfer car slipping, lines 5 and 6"
    assert "Location: DRYER" in llm.calls[0]["messages"][0].text


def test_drops_a_name_that_sets_minutes_or_claims_safety():
    out = label_group(FakeLLM([reply({"label": "Slipping car, 45 minutes a day"})]), [SLIP], where="DRYER")
    assert out.ai_status == "failed" and out.text is None
    out = label_group(FakeLLM([reply({"label": "Replace with a compatible roller"})]), [SLIP], where="DRYER")
    assert out.ai_status == "failed" and "compatible" in out.message


def test_check_rule():
    assert check("Second carrier chain broke", ["ΓΡΑΜΜΗ ΚΑΡΕΛΙΝΩΝ 2ο ΚΑΡΕΛΙΝΟ ΕΣΠΑΣΕ Η ΚΑΔΕΝΑ"]) is None
    assert check("Line 5,6", ["ΓΡΑΜΜΗ 5-6"]) is None
    assert check("", ["x"]) == "empty text"
    assert check("rank 1 problem", ["x 1"]).startswith("it says 'rank'")
