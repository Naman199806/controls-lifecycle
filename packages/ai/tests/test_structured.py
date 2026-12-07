from typing import Optional

import pytest
from pydantic import BaseModel

from ai.core.fake import FakeLLM
from ai.core.llm import LLMResponse, Message, Usage
from ai.core.structured import StructuredOutputError, complete_json, strip_code_fences


class Part(BaseModel):
    catalog_number: str
    quantity: int
    note: Optional[str] = None


def resp(text, i=10, o=5):
    return LLMResponse(text=text, usage=Usage(i, o), model="fake")


MSGS = [Message(role="user", text="Extract the part.")]


def test_valid_first_try():
    llm = FakeLLM([resp('{"catalog_number": "1756-L61", "quantity": 2}')])
    obj, r = complete_json(llm, MSGS, Part, system="You extract parts.")
    assert obj == Part(catalog_number="1756-L61", quantity=2)
    assert r.usage.input_tokens == 10
    assert len(llm.calls) == 1
    sys = llm.calls[0]["system"]
    assert sys.startswith("You extract parts.") and "JSON" in sys and "catalog_number" in sys


def test_strips_code_fences():
    llm = FakeLLM([resp('```json\n{"catalog_number": "X", "quantity": 1}\n```')])
    obj, _ = complete_json(llm, MSGS, Part)
    assert obj.catalog_number == "X"


@pytest.mark.parametrize("raw,expected", [
    ('```\n{"a": 1}\n```', '{"a": 1}'),
    ('  ```JSON\n{"a": 1}```  ', '{"a": 1}'),
    ('{"a": 1}', '{"a": 1}'),
])
def test_strip_code_fences(raw, expected):
    assert strip_code_fences(raw) == expected


def test_repairs_once_with_validation_error():
    llm = FakeLLM([
        resp('{"catalog_number": "X", "quantity": "lots"}'),
        resp('{"catalog_number": "X", "quantity": 3}', i=20, o=7),
    ])
    obj, r = complete_json(llm, MSGS, Part)
    assert obj.quantity == 3
    assert r.usage.input_tokens == 30 and r.usage.output_tokens == 12
    retry = llm.calls[1]["messages"]
    assert [m.role for m in retry] == ["user", "assistant", "user"]
    assert retry[1].text == '{"catalog_number": "X", "quantity": "lots"}'
    assert "quantity" in retry[2].text


def test_non_json_then_valid():
    llm = FakeLLM([resp("Sure! Here it is."), resp('{"catalog_number": "Y", "quantity": 1}')])
    obj, _ = complete_json(llm, MSGS, Part)
    assert obj.catalog_number == "Y"


def test_raises_after_second_failure():
    llm = FakeLLM([resp("nope"), resp('{"quantity": 1}')])
    with pytest.raises(StructuredOutputError) as ei:
        complete_json(llm, MSGS, Part)
    assert ei.value.raw == '{"quantity": 1}'
    assert len(ei.value.responses) == 2
    assert len(llm.calls) == 2


def test_does_not_mutate_input_messages():
    msgs = list(MSGS)
    llm = FakeLLM([resp("bad"), resp('{"catalog_number": "Z", "quantity": 1}')])
    complete_json(llm, msgs, Part)
    assert len(msgs) == 1
