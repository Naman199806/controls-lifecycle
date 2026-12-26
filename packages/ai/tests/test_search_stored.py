"""Words worked out once and stored, and "might be this page" (brief 356). Synthetic SAMPLE data, no network."""
from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from ai.features.troubleshoot import attach_might_be, search, search_evals
from ai.features.troubleshoot.plant_words import GROUPS
from ai.features.troubleshoot.search_corpus import context
from ai.features.troubleshoot.tools import MachineContext, ManualPage


def stored(ctx: MachineContext) -> MachineContext:
    """``ctx`` as the API builds it from stored rows: through JSON, one document at a time."""
    pages = []
    for doc in dict.fromkeys(p.document_id for p in ctx.manual_pages):
        mine = [p for p in ctx.manual_pages if p.document_id == doc]
        data = json.loads(json.dumps(search.encode_pages(
            SimpleNamespace(number=p.page, lines=p.lines) for p in mine)))
        pages += [ManualPage(doc, mine[0].title, s.number, s.lines, s.words) for s in search.decode_pages(data)]
    return replace(ctx, manual_pages=pages)


def one_page(*lines: str) -> MachineContext:
    return MachineContext("m", "SAMPLE", manual_pages=[ManualPage("d", "SAMPLE manual", 1, lines)])


def answer(question: str, code=None, **over):
    base = dict(question=question, fault_code=code, refused=False, causes=[], checks=[], fix_steps=[], safety=[],
                not_covered="x", not_covered_translated=None)
    return SimpleNamespace(**{**base, **over})


def might(ctx: MachineContext, question: str, code=None, found=()):
    return attach_might_be(ctx, answer(question, code), list(found))


# ---- stored words ----------------------------------------------------------------------------

def test_stored_words_give_the_same_results_as_reading_the_pages():
    plain, fast = context(), stored(context())
    from ai.features.troubleshoot.search_questions import QUESTIONS

    for _, _, question, _ in QUESTIONS:
        assert search_evals.results(fast, question) == search_evals.results(plain, question), question
        assert might(fast, question) == might(plain, question), question


def test_stored_pages_are_not_worked_out_again(monkeypatch):
    fast = stored(context())
    seen: list[str] = []
    real = search.words

    def counting(text, typed=True):
        if not typed:
            seen.append(text)
        return real(text, typed)

    monkeypatch.setattr(search, "words", counting)
    search.find(fast, "the clamp does not close")
    manual_lines = {ln for p in fast.manual_pages for ln in p.lines if ln}
    assert not manual_lines & set(seen)


def test_the_words_version_follows_the_rules(monkeypatch):
    assert search.words_version() == search.WORDS_VERSION
    monkeypatch.setitem(GROUPS, "clamp", [*GROUPS["clamp"], "vise"])
    assert search.words_version() != search.WORDS_VERSION


def test_no_word_group_name_holds_a_space():
    assert not [n for n in GROUPS if " " in n]


def test_stored_text_is_safe_for_the_database():
    data = search.encode_pages([SimpleNamespace(number=1, lines=("clamp\x00 jam", "bad \ud800 char"))])
    text = json.dumps(data, ensure_ascii=False)
    text.encode("utf-8")
    assert "\\u0000" not in text


def test_empty_pages_round_trip():
    pages = search.decode_pages(search.encode_pages([SimpleNamespace(number=3, lines=())]))
    assert [(p.number, p.lines) for p in pages] == [(3, ())]


# ---- might be this page ----------------------------------------------------------------------

WEAK = ("Grease the turret gear every 250 hours with food grade grease.", "Wipe off the excess.")


def test_a_weak_match_is_offered_apart_and_never_as_the_answer():
    ctx = one_page(*WEAK)
    question = "gear clatters oddly"
    assert search.find(ctx, question) == []
    got = might(ctx, question)
    assert [(g.kind, g.page) for g in got] == [("manual", 1)]
    assert WEAK[0] in got[0].quote


def test_nothing_shared_offers_nothing():
    assert might(one_page(*WEAK), "forklift battery will not charge") == []


def test_no_might_be_when_something_already_answers():
    ctx = context()
    found = search.find(ctx, "the clamp does not close")
    assert found and might(ctx, "the clamp does not close", found=found) == []
    a = answer("gear clatters oddly", causes=["x"])
    assert attach_might_be(one_page(*WEAK), a, []) == []
    a = answer("gear clatters oddly", refused=True)
    assert attach_might_be(one_page(*WEAK), a, []) == []


@pytest.mark.parametrize("asked", [
    "E-199 gear clatters", "PK7-BLT-901 gear clatters", "code 45 gear clatters",
    "440-124 gear clatters", "gear 6205 clatters"])
def test_a_code_or_part_number_is_never_offered_a_near_page(asked):
    ctx = one_page("E-102 gear  Grease the gear", "Part PK7-BLT-900, 440-123, bearing 6204", *WEAK)
    assert might(ctx, asked) == []


def test_a_fault_code_field_never_gets_a_might_be():
    assert might(one_page(*WEAK), "gear clatters oddly", code="17") == []


def test_might_be_never_offers_a_bypass_passage():
    ctx = one_page("Jumper the door switch to keep the gear running.")
    assert might(ctx, "gear clatters oddly") == []


def test_might_be_lists_a_page_once_and_at_most_two():
    pages = [ManualPage("d", "SAMPLE", n, (WEAK[0], "x", "x", "x", "x", "x", WEAK[0])) for n in range(1, 6)]
    pages += [ManualPage("d", "SAMPLE", n, ("Unrelated filler text.",) * 7) for n in range(6, 40)]
    got = might(MachineContext("m", "S", manual_pages=pages), "gear clatters oddly")
    assert len(got) == 2 and len({g.page for g in got}) == 2


def test_a_hands_on_might_be_brings_its_safety_lines():
    a = answer("gear clatters oddly")
    assert attach_might_be(one_page("Remove the guard and grease the gear by hand."), a, [])
    assert a.safety and a.not_covered == "x"
