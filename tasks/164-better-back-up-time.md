# 164 Expected back-up time that beats a simple guess

Why (goal doc: the tech's first question in a stop is "how long?"): on real packaging data (brief 160, PIADE, 5,000 sampled stops) Racklore's estimate was level with "the median so far": median error 0.43 vs 0.45 min, and its stated upper bound covered 72.8% of stops vs 74.7% for the baseline. It needs to win on both, honestly.

Own: `packages/rules/src/rules/back_up_time.py` and its tests, `scripts/public_proof/backtest_v2.py` (new; reuse brief 160's converters by import), `docs/public-proof/back-up-time-v2.json` (new), `docs/back-up-time.md` (new).

- Try, with fixed rules only: recency weighting (recent stops of the same machine and fault code count more), backing off from machine+fault to fault to machine to line when history is thin, separate handling of very short stops (half of PIADE stops last under a minute), and an upper bound calibrated so it covers 80% on held-out history (conformal-style quantile of past errors, per machine).
- Walk forward on the same seeded PIADE sample as brief 160 (seed `racklore-public-proof-160`, 1,000 per machine, every estimate uses only earlier stops). Report median absolute error and 80% bound coverage per machine and overall, next to the baseline and next to the old rule. Report it even if it still loses somewhere.
- Keep the old rule's API; the new estimate replaces it only if it wins overall on both numbers, otherwise leave it and say why.
- Unit tests: no leakage, back-off order, bound calibration on synthetic data with a known distribution.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`, `docs/error-codes.md`, `apps/web/components/shell/**`, `apps/web/features/lines/tabs.ts`, `tests/browser/playwright.config.ts`, `.github/workflows/**` (except where this brief owns it), and any file another running brief owns (159 journeys, 162 sidebar, 163 importers, 164 back-up time, 165 improvement plan, 166 real-stack CI).

## Done means
Read `docs/goal-q1-2027.md` first. Tests first, synthetic fixtures only in git, no dataset files committed. Your tests, `pytest packages/parser` and `pytest tests/e2e` pass. Fixed rules decide; AI only explains (FakeLLM in tests). Read-only toward plant systems. Five agents share one 8 GB Windows machine: never run heavy jobs in parallel, browser tests with `--workers=1`, and if memory runs low, stop, say so, and retry later rather than killing other processes. No secret values anywhere. Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
