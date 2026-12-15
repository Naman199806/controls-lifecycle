# 216 Changeovers that get shorter

Why: on packaging and assembly lines, changeovers are often the biggest planned loss. Plants want to see every changeover's real time, which steps ran long, and whether SMED work is shrinking it.

Own: new `features/changeovers/**`, `app/lines/[id]/changeovers/**`, floor app screen `app/floor/changeover/**`, API routes, browser specs under your own names. Reuse stops (derived stops), loss tree (213: changeover/setup big loss), line book recipes (202), projects (201). Others run in parallel: stay in your files.

1. **Detect changeovers** from data: product/recipe tag change, or a stop with a changeover reason (211/213); start = last good part of old product, end = first good part of new product at ≥ 90% of ideal rate (plant setting). Fixed rules.
2. **Changeover log:** from → to product, planned vs actual minutes, crew, shift, steps, notes; trend per product pair.
3. **Standard steps** per product pair from a template (internal vs external steps, SMED style); on the floor app a technician taps steps as done with timestamps; offline via the floor outbox (205).
4. **Where time goes:** per step, median vs best vs target; the 3 steps that vary most; link "Start an improvement project" (201) prefilled.
5. **Before/after:** changeover minutes per week, with verified fix check (185) when a SMED project closes.
6. Tests first: unit tests for detection rules (incl. a run that never reaches 90%), step timing; browser specs for log, floor step taps, trend; phone and tablet.

Done means: web tests, tsc, touched Python tests, your specs (one file at a time, `--workers=1`, or CI). You may do your own integration (routers, store exports, contracts/types, nav, permission inventory). Normal PR. Report under 200 words.
