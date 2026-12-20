# ai

One job: LLM features that propose and explain; they never say a part is compatible or safe.

## Reads
- An `ai.core.llm.LLMClient` handed in by the caller (`src/ai/core/`), providers in `src/ai/providers/`.
- Plain data passed in by services (no database access).

## Does
One folder or module per feature under `src/ai/features/` (nameplate, copilot, explain_number, shift_report, ...). Verdicts come from `rules`, never from the model. Tests use `ai.core.fake.FakeLLM`.

## Writes
Typed answers and drafts back to the caller; a metering record via `ai.core.metering`. No database writes.

## May import
Layer `ai`: may import `rules` and `parser`. Never `store`, `api`, `worker`, `collector`, `fastapi`. `ai.core` and `ai.providers` never import `ai.features`; the features never import each other (contract `ai-features-independent`, see `.importlinter` for the list).
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `ai` in `.github/workflows/ci.yml` (`pytest -q`). Golden-set evals live in `evals/` (see `docs/evals.md`).

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).
