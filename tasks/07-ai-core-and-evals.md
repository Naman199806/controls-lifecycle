# 07 AI core: Anthropic client, structured output, eval harness

Goal: the production implementation behind `ai.llm.LLMClient`, plus the evaluation harness we use
to prove accuracy to customers and investors.

Own: `services/ai/src/ai/anthropic_client.py`, `services/ai/src/ai/structured.py`,
`services/ai/src/ai/evals/**`, `services/ai/tests/test_anthropic_client.py`,
`services/ai/tests/test_structured.py`, `services/ai/tests/test_evals.py`, `services/ai/evals/**`
(golden sets), `services/ai/README.md`.
Do NOT edit `ai/llm.py`, `ai/fake.py` or `pyproject.toml` (lead-owned; list needed deps under Integration notes).

Requirements
- `AnthropicClient(LLMClient)`: maps Message/ImagePart/ToolSpec/ToolResult to the Anthropic Messages
  API; model from env `AI_MODEL` (default a current Sonnet model id), key from `ANTHROPIC_API_KEY`.
  Retries with backoff on 429/5xx (max 3), timeout, returns Usage. Import `anthropic` lazily so the
  package works without it. Unit tests mock the SDK; no network in tests.
- `structured.py`: `complete_json(llm, messages, schema: type[BaseModel], system=...) -> (obj, LLMResponse)`.
  Asks for JSON only, validates with pydantic, on failure re-asks once with the validation error,
  then raises `StructuredOutputError`. Strips code fences.
- `cost.py` inside evals or ai: per-model price table (input/output per MTok) as config, `estimate_cost(usage, model)`.
- Eval harness `ai.evals`: golden set = JSONL rows {id, input, expected}; `run_eval(task_fn, golden_path,
  scorer) -> EvalReport` with per-field accuracy, exact-match rate, total tokens, cost, p50/p95 latency;
  writes a markdown report. CLI: `python -m ai.evals <task> <golden.jsonl>`.
- Provide scorers: exact, normalized_catalog (uses parser.normalize_catalog_number), numeric_tolerance.
- Tests run on FakeLLM only.
