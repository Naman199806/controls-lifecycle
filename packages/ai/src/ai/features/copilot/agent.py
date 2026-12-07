"""Maintenance copilot: tool-using Q&A over plant data.

AI explains what the tools returned. It never states that a part is compatible or safe to
install; that verdict belongs to the deterministic rules engine.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Optional

from ai.core.llm import LLMClient, Message, ToolCall, ToolResult, Usage
from ai.features.copilot.tools import TOOL_SPECS, PlantContext, execute_tool

SYSTEM_PROMPT = """You are a maintenance copilot for a plant's controls data.
- Answer only from tool results. If the tools do not return the answer, say "not in the data".
- Never state or imply that a part is compatible, interchangeable or safe to install. That verdict
  comes from the rules engine, not from you. You may report stock and series facts the tools return.
- A series mismatch is "not a valid spare"; explain the mismatch, do not call it a spare.
- Cite device names (and bin locations) exactly as they appear in tool results.
- You have read-only access. Never suggest you changed anything in a plant system."""


@dataclass
class CopilotAnswer:
    text: str
    tool_calls_made: list[ToolCall] = field(default_factory=list)
    citations: list[str] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    truncated: bool = False


_NAME_KEYS = {"name", "device", "device_name"}
_BIN_KEYS = {"bins", "bin_location"}


def _collect(node: Any, out: set[str]) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            if k in _NAME_KEYS and isinstance(v, str):
                out.add(v)
            elif k in _BIN_KEYS:
                out.update(x for x in (v if isinstance(v, list) else [v]) if isinstance(x, str))
            else:
                _collect(v, out)
    elif isinstance(node, list):
        for v in node:
            _collect(v, out)


def _run_call(ctx: PlantContext, call: ToolCall) -> tuple[ToolResult, Optional[Any]]:
    try:
        data = execute_tool(ctx, call.name, call.input)
    except KeyError:
        return ToolResult(call.id, json.dumps({"error": f"unknown tool {call.name!r}"}), True), None
    except (ValueError, TypeError) as e:
        return ToolResult(call.id, json.dumps({"error": f"bad input: {e}"}), True), None
    return ToolResult(call.id, json.dumps(data)), data


def answer(llm: LLMClient, question: str, ctx: PlantContext,
           history: Optional[list[Message]] = None, max_steps: int = 6) -> CopilotAnswer:
    messages = list(history or []) + [Message("user", question)]
    made: list[ToolCall] = []
    known: set[str] = set()
    usage = Usage()
    text, truncated = "", False

    for step in range(max_steps):
        resp = llm.complete(messages, system=SYSTEM_PROMPT, tools=TOOL_SPECS)
        usage.input_tokens += resp.usage.input_tokens
        usage.output_tokens += resp.usage.output_tokens
        if resp.text:
            text = resp.text
        if not resp.tool_calls:
            break
        messages.append(Message("assistant", resp.text))
        results = []
        for call in resp.tool_calls:
            made.append(call)
            result, data = _run_call(ctx, call)
            if data is not None:
                _collect(data, known)
            results.append(result)
        messages.append(Message("user", tool_results=results))
    else:
        truncated = True
        text = (text + "\n\n" if text else "") + (
            f"[Stopped after {max_steps} tool steps; this answer is partial.]")

    low = text.lower()
    citations = sorted(c for c in known if c and c.lower() in low)
    return CopilotAnswer(text, made, citations, usage, truncated)
