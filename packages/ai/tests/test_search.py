"""Search in a person's own words (brief 355). Synthetic SAMPLE data, FakeEmbedder only, no network."""
from __future__ import annotations

from dataclasses import replace

import pytest

from ai.core import switch
from ai.core.embed import EmbedResult, FakeEmbedder, get_embedder, set_embedder_factory
from ai.features.troubleshoot import search, search_evals
from ai.features.troubleshoot.plant_words import GROUPS
from ai.features.troubleshoot.search_corpus import context
from ai.features.troubleshoot.tools import (
    MachineContext, ManualPage, search_line_main, search_manuals, similar_work_orders,
)


def pages(result) -> list[tuple[str, int]]:
    return [(p["source_id"].split(":")[1], p["page"]) for p in result.get("passages", [])]


def one_page(*lines: str) -> MachineContext:
    return MachineContext("m", "SAMPLE", manual_pages=[ManualPage("d", "SAMPLE manual", 1, lines)])


@pytest.mark.parametrize("question", [
    "the gripper won't shut", "the jaws don't close", "la mordaza no cierra", "LA PINZA NO CIERRA"])
def test_own_words_and_spanish_find_the_english_page(question):
    assert ("d-cp40", 3) in pages(search_manuals(context(), question))


@pytest.mark.parametrize("a,b", [("slip", "slippage"), ("slipping", "slips"), ("vibración", "vibracion"),
                                 ("shaking", "vibration"), ("clamp", "jaws"), ("botellas", "bottle")])
def test_stems_accents_and_plant_words_meet(a, b):
    assert search.concepts(a) == search.concepts(b) != frozenset()


def test_a_plant_word_is_in_one_group_only():
    seen: dict[str, str] = {}
    for name, words in GROUPS.items():
        for w in words:
            assert seen.setdefault(search.fold(w), name) == name, f"{w!r} is in {seen[search.fold(w)]} and {name}"


def test_cap_and_clogged_stay_apart_in_spanish():
    assert search.concepts("tapa") != search.concepts("tapada")


def test_a_fault_code_matches_exactly_and_comes_first():
    ctx = one_page("Encoder lost after cleaning", "x", "y", "z", "E-102  Encoder lost  Loose plug  Reseat X5")
    got = search_manuals(ctx, "E-102 encoder lost")["passages"]
    assert got[0]["line"] == 5
    assert search_manuals(ctx, "e102")["passages"][0]["line"] == 5


@pytest.mark.parametrize("asked", ["E-199", "E-10", "E-1020", "E-102A"])
def test_a_near_code_is_never_offered(asked):
    ctx = one_page("E-102  Encoder lost  Loose plug  Reseat X5")
    assert search_manuals(ctx, asked)["count"] == 0
    assert search_manuals(ctx, f"{asked} encoder lost")["count"] == 0


def test_near_catalog_number_is_refused():
    assert search_manuals(context(), "PK7-BLT-901")["count"] == 0
    assert ("d-pk7", 5) in pages(search_manuals(context(), "PK7-BLT-900"))


def test_one_shared_word_is_not_an_answer():
    for question in ("shrink tunnel temperature too high", "metal detector rejects every product"):
        out = search_manuals(context(), question)
        assert out["count"] == 0 and out["note"] == "not in the manuals on file for this machine"


def test_every_result_carries_its_page_and_exact_words():
    ctx = context()
    lines = {(p.document_id, p.page): p.lines for p in ctx.manual_pages}
    for p in search_manuals(ctx, "la mordaza no cierra")["passages"]:
        doc = p["source_id"].split(":")[1]
        assert all(ln in [x.strip() for x in lines[(doc, p["page"])]] for ln in p["text"].split("\n"))
        assert p["quote"] in p["text"]


def test_same_search_for_line_main_and_work_orders():
    ctx = context()
    assert search_line_main(ctx, "hay una fuga de aceite en el reductor")["sources"][0]["source_id"] \
        == "linemain:lm-es-aceite"
    assert [w.id for w in similar_work_orders(ctx, "las etiquetas salen arrugadas")] == ["WO-2047"]


def test_find_lists_line_main_before_manuals():
    got = search.find(context(), "flaps open after gluing")
    assert [f.kind for f in got][0] == "line_main" and "manual" in [f.kind for f in got]
    assert all(f.quote for f in got) and all(f.page for f in got if f.kind == "manual")


