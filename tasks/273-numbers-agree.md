# 273 Numbers that agree

Why: a KPI that reads one value on the line page and another in the weekly review destroys trust in everything.

Own: new `tests/e2e/test_numbers_agree.py` and `tests/browser/specs/numbers-agree.spec.ts`, plus fixes in rules, API or pages.

1. **For every KPI in the library**, compute it three ways on the same synthetic data: `packages/rules` directly, the API that serves it, and every page that shows it (line, plant hub, department, weekly review, reports, one-pagers, line screen, explain panel). All must match to the displayed precision, or differ only with a visible reason (period or scope).
2. **Rollups:** manager and plant rollups equal the formula over summed parts, never an average of percentages.
3. **Time zones and periods:** plant-local day and shift boundaries are the same everywhere. Include a plant west of UTC, and a period across a month end and the year end.
4. **Fix every disagreement** at its source, with a test named after it.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Fix bugs at their root in the module that owns them; list anything outside your files under Integration notes. Normal PR, report under 200 words.
