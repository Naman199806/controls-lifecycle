# 42 Browser test of the investor demo (Playwright)

Own: `tests/browser/**` (new: playwright config, specs, fixtures), `docs/demo-script.md` (only to keep it in sync),
a CI job description under Integration notes (lead adds it).

- Playwright (TypeScript) against the web app in mock mode (no API needed) AND, in a second project, against the full
  stack from `make up` + `scripts/seed_demo.py` (skipped unless `DEMO_STACK=1`).
- Specs follow docs/demo-script.md step by step: open plants -> Line 3 -> filler machine -> devices table with risk
  column -> spare coverage shows one series mismatch and one "no spare" -> device page -> replacement check shows a
  cited verdict -> Plan migration shows ranked candidates + plan (or the "AI plan unavailable" note) -> capture page
  renders the proposal form from mock data -> ErrorNotice shows code + request_id on a forced 500.
- Stable selectors: add `data-testid` attributes in apps/web where needed (that edit is allowed).
- Screenshots on failure; trace on retry. Runtime target under 2 minutes in mock mode.
