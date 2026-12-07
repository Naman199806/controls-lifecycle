# 11 OpenAI client (second provider behind LLMClient)

Goal: run every AI feature on OpenAI as well as Anthropic, selected by config. Model-agnostic is
part of the product story and lets us pick the best/cheapest model per task from eval results.

Own: `services/ai/src/ai/openai_client.py`, `services/ai/tests/test_openai_client.py`.
Do NOT edit `ai/llm.py`, `ai/fake.py`, `pyproject.toml`, or brief 07's files (parallel work).
List needed deps (`openai>=1.50` as an optional extra) under Integration notes.

Requirements
- `OpenAIClient(LLMClient)` implementing `complete(...)` exactly per `ai/llm.py`.
- Key from env `OPENAI_API_KEY`, model from env `OPENAI_MODEL` (required; raise a clear
  `ConfigError` if missing; do not hardcode model ids anywhere else). Optional `OPENAI_BASE_URL`.
- Map: Message.text + ImagePart (base64 data URL, image input) -> chat messages; system -> system/
  developer message; ToolSpec -> function tools with JSON Schema; model tool calls -> ToolCall
  (parse arguments JSON; malformed args -> ToolCall with input {"_raw": ...} so the copilot can
  return an error result); Message.tool_results -> tool role messages keyed by tool_call_id.
- Return LLMResponse with text, tool_calls, stop_reason normalized to end_turn | tool_use |
  max_tokens, Usage(input_tokens, output_tokens), model.
- Retries with backoff on 429/5xx/timeouts (max 3), request timeout 60 s. Import `openai` lazily.
- Never log the key or full prompts. Log only model, token counts, latency.
- Tests mock the SDK (no network): text reply, image message shape, tool call round trip,
  malformed tool args, missing env -> ConfigError, retry on 429 then success, usage mapping.
