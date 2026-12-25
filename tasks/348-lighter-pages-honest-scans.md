# 348 Lighter pages, honest scans

Two leftovers found while combining 332 to 336.

1. Every page carries both languages' words (about 45 kB of Spanish before compression). Load only the chosen language. English stays the fallback. The floor app must still work offline in Spanish after one visit, the first picture must not flash English for a Spanish reader more than today, and offline queue messages (`currentLocale`, outside React) keep working. Then lower the first-load limits in `check-first-load.mjs` to the new sizes plus 5 percent.
2. A scanned page that looks like a table but gives no rows (seen at 100 dpi) says so on the manual: which pages, why (too coarse, tilted, handwriting), and "Scan at 200 dpi or more, or add by hand". It is counted, never hidden, and never shown as "no parts found".

Owns: `lib/i18n`, the language loading and its tests; the manual reader's page result, its card and tests.

Done means: tests first, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. New pages need a route, access decision and a link. New API routes need `services/api/tests/inventory/<module>.json`. Synthetic data only, labelled as sample. No key-shaped literals, even in tests. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
