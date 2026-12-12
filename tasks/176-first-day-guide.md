# 176 A first day that teaches itself

Why: on a pilot's day 1 the plant team opens an empty tenant. They must know what to upload, in which order, and what they will get, without a call with us.

Own: `features/onboarding/**`, empty states of the pages a new tenant sees first (Home, line Overview, Work, Results, Import), the existing tour ("Take the tour" in the sidebar), browser specs under your own names.

1. Setup checklist on Home for a new tenant, matching the pilot kit's data checklist: 1 stop log, 2 work orders, 3 asset list, 4 PLC exports, 5 storeroom list, 6 manuals. Each step: why it matters in one line, a link to the importer, done when a file is imported. Progress shown; dismissible once done.
2. Every empty page says what fills it and links to that import ("No stops yet. Import your stop log to see minutes lost.").
3. Tour per role (uses brief 173's role if merged; otherwise one tour): at most 6 steps, skippable, never blocks a click, can be reopened from Help.
4. After the first stop-log import: a short "Here is what Racklore found" panel (stops counted, rows skipped and why, the baseline window) that links to Results.
5. Tests first: a spec that starts from an empty tenant (sample-data mode with an "empty" switch if one exists, else add a query flag `?empty=1` for the mock only) and walks the checklist.

Done means: web tests, tsc, lint, your specs and `ui-regressions` pass (`--workers=1`). Normal PR. Report under 200 words.
