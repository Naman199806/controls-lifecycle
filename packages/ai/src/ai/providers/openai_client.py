"""OpenAI implementation of `LLMClient` (chat completions API).

Config comes from the environment: OPENAI_API_KEY, OPENAI_MODEL (required),
OPENAI_BASE_URL (optional). The `openai` package is imported lazily so the rest of
the service works without the optional extra installed.

Logging: model, token counts and latency only. Never the key or prompt content.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import time
from typing import Any, Callable, Optional

from ai.core.llm import LLMResponse, Message, ToolCall, ToolSpec, Usage
from ai.core.config import ProviderConfigError

log = logging.getLogger(__name__)

MAX_RETRIES = 3
TIMEOUT_S = 60.0
_STOP_MAP = {"stop": "end_turn", "tool_calls": "tool_use", "function_call": "tool_use",
             "length": "max_tokens"}


class ConfigError(ProviderConfigError):
    """Missing or invalid provider configuration."""


def _is_retryable(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status == 429 or status >= 500
    name = type(exc).__name__
    return name in {"APITimeoutError", "APIConnectionError", "RateLimitError",
                    "InternalServerError"} or isinstance(exc, TimeoutError)


class OpenAIClient:
    def __init__(self, *, client: Any = None, sleep: Callable[[float], None] = time.sleep):
        self.model = os.environ.get("OPENAI_MODEL", "").strip()
        if not self.model:
            raise ConfigError("OPENAI_MODEL is not set; choose a model explicitly.")
        self._sleep = sleep
        # tool_call_id -> (name, raw arguments JSON): Message has no slot for the
        # assistant's tool calls, but OpenAI requires them before tool results.
        self._calls: dict[str, tuple[str, str]] = {}
        if client is not None:
            self._client = client
            return
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise ConfigError("OPENAI_API_KEY is not set.")
        try:
            import openai
        except ImportError as e:  # pragma: no cover
            raise ConfigError("The 'openai' package is not installed "
                              "(pip install 'ai[openai]').") from e
        kwargs: dict[str, Any] = {"api_key": api_key, "timeout": TIMEOUT_S, "max_retries": 0}
        base = os.environ.get("OPENAI_BASE_URL", "").strip()
        if base:
            kwargs["base_url"] = base
        self._client = openai.OpenAI(**kwargs)

    # -- request mapping -------------------------------------------------
    def _to_messages(self, messages: list[Message], system: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if system:
            out.append({"role": "system", "content": system})
        for m in messages:
            if m.role == "user":
                for r in m.tool_results:
                    out.append({"role": "tool", "tool_call_id": r.tool_call_id,
                                "content": ("ERROR: " + r.content) if r.is_error else r.content})
                if m.images:
                    parts: list[dict[str, Any]] = []
                    if m.text:
                        parts.append({"type": "text", "text": m.text})
                    for img in m.images:
                        b64 = base64.b64encode(img.data).decode("ascii")
                        parts.append({"type": "image_url",
                                      "image_url": {"url": f"data:{img.media_type};base64,{b64}"}})
                    out.append({"role": "user", "content": parts})
                elif m.text or not m.tool_results:
                    out.append({"role": "user", "content": m.text})
            else:
                msg: dict[str, Any] = {"role": "assistant", "content": m.text or None}
                out.append(msg)
        # Attach remembered tool calls to the assistant message preceding tool results.
        for i, msg in enumerate(out):
            if msg["role"] != "tool":
                continue
            j = i
            ids = []
            while j < len(out) and out[j]["role"] == "tool":
                ids.append(out[j]["tool_call_id"])
                j += 1
            k = i - 1
            if k >= 0 and out[k]["role"] == "assistant" and "tool_calls" not in out[k]:
                known = [t for t in ids if t in self._calls]
                out[k]["tool_calls"] = [
                    {"id": t, "type": "function",
                     "function": {"name": self._calls[t][0], "arguments": self._calls[t][1]}}
                    for t in known]
                if not known:
                    del out[k]["tool_calls"]
        return out

    @staticmethod
    def _to_tools(tools: list[ToolSpec]) -> list[dict[str, Any]]:
        return [{"type": "function",
                 "function": {"name": t.name, "description": t.description,
                              "parameters": t.input_schema}} for t in tools]

    # -- LLMClient -------------------------------------------------------
    def complete(self, messages: list[Message], *, system: str = "",
                 tools: Optional[list[ToolSpec]] = None, max_tokens: int = 2048,
                 temperature: float = 0.0) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": self._to_messages(messages, system),
            "max_completion_tokens": max_tokens,
            "temperature": temperature,
            "timeout": TIMEOUT_S,
        }
        if tools:
            kwargs["tools"] = self._to_tools(tools)

        start = time.monotonic()
        attempt = 0
        while True:
            try:
                resp = self._client.chat.completions.create(**kwargs)
                break
            except Exception as e:
                if attempt >= MAX_RETRIES or not _is_retryable(e):
                    raise
                attempt += 1
                log.warning("openai retry %d/%d (%s)", attempt, MAX_RETRIES, type(e).__name__)
                self._sleep(min(2 ** (attempt - 1), 8))

        choice = resp.choices[0]
        msg = choice.message
        calls: list[ToolCall] = []
        for tc in getattr(msg, "tool_calls", None) or []:
            raw = tc.function.arguments or ""
            try:
                parsed = json.loads(raw) if raw else {}
                if not isinstance(parsed, dict):
                    raise ValueError("arguments not an object")
            except ValueError:
                parsed = {"_raw": raw}
            self._calls[tc.id] = (tc.function.name, raw if isinstance(raw, str) else "{}")
            calls.append(ToolCall(id=tc.id, name=tc.function.name, input=parsed))
        stop = "tool_use" if calls else _STOP_MAP.get(choice.finish_reason or "stop", "end_turn")
        u = getattr(resp, "usage", None)
        usage = Usage(input_tokens=getattr(u, "prompt_tokens", 0) or 0,
                      output_tokens=getattr(u, "completion_tokens", 0) or 0)
        model = getattr(resp, "model", None) or self.model
        log.info("openai model=%s in=%d out=%d latency_ms=%d", model, usage.input_tokens,
                 usage.output_tokens, int((time.monotonic() - start) * 1000))
        return LLMResponse(text=msg.content or "", tool_calls=calls, stop_reason=stop,
                           usage=usage, model=model)
