# 320 CI fails only for real reasons

This week good PRs went red four times for reasons outside their code: `asyncua` 3.0.0 broke the simulators, Docker Hub refused pulls, a test crossed midnight UTC, and load/perf jobs wobbled. Separately, every deploy failed for two days without CI noticing.

1. One constraints file with exact Python versions used by every CI install and the Docker images. A weekly job tries the newest versions and opens an issue or PR with what breaks. Do not update `asyncua` past 3 here.
2. Tests never read the real clock at import: a check that finds module-level `now()`/`today()` in tests, the existing ones fixed (`tests/e2e/test_usage_pm.py` is one), and one CI run of the suite with the clock set just before midnight UTC.
3. Docker pulls retried, or images cached, in every job that uses them.
4. Perf and load: compare the median of several runs, retry once only when the first run is within 20% of the limit, and print both. Never raise a budget to get green.
5. A check that finds key-shaped literals the way Netlify's scan does (`sk-`, `rk_live`, JWTs), over the same files, so CI fails before a deploy does.

Owns: `.github/workflows/`, the constraints file, the check scripts and the tests it fixes. List every workflow changed in the PR.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
