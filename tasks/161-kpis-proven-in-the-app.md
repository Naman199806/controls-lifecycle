# 161 KPIs proven in the app, on real data, plus the three fixes the proof found

Why (goal doc, blockers 1 and 2): a plant manager asks "how do I know your OEE is right?". The answer must be inside Racklore, not on a slide: every shift, the plant's own number next to Racklore's, the inputs and the formula, with misses shown. A first pass on the public brick-plant data (Zenodo 17855209, CC BY 4.0; see brief 160) found Racklore's OEE within 2 points of the plant on 97 to 98% of shifts, and found three bugs.

Own: `packages/parser/src/parser/mes/importer.py` (the duration fix only) and its tests, `packages/store/src/store/input_checks.py` (the row cap only) and its tests, `packages/rules/src/rules/kpi_check.py` (new), `services/api/src/api/routes/kpi_check.py` (new), `apps/web/features/kpi-check/**` (new), `apps/web/app/lines/[id]/kpi-check/page.tsx` (new), `scripts/public_proof/kpi_check.py` (new), `tests/e2e/test_kpi_check.py` (new), `tests/browser/specs/kpi-check.spec.ts` (new), tests under your own names. Do not touch brief 160's files (`scripts/public_proof/` other than `kpi_check.py`, `apps/landing/proof.*`, `docs/public-proof*`).

## 1. Fixes (tests first, each with a test that fails before the fix)
- **Importer prefers an exact duration.** `parser.mes.importer._row_to_event` uses the end time when both end and duration are mapped. Exports such as Evocon give end times to the whole minute and the exact duration in a column, so every stop loses about 0.3 minutes (brief 160 measured a 24.6% gap on downtime recovered). Rule: when both are present and they agree within 1 minute, end = start + duration. When they disagree by more than 1 minute, keep the end time and add a row warning naming both values. Document it in `docs/impact-method.md` via Integration notes.
- **Input checks cover every row.** `store.input_checks.MAX_IMPORT_ROWS = 20_000` silently skips the rest (12,614 of 32,614 stops on one PIADE machine). Page through all rows in batches instead; keep memory flat. If a hard cap stays for safety, return `rows_checked` and `rows_total` and say "checked X of Y" in the API and UI. Never silent.
- **Coverage warning.** New fixed rule in `rules/kpi_check.py`: for a period, if the stop log's first-to-last stop span covers less than 60% of planned production time and planned time is over 1.5x a normal shift for that line, warn "stops may be missing for part of this period" (the brick plant's 12 double-shift days, 14 to 30 Oct 2025, where availability was 9 points too high). Expose it as a warning on `rules.kpi.Oee` results through Integration notes (kpi.py is shared), or compute it beside it.

## 2. KPI check in the app
`rules/kpi_check.py`: given a line's periods (with plant-reported availability, performance, quality, OEE when the import has them) and its stops, return one row per period and KPI: plant value, Racklore value (from `rules.kpi.oee`), difference in points, within 2 points yes/no, stops logged, coverage warning, inputs and the formula strings `oee()` already returns. Plus a summary: shifts within 2 points per KPI. Fixed rules only, no LLM.

API `GET /lines/{line_id}/kpi-check?from=&to=` (scope: read). Page `/lines/[id]/kpi-check`, linked from the line's Improve tab through Integration notes (`features/lines/tabs.ts` is shared):
- tiles: shifts within 2 points for each KPI;
- a scatter of plant vs Racklore for the chosen KPI, diagonal and a ±2 point band, misses in the critical color;
- a table of every shift, and clicking one shows its inputs and formulas;
- a plain note on what is independent: availability comes only from the stop log; performance is not independent when the ideal cycle had to be derived from the plant's own run time. Say which is the case for this import.
If an import has no plant-reported KPIs, the page says so and shows Racklore's values with formulas only.

The importer must accept per-shift plant KPIs: add optional columns (availability, performance, quality, oee as 0 to 1 or %) to the period/counts import and store them. If that needs a migration, use 0072 and write it under Integration notes.

## 3. Prove it on the brick plant
`scripts/public_proof/kpi_check.py` imports the brick-plant files (from `.public-data/`, as brief 160's fetch puts them) through the real importers into a throwaway tenant, then calls the API and writes `docs/public-proof/kpi-check.json`. Mapping: "Planned - Not included in OEE" stops are planned; every other stop counts as a loss; ideal cycle = plant run time / plant ideal quantity (state this on the page). Expected after the fixes, from Claude's first pass (rules.kpi.oee directly): OEE within 2 points on 97% of 62 "before" shifts and 98% of 43 "after" shifts; availability 63% and 98%; quality 100%. Report what you actually get; if it differs, explain why. Run twice and diff.

E2E: synthetic fixtures with the same columns, checking the API shape, the duration rule and the coverage warning. Browser spec: the page loads in mock mode, the tiles and the table render, clicking a row opens the detail.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`, `packages/rules/src/rules/kpi.py`,
`docs/error-codes.md`, `docs/impact-method.md`, `apps/web/components/shell/**`, `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, `.github/workflows/**`, and any file another brief owns.

## Done means
Read `docs/goal-q1-2027.md` first. Tests first. Your tests, `pytest packages/parser`, `pytest tests/e2e`, the web tests and lint pass. Read-only toward plant systems. No dataset files in git (synthetic fixtures only). No claim that Racklore caused the plant's improvement. No secret values anywhere in git, logs or PR text. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words with the real-data numbers.
