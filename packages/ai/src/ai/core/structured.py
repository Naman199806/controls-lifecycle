"""Structured (JSON) output on top of any `LLMClient`.

`complete_json` asks for JSON only, validates it with a pydantic model, and on failure re-asks
once with the validation error. It never decides anything itself: callers still apply their
deterministic post-checks to the returned object.
"""
from __future__ import annotations

import json
import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from ai.core.llm import LLMClient, LLMResponse, Message, Usage
from parser import AppError

T = TypeVar("T", bound=BaseModel)

_FENCE = re.compile(r"^\s*```[a-zA-Z0-9_-]*\s*\n?(.*?)\n?\s*```\s*$", re.DOTALL)


class StructuredOutputError(AppError, ValueError):
    """The model did not return valid JSON for the schema after one repair attempt."""
    code = "AI_OUTPUT_INVALID"

    def __init__(self, message: str, *, raw: str = "", responses: list[LLMResponse] | None = None):
        super().__init__(message)
        self.raw = raw
        self.responses = responses or []


def strip_code_fences(text: str) -> str:
    """Remove a surrounding ```json ... ``` fence, if present."""
    m = _FENCE.match(text)
    return (m.group(1) if m else text).strip()


def _schema_instruction(schema: type[BaseModel]) -> str:
    return (
        "Reply with a single JSON object only: no prose, no markdown, no code fences. "
        "It must validate against this JSON Schema:\n"
        + json.dumps(schema.model_json_schema(), separators=(",", ":"))
    )


def _parse(text: str, schema: type[T]) -> T:
    return schema.model_validate_json(strip_code_fences(text))


def complete_json(
    llm: LLMClient,
    messages: list[Message],
    schema: type[T],
    *,
    system: str = "",
    max_tokens: int = 2048,
) -> tuple[T, LLMResponse]:
    """Return `(validated object, last LLMResponse)`; its usage is the total over both attempts."""
    full_system = (system + "\n\n" if system else "") + _schema_instruction(schema)
    first = llm.complete(messages, system=full_system, max_tokens=max_tokens)
    try:
        return _parse(first.text, schema), first
    except (ValidationError, ValueError) as err:
        error = str(err)

    retry_messages = [
        *messages,
        Message(role="assistant", text=first.text or "(empty)"),
        Message(role="user", text=(
            "That reply was not valid for the schema. Error:\n" + error
            + "\nReply again with the corrected JSON object only."
        )),
    ]
    second = llm.complete(retry_messages, system=full_system, max_tokens=max_tokens)
    total = Usage(
        input_tokens=first.usage.input_tokens + second.usage.input_tokens,
        output_tokens=first.usage.output_tokens + second.usage.output_tokens,
    )
    try:
        obj = _parse(second.text, schema)
    except (ValidationError, ValueError) as err:
        raise StructuredOutputError(
            f"Model output failed {schema.__name__} validation twice: {err}",
            raw=second.text, responses=[first, second],
        ) from err
    merged = LLMResponse(text=second.text, tool_calls=second.tool_calls,
                         stop_reason=second.stop_reason, usage=total, model=second.model)
    return obj, merged
