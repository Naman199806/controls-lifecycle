# 301 Every plant at a glance

Why: once there are two pilots, a company's operations director will ask how the plants and lines compare. Racklore is built per line today.

Own: `apps/web/features/portfolio/**`, `services/api/src/api/routes/portfolio.py`, `packages/store/src/store/portfolio.py`.

1. **Portfolio page** for company-level roles: every plant and line with OEE, top loss, open critical work, data freshness, and the trend over 4 and 13 weeks. Lines and plants are compared, never people.
2. **Like for like:** comparisons only use the same KPI definitions (kpi library versions); a line on a different definition or with stale data is marked, not ranked.
3. **Drill down** from a plant to its lines to the line page, keeping filters in the URL.
4. **Export** the view as CSV and a one-page PDF (reuse reports).
5. **Access:** only roles with company scope see other plants; tests prove a plant user sees only their plant.
6. **Test:** store and API tests with 3 sample plants, and a browser spec at 1280 and 390.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own specs with `--workers=1`. Every new page needs its route, access-matrix row and a link from somewhere. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md` when you change what a folder reads or writes. Normal PR; then read CI with gh, fix and push until green. Report under 200 words.
