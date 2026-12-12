# 169 Polish the four pages a plant manager sees first

Why (goal doc: 5 letters of intent): Home, the line Overview (`/lines/[id]`), Results and the pilot page (`/admin/pilots/[id]`) are what a plant manager sees in the first two minutes of a demo. They must look finished on a laptop and a phone.

Own: those four pages and their feature folders (`features/home`, `features/lines/line-overview*`, `features/impact` or results, `features/pilot-week`), `docs/design-system.md` rules only as reference, browser specs under your own names.

1. Spacing and hierarchy: one page title, one lead number per card, consistent card padding and gaps from the design system; no text smaller than 12 px; numbers right-aligned in tables.
2. States: each card has a real loading state (skeleton, not a blank), an empty state that says what to do next, and an error state with retry.
3. Phone (390 px): no horizontal scroll, tables become stacked rows or scroll inside their card, tab rows scroll, buttons at least 44 px tall.
4. One cost per hour: Results uses the Siemens 2024 benchmark ($36,000/h) and the onboarding tracker uses "Plant controller $25,000/h". The demo plant has given no figure of its own: use the benchmark on both, labelled as a benchmark, from one constant.
5. Screenshots before and after at 1440 and 390 for the four pages in the PR description.

Done means: web tests, tsc, lint, the specs for these pages plus `ui-regressions`, `sidebar`, `tidy-navigation` pass (`--workers=1`); the visual spec at 390 px has no horizontal overflow. Normal PR. Report under 200 words.
