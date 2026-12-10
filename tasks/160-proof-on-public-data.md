# 160 Proof on public data: replay real downtime through Racklore and publish what it gets right and wrong

Why (goal doc, blockers 1 and 2): buyers ask "does it work?" before an LOI, and we have no customer data yet. Two public CC BY 4.0 datasets contain real line downtime. Run them through the real app (the API, the store and the rules, not a separate notebook), compare our numbers with independent ones, and publish the result honestly, including the misses. The app has to prove itself on data we did not write.

Own: `scripts/public_proof/**` (new), `tests/public_proof/**` (new), `tests/e2e/test_public_proof.py` (new), `docs/public-proof.md` (new), `docs/public-proof/results.json` (new, generated), `apps/landing/proof.html` (+ `proof.css` if needed, new), `apps/landing/tests/test_proof_page.py` (new), tests under your own names.

## Datasets (download on the machine, never commit)
1. **Heavy-clay line, before and after Lean Six Sigma.** University of Cyprus, Zenodo record 17855209 (take the latest version and record the version and DOI). CC BY 4.0. Files: `DowntimeDataset.csv` (before), `DowntimeDataset_afterLSS.csv` (after), `OEEdataset.csv`, `OEEdataset_afterLSS.csv`, `README.md`. Downtime columns: Date, Product Code, Stop Reason, Stop Type, Stop Location, Extra Text, Stop start time, Stop end Time, Stop duration (min).
2. **PIADE: five packaging machines, about 2020 to 2022.** Zenodo record 7071747, CC BY 4.0. Use `raw_data.csv` (interval_start, equipment_ID, alarm, type, start, end, elapsed, ...; type is idle / production / downtime / performance_loss / scheduled_downtime).

`scripts/public_proof/fetch.py` downloads into `.public-data/` (gitignored: put the line under Integration notes) and checks SHA-256 against values pinned in the script. Tests use small synthetic fixtures with the same columns, never the real files.

## What the replay does (through the app)
`scripts/public_proof/run.py` builds a throwaway tenant on a local Postgres (same setup as the e2e tests), then:
- **A. Impact against an independent record (heavy clay).** Import both downtime files as one line through the existing import path (brief 145 table import, or the MES stop import, whichever fits the columns without code changes). Set a pilot with "before" = the before file's dates and "now" = the after file's dates. Compute "downtime minutes recovered per month" with `rules.impact` (brief 140). Compare it with the same quantity computed independently from the OEE files' "Sum of unplanned Stops Time (sec)", and report both numbers and the gap. Keep planned and unplanned stops as the dataset's Stop Type says; do not reclassify.
- **B. "What to fix first" on the before data only (heavy clay).** Rank stop reasons using only the before file, the way the cockpit and the line overview rank them. Report how much each of the top 5 shrank in the after file, and say plainly that the improvement came from the plant's Lean Six Sigma project, not from Racklore.
- **C. Expected back-up time backtest (PIADE).** Turn each `downtime` interval into a stop (machine = equipment_ID, fault code = alarm). Walk forward in time: for each stop, estimate its duration with brief 152's `estimate_for`, using only earlier stops, then compare with the actual duration. Report the median absolute error and the P80 coverage (share of actual durations at or under the stated upper bound), split by machine. Report them next to a naive baseline (the overall median so far). Report it even if we lose to the baseline.
- **D. Input checks (both).** Run brief 153's rules and report how many rows were flagged, by rule. Do not exclude anything automatically.
- Write everything to `docs/public-proof/results.json`: dataset versions, DOIs and SHA-256s, row counts, method notes and every number. The run must be deterministic: run it twice and diff.

If a step needs an app change (an importer that cannot read a column, a rule that crashes on real data), that is a finding. Fix it only inside your owned files if possible; otherwise write it under "Open questions" with the exact error. Real data breaking the app is the point of this brief.

## The page
`apps/landing/proof.html`, "Proof on public data", linked from `testing.html` (How we test) as an Integration note if you do not own that file. For each test it shows: the dataset, its authors and licence, linked DOI and CC BY credit; what we ran; our number next to the independent number; the error rates and the baseline; and the limits. It reads `results.json` at build time or has the numbers inlined by `run.py`. Plain language for a plant manager. No logos, no customer names, no "proven" or "guaranteed", and no claim that Racklore caused the brick plant's improvement. Follow `apps/landing/design-system`. Screenshots at 1440 and 390.

## Tests
- Unit tests for the converters, the independent OEE calculation and the backtest walk (no leakage: an estimate may only use stops that started before it).
- `tests/e2e/test_public_proof.py` runs the whole pipeline on the synthetic fixtures and checks the results schema.
- `apps/landing/tests/test_proof_page.py` checks: attribution and DOI present, no "$", no "guarantee", and the numbers on the page equal `results.json`.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `apps/web/components/shell/**`, `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, `.gitignore`, `.github/workflows/**`, `apps/landing/testing.html`, `apps/landing/main.js`, and any file another brief owns.

## Done means
Read `docs/goal-q1-2027.md` first. Tests first (synthetic fixtures only in git). Run `run.py` on the real downloaded files at least twice, with identical results, and put the headline numbers in the PR body. Your tests, `pytest packages/parser`, `pytest tests/e2e` and `pytest apps/landing/tests` pass. Read-only toward plant systems. No LLM calls in the replay (fixed rules only). No secret values anywhere in git, logs or PR text. No dataset files in git. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words, with the headline numbers.
