# 14 API v2: storeroom, match, nameplate, copilot endpoints

Goal: expose wave-2 capabilities over HTTP exactly per `tasks/api-contract-v2.md`.

Own: `services/api/**` (you may edit main.py, schemas.py, registry.py and add route modules/tests).
Do not edit parser/ai/rules packages; list needed changes under Integration notes.

Requirements
- Implement every endpoint in the contract. Reuse v1 limits/auth patterns (no disk writes, size limits,
  415/413/422 handling, never a stack trace).
- AI endpoints get their client from `ai.config.get_llm()` through a FastAPI dependency so tests can
  override it with `ai.fake.FakeLLM`. If config fails (no key/model), return 503
  {"detail": "AI provider not configured"}.
- /copilot/ask builds `PlantContext` per brief 10's `ai.tools` from the request body; cap devices
  at 5,000 and question at 2,000 chars.
- Add `ai` as a dependency in services/api/pyproject.toml (path install documented in README like parser).
- Tests: each endpoint happy path + main error paths, FakeLLM for AI routes, 503 when get_llm raises.
- README: update the contract section to point at tasks/api-contract-v2.md.
