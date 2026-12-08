# 69 Unified review queue for every kind of AI suggestion

Why: lifecycle facts, asset normalisations and manual parts rows are all AI proposals, but only lifecycle facts can be confirmed in /review today; the others live on separate pages. One queue is clearer.

Own: `services/api/src/api/routes/review.py` + `schemas/review.py` + tests, `packages/store/src/store/extractions.py` + tests,
`apps/web/features/review/**`, `apps/web/app/review/**`, `tests/e2e/test_review_flow.py`, `tests/e2e/test_review_all_kinds.py` (new), `docs/screenshots/69/**`.
Read (do not edit) `store.assets`, `store.manual_parts`, `routes/assets.py`, `routes/manuals.py` and call their existing accept/confirm functions.

- `GET /review/pending?kind=all|lifecycle|asset|manual_part` (default all) with a `kind` field on each item. Keyset pagination stays correct per kind.
- `POST /review/{id}/confirm` dispatches by (source_kind, target_table) to the right deterministic confirm path: lifecycle (catalog record + successors), asset (machine manufacturer/model/category via store.assets accept), manual part (machine spare part via manual_parts confirm). Unknown kinds: 409 with a clear message. Reject works for all.
- Same gates for all: unverified or missing required fields cannot be confirmed; reviewer and time recorded; tenant isolation tests.
- Web: filter chips (All, Lifecycle, Assets, Manual parts) with counts; each detail view shows its own evidence (source quote + URL; asset row text; manual page + quoted line) and the "AI suggestion · needs review" label. Keyboard shortcuts keep working.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `docs/error-codes.md`, `data/taxonomy/equipment.yml`, and any file another wave-15 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. AI proposes, a person confirms, fixed rules decide. No LLM or network in tests. Commit, push, open the PR. Final report under 200 words.
