# 167 Make the demo agree with itself

Why (goal doc, blocker 3: a plant manager who sees two different numbers for the same thing stops trusting all of them): brief 159's journeys found three places where the demo contradicts itself. Each number must come from one place.

Own: the demo/mock data and the code that computes each of the numbers below (find them; likely `apps/web/features/**/mock*.ts`, `apps/web/lib/mock/**`, `features/focus/`, `features/home/`, `features/lines/line-overview.tsx`, `features/pilot/` or results), `packages/rules/src/rules/back_up_time.py`, `services/api/src/api/routes/back_up_time.py` and their tests, new `apps/web/app/machines/page.tsx` and `apps/web/app/hmi/page.tsx` with their features, `packages/rules/src/rules/kpi.py` (the coverage-warning performance change only), tests under your own names. Coordinate nothing else: no other brief is running.

## 1. One number, one source (tests first: each must fail before the fix)
- **Open stops on Filler line 1:** the line Overview shows 2 open stops, the Work page shows 1, with different codes (E-101 vs F-231). Both must read the same open-stops list.
- **Biggest loss:** Home and the line Overview name different "biggest loss" answers. Use one function for "what to fix first" on both, over the same window, and say the window on both.
- **MTTR:** Results says 48 to 37 min, the line Overview says 52.8 to 31.5. Same windows and the same rule (`rules.impact` / the pilot windows), and label the windows on both.
- Add a consistency test that loads the demo and asserts that every page showing these three numbers shows the same values (unit test over the mock data plus one browser spec). Then search the demo for any other number shown in two places and add it to the test if it disagrees.

## 2. Turn on the new back-up time estimate
`estimate_v2` (brief 164) beat the baseline on real data but goes to "any stop on this line" in the stop log before "same machine and fault" in work orders. Change the back-off order to prefer specificity across sources: machine+fault (stop log, then work orders), then line+fault, then machine any fault, then line any (stop log, then work orders). Rerun brief 164's backtest (`scripts/public_proof/backtest_v2.py`, same seed) and report that it still beats the baseline on both numbers. Then switch `routes/back_up_time.py` to v2 (its integration notes in PR #198 list the steps: SQL steps get a line-any step and `MAX_STOPS_V2`, `_out` takes `EstimateV2`, add `upper_minutes`, `coverage_target`, `calibrated_on`, `short_share` to the output), update the route and e2e tests, regenerate OpenAPI, and update the web sentence to "8 in 10 stops like this were running again within X".

## 3. List pages for Machines and HMI
`/machines` and `/hmi` have no index page; the new sidebar points them elsewhere. Add simple list pages (search, line filter, link to each machine or HMI screen, empty state that says how to add one), then point the sidebar entries at them (integration note: `components/shell/nav-items.ts`).

## 4. KPI week view under budget
`/lines/{line}/kpis?days=7` came within 14 ms of its 500 ms p95 budget after brief 163 put the coverage warning inside `rules.kpi.oee`. Compute it once per call (all periods together), not per period, and show the perf test passes with margin.

## Done means
Read `docs/goal-q1-2027.md` first. Tests first. Web tests, tsc, lint, `pytest packages/rules`, `pytest services/api`, `pytest tests/e2e`, the browser mock suite (in batches, `--workers=1`) and the journeys pass. No secret values anywhere. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
