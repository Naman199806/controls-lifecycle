# 270 Nothing unreachable

Why: 242's fault-history API was built and tested but never mounted, so the feature silently did nothing. Find every piece like it.

Own: new `scripts/reachability.py` and `tests/browser/specs/reachability.spec.ts`, plus the wiring fixes they find.

1. **API side:** every router module under `services/api/src/api/routes` is included in `main.py`. Every web call in `apps/web/**/api.ts` hits a route that exists in `contracts/openapi.json` (method and path). Every route is called by the web, a job, the collector, or a documented integration; list orphans with a decision for each (wire, delete, or keep with a reason).
2. **Web side:** every page in `app/**` is reachable from the sidebar, Ctrl+K, or a link on another page. Every `href` in the app resolves to a real route. Every feature folder is imported by at least one page.
3. **Tests:** a Python test and a spec that fail CI on a new unmounted router, a dead link or an orphan page.
4. **Fix what you find**, with one line per item in the PR.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Fix bugs at their root in the module that owns them; list anything outside your files under Integration notes. Normal PR, report under 200 words.
