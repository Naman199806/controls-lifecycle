"""Brief 321: the company "AI off" switch. Refuses before anything is sent; fails closed."""
from __future__ import annotations

import pytest

from ai.core import switch
from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Message


@pytest.fixture(autouse=True)
def _clean():
    old = switch.set_lookup(None)
    yield
    switch.set_lookup(old)


def client():
    return FakeLLM([LLMResponse(text="hi")])


def ask(llm):
    return llm.complete([Message("user", "x")])


def test_on_by_default_and_without_a_company():
    fake = client()
    assert switch.guard(fake) is fake                # no service installed the switch: nothing to wrap
    switch.set_lookup(lambda tid: False)
    assert ask(switch.guard(fake)).text == "hi"
    switch.set_lookup(lambda tid: True)
    assert not switch.is_off()                       # no company in this context (evals, CLI)


def test_off_company_never_reaches_the_model():
    fake = client()
    switch.set_lookup(lambda tid: tid == "a")
    llm = switch.guard(fake)                         # built before anyone knows the company
    with switch.company("a"):
        with pytest.raises(switch.AiOffError) as e:
            ask(llm)
    assert e.value.code == "AI_OFF" and fake.calls == []
    with switch.company("b"):
        assert ask(llm).text == "hi"


def test_fails_closed_when_the_setting_cannot_be_read():
    def boom(tid):
        raise RuntimeError("database down")

    switch.set_lookup(boom)
    fake = client()
    with switch.company("a"), pytest.raises(switch.AiOffError):
        ask(switch.guard(fake))
    assert fake.calls == []


def test_get_llm_refuses_an_off_company_before_building_a_client(monkeypatch):
    from ai.core.config import get_llm

    monkeypatch.setenv("AI_PROVIDER", "openai")
    monkeypatch.setattr("ai.providers.openai_client.OpenAIClient", lambda: pytest.fail("client was built"))
    switch.set_lookup(lambda tid: True)
    with switch.company("a"), pytest.raises(switch.AiOffError):
        get_llm()
