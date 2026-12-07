import base64
import json
from types import SimpleNamespace as NS

import pytest

from ai.core.llm import ImagePart, Message, ToolResult, ToolSpec
from ai.providers.openai_client import ConfigError, OpenAIClient


class RateLimitError(Exception):
    status_code = 429


class Boom(Exception):
    pass


def make_resp(text="hi", tool_calls=None, finish="stop", pt=11, ct=7, model="m-1"):
    msg = NS(content=text, tool_calls=tool_calls)
    return NS(choices=[NS(message=msg, finish_reason=finish)],
              usage=NS(prompt_tokens=pt, completion_tokens=ct), model=model)


def tc(id_, name, args):
    return NS(id=id_, function=NS(name=name, arguments=args))


class FakeSDK:
    def __init__(self, *items):
        self.items = list(items)
        self.calls = []
        self.chat = NS(completions=NS(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        it = self.items.pop(0)
        if isinstance(it, Exception):
            raise it
        return it


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_MODEL", "m-1")


def client(*items):
    sdk = FakeSDK(*items)
    return OpenAIClient(client=sdk, sleep=lambda s: None), sdk


def test_text_reply_and_system():
    c, sdk = client(make_resp("hello"))
    r = c.complete([Message("user", "q")], system="be brief")
    assert r.text == "hello" and r.stop_reason == "end_turn" and r.model == "m-1"
    assert sdk.calls[0]["messages"][0] == {"role": "system", "content": "be brief"}
    assert sdk.calls[0]["model"] == "m-1"


def test_image_message_shape():
    c, sdk = client(make_resp())
    c.complete([Message("user", "what is this", images=[ImagePart("image/png", b"\x89PNG")])])
    content = sdk.calls[0]["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "what is this"}
    assert content[1]["image_url"]["url"] == "data:image/png;base64," + base64.b64encode(b"\x89PNG").decode()


def test_tool_call_round_trip():
    spec = ToolSpec("lookup", "find", {"type": "object", "properties": {"q": {"type": "string"}}})
    c, sdk = client(make_resp(None, [tc("c1", "lookup", '{"q": "x"}')], "tool_calls"),
                    make_resp("done"))
    r1 = c.complete([Message("user", "go")], tools=[spec])
    assert r1.stop_reason == "tool_use"
    assert r1.tool_calls[0].input == {"q": "x"} and r1.tool_calls[0].id == "c1"
    assert sdk.calls[0]["tools"][0]["function"]["parameters"] == spec.input_schema
    r2 = c.complete([Message("user", "go"), Message("assistant"),
                     Message("user", tool_results=[ToolResult("c1", '{"ok":1}')])], tools=[spec])
    assert r2.text == "done"
    msgs = sdk.calls[1]["messages"]
    assert msgs[1]["tool_calls"][0]["id"] == "c1"
    assert msgs[2] == {"role": "tool", "tool_call_id": "c1", "content": '{"ok":1}'}


def test_malformed_tool_args():
    c, _ = client(make_resp(None, [tc("c1", "lookup", "{not json")], "tool_calls"))
    r = c.complete([Message("user", "go")])
    assert r.tool_calls[0].input == {"_raw": "{not json"}


def test_missing_env(monkeypatch):
    monkeypatch.delenv("OPENAI_MODEL")
    with pytest.raises(ConfigError):
        OpenAIClient(client=object())
    monkeypatch.setenv("OPENAI_MODEL", "m-1")
    monkeypatch.delenv("OPENAI_API_KEY")
    with pytest.raises(ConfigError):
        OpenAIClient()


def test_retry_on_429_then_success():
    c, sdk = client(RateLimitError(), RateLimitError(), make_resp("ok"))
    assert c.complete([Message("user", "q")]).text == "ok"
    assert len(sdk.calls) == 3


def test_retry_gives_up_and_non_retryable_raises():
    c, sdk = client(*[RateLimitError()] * 4)
    with pytest.raises(RateLimitError):
        c.complete([Message("user", "q")])
    assert len(sdk.calls) == 4
    c, sdk = client(Boom())
    with pytest.raises(Boom):
        c.complete([Message("user", "q")])
    assert len(sdk.calls) == 1


def test_usage_and_max_tokens_mapping():
    c, _ = client(make_resp("cut", finish="length", pt=100, ct=5))
    r = c.complete([Message("user", "q")])
    assert (r.usage.input_tokens, r.usage.output_tokens) == (100, 5)
    assert r.stop_reason == "max_tokens"
