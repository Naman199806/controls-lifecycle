# 71 Guided pilot flow: from sign-up to first risk report

Why: a pilot plant must go from sign-up to a cited risk report in one sitting, starting from whatever it has (asset list, PLC project, or a manual).

Own: `apps/web/app/onboarding/**`, `apps/web/features/onboarding/**` (new), `apps/web/features/ingest/**`, `tests/browser/specs/pilot-flow.spec.ts` (new; add only new spec files), `docs/pilot/guided-pilot.md` (new), `docs/screenshots/71/**`.

- Onboarding step 3 becomes "Add your first data" with three cards: **Asset list** (link into /import/assets with the new plant preselected), **PLC project** (/upload), **OEM manual** (pick or create a machine, then its Manuals tab). Each card says what file it needs and where to export it from (Maximo, SAP PM, Fiix; Studio 5000, TIA Portal, GX Works2).
- After the first import finishes, a "Your first report" step: counts (machines, parts, End of Life, Discontinued, Unknown), a link to the plant risk report (export button), and "what to do next" (review AI suggestions, add storeroom list, add work orders).
- Clear empty and "Unknown" explanation: Unknown means not researched yet, with a button to request research (calls existing lifecycle refresh endpoints where available).
- Playwright spec: mock mode runs the whole flow (sign-up skipped in mock) and asserts the report appears.
- `docs/pilot/guided-pilot.md`: the 1-week guided pilot script (day 0 kickoff, files to request, review session, report handoff, success metrics).

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `docs/error-codes.md`, `data/taxonomy/equipment.yml`, and any file another wave-15 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. AI proposes, a person confirms, fixed rules decide. No LLM or network in tests. Commit, push, open the PR. Final report under 200 words.
