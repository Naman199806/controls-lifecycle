# 269 No flaky tests, faster CI

Why: flaky specs hide real failures and cost a rerun each time.

Own: `tests/browser/**` helpers and specs, `.github/workflows/*` test steps (not deploy steps), plus root-cause fixes in app code.

1. **Find flakes:** run the browser mock suite with `--repeat-each=5` across shards in a one-off workflow, plus the e2e and stack suites 3 times. List every test that failed at least once.
2. **Fix the cause, not the wait:**
   - hydration races (use the `open-search` pattern);
   - time and date (pin the clock or use UTC; tests that broke after midnight UTC are known);
   - test order (no shared state between tests);
   - random ids in ordering.
   No new `waitForTimeout`.
3. **Speed:** cache Playwright browsers and the Next build between jobs, and balance shards by duration. Target the CI browser workflow under 12 minutes wall time.
4. **Retries:** keep 1 retry on CI, but mark a test that only passed on retry as flaky in the summary so it gets fixed.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Fix bugs at their root in the module that owns them; list anything outside your files under Integration notes. Normal PR, report under 200 words.
