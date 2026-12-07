# 54 Catalog bootstrap pipeline

Why: without lifecycle facts a new customer sees "Unknown" everywhere. Seed the catalog for the most common parts, with every fact going through review.

Own: `scripts/catalog_bootstrap/**` (new), `data/catalog_seeds/**` (new), `packages/ai/src/ai/features/lifecycle_research.py` + its tests,
`services/worker/src/worker/jobs_lifecycle.py` + its tests, `packages/store/src/store/catalog.py` + tests, `tests/e2e/test_catalog_bootstrap.py`, `docs/runbooks/catalog-bootstrap.md` (new).

- Seed lists (CSV: vendor, catalog_number, family): ~300 common Rockwell Automation (ControlLogix, CompactLogix, SLC 500, PLC-5, PanelView, PowerFlex), Siemens (S7-300/400/1200/1500, ET200),
  Mitsubishi Electric (MELSEC Q/L/iQ-R/FX) parts. Public catalog numbers only.
- CLI: `python -m scripts.catalog_bootstrap --vendor ... --limit N --max-spend-usd X --yes-spend --resume`. Dry run by default (prints plan + cost estimate). Resumable checkpoint file. Dedupes parts already confirmed.
- Uses the existing research pipeline into the review queue (`refresh_lifecycle_into_review`). Fetch only allowlisted vendor domains, respect robots.txt, polite rate limit, cache fetched pages in the document store.
  Nothing is written as confirmed: every result becomes a review proposal with quote + source. Hard budget stop, logged via `llm_call_log`.
- Eval: a small synthetic labelled set (fake pages) measuring precision/recall of status + successor extraction, run in tests with `FakeLLM` and a fake fetcher. No network in tests.
- Runbook: how to run a capped real batch on the OpenAI key and review the results.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py` (router registration), `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `apps/web/components/**` (nav), `docs/error-codes.md`. Register your router/scope/job kind in your own tests with a local app or fixture.
You may regenerate `contracts/openapi.json` and `apps/web/lib/api/schema.d.ts`; Claude regenerates them again when merging.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario in `tests/e2e/` for the new capability. UI follows `docs/design-system.md` (tokens, primitives, four states, 390px, trust labels) with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. No LLM in anything that decides compatibility or risk. Commit, push, open the PR. Final report under 200 words.
