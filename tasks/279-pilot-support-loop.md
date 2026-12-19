# 279 Run a live pilot without surprises

Why: in a live pilot we must know about an error, a stale connection or a slow page before the plant calls us.

Own: `services/api` observability, `apps/web/lib/telemetry/**`, a new `ops/` folder, `docs/runbooks/**`.

1. **Error reporting:** web and API errors captured with request ids and no personal data or secrets (scrubbed and tested), grouped, and visible on an internal `/admin/health` page. Self-hosted or provider-agnostic; no new paid service without a note for the owner.
2. **Synthetic checks:** every 5 minutes, sign in as a pilot robot user, open the top 5 pages and check that data is fresh. Alert the internal team (email hook stub) on failure.
3. **Per-tenant health:** connection freshness, collector last seen, error rate and slowest pages, on one admin screen.
4. **Runbooks** for the 10 most likely pilot incidents (connection drops, collector offline, wrong stop reasons, permission complaints, slow page, bad import), each with checks and fixes, tested in a game-day script.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Synthetic data only: no customer files, no real company names or logos. Normal PR, report under 200 words.
