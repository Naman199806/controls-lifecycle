# 265 Zero console errors

Why: real bugs hide behind console noise. Every page should load clean, for every role, on phone and desktop.

Own: new `tests/browser/specs/clean-console.spec.ts` and `tests/browser/audit/console.ts`, plus fixes in the pages it flags.

1. **Crawl** every route in `apps/web/features/access/matrix.json` as each of the 8 departments (mock mode) at 390 and 1440. Record console errors and warnings, page errors, failed requests (4xx/5xx except expected 403 and 404 pages), React hydration warnings and key warnings.
2. **Fix every finding at its root.** Each fix gets a unit test, or a spec line where it's a UI issue.
3. **Gate:** the spec fails on any new console error. An allowlist file is allowed only for third-party noise, with a reason per line.
4. **Report:** the PR lists each bug found, its cause and its fix.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Fix bugs at their root in the module that owns them; list anything outside your files under Integration notes. Normal PR, report under 200 words.
