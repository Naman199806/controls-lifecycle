# 61 Spares recommendations

Why: tells a maintenance planner exactly which spares to buy first and how many, with the reason.

Own: `packages/rules/src/rules/spares.py` (new) + `packages/rules/data/spares_policy.yml` (new) + tests, `services/api/src/api/routes/spares.py` (new) + tests,
`apps/web/features/spares/**` (new), `apps/web/app/spares/**` (new), `tests/e2e/test_spares.py`, `docs/screenshots/61/**`.

- Deterministic rule: recommended on-shelf quantity per catalog number from installed quantity across the plant, machine criticality, lifecycle status (End of Life / Discontinued raise the target, a last-time-buy date adds urgency),
  failure history if present, and the current shelf count (exact matches only; a series mismatch counts as zero). Output: target qty, shortfall, priority band, and a list of cited reason strings. Policy numbers live in the YAML with a version.
- Never recommends a substitute part: replacements stay with the rules engine verdicts. If a part is Discontinued, say "buy remaining stock or plan migration" and link to the migration plan.
- `GET /plants/{id}/spares/recommendations` (plant:read): sorted by priority, with totals. CSV export.
- Web `/spares`: plant picker, table (CatalogNo, description, installed, on shelf, target, shortfall, priority, reasons expandable), filters, CSV download, mock data. Nav entry under Integration notes.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `docs/error-codes.md`, and any file another wave-13 brief owns. You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge.

## Done means
Tests first (synthetic fixtures). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. No LLM in anything that decides compatibility, risk or quantities. Commit, push, open the PR. Final report under 200 words.
