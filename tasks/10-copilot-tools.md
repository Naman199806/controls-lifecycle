# 10 Maintenance copilot: tool-using Q&A over the plant's data

Goal: "Do we have a spare for the Line 3 filler drive?", "What's riskiest on this controller?",
"What does slot 3 drive in the program?" answered from tools, with every claim traceable.

Own: `services/ai/src/ai/copilot.py`, `services/ai/src/ai/tools.py`, `services/ai/tests/test_copilot.py`.
Code against `ai.llm` and `ai.fake` only. Do not import brief 07/08/09 files (parallel work).

Requirements
- `tools.py`: pure functions over an in-memory `PlantContext` (devices: list[parser.Device],
  storeroom items + matches from `parser.match_installed_base`, optional logic references as plain
  dicts). Tools: list_devices(filter), get_device(name), spares_for(device_name),
  find_by_catalog(catalog_number), devices_without_spares(). Each returns JSON-serializable data and
  a `ToolSpec` with JSON Schema.
- `copilot.py`: `answer(llm, question, ctx, history=None, max_steps=6) -> CopilotAnswer` running the
  tool loop (LLMResponse.tool_calls -> execute -> Message(tool_results=...)). Unknown tool or bad
  input -> ToolResult(is_error=True), never a crash. Stops at max_steps with a partial answer.
- System prompt: answer only from tool results; say "not in the data" otherwise; never state a part
  is compatible or safe to install (that will come from the rules engine); cite device names.
- `CopilotAnswer`: text, tool_calls_made, citations (device names / bins referenced in tool results
  that appear in the text), usage totals.
- Tests with FakeLLM scripting multi-step tool use: spare found, series mismatch explained as
  "not a valid spare", no data case, unknown tool error recovery, max_steps cutoff.
