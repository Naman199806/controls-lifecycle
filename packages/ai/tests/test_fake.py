from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Message


def test_fake_returns_in_order_and_records():
    llm = FakeLLM([LLMResponse(text="a"), LLMResponse(text="b")])
    assert llm.complete([Message("user", "hi")]).text == "a"
    assert llm.complete([Message("user", "again")], system="s").text == "b"
    assert len(llm.calls) == 2 and llm.calls[1]["system"] == "s"
