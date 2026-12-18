# 267 Close the test gaps

Why: some modules have thin tests. Bugs ship where nothing checks.

Own: tests under `services/api/tests`, `packages/*/tests` and `apps/web/**/*.test.ts`, plus bug fixes they uncover.

1. **Measure:** run coverage (pytest-cov for api, rules and store; node test coverage for web logic). Commit `docs/coverage.md` with the per-module numbers.
2. **Raise** every API route module and store module under 80% line coverage to at least 80%. Cover error paths too: 403, 404, 409, 422 and cross-tenant reads.
3. **Property tests** (hypothesis) for every KPI formula in `packages/rules`: no negatives, bounded where the definition says, and stable under reordered input.
4. **Fix the bugs found**, each with its test named after the bug.
5. **CI:** add a coverage floor per package at today's new level, so it can only go up.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Fix bugs at their root in the module that owns them; list anything outside your files under Integration notes. Normal PR, report under 200 words.
