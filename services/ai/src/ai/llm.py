"""Shared LLM interface. Lead-owned: briefs code against this, do not change it in a task PR.

Every AI feature takes an `LLMClient` so tests run on `FakeLLM` with no network and
the provider (Anthropic today) can be swapped without touching features.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional, Protocol


@dataclass
class ImagePart:
    media_type: str  # "image/jpeg" | "image/png" | "image/webp"
    data: bytes


@dataclass
class Message:
    role: Literal["user", "assistant"]
    text: str = ""
    images: list[ImagePart] = field(default_factory=list)
    # Tool round-trips (copilot): results the app produced for a previous tool call.
    tool_results: list["ToolResult"] = field(default_factory=list)


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]  # JSON Schema


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass
class ToolResult:
    tool_call_id: str
    content: str  # JSON text
    is_error: bool = False


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = "end_turn"
    usage: Usage = field(default_factory=Usage)
    model: str = ""


class LLMClient(Protocol):
    def complete(
        self,
        messages: list[Message],
        *,
        system: str = "",
        tools: Optional[list[ToolSpec]] = None,
        max_tokens: int = 2048,
        temperature: float = 0.0,
    ) -> LLMResponse: ...
