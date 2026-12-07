"""Production `LLMClient` backed by the Anthropic Messages API.

The `anthropic` SDK is an optional extra (`pip install -e ".[anthropic]"`). It is imported
lazily on the first call, so importing this module never needs the SDK or a network.
"""
from __future__ import annotations

import base64
import os
import random
import time
from typing import Any, Callable

from ai.core.llm import LLMResponse, Message, ToolCall, ToolSpec, Usage
from parser import AppError

DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_TIMEOUT = 60.0
DEFAULT_MAX_RETRIES = 3


class LLMProviderError(AppError, RuntimeError):
    """The provider could not produce a response (config problem, bad request, retries exhausted)."""
    code = "AI_PROVIDER_UNAVAILABLE"
    retryable = True


class AnthropicClient:
    """`ai.core.llm.LLMClient` implementation for Claude.

    - Model: `model` arg, else `$AI_MODEL`, else `claude-sonnet-5-5`.
    - Key: `api_key` arg, else `$ANTHROPIC_API_KEY`.
    - Retries 429, 5xx, connection errors and timeouts up to `max_retries` times with
      exponential backoff and jitter. Other errors (4xx) fail at once.
    - `temperature` is accepted for Protocol compatibility but NOT sent: current Claude models
      reject non-default sampling parameters.
    """

    def __init__(
        self,
        model: str | None = None,
        *,
        api_key: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = 1.0,
        backoff_max: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
        client: Any = None,
    ) -> None:
        self.model = model or os.environ.get("AI_MODEL") or DEFAULT_MODEL
        self._api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.backoff_max = backoff_max
        self._sleep = sleep
        self._client = client

    # --- public API -------------------------------------------------------------------------

    def complete(
        self,
        messages: list[Message],
        *,
        system: str = "",
        tools: list[ToolSpec] | None = None,
        max_tokens: int = 2048,
        temperature: float = 0.0,  # accepted, intentionally not sent
    ) -> LLMResponse:
        client = self._get_client()
        request: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": [_to_api_message(m) for m in messages],
        }
        if system:
            request["system"] = system
        if tools:
            request["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.input_schema}
                for t in tools
            ]
        raw = self._create_with_retries(client, request)
        return _from_api_response(raw, fallback_model=self.model)

    # --- internals --------------------------------------------------------------------------

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            import anthropic
        except ImportError as e:
            raise LLMProviderError(
                "The anthropic SDK is not installed. Run: pip install -e \"packages/ai[anthropic]\"",
                retryable=False,
            ) from e
        key = self._api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise LLMProviderError("ANTHROPIC_API_KEY is not set.", retryable=False)
        self._client = anthropic.Anthropic(api_key=key, timeout=self.timeout, max_retries=0)
        return self._client

    def _create_with_retries(self, client: Any, request: dict[str, Any]) -> Any:
        attempt = 0
        while True:
            try:
                return client.messages.create(**request)
            except Exception as e:  # classified below; the SDK may be a stub in tests
                retryable, desc = _classify(e)
                if not retryable:
                    raise LLMProviderError(f"Anthropic request failed: {desc}", retryable=False) from e
                if attempt >= self.max_retries:
                    raise LLMProviderError(
                        f"Anthropic request failed after {attempt + 1} attempts: {desc}"
                    ) from e
                delay = min(self.backoff_max, self.backoff_base * (2**attempt))
                self._sleep(delay + random.uniform(0, delay * 0.1))
                attempt += 1


def _classify(e: Exception) -> tuple[bool, str]:
    """(retryable, description). Duck-typed so it works with the real SDK or a stub."""
    try:
        import anthropic
    except ImportError:
        anthropic = None  # type: ignore[assignment]
    status = getattr(e, "status_code", None)
    if isinstance(status, int):
        return (status == 429 or status >= 500), f"HTTP {status}: {e}"
    conn_types = tuple(
        t for t in (getattr(anthropic, "APIConnectionError", None),
                    getattr(anthropic, "APITimeoutError", None)) if isinstance(t, type)
    )
    if conn_types and isinstance(e, conn_types):
        return True, f"{type(e).__name__}: {e}"
    if isinstance(e, (ConnectionError, TimeoutError)):
        return True, f"{type(e).__name__}: {e}"
    return False, f"{type(e).__name__}: {e}"


def _to_api_message(m: Message) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    for tr in m.tool_results:
        content.append({"type": "tool_result", "tool_use_id": tr.tool_call_id,
                        "content": tr.content, "is_error": tr.is_error})
    for img in m.images:
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": img.media_type,
            "data": base64.b64encode(img.data).decode("ascii")}})
    if m.text:
        content.append({"type": "text", "text": m.text})
    return {"role": m.role, "content": content}


def _from_api_response(raw: Any, *, fallback_model: str) -> LLMResponse:
    texts: list[str] = []
    calls: list[ToolCall] = []
    for block in getattr(raw, "content", None) or []:
        kind = getattr(block, "type", None)
        if kind == "text":
            texts.append(block.text)
        elif kind == "tool_use":
            calls.append(ToolCall(id=block.id, name=block.name, input=dict(block.input or {})))
    usage = getattr(raw, "usage", None)
    return LLMResponse(
        text="".join(texts),
        tool_calls=calls,
        stop_reason=getattr(raw, "stop_reason", None) or "end_turn",
        usage=Usage(
            input_tokens=getattr(usage, "input_tokens", 0) or 0,
            output_tokens=getattr(usage, "output_tokens", 0) or 0,
        ),
        model=getattr(raw, "model", None) or fallback_model,
    )
