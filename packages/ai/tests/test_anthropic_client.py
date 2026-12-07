"""AnthropicClient against a mocked SDK. No network: the `anthropic` module is a stub."""
from __future__ import annotations

import base64
import sys
import types
from types import SimpleNamespace

import pytest

from ai.providers.anthropic_client import DEFAULT_MODEL, AnthropicClient, LLMProviderError
from ai.core.llm import ImagePart, Message, ToolResult, ToolSpec


# --- a tiny stand-in for the anthropic SDK -------------------------------------------------

class _APIError(Exception):
    pass


class _APIStatusError(_APIError):
    def __init__(self, status_code: int, message: str = "err"):
        super().__init__(message)
        self.status_code = status_code


class _RateLimitError(_APIStatusError):
    def __init__(self, message: str = "rate limited"):
        super().__init__(429, message)


class _InternalServerError(_APIStatusError):
    def __init__(self, status_code: int = 500, message: str = "boom"):
        super().__init__(status_code, message)


class _APIConnectionError(_APIError):
    pass


class _APITimeoutError(_APIConnectionError):
    pass


def _response(*blocks, stop_reason="end_turn", model="claude-sonnet-5-5", inp=11, out=7):
    return SimpleNamespace(
        content=list(blocks), stop_reason=stop_reason, model=model,
        usage=SimpleNamespace(input_tokens=inp, output_tokens=out),
    )


def _text(t):
    return SimpleNamespace(type="text", text=t)


def _tool_use(id_, name, input_):
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=input_)


class _Messages:
    def __init__(self, script):
        self.script = list(script)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _SDKClient:
    def __init__(self, script, **kwargs):
        self.init_kwargs = kwargs
        self.messages = _Messages(script)


@pytest.fixture
def fake_sdk(monkeypatch):
    """Install a stub `anthropic` module; returns a holder whose .script feeds the next client."""
    holder = SimpleNamespace(script=[], instances=[])
    mod = types.ModuleType("anthropic")

    def _anthropic(**kwargs):
        client = _SDKClient(holder.script, **kwargs)
        holder.instances.append(client)
        return client

    mod.Anthropic = _anthropic
    mod.APIError = _APIError
    mod.APIStatusError = _APIStatusError
    mod.RateLimitError = _RateLimitError
    mod.InternalServerError = _InternalServerError
    mod.APIConnectionError = _APIConnectionError
    mod.APITimeoutError = _APITimeoutError
    monkeypatch.setitem(sys.modules, "anthropic", mod)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.delenv("AI_MODEL", raising=False)
    return holder


def _client(**kw):
    kw.setdefault("sleep", lambda s: None)
    return AnthropicClient(**kw)


# --- configuration ---------------------------------------------------------------------------

def test_model_and_key_from_env(fake_sdk, monkeypatch):
    monkeypatch.setenv("AI_MODEL", "claude-opus-5-5")
    fake_sdk.script.append(_response(_text("ok")))
    c = _client()
    assert c.model == "claude-opus-5-5"
    c.complete([Message("user", "hi")])
    sdk = fake_sdk.instances[0]
    assert sdk.init_kwargs["api_key"] == "test-key"
    assert sdk.init_kwargs["max_retries"] == 0  # we own the retry loop
    assert sdk.init_kwargs["timeout"] == c.timeout
    assert sdk.messages.calls[0]["model"] == "claude-opus-5-5"


def test_default_model_is_current_sonnet(fake_sdk):
    assert DEFAULT_MODEL == "claude-sonnet-5-5"
    assert _client().model == DEFAULT_MODEL


def test_missing_key_raises_clear_error(fake_sdk, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(LLMProviderError, match="ANTHROPIC_API_KEY"):
        _client().complete([Message("user", "hi")])


def test_missing_sdk_raises_clear_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)  # makes `import anthropic` fail
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    with pytest.raises(LLMProviderError, match="pip install"):
        AnthropicClient().complete([Message("user", "hi")])


def test_constructing_does_not_import_sdk(monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)
    AnthropicClient()  # no error until a call is made


# --- request mapping -------------------------------------------------------------------------

