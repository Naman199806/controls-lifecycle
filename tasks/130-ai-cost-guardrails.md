# 130 AI cost and speed guardrails: every answer is metered, cached where safe, and kept inside a budget

Why: the plan targets 80% gross margin at $6,000 per line per year. AI calls are the biggest variable cost. Measure them, cap them, and make repeat questions free.

This brief OWNS: `db/migrations/0059_ai_usage.sql` (ai_usage (tenant, feature, model, input tokens, output tokens, cost estimate, cache hit, latency, at), ai_budget (tenant, monthly cap, alert at %)), `packages/ai/src/ai/core/metering.py` + `cache.py` (new: wrap `LLMClient`; cache key = feature + normalized question + the IDs and revisions of the cited sources, so a cache entry dies when a source changes) + tests, `packages/store/src/store/ai_usage.py` + tests, `services/api/src/api/routes/ai_usage.py` + tests, `apps/web/app/settings/ai-usage/**`, `apps/web/features/ai-usage/**`, `docs/ai-costs.md`, `tests/e2e/test_ai_usage.py`.

## What it does
- Every LLM call goes through metering (feature name required).
- Safe cache for answers whose sources haven't changed; never cache across tenants.
- Model routing table in config: small model for classification and drafting, larger model only where the feature says so.
- Monthly budget per tenant: warn at 80%, at 100% fall back to search results with citations and no generated text (the product keeps working).
- Admin page: cost per line, per feature, cache hit rate, p50/p95 latency.

## Done means (specific)
Tests with FakeLLM: metering records, cache hit and invalidation on a source revision change, cross-tenant isolation, budget fallback. Cost per line estimate in `docs/ai-costs.md` from a seeded month.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `apps/web/app/machines/[id]/page.tsx`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature (for example `CockpitOut`) so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
