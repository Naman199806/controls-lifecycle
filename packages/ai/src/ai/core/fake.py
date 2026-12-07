"""Scripted LLM for tests. Returns queued responses in order and records every call."""
from __future__ import annotations

from typing import Optional

from ai.core.llm import LLMResponse, Message, ToolSpec


class FakeLLM:
    def __init__(self, responses: list[LLMResponse]):
        self._responses = list(responses)
        self.calls: list[dict] = []

    def complete(self, messages: list[Message], *, system: str = "",
                 tools: Optional[list[ToolSpec]] = None, max_tokens: int = 2048,
                 temperature: float = 0.0) -> LLMResponse:
        self.calls.append({"messages": messages, "system": system, "tools": tools})
        if not self._responses:
            raise AssertionError("FakeLLM ran out of scripted responses")
        return self._responses.pop(0)
