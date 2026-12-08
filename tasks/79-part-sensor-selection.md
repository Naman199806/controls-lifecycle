# 79 Part and sensor selection assistant

Why: engineers spend hours picking a sensor or replacement part. We already know the line, the spares and the lifecycle, so we can pick better and faster.

Own: `packages/rules/src/rules/selection.py` (new, deterministic spec matching) + tests, `packages/ai/src/ai/features/selection/**` (new) + tests, `data/selection/**` (new, synthetic spec sheets + schema),
`services/api/src/api/routes/selection.py` (new) + tests, `apps/web/app/select/**` (new), `apps/web/features/selection/**` (new), `tests/e2e/test_selection.py`, `docs/screenshots/79/**`.

- **Requirement form + free text**: the user describes the need ("detect clear PET bottle, 2 m/s, 50 mm gap, washdown, 24 VDC PNP, M12"). AI turns free text into a structured requirement (sensing principle, range, speed/response, output type, voltage, connector, IP rating, temperature, mounting); the user confirms or edits the fields.
- **`rules.selection` matches** the structured requirement against catalog parts with spec data: hard filters (voltage, output, IP, range) and a scored soft fit, each pass/fail line citing the spec field and source. No AI decides fit.
- **Our edge**: prefer parts already in the plant's spares or on other machines, flag Active vs end-of-life using lifecycle data, show manufacturer full names. Results: best 3 with why, what is already on the shelf, and lead time if known.
- Spec data: a small schema for sensor/part specs and ~40 synthetic parts in `data/selection/`; real catalog import is later. Extraction of specs from datasheets into the review queue is a stretch goal behind a flag.
- **Web**: Select page: form, results with spec-fit table, "on your shelf" badge, lifecycle pill. Mock mode.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-16 or wave-17 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