def test_maps_text_images_tools_and_tool_results(fake_sdk):
    fake_sdk.script.append(_response(_text("done")))
    png = b"\x89PNG fake"
    messages = [
        Message("user", "what is on this nameplate?", images=[ImagePart("image/png", png)]),
        Message("assistant", "Let me look it up."),
        Message("user", "", tool_results=[ToolResult("tu_1", '{"found": true}'),
                                          ToolResult("tu_2", '"nope"', is_error=True)]),
    ]
    tools = [ToolSpec("lookup", "Find a part", {"type": "object", "properties": {}})]
    _client().complete(messages, system="be brief", tools=tools, max_tokens=300, temperature=0.7)

    call = fake_sdk.instances[0].messages.calls[0]
    assert call["system"] == "be brief"
    assert call["max_tokens"] == 300
    assert "temperature" not in call  # current models reject non-default sampling params
    assert call["tools"] == [{"name": "lookup", "description": "Find a part",
                              "input_schema": {"type": "object", "properties": {}}}]
    first, second, third = call["messages"]
    assert first["role"] == "user"
    assert first["content"][0] == {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png",
                   "data": base64.b64encode(png).decode("ascii")},
    }
    assert first["content"][1] == {"type": "text", "text": "what is on this nameplate?"}
    assert second == {"role": "assistant", "content": [{"type": "text", "text": "Let me look it up."}]}
    assert third["content"] == [
        {"type": "tool_result", "tool_use_id": "tu_1", "content": '{"found": true}', "is_error": False},
        {"type": "tool_result", "tool_use_id": "tu_2", "content": '"nope"', "is_error": True},
    ]


def test_omits_empty_system_and_tools(fake_sdk):
    fake_sdk.script.append(_response(_text("ok")))
    _client().complete([Message("user", "hi")])
    call = fake_sdk.instances[0].messages.calls[0]
    assert "system" not in call and "tools" not in call


# --- response mapping ------------------------------------------------------------------------

def test_maps_response_text_tool_calls_and_usage(fake_sdk):
    fake_sdk.script.append(_response(
        _text("Checking "), _text("now."), _tool_use("tu_9", "lookup", {"q": "1756-L61"}),
        stop_reason="tool_use", model="claude-sonnet-5-5-20261001", inp=120, out=45,
    ))
    r = _client().complete([Message("user", "hi")])
    assert r.text == "Checking now."
    assert len(r.tool_calls) == 1
    assert (r.tool_calls[0].id, r.tool_calls[0].name, r.tool_calls[0].input) == (
        "tu_9", "lookup", {"q": "1756-L61"})
    assert r.stop_reason == "tool_use"
    assert r.model == "claude-sonnet-5-5-20261001"
    assert (r.usage.input_tokens, r.usage.output_tokens) == (120, 45)


def test_ignores_unknown_blocks(fake_sdk):
    fake_sdk.script.append(_response(SimpleNamespace(type="thinking", thinking="..."), _text("hi")))
    assert _client().complete([Message("user", "x")]).text == "hi"


# --- retries ---------------------------------------------------------------------------------

def test_retries_on_429_and_5xx_with_backoff(fake_sdk):
    sleeps: list[float] = []
    fake_sdk.script.extend([_RateLimitError(), _InternalServerError(503), _response(_text("ok"))])
    r = AnthropicClient(sleep=sleeps.append, backoff_base=0.5).complete([Message("user", "x")])
    assert r.text == "ok"
    assert len(fake_sdk.instances[0].messages.calls) == 3
    assert len(sleeps) == 2 and sleeps[1] > sleeps[0] > 0


def test_retries_on_connection_and_timeout_errors(fake_sdk):
    fake_sdk.script.extend([_APITimeoutError("slow"), _APIConnectionError("down"), _response(_text("ok"))])
    assert _client().complete([Message("user", "x")]).text == "ok"


def test_gives_up_after_max_retries(fake_sdk):
    fake_sdk.script.extend([_RateLimitError()] * 4 + [_response(_text("never"))])
    with pytest.raises(LLMProviderError) as err:
        _client().complete([Message("user", "x")])
    assert isinstance(err.value.__cause__, _RateLimitError)
    assert len(fake_sdk.instances[0].messages.calls) == 4  # first try + 3 retries


def test_does_not_retry_client_errors(fake_sdk):
    fake_sdk.script.extend([_APIStatusError(400, "bad request"), _response(_text("never"))])
    with pytest.raises(LLMProviderError, match="400"):
        _client().complete([Message("user", "x")])
    assert len(fake_sdk.instances[0].messages.calls) == 1


def test_sdk_client_is_reused_across_calls(fake_sdk):
    fake_sdk.script.extend([_response(_text("a")), _response(_text("b"))])
    c = _client()
    c.complete([Message("user", "1")])
    c.complete([Message("user", "2")])
    assert len(fake_sdk.instances) == 1


def test_injected_sdk_client_is_used(monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)
    sdk = _SDKClient([_response(_text("injected"))])
    assert AnthropicClient(client=sdk).complete([Message("user", "x")]).text == "injected"
