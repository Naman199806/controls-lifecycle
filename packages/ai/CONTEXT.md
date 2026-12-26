# ai

One job: LLM features that propose and explain; they never say a part is compatible or safe.

## Reads
- An `ai.core.llm.LLMClient` handed in by the caller (`src/ai/core/`), providers in `src/ai/providers/`.
- Plain data passed in by services (no database access).

## Does
One folder or module per feature under `src/ai/features/` (nameplate, copilot, explain_number, shift_report, ...). Verdicts come from `rules`, never from the model. Tests use `ai.core.fake.FakeLLM`.
`src/ai/core/claims.py` (brief 354) is the one guard for numbers a model writes: each must sit on the label, machine, period and direction its source gives it, else the sentence is dropped and the figures are returned as a table. The line assistant, copilot, shift report, digest, incident summary and problem report all call it; a new feature that writes numbers must too. Label names come from `rules.kpi_library`; Spanish and other wordings are in its `LABELS` table. Its bad and correct answers are `tests/claims_cases.py`.
`src/ai/core/switch.py` (brief 321) is the company "AI off" guard: `get_llm` and the worker wrap every client in it, and it checks before each call. A setting it cannot read counts as off.
`src/ai/core/embed.py` (brief 355) is the only way text becomes vectors: `Embedder`, a fake for tests, and the same switch before every call. No provider is wired in.
`features/troubleshoot/search.py` (brief 355) finds manual passages, line main and past fixes in a person's words; `plant_words.py` is its reviewed word list. A manual's words are encoded once (`encode_pages`, brief 356); `attach_might_be` offers weak pages apart. Measure it with `search_evals.py` ([search](../../docs/evals/search.md)).

## Writes
Typed answers and drafts back to the caller; a metering record via `ai.core.metering`. No database writes.

## May import
Layer `ai`: may import `rules` and `parser`. Never `store`, `api`, `worker`, `collector`, `fastapi`. `ai.core` and `ai.providers` never import `ai.features`; the features never import each other (contract `ai-features-independent`, see `.importlinter` for the list).
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `ai` in `.github/workflows/ci.yml` (`pytest -q`). Golden-set evals live in `evals/` (see `docs/evals.md`).

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).