def test_find_never_offers_a_bypass_passage():
    ctx = one_page("Guard door stays open", "Jumper the door switch to keep the machine running.")
    assert not any("Jumper" in f.quote for f in search.find(ctx, "guard door open"))


# ---- step 2: by meaning -------------------------------------------------------------------

def meaning_for(ctx: MachineContext, embedder) -> MachineContext:
    chunks = search.passages(ctx.manual_pages)
    vectors = embedder.embed([c.text for c in chunks]).vectors

    def near(query: str):
        q = embedder.embed([query]).vectors[0]
        return {c.key: search.cosine(q, v) for c, v in zip(chunks, vectors)}

    return replace(ctx, meaning=near, min_similarity=embedder.min_similarity)


def test_meaning_finds_what_words_do_not():
    ctx = one_page("Product sags between the rollers", "Raise roller 3.")
    fake = FakeEmbedder(meanings={"droops": "sags"}, min_similarity=0.25)
    assert search_manuals(ctx, "it droops")["count"] == 0
    assert pages(search_manuals(meaning_for(ctx, fake), "it droops")) == [("d", 1)]


def test_weak_on_both_is_still_refused():
    ctx = meaning_for(context(), FakeEmbedder())
    assert search_manuals(ctx, "forklift battery will not charge")["count"] == 0


def test_meaning_never_overrides_the_near_code_rule():
    ctx = meaning_for(one_page("E-102  Encoder lost  Loose plug  Reseat X5"), FakeEmbedder())
    assert search_manuals(ctx, "E-199 encoder lost")["count"] == 0


def test_a_meaning_search_that_fails_falls_back_to_words():
    def boom(query):
        raise TimeoutError

    ctx = replace(context(), meaning=boom, min_similarity=0.5)
    assert ("d-cp40", 3) in pages(search_manuals(ctx, "clamp does not close"))


def test_no_provider_is_configured_by_default():
    assert get_embedder() is None


def test_nothing_is_sent_when_ai_is_off():
    fake = FakeEmbedder()
    old = switch.set_lookup(lambda cid: True)
    set_embedder_factory(lambda: fake)
    try:
        with switch.company("c1"):
            assert get_embedder() is None
        with switch.company("c2"):
            switch.set_lookup(lambda cid: False)
            client = get_embedder()
            assert isinstance(client.embed(["a"]), EmbedResult)
            switch.set_lookup(lambda cid: True)        # turned off after the client was built
            with pytest.raises(switch.AiOffError):
                client.embed(["b"])
        assert fake.texts == ["a"]
    finally:
        set_embedder_factory(None)
        switch.set_lookup(old)


# ---- the measured set ---------------------------------------------------------------------

def test_the_question_set_is_big_enough():
    from ai.features.troubleshoot.search_questions import QUESTIONS

    assert len(QUESTIONS) >= 60
    assert {q[1] for q in QUESTIONS} == {"en", "es"}
    assert any(not q[3] for q in QUESTIONS) and len({q[0] for q in QUESTIONS}) == len(QUESTIONS)


def test_measured_search_does_not_get_worse():
    """Floors against the search before brief 355: 28/52 right, 7 wrong answers, 17/20 refused."""
    s = search_evals.run()
    assert s.right >= 48 and s.wrong <= 4 and s.refused_right >= 19, s.misses


@pytest.mark.parametrize("name", ["field", "held-out"])
def test_questions_written_by_someone_else_are_mostly_not_answered_wrongly(name):
    """The search before brief 355 gave 8 wrong answers and refused 5 of 12 on the field set."""
    s = search_evals.run(search_evals.load(name))
    assert s.answerable >= 20 and s.unanswerable >= 8
    assert s.wrong <= 5 and s.refused_right >= s.unanswerable - 3, s.misses


@pytest.mark.parametrize("typed", ["botles", "tapas", "modraza"])
def test_a_typing_slip_or_a_plural_still_counts(typed):
    assert search.concepts(typed) <= {"bottle", "cap", "clamp"} and search.concepts(typed)


def test_a_typing_slip_never_joins_two_real_words():
    assert search.concepts("crate") != search.concepts("crack")
